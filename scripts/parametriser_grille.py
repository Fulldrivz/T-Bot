#!/usr/bin/env python3
"""La passe de MESURE qui gele la grille de la campagne.

Une grille gelee par raisonnement fige l'axe qui ne discrimine pas. Le design initial
l'avait fait : entre 12 h et 3 j, 5 % des trades separent les deux horizons (455,7 contre
448,0 par 30 jours), tandis que l'echelle de barriere — retiree au motif qu'elle serait
« deja couverte » — fait passer de 448,0 a 110,5 trades. Ce script ne raisonne pas : il
balaie {1 h, 4 h, 12 h, 3 j} x {2 %, 3 %, 5 %, 8 %} x {2:1, 1:1} et rend le tableau.

Trois regles gelees ici :

  - **La reserve n'est jamais vue.** Les `JOURS_RESERVE` derniers jours de CHAQUE paire
    sont scelles pour le verdict final : choisir la grille en ayant vu les donnees qui
    doivent la juger, c'est se donner le resultat. `tronquer_hors_reserve` coupe avant
    toute mesure, et le tableau publie le dernier horodatage mesure a cote du dernier
    horodatage disponible.
  - **L'echantillon de paires ne se choisit pas sur le marche.** Ordre par sha256 du nom,
    correle ni a la liquidite ni au rendement : trier par le volume d'aujourd'hui vaudrait
    +15,3 %/an d'information du futur (mesure dans `tbot/data/volume.py`), et l'ordre
    alphabetique concentrerait l'echantillon sur les prefixes numeriques.
  - **Le gel est un geste humain** : le script s'arrete au tableau, et c'est l'operateur
    qui lit, choisit 4 a 6 variantes, et lance `--geler`.

La contrainte de la spec parente — TP >= 2 % ET SL >= 2 x p75(|r|) — est SIGNALEE
(`stop_sous_le_bruit`) et jamais contournee : a 12 h, la tenir sous un rapport 2:1
demanderait un TP de 18,9 %, hors grille, et choisir en silence laquelle des deux
relacher serait le contournement.
"""

import argparse
import hashlib
import json
import math
import statistics
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tbot.core.costs import PLANCHER_COUT_PCT  # noqa: E402
from tbot.core.types import Candle  # noqa: E402
from tbot.data.colonnes import PaireColonnes, charger, fenetre  # noqa: E402
from tbot.engine.barrieres import SORTIE_SL, SORTIE_TP, Barrieres, evaluer  # noqa: E402
from tbot.validation.campagne import effet_minimal_detectable  # noqa: E402
from tbot.validation.registre import ALPHA_TOTAL, hash_gel, hash_grille  # noqa: E402

MS_PAR_JOUR = 86_400_000
JOURS_RESERVE = 180
"""Tranche scellee en fin de serie de CHAQUE paire, reservee au verdict final."""
JOURS_MESURE = 90
"""Fenetre de mesure, immediatement AVANT la reserve, bornee volontairement : 90 jours de
bougies 1 minute font ~129 600 barres/paire, ~41 M evaluations de barrieres pour 10 paires
x 32 combinaisons."""

SORTIE_HORIZON = "horizon"
"""Meme libelle que `campagne._fermer_les_touchees` : ni un TP ni un SL."""

HORIZONS_MS = {"1h": 3600_000, "4h": 4 * 3600_000, "12h": 12 * 3600_000, "3j": 72 * 3600_000}
ECHELLES_TP_PCT = (2.0, 3.0, 5.0, 8.0)
"""Du plancher S7.6 (TP >= 2 %) a 8 % : CET axe fait varier le nombre de trades x4."""
RAPPORTS = {"2:1": 2.0, "1:1": 1.0}
"""TP:SL. `sl_pct = tp_pct / rapport`."""

ALPHA_MESURE = ALPHA_TOTAL * 0.5
"""alpha de la COLONNE INDICATIVE du tableau, PAS celui de la campagne.

Le lanceur lit son alpha DU REGISTRE, et le registre exige une declaration de gel avant
tout run : la premiere campagne tourne donc a 0,0125, jamais a 0,025. L'effet detectable
affiche ici est optimiste d'un cran, et le marquage sous-puissante peut BASCULER entre ce
tableau et le lancement — mesure a sigma = 1,341 et n = 80 : 0,4622 ici contre 0,5007 au
lanceur, de part et d'autre d'une porte economique a 0,5. Lire cette colonne comme un
ordre de grandeur, jamais comme le verdict de puissance."""
MINIMUM_TRADES = 2
"""Sous deux trades il n'y a pas d'ecart-type : la mesure leve."""

