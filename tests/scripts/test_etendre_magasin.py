"""Tests hermetiques pour la marche a reculons : AUCUN reseau reel.

Le reseau (zips, checksums, pages du bucket) est un double en memoire, fourni
par `ReseauFactice` ci-dessous. Tout est construit en `tmp_path` : la marche
lit et ecrit uniquement dans ce dossier.
"""

import hashlib
import io
import itertools
import json
import threading
import time
import urllib.error
import zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import pytest

from scripts import etendre_magasin
from scripts.etendre_magasin import (
    ATTENTE_MAX_S,
    NOM_MANIFESTE,
    NOM_RAPPORT,
    PAGES_LISTING_MAX,
    URL_LISTING_S3,
    _parser,
    _parser_liste_bucket,
    _telecharger_reel,
    executer_marche,
)
from scripts.marche_archives import (
    _ecrire_manifeste,
    charger_manifeste,
    dernier_mois_du_magasin,
    formater_mois,
    jours_du_mois,
    mois_precedent,
    mois_suivant,
    plancher_heures,
    premier_ms_utc,
    trous_d_archives,
)
from tbot.core.types import Candle
from tbot.data.archives import BASE_URL, url_mensuelle
from tbot.data.binance_client import BACKOFF_INITIAL_S, TENTATIVES_MAX
from tbot.data.klines import KlineStore
from tbot.data.universe import ANCRES

MIN_HEURES_SP1 = 8000.0
MIN_JOURS_SP1 = 540
INTERVALLE_MS = 60_000

# Seuil minuscule reutilise par la plupart des tests : seule la densite SP1
# (test dedie) a besoin des vraies constantes MIN_HEURES/MIN_JOURS, qui
# imposeraient des dizaines de milliers de lignes par zip pour les autres
# scenarios (arret, reprise, checksum, trous) ou seul le COMPTE de paires
# mesurables importe, pas la valeur litterale du plancher.
SEUIL_TEST = {"min_heures": 3.0, "min_jours": 30}  # 0.1 h/jour de plancher


def _page_bucket(symboles: list[str]) -> str:
    prefixes = "".join(
        f"<CommonPrefixes><Prefix>data/spot/monthly/klines/{s}/</Prefix></CommonPrefixes>"
        for s in symboles
    )
    return f"<ListBucketResult>{prefixes}</ListBucketResult>"


def _ligne_candle(t_ms: int, volume: float) -> str:
    return f"{t_ms},1,1,1,1,{volume},{t_ms + 59999},1,1,1,1,0"


def _zip_mois(symbole: str, annee: int, mois: int, n_vivantes: int, n_mortes: int = 0) -> bytes:
    debut = premier_ms_utc((annee, mois))
    lignes = [_ligne_candle(debut + i * INTERVALLE_MS, 1.0) for i in range(n_vivantes)]
    lignes += [
        _ligne_candle(debut + (n_vivantes + i) * INTERVALLE_MS, 0.0) for i in range(n_mortes)
    ]
    nom_csv = f"{symbole}-1m-{annee:04d}-{mois:02d}.csv"
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w") as zf:
        zf.writestr(nom_csv, "\n".join(lignes))
    return tampon.getvalue()


class ReseauFactice:
    """Sert des octets pre-enregistres par URL exacte ; None = 404.

    Thread-safe (les appels comptes sont proteges par un verrou) : la marche
    telecharge jusqu'a 5 symboles de front (concurrence bornee, motif SP1).
    """

    def __init__(self):
        self.reponses: dict[str, bytes] = {}
        self.appels: Counter = Counter()
        self._verrou = threading.Lock()

    def ajouter_mois(
        self, symbole: str, annee: int, mois: int, n_vivantes: int,
        n_mortes: int = 0, absent: bool = False, checksum_corrompu: bool = False,
    ) -> None:
        url_zip, url_checksum = url_mensuelle(symbole, annee, mois)
        if absent:
            return  # rien enregistre => telecharger() rendra None (404)
        zip_octets = _zip_mois(symbole, annee, mois, n_vivantes, n_mortes)
        nom_attendu = f"{symbole}-1m-{annee:04d}-{mois:02d}.zip"
        hash_reel = hashlib.sha256(
            b"pas le bon contenu" if checksum_corrompu else zip_octets
        ).hexdigest()
        self.reponses[url_zip] = zip_octets
        self.reponses[url_checksum] = f"{hash_reel}  {nom_attendu}".encode()

    def telecharger(self, url: str) -> bytes | None:
        with self._verrou:
            self.appels[url] += 1
        return self.reponses.get(url)


def _peupler_mois_uniforme(
    reseau: ReseauFactice, symboles: list[str], annee: int, mois: int,
    n_vivantes: int, absents: frozenset[str] = frozenset(),
) -> None:
    for symbole in symboles:
        reseau.ajouter_mois(symbole, annee, mois, n_vivantes, absent=symbole in absents)


def _lister(bucket_symboles: list[str], compteur: list[int] | None = None):
    def _fake():
        if compteur is not None:
            compteur[0] += 1
        return [_page_bucket(bucket_symboles)]

    return _fake


# --- Test 1 : arret au premier mois sous 60, borne consignee ---------------


