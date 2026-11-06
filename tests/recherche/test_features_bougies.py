import numpy as np
import pandas as pd
import pytest

from tbot.recherche.features_bougies import CONTEXTE, caracteristiques, motifs


def heures(n=6500):
    rng = np.random.default_rng(81)
    close = 100 * np.exp(np.cumsum(rng.normal(0, 0.003, n)))
    ouverture = np.r_[100.0, close[:-1]]
    return pd.DataFrame(
        {
            "open": ouverture,
            "close": close,
            "high": np.maximum(ouverture, close) * 1.002,
            "low": np.minimum(ouverture, close) * 0.998,
            "volume": rng.uniform(100.0, 1000.0, n),
        },
        index=pd.date_range("2020-07-01", periods=n, freq="h", tz="UTC"),
    )


def test_geometrie_et_date_de_decision():
    h = heures(300)
    h.loc[h.index[-1], ["open", "high", "low", "close"]] = [100.0, 104.0, 99.0, 103.0]
    x = caracteristiques(h)
    r = x.iloc[-1]
    assert r.corps_j0 == pytest.approx(0.6)
    assert r.meche_haute_j0 == pytest.approx(0.2)
    assert r.meche_basse_j0 == pytest.approx(0.2)
    assert r.cloture_relative_j0 == pytest.approx(0.8)
    assert x.index[-1] == h.index[-1] + pd.Timedelta(hours=1)
    assert len(x.columns) == 35 and set(CONTEXTE) <= set(x.columns)


def test_bougie_plate_et_bougie_absente_ne_sont_pas_confondues():
    h = heures(300)
    h.loc[h.index[-2], ["open", "high", "low", "close"]] = 100.0
    h.loc[h.index[-1], ["open", "high", "low", "close"]] = np.nan
    x = caracteristiques(h)
    assert x.iloc[-2].corps_j0 == 0 and x.iloc[-2].cloture_relative_j0 == 0.5
    assert x.iloc[-2].plate_j0 == 1
    assert np.isnan(x.iloc[-1].plate_j0) and np.isnan(x.iloc[-1].corps_j0)


def test_appendre_un_futur_ne_change_ni_features_ni_motifs_passes():
    h = heures(500)
    pd.testing.assert_frame_equal(caracteristiques(h.iloc[:350]), caracteristiques(h).iloc[:350])
    pd.testing.assert_frame_equal(motifs(h.iloc[:350]), motifs(h).iloc[:350])


def test_une_colonne_future_du_cache_n_est_pas_consultee():
    h = heures(300)
    avant = caracteristiques(h)
    h["execution_open"] = 1e20
    h["rendement_futur"] = -1e20
    pd.testing.assert_frame_equal(avant, caracteristiques(h))


def test_avalement_haussier_detecte_sur_deux_bougies_closes():
    h = heures(300)
    h.loc[h.index[-2], ["open", "high", "low", "close"]] = [102.0, 103.0, 99.0, 100.0]
    h.loc[h.index[-1], ["open", "high", "low", "close"]] = [100.0, 104.0, 99.0, 103.0]
    m = motifs(h)
    assert m.iloc[-1].avalement_haussier and not m.iloc[-1].avalement_baissier
    assert len(m.columns) == 10


def test_grille_trouee_et_timezone_implicite_refusees():
    h = heures(300)
    with pytest.raises(ValueError, match="materialisees"):
        caracteristiques(h.drop(h.index[100]))
    h.index = h.index.tz_localize(None)
    with pytest.raises(ValueError, match="timezone"):
        caracteristiques(h)


def test_volume_precedent_nul_ne_produit_pas_une_valeur_fictive():
    h = heures(300)
    h.loc[h.index[-2], "volume"] = 0
    assert np.isnan(caracteristiques(h).iloc[-1].volume1)