RACINE = Path(__file__).resolve().parent.parent / "data" / "klines"
TABLEAU = RACINE.parent / "grille_candidate.md"
GRILLE_GELEE = RACINE.parent / "grille_gelee.json"
MESURES = RACINE.parent / "grille_mesures.json"
"""Les agregats EXACTS de la passe, sans arrondi : c'est ce que `--geler` scelle dans le
document gele, plutot que le tableau arrondi a 4 decimales."""

ENTETE = (
    "| Combinaison | Horizon | TP % | SL % | Rapport | Trades mesures | Trades / 30 j | % TP "
    "| % SL | % time-stop | Sigma nette % | Edge min. detectable % | p75 bruit % "
    "| Stop sous le bruit |", "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")


@dataclass(frozen=True, slots=True)
class Combinaison:
    """Un point de la grille candidate. `nom` est la cle passee a `--geler`."""

    nom: str
    horizon: str
    horizon_ms: int
    rapport: str
    barrieres: Barrieres

    def en_variante(self) -> dict:
        """Forme canonique consommee par `hash_grille`, sans arrondi."""
        return {"nom": self.nom, "horizon_ms": self.horizon_ms,
                "tp_pct": self.barrieres.tp_pct, "sl_pct": self.barrieres.sl_pct}


def grille_a_balayer() -> list[Combinaison]:
    """Les 32 combinaisons balayees. Aucune n'est privilegiee a priori."""
    return [
        Combinaison(
            nom=f"{horizon}-tp{tp:g}-{rapport.replace(':', 'c')}", horizon=horizon,
            horizon_ms=horizon_ms, rapport=rapport,
            barrieres=Barrieres(tp_pct=tp, sl_pct=tp / valeur),
        )
        for horizon, horizon_ms in HORIZONS_MS.items()
        for tp in ECHELLES_TP_PCT
        for rapport, valeur in RAPPORTS.items()
    ]


def tronquer_hors_reserve(
    colonnes: PaireColonnes, jours_reserve: int = JOURS_RESERVE
) -> PaireColonnes:
    """Coupe la serie a `dernier_ts - jours_reserve`, borne EXCLUE.

    Seule porte par laquelle les donnees entrent dans la passe de gel : une bougie de la
    reserve dans l'echantillon ferait du gel un mensonge ex-ante, qu'aucun verdict
    ulterieur ne rattraperait."""
    ts = colonnes.open_time_ms
    frontiere = int(ts[-1]) - jours_reserve * MS_PAR_JOUR
    if frontiere <= int(ts[0]):
        raise ValueError(f"{colonnes.pair!r} (du {int(ts[0])} au {int(ts[-1])}) tient "
                         f"entierement dans la reserve de {jours_reserve} jours — la mesurer "
                         "reviendrait a geler la grille sur la tranche scellee")
    return fenetre(colonnes, int(ts[0]), frontiere)


def fenetre_de_mesure(colonnes: PaireColonnes, jours: int = JOURS_MESURE) -> PaireColonnes:
    """Les `jours` derniers jours de la serie DEJA tronquee de sa reserve."""
    dernier = int(colonnes.open_time_ms[-1])
    return fenetre(colonnes, dernier - jours * MS_PAR_JOUR, dernier + 1)


def bougies_de(colonnes: PaireColonnes) -> list[Candle]:
    """Materialise la fenetre de mesure : `evaluer` raisonne sur des `Candle`."""
    return [
        Candle(open_time_ms=int(t), open=float(o), high=float(h), low=float(b),
               close=float(c), volume=float(v))
        for t, o, h, b, c, v in zip(*colonnes.tableaux(), strict=True)
    ]


