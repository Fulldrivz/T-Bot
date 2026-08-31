import pytest

from tbot.core.types import Candle
from tbot.data.binance_client import ParseRejected
from tbot.data.universe import (
    TOLERANCE_ANCIENNETE_MS,
    a_assez_d_historique,
    selectionner_univers,
    selectionner_univers_avec_historique,
    univers_du_fold,
)


class ClientFactice:
    def __init__(self, symboles):
        self._symboles = symboles

    def get_exchange_symbols(self, quote="USDT"):
        return self._symboles


def test_l_univers_est_borne_a_la_taille_demandee():
    client = ClientFactice([f"AAA{i}USDT" for i in range(200)])
    assert len(selectionner_univers(client, taille=60)) == 60


def test_les_paires_a_effet_de_levier_sont_exclues():
    """UP/DOWN/BULL/BEAR sont des tokens a levier, pas du spot comparable."""
    client = ClientFactice(["BTCUSDT", "BTCUPUSDT", "BTCDOWNUSDT", "ETHBULLUSDT", "ETHUSDT"])
    univers = selectionner_univers(client, taille=10)
    assert "BTCUSDT" in univers and "ETHUSDT" in univers
    for exclu in ("BTCUPUSDT", "BTCDOWNUSDT", "ETHBULLUSDT"):
        assert exclu not in univers


def test_les_stablecoins_sont_exclus():
    client = ClientFactice(["BTCUSDT", "USDCUSDT", "FDUSDUSDT", "TUSDUSDT", "ETHUSDT"])
    univers = selectionner_univers(client, taille=10)
    assert univers == ["BTCUSDT", "ETHUSDT"]


def test_btc_et_eth_sont_toujours_presents_comme_ancres():
    """BTC sert de benchmark obligatoire (spec §7.3)."""
    client = ClientFactice([f"AAA{i}USDT" for i in range(100)] + ["BTCUSDT", "ETHUSDT"])
    univers = selectionner_univers(client, taille=5)
    assert "BTCUSDT" in univers
    assert "ETHUSDT" in univers


def test_un_univers_vide_est_refuse():
    with pytest.raises(ValueError):
        selectionner_univers(ClientFactice([]), taille=10)


def test_une_taille_inferieure_au_nombre_d_ancres_est_refusee():
    """Demander moins de paires que les benchmarks obligatoires est une faute de contrat."""
    client = ClientFactice(["BTCUSDT", "ETHUSDT", "AAAUSDT"])
    with pytest.raises(ValueError, match="ancres"):
        selectionner_univers(client, taille=1)


def test_un_univers_entierement_filtre_est_refuse():
    client = ClientFactice(["USDCUSDT", "FDUSDUSDT", "BTCUPUSDT"])
    with pytest.raises(ValueError, match="eligible"):
        selectionner_univers(client, taille=10)


def test_les_doublons_renvoyes_par_l_exchange_sont_supprimes():
    client = ClientFactice(["BTCUSDT", "BTCUSDT", "ETHUSDT", "AAAUSDT", "AAAUSDT"])
    univers = selectionner_univers(client, taille=10)
    assert len(univers) == len(set(univers))
    assert univers.count("BTCUSDT") == 1


def test_la_taille_exacte_du_nombre_d_ancres_est_acceptee():
    """Cas limite : taille == len(ancres) doit passer, pas lever."""
    client = ClientFactice(["BTCUSDT", "ETHUSDT", "AAAUSDT"])
    assert selectionner_univers(client, taille=2) == ["BTCUSDT", "ETHUSDT"]


# --- Correction 1 : pre-filtre d'anciennete avant tout telechargement ---

JOUR_MS = 24 * 60 * 60 * 1000


class ClientKlines:
    """Client factice : chaque symbole a une date de premiere cotation.

    `get_klines(startTime=t)` rend la premiere bougie disponible a partir de t,
    exactement comme /api/v3/klines. Une paire listee apres t rend donc une
    bougie posterieure a t : c'est le signal d'anciennete insuffisante.
    """

    def __init__(self, premieres: dict[str, int], symboles=None):
        self.premieres = premieres
        self._symboles = sorted(premieres) if symboles is None else symboles
        self.appels: list[tuple[str, int, int]] = []

    def get_exchange_symbols(self, quote="USDT"):
        return self._symboles

    def get_klines(self, symbole, interval, start_ms, limit=1000):
        self.appels.append((symbole, start_ms, limit))
        premiere = self.premieres[symbole]
        debut = max(premiere, start_ms)
        return [Candle(open_time_ms=debut, open=1.0, high=1.0, low=1.0, close=1.0, volume=1.0)]


