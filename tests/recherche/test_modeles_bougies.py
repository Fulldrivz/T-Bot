import numpy as np
import pandas as pd
import pytest

pytest.importorskip("sklearn", reason="dependance optionnelle : requirements-recherche.txt")

from tbot.recherche.features_bougies import caracteristiques  # noqa: E402
from tbot.recherche.modeles_bougies import (  # noqa: E402
    _predire,
    evaluer_horizon,
    modele,
    partager,
)
from tbot.recherche.resistance import FIN_MS, HEURE, MINUTE  # noqa: E402
from tests.recherche.test_features_bougies import heures  # noqa: E402


def echantillon():
    x = caracteristiques(heures())
    cible = (np.arange(len(x)) % 2).astype(float)
    sorties = x.index.as_unit("ms").asi8 + 24 * HEURE + MINUTE
    c = pd.DataFrame({"cible": cible, "sortie_ms": sorties}, index=x.index)
    return x, c


def test_embargo_porte_sur_la_fin_du_label_pas_seulement_sur_la_bougie():
    x, c = echantillon()
    a, b = pd.Timestamp("2021-01-01", tz="UTC"), pd.Timestamp("2021-04-01", tz="UTC")
    train, test = partager(x, c, a, b)
    assert c.sortie_ms.iloc[train].max() < a.value // 1_000_000 - HEURE
    assert x.index[train].max() < x.index[test].min()
    assert x.index[test].min() == a


def test_cible_test_absente_ne_supprime_pas_la_prevision():
    x, c = echantillon()
    c.loc[c.index >= "2021-02-01", "cible"] = np.nan
    p, _ = evaluer_horizon(x, c, fin="2021-04-01", noms=("prior",), journal=lambda s: None)
    assert len(p.loc[p.index >= "2021-02-01"]) > 0
    assert p.loc[p.index >= "2021-02-01", "prob_hausse"].notna().all()
    assert p.loc[p.index >= "2021-02-01", "cible"].isna().all()


def test_changer_les_cibles_test_ne_change_aucune_prevision():
    x, c = echantillon()
    args = {"fin": "2021-04-01", "noms": ("prior", "logistique_bougies"), "journal": lambda s: None}
    avant, _ = evaluer_horizon(x, c, **args)
    c.loc[c.index >= "2021-01-01", "cible"] = 1 - c.loc[c.index >= "2021-01-01", "cible"]
    apres, _ = evaluer_horizon(x, c, **args)
    pd.testing.assert_frame_equal(
        avant[["modele", "prob_hausse"]], apres[["modele", "prob_hausse"]]
    )


def test_changer_features_test_tardives_ne_change_pas_previsions_plus_anciennes():
    x, c = echantillon()
    args = {"fin": "2021-04-01", "noms": ("logistique_bougies",), "journal": lambda s: None}
    avant, _ = evaluer_horizon(x, c, **args)
    x.loc[x.index >= "2021-03-01"] *= 10
    apres, _ = evaluer_horizon(x, c, **args)
    pd.testing.assert_series_equal(
        avant.loc[avant.index < "2021-03-01", "prob_hausse"],
        apres.loc[apres.index < "2021-03-01", "prob_hausse"],
    )


def test_arbres_regles_et_probabilites_reelles():
    x = caracteristiques(heures(1000)).dropna()
    y = (x.ret_1h > 0).astype(int)
    for nom in ("arbres_contexte", "arbres_bougies"):
        p = _predire(x.iloc[:500], y.iloc[:500], x.iloc[500:], nom)
        assert len(p) == len(x) - 500 and np.isfinite(p).all()
        assert ((p >= 0) & (p <= 1)).all()
        assert modele(nom).get_params()["early_stopping"] is False


def test_frontiere_reserve_et_apprentissage_insuffisant_refuses():
    x, c = echantillon()
    with pytest.raises(ValueError, match="perimetre"):
        partager(
            x,
            c,
            pd.Timestamp("2025-10-01", tz="UTC"),
            pd.to_datetime(FIN_MS + HEURE, unit="ms", utc=True),
        )
    with pytest.raises(ValueError, match="insuffisant"):
        evaluer_horizon(x, c, fin="2021-04-01", min_train=10_000, journal=lambda s: None)


def test_cibles_desalignees_refusees():
    x, c = echantillon()
    c.index = c.index + pd.Timedelta(hours=1)
    with pytest.raises(ValueError, match="aligne"):
        partager(x, c, pd.Timestamp("2021-01-01", tz="UTC"), pd.Timestamp("2021-04-01", tz="UTC"))
