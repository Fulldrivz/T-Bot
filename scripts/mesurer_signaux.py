#!/usr/bin/env python3
"""La passe qui departage les quatre signaux — train-only, meme moteur que la campagne.

Geometrie : seuils sur train[0;60j), purge 1 j, jeu sur train[61j;90j). Les
seuils viennent du passe du jeu, comme en campagne. La passe REUTILISE
`campagne.executer` : mesure et campagne partagent le moteur au bit pres (S7.1).

Critere de lancement, gele par la spec AVANT toute mesure : le gagnant est le
SIGNAL dont le meilleur couple (signal x variante) a le plus haut edge net par
trade agrege, ET ce couple satisfait : edge >= 0,5 %/trade, mediane >= 30
trades/fold, concentration <= 20 %. Sinon : ABSTENTION, consignee, code 1 —
le cran d'alpha reste au registre. La campagne, elle, passera le signal gagnant
sur LES 5 VARIANTES de la grille gelee entiere.
"""

import argparse
import json
import statistics
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.armement_signaux import fabrique_du_fold  # noqa: E402
from scripts.excedents_campagne import courbe_strategie, sha_git_courant  # noqa: E402
from scripts.lancer_campagne import charger_grille, variantes_de_grille  # noqa: E402
from tbot.core.costs import FEE_BPS_DEFAUT  # noqa: E402
from tbot.core.ledger import Ledger  # noqa: E402
from tbot.strategie.signaux import NOMS_SIGNAUX  # noqa: E402
from tbot.validation import campagne  # noqa: E402
from tbot.validation.campagne import Variante, run_id_de  # noqa: E402
from tbot.validation.folds import JOUR_MS, Fold, decouper  # noqa: E402
from tbot.validation.marche_du_fold import paires_du_fold  # noqa: E402

RACINE = Path(__file__).resolve().parent.parent
KLINES = RACINE / "data" / "klines"
GRILLE_GELEE = RACINE / "data" / "grille_gelee.json"
SORTIE = RACINE / "data"

SEUILS_JOURS = 60
PURGE_JOURS = 1
FENETRE_RECORD_PASSE_JOURS = 60
SPREAD_BPS_PASSE = 7.0        # 2 x 10 bps de frais + 7 bps de spread = 0,27 % (S1.3)
EDGE_MINIMAL_PCT = 0.5
TRADES_MINIMUM_MEDIAN = 30
CONCENTRATION_MAX = 0.20

PREFIXE_PASSE = "passe-"
"""Entre dans le `run_id` : passe et campagne partagent un repertoire de bases
sans que l'une relise les trades de l'autre."""

CODE_GAGNANT, CODE_ABSTENTION, CODE_GARDE, CODE_PANNE = 0, 1, 2, 3
"""Quatre issues, distinctes par construction — la convention de `lancer_campagne`.
L'abstention (1) est un RESULTAT, elle laisse le cran d'alpha au registre ; la garde (2)
dit qu'une regle a refuse ; la panne (3) dit que le moteur s'est arrete sans mesurer.
Confondre 1 et 3 ferait relire un crash comme « aucun signal ne passe le critere »."""


def pseudo_fold(fold: Fold) -> Fold:
    """Le fold de mesure, taille ENTIEREMENT dans le train du fold reel.

    Seuils sur les 60 premiers jours, purge d'un jour (> l'horizon maximal de
    12 h de la grille), jeu jusqu'au bout du train. `test_fin` du pseudo-fold
    est `train_fin` du fold reel : le test reel n'est jamais effleure, et c'est
    ce qui autorise la passe a tourner AVANT la campagne sans consommer
    l'echantillon sur lequel celle-ci rendra son verdict.
    """
    minimum_ms = (SEUILS_JOURS + PURGE_JOURS + 1) * JOUR_MS
    duree_ms = fold.train_fin_ms - fold.train_debut_ms
    if duree_ms < minimum_ms:
        raise ValueError(
            f"train de {duree_ms} ms ({duree_ms / JOUR_MS} j) au fold {fold.index} : la "
            f"geometrie ({SEUILS_JOURS} j de seuils, {PURGE_JOURS} j de purge, 1 j de jeu "
            f"au moins) en exige {minimum_ms // JOUR_MS}, et raccourcir la fenetre de "
            "seuils reviendrait a choisir la geometrie apres avoir vu les donnees"
        )
    return Fold(
        fold.index,
        fold.train_debut_ms,
        fold.train_debut_ms + SEUILS_JOURS * JOUR_MS,
        fold.train_debut_ms + (SEUILS_JOURS + PURGE_JOURS) * JOUR_MS,
        fold.train_fin_ms,
    )


