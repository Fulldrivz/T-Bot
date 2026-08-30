import pytest

from tbot.core.types import Candle
from tbot.data.klines import INTERVALLE_MS, KlineStore


def bougies(n: int, depart: int = 0) -> list[Candle]:
    return [
        Candle(
            open_time_ms=depart + i * INTERVALLE_MS,
            open=100.0 + i, high=101.0 + i, low=99.0 + i, close=100.5 + i, volume=10.0,
        )
        for i in range(n)
    ]


def test_ecrire_puis_lire_rend_les_memes_bougies(tmp_path):
    store = KlineStore(tmp_path)
    origine = bougies(50)
    store.ecrire("BTC/USDT", origine)
    relu = store.lire("BTC/USDT")
    assert len(relu) == 50
    assert relu[0] == origine[0]
    assert relu[-1] == origine[-1]


def test_les_bougies_sont_triees_par_temps_a_la_lecture(tmp_path):
    store = KlineStore(tmp_path)
    store.ecrire("BTC/USDT", list(reversed(bougies(20))))
    relu = store.lire("BTC/USDT")
    temps = [c.open_time_ms for c in relu]
    assert temps == sorted(temps)


def test_les_doublons_de_temps_sont_supprimes(tmp_path):
    store = KlineStore(tmp_path)
    store.ecrire("BTC/USDT", bougies(10) + bougies(10))
    assert len(store.lire("BTC/USDT")) == 10


def test_une_seconde_ecriture_fusionne_sans_perdre_la_premiere(tmp_path):
    store = KlineStore(tmp_path)
    store.ecrire("BTC/USDT", bougies(10, depart=0))
    store.ecrire("BTC/USDT", bougies(10, depart=10 * INTERVALLE_MS))
    assert len(store.lire("BTC/USDT")) == 20


def test_paire_absente_leve_une_erreur_explicite(tmp_path):
    store = KlineStore(tmp_path)
    with pytest.raises(FileNotFoundError):
        store.lire("INCONNU/USDT")


def test_paires_disponibles_liste_ce_qui_est_ecrit(tmp_path):
    store = KlineStore(tmp_path)
    store.ecrire("BTC/USDT", bougies(5))
    store.ecrire("ETH/USDT", bougies(5))
    assert store.paires_disponibles() == ["BTC/USDT", "ETH/USDT"]


def test_ecrire_une_liste_vide_est_refuse(tmp_path):
    store = KlineStore(tmp_path)
    with pytest.raises(ValueError):
        store.ecrire("BTC/USDT", [])
