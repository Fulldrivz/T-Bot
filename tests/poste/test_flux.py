import pytest

from tbot.core.types import Candle
from tbot.poste.flux_bougies import LecteurBougies
from tbot.poste.flux_cotations import LecteurCotations
from tbot.poste.flux_synthetique import FluxSynthetique
from tbot.poste.horloge import HorlogeSimulee


def test_flux_synthetique_deterministe_et_valide():
    a = FluxSynthetique("BTCUSDT", 100.0, seed=3, horloge=HorlogeSimulee(60_000))
    b = FluxSynthetique("BTCUSDT", 100.0, seed=3, horloge=HorlogeSimulee(60_000))
    ca, cb = a.cotation(), b.cotation()
    assert ca.bid == cb.bid and ca.ask == cb.ask and ca.source == "synthetic" and ca.bid < ca.ask
    assert ca.t_requete_ms == 60_000 and ca.t_recu_ms == 60_000 and ca.t_marche_ms is None


def test_flux_synthetique_bougies_closes_par_minute():
    h = HorlogeSimulee(0)  # creation pile sur une frontiere de minute : la minute 0 est complete
    f = FluxSynthetique("BTCUSDT", 100.0, seed=1, horloge=h)
    assert f.bougies_closes(jusqua_ms=59_999) == []
    b = f.bougies_closes(jusqua_ms=180_000)
    assert [x.open_time_ms for x in b] == [0, 60_000, 120_000]
    assert all(x.low <= x.open <= x.high and x.low <= x.close <= x.high and x.volume > 0 for x in b)
    assert f.bougies_closes(jusqua_ms=180_000) == []  # deja rendues


def test_flux_synthetique_ne_fabrique_rien_avant_sa_creation_et_borne_le_rattrapage():
    h = HorlogeSimulee(1_700_000_000_000)  # vraie date, au milieu d'une minute
    f = FluxSynthetique("BTCUSDT", 100.0, seed=2, horloge=h)
    assert f.bougies_closes(jusqua_ms=h.utc_ms()) == []
    premiere = -(-1_700_000_000_000 // 60_000) * 60_000  # 1re minute COMPLETE apres creation
    assert premiere > 1_700_000_000_000
    b = f.bougies_closes(jusqua_ms=premiere + 2 * 60_000)
    assert [x.open_time_ms for x in b] == [premiere, premiere + 60_000]
    assert len(f.bougies_closes(jusqua_ms=h.utc_ms() + 30 * 24 * 3_600_000)) == 10_000


def test_flux_synthetique_parametres_invalides():
    with pytest.raises(ValueError):
        FluxSynthetique("BTCUSDT", 0.0, seed=1, horloge=HorlogeSimulee(0))


def test_lecteur_cotations_capture_requete_et_reception():
    h = HorlogeSimulee(10_000)

    def lire(pairs):
        h.avancer(40)
        return [
            {"symbol": "BTCUSDT", "bidPrice": "100.0", "bidQty": "2", "askPrice": "100.1",
             "askQty": "3"}
        ]

    c = LecteurCotations(lire, h, "binance_public").lire_cotations(["BTCUSDT"])[0]
    assert (c.t_requete_ms, c.t_recu_ms, c.t_marche_ms) == (10_000, 10_040, None)
    assert c.bid == 100.0 and c.ask_qty == 3.0 and c.source == "binance_public"


def test_lecteur_cotations_refuse_un_dict_incomplet():
    lecteur = LecteurCotations(
        lambda pairs: [{"symbol": "BTCUSDT", "bidPrice": "1"}], HorlogeSimulee(0), "binance_public"
    )
    with pytest.raises(ValueError, match="incomplete"):
        lecteur.lire_cotations(["BTCUSDT"])


def candle(t, v=1.0):
    return Candle(t, 100.0, 101.0, 99.0, 100.5, v)


def test_lecteur_bougies_ne_rend_que_les_closes_et_jamais_la_courante():
    h = HorlogeSimulee(185_000)  # 03:05 : la bougie 120_000 est close depuis 5 s -> incluse
    serie = [candle(0), candle(60_000), candle(120_000), candle(180_000)]
    lecteur = LecteurBougies(lambda pair, depuis: serie, h, "binance_public")
    assert [b.open_time_ms for b in lecteur.bougies_closes("BTCUSDT", 0)] == [0, 60_000, 120_000]
    h2 = HorlogeSimulee(184_999)
    lecteur2 = LecteurBougies(lambda pair, depuis: [candle(120_000)], h2, "binance_public")
    assert lecteur2.bougies_closes("BTCUSDT", 0) == []


def test_lecteur_bougies_refuse_le_desordre_et_le_doublon():
    h = HorlogeSimulee(500_000)
    for serie in ([candle(60_000), candle(0)], [candle(0), candle(0)]):
        with pytest.raises(ValueError, match="ordre"):
            LecteurBougies(lambda pair, depuis, s=serie: s, h, "binance_public").bougies_closes(
                "BTCUSDT", 0
            )
