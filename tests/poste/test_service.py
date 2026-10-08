import pytest

from tbot.poste.horloge import HorlogeSimulee
from tbot.poste.service import Service, ServiceError

CONFIG = {
    "instrument": "BTCUSDT",
    "initial_capital": 1000.0,
    "account_mode": "manual",
    "feed_mode": "synthetic",
    "fee_bps": 10.0,
    "slippage_bps": 5.0,
    "risk_pct": 0.02,
    "max_position_pct": 0.25,
    "max_portfolio_pct": 0.75,
    "stop_loss_pct": 0.02,
    "take_profit_pct": 0.04,
    "seed": 5,
}
CREATION = {"request_id": "c1", "expected_revision": 0, "name": "m", "config": CONFIG}


@pytest.fixture
def service(tmp_path):
    s = Service(tmp_path / "paper", HorlogeSimulee(1_000_000))
    yield s
    s.close()


def test_creation_puis_instantane_au_format_gele(service):
    snap = service.create_session(CREATION)
    assert snap["revision"] >= 0 and snap["lifecycle"] == "ready"
    assert snap["config"]["feed_mode"] == "synthetic" and snap["name"] == "m"
    assert snap["feed"]["source"] == "synthetic" and snap["account"]["cash"] == 1000.0
    assert set(snap) >= {
        "id",
        "name",
        "revision",
        "config",
        "lifecycle",
        "feed",
        "account",
        "positions",
        "orders",
        "candles",
        "versions",
        "incidents",
    }
    assert service.list_sessions()["sessions"][0]["id"] == snap["id"]
    assert service.create_session(CREATION)["id"] == snap["id"]  # idempotent sur request_id


def test_commandes_start_order_close_stop(service):
    sid = service.create_session(CREATION)["id"]
    r = service.command(sid, "start", {"request_id": "c2", "expected_revision": None})
    assert r["snapshot"]["lifecycle"] == "running"
    rev = r["snapshot"]["revision"]
    o = service.command(
        sid,
        "order",
        {
            "request_id": "c3",
            "expected_revision": rev,
            "notional": 150.0,
            "stop_loss_pct": 0.02,
            "take_profit_pct": 0.04,
        },
    )
    assert o["command"]["status"] == "pending" and o["command"]["request_id"] == "c3"
    service.horloge.avancer(5_000)
    service.tick_all()
    snap = service.snapshot(sid)
    assert len(snap["positions"]) == 1 and snap["orders"][0]["status"] == "filled"
    assert snap["feed"]["status"] == "fresh" and snap["feed"]["bid"] is not None
    assert snap["account"]["equity"] is not None and snap["account"]["drawdown_pct"] is not None
    assert service.get_command(sid, "c3")["command"]["request_id"] == "c3"
    d = snap["positions"][0]["decision_id"]
    service.command(
        sid, "close", {"request_id": "c4", "expected_revision": snap["revision"], "decision_id": d}
    )
    service.horloge.avancer(5_000)
    service.tick_all()
    assert service.snapshot(sid)["positions"] == []
    fin = service.command(
        sid, "stop", {"request_id": "c5", "expected_revision": service.snapshot(sid)["revision"]}
    )
    assert fin["snapshot"]["lifecycle"] == "ended"


def test_pause_puis_reprise(service):
    sid = service.create_session(CREATION)["id"]
    service.command(sid, "start", {"request_id": "c2", "expected_revision": None})
    p = service.command(sid, "pause", {"request_id": "c3", "expected_revision": None})
    assert p["snapshot"]["lifecycle"] == "paused"
    r = service.command(sid, "start", {"request_id": "c4", "expected_revision": None})
    assert r["snapshot"]["lifecycle"] == "running"