def _trades(
    bougies: list[Candle], horizon_ms: int, barrieres: Barrieres
) -> list[tuple[str, float, float]]:
    """Trades NON CHEVAUCHANTS : une position a la fois, dans l'ordre du moteur.

    Entree a l'ouverture de la barre i ; barrieres evaluees intrabarre des CETTE barre (le
    moteur remplit puis evalue au meme pas) ; a defaut, sortie a l'OUVERTURE de la premiere
    barre a `horizon_ms` ou plus de l'entree. La barre suivante est la prochaine entree
    eligible, comme une intention emise au pas j se remplit a j+1. Le chevauchement
    multiplierait `n_trades` par la duree de l'horizon, divisant d'autant l'effet detectable.
    """
    sorties: list[tuple[str, float, float]] = []
    n = len(bougies)
    i = 0
    while i < n:
        entree = bougies[i]
        entree_px, entree_ts = entree.open, entree.open_time_ms
        j, ferme = i, None
        while j < n:
            bougie = bougies[j]
            touche = evaluer(barrieres, entree_px, bougie)
            if touche is not None:
                ferme = touche
                break
            if bougie.open_time_ms - entree_ts >= horizon_ms:
                ferme = (SORTIE_HORIZON, bougie.open)
                break
            j += 1
        if ferme is None:
            # La fenetre s'arrete avant l'expiration : cette position n'a pas de
            # sortie observee. La fermer au dernier close inventerait un trade.
            break
        sorties.append((ferme[0], entree_px, ferme[1]))
        i = j + 1
    return sorties


def p75_bruit_pct(bougies: list[Candle], horizon_ms: int) -> float:
    """p75 de |rendement| sur l'horizon, en %. C'est l'echelle du bruit que le stop doit
    franchir pour ne pas etre declenche par le marche lui-meme."""
    ts = np.fromiter((b.open_time_ms for b in bougies), dtype=np.int64, count=len(bougies))
    close = np.fromiter((b.close for b in bougies), dtype=np.float64, count=len(bougies))
    cible = np.searchsorted(ts, ts + horizon_ms, side="left")
    valides = cible < ts.size
    if not valides.any():
        raise ValueError(f"fenetre de {int(ts[-1]) - int(ts[0])} ms plus courte que l'horizon "
                         f"de {horizon_ms} ms : le bruit n'y est pas mesurable")
    ecarts = np.abs(close[cible[valides]] / close[valides] - 1.0) * 100.0
    return float(np.percentile(ecarts, 75))


def mesurer_combinaison(
    bougies: list[Candle], horizon_ms: int, barrieres: Barrieres, cout_pct: float,
    alpha: float = ALPHA_MESURE,
) -> dict:
    """Les grandeurs qui decident d'un point de la grille, sur une paire.

    `stop_sous_le_bruit` est SIGNALE, jamais corrige : sous 2 x p75(|r|) c'est le marche qui
    declenche le stop, pas la strategie, et l'arbitrage appartient a l'operateur.
    """
    sorties = _trades(bougies, horizon_ms, barrieres)
    n = len(sorties)
    if n < MINIMUM_TRADES:
        raise ValueError(f"{n} trade(s) sur {len(bougies)} barres a l'horizon {horizon_ms} ms :"
                         " une dispersion n'est pas estimable, et une valeur de repli ferait "
                         "passer une combinaison non mesuree pour une combinaison mesuree")
    rendements = [(sortie / entree - 1.0) * 100.0 - cout_pct for _, entree, sortie in sorties]
    sigma = statistics.stdev(rendements)
    if sigma <= 0.0:
        raise ValueError(f"dispersion nulle sur {n} trades : aucun effet n'y est detectable")
    motifs = Counter(raison for raison, _, _ in sorties)
    p75 = p75_bruit_pct(bougies, horizon_ms)
    return {
        "n_trades": n,
        "part_tp": motifs[SORTIE_TP] / n,
        "part_sl": motifs[SORTIE_SL] / n,
        "part_time_stop": motifs[SORTIE_HORIZON] / n,
        "rendement_moyen_pct": statistics.fmean(rendements),
        "sigma_pct": sigma,
        "edge_minimal_detectable": effet_minimal_detectable(sigma, n, alpha),
        "p75_bruit_pct": p75,
        "stop_sous_le_bruit": bool(barrieres.sl_pct < 2.0 * p75),
        "duree_ms": bougies[-1].open_time_ms - bougies[0].open_time_ms,
    }


