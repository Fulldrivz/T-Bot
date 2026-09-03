#!/usr/bin/env python3
"""Le Poste : rejouer UN couple (signal x variante) et garder de quoi le VOIR.

Meme moteur, meme geometrie train-only que la passe (pseudo_fold, univers_mesurable,
R = 60) : ce que le poste montre est ce que la passe a mesure. Deux differences, et
deux seulement : les bases SONT gardees (data/visuel/ est fait pour ca), et la sortie
est une page HTML au lieu d'un tableau. L'ecran regarde, il ne touche pas :
lecture seule absolue hors data/visuel/, et la reserve ne s'affiche JAMAIS —
un humain qui la regarde puis dessine un signal la contamine autant qu'un script.
"""

import argparse
import sys
import traceback
from pathlib import Path

import pyarrow.compute as pc
import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.armement_signaux import fabrique_du_fold, univers_mesurable  # noqa: E402
from scripts.decomposition_signaux import mesurer_couple  # noqa: E402
from scripts.excedents_campagne import arbre_git_propre, sha_git_courant  # noqa: E402
from scripts.lancer_campagne import charger_grille, variantes_de_grille  # noqa: E402
from scripts.mesurer_signaux import (  # noqa: E402
    FENETRE_RECORD_PASSE_JOURS,
    K_MAX_PASSE,
    SPREAD_BPS_PASSE,
    pseudo_fold,
)
from scripts.rendu_poste import ecrire_page  # noqa: E402
from tbot.core.costs import FEE_BPS_DEFAUT  # noqa: E402
from tbot.core.ledger import Ledger  # noqa: E402
from tbot.data.colonnes import charger, fenetre  # noqa: E402
from tbot.strategie.signaux import NOMS_SIGNAUX  # noqa: E402
from tbot.validation import campagne  # noqa: E402
from tbot.validation.campagne import Variante, run_id_de  # noqa: E402
from tbot.validation.folds import INTERVALLE_MS, JOUR_MS, Fold, decouper  # noqa: E402
from tbot.validation.marche_du_fold import paires_du_fold  # noqa: E402

RACINE = Path(__file__).resolve().parent.parent
KLINES = RACINE / "data" / "klines"
GRILLE_GELEE = RACINE / "data" / "grille_gelee.json"
SORTIE = RACINE / "data" / "visuel"

LOOKBACK_AFFICHAGE_MINUTES = 1440   # 1 jour de contexte avant la fenetre de jeu
RESERVE_JOURS = 180
"""La tranche scellee du S9, identique au defaut de `folds.decouper` et a la
constante de `gardes_campagne`. Ici elle borne ce qui peut etre DESSINE."""

SIGNAL_DEFAUT = "creux_de_marche"
VARIANTE_DEFAUT = "12h-tp8-1c1"

CHAMPS_TRADE = ("pair", "qty", "entry_px", "notional", "entry_ts_ms",
                "exit_px", "exit_ts_ms", "exit_reason", "pnl")
"""Les colonnes du ledger recopiees TELLES QUELLES dans la page. Aucune n'est
derivee : un ecran qui recalcule peut diverger du ledger, et c'est le defaut du
legacy (quatre sommes de PnL divergentes) porte a l'ecran."""

CODE_PAGE, CODE_GARDE, CODE_PANNE = 0, 2, 3
"""Trois issues distinctes. La garde (2) dit qu'une regle a refuse — reserve,
repertoire existant, signal ou variante inconnus ; la panne (3) dit que le moteur
s'est arrete sans rien produire. Les confondre ferait relire un crash comme un refus."""


def _bornes_du_fichier(chemin: Path) -> tuple[int, int]:
    """Premier et dernier `open_time_ms` d'un parquet, par ses statistiques de
    groupe de lignes si elles existent, par lecture de la colonne sinon.

    Les statistiques rendent les bornes en quelques millisecondes la ou relire
    107 millions d'horodatages en couterait dix secondes. Quand elles manquent,
    on LIT — jamais de borne de repli, qui ferait passer une fenetre non bornee
    pour une fenetre bornee.
    """
    metadonnees = pq.ParquetFile(chemin).metadata
    colonne = metadonnees.schema.names.index("open_time_ms")
    stats = [metadonnees.row_group(g).column(colonne).statistics
             for g in range(metadonnees.num_row_groups)]
    if not stats or any(s is None for s in stats):
        table = pq.read_table(chemin, columns=["open_time_ms"])["open_time_ms"]
        return int(pc.min(table).as_py()), int(pc.max(table).as_py())
    return min(int(s.min) for s in stats), max(int(s.max) for s in stats)


