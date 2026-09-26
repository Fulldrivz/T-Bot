import pytest

from tbot.poste.session import ConfigSession, EtatSession, MagasinSession

PAYLOAD = {
    "name": "Session manuelle",
    "instrument": "BTCUSDT",
    "initial_capital": 1000.0,
    "account_mode": "manual",
    "feed_mode": "synthetic",
    "fee_bps": 10.0,
    "slippage_bps": 5.0,
    "risk_pct": 0.01,
    "max_position_pct": 0.25,
    "max_portfolio_pct": 0.75,
    "stop_loss_pct": 0.02,
    "take_profit_pct": 0.04,
    "horizon_ms": 86_400_000,
    "seed": 7,
}


def test_config_depuis_payload_et_defauts_de_fill():
    c = ConfigSession.depuis_payload(PAYLOAD, id="s1", created_at_ms=1_000)
    assert c.market == "binance_spot" and c.account_currency == "USDT" and c.seed == 7
    m = c.modele_fill()
    assert (m.delai_ms, m.ttl_ms, m.glissement_bps, m.cadence_cotations_ms) == (
        2_000,
        60_000,
        5.0,
        5_000,
    )
    assert c.vers_dict()["initial_capital"] == 1000.0


@pytest.mark.parametrize(
    "champ",
    [
        "name",
        "instrument",
        "initial_capital",
        "account_mode",
        "feed_mode",
        "fee_bps",
        "risk_pct",
        "stop_loss_pct",
        "take_profit_pct",
    ],
)
def test_champ_absent_refuse(champ):
    payload = dict(PAYLOAD)
    del payload[champ]
    with pytest.raises(ValueError, match=champ):
        ConfigSession.depuis_payload(payload, id="s1", created_at_ms=1_000)


@pytest.mark.parametrize(
    "changement",
    [
        {"initial_capital": 0},
        {"initial_capital": float("nan")},
        {"account_mode": "robot"},
        {"feed_mode": "public"},
        {"risk_pct": 1.5},
        {"stop_loss_pct": 0.0},
        {"take_profit_pct": -0.1},
        {"fee_bps": -1},
        {"max_position_pct": 0.0},
        {"instrument": "btc usdt"},
    ],
)
def test_valeur_invalide_refusee(changement):
    with pytest.raises(ValueError):
        ConfigSession.depuis_payload(PAYLOAD | changement, id="s1", created_at_ms=1_000)


def test_magasin_ecrit_et_relit_config_et_etat(tmp_path):
    c = ConfigSession.depuis_payload(PAYLOAD, id="s1", created_at_ms=1_000)
    m = MagasinSession(tmp_path, "s1")
    assert not m.existe()
    m.ecrire_config(c)
    e = EtatSession()
    e.lifecycle, e.revision = "ready", 3
    m.ecrire_etat(e)
    assert m.existe() and m.lire_config() == c
    assert m.lire_etat().revision == 3 and m.lire_etat().lifecycle == "ready"
    assert MagasinSession.lister(tmp_path) == ["s1"]
    with pytest.raises(FileExistsError):
        m.ecrire_config(c)


def test_etat_refuse_un_cycle_de_vie_inconnu():
    e = EtatSession()
    e.lifecycle = "en_vol"
    with pytest.raises(ValueError, match="lifecycle"):
        e.vers_dict()
    with pytest.raises(ValueError, match="incomplet"):
        EtatSession.depuis_dict({"revision": 1})


def test_feed_mode_binance_est_le_nom_du_flux_public():
    c = ConfigSession.depuis_payload(PAYLOAD | {"feed_mode": "binance"}, id="s1", created_at_ms=1)
    assert c.feed_mode == "binance"
