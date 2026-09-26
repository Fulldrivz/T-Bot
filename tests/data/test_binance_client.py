import email.message
import io
import json
import time
import urllib.error
from pathlib import Path

import pytest

from tbot.data.binance_client import (
    TENTATIVES_MAX,
    BinanceClient,
    ParseRejected,
    RateLimited,
)
from tbot.data.debit import (
    LIMITEUR_PARTAGE,
    POIDS_BOOK_TICKER,
    POIDS_EXCHANGE_INFO,
    POIDS_KLINES,
)

FIXTURE = Path(__file__).resolve().parent.parent / "fixtures" / "klines_btcusdt_1m.json"


def test_la_fixture_authentique_existe_et_a_12_colonnes():
    """Sans payload reel capture, un parseur peut etre mort-ne pendant 41 jours."""
    data = json.loads(FIXTURE.read_text())
    assert len(data) >= 1
    assert len(data[0]) == 12, f"schema Binance change: {len(data[0])} colonnes au lieu de 12"


def test_le_client_parse_la_fixture_sans_rejet():
    client = BinanceClient()
    data = json.loads(FIXTURE.read_text())
    bougies = client.parse_klines(data)
    assert len(bougies) == len(data)
    assert client.rejets == {}, f"rejets inattendus: {client.rejets}"


def test_un_payload_vide_est_un_rejet_compte_pas_un_silence():
    """Le legacy jetait 100% de ses messages a un `return` silencieux."""
    client = BinanceClient()
    with pytest.raises(ParseRejected):
        client.parse_klines([])
    assert client.rejets.get("payload_vide") == 1


def test_une_bougie_au_mauvais_schema_est_rejetee_et_comptee():
    client = BinanceClient()
    with pytest.raises(ParseRejected):
        client.parse_klines([[1, "1.0", "2.0"]])
    assert client.rejets.get("colonnes_inattendues") == 1


def test_le_motif_de_rejet_est_nomme_dans_le_message():
    """Un rejet doit etre identifiable et greppable, jamais un silence anonyme."""
    client = BinanceClient()
    with pytest.raises(ParseRejected) as exc:
        client.parse_klines([[1, "1.0"], [2, "2.0"]])
    assert "colonnes_inattendues" in str(exc.value)
    assert client.rejets["colonnes_inattendues"] == 1


def test_le_contexte_ssl_utilise_certifi_et_verifie():
    import ssl

    client = BinanceClient()
    ctx = client.ssl_context
    assert ctx.verify_mode == ssl.CERT_REQUIRED
    assert ctx.check_hostname is True


RACINE_DEPOT = Path(__file__).resolve().parent.parent.parent
"""Racine du depot, ancree sur CE fichier et non sur le repertoire courant : un chemin
relatif faisait dependre le garde-fou de l'endroit d'ou pytest est lance."""

INTERRUPTEURS_TLS = ("CERT_NONE", "check_hostname = False", "verify=False", "SSL_VERIFY")


def fichiers_python_du_depot() -> list[Path]:
    """Tous les .py suivis, hors environnement virtuel et caches."""
    exclus = {".venv", "__pycache__", ".git", ".superpowers"}
    return [
        chemin for chemin in sorted(RACINE_DEPOT.rglob("*.py"))
        if not exclus & set(chemin.relative_to(RACINE_DEPOT).parts)
    ]


def test_aucun_interrupteur_de_desactivation_tls_dans_le_code():
    """Le garde-fou porte sur TOUT le depot, pas sur un seul fichier.

    Ancre a `tbot/data/binance_client.py`, il ne lisait aucun des 16 fichiers ajoutes par
    la branche, ni aucun de ceux que SP4 ecrira. La contrainte de depot dit « jamais de
    desactivation TLS, un test le grep » : le test doit donc greper ce que la contrainte
    couvre. Balayage anti-tautologie : il doit rester des fichiers a lire.
    """
    fichiers = fichiers_python_du_depot()
    assert len(fichiers) > 30, f"balayage vide ou tronque : {len(fichiers)} fichiers"
    assert any(f.name == "binance_client.py" for f in fichiers)
    for chemin in fichiers:
        if chemin.name == Path(__file__).name:
            continue  # ce fichier NOMME les interrupteurs pour pouvoir les interdire
        src = chemin.read_text(encoding="utf-8")
        for interdit in INTERRUPTEURS_TLS:
            assert interdit not in src, (
                f"interrupteur TLS interdit trouve dans {chemin.relative_to(RACINE_DEPOT)} : "
                f"{interdit}")