def _bornes_du_magasin(racine_klines: Path) -> tuple[int, int]:
    """Le premier et le dernier horodatage du magasin ENTIER."""
    fichiers = sorted(Path(racine_klines).glob("*.parquet"))
    if not fichiers:
        raise FileNotFoundError(
            f"aucune paire stockee sous {racine_klines} : sans dernier horodatage, la "
            "frontiere de reserve ne se calcule pas, et une page tracee sans elle "
            "afficherait peut-etre l'echantillon scelle")
    bornes = [_bornes_du_fichier(f) for f in fichiers]
    return min(b[0] for b in bornes), max(b[1] for b in bornes)


def frontiere_reserve(racine_klines: Path) -> int:
    """Dernier horodatage GLOBAL du magasin moins 180 jours. Rien au-dela ne se
    dessine : la reserve est scellee pour que les hypotheses ne s'y forment pas."""
    return _bornes_du_magasin(racine_klines)[1] - RESERVE_JOURS * JOUR_MS


def fenetre_reelle(racine_klines: Path) -> tuple[int, int]:
    """La fenetre couverte par le magasin : [premier horodatage ; derniere barre close).

    C'est ce que la CLI decoupe par defaut, donc ce qui donne les MEMES folds que
    la passe reelle sur le meme magasin.
    """
    premier, dernier = _bornes_du_magasin(racine_klines)
    return premier, dernier + INTERVALLE_MS


def _refus_prealables(
    racine_klines: Path, fold_reel: Fold, nom_signal: str, nom_variante: str,
    grille: dict, racine_visuel: Path,
) -> tuple[Fold, Variante, Path]:
    """Tout ce qui doit tomber AVANT qu'une seule bougie soit chargee.

    Quatre refus : signal hors `NOMS_SIGNAUX`, variante absente de la grille gelee,
    fenetre de jeu qui mord la reserve, repertoire de bases deja present. Le dernier
    est oppose ICI et non apres la construction de la fabrique : il ne depend
    d'aucun calcul, et le faire tomber plus tard ferait payer une minute de
    chargement pour un refus connu d'avance. Rend (pseudo-fold, variante, bases).
    """
    if nom_signal not in NOMS_SIGNAUX:
        raise ValueError(f"signal inconnu : {nom_signal!r} (attendus : {NOMS_SIGNAUX}) — "
                         "l'interface est close, le poste n'invente pas de strategie")
    variantes = {v.nom: v for v in variantes_de_grille(grille, SPREAD_BPS_PASSE)}
    if nom_variante not in variantes:
        raise ValueError(f"variante inconnue : {nom_variante!r} — la grille gelee porte "
                         f"{sorted(variantes)}, et le poste ne joue que ce qui est gele")
    pseudo = pseudo_fold(fold_reel)
    frontiere = frontiere_reserve(racine_klines)
    if pseudo.test_fin_ms > frontiere:
        raise ValueError(
            f"la fenetre de jeu du fold {pseudo.index} finit a {pseudo.test_fin_ms}, au-dela "
            f"de la frontiere de reserve {frontiere} (dernier horodatage global moins "
            f"{RESERVE_JOURS} jours) — la reserve ne s'affiche jamais : un humain qui la "
            "regarde puis dessine un signal la contamine autant qu'un script")
    bases = Path(racine_visuel) / f"fold{pseudo.index}-{nom_signal}-{nom_variante}"
    if bases.exists():
        raise ValueError(
            f"{bases} existe deja : le poste ecrit dans un repertoire NEUF et le GARDE ; un "
            "residu ferait relire les trades d'un rejeu precedent sous les memes run_id. "
            f"Supprimer {bases} pour rejouer.")
    return pseudo, variantes[nom_variante], bases


def _bougies(racine_klines: Path, pair: str, pseudo: Fold) -> list[dict]:
    """Les bougies AFFICHABLES d'une paire : le jeu, precede d'un lookback borne.

    `time` est en SECONDES epoch — exigence de lightweight-charts — et rien ne
    depasse `test_fin_ms` : le contexte s'etend vers le PASSE, jamais vers la
    reserve. Aucune valeur n'est arrondie a l'ecriture.
    """
    debut_ms = pseudo.test_debut_ms - LOOKBACK_AFFICHAGE_MINUTES * 60_000
    colonnes = fenetre(charger(racine_klines, pair), debut_ms, pseudo.test_fin_ms)
    return [{"time": int(t) // 1000, "open": float(o), "high": float(h),
             "low": float(b), "close": float(c), "volume": float(v)}
            for t, o, h, b, c, v in zip(
                colonnes.open_time_ms, colonnes.open, colonnes.high,
                colonnes.low, colonnes.close, colonnes.volume, strict=True)]


