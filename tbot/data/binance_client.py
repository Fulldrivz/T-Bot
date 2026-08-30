"""Client HTTP Binance. TLS explicite, rejets comptes, jamais de silence.

Le legacy avait `orderbook_depth.py:192` lisant un champ `s` absent du flux
choisi : 100% des messages jetes a un `return` sans exception, donc
`connected = True` pendant 41 jours.
"""

import json
import ssl
import time
import urllib.request

import certifi

from tbot.core.types import Candle

COLONNES_KLINE = 12
"""Schema /api/v3/klines : open_time, o, h, l, c, volume, close_time,
quote_volume, n_trades, taker_buy_base, taker_buy_quote, ignore."""


class ParseRejected(Exception):
    """Un payload n'a pas pu etre parse. Jamais avale silencieusement."""


class BinanceClient:
    def __init__(self, base_url: str = "https://api.binance.com", pause_s: float = 0.12):
        self.base_url = base_url.rstrip("/")
        self.pause_s = pause_s
        self.ssl_context = ssl.create_default_context(cafile=certifi.where())
        self.rejets: dict[str, int] = {}

    def _rejeter(self, motif: str, message: str) -> None:
        self.rejets[motif] = self.rejets.get(motif, 0) + 1
        raise ParseRejected(f"[{motif}] {message}")

    def parse_klines(self, payload: list) -> list[Candle]:
        if not isinstance(payload, list):
            self._rejeter(
                "payload_non_liste",
                f"attendu une liste, recu {type(payload).__name__}",
            )
        if not payload:
            self._rejeter("payload_vide", "toutes les lignes rejetees : payload vide")
        bougies: list[Candle] = []
        for ligne in payload:
            if not isinstance(ligne, list) or len(ligne) != COLONNES_KLINE:
                self._rejeter(
                    "colonnes_inattendues",
                    f"attendu {COLONNES_KLINE} colonnes, recu "
                    f"{len(ligne) if isinstance(ligne, list) else type(ligne).__name__}",
                )
            try:
                bougies.append(
                    Candle(
                        open_time_ms=int(ligne[0]),
                        open=float(ligne[1]),
                        high=float(ligne[2]),
                        low=float(ligne[3]),
                        close=float(ligne[4]),
                        volume=float(ligne[5]),
                    )
                )
            except (ValueError, TypeError) as erreur:
                self._rejeter("valeur_invalide", f"bougie illisible ou incoherente : {erreur}")
        return bougies

    def _get(self, chemin: str, params: dict) -> list | dict:
        query = "&".join(f"{k}={v}" for k, v in params.items())
        url = f"{self.base_url}{chemin}?{query}"
        requete = urllib.request.Request(url, headers={"User-Agent": "tbot/0.1"})
        with urllib.request.urlopen(requete, context=self.ssl_context, timeout=20) as reponse:
            return json.load(reponse)

    def get_klines(
        self, symbol: str, interval: str, start_ms: int, limit: int = 1000
    ) -> list[Candle]:
        payload = self._get(
            "/api/v3/klines",
            {"symbol": symbol, "interval": interval, "startTime": start_ms, "limit": limit},
        )
        time.sleep(self.pause_s)
        return self.parse_klines(payload)

    def get_exchange_symbols(self, quote: str = "USDT") -> list[str]:
        info = self._get("/api/v3/exchangeInfo", {})
        return sorted(
            s["symbol"]
            for s in info["symbols"]
            if s["quoteAsset"] == quote and s["status"] == "TRADING"
        )
