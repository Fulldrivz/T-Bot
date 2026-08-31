from itertools import pairwise

import pytest

from tbot.validation.folds import JOUR_MS, decouper

MINUTE_MS = 60_000


def test_le_nombre_de_folds_suit_la_spec():
    """720,2 j d'etendue, 180 j scelles en reserve -> 540,2 j -> 14 folds."""
    folds = decouper(0, int(720.2 * JOUR_MS), horizon_ms=12 * 3600_000)
    assert len(folds) == 14


def test_la_tranche_de_reserve_n_est_jamais_touchee():
    fin = int(720.2 * JOUR_MS)
    folds = decouper(0, fin, horizon_ms=12 * 3600_000, reserve_jours=180)
    debut_reserve = fin - 180 * JOUR_MS
    assert max(f.test_fin_ms for f in folds) <= debut_reserve


def test_l_embargo_vaut_l_horizon_plus_une_barre():
    horizon = 3 * JOUR_MS
    folds = decouper(0, int(720.2 * JOUR_MS), horizon_ms=horizon)
    ecart = folds[0].test_debut_ms - folds[0].train_fin_ms
    assert ecart == horizon + MINUTE_MS


def test_un_horizon_plus_court_rend_du_temps():
    court = decouper(0, int(720.2 * JOUR_MS), horizon_ms=3600_000)
    long_ = decouper(0, int(720.2 * JOUR_MS), horizon_ms=3 * JOUR_MS)
    assert court[0].test_debut_ms < long_[0].test_debut_ms


def test_les_tests_ne_se_chevauchent_pas():
    folds = decouper(0, int(720.2 * JOUR_MS), horizon_ms=12 * 3600_000)
    for a, b in pairwise(folds):
        assert a.test_fin_ms <= b.test_debut_ms


def test_le_train_precede_toujours_le_test():
    for f in decouper(0, int(720.2 * JOUR_MS), horizon_ms=12 * 3600_000):
        assert f.train_debut_ms < f.train_fin_ms < f.test_debut_ms < f.test_fin_ms


def test_une_fenetre_trop_courte_ne_produit_aucun_fold():
    """200 j moins 180 j de reserve = 20 j utilisables : la reserve TIENT, mais
    20 jours ne suffisent pas a un train de 90. C'est le vrai cas « fenetre trop
    courte pour produire un fold », distinct de « reserve plus grande que la fenetre »."""
    assert decouper(0, 200 * JOUR_MS, horizon_ms=3600_000) == []


def test_une_reserve_plus_grande_que_la_fenetre_est_refusee():
    with pytest.raises(ValueError, match="reserve"):
        decouper(0, 100 * JOUR_MS, horizon_ms=3600_000, reserve_jours=200)