def test_une_bougie_a_prix_illisible_est_rejetee_et_comptee():
    client = BinanceClient()
    ligne = [1, "N/A", "2.0", "0.5", "1.5", "10.0", 2, "0", 1, "0", "0", "0"]
    with pytest.raises(ParseRejected):
        client.parse_klines([ligne])
    assert client.rejets["valeur_invalide"] == 1


def test_une_bougie_incoherente_high_sous_low_est_rejetee_et_comptee():
    """Candle valide a la construction : high < low leve ValueError."""
    client = BinanceClient()
    ligne = [1, "1.0", "0.4", "0.5", "1.5", "10.0", 2, "0", 1, "0", "0", "0"]
    with pytest.raises(ParseRejected):
        client.parse_klines([ligne])
    assert client.rejets["valeur_invalide"] == 1


def test_un_payload_non_liste_est_rejete_et_compte():
    client = BinanceClient()
    with pytest.raises(ParseRejected):
        client.parse_klines(42)
    assert client.rejets["payload_non_liste"] == 1


def test_get_exchange_symbols_filtre_par_quote_et_par_statut(monkeypatch):
    client = BinanceClient()
    faux = {
        "symbols": [
            {"symbol": "BTCUSDT", "quoteAsset": "USDT", "status": "TRADING"},
            {"symbol": "ETHUSDT", "quoteAsset": "USDT", "status": "TRADING"},
            {"symbol": "OLDUSDT", "quoteAsset": "USDT", "status": "BREAK"},
            {"symbol": "BTCEUR", "quoteAsset": "EUR", "status": "TRADING"},
        ]
    }
    monkeypatch.setattr(client, "_get", lambda chemin, params, poids: faux)
    assert client.get_exchange_symbols(quote="USDT") == ["BTCUSDT", "ETHUSDT"]


def test_get_klines_passe_par_parse_klines_et_compte_ses_rejets(monkeypatch):
    """Une reponse malformee de l'exchange doit produire un rejet nomme, pas un silence."""
    client = BinanceClient()
    monkeypatch.setattr(client, "_get", lambda chemin, params, poids: [[1, "1.0", "2.0"]])
    monkeypatch.setattr("tbot.data.binance_client.time.sleep", lambda _: None)
    with pytest.raises(ParseRejected):
        client.get_klines("BTCUSDT", "1m", 0)
    assert client.rejets["colonnes_inattendues"] == 1


# --- Garde-fous 1 et 2 : rejets de debit, poids remonte, pause a l'epreuve des erreurs ---


class ReponseFactice:
    """Double de la reponse de `urlopen` : gestionnaire de contexte lisible."""

    def __init__(self, corps: bytes, entetes: dict[str, str] | None = None):
        self._flux = io.BytesIO(corps)
        self.headers = email.message.Message()
        for cle, valeur in (entetes or {}).items():
            self.headers[cle] = valeur

    def read(self, *args):
        return self._flux.read(*args)

    def readline(self, *args):
        return self._flux.readline(*args)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _erreur_http(code: int, entetes: dict[str, str] | None = None) -> urllib.error.HTTPError:
    message = email.message.Message()
    for cle, valeur in (entetes or {}).items():
        message[cle] = valeur
    return urllib.error.HTTPError("https://api.binance.com/x", code, "refus", message, None)


def _brancher(monkeypatch, reponse):
    """Remplace urlopen par un double, et neutralise l'attente reelle."""
    urls: list[str] = []

    def faux_urlopen(requete, **kwargs):
        urls.append(requete.full_url)
        if isinstance(reponse, BaseException):
            raise reponse
        return reponse()

    monkeypatch.setattr("urllib.request.urlopen", faux_urlopen)
    return urls


