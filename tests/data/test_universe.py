import pytest

from tbot.data.universe import selectionner_univers


class ClientFactice:
    def __init__(self, symboles):
        self._symboles = symboles

    def get_exchange_symbols(self, quote="USDT"):
        return self._symboles


def test_l_univers_est_borne_a_la_taille_demandee():
    client = ClientFactice([f"AAA{i}USDT" for i in range(200)])
    assert len(selectionner_univers(client, taille=60)) == 60


def test_les_paires_a_effet_de_levier_sont_exclues():
    """UP/DOWN/BULL/BEAR sont des tokens a levier, pas du spot comparable."""
    client = ClientFactice(["BTCUSDT", "BTCUPUSDT", "BTCDOWNUSDT", "ETHBULLUSDT", "ETHUSDT"])
    univers = selectionner_univers(client, taille=10)
    assert "BTCUSDT" in univers and "ETHUSDT" in univers
    for exclu in ("BTCUPUSDT", "BTCDOWNUSDT", "ETHBULLUSDT"):
        assert exclu not in univers


def test_les_stablecoins_sont_exclus():
    client = ClientFactice(["BTCUSDT", "USDCUSDT", "FDUSDUSDT", "TUSDUSDT", "ETHUSDT"])
    univers = selectionner_univers(client, taille=10)
    assert univers == ["BTCUSDT", "ETHUSDT"]


def test_btc_et_eth_sont_toujours_presents_comme_ancres():
    """BTC sert de benchmark obligatoire (spec §7.3)."""
    client = ClientFactice([f"AAA{i}USDT" for i in range(100)] + ["BTCUSDT", "ETHUSDT"])
    univers = selectionner_univers(client, taille=5)
    assert "BTCUSDT" in univers
    assert "ETHUSDT" in univers


def test_un_univers_vide_est_refuse():
    with pytest.raises(ValueError):
        selectionner_univers(ClientFactice([]), taille=10)