def agreger(mesures: list[dict], alpha: float = ALPHA_MESURE) -> dict:
    """Met en commun les mesures par paire d'une meme combinaison.

    Les trades sont MIS EN COMMUN, pas moyennes : l'effet minimal detectable depend du `n`
    total, et moyenner dix effets par paire annoncerait une campagne dix fois moins sensible.
    """
    if not mesures:
        raise ValueError("aucune mesure a agreger")
    n = sum(m["n_trades"] for m in mesures)
    moyenne = sum(m["rendement_moyen_pct"] * m["n_trades"] for m in mesures) / n
    variance = sum(
        (m["n_trades"] - 1) * m["sigma_pct"] ** 2
        + m["n_trades"] * (m["rendement_moyen_pct"] - moyenne) ** 2
        for m in mesures
    ) / (n - 1)
    jours = sum(m["duree_ms"] for m in mesures) / MS_PAR_JOUR
    sigma = math.sqrt(variance)
    return {
        "n_trades": n,
        "trades_par_30j": n * 30.0 / jours,
        "part_tp": sum(m["part_tp"] * m["n_trades"] for m in mesures) / n,
        "part_sl": sum(m["part_sl"] * m["n_trades"] for m in mesures) / n,
        "part_time_stop": sum(m["part_time_stop"] * m["n_trades"] for m in mesures) / n,
        "rendement_moyen_pct": moyenne,
        "sigma_pct": sigma,
        "edge_minimal_detectable": effet_minimal_detectable(sigma, n, alpha),
        "p75_bruit_pct": statistics.median(m["p75_bruit_pct"] for m in mesures),
        "paires_stop_sous_le_bruit": sum(1 for m in mesures if m["stop_sous_le_bruit"]),
        "paires": len(mesures),
    }


def paires_ordonnees(racine: Path) -> list[str]:
    """Ordre deterministe par sha256 du nom — voir le module pour le pourquoi."""
    noms = sorted(p.stem.replace("_", "/") for p in Path(racine).glob("*.parquet"))
    if not noms:
        raise FileNotFoundError(f"aucune paire stockee sous {racine}")
    return sorted(noms, key=lambda nom: hashlib.sha256(nom.encode()).hexdigest())


def echantillon(racine: Path, taille: int) -> list[str]:
    """Les `taille` premieres paires de l'ordre ayant assez d'historique. Une paire trop
    courte est ECARTEE, jamais mesuree sur une fenetre reduite : deux durees differentes ne
    s'agregent pas en trades par 30 jours."""
    retenues, ecartees = [], []
    for pair in paires_ordonnees(racine):
        if len(retenues) == taille:
            break
        colonnes = charger(racine, pair)
        couverture = (int(colonnes.open_time_ms[-1]) - int(colonnes.open_time_ms[0])) / MS_PAR_JOUR
        if couverture < JOURS_RESERVE + JOURS_MESURE:
            ecartees.append(f"{pair} ({couverture:.1f} j)")
            continue
        retenues.append(pair)
    if len(retenues) < taille:
        raise ValueError(f"{len(retenues)} paires seulement couvrent "
                         f"{JOURS_RESERVE + JOURS_MESURE} jours sur les {taille} demandees "
                         f"— ecartees : {', '.join(ecartees)}")
    return retenues


def _ligne(combinaison: Combinaison, a: dict) -> str:
    return (
        f"| `{combinaison.nom}` | {combinaison.horizon} | {combinaison.barrieres.tp_pct:g} "
        f"| {combinaison.barrieres.sl_pct:g} | {combinaison.rapport} | {a['n_trades']} "
        f"| {a['trades_par_30j']:.1f} | {a['part_tp'] * 100.0:.1f} | {a['part_sl'] * 100.0:.1f} "
        f"| {a['part_time_stop'] * 100.0:.1f} | {a['sigma_pct']:.4f} "
        f"| {a['edge_minimal_detectable']:.4f} | {a['p75_bruit_pct']:.4f} "
        f"| {a['paires_stop_sous_le_bruit']}/{a['paires']} |")


def rendre_tableau(lignes: list[str], preuves: list[str]) -> str:
    """Le tableau brut, precede de la preuve que la reserve n'a pas ete vue."""
    entete = [
        "# Grille candidate — mesuree, pas raisonnee", "",
        f"Fenetre de mesure : les {JOURS_MESURE} jours precedant la reserve. Reserve scellee : "
        f"les {JOURS_RESERVE} derniers jours de chaque paire, jamais vus par cette passe. "
        f"alpha indicatif = {ALPHA_MESURE}, cout aller-retour = {PLANCHER_COUT_PCT} %.", "",
        "## Preuve de troncature — dernier horodatage mesure vs dernier disponible", "",
        "| Paire | Dernier ts disponible | Dernier ts mesure | Ecart (jours) |",
        "|---|---|---|---|", *preuves, "", "## Tableau brut", ""]
    pied = ["", "**Le gel est un geste humain.** Lire ce tableau, choisir 4 a 6",
            "variantes, puis : `parametriser_grille.py --geler <nom> ...`", ""]
    return "\n".join(entete + list(ENTETE) + lignes + pied)