def mesurer_couple(racine_bases: Path, prefixe: str, pseudo: Fold, variante: Variante) -> dict:
    """Ce qu'un couple (signal, variante, fold) a produit, lu du LEDGER seul.

    Aucun PnL n'est recalcule ici : `courbe_strategie` est la meme lecture que celle
    dont la campagne tire ses excedents — deux chiffres divergents sur le meme ledger,
    c'est le defaut du legacy. `ts_max` vaut None quand le couple n'a rien trade : une
    absence, jamais un zero qui se comparerait a la frontiere du train.
    """
    chemin_ledger = Path(racine_bases) / "ledger.sqlite"
    run_id = run_id_de(pseudo.index, variante, prefixe)
    rejeu = courbe_strategie(chemin_ledger, run_id, pseudo)
    lignes = Ledger(chemin_ledger, run_id, campagne.CAPITAL_BASE, FEE_BPS_DEFAUT).raw_rows()
    equity, precedent, pnl_par_jour = rejeu.courbe.equity_par_jour, 1.0, {}
    for jour in sorted(equity):
        pnl_par_jour[jour] = equity[jour] - precedent
        precedent = equity[jour]
    return {
        "edges": [e for jour in sorted(rejeu.edges_par_jour) for e in rejeu.edges_par_jour[jour]],
        "pnl_par_jour": pnl_par_jour,
        "n_trades": rejeu.n_trades,
        "ts_max": max((int(ligne["exit_ts_ms"]) for ligne in lignes), default=None),
    }


def agreger(par_couple: dict[tuple, dict]) -> list[dict]:
    """Une ligne par (signal, variante), tous folds confondus.

    L'edge est la moyenne de TOUS les edges concatenes : la ponderation par trade
    est acquise par construction, la ou une moyenne de moyennes par fold donnerait
    le meme poids a un fold de 3 trades qu'a un fold de 300. La concentration porte
    sur les jours de TOUS les folds, en LISTE et non en dictionnaire fusionne : deux
    folds peuvent porter la meme cle de jour. Une ligne sans trade n'a pas d'edge —
    `None`, jamais 0.0, qui se lirait comme une mesure et se comparerait a la barre.
    """
    groupes: dict[tuple[str, str], list[dict]] = {}
    # Tri par la CLE seule : c'est l'ordre de concatenation des edges, donc
    # l'ordre de sommation en virgule flottante, donc la reproductibilite.
    for (signal, variante, _fold), mesure in sorted(par_couple.items(), key=lambda kv: kv[0]):
        groupes.setdefault((signal, variante), []).append(mesure)
    lignes = []
    for (signal, variante), mesures in sorted(groupes.items()):
        edges = [e for m in mesures for e in m["edges"]]
        charges = [abs(v) for m in mesures for v in m["pnl_par_jour"].values()]
        total = sum(charges)
        trades = [m["n_trades"] for m in mesures]
        lignes.append({
            "signal": signal,
            "variante": variante,
            "edge_net_par_trade": sum(edges) / len(edges) if edges else None,
            "mediane_trades_par_fold": statistics.median(trades),
            "concentration": max(charges) / total if total > 0.0 else 0.0,
            "n_trades_total": sum(trades),
            "n_folds": len(mesures),
        })
    return lignes


def passe_le_critere(ligne: dict) -> bool:
    """Les trois conditions, en conjonction. Aucune moyenne entre elles."""
    return (ligne["edge_net_par_trade"] is not None
            and ligne["edge_net_par_trade"] >= EDGE_MINIMAL_PCT
            and ligne["mediane_trades_par_fold"] >= TRADES_MINIMUM_MEDIAN
            and ligne["concentration"] <= CONCENTRATION_MAX)


def meilleur_couple(lignes: list[dict], signal: str) -> dict | None:
    """Le couple qui REPRESENTE le signal : son plus haut edge. None s'il n'a
    jamais trade. A edge egal, le nom de variante tranche — jamais l'ordre
    d'insertion, qui rendrait le verdict dependant du parcours du dictionnaire.
    """
    couples = [x for x in lignes
               if x["signal"] == signal and x["edge_net_par_trade"] is not None]
    if not couples:
        return None
    return sorted(couples, key=lambda x: (-x["edge_net_par_trade"], x["variante"]))[0]


