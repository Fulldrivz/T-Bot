"""Controle de coherence entre cache horaire et minutes bornees."""

import numpy as np
import pandas as pd

from tbot.recherche.resistance import MINUTE


def verifier_cache(heures, minutes):
    if (minutes.open_time_ms % MINUTE != 0).any():
        raise ValueError("horodatage hors grille minute")
    m = minutes.set_index(pd.to_datetime(minutes.open_time_ms, unit="ms", utc=True))
    reconstruit = m.resample("h").agg(
        {
            "open": "first",
            "high": "max",
            "low": "min",
            "close": "last",
            "volume": "sum",
            "open_time_ms": "count",
        }
    )
    if not reconstruit.index.equals(heures.index):
        raise ValueError("cache et minutes ne couvrent pas les memes heures")
    invalide = (reconstruit.open_time_ms != 60) | (reconstruit.volume <= 0)
    prix = ["open", "high", "low", "close"]
    reconstruit.loc[invalide, prix] = np.nan
    if not np.allclose(heures[prix], reconstruit[prix], rtol=0, atol=0, equal_nan=True):
        raise ValueError("prix horaires divergents du magasin minute")
    presentes = reconstruit.open_time_ms > 0
    if not np.allclose(
        heures.volume.loc[presentes], reconstruit.volume.loc[presentes], rtol=1e-10, atol=1e-8
    ):
        raise ValueError("volumes horaires divergents du magasin minute")