def test_la_marche_s_arrete_au_premier_mois_sous_60_et_consigne_la_borne(tmp_path):
    # 61 symboles eligibles (BTC/ETH ancres + 59 autres), tous mesurables en
    # 2024-08 et 2024-07 ; en 2024-06 seuls 59 le restent (2 absents du mois).
    autres = [f"AAA{i:02d}USDT" for i in range(59)]
    symboles = ["BTCUSDT", "ETHUSDT", *autres]
    assert len(symboles) == 61
    reseau = ReseauFactice()
    _peupler_mois_uniforme(reseau, symboles, 2024, 8, n_vivantes=200)
    _peupler_mois_uniforme(reseau, symboles, 2024, 7, n_vivantes=200)
    absents_juin = frozenset(autres[:2])
    _peupler_mois_uniforme(reseau, symboles, 2024, 6, n_vivantes=200, absents=absents_juin)

    resultat = executer_marche(
        racine=tmp_path / "klines", jusqua=(2024, 8),
        telecharger=reseau.telecharger, lister_pages=_lister(symboles),
        **SEUIL_TEST,
    )

    assert resultat.arret_mecanique is True
    assert resultat.mois_arret == (2024, 6)
    assert resultat.comptes["2024-08"] == 61
    assert resultat.comptes["2024-07"] == 61
    assert resultat.comptes["2024-06"] == 59
    assert "59" in resultat.motif and "60" in resultat.motif
    assert resultat.debut_ms == premier_ms_utc((2024, 7))

    # Les deux mois passants sont bien dans le magasin, le mois d'arret aussi
    # (il a fallu le telecharger pour compter ses mesurables).
    store = KlineStore(tmp_path / "klines")
    assert len(store.lire("BTC/USDT")) == 3 * 200  # aout + juillet + juin

    rapport = (tmp_path / NOM_RAPPORT).read_text(encoding="utf-8")
    assert "59 < 60" in rapport
    assert "2024-06" in rapport


# --- Test 2 : une ancre non mesurable arrete meme a 60 paires --------------


def test_une_ancre_non_mesurable_arrete_meme_a_60_paires(tmp_path):
    """Le PREMIER mois franchit la regle — C18 l'exige, sans quoi rien ne serait
    borne ; c'est le SECOND qui perd son ancre BTC malgre 60 autres mesurables."""
    autres = [f"BBB{i:02d}USDT" for i in range(59)]
    symboles = ["BTCUSDT", "ETHUSDT", *autres]
    reseau = ReseauFactice()
    _peupler_mois_uniforme(reseau, symboles, 2024, 8, n_vivantes=200)
    reseau.ajouter_mois("BTCUSDT", 2024, 7, n_vivantes=5)  # sous la densite
    reseau.ajouter_mois("ETHUSDT", 2024, 7, n_vivantes=200)
    for symbole in autres:
        reseau.ajouter_mois(symbole, 2024, 7, n_vivantes=200)

    resultat = executer_marche(
        racine=tmp_path / "klines", jusqua=(2024, 8),
        telecharger=reseau.telecharger, lister_pages=_lister(symboles),
        **SEUIL_TEST,
    )

    assert resultat.arret_mecanique is True
    assert resultat.mois_arret == (2024, 7)
    assert resultat.comptes["2024-08"] == 61
    assert resultat.comptes["2024-07"] == 60  # tout sauf BTCUSDT
    assert "ancre" in resultat.motif
    assert "BTCUSDT" in resultat.motif


# --- Test 3 : la densite reproduit SP1 au prorata --------------------------


def test_la_densite_de_mesurabilite_est_celle_de_sp1_au_prorata(tmp_path):
    # mois de 30 jours : plancher = 8000/540*30 = 444.44 h = 26 666.67 bougies
    # vivantes. 26 600 -> NON mesurable ; 26 700 -> mesurable. Les bougies a
    # volume nul ne comptent pas (200 injectees en plus ne changent rien).
    symboles = ["BTCUSDT", "ETHUSDT", "AAAUSDT", "BBBUSDT"]
    reseau = ReseauFactice()
    reseau.ajouter_mois("BTCUSDT", 2024, 6, n_vivantes=26_700)
    reseau.ajouter_mois("ETHUSDT", 2024, 6, n_vivantes=26_700)
    reseau.ajouter_mois("BBBUSDT", 2024, 6, n_vivantes=26_700)
    url_zip, _ = url_mensuelle("AAAUSDT", 2024, 6)
    zip_avec_mortes = _zip_mois("AAAUSDT", 2024, 6, n_vivantes=26_600, n_mortes=200)
    reseau.reponses[url_zip] = zip_avec_mortes
    _, url_checksum = url_mensuelle("AAAUSDT", 2024, 6)
    nom_attendu = "AAAUSDT-1m-2024-06.zip"
    reseau.reponses[url_checksum] = (
        f"{hashlib.sha256(zip_avec_mortes).hexdigest()}  {nom_attendu}".encode()
    )

    # BTC, ETH, BBB mesurables ; AAA non mesurable malgre les 200 bougies mortes.
    # 4 symboles seulement : le compte tombe sous 60 des le PREMIER mois, donc
    # C18 leve au lieu de borner. Le motif porte le COMPTE, qui est exactement ce
    # que ce test mesure : 3 et non 4, les bougies a volume nul ne comptant pas.
    with pytest.raises(ValueError, match=r"3 < 60"):
        executer_marche(
            racine=tmp_path / "klines", jusqua=(2024, 6),
            telecharger=reseau.telecharger, lister_pages=_lister(symboles),
            limite_mois=1, min_heures=MIN_HEURES_SP1, min_jours=MIN_JOURS_SP1,
        )


def test_plancher_heures_reproduit_la_formule_sp1_au_prorata():
    plancher = plancher_heures((2024, 6), MIN_HEURES_SP1, MIN_JOURS_SP1)
    assert plancher == pytest.approx(8000.0 / 540 * 30)


# --- Test 4 : la reprise saute les mois du manifeste -----------------------