def test_une_paire_trop_recente_est_ecartee_en_une_seule_requete():
    """Le seuil verifie apres coup coutait ~1000 requetes par paire jetee."""
    client = ClientKlines({"NEWUSDT": 500 * JOUR_MS})
    assert a_assez_d_historique(client, "NEWUSDT", debut_ms=0) is False
    assert len(client.appels) == 1
    assert client.appels[0][2] == 1, "une bougie suffit, pas une page de 1000"


def test_une_paire_assez_ancienne_est_retenue():
    client = ClientKlines({"BTCUSDT": 0})
    assert a_assez_d_historique(client, "BTCUSDT", debut_ms=1000 * JOUR_MS) is True


def test_la_tolerance_borne_l_ecart_accepte():
    """Une bougie a debut_ms + tolerance passe, au-dela elle est refusee."""
    debut = 1000 * JOUR_MS
    juste = ClientKlines({"AUSDT": debut + TOLERANCE_ANCIENNETE_MS})
    trop = ClientKlines({"AUSDT": debut + TOLERANCE_ANCIENNETE_MS + 60_000})
    assert a_assez_d_historique(juste, "AUSDT", debut_ms=debut) is True
    assert a_assez_d_historique(trop, "AUSDT", debut_ms=debut) is False


def test_une_reponse_vide_vaut_anciennete_insuffisante():
    class ClientVide:
        def get_klines(self, symbole, interval, start_ms, limit=1000):
            return []

    assert a_assez_d_historique(ClientVide(), "AUSDT", debut_ms=0) is False


def test_un_payload_vide_signale_par_le_client_reel_vaut_anciennete_insuffisante():
    """BinanceClient leve ParseRejected sur payload vide au lieu de rendre []."""

    class ClientQuiRejette:
        def get_klines(self, symbole, interval, start_ms, limit=1000):
            raise ParseRejected("[payload_vide] toutes les lignes rejetees : payload vide")

    assert a_assez_d_historique(ClientQuiRejette(), "AUSDT", debut_ms=0) is False


def test_un_rejet_de_parsing_autre_que_le_vide_n_est_pas_avale():
    """Un schema inattendu est une anomalie, pas une paire recente."""

    class ClientCasse:
        def get_klines(self, symbole, interval, start_ms, limit=1000):
            raise ParseRejected("[colonnes_inattendues] attendu 12 colonnes, recu 5")

    with pytest.raises(ParseRejected, match="colonnes_inattendues"):
        a_assez_d_historique(ClientCasse(), "AUSDT", debut_ms=0)


def test_l_univers_filtre_ecarte_les_recentes_et_s_arrete_a_la_taille():
    debut = 1000 * JOUR_MS
    premieres = {"BTCUSDT": 0, "ETHUSDT": 0}
    for i in range(10):
        premieres[f"AAA{i}USDT"] = 0 if i % 2 == 0 else debut + 300 * JOUR_MS
    client = ClientKlines(premieres)
    univers = selectionner_univers_avec_historique(
        client, debut, taille=4, journal=lambda m: None
    )
    assert univers == ["BTCUSDT", "ETHUSDT", "AAA0USDT", "AAA2USDT"]
    testes = [a[0] for a in client.appels]
    assert "AAA4USDT" not in testes, "le balayage doit s'arreter des la taille atteinte"


def test_une_ancre_sans_historique_suffisant_leve():
    """BTC est le benchmark obligatoire : son absence est une anomalie, pas un filtre."""
    debut = 1000 * JOUR_MS
    client = ClientKlines({"BTCUSDT": debut + 300 * JOUR_MS, "ETHUSDT": 0, "AAAUSDT": 0})
    with pytest.raises(ValueError, match="BTCUSDT"):
        selectionner_univers_avec_historique(client, debut, taille=3, journal=lambda m: None)


def test_un_univers_filtre_incomplet_est_refuse():
    """Rendre 2 paires quand 5 sont demandees fausserait toute comparaison."""
    debut = 1000 * JOUR_MS
    premieres = {"BTCUSDT": 0, "ETHUSDT": 0}
    for i in range(6):
        premieres[f"AAA{i}USDT"] = debut + 300 * JOUR_MS
    client = ClientKlines(premieres)
    with pytest.raises(ValueError, match="anciennete"):
        selectionner_univers_avec_historique(client, debut, taille=5, journal=lambda m: None)


def test_le_journal_compte_les_candidats_examines_et_ecartes():
    debut = 1000 * JOUR_MS
    premieres = {"BTCUSDT": 0, "ETHUSDT": 0, "AAA0USDT": debut + 300 * JOUR_MS, "AAA1USDT": 0}
    client = ClientKlines(premieres)
    messages: list[str] = []
    selectionner_univers_avec_historique(client, debut, taille=3, journal=messages.append)
    joint = " ".join(messages)
    assert "2 candidats examines" in joint
    assert "1 ecarte" in joint


