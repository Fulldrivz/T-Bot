"""Rejeu de sorties sur minutes; prix manquants visibles, aucun fill retroactif."""

from dataclasses import dataclass

import numpy as np
import pandas as pd

from tbot.core.types import Candle
from tbot.engine.barrieres import Barrieres, evaluer
from tbot.recherche.resistance import DEBUT_MS, FIN_MS, HEURE, MINUTE


@dataclass(frozen=True)
class Sortie:
    entree_ms: int
    entree_px: float | None
    sortie_ms: int
    sortie_px: float | None
    raison: str
    retard_ms: int = 0
    minutes_sans_cotation: int = 0


def _bougie(ligne) -> Candle:
    return Candle(
        int(ligne.open_time_ms),
        float(ligne.open),
        float(ligne.high),
        float(ligne.low),
        float(ligne.close),
        float(ligne.volume),
    )


def _issue_touchee(minutes, idx, entree_ms, entree_px, bornes) -> Sortie:
    ligne = minutes.iloc[idx]
    resultat = evaluer(bornes, entree_px, _bougie(ligne))
    if resultat is None:
        raise AssertionError("selection de barriere incoherente avec le moteur")
    raison, prix = resultat
    tenues = minutes.loc[
        (minutes.open_time_ms >= entree_ms) & (minutes.open_time_ms <= ligne.open_time_ms)
    ]
    manque = int((ligne.open_time_ms - entree_ms) // MINUTE + 1 - (tenues.volume > 0).sum())
    # La minute courante n'est connue qu'a sa cloture : pas de capital libere en avance.
    return Sortie(
        entree_ms,
        entree_px,
        int(ligne.open_time_ms) + MINUTE,
        prix,
        raison,
        minutes_sans_cotation=manque,
    )


def rejouer(minutes: pd.DataFrame, entree_ms: int, bornes: Barrieres) -> Sortie:
    echeance, limite = entree_ms + 24 * HEURE, entree_ms + 25 * HEURE
    if limite >= FIN_MS:
        raise ValueError("la recherche de sortie mordrait la borne autorisee")
    ts = minutes.open_time_ms.to_numpy(dtype=np.int64)
    if not np.isfinite(minutes.to_numpy()).all() or (minutes.volume < 0).any():
        raise ValueError("minutes non finies ou volume negatif")
    if len(ts) and (np.any(np.diff(ts) <= 0) or ts.min() < DEBUT_MS or ts.max() >= FIN_MS):
        raise ValueError("minutes non ordonnees ou hors perimetre")
    idx = int(np.searchsorted(ts, entree_ms))
    if idx == len(ts) or ts[idx] != entree_ms or minutes.volume.iloc[idx] <= 0:
        return Sortie(entree_ms, None, entree_ms, None, "entree_indisponible")
    prix = float(minutes.open.iloc[idx])
    fin = int(np.searchsorted(ts, echeance))
    f = minutes.iloc[idx:fin]
    vivant = f.volume.to_numpy() > 0
    manque = int(24 * 60 - vivant.sum())
    tp, sl = bornes.prix(prix)
    touches = vivant & ((f.low.to_numpy() <= sl) | (f.high.to_numpy() >= tp))
    trouve = np.flatnonzero(touches)
    if trouve.size:
        return _issue_touchee(minutes, idx + int(trouve[0]), entree_ms, prix, bornes)
    dernier = int(np.searchsorted(ts, limite, side="right"))
    attentes = minutes.iloc[fin:dernier]
    disponibles = np.flatnonzero(attentes.volume.to_numpy() > 0)
    if not disponibles.size:
        return Sortie(entree_ms, prix, limite, None, "sortie_non_resolue", HEURE, manque)
    ligne = attentes.iloc[int(disponibles[0])]
    quand, cours = int(ligne.open_time_ms), float(ligne.open)
    raison = "horizon" if quand == echeance else "horizon_retarde"
    if cours <= sl:
        raison = "stop_gap_a_echeance"
    elif cours >= tp:
        cours, raison = tp, "take_profit_gap_a_echeance"
    return Sortie(entree_ms, prix, quand, cours, raison, quand - echeance, manque)