def mesurer(racine: Path, taille: int) -> tuple[list[str], list[str], dict]:
    """Balaie la grille. Rend (lignes du tableau, preuves, agregats par nom de variante)."""
    combinaisons = grille_a_balayer()
    par_combinaison: dict[str, list[dict]] = {c.nom: [] for c in combinaisons}
    preuves = []
    for pair in echantillon(racine, taille):
        colonnes = charger(racine, pair)
        dernier_donnees = int(colonnes.open_time_ms[-1])
        bougies = bougies_de(fenetre_de_mesure(tronquer_hors_reserve(colonnes)))
        dernier_mesure = bougies[-1].open_time_ms
        preuves.append(f"| {pair} | {dernier_donnees} | {dernier_mesure} | "
                       f"{(dernier_donnees - dernier_mesure) / MS_PAR_JOUR:.4f} |")
        print(f"{pair}: {len(bougies)} bougies mesurees, dernier ts {bougies[-1].open_time_ms} "
              f"(donnees jusqu'a {dernier_donnees})", flush=True)
        for combinaison in combinaisons:
            par_combinaison[combinaison.nom].append(mesurer_combinaison(
                bougies, combinaison.horizon_ms, combinaison.barrieres, PLANCHER_COUT_PCT))
    agregats = {c.nom: agreger(par_combinaison[c.nom]) for c in combinaisons}
    return [_ligne(c, agregats[c.nom]) for c in combinaisons], preuves, agregats


def geler(noms: list[str], chemin: Path = GRILLE_GELEE, tableau: Path = TABLEAU,
          mesures: Path = MESURES) -> dict:
    """Ecrit la grille gelee, les mesures qu'elle a vues, et l'empreinte des deux.

    Le budget S7.3 tient 4 a 6 variantes : au-dela, Romano-Wolf mange l'effet cherche.
    Les `sigma` et `n` sceles sont ceux que CETTE passe a mesures — le lanceur les relit
    pour sa declaration ex ante au lieu de les recevoir a la main — et `hash_gel` les
    couvre : sans quoi ils seraient sa seule entree hors garde anti-retouche, alors qu'ils
    decident du marquage sous-puissante.
    """
    if not tableau.exists():
        raise FileNotFoundError(f"{tableau} absent : on ne gele pas une grille non mesuree")
    if not mesures.exists():
        raise FileNotFoundError(f"{mesures} absent : le gel scelle des sigma et n mesures")
    if not 4 <= len(noms) <= 6:
        raise ValueError(f"{len(noms)} variantes : la spec S7.3 en tient 4 a 6")
    connues = {c.nom: c for c in grille_a_balayer()}
    agregats = json.loads(mesures.read_text())
    inconnues = [n for n in noms if n not in connues or n not in agregats]
    if inconnues:
        raise ValueError(f"variantes hors grille balayee ou non mesurees : {', '.join(inconnues)}")
    variantes = [connues[nom].en_variante() for nom in noms]
    contenu = {"variantes": variantes, "hash_grille": hash_grille(variantes),
               "mesures": [{"nom": n, "sigma": agregats[n]["sigma_pct"],
                            "n": agregats[n]["n_trades"]} for n in noms]}
    contenu["hash_gel"] = hash_gel(contenu)
    chemin.write_text(json.dumps(contenu, sort_keys=True, indent=2) + "\n")
    return contenu


def main(argv: list[str] | None = None) -> int:
    parseur = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parseur.add_argument("--paires", type=int, default=10, help="taille de l'echantillon")
    parseur.add_argument("--racine", type=Path, default=RACINE, help="magasin de bougies")
    parseur.add_argument("--geler", nargs="*", metavar="NOM",
                         help="geste de l'operateur : gele 4 a 6 variantes deja mesurees")
    args = parseur.parse_args(argv)
    if args.geler is not None:
        contenu = geler(args.geler)
        print(f"Grille gelee dans {GRILLE_GELEE} — hash de gel {contenu['hash_gel']}")
        return 0
    lignes, preuves, agregats = mesurer(args.racine, args.paires)
    TABLEAU.write_text(rendre_tableau(lignes, preuves))
    MESURES.write_text(json.dumps(agregats, sort_keys=True, indent=2) + "\n")
    print(f"\n{len(lignes)} combinaisons mesurees -> {TABLEAU} et {MESURES}")
    print("Le gel est un geste humain : relire le tableau, puis --geler.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