@pytest.mark.parametrize("code", [429, 418])
def test_un_rejet_de_debit_leve_RateLimited_et_jamais_un_ecart_de_paire(monkeypatch, code):
    """60 requetes emises PENDANT un ban, rapport a 0 paire, code de sortie 0 :
    un rejet de debit doit arreter, jamais devenir une ligne 'paire ecartee'."""
    client = BinanceClient(pause_s=0.0)
    _brancher(monkeypatch, _erreur_http(code, {"Retry-After": "120"}))
    with pytest.raises(RateLimited) as exc:
        client.get_klines("BTCUSDT", "1m", 0)
    assert exc.value.code == code
    assert exc.value.retry_after == 120.0
    assert not isinstance(exc.value, ParseRejected)


def test_une_autre_erreur_http_reste_distinguable_d_un_rejet_de_debit(monkeypatch):
    """Un 500 est une panne technique : il ne doit pas etre confondu avec un ban."""
    client = BinanceClient(pause_s=0.0)
    _brancher(monkeypatch, _erreur_http(500))
    with pytest.raises(urllib.error.HTTPError) as exc:
        client.get_klines("BTCUSDT", "1m", 0)
    assert not isinstance(exc.value, RateLimited)
    assert exc.value.code == 500


def test_un_rejet_de_debit_sans_retry_after_ne_fabrique_pas_de_delai(monkeypatch):
    """Interdiction de substituer une valeur plausible a une donnee absente."""
    client = BinanceClient(pause_s=0.0)
    _brancher(monkeypatch, _erreur_http(429))
    with pytest.raises(RateLimited) as exc:
        client.get_klines("BTCUSDT", "1m", 0)
    assert exc.value.retry_after is None


def test_le_poids_utilise_est_lu_dans_l_entete_de_la_reponse(monkeypatch):
    """X-MBX-USED-WEIGHT-1M est la mesure directe cote Binance ; la jeter,
    c'est piloter a l'aveugle (compteur deja a 67 avant nos requetes)."""
    client = BinanceClient(pause_s=0.0)
    corps = json.dumps([[1, "1.0", "2.0", "0.5", "1.5", "10", 2, "0", 1, "0", "0", "0"]])
    _brancher(
        monkeypatch,
        lambda: ReponseFactice(corps.encode(), {"X-MBX-USED-WEIGHT-1M": "67"}),
    )
    assert client.poids_utilise is None, "aucune mesure avant la premiere requete"
    client.get_klines("BTCUSDT", "1m", 0)
    assert client.poids_utilise == 67


def test_le_poids_utilise_est_lu_meme_sur_un_rejet_de_debit(monkeypatch):
    """C'est precisement au moment du refus que la mesure compte."""
    client = BinanceClient(pause_s=0.0)
    _brancher(monkeypatch, _erreur_http(429, {"X-MBX-USED-WEIGHT-1M": "5999"}))
    with pytest.raises(RateLimited):
        client.get_klines("BTCUSDT", "1m", 0)
    assert client.poids_utilise == 5999


def test_un_symbole_non_ascii_est_encode_au_lieu_de_faire_planter_l_url(monkeypatch):
    """'币安人生USDT' est reellement present dans exchangeInfo, statut TRADING."""
    client = BinanceClient(pause_s=0.0)
    corps = json.dumps([[1, "1.0", "2.0", "0.5", "1.5", "10", 2, "0", 1, "0", "0", "0"]])
    urls = _brancher(monkeypatch, lambda: ReponseFactice(corps.encode()))
    client.get_klines("币安人生USDT", "1m", 0)
    assert "%" in urls[0], f"URL non encodee : {urls[0]}"
    urls[0].encode("ascii")  # leve UnicodeEncodeError si l'encodage a ete saute


def test_n_appels_en_erreur_prennent_au_moins_n_pauses(monkeypatch):
    """Mesure du defaut : 30 appels en erreur en 0,030 s, soit 986 req/s au lieu
    de 8,3. La pause etait posee APRES `_get` : le chemin d'erreur la sautait."""
    pause = 0.01
    appels = 30
    client = BinanceClient(pause_s=pause)
    _brancher(monkeypatch, _erreur_http(500))
    debut = time.monotonic()
    for _ in range(appels):
        with pytest.raises(urllib.error.HTTPError):
            client.get_klines("BTCUSDT", "1m", 0)
    ecoule = time.monotonic() - debut
    assert ecoule >= appels * pause, (
        f"{appels} appels en erreur en {ecoule:.3f} s, attendu >= {appels * pause:.3f} s"
    )


# --- Garde-fou 3 : le client passe par le limiteur de poids partage ---


