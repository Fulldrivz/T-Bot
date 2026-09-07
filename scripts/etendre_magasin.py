#!/usr/bin/env python3
"""La marche a reculons : etend le magasin de bougies vers le passe.

Telecharge les archives publiques Binance mois par mois, en remontant le
temps depuis `--jusqua`, jusqu'a ce que la regle mecanique de la spec SP10 §3
arrete la marche d'elle-meme (moins de 60 paires mesurables, ou une ancre
BTC/ETH sous la densite). C'est la garantie anti-cherry-picking du protocole :
le telechargement EST le calcul de la borne, personne ne choisit ou il
s'arrete.

Le reseau reel (ce module) n'est jamais exerce par les tests : ceux-ci
injectent `telecharger`/`lister_pages`, comme `scripts.marche_archives` (la
mecanique testee) l'exige de son appelant.
"""

import argparse
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterable
from pathlib import Path
from xml.etree import ElementTree

import certifi

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.marche_archives import (  # noqa: E402
    NOM_MANIFESTE,
    NOM_RAPPORT,
    ResultatMarche,
    formater_mois,
    marche_a_reculons,
    rendre_rapport,
)
from scripts.telecharger_univers import MIN_HEURES, MIN_JOURS  # noqa: E402
from tbot.data.archives import symboles_du_bucket, symboles_eligibles  # noqa: E402
from tbot.data.klines import KlineStore  # noqa: E402
from tbot.data.universe import ANCRES  # noqa: E402

RACINE_DEFAUT = Path(__file__).resolve().parent.parent / "data" / "klines"
JUSQUA_DEFAUT = "2024-08"
"""Le mois immediatement anterieur au bord actuel du magasin (2024-09,
spec §3) : c'est de la que la marche part, a reculons."""

URL_LISTING_S3 = "https://s3-ap-northeast-1.amazonaws.com/data.binance.vision"
"""L'endpoint REST S3 du LISTING (verifie par curl, cf. task-3-report.md
section VAGUE T6) — distinct de `tbot.data.archives.BASE_URL`
(https://data.binance.vision) qui sert les ZIPS/CHECKSUMS. La racine du
site rend la page HTML du site vitrine sur `?delimiter=...&prefix=...`
(ParseError XML garanti, jamais un ListBucketResult) ; c'est CET hote S3
qui rend le XML S3 reel avec NextMarker/IsTruncated. Deux hotes, deux
usages — ne jamais les confondre ni les fusionner."""


def _parse_mois(texte: str) -> tuple[int, int]:
    annee_str, mois_str = texte.split("-")
    annee, mois = int(annee_str), int(mois_str)
    if not (1 <= mois <= 12):
        raise ValueError(f"mois hors bornes dans {texte!r} : {mois}")
    return annee, mois


def executer_marche(
    *, racine: Path, jusqua: tuple[int, int], telecharger, lister_pages,
    limite_mois: int | None = None, min_heures: float = MIN_HEURES, min_jours: int = MIN_JOURS,
) -> ResultatMarche:
    """Enumere l'univers UNE FOIS (spec §3), puis marche mois par mois."""
    store = KlineStore(racine)
    chemin_manifeste = racine.parent / NOM_MANIFESTE
    chemin_rapport = racine.parent / NOM_RAPPORT
    symboles = symboles_eligibles(symboles_du_bucket(lister_pages()))
    resultat = marche_a_reculons(
        symboles=symboles, jusqua=jusqua, telecharger=telecharger, store=store,
        chemin_manifeste=chemin_manifeste, limite_mois=limite_mois,
        min_heures=min_heures, min_jours=min_jours, ancres=ANCRES,
    )
    chemin_rapport.write_text(rendre_rapport(resultat, symboles))
    return resultat


def _telecharger_reel(url: str) -> bytes | None:
    """Un GET HTTPS, TLS verifie par `certifi` (motif tbot.data.binance_client
    — jamais desactive). 404 = absence licite du couple pour ce mois."""
    contexte = ssl.create_default_context(cafile=certifi.where())
    requete = urllib.request.Request(url, headers={"User-Agent": "tbot/0.1"})
    try:
        with urllib.request.urlopen(requete, context=contexte, timeout=30) as reponse:
            return reponse.read()
    except urllib.error.HTTPError as erreur:
        if erreur.code == 404:
            return None
        raise


def _parser_liste_bucket(texte: str, url: str) -> ElementTree.Element:
    """Fail-closed : jamais un `ParseError` brut jusqu'a l'appelant.

    Un `ParseError` (« mismatched tag », page HTML du site vitrine servie
    par erreur sur le mauvais hote) devient une `ValueError` qui NOMME
    l'URL et les 80 premiers octets recus — de quoi diagnostiquer sans
    retelecharger. Une page qui PARSE mais n'est pas un `ListBucketResult`
    (reponse d'erreur S3, autre contenu) leve de la meme facon."""
    try:
        racine = ElementTree.fromstring(texte)
    except ElementTree.ParseError as erreur:
        raise ValueError(
            f"page de bucket illisible en XML ({url}) : {erreur} — "
            f"80 premiers octets recus : {texte[:80]!r}"
        ) from erreur
    if not racine.tag.endswith("ListBucketResult"):
        raise ValueError(
            f"page de bucket inattendue, pas un ListBucketResult ({url}), "
            f"racine={racine.tag!r} — 80 premiers octets recus : {texte[:80]!r}"
        )
    return racine


def _lister_pages_reel() -> Iterable[str]:
    """Pagine le bucket S3 (NextMarker) jusqu'a `IsTruncated=false`."""
    marqueur = ""
    while True:
        params = {"prefix": "data/spot/monthly/klines/", "delimiter": "/"}
        if marqueur:
            params["marker"] = marqueur
        url = f"{URL_LISTING_S3}?{urllib.parse.urlencode(params)}"
        page = _telecharger_reel(url)
        if page is None:
            raise ValueError(f"page de bucket introuvable (404) : {url}")
        texte = page.decode("utf-8")
        racine_xml = _parser_liste_bucket(texte, url)
        yield texte
        if racine_xml.findtext("{*}IsTruncated") != "true":
            return
        marqueur = racine_xml.findtext("{*}NextMarker") or ""
        if not marqueur:
            return


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Marche a reculons : etend le magasin de bougies vers le passe."
    )
    p.add_argument("--racine", type=Path, default=RACINE_DEFAUT)
    p.add_argument("--jusqua", type=str, default=JUSQUA_DEFAUT)
    p.add_argument("--limite-mois", type=int, default=None)
    return p


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    resultat = executer_marche(
        racine=args.racine, jusqua=_parse_mois(args.jusqua),
        telecharger=_telecharger_reel, lister_pages=_lister_pages_reel,
        limite_mois=args.limite_mois,
    )
    if resultat.arret_mecanique:
        print(f"Marche arretee au mois {formater_mois(resultat.mois_arret)} : {resultat.motif}")
        print(f"debut_ms de la campagne suivante : {resultat.debut_ms}")
    else:
        print(f"Marche interrompue (non mecanique) : {resultat.motif}")
    print(f"Rapport : {args.racine.parent / NOM_RAPPORT}")
    return 0 if resultat.arret_mecanique else 1


if __name__ == "__main__":
    sys.exit(main())
