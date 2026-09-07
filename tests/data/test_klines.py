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


def test_divergences_compte_les_bougies_qu_une_ecriture_changerait(tmp_path):
    """Ruling C20. `ecrire` dedoublonne en gardant la DERNIERE version : une
    source qui repasse sur des bougies deja stockees les ecrase en silence.
    `divergences` est la trace de ce qui changerait — un COMPTAGE exact (aucune
    tolerance), jamais une mesure."""
    store = KlineStore(tmp_path)
    origine = bougies(50)
    assert store.divergences("BTC/USDT", origine) == 0  # rien de stocke encore
    store.ecrire("BTC/USDT", origine)

    assert store.divergences("BTC/USDT", origine) == 0  # a l'identique
    modifiee = [*origine[:3],
                Candle(open_time_ms=origine[3].open_time_ms, open=origine[3].open,
                       high=origine[3].high, low=origine[3].low,
                       close=origine[3].close + 0.01, volume=origine[3].volume),
                *origine[4:]]
    assert store.divergences("BTC/USDT", modifiee) == 1
    # Un volume different compte aussi, et deux ecarts font deux.
    autre = [*modifiee[:10],
             Candle(open_time_ms=origine[10].open_time_ms, open=origine[10].open,
                    high=origine[10].high, low=origine[10].low,
                    close=origine[10].close, volume=origine[10].volume + 1.0),
             *modifiee[11:]]
    assert store.divergences("BTC/USDT", autre) == 2
    # Hors de la fenetre stockee : aucune bougie preexistante, donc aucun ecart.
    assert store.divergences("BTC/USDT", bougies(5, depart=10**12)) == 0