class LimiteurEspion:
    def __init__(self):
        self.reserves: list[int] = []
        self.signaux: list[int | None] = []
        self.journal: list[str] = []

    def reserver(self, poids: int) -> float:
        self.reserves.append(poids)
        self.journal.append(f"reserve:{poids}")
        return 0.0

    def signaler_poids_binance(self, poids):
        self.signaux.append(poids)
        self.journal.append(f"signal:{poids}")


def test_le_client_reserve_le_poids_de_chaque_endpoint_avant_d_emettre(monkeypatch):
    """Le cout est porte par l'appelant : klines et exchangeInfo n'ont pas le meme tarif."""
    limiteur = LimiteurEspion()
    client = BinanceClient(pause_s=0.0, limiteur=limiteur)
    corps = json.dumps([[1, "1.0", "2.0", "0.5", "1.5", "10", 2, "0", 1, "0", "0", "0"]])
    _brancher(monkeypatch, lambda: ReponseFactice(corps.encode()))
    client.get_klines("BTCUSDT", "1m", 0)
    assert limiteur.reserves == [POIDS_KLINES]

    limiteur.reserves.clear()
    exchange = json.dumps({"symbols": []})
    _brancher(monkeypatch, lambda: ReponseFactice(exchange.encode()))
    client.get_exchange_symbols()
    assert limiteur.reserves == [POIDS_EXCHANGE_INFO]


def test_la_reservation_precede_l_emission_et_le_poids_mesure_est_reinjecte(monkeypatch):
    limiteur = LimiteurEspion()
    client = BinanceClient(pause_s=0.0, limiteur=limiteur)
    corps = json.dumps([[1, "1.0", "2.0", "0.5", "1.5", "10", 2, "0", 1, "0", "0", "0"]])
    _brancher(
        monkeypatch, lambda: ReponseFactice(corps.encode(), {"X-MBX-USED-WEIGHT-1M": "4200"})
    )
    client.get_klines("BTCUSDT", "1m", 0)
    assert limiteur.journal == ["reserve:2", "signal:4200"]


def test_le_poids_mesure_sur_un_rejet_de_debit_est_aussi_reinjecte(monkeypatch):
    limiteur = LimiteurEspion()
    client = BinanceClient(pause_s=0.0, limiteur=limiteur)
    _brancher(monkeypatch, _erreur_http(429, {"X-MBX-USED-WEIGHT-1M": "5999"}))
    with pytest.raises(RateLimited):
        client.get_klines("BTCUSDT", "1m", 0)
    assert limiteur.signaux == [5999]


def test_un_client_sans_limiteur_explicite_rejoint_le_limiteur_partage():
    """Le budget se compte par IP : le defaut doit etre partage, pas prive."""
    assert BinanceClient().limiteur is LIMITEUR_PARTAGE
    assert BinanceClient().limiteur is BinanceClient().limiteur


def _brancher_sequence(monkeypatch, sequence):
    """Sert les elements l'un apres l'autre : exception levee, callable appele."""
    restants = list(sequence)
    tentatives: list[str] = []

    def faux_urlopen(requete, **kwargs):
        tentatives.append(requete.full_url)
        element = restants.pop(0)
        if isinstance(element, BaseException):
            raise element
        return element()

    monkeypatch.setattr("urllib.request.urlopen", faux_urlopen)
    return tentatives


def _reponse_klines():
    corps = json.dumps([[1, "1.0", "2.0", "0.5", "1.5", "10", 2, "0", 1, "0", "0", "0"]])
    return lambda: ReponseFactice(corps.encode())


def test_une_coupure_de_connexion_est_reprise_et_comptee(monkeypatch):
    """Le defaut mesure en production : 11 paires tentees, 11 mortes sur
    'Connection reset by peer' apres 20 a 400 requetes, zero paire terminee.
    Une paire demande ~1000 requetes : sans reprise, aucune ne peut aboutir."""
    client = BinanceClient(pause_s=0.0, backoff_initial_s=0.0)
    tentatives = _brancher_sequence(
        monkeypatch,
        [
            ConnectionResetError(54, "Connection reset by peer"),
            ConnectionResetError(54, "Connection reset by peer"),
            _reponse_klines(),
        ],
    )
    bougies = client.get_klines("BTCUSDT", "1m", 0)
    assert len(bougies) == 1
    assert len(tentatives) == 3
    assert client.reprises["ConnectionResetError"] == 2


