"""Double UI uniquement : valeurs fictives, AUCUN moteur de trading ou cours reel.

Ne jamais importer ce module depuis tbot ou le lanceur de simulation de production.
Les transitions ci-dessous servent a exercer le DOM et le contrat HTTP, pas le PnL.
"""

import copy
import math
import time


def _snapshot(sid: str, name: str, config: dict) -> dict:
    now = int(time.time() * 1000)
    start = now // 60000 * 60 - 180 * 60
    bars = []
    previous = 62400.0
    for i in range(180):
        close = 62400 + i * 2.5 + math.sin(i * 0.21) * 115 + math.sin(i * 0.89) * 22
        bars.append({"time": start + i * 60, "open": previous,
                     "high": max(previous, close) + 14, "low": min(previous, close) - 19,
                     "close": close, "volume": 8 + abs(math.sin(i)) * 26})
        previous = close
    return {"id": sid, "name": name, "revision": 0, "config": config,
            "lifecycle": "ready", "feed": {"status": "fresh", "source": "synthetic",
            "received_at_ms": now, "bid": previous, "ask": previous + 4},
            "account": {"cash": config["initial_capital"], "equity": config["initial_capital"],
                        "realized_pnl": 0, "unrealized_pnl": 0, "drawdown_pct": 0},
            "positions": [], "orders": [], "candles": bars, "versions": [], "incidents": []}


class UIFixtureService:
    def __init__(self):
        self.sessions = {}
        self.commands = {}
        self.events_by_session = {}

    def list_sessions(self):
        return {"sessions": copy.deepcopy(list(self.sessions.values()))}

    def create_session(self, payload):
        rid = payload["request_id"]
        if rid in self.commands:
            return copy.deepcopy(self.commands[rid])
        if payload["config"]["feed_mode"] != "synthetic":
            raise ValueError("Fixture UI : seules les donnees fictives sont disponibles")
        sid = f"ui-{len(self.sessions) + 1}"
        self.sessions[sid] = _snapshot(sid, payload["name"], payload["config"])
        self.events_by_session[sid] = []
        result = self.snapshot(sid)
        self.commands[rid] = result
        return copy.deepcopy(result)

    def snapshot(self, session_id):
        return copy.deepcopy(self.sessions[session_id])

    def events(self, session_id, after=0, limit=100):
        rows = [e for e in self.events_by_session[session_id] if e["id"] > after][:limit]
        return {"events": copy.deepcopy(rows), "next_cursor": rows[-1]["id"] if rows else after}

    def _order(self, s, payload):
        if s["lifecycle"] != "running":
            raise ValueError("Session suspendue")
        if payload["notional"] > s["account"]["cash"]:
            raise ValueError("Montant superieur au disponible (fixture UI)")
        did = f"fixture-{len(s['orders']) + 1}"
        stamp = s["candles"][-1]["time"] * 1000
        price = s["feed"]["ask"]
        s["positions"].append({"decision_id": did, "pair": s["config"]["instrument"],
            "qty": 0.001, "entry_px": price, "entry_ts_ms": stamp,
            "stop_px": price * (1 - payload["stop_loss_pct"]),
            "take_profit_px": price * (1 + payload["take_profit_pct"]),
            "mark_bid": s["feed"]["bid"], "mark_ts_ms": stamp,
            "valuation_status": "fresh", "unrealized_pnl": -0.15, "status": "open",
            "origin": "manual", "degraded": False})
        s["orders"].append({"request_id": payload["request_id"], "kind": "entry",
            "pair": s["config"]["instrument"], "status": "filled", "created_ms": stamp,
            "filled_ms": stamp, "fill_px": price, "qty": 0.001,
            "reason": "EXEMPLE UI FIXE", "origin": "manual", "quote_id": "fixture"})

    def command(self, session_id, action, payload):
        rid = payload["request_id"]
        if rid in self.commands:
            return copy.deepcopy(self.commands[rid])
        s = self.sessions[session_id]
        if payload["expected_revision"] != s["revision"]:
            raise RuntimeError("Revision obsolete")
        if action == "order":
            self._order(s, payload)
        elif action == "close":
            did = payload["decision_id"]
            s["positions"] = [p for p in s["positions"] if p["decision_id"] != did]
        elif action in {"start", "pause", "stop"}:
            s["lifecycle"] = {"start": "running", "pause": "paused", "stop": "ended"}[action]
            if action == "stop":
                s["positions"] = []
        else:
            raise ValueError("Action de fixture inconnue")
        s["revision"] += 1
        rows = self.events_by_session[session_id]
        rows.append({"id": len(rows) + 1, "ts_ms": int(time.time() * 1000),
                     "type": action, "message": "Transition du double UI, pas un trade simule"})
        result = {"command": {"id": rid, "status": "filled"}, "snapshot": self.snapshot(session_id)}
        self.commands[rid] = result
        return copy.deepcopy(result)

    def get_command(self, session_id, request_id):
        return {"command": copy.deepcopy(self.commands[request_id].get("command", {}))}
