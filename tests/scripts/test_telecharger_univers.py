"""Tests du livrable SP1 : le telechargement de l'univers.

Aucun acces reseau : le client Binance est remplace par un double qui sert des
pages en memoire et enregistre les curseurs demandes.
"""

import threading
import time

import pytest

from scripts.telecharger_univers import (
    CONCURRENCE,
    RateLimited,
    rendre_rapport,
    telecharger_paire,
    telecharger_univers,
)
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


# --- Correction 2 : telechargement concurrent borne ---

MINUTES_PAR_JOUR = 24 * 60


class ClientUnivers:
    """Un client par thread, servant des bougies contigues propres a chaque symbole.

    Enregistre le thread appelant : le test verifie qu'aucune instance n'est
    partagee entre deux threads.
    """

    def __init__(
        self, fins: dict[str, int], leve: frozenset[str] = frozenset(), delai: float = 0.0
    ):
        self.fins = fins
        self.leve = leve
        self.delai = delai
        self.threads: set[int] = set()

    def get_klines(self, symbole, interval, start_ms, limit=1000):
        self.threads.add(threading.get_ident())
        if self.delai:
            time.sleep(self.delai)
        if symbole in self.leve:
            raise RuntimeError(f"panne reseau simulee sur {symbole}")
        fin = self.fins[symbole]
        temps = [start_ms + i * INTERVALLE_MS for i in range(limit)]
        return [bougie(t) for t in temps if t < fin]


def fins_de_test() -> dict[str, int]:
    """Six paires exploitables, une trop courte pour le seuil de jours."""
    fins = {f"AAA{i}USDT": 3 * MINUTES_PAR_JOUR * INTERVALLE_MS for i in range(6)}
    fins["COURTUSDT"] = 60 * INTERVALLE_MS
    return fins


SEUILS = {"min_heures": 1.0, "min_jours": 2}


def _lancer(tmp_path, nom, max_workers, leve=frozenset(), delai=0.0, crees=None):
    store = KlineStore(tmp_path / nom)
    fins = fins_de_test()

    def fabrique():
        client = ClientUnivers(fins, leve=leve, delai=delai)
        if crees is not None:
            crees.append(client)
        return client

    return telecharger_univers(
        sorted(fins), store, 0, fabrique, max_workers=max_workers, **SEUILS
    )


def test_le_concurrent_produit_exactement_le_meme_rapport_que_le_sequentiel(tmp_path):
    """max_workers=1 est la version sequentielle : le rapport doit etre identique,
    lignes retenues comme paires ecartees, et dans le meme ordre."""
    sequentiel = _lancer(tmp_path, "seq", max_workers=1)
    concurrent = _lancer(tmp_path, "conc", max_workers=6)
    assert rendre_rapport(concurrent) == rendre_rapport(sequentiel)
    assert [r.pair for r in concurrent] == [r.pair for r in sequentiel]
    assert any(r.echec is not None for r in sequentiel), "le cas ecarte doit etre couvert"
    assert any(r.ligne is not None for r in sequentiel), "le cas retenu doit etre couvert"


def test_une_paire_qui_leve_n_empeche_pas_les_autres(tmp_path):
    resultats = _lancer(tmp_path, "panne", max_workers=4, leve=frozenset({"AAA3USDT"}))
    par_symbole = {r.symbole: r for r in resultats}
    assert len(resultats) == 7
    assert par_symbole["AAA3USDT"].ligne is None
    assert "panne reseau simulee" in par_symbole["AAA3USDT"].echec
    assert "panne reseau simulee" in rendre_rapport(resultats)
    for autre in ("AAA0USDT", "AAA1USDT", "AAA2USDT", "AAA4USDT", "AAA5USDT"):
        assert par_symbole[autre].ligne is not None, f"{autre} sacrifiee par l'echec voisin"


def test_un_client_est_instancie_par_thread_et_jamais_partage(tmp_path):
    """Le compteur `rejets` de BinanceClient est mutable : un client partage
    entre threads corromprait le comptage des rejets."""
    crees: list[ClientUnivers] = []
    _lancer(tmp_path, "threads", max_workers=3, delai=0.005, crees=crees)
    threads_utilises = {t for client in crees for t in client.threads}
    assert len(crees) == len(threads_utilises), "un client et un seul par thread"
    assert len(crees) <= 3, "plus de clients que de workers"
    assert len(crees) > 1, "aucune concurrence reelle : le test ne prouve rien"
    for client in crees:
        assert len(client.threads) == 1, "client partage entre deux threads"


def test_le_plafond_de_concurrence_reste_tres_en_dessous_du_budget_binance():
    """6000 unites/min, 2 unites par requete klines : 3000 requetes/min possibles.
    Le plafond retenu doit garder une marge d'au moins un ordre de grandeur."""
    requetes_par_minute = CONCURRENCE * 60
    assert requetes_par_minute * 2 <= 600, (
        f"CONCURRENCE={CONCURRENCE} consomme {requetes_par_minute * 2} unites/min"
    )


