"""Client HTTP Binance. TLS explicite, rejets comptes, jamais de silence.

Le legacy avait `orderbook_depth.py:192` lisant un champ `s` absent du flux
choisi : 100% des messages jetes a un `return` sans exception, donc
`connected = True` pendant 41 jours.
"""

import http.client
import json
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request

import certifi

from tbot.core.types import Candle
from tbot.data.debit import (
    LIMITEUR_PARTAGE,
    POIDS_BOOK_TICKER,
    POIDS_EXCHANGE_INFO,
    POIDS_KLINES,
)

COLONNES_KLINE = 12
"""Schema /api/v3/klines : open_time, o, h, l, c, volume, close_time,
quote_volume, n_trades, taker_buy_base, taker_buy_quote, ignore."""


ENTETE_POIDS = "X-MBX-USED-WEIGHT-1M"
"""Poids consomme sur l'IP dans la minute glissante, tel que Binance le compte.

C'est la SEULE mesure de verite : le compteur est partage par toutes les
applications de l'IP (mesure a 67 avant la moindre de nos requetes). Un
compteur purement local ne voit pas les autres consommateurs.
"""

CODES_REJET_DEBIT = frozenset({429, 418})
"""429 = depassement de debit, 418 = IP bannie apres 429 ignores."""


class ParseRejected(Exception):
    """Un payload n'a pas pu etre parse. Jamais avale silencieusement."""


ERREURS_TRANSITOIRES = (
    urllib.error.URLError,
    ConnectionError,
    TimeoutError,
    http.client.HTTPException,
)
"""Pannes reseau passageres. Une paire demande ~1000 requetes sequentielles ;
sans reprise, un seul reset TCP la tue entierement. Mesure sur un run reel :
11 paires tentees, 11 mortes sur `Connection reset by peer` apres 20 a 400
requetes reussies, zero paire terminee."""

TENTATIVES_MAX = 5
BACKOFF_INITIAL_S = 0.5
"""Attente doublee a chaque reprise : 0,5 / 1 / 2 / 4 s, soit 7,5 s au pire
avant d'abandonner une requete."""


class RateLimited(Exception):
    """Binance a refuse la requete pour depassement de debit (429) ou bannissement (418).

    Continuer a emettre pendant un rejet de debit fait escalader Binance vers un
    bannissement prolonge. Cette exception ARRETE le telechargement ; elle n'ecarte
    jamais une paire.

    Mesure du defaut corrige : un 429 simule sur 60 paires produisait 60 requetes
    emises PENDANT le ban, en 0,00 s, puis 60 lignes « paire ecartee », un rapport
    a 0 paire et un code de sortie 0 — un operateur y lisait un succes.
    """

    def __init__(self, code: int, retry_after: float | None):
        self.code = code
        self.retry_after = retry_after
        attente = "non communique" if retry_after is None else f"{retry_after:.0f} s"
        super().__init__(
            f"rejet de debit Binance (HTTP {code}), Retry-After: {attente} — "
            "le telechargement s'arrete ; continuer ferait escalader vers un bannissement"
        )


