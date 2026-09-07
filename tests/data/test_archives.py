"""Tests hermetiques pour tbot.data.archives : AUCUN reseau, que des octets."""

import hashlib
import io
import urllib.parse
import zipfile

import pytest

from tbot.core.types import Candle
from tbot.data.archives import (
    bougies_du_zip,
    symboles_du_bucket,
    symboles_eligibles,
    url_mensuelle,
    verifier_checksum,
)


def _zip_avec_csv(contenu: str, nom: str = "BTCUSDT-1m-2020-01.csv") -> bytes:
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w") as zf:
        zf.writestr(nom, contenu)
    return tampon.getvalue()


# --- symboles_du_bucket -------------------------------------------------

def test_symboles_du_bucket_parse_les_pages_xml():
    page = ('<?xml version="1.0"?><ListBucketResult>'
            "<CommonPrefixes><Prefix>data/spot/monthly/klines/BTCUSDT/</Prefix></CommonPrefixes>"
            "<CommonPrefixes><Prefix>data/spot/monthly/klines/MIRUSDT/</Prefix></CommonPrefixes>"
            "<CommonPrefixes><Prefix>data/spot/monthly/klines/ETHBTC/</Prefix></CommonPrefixes>"
            "</ListBucketResult>")
    assert symboles_du_bucket([page]) == ["BTCUSDT", "ETHBTC", "MIRUSDT"]


def test_symboles_du_bucket_assemble_plusieurs_pages_sans_y_retourner():
    """La pagination (NextMarker) est geree par l'appelant : deux pages fournies,
    deux fragments assembles, jamais de second appel reseau depuis ce module."""
    page1 = ("<ListBucketResult>"
             "<CommonPrefixes><Prefix>data/spot/monthly/klines/BTCUSDT/</Prefix></CommonPrefixes>"
             "</ListBucketResult>")
    page2 = ("<ListBucketResult>"
             "<CommonPrefixes><Prefix>data/spot/monthly/klines/ETHUSDT/</Prefix></CommonPrefixes>"
             "</ListBucketResult>")
    assert symboles_du_bucket([page1, page2]) == ["BTCUSDT", "ETHUSDT"]


def test_symboles_du_bucket_ignore_le_prefixe_racine_hors_commonprefixes():
    """Le ListBucketResult S3 reel porte aussi un <Prefix> de premier niveau qui
    echo le parametre de la requete (namespace inclus) : ce n'est pas un symbole,
    il ne doit ni etre pris pour un symbole ni faire lever le parseur."""
    page = ('<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
            "<Prefix>data/spot/monthly/klines/</Prefix>"
            "<CommonPrefixes><Prefix>data/spot/monthly/klines/BTCUSDT/</Prefix></CommonPrefixes>"
            "</ListBucketResult>")
    assert symboles_du_bucket([page]) == ["BTCUSDT"]


def test_symboles_du_bucket_refuse_un_prefixe_de_commonprefixes_inattendu():
    page = ("<ListBucketResult>"
            "<CommonPrefixes><Prefix>data/spot/monthly/klines/</Prefix></CommonPrefixes>"
            "</ListBucketResult>")
    with pytest.raises(ValueError, match="prefixe"):
        symboles_du_bucket([page])


def test_symboles_du_bucket_refuse_un_prefixe_a_deux_segments():
    # Structurel (ruling C13), pas alphabetique : deux segments apres
    # klines/ (une sous-arborescence inattendue) leve toujours.
    page = ("<ListBucketResult>"
            "<CommonPrefixes><Prefix>data/spot/monthly/klines/BTCUSDT/1m/</Prefix>"
            "</CommonPrefixes></ListBucketResult>")
    with pytest.raises(ValueError, match="prefixe"):
        symboles_du_bucket([page])