def test_la_reprise_saute_les_mois_du_manifeste(tmp_path):
    racine = tmp_path / "klines"
    store = KlineStore(racine)
    deja = [
        Candle(
            open_time_ms=premier_ms_utc((2024, 8)) + i * INTERVALLE_MS,
            open=1.0, high=1.0, low=1.0, close=1.0, volume=1.0,
        )
        for i in range(200)
    ]
    store.ecrire("BTC/USDT", deja)
    contenu_avant = (racine / "BTC_USDT.parquet").read_bytes()

    # L'entree du manifeste porte un compte MESURABLE : une ancre consignee sous
    # la densite ferait echouer le premier mois et lever (C18) avant meme que la
    # reprise ne soit observable.
    manifeste_chemin = tmp_path / NOM_MANIFESTE
    manifeste_chemin.write_text(json.dumps([
        {"symbole": "BTCUSDT", "mois": "2024-08", "sha256": "x" * 64,
         "bougies": 200, "bougies_vivantes": 200},
    ]))

    # 61 symboles : le mois doit FRANCHIR la regle (C18), sans quoi la marche
    # leverait avant meme que la reprise ne puisse etre observee.
    autres = [f"CCC{i:02d}USDT" for i in range(59)]
    symboles = ["BTCUSDT", "ETHUSDT", *autres]
    reseau = ReseauFactice()
    _peupler_mois_uniforme(reseau, symboles, 2024, 8, n_vivantes=200)

    executer_marche(
        racine=racine, jusqua=(2024, 8),
        telecharger=reseau.telecharger, lister_pages=_lister(symboles),
        limite_mois=1, **SEUIL_TEST,
    )

    url_zip, url_checksum = url_mensuelle("BTCUSDT", 2024, 8)
    assert reseau.appels[url_zip] == 0
    assert reseau.appels[url_checksum] == 0
    url_zip_eth, _ = url_mensuelle("ETHUSDT", 2024, 8)
    assert reseau.appels[url_zip_eth] == 1

    assert (racine / "BTC_USDT.parquet").read_bytes() == contenu_avant


# --- Test 5 : un checksum faux leve et n'ecrit rien ------------------------


def test_un_checksum_faux_leve_et_n_ecrit_rien(tmp_path):
    racine = tmp_path / "klines"
    reseau = ReseauFactice()
    reseau.ajouter_mois("BTCUSDT", 2024, 8, n_vivantes=200, checksum_corrompu=True)

    with pytest.raises(ValueError, match="checksum"):
        executer_marche(
            racine=racine, jusqua=(2024, 8),
            telecharger=reseau.telecharger, lister_pages=_lister(["BTCUSDT"]),
            limite_mois=1, **SEUIL_TEST,
        )

    assert not (racine / "BTC_USDT.parquet").exists()
    manifeste_chemin = tmp_path / NOM_MANIFESTE
    manifeste = charger_manifeste(manifeste_chemin)
    assert ("BTCUSDT", "2024-08") not in manifeste


# --- Test 6 : un trou d'archives est nomme au rapport ----------------------


def test_un_trou_d_archives_est_nomme_au_rapport(tmp_path):
    autres = [f"DDD{i:02d}USDT" for i in range(58)]
    symboles = ["BTCUSDT", "ETHUSDT", "GAPUSDT", *autres]
    assert len(symboles) == 61
    reseau = ReseauFactice()
    for annee, mois in ((2024, 8), (2024, 7), (2024, 6)):
        _peupler_mois_uniforme(reseau, symboles, annee, mois, n_vivantes=200)
    # GAPUSDT existe en 08 et 06 mais 404 en 07 : un trou, pas une extinction.
    url_zip, _ = url_mensuelle("GAPUSDT", 2024, 7)
    del reseau.reponses[url_zip]

    resultat = executer_marche(
        racine=tmp_path / "klines", jusqua=(2024, 8),
        telecharger=reseau.telecharger, lister_pages=_lister(symboles),
        limite_mois=3, **SEUIL_TEST,
    )

    assert ("GAPUSDT", "2024-07") in resultat.trous
    rapport = (tmp_path / NOM_RAPPORT).read_text(encoding="utf-8")
    assert "Trous d'archives" in rapport
    assert "GAPUSDT" in rapport
    assert "2024-07" in rapport

    # C'est --limite-mois=3 qui a termine la marche ici (les 3 mois sont tous
    # au-dessus du seuil) : ne jamais fabriquer une borne mecanique a partir
    # d'un plafond de test/chronometrage.
    assert resultat.arret_mecanique is False
    assert resultat.mois_arret is None
    assert resultat.debut_ms is None
    assert "aucune borne" in rapport.lower()


def test_la_limite_de_mois_ne_fabrique_jamais_une_borne_mecanique(tmp_path):
    """Une regression qui ferait passer `arret_mecanique` a True sur une
    marche tronquee par --limite-mois fabriquerait une FAUSSE borne
    mecanique : c'est exactement ce que ce test epingle, independamment du
    scenario des trous ci-dessus."""
    autres = [f"FFF{i:02d}USDT" for i in range(59)]
    symboles = ["BTCUSDT", "ETHUSDT", *autres]
    reseau = ReseauFactice()
    for annee, mois in ((2024, 8), (2024, 7), (2024, 6)):
        _peupler_mois_uniforme(reseau, symboles, annee, mois, n_vivantes=200)

    resultat = executer_marche(
        racine=tmp_path / "klines", jusqua=(2024, 8),
        telecharger=reseau.telecharger, lister_pages=_lister(symboles),
        limite_mois=3, **SEUIL_TEST,
    )

    assert resultat.arret_mecanique is False
    assert resultat.mois_arret is None
    assert resultat.debut_ms is None
    assert len(resultat.mois_couverts) == 3

    rapport = (tmp_path / NOM_RAPPORT).read_text(encoding="utf-8")
    assert "aucune borne" in rapport.lower()


