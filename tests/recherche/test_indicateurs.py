import numpy as np
import pandas as pd
import pytest

from tbot.recherche.indicateurs import atr, ema, lissage, retracement, rsi


def test_rsi_wilder_seed_et_recursion():
    obtenu = rsi(pd.Series([1.0, 2.0, 1.0, 2.0]), 2)
    assert obtenu.iloc[:2].isna().all()
    assert obtenu.iloc[2] == pytest.approx(50.0)
    assert obtenu.iloc[3] == pytest.approx(75.0)


@pytest.mark.parametrize(
    ("serie", "attendu"),
    [
        (list(range(1, 31)), 100.0),
        (list(range(30, 0, -1)), 0.0),
        ([10.0] * 30, 50.0),
    ],
)
def test_rsi_extremes_et_plat(serie, attendu):
    assert rsi(pd.Series(serie, dtype=float)).iloc[-1] == pytest.approx(attendu)


def test_atr_inclut_les_gaps_et_lissage_wilder():
    c = pd.Series([100.0, 103.0, 108.0, 107.0])
    h = pd.DataFrame({"close": c, "high": c + 1, "low": c - 1})
    a = atr(h, 2)
    assert a.iloc[2] == pytest.approx(5.0)
    assert a.iloc[3] == pytest.approx(3.5)


def test_ema_amorcee_sma_et_trous_sans_remplissage():
    assert ema(pd.Series([1.0, 3.0, 5.0]), 2).tolist()[1:] == pytest.approx([2.0, 4.0])
    resultat = lissage(pd.Series([1.0, 3.0, np.nan, 10.0, 20.0]), 2, 0.5)
    assert resultat.iloc[2:4].isna().all()
    assert resultat.iloc[4] == 15.0


def test_indicateurs_invariants_au_futur():
    c = pd.Series(np.linspace(90, 110, 250))
    c2 = pd.concat([c, pd.Series([10000.0, 1.0])], ignore_index=True)
    pd.testing.assert_series_equal(rsi(c), rsi(c2).iloc[: len(c)])
    pd.testing.assert_series_equal(ema(c), ema(c2).iloc[: len(c)])


def test_fibonacci_jambe_passee_ordonne_et_trous_refuses():
    h = pd.DataFrame({"high": [102.0] * 168, "low": [98.0] * 168, "close": [100.0] * 168})
    h.loc[0, "low"], h.loc[100, "high"] = 90.0, 110.0
    assert retracement(h) == 0.5
    h.loc[167, "low"] = 80.0
    assert np.isnan(retracement(h))
    h.loc[167, "low"], h.loc[30, "high"] = 98.0, np.nan
    assert np.isnan(retracement(h))
