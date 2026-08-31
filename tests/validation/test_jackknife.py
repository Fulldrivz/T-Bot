import numpy as np
import pytest

from tbot.validation.jackknife import jackknife_de_bloc


def test_un_edge_regulier_tient_sans_ses_meilleurs_jours():
    rng = np.random.default_rng(5)
    d = {j: float(v) for j, v in enumerate(rng.normal(0.8, 0.5, 300))}
    r = jackknife_de_bloc(d, longueur_bloc=1, n_tirages=3000)
    assert r.tient
    assert r.sans_queue > 0


def test_un_resultat_porte_par_un_seul_jour_ne_tient_pas():
    """Le mode de panne du systeme precedent : 99,2 % du resultat sur un trade.

    On n'exige pas `complet > 0` : en bootstrap, un bloc donne est exclu avec
    probabilite ~1/e, donc la borne basse d'une serie a outlier unique est
    instable par construction. Ce qui doit tenir, c'est que RETIRER le meilleur
    bloc degrade franchement le verdict.
    """
    rng = np.random.default_rng(7)
    d = {j: float(v) for j, v in enumerate(rng.normal(0.0, 0.3, 250))}
    total_sans = sum(d.values())
    d[123] = 40.0
    assert d[123] / (total_sans + d[123]) > 0.8, "l'outlier doit dominer le total"

    r = jackknife_de_bloc(d, longueur_bloc=1, n_tirages=3000)
    assert not r.tient
    assert r.sans_meilleur < r.complet
    assert r.sans_queue <= r.sans_meilleur


def test_les_trois_bornes_sont_ordonnees():
    rng = np.random.default_rng(6)
    d = {j: float(v) for j, v in enumerate(rng.normal(0.5, 1.0, 250))}
    r = jackknife_de_bloc(d, longueur_bloc=1, n_tirages=3000)
    assert r.complet >= r.sans_meilleur >= r.sans_queue


def test_une_serie_trop_courte_pour_retirer_une_queue_est_refusee():
    with pytest.raises(ValueError, match="trop courte"):
        jackknife_de_bloc({0: 1.0, 1: 2.0}, longueur_bloc=1, n_tirages=100)