def test_debut_ms_franchit_l_annee_a_l_arret_de_decembre(tmp_path):
    """`debut_ms = premier_ms_utc(mois_suivant(mois_arret))` au bord d'annee :
    un arret mecanique en decembre doit deriver le 1er janvier SUIVANT, pas
    un 13eme mois de la meme annee. Valeur litterale, calculee independamment
    (2020-01-01T00:00:00Z), pas via `premier_ms_utc` (test non tautologique)."""
    autres = [f"GGG{i:02d}USDT" for i in range(59)]
    symboles = ["BTCUSDT", "ETHUSDT", *autres]
    reseau = ReseauFactice()
    _peupler_mois_uniforme(reseau, symboles, 2020, 1, n_vivantes=200)  # franchi
    # Decembre : 3 paires seulement existent (3 << 60) -> arret mecanique la.
    for symbole in ("BTCUSDT", "ETHUSDT", autres[0]):
        reseau.ajouter_mois(symbole, 2019, 12, n_vivantes=200)

    resultat = executer_marche(
        racine=tmp_path / "klines", jusqua=(2020, 1),
        telecharger=reseau.telecharger, lister_pages=_lister(symboles),
        **SEUIL_TEST,
    )

    assert resultat.arret_mecanique is True
    assert resultat.mois_arret == (2019, 12)
    assert resultat.debut_ms == 1577836800000  # 2020-01-01T00:00:00Z


# --- Test 7 : le rapport ne contient aucun rendement -----------------------


def test_le_rapport_ne_contient_aucun_rendement(tmp_path):
    autres = [f"EEE{i:02d}USDT" for i in range(59)]
    symboles = ["BTCUSDT", "ETHUSDT", *autres]
    reseau = ReseauFactice()
    _peupler_mois_uniforme(reseau, symboles, 2024, 8, n_vivantes=200)
    _peupler_mois_uniforme(reseau, symboles, 2024, 7, n_vivantes=5)  # sous le seuil partout

    executer_marche(
        racine=tmp_path / "klines", jusqua=(2024, 8),
        telecharger=reseau.telecharger, lister_pages=_lister(symboles),
        **SEUIL_TEST,
    )

    rapport = (tmp_path / NOM_RAPPORT).read_text(encoding="utf-8").lower()
    for mot in ("edge", "rendement", "pnl", "excedent"):
        assert mot not in rapport


# --- Tests additionnels (au-dela du brief, TDD strict) ---------------------


def test_lister_pages_est_appele_une_seule_fois_quel_que_soit_le_nombre_de_mois(tmp_path):
    symboles = ["BTCUSDT", "ETHUSDT", *[f"JJJ{i:02d}USDT" for i in range(59)]]
    reseau = ReseauFactice()
    for annee, mois in ((2024, 8), (2024, 7), (2024, 6)):
        _peupler_mois_uniforme(reseau, symboles, annee, mois, n_vivantes=200)
    compteur = [0]

    executer_marche(
        racine=tmp_path / "klines", jusqua=(2024, 8),
        telecharger=reseau.telecharger, lister_pages=_lister(symboles, compteur),
        limite_mois=3, **SEUIL_TEST,
    )

    assert compteur[0] == 1


def test_jours_du_mois_reconnait_28_29_30_31():
    assert jours_du_mois((2024, 2)) == 29  # bissextile
    assert jours_du_mois((2023, 2)) == 28
    assert jours_du_mois((2024, 4)) == 30
    assert jours_du_mois((2024, 1)) == 31


def test_mois_suivant_et_precedent_franchissent_l_annee():
    assert mois_suivant((2024, 12)) == (2025, 1)
    assert mois_precedent((2024, 1)) == (2023, 12)
    assert mois_suivant((2024, 7)) == (2024, 8)


def test_trous_d_archives_detecte_un_sandwich_et_ignore_les_bords():
    presence = {
        "SANDWICH": {"2024-06": True, "2024-07": False, "2024-08": True},
        "BORD_DEBUT": {"2024-06": False, "2024-07": True, "2024-08": True},
        "BORD_FIN": {"2024-06": True, "2024-07": True, "2024-08": False},
    }
    assert trous_d_archives(presence) == [("SANDWICH", "2024-07")]


# --- Correction (run reel) : le bon hote S3 pour le LISTING ----------------


def test_url_listing_s3_commence_par_l_hote_s3_jamais_la_racine_du_site():
    # La racine du site (BASE_URL, tbot.data.archives) sert la page HTML du
    # site vitrine sur ?delimiter=...&prefix=... (ParseError garanti) — pas
    # le XML ListBucketResult. Vu en reel (run --limite-mois 2).
    assert URL_LISTING_S3.startswith("https://s3-")
    assert "amazonaws.com" in URL_LISTING_S3
    assert not URL_LISTING_S3.startswith(BASE_URL)


def test_une_page_html_leve_une_valueerror_nommant_url_et_octets_jamais_un_parseerror():
    # Motif reel : la racine du site rend une page HTML (balise non fermee),
    # xml.etree la refuse par ParseError « mismatched tag » — jamais laisse
    # remonter tel quel, toujours nomme l'URL et le debut du contenu recu.
    page_html = '<!DOCTYPE html><html><head><meta charset="utf-8"></head><body>x</body></html>'
    with pytest.raises(ValueError, match="XML"):
        _parser_liste_bucket(page_html, "https://exemple.test/mauvais-hote")
    try:
        _parser_liste_bucket(page_html, "https://exemple.test/mauvais-hote")
    except ValueError as erreur:
        assert "https://exemple.test/mauvais-hote" in str(erreur)
        assert page_html[:80] in str(erreur)


def test_une_page_xml_valide_mais_pas_listbucketresult_leve_aussi():
    # Bien formee, mais pas la racine attendue (ex. reponse d'erreur S3) :
    # le meme garde doit refuser, pas seulement le cas ParseError brut.
    page = "<Error><Code>NoSuchBucket</Code></Error>"
    with pytest.raises(ValueError, match="ListBucketResult"):
        _parser_liste_bucket(page, "https://exemple.test/erreur-s3")


