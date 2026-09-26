import pytest

from tbot.core.types import Candle
from tbot.poste.flux_public import SourcePublique, filtres_depuis_exchange_info
from tbot.poste.horloge import HorlogeSimulee


def test_source_publique_adapte_les_deux_lecteurs():
    h = HorlogeSimulee(185_000)
    lectures = []

    def lire_cotations(pairs):
        lectures.append(("cot", tuple(pairs)))
        return [{"symbol": "BTCUSDT", "bidPrice": "100", "bidQty": "1", "askPrice": "100.1",
                 "askQty": "1"}]

    def lire_klines(pair, depuis):
        lectures.append(("kl", pair, depuis))
        return [Candle(t, 1.0, 1.0, 1.0, 1.0, 1.0) for t in (0, 60_000, 120_000, 180_000)]

    src = SourcePublique("BTCUSDT", lire_cotations, lire_klines, h, depuis_ms=60_000)
    c = src.cotation()
    assert c.pair == "BTCUSDT" and c.source == "binance_public" and c.t_marche_ms is None
    b = src.bougies_closes(jusqua_ms=h.utc_ms())
    assert [x.open_time_ms for x in b] == [60_000, 120_000]
    assert src.bougies_closes(jusqua_ms=h.utc_ms()) == []  # rien de neuf : aucune requete
    assert lectures[0] == ("cot", ("BTCUSDT",))
    assert lectures[1][2] == 60_000 and len(lectures) == 2  # jamais avant la frontiere


def test_source_publique_refuse_un_autre_symbole():
    src = SourcePublique(
        "BTCUSDT",
        lambda pairs: [{"symbol": "ETHUSDT", "bidPrice": "1", "bidQty": "1", "askPrice": "1.1",
                        "askQty": "1"}],
        lambda pair, depuis: [], HorlogeSimulee(0),
    )
    with pytest.raises(ValueError, match="BTCUSDT"):
        src.cotation()


def test_filtres_depuis_exchange_info_fail_closed():
    info = {"symbols": [{"symbol": "BTCUSDT", "filters": [
        {"filterType": "LOT_SIZE", "stepSize": "0.00001000"},
        {"filterType": "NOTIONAL", "minNotional": "5.00000000"},
    ]}]}
    f = filtres_depuis_exchange_info(info, "BTCUSDT")
    assert f.pas_qty == pytest.approx(0.00001) and f.min_notional == pytest.approx(5.0)
    with pytest.raises(ValueError, match="LOT_SIZE"):
        filtres_depuis_exchange_info({"symbols": [{"symbol": "BTCUSDT", "filters": []}]}, "BTCUSDT")
    with pytest.raises(ValueError, match="ETHUSDT"):
        filtres_depuis_exchange_info(info, "ETHUSDT")


def test_aucune_requete_klines_avant_la_premiere_minute_complete_autorisee():
    """CX-012 : creation a 185 000 ms ; la premiere minute complete autorisee ouvre a 240 000 et
    n'est close qu'a 300 000 (+ marge). Avant cela, AUCUNE requete ne part."""
    from tbot.data.binance_client import BinanceClient

    appels = []
    h = HorlogeSimulee(185_000)

    def lire_klines(pair, depuis):
        appels.append(depuis)
        return BinanceClient().parse_klines([])  # le vrai parseur rejette une reponse vide

    src = SourcePublique("BTCUSDT", lambda pairs: [], lire_klines, h, depuis_ms=185_000)
    assert src.bougies_closes(jusqua_ms=185_000) == [] and appels == []
    h.avancer(300_000 + 5_000 - 185_000 - 1)  # juste avant la cloture + marge
    assert src.bougies_closes(jusqua_ms=h.utc_ms()) == [] and appels == []


def test_un_rejet_du_parseur_devient_une_erreur_de_flux_pas_une_panne():
    """Une fois la minute close, une reponse vide rejetee par le parseur est une erreur de FLUX
    (ValueError, classee par le pilote comme incident), jamais une exception inconnue."""
    from tbot.data.binance_client import BinanceClient

    h = HorlogeSimulee(400_000)

    def lire_klines(pair, depuis):
        return BinanceClient().parse_klines([])

    src = SourcePublique("BTCUSDT", lambda pairs: [], lire_klines, h, depuis_ms=185_000)
    with pytest.raises(ValueError, match="payload_vide"):
        src.bougies_closes(jusqua_ms=h.utc_ms())
