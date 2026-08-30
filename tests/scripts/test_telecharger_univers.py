"""Tests du livrable SP1 : le telechargement de l'univers.

Aucun acces reseau : le client Binance est remplace par un double qui sert des
pages en memoire et enregistre les curseurs demandes.
"""

import pytest

from scripts.telecharger_univers import telecharger_paire
from tbot.core.types import Candle
from tbot.data.klines import INTERVALLE_MS, KlineStore


def bougie(ts_ms: int) -> Candle:
    return Candle(open_time_ms=ts_ms, open=1.0, high=1.0, low=1.0, close=1.0, volume=1.0)


class ClientFactice:
    """Sert des bougies contigues a partir du curseur demande, par pages."""

    def __init__(self, fin_ms: int, page: int = 3, pages_desordonnees: bool = False):
        self.fin_ms = fin_ms
        self.page = page
        self.pages_desordonnees = pages_desordonnees
        self.curseurs: list[int] = []

    def get_klines(self, symbole, interval, start_ms, limit=1000):
        self.curseurs.append(start_ms)
        temps = [start_ms + i * INTERVALLE_MS for i in range(self.page)]
        temps = [t for t in temps if t < self.fin_ms]
        if self.pages_desordonnees:
            temps = list(reversed(temps))
        return [bougie(t) for t in temps]


def test_le_telechargement_reprend_au_dernier_horodatage_stocke(tmp_path, capsys):
    """Spec S5.2 : reprise sur interruption. Une coupure apres 45 paires
    (plusieurs heures) refaisait tout depuis zero, soit ~63 000 requetes."""
    store = KlineStore(tmp_path)
    deja = [bougie(i * INTERVALLE_MS) for i in range(10)]
    store.ecrire("BTC/USDT", deja)

    client = ClientFactice(fin_ms=20 * INTERVALLE_MS)
    telecharger_paire(client, store, "BTCUSDT", debut_ms=0)

    assert client.curseurs[0] == 10 * INTERVALLE_MS, (
        f"reprise ignoree : premier curseur {client.curseurs[0]}"
    )
    assert "reprise" in capsys.readouterr().out
    assert len(store.lire("BTC/USDT")) == 20


def test_une_paire_absente_du_store_part_du_debut(tmp_path):
    store = KlineStore(tmp_path)
    client = ClientFactice(fin_ms=5 * INTERVALLE_MS)
    telecharger_paire(client, store, "ETHUSDT", debut_ms=0)
    assert client.curseurs[0] == 0
    assert len(store.lire("ETH/USDT")) == 5


def test_une_page_non_triee_est_refusee(tmp_path):
    """Le tri croissant est le comportement documente de l'API, jamais verifie.
    Une page desordonnee ferait reculer le curseur (boucle infinie) ou sauter
    en avant (trou silencieux dans le livrable). Trois lignes contre cinq
    heures de telechargement."""
    store = KlineStore(tmp_path)
    client = ClientFactice(fin_ms=100 * INTERVALLE_MS, pages_desordonnees=True)
    with pytest.raises(ValueError, match="BTC/USDT"):
        telecharger_paire(client, store, "BTCUSDT", debut_ms=0)


def test_une_page_anterieure_au_curseur_est_refusee(tmp_path):
    store = KlineStore(tmp_path)

    class ClientQuiRecule:
        def get_klines(self, symbole, interval, start_ms, limit=1000):
            return [bougie(0), bougie(INTERVALLE_MS)]

    with pytest.raises(ValueError, match="curseur"):
        telecharger_paire(ClientQuiRecule(), store, "BTCUSDT", debut_ms=10 * INTERVALLE_MS)