# --- Correction (run reel #2) : retry borne de _telecharger_reel -----------


class _ReponseFactice:
    """Mime le context-manager rendu par `urllib.request.urlopen`."""

    def __init__(self, contenu: bytes):
        self._contenu = contenu

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def read(self) -> bytes:
        return self._contenu


class _OuvreurFactice:
    """Sert une SEQUENCE d'issues (exception ou octets), une par appel.

    Compte les appels : les tests verifient a la fois le RESULTAT et le
    NOMBRE de tentatives, jamais l'un sans l'autre.
    """

    def __init__(self, sequence: list):
        self._sequence = list(sequence)
        self.appels = 0

    def __call__(self, requete, context, timeout):
        self.appels += 1
        issue = self._sequence[self.appels - 1]
        if isinstance(issue, Exception):
            raise issue
        return _ReponseFactice(issue)


def _http_error(code: int, headers: dict | None = None) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://exemple.test/x", code, "motif", headers or {}, None)


def test_deux_timeouts_puis_succes_rend_les_octets_et_reprend_deux_fois(monkeypatch):
    delais: list[float] = []
    monkeypatch.setattr(time, "sleep", lambda s: delais.append(s))
    ouvreur = _OuvreurFactice([TimeoutError("t1"), TimeoutError("t2"), b"contenu"])

    resultat = _telecharger_reel("https://exemple.test/x", ouvreur=ouvreur)

    assert resultat == b"contenu"
    assert ouvreur.appels == 3
    # tentative 1 -> BACKOFF x 2^0, tentative 2 -> BACKOFF x 2^1 (motif client SP1).
    assert delais == [BACKOFF_INITIAL_S * 1, BACKOFF_INITIAL_S * 2]


def test_les_tentatives_max_echecs_transitoires_levent_et_nomment_l_url(monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda s: None)
    ouvreur = _OuvreurFactice([TimeoutError("t")] * TENTATIVES_MAX)

    with pytest.raises(ValueError, match="https://exemple.test/x"):
        _telecharger_reel("https://exemple.test/x", ouvreur=ouvreur)

    assert ouvreur.appels == TENTATIVES_MAX


def test_404_rend_none_immediatement_sans_retry():
    ouvreur = _OuvreurFactice([_http_error(404)])

    assert _telecharger_reel("https://exemple.test/x", ouvreur=ouvreur) is None
    assert ouvreur.appels == 1


def test_403_leve_immediatement_sans_retry():
    ouvreur = _OuvreurFactice([_http_error(403)])

    with pytest.raises(urllib.error.HTTPError):
        _telecharger_reel("https://exemple.test/x", ouvreur=ouvreur)

    assert ouvreur.appels == 1


def test_429_reprend_et_respecte_le_retry_after_communique(monkeypatch):
    # Meme conduite que le client SP1 (BinanceClient._retry_after) : le
    # delai ANNONCE prime sur le backoff par defaut.
    delais: list[float] = []
    monkeypatch.setattr(time, "sleep", lambda s: delais.append(s))
    ouvreur = _OuvreurFactice([_http_error(429, {"Retry-After": "1.5"}), b"contenu"])

    resultat = _telecharger_reel("https://exemple.test/x", ouvreur=ouvreur)

    assert resultat == b"contenu"
    assert delais == [1.5]


def test_502_est_traite_comme_transitoire_et_reprend(monkeypatch):
    # Contrairement au client SP1 (aucun HTTPError n'y est repris) : ici les
    # archives sont des fichiers statiques CDN, un 5xx est transitoire.
    monkeypatch.setattr(time, "sleep", lambda s: None)
    ouvreur = _OuvreurFactice([_http_error(502), b"contenu"])

    assert _telecharger_reel("https://exemple.test/x", ouvreur=ouvreur) == b"contenu"
    assert ouvreur.appels == 2


def test_chaque_reprise_est_loggee_avec_url_motif_et_tentative(monkeypatch, capsys):
    monkeypatch.setattr(time, "sleep", lambda s: None)
    ouvreur = _OuvreurFactice([TimeoutError("panne"), b"contenu"])

    _telecharger_reel("https://exemple.test/log", ouvreur=ouvreur)

    sortie = capsys.readouterr().out
    assert "https://exemple.test/log" in sortie
    assert "TimeoutError" in sortie
    assert "1/" in sortie  # tentative 1 sur TENTATIVES_MAX


def test_le_sleep_du_backoff_ne_bloque_pas_les_autres_workers_qui_reprennent():
    """Concurrence bornee a 5 (motif SP1) : le sleep vit DANS le thread qui
    reprend, jamais un verrou global. Trois workers reprennent CHACUN une
    fois EN MEME TEMPS : si le sleep serialisait (verrou global par erreur),
    la duree totale vaudrait ~3 x BACKOFF_INITIAL_S ; en parallele (attendu),
    les trois sleeps se recouvrent et la duree reste proche d'UN backoff."""
    lents = [_OuvreurFactice([TimeoutError("t"), f"ok{i}".encode()]) for i in range(3)]

    debut = time.monotonic()
    with ThreadPoolExecutor(max_workers=5) as executeur:
        futures = [
            executeur.submit(_telecharger_reel, f"https://exemple.test/l{i}", ouvreur=o)
            for i, o in enumerate(lents)
        ]
        resultats = [f.result() for f in futures]
    duree = time.monotonic() - debut

    assert resultats == [f"ok{i}".encode() for i in range(3)]
    # Marge x2 pour absorber la variance de l'ordonnanceur de threads : trois
    # sleeps SERIALISES depasseraient largement cette borne (~1.5 s).
    assert duree < BACKOFF_INITIAL_S * 2


