"""Archives publiques Binance : enumeration du bucket, checksums, parsing.

Module bibliotheque PUR — aucun reseau ici, ni dans ses tests. L'appelant
reseau (SP10 tache 3) fournit les pages XML deja recuperees et les octets
deja telecharges ; ce module se contente de les comprendre, fail-closed :
toute donnee absente ou inattendue LEVE, jamais une conversion silencieuse
(doctrine du depot, cf. tbot/data/binance_client.py).
"""

import hashlib
import io
import re
import urllib.parse
import zipfile
from collections.abc import Iterable
from xml.etree import ElementTree

from tbot.core.types import Candle
from tbot.data.universe import STABLES, SUFFIXES_LEVIER

BASE_URL = "https://data.binance.vision"
"""Racine des archives publiques (spec SP10 §4)."""

NB_COLONNES_KLINE = 12
"""Meme schema que l'API /api/v3/klines (cf. binance_client.COLONNES_KLINE) :
open_time, o, h, l, c, volume, close_time, quote_volume, n_trades,
taker_buy_base, taker_buy_quote, ignore. Seules les colonnes 0-5 sont
retenues par le magasin (KlineStore.COLONNES)."""

_MOTIF_PREFIXE_SYMBOLE = re.compile(r"^data/spot/monthly/klines/([^/]+)/$")
"""STRUCTUREL, pas alphabetique (ruling C13) : exactement un segment non vide
sans slash apres 'klines/'. Un symbole non-ASCII (ex. le vrai prefixe spot
Binance 2025 '币安人生TRY') est un symbole legitime — c'est symboles_eligibles
qui juge par SUFFIXE, jamais ce garde qui juge par alphabet. Une regex
restreinte a [A-Z0-9] avait fait mourir l'enumeration reelle page 3/4."""

_BORNE_MS_MIN, _BORNE_MS_MAX = 10**12, 10**13
"""Horodatage epoch en millisecondes : 13 chiffres (an ~2001 a ~2286)."""
_BORNE_US_MIN, _BORNE_US_MAX = 10**15, 10**16
"""Horodatage epoch en microsecondes : 16 chiffres. Binance a bascule les
archives sur ce format en 2025, et la marche couvre desormais jusqu'au dernier
mois du magasin (ruling C15, soit 2026-08 au moment ou ceci s'ecrit) : ce
format EST celui du segment recent, il n'est plus hors contrat. La conversion
vers la milliseconde est faite PAR LIGNE et seulement si elle est EXACTE
(ruling C17) — verifie en reel sur BTCUSDT 2026-06 : 16 chiffres, aucune
en-tete, toutes les valeurs multiples de 1000, et apres division les 43 200
bougies sont identiques a celles que l'API SP1 avait deja mises au magasin."""

_MS_PAR_US = 1000
"""Facteur de conversion microsecondes -> millisecondes."""


def symboles_du_bucket(pages: Iterable[str]) -> list[str]:
    """Symboles presents dans des pages XML S3 deja recuperees par l'appelant.

    La pagination (NextMarker) est geree par l'appelant : cette fonction ne
    fait qu'assembler ce qu'on lui donne, jamais un second appel reseau.
    Seuls les <Prefix> imbriques dans un <CommonPrefixes> sont des symboles ;
    le <Prefix> de premier niveau (echo du parametre de requete S3) est
    ignore. Le namespace S3 (present en reel, absent des fixtures de test)
    est tolere via le joker ElementTree "{*}".
    """
    symboles: set[str] = set()
    for page in pages:
        racine = ElementTree.fromstring(page)
        for prefixe in racine.findall(".//{*}CommonPrefixes/{*}Prefix"):
            texte = prefixe.text or ""
            correspondance = _MOTIF_PREFIXE_SYMBOLE.fullmatch(texte)
            if not correspondance:
                raise ValueError(
                    f"prefixe de bucket inattendu (CommonPrefixes) : {texte!r} — "
                    "format attendu 'data/spot/monthly/klines/SYMBOLE/'"
                )
            symboles.add(correspondance.group(1))
    return sorted(symboles)


def symboles_eligibles(symboles: list[str]) -> list[str]:
    """Filtre SP1, verbatim : quote USDT, hors STABLES, hors suffixes a levier.

    Les constantes sont IMPORTEES de tbot.data.universe (jamais recopiees) :
    le filtre est par NOM, donc invariant dans le temps (spec SP10 §2) — il
    s'applique au passe sans aucune adaptation.
    """
    return sorted(
        s for s in symboles
        if s.endswith("USDT") and s not in STABLES and not s.endswith(SUFFIXES_LEVIER)
    )


def url_mensuelle(symbole: str, annee: int, mois: int) -> tuple[str, str]:
    """(url du zip, url du checksum) pour un symbole et un mois donnes.

    Le CHEMIN est percent-encode d'un bloc (`quote(..., safe="/")`) : des
    symboles reels ne sont pas ASCII (ex. 币安人生USDT, spot Binance 2025) et
    une URL non echappee serait invalide. Les slashes structurels restent
    litteraux ; `nom` (rendu par l'appelant pour verifier_checksum/le CSV
    interne du zip) reste lui NON encode — c'est le nom de fichier reel tel
    qu'il apparait dans le texte du CHECKSUM, jamais une URL."""
    nom = f"{symbole}-1m-{annee:04d}-{mois:02d}.zip"
    chemin = f"data/spot/monthly/klines/{symbole}/1m/{nom}"
    url_zip = f"{BASE_URL}/{urllib.parse.quote(chemin, safe='/')}"
    return url_zip, f"{url_zip}.CHECKSUM"