def test_une_ancre_absente_de_l_univers_eligible_est_une_anomalie():
    """Sans ce garde-fou, l'univers se construisait silencieusement sans BTC.

    249 symboles USDT sont en statut BREAK sur Binance : une ancre peut
    disparaitre d'exchangeInfo. La spec 7.3 en fait un benchmark obligatoire,
    donc son absence est une anomalie de l'exchange, pas un motif de continuer.
    """
    client = ClientKlines(
        premieres={"ETHUSDT": 0, "AAAUSDT": 0},
        symboles=["ETHUSDT", "AAAUSDT"],
    )
    with pytest.raises(ValueError, match="ancres absentes"):
        selectionner_univers_avec_historique(
            client, debut_ms=10_000, taille=2, journal=lambda *_: None
        )


def test_les_deux_ancres_presentes_ne_declenchent_rien():
    client = ClientKlines(
        premieres={"BTCUSDT": 0, "ETHUSDT": 0, "AAAUSDT": 0},
        symboles=["BTCUSDT", "ETHUSDT", "AAAUSDT"],
    )
    univers = selectionner_univers_avec_historique(
        client, debut_ms=10_000, taille=3, journal=lambda *_: None
    )
    assert "BTCUSDT" in univers and "ETHUSDT" in univers


# --- Correction 2 : univers reconstruit a chaque fold, sur le volume du train ---


def test_l_univers_est_trie_par_volume_du_train(tmp_path):
    from tbot.data.volume import VolumeStore
    from tbot.validation.folds import JOUR_MS, Fold

    vs = VolumeStore(tmp_path)
    for pair, vol in (("A/USDT", 10.0), ("B/USDT", 300.0), ("C/USDT", 50.0)):
        vs.ecrire(pair, [(j * JOUR_MS, vol) for j in range(120)])
    fold = Fold(0, 0, 90 * JOUR_MS, 91 * JOUR_MS, 120 * JOUR_MS)
    vols = {"A/USDT": 1.0, "B/USDT": 1.0, "C/USDT": 1.0}
    assert univers_du_fold(vs, vols, fold, ["A/USDT", "B/USDT", "C/USDT"], taille=2) == [
        "B/USDT",
        "C/USDT",
    ]


def test_une_paire_sous_le_plancher_de_volatilite_est_ecartee(tmp_path):
    """USD1USDT est 6e par volume et dans aucune liste ecrite a la main."""
    from tbot.data.volume import VolumeStore
    from tbot.validation.folds import JOUR_MS, Fold

    vs = VolumeStore(tmp_path)
    for pair in ("STABLE/USDT", "VRAI/USDT"):
        vs.ecrire(pair, [(j * JOUR_MS, 1000.0) for j in range(120)])
    fold = Fold(0, 0, 90 * JOUR_MS, 91 * JOUR_MS, 120 * JOUR_MS)
    vols = {"STABLE/USDT": 0.01, "VRAI/USDT": 0.9}
    assert univers_du_fold(vs, vols, fold, ["STABLE/USDT", "VRAI/USDT"], taille=2) == [
        "VRAI/USDT"
    ]


def test_une_paire_sans_volume_sur_le_train_est_ecartee_sans_planter(tmp_path):
    from tbot.data.volume import VolumeStore
    from tbot.validation.folds import JOUR_MS, Fold

    vs = VolumeStore(tmp_path)
    vs.ecrire("VIEUX/USDT", [(0, 1000.0)])
    vs.ecrire("BON/USDT", [(j * JOUR_MS, 500.0) for j in range(120)])
    fold = Fold(0, 60 * JOUR_MS, 90 * JOUR_MS, 91 * JOUR_MS, 120 * JOUR_MS)
    vols = {"VIEUX/USDT": 1.0, "BON/USDT": 1.0}
    assert univers_du_fold(vs, vols, fold, ["VIEUX/USDT", "BON/USDT"], taille=2) == [
        "BON/USDT"
    ]


def test_un_univers_de_fold_vide_est_refuse(tmp_path):
    from tbot.data.volume import VolumeStore
    from tbot.validation.folds import JOUR_MS, Fold

    vs = VolumeStore(tmp_path)
    vs.ecrire("STABLE/USDT", [(j * JOUR_MS, 1000.0) for j in range(120)])
    fold = Fold(0, 0, 90 * JOUR_MS, 91 * JOUR_MS, 120 * JOUR_MS)
    with pytest.raises(ValueError, match="aucune paire"):
        univers_du_fold(vs, {"STABLE/USDT": 0.01}, fold, ["STABLE/USDT"], taille=2)