# --- Correction (run reel #3, ruling C15) : le remplissage UNIFORME --------
#
# Le premier chrono reel a ecrit 235 couples de 2024-08 : 72 paires d'origine
# etendues, et 163 symboles-ILOTS qui n'ont QUE ce mois. Partir d'une CONSTANTE
# 2024-08 a reculons ne remplit JAMAIS leur segment 2024-09 -> 2026-08, et le
# bassin de candidats de la campagne 2 ne serait pas uniforme sur la fenetre
# (~675 symboles avant 2024-09, ~105 apres). La marche part donc du DERNIER
# mois du magasin, et repasse sur tout ce que le magasin SP1 tient deja.

DERNIER_MS_MAGASIN = 1788193080000
"""2026-08-31T16:18:00Z — la fin REELLE du magasin au moment de ce correctif.
Valeur litterale (pas un calcul) : c'est un FAIT mesure, pas une derivation."""


def _ecrire_ancres(racine, dernier_ms: int, n_bougies: int = 5) -> KlineStore:
    """Un magasin minuscule dont les DEUX ancres finissent a `dernier_ms`."""
    store = KlineStore(racine)
    bougies = [
        Candle(
            open_time_ms=dernier_ms - (n_bougies - 1 - i) * INTERVALLE_MS,
            open=1.0, high=1.0, low=1.0, close=1.0, volume=1.0,
        )
        for i in range(n_bougies)
    ]
    for paire in ("BTC/USDT", "ETH/USDT"):
        store.ecrire(paire, bougies)
    return store


def test_jusqua_par_defaut_est_le_dernier_mois_du_magasin(tmp_path):
    """Le mois de depart est DERIVE du magasin, jamais une constante : sinon la
    marche repart d'un bord qui a cesse d'etre le bord des le premier run."""
    racine = tmp_path / "klines"
    _ecrire_ancres(racine, DERNIER_MS_MAGASIN)
    assert dernier_mois_du_magasin(racine, ANCRES) == (2026, 8)

    # Donnee absente = ValueError, jamais un repli plausible : sans ancre, il
    # n'y a pas de bord, et un mois par defaut inventerait une fenetre.
    with pytest.raises(ValueError, match="BTCUSDT"):
        dernier_mois_du_magasin(tmp_path / "vide", ANCRES)
    racine_bancale = tmp_path / "bancale"
    KlineStore(racine_bancale).ecrire("BTC/USDT", [
        Candle(open_time_ms=DERNIER_MS_MAGASIN, open=1.0, high=1.0,
               low=1.0, close=1.0, volume=1.0)])
    with pytest.raises(ValueError, match="ETHUSDT"):
        dernier_mois_du_magasin(racine_bancale, ANCRES)

    # Deux ancres desynchronisees : c'est le PLUS RECENT des deux bords qui
    # decide. Un `min` sauterait a jamais le mois que l'ancre en retard n'a
    # pas ; le `max` fait repasser la marche dessus et le comble.
    racine_decalee = tmp_path / "decalee"
    store_decale = KlineStore(racine_decalee)
    for paire, ms in (("BTC/USDT", DERNIER_MS_MAGASIN),
                      ("ETH/USDT", premier_ms_utc((2026, 7)))):
        store_decale.ecrire(paire, [Candle(open_time_ms=ms, open=1.0, high=1.0,
                                           low=1.0, close=1.0, volume=1.0)])
    assert dernier_mois_du_magasin(racine_decalee, ANCRES) == (2026, 8)


def test_la_cli_ne_porte_plus_de_mois_de_depart_constant():
    """`--jusqua` reste disponible (tests, chronometrage), mais son DEFAUT n'est
    plus un mois grave dans le code : c'est le magasin qui le dit."""
    assert _parser().parse_args([]).jusqua is None
    assert _parser().parse_args(["--jusqua", "2024-08"]).jusqua == "2024-08"


def test_un_mois_deja_au_magasin_est_fusionne_sans_alterer_les_bougies(tmp_path):
    """Le magasin SP1 n'est ni special ni protege : la marche repasse dessus.

    Verifie sur donnees IDENTIQUES (archive == API, prouve sur BTCUSDT 2024-10 :
    44 640 bougies communes, 0 difference o/h/l/c/v) — `KlineStore.ecrire`
    dedoublonne par `open_time_ms`, donc la fusion est un no-op au BYTE pres.
    Le manifeste, lui, est la SEULE source d'idempotence : le couple absent du
    manifeste est retelecharge meme si le parquet a deja le mois.
    """
    racine = tmp_path / "klines"
    # 61 symboles : le mois doit FRANCHIR la regle (C18) pour que la marche aille
    # au bout ; seul BTC nous interesse ici, les 60 autres font le compte.
    symboles = ["BTCUSDT", "ETHUSDT", *[f"III{i:02d}USDT" for i in range(59)]]
    reseau = ReseauFactice()
    _peupler_mois_uniforme(reseau, symboles, 2026, 8, n_vivantes=200)
    debut = premier_ms_utc((2026, 8))
    identiques = [
        Candle(open_time_ms=debut + i * INTERVALLE_MS, open=1.0, high=1.0,
               low=1.0, close=1.0, volume=1.0)
        for i in range(200)
    ]
    store = KlineStore(racine)
    store.ecrire("BTC/USDT", identiques)
    parquet = racine / "BTC_USDT.parquet"
    avant = hashlib.sha256(parquet.read_bytes()).hexdigest()

    executer_marche(
        racine=racine, jusqua=(2026, 8), telecharger=reseau.telecharger,
        lister_pages=_lister(symboles), limite_mois=1, **SEUIL_TEST,
    )

    assert hashlib.sha256(parquet.read_bytes()).hexdigest() == avant
    assert len(store.lire("BTC/USDT")) == 200  # fusionne, jamais duplique
    url_zip, _ = url_mensuelle("BTCUSDT", 2026, 8)
    assert reseau.appels[url_zip] == 1  # le parquet ne dispense PAS du telechargement
    assert ("BTCUSDT", "2026-08") in charger_manifeste(tmp_path / NOM_MANIFESTE)


