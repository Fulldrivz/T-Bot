"""API paper locale : transport borne, aucun acces direct aux cours ou au ledger."""

import hmac
import json
import logging
import math
import re
import secrets
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

WEB = Path(__file__).with_name("web")
MAX_BODY = 16_384
IDENTIFIANT = re.compile(r"[A-Za-z0-9_-]{1,96}\Z")
STATIQUES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/views.js": ("views.js", "text/javascript; charset=utf-8"),
    "/chart.js": ("chart.js", "text/javascript; charset=utf-8"),
    "/freshness.js": ("freshness.js", "text/javascript; charset=utf-8"),
    "/comparison.js": ("comparison.js", "text/javascript; charset=utf-8"),
    "/comparison-model.js": ("comparison-model.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/vendor/charts.js": ("vendor/lightweight-charts-4.2.0.js", "text/javascript"),
    "/vendor/icons.js": ("vendor/lucide-0.468.0.js", "text/javascript"),
}
CSP = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
       "connect-src 'self'; img-src 'self' data:; font-src 'self'; "
       "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")


class HTTPFailure(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def _unique_object(pairs: list) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("champ JSON duplique")
        result[key] = value
    return result


def _reject_constant(value: str):
    raise ValueError(f"nombre JSON invalide : {value}")


def _finite_float(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("nombre JSON hors limites")
    return number


def _borne(query: dict, key: str, default: int, maximum: int) -> int:
    values = query.get(key, [str(default)])
    if len(values) != 1 or not values[0].isascii() or not values[0].isdecimal():
        raise ValueError(f"{key} invalide")
    number = int(values[0])
    if not 0 <= number <= maximum or (key == "limit" and number == 0):
        raise ValueError(f"{key} hors limites")
    return number


class PaperHTTPServer(HTTPServer):
    """Requetes serialisees ; le service gere son propre worker de marche."""

    def __init__(self, service, port: int, web_root: Path, capabilities: dict):
        self.service = service
        self.web_root = web_root.resolve()
        self.capabilities = capabilities
        self.csrf_token = secrets.token_urlsafe(32)
        super().__init__(("127.0.0.1", port), PaperHandler)
        actual_port = self.server_address[1]
        self.allowed_hosts = {f"127.0.0.1:{actual_port}", f"localhost:{actual_port}"}

    def get_request(self):
        connection, address = super().get_request()
        connection.settimeout(5)
        return connection, address


class PaperHandler(BaseHTTPRequestHandler):
    server_version = "TBotPaper/1"
    sys_version = ""

    def log_message(self, format, *args):
        logging.getLogger(__name__).debug(format, *args)

    def _reply(self, status: int, body: bytes, mime: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)
        self.close_connection = True

    def _json(self, status: int, value: dict) -> None:
        try:
            body = json.dumps(value, ensure_ascii=True, allow_nan=False).encode("utf-8")
        except (ValueError, TypeError, RecursionError) as exc:
            raise HTTPFailure(500, "invalid_response", "Reponse interne non serialisable.") from exc
        self._reply(status, body, "application/json; charset=utf-8")

    def _trust(self, mutation: bool) -> None:
        hosts = self.headers.get_all("Host", [])
        if len(hosts) != 1 or hosts[0] not in self.server.allowed_hosts:
            raise HTTPFailure(403, "host_refused", "Hote local requis.")
        origin = self.headers.get("Origin")
        if origin is not None and origin != f"http://{hosts[0]}":
            raise HTTPFailure(403, "origin_refused", "Origine refusee.")
        if self.headers.get("Sec-Fetch-Site") == "cross-site":
            raise HTTPFailure(403, "cross_site", "Requete externe refusee.")
        if mutation:
            token = self.headers.get("X-CSRF-Token", "").encode("utf-8")
            expected = self.server.csrf_token.encode("utf-8")
            if origin != f"http://{hosts[0]}" or not hmac.compare_digest(token, expected):
                raise HTTPFailure(403, "csrf_refused", "Jeton ou origine invalide.")

    def _body(self) -> dict:
        lengths = self.headers.get_all("Content-Length", [])
        if self.headers.get("Transfer-Encoding") or len(lengths) != 1:
            raise HTTPFailure(400, "body_length", "Longueur de requete requise.")
        raw_length = lengths[0]
        if not raw_length.isascii() or not raw_length.isdecimal():
            raise HTTPFailure(400, "body_length", "Longueur de requete invalide.")
        length = int(raw_length)
        if not 0 < length <= MAX_BODY:
            raise HTTPFailure(413, "body_too_large", "Requete trop volumineuse.")
        if self.headers.get_content_type() != "application/json":
            raise HTTPFailure(415, "json_required", "Corps JSON requis.")
        raw = self.rfile.read(length)
        if len(raw) != length:
            raise HTTPFailure(400, "body_incomplete", "Requete incomplete.")
        try:
            data = json.loads(raw, object_pairs_hook=_unique_object,
                              parse_constant=_reject_constant, parse_float=_finite_float)
        except (ValueError, UnicodeError, RecursionError) as exc:
            raise HTTPFailure(400, "invalid_json", "JSON invalide.") from exc
        if not isinstance(data, dict):
            raise HTTPFailure(400, "object_required", "Objet JSON requis.")
        return data

    def _mutation(self, parts: list[str]) -> tuple[int, dict]:
        payload = self._body()
        request_id = payload.get("request_id")
        revision = payload.get("expected_revision")
        if not isinstance(request_id, str) or not IDENTIFIANT.fullmatch(request_id):
            raise ValueError("request_id invalide")
        if type(revision) is not int or revision < 0:
            raise ValueError("expected_revision invalide")
        service = self.server.service
        if parts == ["api", "sessions"]:
            return 201, service.create_session(payload)
        if len(parts) == 4 and parts[1] == "sessions":
            if parts[3] not in {"start", "pause", "stop", "order", "close"}:
                raise HTTPFailure(404, "not_found", "Action inconnue.")
            return 200, service.command(parts[2], parts[3], payload)
        raise HTTPFailure(404, "not_found", "Route inconnue.")

    def _read(self, parts: list[str], query: dict) -> dict:
        service = self.server.service
        if parts == ["api", "bootstrap"]:
            return {"csrf_token": self.server.csrf_token,
                    "capabilities": self.server.capabilities, "paper_only": True}
        if parts == ["api", "sessions"]:
            return service.list_sessions()
        if len(parts) < 4 or parts[1] != "sessions":
            raise HTTPFailure(404, "not_found", "Route inconnue.")
        sid = parts[2]
        if len(parts) == 4 and parts[3] == "snapshot":
            return service.snapshot(sid)
        if len(parts) == 4 and parts[3] == "events":
            return service.events(sid, after=_borne(query, "after", 0, 2**53 - 1),
                                  limit=_borne(query, "limit", 100, 500))
        if len(parts) == 5 and parts[3] == "commands":
            return service.get_command(sid, parts[4])
        raise HTTPFailure(404, "not_found", "Route inconnue.")

    def _dispatch(self) -> None:
        if self.command not in {"GET", "POST"}:
            raise HTTPFailure(405, "method_refused", "Methode refusee.")
        self._trust(self.command == "POST")
        target = urlsplit(self.path)
        if target.scheme or target.netloc:
            raise HTTPFailure(400, "invalid_target", "Cible de requete invalide.")
        path = target.path
        if self.command == "GET" and path in STATIQUES:
            relative, mime = STATIQUES[path]
            file = (self.server.web_root / relative).resolve()
            if not file.is_relative_to(self.server.web_root) or not file.is_file():
                raise HTTPFailure(404, "not_found", "Fichier introuvable.")
            self._reply(200, file.read_bytes(), mime)
            return
        parts = path.removeprefix("/").split("/")
        if parts[0] != "api" or any(not IDENTIFIANT.fullmatch(p) for p in parts):
            raise HTTPFailure(404, "not_found", "Route inconnue.")
        query = parse_qs(target.query, max_num_fields=8, keep_blank_values=True)
        if self.command == "POST":
            status, response = self._mutation(parts)
        else:
            status, response = 200, self._read(parts, query)
        self._json(status, response)

    def _handle(self) -> None:
        try:
            self._dispatch()
        except HTTPFailure as exc:
            self._json(exc.status, {"error": {"code": exc.code, "message": exc.message}})
        except (ValueError, KeyError, RuntimeError) as exc:
            default = 404 if isinstance(exc, KeyError) else (
                409 if isinstance(exc, RuntimeError) else 400)
            status = getattr(exc, "status", default)
            if type(status) is not int or status not in {400, 404, 409, 422, 503}:
                status = 400
            self._json(status, {"error": {"code": getattr(exc, "code", "invalid_request"),
                                         "message": str(exc)}})
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            self.close_connection = True
        except Exception:
            logging.getLogger(__name__).exception("Erreur interne du poste")
            self._json(500, {"error": {"code": "internal_error",
                                      "message": "Erreur interne. Consulter le journal local."}})

    do_GET = _handle
    do_POST = _handle
    do_PUT = _handle
    do_DELETE = _handle
    do_PATCH = _handle
    do_OPTIONS = _handle
    do_HEAD = _handle


def make_server(service, port: int = 8765, *, web_root: Path = WEB,
                capabilities: dict | None = None) -> PaperHTTPServer:
    """Construit le serveur ; l'appelant gere serve_forever() et le service."""
    if type(port) is not int or not 0 <= port <= 65535:
        raise ValueError("port invalide")
    return PaperHTTPServer(service, port, Path(web_root), capabilities or {})
