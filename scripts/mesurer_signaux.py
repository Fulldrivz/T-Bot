#!/usr/bin/env python3
"""La passe qui departage les signaux d'un jeu declare — train-only, meme moteur
que la campagne.

Geometrie : seuils sur train[0;60j), purge 1 j, jeu sur train[61j;90j). Les
seuils viennent du passe du jeu, comme en campagne. La passe REUTILISE
`campagne.executer` : mesure et campagne partagent le moteur au bit pres (S7.1).

Critere de lancement, gele par la spec AVANT toute mesure : le gagnant est le
SIGNAL dont le meilleur couple (signal x variante) a le plus haut edge net par
trade agrege, ET ce couple satisfait : edge >= 0,5 %/trade, mediane >= 30
trades/fold, concentration <= 20 %. Sinon : ABSTENTION, consignee, code 1 —
le cran d'alpha reste au registre. La campagne, elle, passera le signal gagnant
sur LES 5 VARIANTES de la grille gelee entiere.

Le journal contrefactuel n'est PAS retenu par la passe, et c'est un choix, pas un
oubli. Il est retenu pour les CAMPAGNES : 48 couples, regime sature, et c'est le
verdict qui engage de l'argent. La passe n°3 compte 450 couples (6 signaux x 5
variantes x 15 folds) et tourne, elle, au regime SATURE — a la difference des
passes n°1 et n°2, dont les signaux d'indice ne tiraient que les jours de record :
un signal TRANSVERSAL elit ses B paires CHAQUE JOUR, donc `k_max` se remplit et
les paires non elues ecrivent leur ligne de rejet a chaque barre. Le majorant
structurel ne bouge pas — chacune des 60 paires une ligne par barre — mais il est
desormais APPROCHE au lieu d'etre lointain : 2,5 M lignes par
couple au maximum structurel, 359 o la ligne, 11,46 Go par fold, ~172 Go projetes
pour 15 folds contre 50 Go de disque et un plafond de 10 Go par journal (mesure de
la tache 9 : mort en `JournalSature` au 19e couple du fold 0).
La passe ne LIT jamais son journal — ses metriques viennent du ledger seul, via
`courbe_strategie`. Chaque couple (fold, signal) recoit donc un repertoire de bases
NEUF, ses metriques sont extraites, et le repertoire est SUPPRIME avant le suivant :
le pic disque vaut un seul couple (~4,5 Go au pire signal). Ce que la retention
d'audit garantissait ici est remplace par la REPRODUCTIBILITE : le determinisme est
prouve par sha, donc re-executer la passe regenere tout a l'identique — et par la
DECOMPOSITION que `decomposition_signaux` extrait de chaque couple avant la
suppression, sans laquelle re-executer restait le seul moyen de savoir sur combien
de paires et de jours de marche un agregat repose.

`decomposition_signaux` porte la lecture d'un couple au ledger ; ce module garde la
DECISION — l'agregation, le critere gele, le representant de chaque signal, le
gagnant et les gardes.
"""

import argparse
import shutil
import statistics
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.armement_signaux import fabrique_du_fold, univers_mesurable  # noqa: E402
from scripts.decomposition_signaux import (  # noqa: E402
    cumul_par_paire,
    mesurer_couple,
    par_fold,
)
from scripts.jeu_de_passe import (  # noqa: E402
    SIGNAUX_PASSE,
    preambule_de_selection,
)
from scripts.lancer_campagne import charger_grille, variantes_de_grille  # noqa: E402
from scripts.rapport_signaux import Identite, ecrire  # noqa: E402
from tbot.validation import campagne  # noqa: E402
from tbot.validation.campagne import Variante  # noqa: E402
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
K_MAX_PASSE = 3
"""Positions simultanees TOUTES PAIRES, le regime sous lequel les signaux du jeu sont
compares. Il valait deja 3 — le defaut de `campagne.executer` — mais la passe ne le
NOMMAIT pas, alors que `lancer_campagne` expose `--k-max` : rien ne liait le regime de
capacite de la comparaison a celui sous lequel le gagnant serait arme. Or il decide qui
est trade : les paires sont servies dans l'ordre de volume et la capacite s'epuise au
3e creneau, donc un `--k-max` different au lancement invaliderait la selection. Passe
explicitement au moteur et consigne au tableau.

A la passe n°3 il porte un SECOND role, et c'est le meme nombre a dessein : il est
le B des signaux transversaux, le nombre de paires elues chaque jour (spec SP7 §2).
On elit autant qu'on peut tenir — un B superieur a `k_max` ferait tirer des paires
que le portefeuille refuserait, un B inferieur laisserait des creneaux vides. Les
deux valeurs viennent donc de CETTE constante, transmise a `fabrique_du_fold` comme
au moteur ; les separer ferait mesurer une selection que la capacite dement."""
EDGE_MINIMAL_PCT = 0.5
TRADES_MINIMUM_MEDIAN = 30
CONCENTRATION_MAX = 0.20

