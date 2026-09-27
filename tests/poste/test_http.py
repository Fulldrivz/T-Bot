"""Contrat transport : service double explicite, aucune connexion de marche."""

import http.client
import json
import threading

import pytest

from tbot.poste.http import MAX_BODY, STATIQUES, make_server


class FakeService:
    def __init__(self):
        self.calls = []

    def list_sessions(self):
        return {"sessions": [{"id": "demo"}]}

    def snapshot(self, sid):
        if sid == "missing":
            raise KeyError("session inconnue")
        if sid == "broken":
            raise ArithmeticError("secret-local-path")
        if sid == "nonfinite":
            return {"equity": float("inf")}
        return {"id": sid, "revision": 1}

    def create_session(self, payload):
        self.calls.append(("create", payload))
        return {"id": "new", "revision": 0}

    def events(self, sid, after=0, limit=100):
        return {"events": [], "next_cursor": after, "limit": limit, "id": sid}

    def command(self, sid, action, payload):
        self.calls.append((sid, action, payload))
        if payload.get("expected_revision") == 99:
            raise RuntimeError("revision obsolete")
        return {"command": {"id": payload["request_id"]}, "snapshot": self.snapshot(sid)}

    def get_command(self, sid, request_id):
        return {"command": {"id": request_id, "session_id": sid}}


@pytest.fixture
def api(tmp_path):
    (tmp_path / "index.html").write_text("<title>Paper</title>")
    service = FakeService()
    server = make_server(service, port=0, web_root=tmp_path, capabilities={"manual": True})
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server, service
    server.shutdown()
    server.server_close()
    thread.join(timeout=3)
    assert not thread.is_alive()


def request(api, path="/api/sessions", method="GET", data=None, headers=None, body=None):
    server = api[0]
    port = server.server_address[1]
    values = {"Host": f"127.0.0.1:{port}"}
    if method == "POST":
        values.update({"Origin": f"http://127.0.0.1:{port}",
                       "X-CSRF-Token": server.csrf_token, "Content-Type": "application/json"})
    values.update(headers or {})
    if data is not None:
        body = json.dumps(data)
    client = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        client.request(method, path, body=body, headers=values)
        result = client.getresponse()
        return result.status, dict(result.getheaders()), result.read()
    finally:
        client.close()


def test_bootstrap_and_no_order_route(api):
    status, headers, raw = request(api, "/api/bootstrap")
    data = json.loads(raw)
    assert status == 200 and data["paper_only"] is True
    assert data["csrf_token"] == api[0].csrf_token
    assert data["capabilities"] == {"manual": True}
    assert headers["Cache-Control"] == "no-store"
    assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]
    assert "Access-Control-Allow-Origin" not in headers
    assert request(api, "/api/v3/order")[0] == 404


@pytest.mark.parametrize("headers", [
    {"Host": "evil.example"}, {"Origin": "https://evil.example"},
    {"Origin": "null"}, {"Sec-Fetch-Site": "cross-site"},
])
def test_external_requests_refused(api, headers):
    assert request(api, headers=headers)[0] == 403


@pytest.mark.parametrize("headers", [
    {"X-CSRF-Token": "wrong"}, {"Origin": ""}, {"X-CSRF-Token": ""},
])
def test_mutation_requires_origin_and_token(api, headers):
    assert request(api, method="POST", data={}, headers=headers)[0] == 403
    assert api[1].calls == []


def test_routes_and_mutations(api):
    assert request(api, "/")[2] == b"<title>Paper</title>"
    assert json.loads(request(api)[2]) == {"sessions": [{"id": "demo"}]}
    payload = {"request_id": "req1", "expected_revision": 0}
    assert request(api, method="POST", data=payload)[0] == 201
    for action in ("start", "pause", "stop", "order", "close"):
        result = request(api, f"/api/sessions/demo/{action}", "POST", payload)
        assert result[0] == 200
        assert api[1].calls[-1] == ("demo", action, payload)
    raw = request(api, "/api/sessions/demo/commands/req1")[2]
    assert json.loads(raw)["command"]["id"] == "req1"