def test_un_ilot_est_complete_vers_l_avant(tmp_path):
    """Un symbole que le magasin SP1 ignore (delistee, ou jamais telechargee)
    recoit ses mois RECENTS comme les anciens — c'est ce qui rend le bassin de
    candidats uniforme sur toute la fenetre. Aucun `jusqua` n'est passe ici :
    c'est le defaut derive du magasin qui doit amener la marche sur 2026-08."""
    racine = tmp_path / "klines"
    autres = [f"HHH{i:02d}USDT" for i in range(58)]
    symboles = ["BTCUSDT", "ETHUSDT", "ACAUSDT", *autres]
    assert len(symboles) == 61
    reseau = ReseauFactice()
    for annee, mois in ((2026, 8), (2026, 7)):
        _peupler_mois_uniforme(reseau, symboles, annee, mois, n_vivantes=200)
    _ecrire_ancres(racine, DERNIER_MS_MAGASIN)
    assert not (racine / "ACA_USDT.parquet").exists()  # l'ilot n'est pas au magasin

    resultat = executer_marche(
        racine=racine, telecharger=reseau.telecharger,
        lister_pages=_lister(symboles), limite_mois=2, **SEUIL_TEST,
    )

    assert resultat.jusqua == (2026, 8)
    assert [formater_mois(m) for m in resultat.mois_couverts] == ["2026-08", "2026-07"]
    ilot = KlineStore(racine).lire("ACA/USDT")
    assert len(ilot) == 2 * 200
    assert min(c.open_time_ms for c in ilot) == premier_ms_utc((2026, 7))
    assert max(c.open_time_ms for c in ilot) < premier_ms_utc((2026, 9))
    manifeste = charger_manifeste(tmp_path / NOM_MANIFESTE)
    assert ("ACAUSDT", "2026-08") in manifeste and ("ACAUSDT", "2026-07") in manifeste
    rapport = (tmp_path / NOM_RAPPORT).read_text(encoding="utf-8")
    assert "| 2026-08 | 61 |" in rapport and "| 2026-07 | 61 |" in rapport


# --- Ruling C18 : jamais de borne dans le futur ----------------------------


JOUR_MS = 86_400_000


def test_un_premier_mois_qui_echoue_leve_au_lieu_de_borner_le_futur(tmp_path):
    """Binance publie l'archive du mois M au debut du mois M+1. Le mois de depart
    etant desormais LU du magasin (C15), il peut tomber sur un mois dont l'archive
    n'existe pas encore : tout est 404, zero paire mesurable, et l'ancienne regle
    en faisait un arret MECANIQUE — une borne posee dans le FUTUR, sortie 0, sans
    qu'aucun mois n'ait jamais franchi la regle. Un arret mecanique exige au moins
    un mois franchi ; a defaut la marche LEVE."""
    racine = tmp_path / "klines"
    _ecrire_ancres(racine, premier_ms_utc((2026, 9)) + 4 * JOUR_MS)
    symboles = ["BTCUSDT", "ETHUSDT", *[f"KKK{i:02d}USDT" for i in range(59)]]
    reseau = ReseauFactice()  # aucune reponse enregistree : tout est 404

    with pytest.raises(ValueError) as leve:
        executer_marche(
            racine=racine, telecharger=reseau.telecharger,
            lister_pages=_lister(symboles), **SEUIL_TEST,
        )

    message = str(leve.value)
    assert "2026-09" in message
    assert "aucun mois franchi" in message
    assert "archive non publiee" in message
    # Rien n'est consigne : ni rapport, ni borne.
    assert not (tmp_path / NOM_RAPPORT).exists()


# --- Ruling C19 : le manifeste s'ecrit atomiquement, et trie ---------------


def test_le_manifeste_s_ecrit_atomiquement_et_trie(tmp_path):
    """Le manifeste est la SEULE source de reprise, reecrit en entier apres
    CHAQUE couple reussi : une ecriture en place interrompue (kill, veille du
    Mac, disque plein) laisserait un JSON tronque et perdrait des HEURES de
    marche deja faite. Un `.tmp` frere puis `os.replace` : le fichier final
    passe d'un contenu complet au suivant, jamais par un etat intermediaire."""
    chemin = tmp_path / NOM_MANIFESTE
    manifeste = {
        ("ZZZUSDT", "2024-08"): {"symbole": "ZZZUSDT", "mois": "2024-08", "bougies": 1},
        ("AAAUSDT", "2024-09"): {"symbole": "AAAUSDT", "mois": "2024-09", "bougies": 2},
        ("AAAUSDT", "2024-08"): {"symbole": "AAAUSDT", "mois": "2024-08", "bougies": 3},
    }
    _ecrire_manifeste(chemin, manifeste)

    entrees = json.loads(chemin.read_text(encoding="utf-8"))
    assert [(e["symbole"], e["mois"]) for e in entrees] == [
        ("AAAUSDT", "2024-08"), ("AAAUSDT", "2024-09"), ("ZZZUSDT", "2024-08"),
    ]
    assert list(tmp_path.glob("*.tmp")) == []  # rien ne traine apres l'ecriture

    # Un kill EN PLEINE ecriture laisse le `.tmp` tronque ; le fichier final,
    # lui, n'a jamais ete ouvert en ecriture : la reprise relit tout.
    (tmp_path / f"{NOM_MANIFESTE}.tmp").write_text('[{"symbole": "AAA', encoding="utf-8")
    releve = charger_manifeste(chemin)
    assert len(releve) == 3
    assert ("ZZZUSDT", "2024-08") in releve and ("AAAUSDT", "2024-09") in releve