def gagnant(lignes: list[dict]) -> dict | None:
    """Le signal au meilleur « meilleur couple » PARMI ceux qui passent les trois.

    L'ordre compte : on choisit d'abord le representant de chaque signal, on
    filtre ensuite. Filtrer d'abord repecherait un signal par un couple
    secondaire alors que son meilleur couple echoue — c'est-a-dire choisirait
    la variante APRES avoir vu laquelle passe la barre.
    """
    representants = [meilleur_couple(lignes, s) for s in sorted({x["signal"] for x in lignes})]
    admissibles = [x for x in representants if x is not None and passe_le_critere(x)]
    if not admissibles:
        return None
    return sorted(admissibles, key=lambda x: (-x["edge_net_par_trade"], x["signal"]))[0]


def _mesurer_les_signaux(
    racine_klines: Path, folds: list[Fold], variantes: list[Variante], racine_bases: Path,
) -> dict[tuple, dict]:
    """Les 4 signaux x variantes x folds, un pseudo-fold a la fois.

    L'univers du pseudo-fold est arrete AVANT l'armement et servi aux deux :
    l'indice et les seuils se mesurent sur les paires que le moteur tradera.
    """
    horizons = frozenset(v.horizon_ms for v in variantes)
    par_couple: dict[tuple, dict] = {}
    for fold in folds:
        pseudo = pseudo_fold(fold)
        univers = paires_du_fold(racine_klines, pseudo)
        for nom in NOMS_SIGNAUX:
            prefixe = f"{PREFIXE_PASSE}{nom}"
            fabrique = fabrique_du_fold(racine_klines, pseudo, univers, nom,
                                        FENETRE_RECORD_PASSE_JOURS, horizons)
            campagne.executer(racine_klines, [pseudo], variantes, fabrique, racine_bases,
                              univers_par_fold={pseudo.index: univers}, prefixe_run=prefixe)
            for variante in variantes:
                par_couple[(nom, variante.nom, pseudo.index)] = mesurer_couple(
                    racine_bases, prefixe, pseudo, variante)
    return par_couple


def etancheite_par_fold(par_couple: dict[tuple, dict], folds: list[Fold]) -> list[dict]:
    """La preuve d'etancheite, FOLD PAR FOLD — parce que l'invariant est par fold.

    Un `min(train_fin)` global serait FAUX sous folds glissants : le train du fold k
    commence 30k jours plus tard, donc le jeu de son pseudo-fold (jours 61 a 90 de SON
    train) depasse le `train_fin` du fold 0 des k = 1, et la garde tuait la passe reelle
    alors qu'aucune mesure ne fuyait. Les trains de folds differents se chevauchent par
    construction du glissement, et c'est legitime ; ce qui ne l'est pas, c'est qu'une
    mesure sorte du train de SON PROPRE fold. Leve en nommant le fold fautif.
    """
    frontieres = {f.index: f.train_fin_ms for f in folds}
    preuves = []
    for index in sorted(frontieres):
        frontiere = frontieres[index]
        ts_max = max((m["ts_max"] for (_s, _v, k), m in par_couple.items()
                      if k == index and m["ts_max"] is not None), default=None)
        if ts_max is not None and ts_max >= frontiere:
            raise ValueError(
                f"etancheite rompue au fold {index} : dernier horodatage consomme {ts_max} "
                f">= {frontiere}, la frontiere de SON train — la passe aurait vu ce que la "
                "campagne doit juger sur ce fold")
        preuves.append({
            "fold": index, "ts_max": ts_max, "train_fin_ms": frontiere,
            "marge_jours": None if ts_max is None else (frontiere - ts_max) / JOUR_MS})
    return preuves


def executer_la_passe(
    racine_klines: Path, folds: list[Fold], variantes: list[Variante], racine_sortie: Path,
) -> dict:
    """La passe entiere : mesure, agregation, garde d'etancheite, tableau.

    La garde tombe AVANT l'ecriture : un tableau dont l'etancheite n'est pas
    prouvee ne doit pas exister sur le disque, ou il serait lu plus tard comme
    une mesure valide. La passe s'interdit elle-meme.
    """
    folds, variantes = list(folds), list(variantes)
    if not folds:
        raise ValueError("aucun fold : la passe ne departage rien dans le vide")
    if not variantes:
        raise ValueError("aucune variante : la grille gelee est ce que la passe mesure")
    indices = [f.index for f in folds]
    if len(set(indices)) != len(indices):
        raise ValueError(f"index de fold repete dans {indices} : le `run_id` ne porte que "
                         "l'index, deux folds homonymes partageraient leur ledger")
    racine_sortie = Path(racine_sortie)
    bases = racine_sortie / "bases"
    if (bases / "ledger.sqlite").exists():
        raise ValueError(
            f"{bases} porte deja un ledger : les `run_id` de la passe sont stables, et "
            "rejouer la-dedans ajouterait ces trades a ceux de la passe precedente sous le "
            "meme identifiant (n_trades gonfle, mediane faussee). Effacer ce repertoire est "
            "un geste explicite, pas un effet de bord")
    par_couple = _mesurer_les_signaux(racine_klines, folds, variantes, bases)
    lignes = agreger(par_couple)
    absents = set(NOMS_SIGNAUX) - {x["signal"] for x in lignes}
    if absents:
        raise ValueError(f"signaux absents du tableau : {sorted(absents)} — les quatre sont "
                         "rendus, le controle miroir n'est pas optionnel")
    preuves = etancheite_par_fold(par_couple, folds)
    ts_max = max((p["ts_max"] for p in preuves if p["ts_max"] is not None), default=None)
    resultat = {"lignes": lignes, "gagnant": gagnant(lignes), "ts_max_consomme": ts_max,
                "etancheite_par_fold": preuves}
    _ecrire(resultat, racine_sortie)
    return resultat