def test_symboles_du_bucket_accepte_un_prefixe_non_ascii_reel():
    # Vraie paire spot Binance 2025 (prefixe reel du bucket) : le garde vise
    # la STRUCTURE, pas l'alphabet — un nom non-ASCII est un symbole
    # legitime, c'est symboles_eligibles qui juge par suffixe (ruling C13).
    # Espace de noms S3 reel + NextMarker, comme la page 1 capturee en reel.
    page = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
        "<Name>data.binance.vision</Name>"
        "<Prefix>data/spot/monthly/klines/</Prefix><Marker></Marker>"
        "<NextMarker>data/spot/monthly/klines/币安人生USDT/</NextMarker>"
        "<MaxKeys>1000</MaxKeys><Delimiter>/</Delimiter><IsTruncated>true</IsTruncated>"
        "<CommonPrefixes><Prefix>data/spot/monthly/klines/BTCUSDT/</Prefix></CommonPrefixes>"
        "<CommonPrefixes><Prefix>data/spot/monthly/klines/币安人生TRY/</Prefix></CommonPrefixes>"
        "</ListBucketResult>"
    )
    assert symboles_du_bucket([page]) == sorted(["BTCUSDT", "币安人生TRY"])


# --- symboles_eligibles ---------------------------------------------------

def test_symboles_eligibles_replique_le_filtre_sp1():
    bruts = ["BTCUSDT", "ETHBTC", "USDCUSDT", "BTCUPUSDT", "MIRUSDT", "ETHUSDT"]
    assert symboles_eligibles(bruts) == ["BTCUSDT", "ETHUSDT", "MIRUSDT"]
    # ETHBTC : quote non-USDT ; USDCUSDT : STABLES ; BTCUPUSDT : SUFFIXES_LEVIER


# --- url_mensuelle ----------------------------------------------------------

def test_url_mensuelle_construit_le_zip_et_le_checksum():
    url_zip, url_checksum = url_mensuelle("BTCUSDT", 2020, 1)
    assert url_zip == (
        "https://data.binance.vision/data/spot/monthly/klines/BTCUSDT/1m/"
        "BTCUSDT-1m-2020-01.zip"
    )
    assert url_checksum == url_zip + ".CHECKSUM"


def test_url_mensuelle_pad_le_mois_sur_deux_chiffres():
    url_zip, _ = url_mensuelle("ETHUSDT", 2024, 9)
    assert "ETHUSDT-1m-2024-09.zip" in url_zip


def test_url_mensuelle_percent_encode_un_symbole_non_ascii():
    # Vrai symbole spot Binance 2025. Le CHEMIN encode (le nom de fichier
    # RENDU par verifier_checksum/bougies_du_zip, lui, reste non encode :
    # c'est le nom reel du texte CHECKSUM, jamais une URL).
    symbole = "币安人生USDT"
    url_zip, url_checksum = url_mensuelle(symbole, 2025, 1)
    assert symbole not in url_zip  # les octets non-ASCII sont echappes
    assert "%" in url_zip
    assert urllib.parse.unquote(url_zip) == (
        "https://data.binance.vision/data/spot/monthly/klines/"
        f"{symbole}/1m/{symbole}-1m-2025-01.zip"
    )
    assert url_checksum == url_zip + ".CHECKSUM"


# --- verifier_checksum -------------------------------------------------

def test_verifier_checksum_refuse_l_ecart():
    octets = b"contenu"
    bon = hashlib.sha256(octets).hexdigest()
    verifier_checksum(octets, f"{bon}  X-1m-2020-01.zip", "X-1m-2020-01.zip")  # passe
    with pytest.raises(ValueError, match="checksum"):
        verifier_checksum(octets, f"{'0' * 64}  X-1m-2020-01.zip", "X-1m-2020-01.zip")
    with pytest.raises(ValueError, match="nom"):
        verifier_checksum(octets, f"{bon}  AUTRE.zip", "X-1m-2020-01.zip")


# --- bougies_du_zip ------------------------------------------------------

