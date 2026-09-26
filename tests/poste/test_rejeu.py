from tbot.poste.horloge import HorlogeSimulee
from tbot.poste.rejeu import ledgers_identiques, rejouer
from tbot.poste.service import Service
from tbot.poste.session import MagasinSession

CONFIG = {
    "instrument": "BTCUSDT", "initial_capital": 1000.0, "account_mode": "manual",
    "feed_mode": "synthetic", "fee_bps": 10.0, "slippage_bps": 5.0, "risk_pct": 0.02,
    "max_position_pct": 0.25, "max_portfolio_pct": 0.75, "stop_loss_pct": 0.02,
    "take_profit_pct": 0.04, "seed": 5,
}
CREATION = {"request_id": "c1", "expected_revision": 0, "name": "m", "config": CONFIG}


def test_une_session_se_rejoue_a_l_identique_depuis_son_journal(tmp_path):
    s = Service(tmp_path / "paper", HorlogeSimulee(1_000_000))
    sid = s.create_session(CREATION)["id"]
    s.command(sid, "start", {"request_id": "c2", "expected_revision": None})
    for i in range(8):
        if i == 1:
            s.command(sid, "order", {"request_id": "o1", "expected_revision": None,
                                     "notional": 120.0, "stop_loss_pct": 0.02,
                                     "take_profit_pct": 0.04})
        if i == 5:
            d = s.snapshot(sid)["positions"][0]["decision_id"]
            s.command(sid, "close", {"request_id": "o2", "expected_revision": None,
                                     "decision_id": d})
        s.horloge.avancer(5_000)
        s.tick_all()
    assert len(s.snapshot(sid)["orders"]) == 2
    s.close()
    source = MagasinSession(tmp_path / "paper", sid)
    ledger_rejoue = rejouer(source, tmp_path / "rejeu")
    assert ledgers_identiques(source.chemin_ledger, ledger_rejoue)
    assert not ledgers_identiques(source.chemin_ledger, tmp_path / "inexistant.sqlite")
