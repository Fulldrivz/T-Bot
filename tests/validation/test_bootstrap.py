import numpy as np
import pytest

from tbot.validation.bootstrap import (
    PuissanceInsuffisante,
    borne_basse,
    couverture_empirique,
    exiger_puissance,
    intervalle,
    taille_effective,
)


def test_l_intervalle_encadre_la_moyenne():
    d = {j: 1.0 for j in range(100)}
    bas, haut = intervalle(d, longueur_bloc=1, n_tirages=2000)
    assert bas == pytest.approx(1.0)
    assert haut == pytest.approx(1.0)


def test_une_serie_bruitee_donne_un_intervalle_non_degenere():
    rng = np.random.default_rng(1)
    d = {j: float(v) for j, v in enumerate(rng.normal(0.5, 1.0, 400))}
    bas, haut = intervalle(d, longueur_bloc=1, n_tirages=4000)
    assert bas < 0.5 < haut
    assert haut - bas > 0.05


def test_la_borne_basse_est_le_quantile_unilateral():
    rng = np.random.default_rng(2)
    d = {j: float(v) for j, v in enumerate(rng.normal(1.0, 1.0, 300))}
    bas_bi, _ = intervalle(d, longueur_bloc=1, alpha=0.10, n_tirages=4000, graine=7)
    assert borne_basse(
        d, longueur_bloc=1, alpha=0.05, n_tirages=4000, graine=7
    ) == pytest.approx(bas_bi, abs=1e-9)


def test_le_tirage_est_reproductible():
    rng = np.random.default_rng(3)
    d = {j: float(v) for j, v in enumerate(rng.normal(0.0, 1.0, 200))}
    assert intervalle(d, longueur_bloc=1, graine=42, n_tirages=2000) == intervalle(
        d, longueur_bloc=1, graine=42, n_tirages=2000
    )


def test_une_serie_vide_est_refusee():
    with pytest.raises(ValueError, match="vide"):
        intervalle({}, longueur_bloc=1, n_tirages=100)


def test_la_couverture_est_correcte_sur_donnees_synthetiques():
    """Le test bloquant de la spec S7.3 : 95 % +/- 2 points.

    Sans lui, rien ne garantit que l'intervalle qui autorise l'argent reel
    couvre ce qu'il pretend couvrir.
    """
    taux = couverture_empirique(
        moyenne_vraie=0.5, ecart_type=1.0, n_jours=250,
        n_repetitions=400, n_tirages=1500, graine=11, longueur_bloc=1,
    )
    assert 0.93 <= taux <= 0.97, f"couverture {taux:.3f} hors de 95 % +/- 2 points"


def test_la_couverture_tient_sous_autocorrelation_avec_un_bloc_adapte():
    """Le bloc mobile restaure une couverture utilisable, sans atteindre 95 %.

    Mesure : 0,3400 a longueur_bloc=1, 0,7850 a longueur_bloc=20, pic ~0,80 vers
    25-30, jamais >= 0,85 sur [15, 100]. Le plafond est dans les donnees, pas dans
    l'algorithme : a phi=0,90 le facteur d'inflation de variance vaut 19, donc
    250 jours ne portent que ~13 observations effectives. Le garde-fou de taille
    effective (voir `taille_effective`) est ce qui rend ce cas explicite plutot
    que silencieux.
    """
    sans_bloc = couverture_empirique(
        moyenne_vraie=0.5, ecart_type=1.0, n_jours=250, n_repetitions=200,
        n_tirages=1000, graine=11, phi=0.9, longueur_bloc=1,
    )
    avec_bloc = couverture_empirique(
        moyenne_vraie=0.5, ecart_type=1.0, n_jours=250, n_repetitions=200,
        n_tirages=1000, graine=11, phi=0.9, longueur_bloc=20,
    )
    assert sans_bloc < 0.60, f"le defaut ne se reproduit pas : {sans_bloc:.3f}"
    assert avec_bloc >= 0.75, f"le bloc mobile ne restaure rien : {avec_bloc:.3f}"


def test_la_taille_effective_chute_quand_l_autocorrelation_monte():
    rng = np.random.default_rng(3)
    iid = {j: float(v) for j, v in enumerate(rng.normal(0.0, 1.0, 250))}
    serie = [0.0]
    for _ in range(249):
        serie.append(0.9 * serie[-1] + float(rng.normal(0.0, 1.0)))
    correle = {j: v for j, v in enumerate(serie)}
    assert taille_effective(iid) > 200
    assert taille_effective(correle) < 60


def test_une_serie_trop_dependante_est_refusee():
    """Fail-closed : mieux vaut refuser que d'afficher une borne que les donnees
    ne portent pas."""
    rng = np.random.default_rng(4)
    serie = [0.0]
    for _ in range(199):
        serie.append(0.97 * serie[-1] + float(rng.normal(0.0, 1.0)))
    with pytest.raises(PuissanceInsuffisante, match="observations effectives"):
        exiger_puissance({j: v for j, v in enumerate(serie)})


def test_une_serie_independante_passe_le_plancher():
    rng = np.random.default_rng(5)
    d = {j: float(v) for j, v in enumerate(rng.normal(0.0, 1.0, 250))}
    assert exiger_puissance(d) > 200


def test_une_autocorrelation_negative_ne_gonfle_pas_la_taille():
    """On ne s'accorde jamais plus d'information que d'observations reelles."""
    d = {j: float((-1) ** j) for j in range(200)}
    assert taille_effective(d) <= 200
