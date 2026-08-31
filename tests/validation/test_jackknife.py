import numpy as np
import pytest

from tbot.validation.jackknife import jackknife_de_bloc


def test_un_edge_regulier_tient_sans_ses_meilleurs_jours():
    rng = np.random.default_rng(5)
    d = {j: float(v) for j, v in enumerate(rng.normal(0.8, 0.5, 300))}
    r = jackknife_de_bloc(d, n_tirages=3000)
    assert r.tient
    assert r.sans_queue > 0


def test_un_resultat_porte_par_un_seul_jour_ne_tient_pas():
    """Le mode de panne du systeme precedent : un resultat qui tient sur un jour.

    NOTE sur la fixture : une ligne de base CONSTANTE (ex. -0.01 partout) est
    mathematiquement incompatible avec r.complet > 0 ici, quel que soit n ou
    n_tirages. Un seul bloc a une probabilite d'exclusion du tirage bootstrap
    de (1 - 1/n)^n, qui tend vers 1/e ~ 36,8 % pour TOUT n -- toujours tres
    au-dessus d'alpha = 5 %. Des que ce cas domine la queue du quantile a 5 %,
    celui-ci vaut exactement la moyenne de base -- donc negatif si la base est
    constante et negative, quel que soit le nombre de tirages (verifie a
    n_tirages = 3000, 20000 et 60000 : valeur identique au bit pres). La base
    doit donc avoir une vraie dispersion pour que le scenario existe.
    """
    rng = np.random.default_rng(45)
    base = rng.normal(0.09, 1.0, 300)
    d = {j: float(v) for j, v in enumerate(base)}
    d[300] = 50.0
    r = jackknife_de_bloc(d, n_tirages=3000)
    assert r.complet > 0
    assert not r.tient
    assert r.sans_meilleur < 0


def test_les_trois_bornes_sont_ordonnees():
    rng = np.random.default_rng(6)
    d = {j: float(v) for j, v in enumerate(rng.normal(0.5, 1.0, 250))}
    r = jackknife_de_bloc(d, n_tirages=3000)
    assert r.complet >= r.sans_meilleur >= r.sans_queue


def test_une_serie_trop_courte_pour_retirer_une_queue_est_refusee():
    with pytest.raises(ValueError, match="trop courte"):
        jackknife_de_bloc({0: 1.0, 1: 2.0}, n_tirages=100)
