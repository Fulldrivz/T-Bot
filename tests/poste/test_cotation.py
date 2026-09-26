from dataclasses import FrozenInstanceError

import pytest

from tbot.poste.cotation import SOURCES, CotationSpot


def cotation(**changements):
    valeurs = {
        "pair": "BTCUSDT",
        "bid": 100.0,
        "bid_qty": 2.0,
        "ask": 100.1,
        "ask_qty": 3.0,
        "t_requete_ms": 1_000,
        "t_recu_ms": 1_050,
        "t_mono_ns": 10_000,
        "source": "synthetic",
    }
    return CotationSpot(**(valeurs | changements))


def test_cotation_valide_et_immuable():
    c = cotation()
    assert c.t_marche_ms is None and c.source in SOURCES
    with pytest.raises(FrozenInstanceError):
        c.bid = 99.0


@pytest.mark.parametrize("champ", ["bid", "ask", "bid_qty", "ask_qty"])
@pytest.mark.parametrize("valeur", [0, -1.0, float("nan"), float("inf"), True, None, "1"])
def test_prix_et_quantites_invalides_refuses(champ, valeur):
    with pytest.raises(ValueError):
        cotation(**{champ: valeur})


def test_spread_croise_refuse():
    with pytest.raises(ValueError, match="croise"):
        cotation(bid=100.2, ask=100.1)


def test_reception_avant_requete_refusee():
    with pytest.raises(ValueError, match="requete"):
        cotation(t_requete_ms=2_000, t_recu_ms=1_999)


@pytest.mark.parametrize("champ", ["t_requete_ms", "t_recu_ms", "t_mono_ns"])
@pytest.mark.parametrize("valeur", [-1, 1.5, True, None])
def test_horodatages_invalides_refuses(champ, valeur):
    with pytest.raises(ValueError, match="horodatage"):
        cotation(**{champ: valeur})


def test_t_marche_absent_reste_absent_et_jamais_copie():
    c = cotation()
    assert c.t_marche_ms is None
    assert cotation(t_marche_ms=1_040).t_marche_ms == 1_040
    with pytest.raises(ValueError, match="horodatage"):
        cotation(t_marche_ms=-5)


@pytest.mark.parametrize("source", ["", " synthetic", "bourse_inconnue", None])
def test_source_hors_liste_refusee(source):
    with pytest.raises(ValueError, match="source"):
        cotation(source=source)


def test_pair_vide_refusee():
    with pytest.raises(ValueError, match="pair"):
        cotation(pair=" ")
