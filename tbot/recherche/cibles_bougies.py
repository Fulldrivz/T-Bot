"""Cibles separees des caracteristiques; acces uniquement au perimetre autorise."""

import numpy as np
import pandas as pd

from tbot.core.ledger import pnl_net
from tbot.recherche.resistance import DEBUT_MS, FIN_MS, HEURE, MINUTE

HORIZONS = (1, 4, 24)


def _opens_aux(minutes, instants):
    ts = minutes.open_time_ms.to_numpy(dtype=np.int64)
    if not len(ts) or np.any(np.diff(ts) <= 0) or ts.min() < DEBUT_MS or ts.max() >= FIN_MS:
        raise ValueError("minutes hors perimetre ou non ordonnees")
    pos = np.searchsorted(ts, instants)
    interieur = (pos < len(ts)) & (instants >= DEBUT_MS) & (instants < FIN_MS)
    lignes = np.flatnonzero(interieur)
    exact = ts[pos[lignes]] == instants[lignes]
    lignes = lignes[exact]
    vivant = minutes.volume.to_numpy()[pos[lignes]] > 0
    lignes = lignes[vivant]
    prix = np.full(len(instants), np.nan)
    prix[lignes] = minutes.open.to_numpy()[pos[lignes]]
    if np.any(prix[np.isfinite(prix)] <= 0):
        raise ValueError("prix non positif")
    return prix


def fabriquer_cibles(minutes, decisions, horizon):
    if horizon not in HORIZONS or not isinstance(decisions, pd.DatetimeIndex):
        raise ValueError("horizon ou index invalide")
    if decisions.tz is None or not decisions.is_unique or not decisions.is_monotonic_increasing:
        raise ValueError("decisions non ordonnees ou sans timezone")
    ts = decisions.as_unit("ms").asi8
    if np.any(ts < DEBUT_MS) or np.any(ts > FIN_MS):
        raise ValueError("decision hors perimetre")
    entrees, sorties = ts + MINUTE, ts + MINUTE + horizon * HEURE
    pe, ps = _opens_aux(minutes, entrees), _opens_aux(minutes, sorties)
    mesurable = np.isfinite(pe) & np.isfinite(ps)
    brut = np.full(len(ts), np.nan)
    brut[mesurable] = (ps[mesurable] / pe[mesurable] - 1) * 100
    net = np.full(len(ts), np.nan)
    for i in np.flatnonzero(mesurable):
        net[i] = 100 * pnl_net(float(pe[i]), float(ps[i]), 1.0, 7.5, 7.0) / pe[i]
    statut = np.full(len(ts), "mesurable", dtype=object)
    statut[~np.isfinite(ps)] = "sortie_absente"
    statut[~np.isfinite(pe)] = "entree_absente"
    statut[sorties >= FIN_MS] = "hors_perimetre"
    cible = np.where(mesurable, (brut > 0).astype(float), np.nan)
    return pd.DataFrame(
        {
            "entree_ms": entrees,
            "sortie_ms": sorties,
            "entree_px": pe,
            "sortie_px": ps,
            "rendement_brut_pct": brut,
            "rendement_net_long_pct": net,
            "cible": cible,
            "statut": statut,
        },
        index=decisions,
    )