def verifier_checksum(zip_octets: bytes, checksum_texte: str, nom_attendu: str) -> None:
    """SHA-256 hex compare au premier champ ; nom de fichier au second.

    Un ecart sur l'un ou l'autre est une anomalie fail-closed : jamais
    d'ecriture sur des octets dont l'origine n'est pas prouvee.
    """
    champs = checksum_texte.split()
    if len(champs) < 2:
        raise ValueError(f"ligne de checksum illisible pour {nom_attendu!r} : {checksum_texte!r}")
    hash_attendu, nom_fichier = champs[0], champs[1]
    hash_reel = hashlib.sha256(zip_octets).hexdigest()
    if hash_reel != hash_attendu:
        raise ValueError(
            f"checksum invalide pour {nom_attendu!r} : "
            f"attendu {hash_attendu}, obtenu {hash_reel}"
        )
    if nom_fichier != nom_attendu:
        raise ValueError(
            f"nom de fichier inattendu dans la ligne de checksum : "
            f"{nom_fichier!r} != {nom_attendu!r}"
        )


def _horodatage_ms(brut: int, numero: int) -> int:
    """Normalise UN horodatage d'archive vers la milliseconde, par MAGNITUDE.

    Les archives Binance sont en millisecondes (13 chiffres) jusqu'en 2024 et
    en microsecondes (16 chiffres) a partir de 2025 : la magnitude de la valeur
    dit lequel des deux, ligne par ligne — jamais une heuristique de nom de
    fichier ni un reglage global, qui se tromperait au mois de bascule.

    La conversion microsecondes -> millisecondes n'a lieu que si elle est
    EXACTE (`% 1000 == 0`) : un reste non nul porterait une precision que le
    magasin ne sait pas representer, et l'arrondir en silence serait une
    substitution de donnee. Toute autre magnitude (secondes, nanosecondes)
    LEVE : deviner laquelle serait exactement cette meme substitution.
    """
    if _BORNE_MS_MIN <= brut < _BORNE_MS_MAX:
        return brut
    if _BORNE_US_MIN <= brut < _BORNE_US_MAX:
        if brut % _MS_PAR_US != 0:
            raise ValueError(
                f"ligne {numero} : horodatage en microsecondes non multiple de "
                f"{_MS_PAR_US} ({brut}) — la conversion vers la milliseconde perdrait "
                "de l'information, et le depot n'arrondit jamais en silence"
            )
        return brut // _MS_PAR_US
    raise ValueError(
        f"ligne {numero} : horodatage hors des formats d'archive connus ({brut}) — "
        f"attendu {_BORNE_MS_MIN} <= t < {_BORNE_MS_MAX} (millisecondes) ou "
        f"{_BORNE_US_MIN} <= t < {_BORNE_US_MAX} (microsecondes)"
    )


def _candle_depuis_ligne(colonnes: list[str], numero: int) -> Candle:
    """Une ligne CSV (12 colonnes) -> Candle sur les colonnes 0-5."""
    try:
        open_time = int(colonnes[0])
    except ValueError as exc:
        raise ValueError(
            f"ligne {numero} : premiere cellule non entiere ({colonnes[0]!r}) — "
            "entete ou format inattendu, jamais une conversion silencieuse"
        ) from exc
    open_time = _horodatage_ms(open_time, numero)
    return Candle(
        open_time_ms=open_time,
        open=float(colonnes[1]), high=float(colonnes[2]),
        low=float(colonnes[3]), close=float(colonnes[4]),
        volume=float(colonnes[5]),
    )


def bougies_du_zip(zip_octets: bytes) -> list[Candle]:
    """Parse le CSV unique d'une archive mensuelle Binance en `Candle`.

    Un seul CSV par zip, 12 colonnes sans entete ; seules les colonnes 0-5
    (open_time_ms, open, high, low, close, volume) alimentent le magasin.
    """
    with zipfile.ZipFile(io.BytesIO(zip_octets)) as zf:
        noms_csv = [n for n in zf.namelist() if n.endswith(".csv")]
        if len(noms_csv) != 1:
            raise ValueError(
                f"attendu un seul CSV par zip d'archive, trouve {len(noms_csv)} : {noms_csv}"
            )
        contenu = zf.read(noms_csv[0]).decode("utf-8")

    bougies = []
    for numero, ligne in enumerate(contenu.splitlines(), start=1):
        if not ligne:
            continue
        colonnes = ligne.split(",")
        if len(colonnes) != NB_COLONNES_KLINE:
            raise ValueError(
                f"ligne {numero} : attendu {NB_COLONNES_KLINE} colonnes, "
                f"recu {len(colonnes)} ({ligne!r})"
            )
        bougies.append(_candle_depuis_ligne(colonnes, numero))
    return bougies
