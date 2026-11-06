from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from tbot.recherche.resistance import DEBUT_MS, FIN_MS, HEURE
from tbot.recherche.sources_resistance import _evenements, lire_heures, lire_minutes


def test_lecture_minutes_filtre_la_reserve_avant_validation(tmp_path):
    path = tmp_path / "minutes.parquet"
    pd.DataFrame(
        {
            "open_time_ms": [DEBUT_MS - 60_000, DEBUT_MS, FIN_MS],
            "open": [np.nan, 100.0, np.nan],
            "high": [np.nan, 101.0, np.nan],
            "low": [np.nan, 99.0, np.nan],
            "close": [np.nan, 100.0, np.nan],
            "volume": [np.nan, 1.0, np.nan],
        }
    ).to_parquet(path)
    assert lire_minutes(path).open_time_ms.tolist() == [DEBUT_MS]


def test_cache_horaire_non_borne_refuse(tmp_path):
    path = tmp_path / "heures.parquet"
    pd.DataFrame(
        {"close": [100.0]}, index=pd.to_datetime([FIN_MS], unit="ms", utc=True)
    ).to_parquet(path)
    with pytest.raises(ValueError, match="hors perimetre"):
        lire_heures(path)


def test_cache_horaire_trous_non_materialises_refuse(tmp_path):
    path = tmp_path / "heures.parquet"
    index = pd.to_datetime([DEBUT_MS, DEBUT_MS + 2 * HEURE], unit="ms", utc=True)
    pd.DataFrame({"close": [100.0, 100.0]}, index=index).to_parquet(path)
    with pytest.raises(ValueError, match="non reguliere"):
        lire_heures(path)


def test_source_ne_charge_pas_les_rendements_futurs(monkeypatch):
    def lire(path, *, columns):
        assert path == Path("factice/evenements.parquet")
        assert columns == ["pair", "family", "time"]
        return pd.DataFrame(
            {
                "pair": ["X_USDT", "X_USDT"],
                "family": ["retard_btc_baisse"] * 2,
                "time": pd.to_datetime([DEBUT_MS, FIN_MS - HEURE], unit="ms", utc=True),
            }
        )

    monkeypatch.setattr(pd, "read_parquet", lire)
    assert len(_evenements(Path("factice"))) == 1


def test_source_refuse_cooldown_incoherent(tmp_path):
    pd.DataFrame(
        {
            "pair": ["X_USDT", "X_USDT"],
            "family": ["retard_btc_baisse"] * 2,
            "time": pd.to_datetime([DEBUT_MS, DEBUT_MS + HEURE], unit="ms", utc=True),
        }
    ).to_parquet(tmp_path / "evenements.parquet")
    with pytest.raises(ValueError, match="espacement"):
        _evenements(tmp_path)
