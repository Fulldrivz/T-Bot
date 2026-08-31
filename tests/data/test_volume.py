import pytest

from tbot.data.binance_client import BinanceClient
from tbot.data.volume import VolumeStore


def test_le_volume_quote_est_lu_a_l_indice_7(monkeypatch):
    """parse_klines ecarte le volume quote : il faut un chemin dedie."""
    client = BinanceClient(pause_s=0.0)
    payload = [
        [1_000, "1.0", "2.0", "0.5", "1.5", "10", 2_000, "1234.5", 7, "0", "0", "0"],
        [2_000, "1.0", "2.0", "0.5", "1.5", "10", 3_000, "6789.0", 7, "0", "0", "0"],
    ]
    monkeypatch.setattr(client, "_get", lambda chemin, params, poids: payload)
    assert client.get_volume_quote_journalier("BTCUSDT", 0) == [
        (1_000, 1234.5),
        (2_000, 6789.0),
    ]


def test_un_payload_mal_forme_est_rejete(monkeypatch):
    from tbot.data.binance_client import ParseRejected

    client = BinanceClient(pause_s=0.0)
    monkeypatch.setattr(client, "_get", lambda chemin, params, poids: [[1, "2"]])
    with pytest.raises(ParseRejected):
        client.get_volume_quote_journalier("BTCUSDT", 0)


def test_le_store_ecrit_et_relit(tmp_path):
    s = VolumeStore(tmp_path)
    s.ecrire("BTC/USDT", [(0, 100.0), (86_400_000, 200.0)])
    assert s.lire("BTC/USDT") == {0: 100.0, 86_400_000: 200.0}


def test_la_moyenne_est_bornee_a_la_fenetre(tmp_path):
    s = VolumeStore(tmp_path)
    s.ecrire("BTC/USDT", [(0, 100.0), (86_400_000, 200.0), (2 * 86_400_000, 900.0)])
    assert s.moyenne_sur("BTC/USDT", 0, 86_400_001) == pytest.approx(150.0)


def test_une_fenetre_sans_donnee_leve(tmp_path):
    """Fail-closed : pas de volume, pas de selection — jamais un zero invente."""
    s = VolumeStore(tmp_path)
    s.ecrire("BTC/USDT", [(0, 100.0)])
    with pytest.raises(ValueError, match="aucun volume"):
        s.moyenne_sur("BTC/USDT", 10 * 86_400_000, 20 * 86_400_000)
