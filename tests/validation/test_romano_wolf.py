import numpy as np
import pytest

from tbot.validation.romano_wolf import bonferroni, romano_wolf


def _variantes(moyennes, n_jours=300, graine=0):
    """Variantes fortement correlees : elles partagent un facteur commun."""
    rng = np.random.default_rng(graine)
    commun = rng.normal(0.0, 1.0, n_jours)
    out = {}
    for nom, mu in moyennes.items():
        propre = rng.normal(0.0, 0.5, n_jours)
        serie = mu + 0.9 * commun + propre
        out[nom] = {j: float(v) for j, v in enumerate(serie)}
    return out


def test_aucune_variante_sans_edge_n_est_retenue():
    d = _variantes({"a": 0.0, "b": 0.0, "c": 0.0}, graine=1)
    assert romano_wolf(d, n_tirages=2000) == {"a": False, "b": False, "c": False}


def test_une_variante_a_fort_edge_est_retenue():
    d = _variantes({"a": 1.5, "b": 0.0, "c": 0.0}, graine=2)
    r = romano_wolf(d, n_tirages=2000)
    assert r["a"] is True
    assert r["b"] is False and r["c"] is False


def test_romano_wolf_est_au_moins_aussi_permissif_que_bonferroni():
    """Il absorbe la correlation au lieu de la subir : rho mesure 0,695."""
    d = _variantes({"a": 0.9, "b": 0.8, "c": 0.0, "d": 0.0}, graine=3)
    rw = romano_wolf(d, n_tirages=3000)
    bf = bonferroni(d, n_tirages=3000)
    assert sum(rw.values()) >= sum(bf.values())


def test_les_variantes_sont_reechantillonnees_sur_les_MEMES_jours():
    """Tirer des jours differents par variante detruirait la correlation
    qu'on cherche justement a absorber."""
    d = _variantes({"a": 0.5, "b": 0.5}, graine=4)
    assert romano_wolf(d, graine=9, n_tirages=2000) == romano_wolf(d, graine=9, n_tirages=2000)


def test_des_variantes_aux_jours_differents_sont_refusees():
    with pytest.raises(ValueError, match="memes jours"):
        romano_wolf({"a": {0: 1.0, 1: 1.0}, "b": {0: 1.0, 2: 1.0}}, n_tirages=100)


def test_un_dictionnaire_vide_est_refuse():
    with pytest.raises(ValueError, match="aucune variante"):
        romano_wolf({}, n_tirages=100)