def test_erreurs_traduites(service):
    with pytest.raises(ServiceError) as e:
        service.snapshot("inconnue")
    assert e.value.status == 404
    sid = service.create_session(CREATION)["id"]
    with pytest.raises(ServiceError) as e:
        service.command(sid, "start", {"request_id": "c2", "expected_revision": 99})
    assert e.value.status == 409 and e.value.code == "revision_conflict"
    with pytest.raises(ServiceError) as e:
        service.command(sid, "envoler", {"request_id": "c9", "expected_revision": None})
    assert e.value.status == 400
    with pytest.raises(ServiceError) as e:
        service.command(
            sid,
            "order",
            {
                "request_id": "c10",
                "expected_revision": None,
                "notional": 10.0,
                "stop_loss_pct": 0.02,
                "take_profit_pct": 0.04,
            },
        )
    assert e.value.status == 409  # pas en cours
    with pytest.raises(ServiceError) as e:
        publique = CONFIG | {"feed_mode": "binance"}
        service.create_session(CREATION | {"request_id": "c7", "config": publique})
    assert e.value.code == "public_feed_unavailable"
    with pytest.raises(ServiceError) as e:
        service.create_session({"name": "sans id", "config": CONFIG})
    assert e.value.status == 400
    assert isinstance(e.value, RuntimeError)


def test_evenements_pagines(service):
    sid = service.create_session(CREATION)["id"]
    service.command(sid, "start", {"request_id": "c2", "expected_revision": None})
    service.tick_all()
    page = service.events(sid, after=0, limit=1)
    assert len(page["events"]) == 1 and page["next_cursor"] >= 1
    assert set(page["events"][0]) >= {"id", "ts_ms", "type", "message", "details"}


def test_sessions_relues_apres_redemarrage_du_service(tmp_path):
    h = HorlogeSimulee(1_000_000)
    s = Service(tmp_path / "paper", h)
    sid = s.create_session(CREATION)["id"]
    s.command(sid, "start", {"request_id": "c2", "expected_revision": None})
    s.close()
    s2 = Service(tmp_path / "paper", h)
    assert [x["id"] for x in s2.list_sessions()["sessions"]] == [sid]
    assert s2.snapshot(sid)["lifecycle"] == "ready"
    s2.close()


def test_retry_d_une_commande_deja_executee_rend_le_meme_resultat_sans_reexecuter(service):
    sid = service.create_session(CREATION)["id"]
    a = service.command(sid, "start", {"request_id": "c2", "expected_revision": None})
    rev_apres = a["snapshot"]["revision"]
    # la revision a change depuis : un retry IDENTIQUE doit quand meme reussir, sans relancer
    b = service.command(sid, "start", {"request_id": "c2", "expected_revision": rev_apres - 1})
    assert b["command"]["request_id"] == "c2" and b["snapshot"]["lifecycle"] == "running"
    assert b["snapshot"]["revision"] == rev_apres  # rien n'a ete re-execute
    o = service.command(
        sid,
        "order",
        {
            "request_id": "c3",
            "expected_revision": None,
            "notional": 50.0,
            "stop_loss_pct": 0.02,
            "take_profit_pct": 0.04,
        },
    )
    service.horloge.avancer(5_000)
    service.tick_all()
    o2 = service.command(
        sid,
        "order",
        {
            "request_id": "c3",
            "expected_revision": 0,
            "notional": 50.0,
            "stop_loss_pct": 0.02,
            "take_profit_pct": 0.04,
        },
    )
    assert o2["command"]["status"] == "filled" and len(o2["snapshot"]["orders"]) == 1
    with pytest.raises(ServiceError) as e:
        service.command(
            sid,
            "order",
            {
                "request_id": "c3",
                "expected_revision": None,
                "notional": 51.0,
                "stop_loss_pct": 0.02,
                "take_profit_pct": 0.04,
            },
        )
    assert e.value.code == "request_id_conflict"
    assert o["command"]["status"] == "pending"


def test_creation_meme_id_contenu_different_est_un_conflit(service):
    service.create_session(CREATION)
    with pytest.raises(ServiceError) as e:
        service.create_session(CREATION | {"name": "autre"})
    assert e.value.status == 409 and e.value.code == "request_id_conflict"


def test_stop_depuis_ready_termine_une_session_vide(service):
    sid = service.create_session(CREATION)["id"]
    r = service.command(sid, "stop", {"request_id": "c2", "expected_revision": None})
    assert r["snapshot"]["lifecycle"] == "ended"