@pytest.mark.parametrize("path", [
    "/../CONTEXT.md", "/%2e%2e/CONTEXT.md", "/data/klines", "/api/sessions/demo/live",
    "/api/sessions/demo/../../file", "/api/sessions/demo/snapshot/extra",
])
def test_only_allowlisted_paths(api, path):
    assert request(api, path)[0] == 404


@pytest.mark.parametrize("body", [
    "[]", "null", "{", '{"x": NaN}', '{"x": Infinity}', '{"x":1,"x":2}', '{"x":1e999}',
])
def test_invalid_json(api, body):
    assert request(api, method="POST", body=body)[0] == 400
    assert api[1].calls == []


@pytest.mark.parametrize("data", [
    {}, {"request_id": "x", "expected_revision": True},
    {"request_id": "x", "expected_revision": -1},
    {"request_id": "../x", "expected_revision": 1},
])
def test_command_envelope(api, data):
    assert request(api, method="POST", data=data)[0] == 400


def test_body_limits(api):
    assert request(api, method="POST", body="x" * (MAX_BODY + 1))[0] == 413
    assert request(api, method="POST", body="{}", headers={"Content-Type": "text/plain"})[0] == 415
    result = request(api, method="POST", body="{}", headers={"Transfer-Encoding": "chunked"})
    assert result[0] == 400


@pytest.mark.parametrize("query", ["limit=501", "limit=0", "after=-1", "limit=1&limit=2"])
def test_pagination_bounds(api, query):
    assert request(api, "/api/sessions/demo/events?" + query)[0] == 400


def test_pagination_and_error_translation(api):
    raw = request(api, "/api/sessions/demo/events?after=42&limit=30")[2]
    assert json.loads(raw)["next_cursor"] == 42
    assert json.loads(raw)["limit"] == 30
    assert request(api, "/api/sessions/missing/snapshot")[0] == 404
    status, _, raw = request(api, "/api/sessions/broken/snapshot")
    assert status == 500 and b"secret-local-path" not in raw
    assert request(api, "/api/sessions/nonfinite/snapshot")[0] == 500
    data = {"request_id": "r", "expected_revision": 99}
    assert request(api, "/api/sessions/demo/order", "POST", data)[0] == 409


@pytest.mark.parametrize("method", ["PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"])
def test_other_methods_refused(api, method):
    assert request(api, method=method)[0] == 405


def test_static_symlink_cannot_leave_web_root(api, tmp_path):
    outside = tmp_path.parent / "not-public.txt"
    outside.write_text("private")
    (tmp_path / "index.html").unlink()
    (tmp_path / "index.html").symlink_to(outside)
    assert request(api, "/")[0] == 404


@pytest.mark.parametrize(
    "module", ["app", "chart", "views", "freshness", "comparison", "comparison-model"]
)
def test_web_modules_served_locally(api, tmp_path, module):
    (tmp_path / f"{module}.js").write_text("export const local = true;")
    status, headers, body = request(api, f"/{module}.js")
    assert status == 200 and headers["Content-Type"].startswith("text/javascript")
    assert body == b"export const local = true;"


def test_bind_loopback_and_port_validation(api):
    assert api[0].server_address[0] == "127.0.0.1"
    for port in (-1, 65536, True):
        with pytest.raises(ValueError):
            make_server(FakeService(), port=port)


@pytest.fixture
def real_api(tmp_path):
    from tbot.poste.horloge import HorlogeSimulee
    from tbot.poste.service import Service

    clock = HorlogeSimulee(1_790_009_123_000)
    service = Service(tmp_path, clock, thread_dedie=True)
    server = make_server(service, port=0, capabilities={"manual": True})
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    try:
        yield (server, service), clock, tmp_path
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
        server.service.close()
        assert not thread.is_alive()