GEOMETRIE = {"seuils_jours": SEUILS_JOURS, "purge_jours": PURGE_JOURS,
             "fenetre_record_jours": FENETRE_RECORD_PASSE_JOURS,
             "k_max": K_MAX_PASSE, "spread_bps": SPREAD_BPS_PASSE}
CRITERE = {"edge_minimal_pct": EDGE_MINIMAL_PCT,
           "trades_minimum_median": TRADES_MINIMUM_MEDIAN,
           "concentration_max": CONCENTRATION_MAX}
"""Ce que la passe consigne d'elle-meme, mesure et rapport lisant LA MEME source :
un tableau qui annoncerait une autre geometrie que celle mesuree serait un faux."""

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


def agreger(par_couple: dict[tuple, dict]) -> list[dict]:
    """Une ligne par (signal, variante), tous folds confondus, ET sa decomposition.

    L'edge est la moyenne de TOUS les edges concatenes : la ponderation par trade
    est acquise par construction, la ou une moyenne de moyennes par fold donnerait
    le meme poids a un fold de 3 trades qu'a un fold de 300. La concentration porte
    sur les jours de TOUS les folds, en LISTE et non en dictionnaire fusionne : deux
    folds peuvent porter la meme cle de jour. Une ligne sans trade n'a pas d'edge —
    `None`, jamais 0.0, qui se lirait comme une mesure et se comparerait a la barre.

    Les agregats seuls ne suffisaient pas : un artefact de decision doit etre
    auditable SANS re-calcul, et le tableau precedent n'ecrivait que sept scalaires
    par ligne. `par_fold`, `trades_par_paire` et `jours_avec_trade` accompagnent
    donc chaque ligne — ils disent sur combien de paires et de journees de marche
    reposent reellement les trades comptes, ce qu'un `n_trades_total` de 219 ne dit
    pas quand ces 219 tirages viennent de 3 paires et de 30 jours.
    """
    groupes: dict[tuple[str, str], list[tuple[int, dict]]] = {}
    # Tri par la CLE seule : c'est l'ordre de concatenation des edges, donc
    # l'ordre de sommation en virgule flottante, donc la reproductibilite.
    for (signal, variante, fold), mesure in sorted(par_couple.items(), key=lambda kv: kv[0]):
        groupes.setdefault((signal, variante), []).append((fold, mesure))
    lignes = []
    for (signal, variante), couples in sorted(groupes.items()):
        mesures = [m for _index, m in couples]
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
            "jours_avec_trade": sum(m["jours_avec_trade"] for m in mesures),
            "trades_par_paire": cumul_par_paire(mesures),
            "par_fold": par_fold(couples),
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


def _univers_par_fold(
    racine_klines: Path, folds: list[Fold],
) -> tuple[dict[int, list[str]], list[dict]]:
    """Un univers filtre par pseudo-fold, et la disclosure qui l'accompagne.

    Un univers VIDE apres filtrage arrete la passe en nommant le fold : il ne porte
    aucun seuil mesurable, et le taire ferait juger le jeu entier sur rien.
    """
    univers: dict[int, list[str]] = {}
    exclusions: list[dict] = []
    for fold in folds:
        pseudo = pseudo_fold(fold)
        retenues, ecartees = univers_mesurable(
            racine_klines, pseudo, paires_du_fold(racine_klines, pseudo))
        if not retenues:
            raise ValueError(
                f"univers vide au fold {fold.index} apres le filtre de mesurabilite : "
                f"{len(ecartees)} paire(s) ecartee(s), aucune ne porte de seuil mesurable "
                "sur sa fenetre de seuils")
        univers[pseudo.index] = retenues
        exclusions.append({"fold": pseudo.index, "ecartees": ecartees})
    return univers, exclusions


