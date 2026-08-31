import dataclasses

import pytest

from tbot.core.types import Candle, MissingData, Reading


def test_reading_presente_rend_sa_valeur():
    r = Reading(value=0.42, source="bookTicker")
    assert r.is_present is True
    assert r.require() == 0.42


def test_reading_absente_leve_missing_data():
    r = Reading(value=None, source="depth")
    assert r.is_present is False
    with pytest.raises(MissingData) as exc:
        r.require()
    assert "depth" in str(exc.value)


def test_reading_absente_interdit_float():
    r = Reading(value=None, source="depth")
    with pytest.raises(MissingData):
        float(r)


def test_reading_ne_supporte_aucune_arithmetique():
    """Le bug du legacy: depth_pressure absent traite comme 0.5 et additionne."""
    r = Reading(value=None, source="depth")
    with pytest.raises(TypeError):
        _ = r + 1
    with pytest.raises(TypeError):
        _ = r * 2


def test_reading_presente_ne_supporte_pas_non_plus_l_arithmetique_implicite():
    """Meme presente, une Reading force un .require() explicite."""
    r = Reading(value=0.5, source="depth")
    with pytest.raises(TypeError):
        _ = r + 1


def test_candle_est_immuable():
    c = Candle(open_time_ms=1, open=1.0, high=2.0, low=0.5, close=1.5, volume=10.0)
    with pytest.raises(dataclasses.FrozenInstanceError):
        c.close = 99.0


def test_candle_refuse_un_high_inferieur_au_low():
    with pytest.raises(ValueError):
        Candle(open_time_ms=1, open=1.0, high=0.4, low=0.5, close=1.5, volume=10.0)


def test_candle_refuse_un_prix_nul_ou_negatif():
    """pnl_net exige des prix strictement positifs : Candle doit dire la meme chose."""
    for champ in ("open", "high", "low", "close"):
        params = dict(open_time_ms=1, open=1.0, high=2.0, low=0.5, close=1.5, volume=10.0)
        params[champ] = 0.0
        with pytest.raises(ValueError):
            Candle(**params)
        params[champ] = -1.0
        with pytest.raises(ValueError):
            Candle(**params)


def test_candle_utilise_des_slots():
    """1,04 M objets par paire : 8,8 % de memoire, et c'est gratuit."""
    c = Candle(open_time_ms=1, open=1.0, high=2.0, low=0.5, close=1.5, volume=10.0)
    assert not hasattr(c, "__dict__")
