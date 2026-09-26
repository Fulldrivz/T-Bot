import pytest

from tbot.poste.horloge import (
    SEUIL_DECALAGE_MS,
    Decalage,
    HorlogeSimulee,
    HorlogeSysteme,
    decalage_admissible,
    mesurer_decalage,
)


def test_horloge_simulee_avance_les_deux_temps_ensemble():
    h = HorlogeSimulee(utc_ms=1_000)
    h.avancer(250)
    assert h.utc_ms() == 1_250 and h.mono_ns() == 250_000_000
    with pytest.raises(ValueError):
        h.avancer(-1)


def test_horloge_systeme_est_monotone():
    h = HorlogeSysteme()
    a, b = h.mono_ns(), h.mono_ns()
    assert b >= a and h.utc_ms() > 1_700_000_000_000


def test_decalage_mesure_au_milieu_de_l_aller_retour():
    h = HorlogeSimulee(utc_ms=10_000)

    def serveur():
        h.avancer(200)  # la requete met 200 ms ; le serveur repond local + 500 au milieu
        return 10_600

    d = mesurer_decalage(h, serveur)
    assert d == Decalage(offset_ms=500, aller_retour_ms=200, mesure_a_ms=10_200)


def test_decalage_admissible_sous_le_seuil_seulement():
    assert decalage_admissible(Decalage(SEUIL_DECALAGE_MS, 10, 0))
    assert not decalage_admissible(Decalage(SEUIL_DECALAGE_MS + 1, 10, 0))
    assert not decalage_admissible(Decalage(-(SEUIL_DECALAGE_MS + 1), 10, 0))


def test_temps_serveur_invalide_refuse():
    h = HorlogeSimulee(utc_ms=10_000)
    with pytest.raises(ValueError, match="serveur"):
        mesurer_decalage(h, lambda: -1)