class ClientCassant(ClientFactice):
    """Sert normalement, sauf pour les symboles qui doivent lever."""

    def __init__(self, fin_ms: int, pannes: dict, page: int = 3):
        super().__init__(fin_ms=fin_ms, page=page)
        self.pannes = pannes
        self.servis: list[str] = []

    def get_klines(self, symbole, interval, start_ms, limit=1000):
        self.servis.append(symbole)
        if symbole in self.pannes:
            raise self.pannes[symbole]
        return super().get_klines(symbole, interval, start_ms, limit)


def _fin():
    return 6 * INTERVALLE_MS


def test_une_panne_technique_est_distinguee_d_une_exclusion_legitime(tmp_path):
    """Confondre les deux ferait passer une coupure reseau sur 60 paires pour
    un succes assorti d'un rapport vide."""
    store = KlineStore(tmp_path)
    client = ClientCassant(_fin(), pannes={"BBBUSDT": ConnectionError("reseau coupe")})
    resultats = telecharger_univers(
        ["AAAUSDT", "BBBUSDT"], store, debut_ms=0,
        fabrique_client=lambda: client, max_workers=1,
        min_heures=0.0, min_jours=0,
    )
    par_symbole = {r.symbole: r for r in resultats}
    assert par_symbole["BBBUSDT"].technique is True
    assert par_symbole["AAAUSDT"].technique is False
    assert par_symbole["AAAUSDT"].ligne is not None

    rapport = rendre_rapport(resultats)
    assert "## Echecs techniques (1)" in rapport
    assert "reseau coupe" in rapport


def test_une_exclusion_legitime_ne_va_pas_dans_les_echecs_techniques(tmp_path):
    store = KlineStore(tmp_path)
    client = ClientFactice(_fin())
    resultats = telecharger_univers(
        ["AAAUSDT"], store, debut_ms=0,
        fabrique_client=lambda: client, max_workers=1,
        min_heures=99999.0, min_jours=99999,
    )
    assert resultats[0].technique is False
    rapport = rendre_rapport(resultats)
    assert "## Paires ecartees (1)" in rapport
    assert "Echecs techniques" not in rapport


def test_un_rejet_de_debit_arrete_le_run_et_n_ecarte_aucune_paire(tmp_path):
    """Continuer a emettre pendant un 429 fait escalader Binance vers un ban."""
    store = KlineStore(tmp_path)
    client = ClientCassant(_fin(), pannes={"AAAUSDT": RateLimited(429, 120.0)})
    with pytest.raises(RateLimited):
        telecharger_univers(
            ["AAAUSDT", "BBBUSDT", "CCCUSDT"], store, debut_ms=0,
            fabrique_client=lambda: client, max_workers=1,
            min_heures=0.0, min_jours=0,
        )


def test_aucune_requete_ne_part_apres_le_premier_rejet_de_debit(tmp_path):
    """Le critere est binaire : a un seul thread, exactement UNE requete part.

    Sans sentinelle, le pool depile la file pendant que le thread principal
    remonte l'exception, et une requete supplementaire part pendant le ban.
    """
    store = KlineStore(tmp_path)

    class ClientBanni:
        def __init__(self):
            self.emises: list[str] = []

        def get_klines(self, symbole, interval, start_ms, limit=1000):
            self.emises.append(symbole)
            raise RateLimited(429, 120.0)

    client = ClientBanni()
    univers = [f"P{i:02d}USDT" for i in range(60)]
    with pytest.raises(RateLimited):
        telecharger_univers(
            univers, store, debut_ms=0,
            fabrique_client=lambda: client, max_workers=1,
            min_heures=0.0, min_jours=0,
        )
    assert len(client.emises) == 1, (
        f"{len(client.emises)} requetes emises pendant le rejet de debit, attendu 1"
    )


def test_une_interruption_annule_les_taches_restantes(tmp_path):
    """`shutdown(wait=True)` — le defaut — viderait la file entiere avant de
    propager : sur un run de 3 h, un Ctrl-C rendrait la main a la fin."""
    store = KlineStore(tmp_path)
    demarrees: list[str] = []
    verrou = threading.Lock()

    class ClientLent(ClientFactice):
        def get_klines(self, symbole, interval, start_ms, limit=1000):
            with verrou:
                demarrees.append(symbole)
            if symbole == "AAAUSDT":
                raise KeyboardInterrupt("ctrl-c")
            time.sleep(0.05)
            return super().get_klines(symbole, interval, start_ms, limit)

    client = ClientLent(_fin())
    univers = [f"{c}USDT" for c in ("AAA", "BBB", "CCC", "DDD", "EEE", "FFF")]
    with pytest.raises(KeyboardInterrupt):
        telecharger_univers(
            univers, store, debut_ms=0,
            fabrique_client=lambda: client, max_workers=1,
            min_heures=0.0, min_jours=0,
        )
    assert len(demarrees) < len(univers), (
        f"toutes les paires ont demarre malgre l'interruption : {demarrees}"
    )