def _equity(lignes: list[dict]) -> list[dict]:
    """Le PnL realise CUMULE, aux instants de sortie.

    Les lignes arrivent triees par `decision_id` — donc par paire, puis par instant
    d'entree. Un cumul dans cet ordre ne serait pas une equity : la valeur portee
    par un point doit etre le PnL realise A CET INSTANT, ce qui impose l'ordre
    chronologique des sorties (spec S5 du poste : « PnL cumule aux instants de
    sortie »). Le `decision_id` reste le departage a horodatage egal, donc l'ordre
    de sommation est total et deterministe. Deux trades sortis a la MEME minute ne
    rendent qu'un point — celui qui porte le cumul apres les deux : lightweight-charts
    refuse deux points au meme instant, et en garder deux perdrait le premier.
    """
    cumul, points = 0.0, {}
    for ligne in sorted(lignes, key=lambda x: (int(x["exit_ts_ms"]), x["decision_id"])):
        cumul += float(ligne["pnl"])
        points[int(ligne["exit_ts_ms"]) // 1000] = cumul
    return [{"time": t, "value": v} for t, v in sorted(points.items())]


def _agregats(lignes: list[dict], mesure: dict) -> dict:
    """Les trois chiffres de l'en-tete, lus du LEDGER seul.

    `edge_moyen_pct` est la moyenne des edges que `courbe_strategie` a deja ranges
    par jour — la statistique EXACTE du critere de la passe, pas une seconde
    definition. Il vaut `None` sans trade : une absence, jamais un zero qui se
    lirait comme une mesure.
    """
    edges = mesure["edges"]
    return {"n_trades": mesure["n_trades"],
            "pnl_net_total": sum(float(ligne["pnl"]) for ligne in lignes),
            "edge_moyen_pct": sum(edges) / len(edges) if edges else None}


def _identite(pseudo: Fold, nom_signal: str, variante: Variante, grille: dict) -> dict:
    """De quoi la page parle : couple, fold, fenetre de jeu, gel, code execute.

    AUCUNE horloge murale : deux rendus du meme ledger doivent etre sha-identiques,
    et une date de generation les separerait a chaque seconde. La fenetre est une
    LISTE et non un tuple — le dict n'a qu'un consommateur, `json.dumps`, et un
    tuple ferait diverger l'aller-retour JSON de la valeur d'origine.
    """
    return {"signal": nom_signal, "variante": variante.nom, "fold": pseudo.index,
            "fenetre": [pseudo.test_debut_ms, pseudo.test_fin_ms],
            "hash_gel": grille["hash_gel"], "sha_git": sha_git_courant(),
            "arbre_propre": arbre_git_propre()}


def rejouer_et_garder(
    racine_klines: Path, fold_reel: Fold, nom_signal: str, nom_variante: str,
    grille: dict, racine_visuel: Path,
) -> dict:
    """Rejoue le couple sur le pseudo-fold, GARDE les bases, rend de quoi dessiner.

    Le moteur, l'univers et la geometrie sont ceux de la passe, au bit pres : meme
    `fabrique_du_fold`, meme `univers_mesurable`, meme `k_max`, meme cout. La seule
    difference assumee est la retention — `data/visuel/` existe pour ca, et il n'y a
    donc AUCUN `rmtree` ici. Le retour du moteur est croise avec le ledger relu
    (`mesurer_couple`) avant qu'un seul chiffre ne parte a l'ecran : un cablage
    casse se lirait sinon comme un couple muet.
    """
    racine_klines = Path(racine_klines)
    pseudo, variante, bases = _refus_prealables(
        racine_klines, fold_reel, nom_signal, nom_variante, grille, racine_visuel)
    univers, ecartees = univers_mesurable(
        racine_klines, pseudo, paires_du_fold(racine_klines, pseudo))
    if not univers:
        raise ValueError(
            f"univers vide au fold {pseudo.index} apres le filtre de mesurabilite : "
            f"{len(ecartees)} paire(s) ecartee(s), aucune ne porte de seuil mesurable — "
            "il n'y a rien a rejouer, donc rien a montrer")
    prefixe = f"poste-{nom_signal}"
    fabrique = fabrique_du_fold(racine_klines, pseudo, univers, nom_signal,
                               FENETRE_RECORD_PASSE_JOURS, frozenset({variante.horizon_ms}))
    resultats = campagne.executer(
        racine_klines, [pseudo], [variante], fabrique, bases, k_max=K_MAX_PASSE,
        univers_par_fold={pseudo.index: univers}, prefixe_run=prefixe)
    mesure = mesurer_couple(bases, prefixe, pseudo, variante,
                            resultats[variante.nom][pseudo.index])
    ledger = Ledger(bases / "ledger.sqlite", run_id_de(pseudo.index, variante, prefixe),
                    campagne.CAPITAL_BASE, FEE_BPS_DEFAUT)
    try:
        lignes = ledger.raw_rows()
    finally:
        # Les bases sont GARDEES, mais la connexion ne l'est pas : une base laissee
        # ouverte remet au ramasse-miettes l'heure a laquelle le fichier est rendu.
        ledger.close()
    tradees = [p for p in univers if any(ligne["pair"] == p for ligne in lignes)]
    return {
        "identite": _identite(pseudo, nom_signal, variante, grille),
        # L'ordre des cles est celui de l'univers, donc du VOLUME du train : c'est
        # lui qui decide quelles paires sont servies quand k_max borne la capacite,
        # et les onglets de la page le montrent tel quel.
        "par_paire": {p: {"candles": _bougies(racine_klines, p, pseudo),
                          "trades": [{c: ligne[c] for c in CHAMPS_TRADE}
                                     for ligne in lignes if ligne["pair"] == p]}
                      for p in tradees},
        "equity": _equity(lignes),
        "agregats": _agregats(lignes, mesure),
    }


def _fold_choisi(folds: list[Fold], index: int | None) -> Fold:
    """Le fold demande, ou le PLUS RECENT. Un index hors decoupage leve en nommant
    ceux qui existent : un repli silencieux montrerait un autre fold que celui
    demande, et l'operateur croirait voir ce qu'il a nomme."""
    if not folds:
        raise ValueError("aucun fold : la fenetre disponible ne laisse rien une fois la "
                         "reserve retiree — il n'y a pas de couple a rejouer")
    if index is None:
        return folds[-1]
    par_index = {f.index: f for f in folds}
    if index not in par_index:
        raise ValueError(f"fold {index} hors du decoupage, qui porte {sorted(par_index)}")
    return par_index[index]


def _fenetre_demandee(args: argparse.Namespace) -> tuple[int, int]:
    """La fenetre a decouper : celle du magasin, ou celle qu'on declare ENTIEREMENT."""
    if (args.debut_ms is None) != (args.fin_ms is None):
        raise ValueError("--debut-ms et --fin-ms vont ensemble : une seule des deux bornes "
                         "melangerait une borne declaree et une borne deduite du magasin")
    if args.debut_ms is None:
        return fenetre_reelle(args.klines)
    return args.debut_ms, args.fin_ms


def _parseur() -> argparse.ArgumentParser:
    parseur = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parseur.add_argument("--signal", default=SIGNAL_DEFAUT)
    parseur.add_argument("--variante", default=VARIANTE_DEFAUT)
    parseur.add_argument("--fold", type=int, default=None)
    parseur.add_argument("--debut-ms", type=int, default=None)
    parseur.add_argument("--fin-ms", type=int, default=None)
    parseur.add_argument("--klines", type=Path, default=KLINES)
    parseur.add_argument("--sortie", type=Path, default=SORTIE)
    parseur.add_argument("--grille", type=Path, default=GRILLE_GELEE)
    return parseur


def main(argv: list[str] | None = None) -> int:
    """Le poste en ligne de commande. 0 page ecrite, 2 garde, 3 panne."""
    args = _parseur().parse_args(argv)
    try:
        grille = charger_grille(args.grille)
        debut_ms, fin_ms = _fenetre_demandee(args)
        variantes = variantes_de_grille(grille, SPREAD_BPS_PASSE)
        # L'horizon MAXIMAL de la grille dimensionne l'embargo, comme a la passe :
        # un horizon plus court donnerait un AUTRE decoupage que celui mesure.
        folds = decouper(debut_ms, fin_ms, max(v.horizon_ms for v in variantes))
        fold = _fold_choisi(folds, args.fold)
        donnees = rejouer_et_garder(args.klines, fold, args.signal, args.variante,
                                    grille, args.sortie)
        chemin = Path(args.sortie) / (
            f"poste_{args.signal}_{args.variante}_fold{fold.index}.html")
        ecrire_page(donnees, chemin)
    except (ValueError, KeyError, FileNotFoundError) as garde:
        print(f"GARDE : {garde}", file=sys.stderr)
        return CODE_GARDE
    except Exception:
        # PANNE TECHNIQUE, code 3 : le moteur partage leve autre chose qu'un
        # ValueError — JournalSature, ReconciliationError, sqlite3, MemoryError.
        # Rien n'est avale : la trace complete part sur stderr.
        print("PANNE TECHNIQUE — aucune page n'a ete produite :", file=sys.stderr)
        traceback.print_exc()
        return CODE_PANNE
    agregats = donnees["agregats"]
    print(f"Page : {chemin}")
    print(f"Bases gardees : {Path(args.sortie)}/"
          f"fold{fold.index}-{args.signal}-{args.variante}")
    print(f"Agregats du ledger : n_trades={agregats['n_trades']} "
          f"pnl_net_total={agregats['pnl_net_total']} "
          f"edge_moyen_pct={agregats['edge_moyen_pct']}")
    return CODE_PAGE


if __name__ == "__main__":
    raise SystemExit(main())