# --- Ruling C20 : ce que l'archive change est COMPTE -----------------------


def test_les_bougies_changees_par_l_archive_sont_comptees_au_manifeste_et_au_rapport(tmp_path):
    """C15 fait repasser l'archive sur TOUT le magasin SP1, et `ecrire` garde la
    derniere version : l'archive GAGNE. L'identite archive/API n'est verifiee que
    sur deux mois (BTC 2024-10, BTC 2026-06) — trop peu pour ecraser 105 paires
    x 24 mois en silence. La marche ne leve pas (un COMPTAGE, jamais une mesure),
    mais rien ne change sans etre dit : manifeste ET rapport."""
    racine = tmp_path / "klines"
    symboles = ["BTCUSDT", "ETHUSDT", *[f"LLL{i:02d}USDT" for i in range(59)]]
    reseau = ReseauFactice()
    _peupler_mois_uniforme(reseau, symboles, 2026, 8, n_vivantes=200)
    debut = premier_ms_utc((2026, 8))
    # Le magasin porte deja le mois — mais UNE bougie y vaut autre chose.
    deja = [
        Candle(open_time_ms=debut + i * INTERVALLE_MS,
               open=2.0 if i == 7 else 1.0, high=2.0 if i == 7 else 1.0,
               low=2.0 if i == 7 else 1.0, close=2.0 if i == 7 else 1.0, volume=1.0)
        for i in range(200)
    ]
    KlineStore(racine).ecrire("BTC/USDT", deja)

    executer_marche(
        racine=racine, jusqua=(2026, 8), telecharger=reseau.telecharger,
        lister_pages=_lister(symboles), limite_mois=1, **SEUIL_TEST,
    )

    manifeste = charger_manifeste(tmp_path / NOM_MANIFESTE)
    assert manifeste[("BTCUSDT", "2026-08")]["bougies_divergentes"] == 1
    assert manifeste[("ETHUSDT", "2026-08")]["bougies_divergentes"] == 0
    rapport = (tmp_path / NOM_RAPPORT).read_text(encoding="utf-8")
    assert "Bougies divergentes" in rapport
    assert "BTCUSDT 2026-08 : 1" in rapport
    assert "ETHUSDT" not in rapport  # seuls les couples > 0 sont nommes


# --- Minors de la vague finale : libelle, plafonds, pagination -------------


def test_la_derniere_tentative_ne_s_annonce_pas_comme_une_reprise(monkeypatch, capsys):
    """« reprise tentative 5/5 » etait un mensonge : a la derniere tentative rien
    ne reprend, la fonction leve. Le journal d'un run de 6-8 h ne doit pas faire
    chercher une reprise qui n'a jamais eu lieu."""
    monkeypatch.setattr(time, "sleep", lambda s: None)
    ouvreur = _OuvreurFactice([TimeoutError("t")] * TENTATIVES_MAX)

    with pytest.raises(ValueError):
        _telecharger_reel("https://exemple.test/x", ouvreur=ouvreur)

    sortie = capsys.readouterr().out
    assert f"{TENTATIVES_MAX}/{TENTATIVES_MAX}" not in sortie
    assert sortie.count("reprise") == TENTATIVES_MAX - 1


def test_un_retry_after_delirant_est_plafonne(monkeypatch):
    """`Retry-After` vient du SERVEUR : honore sans plafond, une valeur absurde
    (ou une erreur de configuration en face) endormirait un worker des heures."""
    delais: list[float] = []
    monkeypatch.setattr(time, "sleep", lambda s: delais.append(s))
    ouvreur = _OuvreurFactice([_http_error(429, {"Retry-After": "86400"}), b"contenu"])

    assert _telecharger_reel("https://exemple.test/x", ouvreur=ouvreur) == b"contenu"
    assert delais == [ATTENTE_MAX_S]


def _page_s3(symboles: list[str], tronquee: bool, marqueur: str = "") -> bytes:
    prefixes = "".join(
        f"<CommonPrefixes><Prefix>data/spot/monthly/klines/{s}/</Prefix></CommonPrefixes>"
        for s in symboles
    )
    suite = f"<NextMarker>{marqueur}</NextMarker>" if marqueur else ""
    return (
        f"<ListBucketResult>{prefixes}"
        f"<IsTruncated>{'true' if tronquee else 'false'}</IsTruncated>{suite}"
        "</ListBucketResult>"
    ).encode()


def test_un_marqueur_de_pagination_qui_n_avance_pas_leve(monkeypatch):
    """Un serveur qui rendrait deux fois le meme NextMarker ferait tourner le
    listing en boucle sur la meme page, sans fin et sans erreur."""
    pages = iter([_page_s3(["AAAUSDT"], True, "M1"), _page_s3(["BBBUSDT"], True, "M1")])
    monkeypatch.setattr(etendre_magasin, "_telecharger_reel", lambda url: next(pages))

    with pytest.raises(ValueError, match="marqueur"):
        list(etendre_magasin._lister_pages_reel())


def test_le_listing_est_plafonne_en_nombre_de_pages(monkeypatch):
    """Meme avec un marqueur qui avance, une pagination sans fin est une panne :
    le bucket reel rend 4 pages, le plafond est un ordre de grandeur au-dessus."""
    compteur = itertools.count()

    def _page(url):
        n = next(compteur)
        return _page_s3([f"S{n:03d}USDT"], True, f"M{n:04d}")

    monkeypatch.setattr(etendre_magasin, "_telecharger_reel", _page)

    with pytest.raises(ValueError, match="pages"):
        list(etendre_magasin._lister_pages_reel())
    assert next(compteur) == PAGES_LISTING_MAX  # jamais une page de plus
