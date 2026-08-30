import json
from pathlib import Path

import pytest

from tbot.data.binance_client import BinanceClient, ParseRejected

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


def test_aucun_interrupteur_de_desactivation_tls_dans_le_code():
    src = Path("tbot/data/binance_client.py").read_text()
    for interdit in ("CERT_NONE", "check_hostname = False", "verify=False", "SSL_VERIFY"):
        assert interdit not in src, f"interrupteur TLS interdit trouve: {interdit}"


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
    monkeypatch.setattr(client, "_get", lambda chemin, params: faux)
    assert client.get_exchange_symbols(quote="USDT") == ["BTCUSDT", "ETHUSDT"]


def test_get_klines_passe_par_parse_klines_et_compte_ses_rejets(monkeypatch):
    """Une reponse malformee de l'exchange doit produire un rejet nomme, pas un silence."""
    client = BinanceClient()
    monkeypatch.setattr(client, "_get", lambda chemin, params: [[1, "1.0", "2.0"]])
    monkeypatch.setattr("tbot.data.binance_client.time.sleep", lambda _: None)
    with pytest.raises(ParseRejected):
        client.get_klines("BTCUSDT", "1m", 0)
    assert client.rejets["colonnes_inattendues"] == 1