def _en_texte(valeur) -> str:
    """La valeur telle quelle, jamais arrondie : c'est un edge de 0,4999 lu
    « 0,50 » qui lancerait une campagne que le critere refuse."""
    return "—" if valeur is None else repr(valeur)


def _lignes_du_tableau(lignes: list[dict]) -> list[str]:
    return [
        f"| `{x['signal']}` | `{x['variante']}` | {_en_texte(x['edge_net_par_trade'])} "
        f"| {_en_texte(x['mediane_trades_par_fold'])} | {_en_texte(x['concentration'])} "
        f"| {x['n_trades_total']} | {x['n_folds']} |"
        for x in lignes
    ]


def _preuves_du_tableau(preuves: list[dict]) -> list[str]:
    return [f"| {p['fold']} | {_en_texte(p['ts_max'])} | {p['train_fin_ms']} "
            f"| {_en_texte(p['marge_jours'])} |" for p in preuves]


def _verdict_en_texte(vainqueur: dict | None, lignes: list[dict]) -> list[str]:
    """Le verdict, et l'ABSTENTION consignee AVEC ses chiffres : un « non »
    dont on ne peut pas relire de combien il a manque n'est pas une mesure."""
    if vainqueur is not None:
        return [f"**GAGNANT : `{vainqueur['signal']}`** par sa variante "
                f"`{vainqueur['variante']}` — edge {_en_texte(vainqueur['edge_net_par_trade'])} "
                f"%/trade, mediane {_en_texte(vainqueur['mediane_trades_par_fold'])} "
                f"trades/fold, concentration {_en_texte(vainqueur['concentration'])}.", "",
                "La campagne 1 passera CE signal sur les 5 variantes de la grille gelee."]
    detail = []
    for signal in sorted({x["signal"] for x in lignes}):
        x = meilleur_couple(lignes, signal)
        detail.append(f"- `{signal}` : muet — aucun trade, donc aucun edge a comparer"
                      if x is None else
                      f"- `{signal}` (`{x['variante']}`) : edge "
                      f"{_en_texte(x['edge_net_par_trade'])} %/trade, mediane "
                      f"{_en_texte(x['mediane_trades_par_fold'])} trades/fold, concentration "
                      f"{_en_texte(x['concentration'])}")
    return ["**ABSTENTION** — aucun signal ne passe les trois criteres. Meilleur couple de "
            "chaque signal :", "", *detail, "",
            "Aucune campagne n'est lancee : le cran d'alpha reste au registre."]