def test_service_a_thread_dedie_sert_depuis_d_autres_threads(tmp_path):
    import threading

    s = Service(tmp_path / "paper", HorlogeSimulee(1_000_000), thread_dedie=True)
    try:
        sid = s.create_session(CREATION)["id"]
        resultats = {}

        def depuis_un_autre_thread():
            depart = {"request_id": "c2", "expected_revision": None}
            resultats["snap"] = s.command(sid, "start", depart)
            s.tick_all()
            resultats["apres"] = s.snapshot(sid)

        fil = threading.Thread(target=depuis_un_autre_thread)
        fil.start()
        fil.join(timeout=10)
        assert not fil.is_alive()
        assert resultats["snap"]["snapshot"]["lifecycle"] == "running"
        assert resultats["apres"]["feed"]["status"] == "fresh"
        assert s.thread_proprietaire() is not threading.current_thread()
    finally:
        s.close()


def test_fabrique_publique_recoit_la_config_et_la_frontiere(tmp_path):
    from tbot.poste.fills import FiltresSymbole
    from tbot.poste.flux_synthetique import FluxSynthetique

    appels = []
    h = HorlogeSimulee(1_000_000)

    def fabrique(config, depuis_ms):
        appels.append((config.instrument, config.created_at_ms, depuis_ms))
        flux = FluxSynthetique(config.instrument, 100.0, 1, h)
        return flux, flux, FiltresSymbole(0.001, 5.0)

    s = Service(tmp_path / "paper", h, fabrique_flux_public=fabrique)
    creation = CREATION | {"config": CONFIG | {"feed_mode": "binance"}}
    sid = s.create_session(creation)["id"]
    assert appels == [("BTCUSDT", 1_000_000, 1_000_000)]  # frontiere = creation, jamais avant
    s.command(sid, "start", {"request_id": "c2", "expected_revision": None})
    h.avancer(130_000)
    s.tick_all()  # deux bougies closes observees
    derniere = s.snapshot(sid)["candles"][-1]["time"] * 1000
    s.close()
    s2 = Service(tmp_path / "paper", h, fabrique_flux_public=fabrique)
    assert appels[-1] == (
        "BTCUSDT",
        1_000_000,
        derniere + 60_000,
    )  # reprise apres la derniere observee
    s2.close()


BOT = CONFIG | {
    "account_mode": "bot",
    "horizon_ms": 3_600_000,
    "signal_policy": {"signal": "fade_de_spike", "params": {"seuil_pct": -1.5}, "version": "v1"},
}


def test_session_bot_expose_version_strategie_et_catalogue(tmp_path):
    s = Service(tmp_path / "paper", HorlogeSimulee(1_000_000))
    try:
        snap = s.create_session(
            {"request_id": "b1", "expected_revision": 0, "name": "bot", "config": BOT}
        )
        assert snap["strategy"]["state"] == "preparing" and snap["strategy"]["version"] == "v1"
        assert snap["strategy"]["required_bars"] == 31 and snap["manual_interventions"] == 0
        v = snap["versions"][0]
        assert v["id"] == "v1" and len(v["fingerprint"]) == 16
        assert v["policy"] == {"signal": "fade_de_spike", "params": {"seuil_pct": -1.5}}
        assert v["effective"]["take_profit_pct"] == 0.04 and v["effective"]["fee_bps"] == 10.0
        assert v["declared_at_ms"] == 1_000_000 and (
            v["sha_git"] is None or len(v["sha_git"]) == 40
        )
        lignes = (tmp_path / "paper" / "catalogue_versions.jsonl").read_text().splitlines()
        assert len(lignes) == 1 and '"session_id"' in lignes[0] and '"fingerprint"' in lignes[0]
        s.command(snap["id"], "start", {"request_id": "b2", "expected_revision": None})
        with pytest.raises(ServiceError) as e:
            s.command(
                snap["id"],
                "order",
                {
                    "request_id": "b3",
                    "expected_revision": None,
                    "notional": 50.0,
                    "stop_loss_pct": 0.02,
                    "take_profit_pct": 0.04,
                },
            )
        assert e.value.status == 409 and "compte bot" in e.value.message
        manuel = s.create_session(CREATION)
        assert manuel["strategy"] is None and manuel["versions"] == []
        assert len((tmp_path / "paper" / "catalogue_versions.jsonl").read_text().splitlines()) == 1
    finally:
        s.close()


def test_session_bot_refusee_sans_politique_valide(service):
    with pytest.raises(ServiceError) as e:
        service.create_session(
            {
                "request_id": "b9",
                "expected_revision": 0,
                "name": "bot",
                "config": CONFIG | {"account_mode": "bot"},
            }
        )
    assert e.value.status == 400 and "signal_policy" in e.value.message