def test_une_coupure_persistante_finit_par_lever(monkeypatch):
    client = BinanceClient(pause_s=0.0, backoff_initial_s=0.0)
    tentatives = _brancher_sequence(
        monkeypatch, [ConnectionResetError(54, "reset")] * TENTATIVES_MAX
    )
    with pytest.raises(ConnectionResetError):
        client.get_klines("BTCUSDT", "1m", 0)
    assert len(tentatives) == TENTATIVES_MAX
    assert client.reprises["ConnectionResetError"] == TENTATIVES_MAX


def test_un_rejet_de_debit_n_est_jamais_repris(monkeypatch):
    """Reessayer pendant un 429 est exactement ce qui fait escalader vers un ban."""
    client = BinanceClient(pause_s=0.0, backoff_initial_s=0.0)
    tentatives = _brancher_sequence(
        monkeypatch, [_erreur_http(429, {"Retry-After": "120"})]
    )
    with pytest.raises(RateLimited):
        client.get_klines("BTCUSDT", "1m", 0)
    assert len(tentatives) == 1, "une seule tentative : un ban ne se retente pas"
    assert client.reprises == {}


def test_une_erreur_http_serveur_n_est_pas_reprise(monkeypatch):
    """Un 5xx signifie que Binance deleste : le marteler aggrave."""
    client = BinanceClient(pause_s=0.0, backoff_initial_s=0.0)
    tentatives = _brancher_sequence(monkeypatch, [_erreur_http(500)])
    with pytest.raises(urllib.error.HTTPError):
        client.get_klines("BTCUSDT", "1m", 0)
    assert len(tentatives) == 1
    assert client.reprises == {}


def test_get_book_tickers_rend_les_cinq_champs_et_refuse_un_symbole_manquant(monkeypatch):
    """SP12 : le meilleur bid/ask REST n'a pas d'horodatage de marche ; l'appelant capture
    ses propres instants. Un symbole demande absent de la reponse est un rejet, pas un vide."""
    client = BinanceClient()
    reponse = [{"symbol": "BTCUSDT", "bidPrice": "1", "bidQty": "2", "askPrice": "1.1",
                "askQty": "3"}]
    appels = []

    def faux_get(chemin, params, poids):
        appels.append((chemin, params, poids))
        return reponse

    monkeypatch.setattr(client, "_get", faux_get)
    assert client.get_book_tickers(["BTCUSDT"])[0]["askQty"] == "3"
    assert appels[0][0] == "/api/v3/ticker/bookTicker" and appels[0][2] == POIDS_BOOK_TICKER
    assert appels[0][1] == {"symbols": '["BTCUSDT"]'}
    with pytest.raises(ParseRejected):
        client.get_book_tickers(["BTCUSDT", "ETHUSDT"])
    assert client.rejets.get("book_ticker_symbole_absent") == 1
    with pytest.raises(ValueError):
        client.get_book_tickers([])


def test_get_book_tickers_refuse_un_champ_manquant(monkeypatch):
    client = BinanceClient()
    monkeypatch.setattr(client, "_get", lambda chemin, params, poids: [{"symbol": "BTCUSDT"}])
    with pytest.raises(ParseRejected):
        client.get_book_tickers(["BTCUSDT"])
    assert client.rejets.get("book_ticker_champ_absent") == 1


def test_get_exchange_info_d_un_symbole_rend_le_dict_et_refuse_le_reste(monkeypatch):
    client = BinanceClient()
    appels = []

    def faux_get(chemin, params, poids):
        appels.append((chemin, params, poids))
        return {"symbols": [{"symbol": "BTCUSDT", "filters": []}]}

    monkeypatch.setattr(client, "_get", faux_get)
    assert client.get_exchange_info("BTCUSDT")["symbols"][0]["symbol"] == "BTCUSDT"
    # doc Binance : poids 20, sans reduction par symbole (CX-007)
    assert appels[0] == ("/api/v3/exchangeInfo", {"symbol": "BTCUSDT"}, 20)
    monkeypatch.setattr(client, "_get", lambda chemin, params, poids: [])
    with pytest.raises(ParseRejected):
        client.get_exchange_info("BTCUSDT")
    with pytest.raises(ValueError):
        client.get_exchange_info("")