class BinanceClient:
    def __init__(
        self,
        base_url: str = "https://api.binance.com",
        pause_s: float = 0.12,
        backoff_initial_s: float = BACKOFF_INITIAL_S,
        limiteur=None,
    ):
        self.base_url = base_url.rstrip("/")
        self.pause_s = pause_s
        self.limiteur = LIMITEUR_PARTAGE if limiteur is None else limiteur
        """Limiteur de poids. Partage par defaut : le budget se compte par IP."""
        self.ssl_context = ssl.create_default_context(cafile=certifi.where())
        self.rejets: dict[str, int] = {}
        self.backoff_initial_s = backoff_initial_s
        self.reprises: dict[str, int] = {}
        """Reprises reseau par motif. Seule trace qu'un flux a du etre repris :
        la jeter rendrait invisible une degradation progressive du reseau."""
        self.poids_utilise: int | None = None
        """Dernier X-MBX-USED-WEIGHT-1M lu. None tant qu'aucune reponse n'en porte."""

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

    def _noter_poids(self, entetes) -> None:
        """Enregistre le poids consomme annonce par Binance, ou rien du tout.

        Un en-tete absent laisse `poids_utilise` a None : une donnee manquante
        n'est jamais remplacee par une valeur plausible. Un en-tete present mais
        illisible est un rejet compte — piloter le debit sur un compteur casse
        reviendrait a rouler sans compteur en le croyant a zero.
        """
        brut = entetes.get(ENTETE_POIDS) if entetes is not None else None
        if brut is None:
            return
        try:
            self.poids_utilise = int(brut)
        except (TypeError, ValueError):
            self._rejeter("poids_illisible", f"{ENTETE_POIDS} illisible : {brut!r}")

    @staticmethod
    def _retry_after(entetes) -> float | None:
        """Delai annonce par Binance, ou None s'il est absent ou illisible."""
        brut = entetes.get("Retry-After") if entetes is not None else None
        if brut is None:
            return None
        try:
            return float(brut)
        except (TypeError, ValueError):
            # Valeur inexploitable : on ne devine pas un delai, l'appelant
            # arretera de toute facon le run sur le seul code HTTP.
            return None

    def _get(self, chemin: str, params: dict, poids: int) -> list | dict:
        """Reserve le poids, emet la requete, et paie la pause dans TOUS les cas.

        `poids` est fourni par l'appelant : deux endpoints n'ont pas le meme
        tarif, et supposer un cout uniforme reviendrait a mal compter le budget.

        La pause est en `finally` : posee apres la requete, elle disparaissait sur
        le chemin d'erreur, exactement quand elle est indispensable (30 appels en
        erreur passaient en 0,030 s, soit 986 req/s contre un plafond de 8,3).
        """
        url = f"{self.base_url}{chemin}"
        if params:
            # urlencode, jamais une concatenation : '币安人生USDT' existe en statut
            # TRADING sur exchangeInfo et faisait planter la requete sur
            # UnicodeEncodeError avant d'atteindre le reseau.
            url = f"{url}?{urllib.parse.urlencode(params)}"

        for tentative in range(1, TENTATIVES_MAX + 1):
            self.limiteur.reserver(poids)
            try:
                return self._emettre(url)
            except RateLimited:
                # Jamais de reprise sur un rejet de debit : reessayer, c'est
                # exactement ce qui fait escalader Binance vers un bannissement.
                raise
            except urllib.error.HTTPError:
                # Aucune reprise sur une reponse HTTP : un 4xx est une faute de
                # requete, et un 5xx signifie que Binance deleste — le marteler
                # aggrave. Seules les pannes de CONNEXION sont reprises.
                raise
            except ERREURS_TRANSITOIRES as erreur:
                if not self._reprendre(type(erreur).__name__, tentative):
                    raise
            finally:
                time.sleep(self.pause_s)
        raise AssertionError("boucle de reprise sortie sans resultat ni exception")

    def _reprendre(self, motif: str, tentative: int) -> bool:
        """Compte la reprise sous un motif nomme et attend. Faux si epuise.

        Le controle est rendu a l'appelant plutot qu'un `raise` nu : celui-ci
        fonctionne depuis une fonction appelee dans un `except`, mais dependre
        de l'etat d'exception implicite rend le chemin d'erreur illisible.
        """
        self.reprises[motif] = self.reprises.get(motif, 0) + 1
        if tentative >= TENTATIVES_MAX:
            return False
        time.sleep(self.backoff_initial_s * (2 ** (tentative - 1)))
        return True

    def _emettre(self, url: str):
        """Une tentative unique. La conversion 429/418 -> RateLimited vit ici."""
        requete = urllib.request.Request(url, headers={"User-Agent": "tbot/0.1"})
        try:
            with urllib.request.urlopen(
                requete, context=self.ssl_context, timeout=20
            ) as reponse:
                self._noter_poids(reponse.headers)
                self.limiteur.signaler_poids_binance(self.poids_utilise)
                return json.load(reponse)
        except urllib.error.HTTPError as erreur:
            self._noter_poids(erreur.headers)
            self.limiteur.signaler_poids_binance(self.poids_utilise)
            if erreur.code in CODES_REJET_DEBIT:
                raise RateLimited(erreur.code, self._retry_after(erreur.headers)) from erreur
            raise

    def get_klines(
        self, symbol: str, interval: str, start_ms: int, limit: int = 1000
    ) -> list[Candle]:
        payload = self._get(
            "/api/v3/klines",
            {"symbol": symbol, "interval": interval, "startTime": start_ms, "limit": limit},
            POIDS_KLINES,
        )
        return self.parse_klines(payload)

    def get_volume_quote_journalier(
        self, symbol: str, start_ms: int, limit: int = 1000
    ) -> list[tuple[int, float]]:
        """Volume quote par jour, lu a l'indice 7 du payload klines.

        `parse_klines` construit des Candle et ecarte le volume quote. La
        selection d'univers par fold en a besoin, et une requete journaliere
        couvre 24 mois la ou la minute en demanderait mille.
        """
        payload = self._get(
            "/api/v3/klines",
            {"symbol": symbol, "interval": "1d", "startTime": start_ms, "limit": limit},
            POIDS_KLINES,
        )
        if not isinstance(payload, list) or not payload:
            self._rejeter("payload_vide", f"aucune bougie journaliere pour {symbol}")
        series = []
        for ligne in payload:
            if not isinstance(ligne, list) or len(ligne) != COLONNES_KLINE:
                self._rejeter(
                    "colonnes_inattendues",
                    f"attendu {COLONNES_KLINE} colonnes, recu "
                    f"{len(ligne) if isinstance(ligne, list) else type(ligne).__name__}",
                )
            try:
                series.append((int(ligne[0]), float(ligne[7])))
            except (ValueError, TypeError) as erreur:
                self._rejeter("valeur_invalide", f"volume quote illisible : {erreur}")
        return series

    def get_book_tickers(self, symbols: list[str]) -> list[dict]:
        """Meilleur bid/ask de chaque symbole (SP12). Aucun horodatage de marche dans cette
        reponse REST : l'appelant capture ses propres instants de requete et de reception.
        Un champ manquant ou un symbole demande absent de la reponse est un REJET compte."""
        if not symbols:
            raise ValueError("au moins un symbole attendu")
        params = {"symbols": json.dumps(list(symbols), separators=(",", ":"))}
        payload = self._get("/api/v3/ticker/bookTicker", params, POIDS_BOOK_TICKER)
        if not isinstance(payload, list):
            self._rejeter("book_ticker_payload", f"liste attendue, recu {type(payload).__name__}")
        vus = set()
        for d in payload:
            for champ in ("symbol", "bidPrice", "bidQty", "askPrice", "askQty"):
                if not isinstance(d, dict) or champ not in d:
                    self._rejeter("book_ticker_champ_absent", f"champ {champ} absent")
            vus.add(d["symbol"])
        manquants = sorted(set(symbols) - vus)
        if manquants:
            self._rejeter("book_ticker_symbole_absent", f"absents de la reponse : {manquants}")
        return payload

    def get_exchange_info(self, symbol: str) -> dict:
        """exchangeInfo d'UN symbole : filtres LOT_SIZE / NOTIONAL pour le poste (SP12). Poids 20,
        la doc Binance ne documente aucune reduction par symbole (relu par Codex, CX-007).
        Un payload qui n'est pas un dict est un rejet compte."""
        if not symbol:
            raise ValueError("symbole attendu")
        payload = self._get("/api/v3/exchangeInfo", {"symbol": symbol}, POIDS_EXCHANGE_INFO)
        if not isinstance(payload, dict) or "symbols" not in payload:
            self._rejeter("exchange_info_payload", "dict avec 'symbols' attendu")
        return payload

    def get_exchange_symbols(self, quote: str = "USDT") -> list[str]:
        info = self._get("/api/v3/exchangeInfo", {}, POIDS_EXCHANGE_INFO)
        return sorted(
            s["symbol"]
            for s in info["symbols"]
            if s["quoteAsset"] == quote and s["status"] == "TRADING"
        )