def _mesurer_les_signaux(
    racine_klines: Path, folds: list[Fold], variantes: list[Variante], racine_bases: Path,
    univers_par_fold: dict[int, list[str]],
) -> dict[tuple, dict]:
    """Les signaux DU JEU x variantes x folds, un couple (fold, signal) a la fois.

    Chaque couple recoit un repertoire de bases NEUF et le rend AUSSITOT : ses
    metriques extraites, le repertoire est supprime avant le couple suivant. Le
    pic disque vaut un seul couple au lieu des ~172 Go que la passe accumulait
    (doctrine de retention : docstring du module). L'univers arrive DEJA filtre
    de ses paires non mesurables et sert a TOUS les signaux comme au moteur :
    l'indice et les seuils se mesurent sur les paires que le moteur tradera.
    """
    horizons = frozenset(v.horizon_ms for v in variantes)
    par_couple: dict[tuple, dict] = {}
    for fold in folds:
        pseudo = pseudo_fold(fold)
        univers = univers_par_fold[pseudo.index]
        for nom in SIGNAUX_PASSE:
            prefixe, bases = f"{PREFIXE_PASSE}{nom}", racine_bases / f"fold{pseudo.index}-{nom}"
            if bases.exists():
                raise ValueError(
                    f"{bases} existe deja : la passe ecrit dans un repertoire NEUF par couple "
                    "et le supprime ensuite ; un residu ferait relire les trades d'une passe "
                    "precedente sous les memes run_id (n_trades gonfle, mediane faussee)")
            # B = K_MAX_PASSE, la MEME capacite que celle passee au moteur trois
            # lignes plus bas : les signaux transversaux elisent autant de paires
            # que le portefeuille peut en tenir sous le regime de la comparaison.
            fabrique = fabrique_du_fold(racine_klines, pseudo, univers, nom,
                                        FENETRE_RECORD_PASSE_JOURS, horizons, K_MAX_PASSE)
            # Le retour du moteur n'est PAS jete : il est croise avec la lecture
            # du ledger, couple par couple, dans `mesurer_couple`.
            resultats = campagne.executer(
                racine_klines, [pseudo], variantes, fabrique, bases, k_max=K_MAX_PASSE,
                univers_par_fold={pseudo.index: univers}, prefixe_run=prefixe)
            for variante in variantes:
                par_couple[(nom, variante.nom, pseudo.index)] = mesurer_couple(
                    bases, prefixe, pseudo, variante, resultats[variante.nom][pseudo.index])
            shutil.rmtree(bases)      # tout est extrait : le journal a fini son office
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
    identite: Identite,
) -> dict:
    """La passe entiere : mesure, agregation, garde d'etancheite, tableau.

    La garde tombe AVANT l'ecriture : un tableau dont l'etancheite n'est pas
    prouvee ne doit pas exister sur le disque, ou il serait lu plus tard comme
    une mesure valide. La passe s'interdit elle-meme.

    `identite` — fenetre declaree et hash de gel de la grille — n'est pas
    optionnelle : c'est elle qui nomme le livrable et qui le rend re-identifiable.
    Un tableau anonyme ne peut etre ni rejoue ni oppose a un autre.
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
    univers, exclusions = _univers_par_fold(racine_klines, folds)
    par_couple = _mesurer_les_signaux(racine_klines, folds, variantes,
                                      racine_sortie / "bases", univers)
    lignes = agreger(par_couple)
    absents = set(SIGNAUX_PASSE) - {x["signal"] for x in lignes}
    if absents:
        raise ValueError(f"signaux absents du tableau : {sorted(absents)} — les "
                         f"{len(SIGNAUX_PASSE)} du jeu declare sont rendus, et le controle "
                         "miroir n'est pas optionnel")
    preuves = etancheite_par_fold(par_couple, folds)
    ts_max = max((p["ts_max"] for p in preuves if p["ts_max"] is not None), default=None)
    resultat = {"lignes": lignes, "gagnant": gagnant(lignes), "ts_max_consomme": ts_max,
                "etancheite_par_fold": preuves, "paires_ecartees_par_fold": exclusions}
    representants = {s: meilleur_couple(lignes, s) for s in sorted({x["signal"] for x in lignes})}
    ecrire(resultat, racine_sortie, GEOMETRIE, CRITERE, representants, identite,
           preambule_de_selection(len(SIGNAUX_PASSE) * len(variantes)))
    return resultat


def main(argv: list[str] | None = None) -> int:
    """La passe en ligne de commande. 0 gagnant, 1 abstention, 2 garde, 3 panne."""
    parseur = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parseur.add_argument("--klines", type=Path, default=KLINES)
    parseur.add_argument("--sortie", type=Path, default=SORTIE)
    parseur.add_argument("--grille", type=Path, default=GRILLE_GELEE)
    parseur.add_argument("--debut-ms", type=int, required=True)
    parseur.add_argument("--fin-ms", type=int, required=True)
    args = parseur.parse_args(argv)
    try:
        grille = charger_grille(args.grille)
        variantes = variantes_de_grille(grille, SPREAD_BPS_PASSE)
        # L'horizon MAXIMAL dimensionne l'embargo de `decouper` : un embargo
        # taille sur un horizon plus court laisserait le label de fin de train
        # chevaucher le debut du test des folds reels.
        folds = decouper(args.debut_ms, args.fin_ms, max(v.horizon_ms for v in variantes))
        identite = Identite(args.debut_ms, args.fin_ms, grille["hash_gel"])
        resultat = executer_la_passe(args.klines, folds, variantes, args.sortie, identite)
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
