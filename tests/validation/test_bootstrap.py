import numpy as np
import pytest

from tbot.validation.bootstrap import borne_basse, couverture_empirique, intervalle


def test_l_intervalle_encadre_la_moyenne():
    d = {j: 1.0 for j in range(100)}
    bas, haut = intervalle(d, n_tirages=2000)
    assert bas == pytest.approx(1.0)
    assert haut == pytest.approx(1.0)


def test_une_serie_bruitee_donne_un_intervalle_non_degenere():
    rng = np.random.default_rng(1)
    d = {j: float(v) for j, v in enumerate(rng.normal(0.5, 1.0, 400))}
    bas, haut = intervalle(d, n_tirages=4000)
    assert bas < 0.5 < haut
    assert haut - bas > 0.05


def test_la_borne_basse_est_le_quantile_unilateral():
    rng = np.random.default_rng(2)
    d = {j: float(v) for j, v in enumerate(rng.normal(1.0, 1.0, 300))}
    bas_bi, _ = intervalle(d, alpha=0.10, n_tirages=4000, graine=7)
    assert borne_basse(d, alpha=0.05, n_tirages=4000, graine=7) == pytest.approx(bas_bi, abs=1e-9)


def test_le_tirage_est_reproductible():
    rng = np.random.default_rng(3)
    d = {j: float(v) for j, v in enumerate(rng.normal(0.0, 1.0, 200))}
    assert intervalle(d, graine=42, n_tirages=2000) == intervalle(d, graine=42, n_tirages=2000)


def test_une_serie_vide_est_refusee():
    with pytest.raises(ValueError, match="vide"):
        intervalle({}, n_tirages=100)


def test_la_couverture_est_correcte_sur_donnees_synthetiques():
    """Le test bloquant de la spec S7.3 : 95 % +/- 2 points.

    Sans lui, rien ne garantit que l'intervalle qui autorise l'argent reel
    couvre ce qu'il pretend couvrir.
    """
    taux = couverture_empirique(
        moyenne_vraie=0.5, ecart_type=1.0, n_jours=250,
        n_repetitions=400, n_tirages=1500, graine=11,
    )
    assert 0.93 <= taux <= 0.97, f"couverture {taux:.3f} hors de 95 % +/- 2 points"