def _rendre_tableau(resultat: dict, sha: str) -> str:
    """Le format de `grille_candidate.md` : en-tete, geometrie, preuve
    d'etancheite, tableau brut, verdict. Aucun chiffre n'y est arrondi — la
    seule difference assumee avec `grille_candidate.md`, qui affiche a 4
    decimales : ici, quatre decimales suffisent a masquer le franchissement de
    la barre de 0,5 %/trade dont depend le lancement de la campagne 1."""
    preuves = resultat["etancheite_par_fold"]
    return "\n".join([
        "# Signaux candidats — la passe qui departage, train-only", "",
        f"Geometrie, gelee avant la mesure : pour chaque fold reel, un pseudo-fold "
        f"entierement dans le train — seuils sur train[0;{SEUILS_JOURS} j), purge "
        f"{PURGE_JOURS} j, jeu sur train[{SEUILS_JOURS + PURGE_JOURS} j; fin du train). "
        f"Univers : `paires_du_fold` du pseudo-train. Record d'indice : "
        f"{FENETRE_RECORD_PASSE_JOURS} jours. Cout aller-retour = 0.27 % "
        f"(spread_bps = {SPREAD_BPS_PASSE}). Folds reels : {len(preuves)}.", "",
        "## Preuve d'etancheite — PAR FOLD : dernier ts consomme vs frontiere de SON train", "",
        "Les trains de folds glissants se chevauchent : l'invariant est que la mesure d'un "
        "fold reste dans le train de CE fold, jamais qu'elle reste avant le premier.", "",
        "| Fold reel | ts max consomme (sortie de trade) | train_fin du fold | marge (jours) |",
        "|---|---|---|---|", *_preuves_du_tableau(preuves), "",
        f"ts max consomme, tous folds confondus : "
        f"{_en_texte(resultat['ts_max_consomme'])} — SHA git : {sha}", "",
        "## Critere de lancement, gele AVANT toute mesure", "",
        f"edge >= {EDGE_MINIMAL_PCT} %/trade ET mediane >= {TRADES_MINIMUM_MEDIAN} "
        f"trades/fold ET concentration <= {CONCENTRATION_MAX}.", "",
        "## Tableau brut", "",
        "| Signal | Variante | Edge net %/trade | Mediane trades/fold | Concentration "
        "| Trades totaux | Folds |", "|---|---|---|---|---|---|---|",
        *_lignes_du_tableau(resultat["lignes"]), "", "## Verdict", "",
        *_verdict_en_texte(resultat["gagnant"], resultat["lignes"]), "",
    ])


def _ecrire(resultat: dict, racine_sortie: Path) -> None:
    """Le tableau humain et les donnees brutes, memes chiffres, sans arrondi."""
    sha = sha_git_courant()
    racine_sortie.mkdir(parents=True, exist_ok=True)
    (racine_sortie / "signaux_candidats.md").write_text(_rendre_tableau(resultat, sha))
    (racine_sortie / "signaux_candidats.json").write_text(json.dumps({
        **resultat, "sha_git": sha, "n_folds": len(resultat["etancheite_par_fold"]),
        "geometrie": {"seuils_jours": SEUILS_JOURS, "purge_jours": PURGE_JOURS,
                      "fenetre_record_jours": FENETRE_RECORD_PASSE_JOURS,
                      "spread_bps": SPREAD_BPS_PASSE},
        "critere": {"edge_minimal_pct": EDGE_MINIMAL_PCT,
                    "trades_minimum_median": TRADES_MINIMUM_MEDIAN,
                    "concentration_max": CONCENTRATION_MAX},
    }, indent=2, sort_keys=True))


def main(argv: list[str] | None = None) -> int:
    """La passe en ligne de commande. 0 gagnant, 1 abstention, 2 garde."""
    parseur = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parseur.add_argument("--klines", type=Path, default=KLINES)
    parseur.add_argument("--sortie", type=Path, default=SORTIE)
    parseur.add_argument("--grille", type=Path, default=GRILLE_GELEE)
    parseur.add_argument("--debut-ms", type=int, required=True)
    parseur.add_argument("--fin-ms", type=int, required=True)
    args = parseur.parse_args(argv)
    try:
        variantes = variantes_de_grille(charger_grille(args.grille), SPREAD_BPS_PASSE)
        # L'horizon MAXIMAL dimensionne l'embargo de `decouper` : un embargo
        # taille sur un horizon plus court laisserait le label de fin de train
        # chevaucher le debut du test des folds reels.
        folds = decouper(args.debut_ms, args.fin_ms, max(v.horizon_ms for v in variantes))
        resultat = executer_la_passe(args.klines, folds, variantes, args.sortie)
    except (ValueError, KeyError, FileNotFoundError) as garde:
        print(f"GARDE : {garde}", file=sys.stderr)
        return CODE_GARDE
    except Exception:
        # PANNE TECHNIQUE, code 3. Le moteur partage leve autre chose qu'un ValueError —
        # `JournalSature`, `ReconciliationError`, sqlite3, MemoryError — et sans ce code
        # elles sortaient en 1 par la voie par defaut de l'interpreteur, donc exactement
        # comme une ABSTENTION. Rien n'est avale : la trace complete part sur stderr.
        print("PANNE TECHNIQUE — aucune mesure n'a ete produite :", file=sys.stderr)
        traceback.print_exc()
        return CODE_PANNE
    if resultat["gagnant"] is None:
        print("ABSTENTION : aucun signal ne passe les trois criteres geles.", file=sys.stderr)
        return CODE_ABSTENTION
    print(f"GAGNANT : {resultat['gagnant']['signal']} "
          f"(variante {resultat['gagnant']['variante']})")
    return CODE_GAGNANT


if __name__ == "__main__":
    raise SystemExit(main())
