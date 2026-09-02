#!/usr/bin/env python3
"""Les grandeurs qui decident d'une combinaison de la grille.

Extrait de `parametriser_grille` : ici le CALCUL (trades non chevauchants, part de
time-stop, dispersion nette, bruit p75, agregation entre paires), la-bas la PASSE (quel
echantillon, quelle fenetre, quels livrables, quel gel). Aucune de ces fonctions ne lit ni
n'ecrit un fichier, et aucune ne decide quoi que ce soit : elles mesurent.
"""

import math
import statistics
import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tbot.core.types import Candle  # noqa: E402
from tbot.data.colonnes import PaireColonnes  # noqa: E402
from tbot.engine.barrieres import SORTIE_SL, SORTIE_TP, Barrieres, evaluer  # noqa: E402
from tbot.validation.campagne import effet_minimal_detectable  # noqa: E402
from tbot.validation.folds import JOUR_MS  # noqa: E402
from tbot.validation.registre import ALPHA_TOTAL  # noqa: E402

SORTIE_HORIZON = "horizon"
"""Meme libelle que `campagne._fermer_les_touchees` : ni un TP ni un SL."""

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
    jours = sum(m["duree_ms"] for m in mesures) / JOUR_MS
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