def test_real_web_bundle_has_all_allowlisted_assets(real_api):
    api, _, _ = real_api
    for path, (_, content_type) in STATIQUES.items():
        status, headers, body = request(api, path)
        assert status == 200, path
        assert headers["Content-Type"] == content_type, path
        assert body, path


@pytest.mark.parametrize("entries", [1, 2])
def test_http_real_service_trade_retry_restart_and_exit(real_api, entries):
    from tbot.poste.service import Service

    api, clock, root = real_api

    def post(path, payload, status=200):
        code, _, raw = request(api, path, "POST", payload)
        assert code == status, raw
        return json.loads(raw)

    creation = {"request_id": "create-real", "expected_revision": 0, "name": "HTTP reel",
                "config": {"instrument": "BTCUSDT", "account_mode": "manual",
                           "feed_mode": "synthetic", "initial_capital": 1000,
                           "fee_bps": 10, "slippage_bps": 5, "risk_pct": 0.01,
                           "max_position_pct": 0.25, "max_portfolio_pct": 0.75,
                           "stop_loss_pct": 0.02, "take_profit_pct": 0.04}}
    snap = post("/api/sessions", creation, 201)
    base = f"/api/sessions/{snap['id']}"
    start = {"request_id": "start-real", "expected_revision": snap["revision"]}
    snap = post(base + "/start", start)["snapshot"]
    assert post(base + "/start", start)["snapshot"]["revision"] == snap["revision"]
    for i in range(entries):
        order = {"request_id": f"buy-real-{i}", "expected_revision": snap["revision"],
                 "notional": 100, "stop_loss_pct": 0.02, "take_profit_pct": 0.04}
        result = post(base + "/order", order)
        assert result["command"]["status"] == "pending"
        snap = result["snapshot"]
    clock.avancer(5000)
    api[0].service.tick_all()
    snap = post(base + "/order", order)["snapshot"]
    assert len(snap["positions"]) == len(snap["orders"]) == entries
    assert all(order["status"] == "filled" for order in snap["orders"])
    assert 1000 - 100 * entries <= snap["account"]["cash"] < 1000
    account = snap["account"]
    assert account["equity"] - 1000 == pytest.approx(
        account["realized_pnl"] + account["unrealized_pnl"])
    assert sum(p["unrealized_pnl"] for p in snap["positions"]) == pytest.approx(
        account["unrealized_pnl"])
    cash = snap["account"]["cash"]
    conflict = post(base + "/order", order | {"notional": 101}, 409)
    assert conflict["error"]["code"] == "request_id_conflict"

    api[0].service.close()
    api[0].service = Service(root, clock, thread_dedie=True)
    resumed = post("/api/sessions", creation, 201)
    assert resumed["id"] == snap["id"] and resumed["account"]["cash"] == cash
    snap = post(base + "/order", order)["snapshot"]
    assert len(snap["positions"]) == entries and snap["lifecycle"] == "ready"
    post(base + "/start", {"request_id": "resume", "expected_revision": snap["revision"]})
    snap = json.loads(request(api, base + "/snapshot")[2])
    closes = []
    for i, position in enumerate(snap["positions"]):
        close = {"request_id": f"close-real-{i}", "expected_revision": snap["revision"],
                 "decision_id": position["decision_id"]}
        closes.append(close)
        snap = post(base + "/close", close)["snapshot"]
    clock.avancer(5000)
    api[0].service.tick_all()
    for close in closes:
        result = post(base + "/close", close)
        assert result["command"]["status"] == "filled"
        assert result["command"]["request_id"] == close["request_id"]
        snap = result["snapshot"]
    assert snap["positions"] == [] and len(snap["orders"]) == entries * 2
    assert all(order["status"] == "filled" for order in snap["orders"])
    assert snap["account"]["cash"] - 1000 == pytest.approx(snap["account"]["realized_pnl"])
    ended = post(base + "/stop", {"request_id": "stop", "expected_revision": snap["revision"]})
    assert ended["snapshot"]["lifecycle"] == "ended"