def test_bougies_du_zip_lit_les_six_premieres_colonnes():
    ligne1 = ("1577836800000,7195.24,7196.25,7178.64,7179.78,555.98,"
              "1577836859999,3997900.9,890,278.1,1999845.0,0")
    ligne2 = ("1577836860000,7179.78,7180.00,7175.00,7176.50,102.3,"
              "1577836919999,731234.5,45,20.1,150000.0,0")
    octets = _zip_avec_csv("\n".join([ligne1, ligne2]))
    bougies = bougies_du_zip(octets)
    assert bougies == [
        Candle(open_time_ms=1577836800000, open=7195.24, high=7196.25,
               low=7178.64, close=7179.78, volume=555.98),
        Candle(open_time_ms=1577836860000, open=7179.78, high=7180.00,
               low=7175.00, close=7176.50, volume=102.3),
    ]


def test_un_horodatage_en_microsecondes_est_converti_exactement():
    """Ruling C17. Binance a bascule les archives sur les MICROSECONDES (16
    chiffres, toujours sans en-tete) et la marche couvre desormais jusqu'a
    2026-08 (ruling C15) : ce format EST celui du segment recent, pas une
    anomalie. Verifie en reel sur BTCUSDT 2026-06 — toutes les valeurs
    multiples de 1000, et apres `// 1000` les 43 200 bougies sont identiques,
    champ a champ, a celles que l'API SP1 avait deja mises au magasin."""
    ligne = ("1785542400000000,7195.24,7196.25,7178.64,7179.78,555.98,"
             "1785542459999000,3997900.9,890,278.1,1999845.0,0")
    octets = _zip_avec_csv(ligne)
    assert bougies_du_zip(octets) == [
        Candle(open_time_ms=1785542400000, open=7195.24, high=7196.25,
               low=7178.64, close=7179.78, volume=555.98),
    ]


def test_un_horodatage_en_microsecondes_non_multiple_de_1000_leve():
    """La conversion est EXACTE ou elle n'a pas lieu : un reste non nul porterait
    une precision sub-milliseconde que le magasin ne sait pas representer — la
    ligne et la valeur sont nommees, jamais un arrondi silencieux."""
    ligne = ("1785542400000001,7195.24,7196.25,7178.64,7179.78,555.98,"
             "1785542459999000,3997900.9,890,278.1,1999845.0,0")
    octets = _zip_avec_csv(ligne)
    with pytest.raises(ValueError, match="1785542400000001"):
        bougies_du_zip(octets)


@pytest.mark.parametrize("horodatage", [1577836800, 15778368000000000000])
def test_un_horodatage_d_une_autre_magnitude_leve(horodatage):
    """Ni millisecondes (13 chiffres) ni microsecondes (16) : secondes ou
    nanosecondes ne sont pas des formats d'archive connus, et deviner lequel
    serait exactement la conversion silencieuse que le depot interdit."""
    ligne = (f"{horodatage},7195.24,7196.25,7178.64,7179.78,555.98,"
             "1577836859999,3997900.9,890,278.1,1999845.0,0")
    with pytest.raises(ValueError, match="horodatage"):
        bougies_du_zip(_zip_avec_csv(ligne))


def test_une_entete_leve_sur_la_premiere_cellule_non_entiere():
    # premiere cellule non entiere (entete "open_time" des fichiers recents) -> ValueError
    entete = ("open_time,open,high,low,close,volume,close_time,quote_volume,"
              "count,taker_buy_base,taker_buy_quote,ignore")
    octets = _zip_avec_csv(entete)
    with pytest.raises(ValueError):
        bougies_du_zip(octets)


def test_bougies_du_zip_refuse_une_ligne_a_colonnes_incompletes():
    octets = _zip_avec_csv("1577836800000,7195.24,7196.25,7178.64,7179.78,555.98")
    with pytest.raises(ValueError, match="12 colonnes"):
        bougies_du_zip(octets)


@pytest.mark.parametrize("noms", [(), ("a.csv", "b.csv")])
def test_bougies_du_zip_refuse_un_zip_sans_csv_unique(noms):
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w") as zf:
        for nom in noms:
            zf.writestr(nom, "1577836800000,1,1,1,1,1,1,1,1,1,1,1")
        if not noms:
            zf.writestr("lisez-moi.txt", "rien a voir")
    with pytest.raises(ValueError, match="CSV"):
        bougies_du_zip(tampon.getvalue())
