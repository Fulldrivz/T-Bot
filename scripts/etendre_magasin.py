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
import time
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
    ResultatMarche,
    dernier_mois_du_magasin,
    formater_mois,
    marche_a_reculons,
)
from scripts.rapport_marche import NOM_RAPPORT, rendre_rapport  # noqa: E402
from scripts.telecharger_univers import MIN_HEURES, MIN_JOURS  # noqa: E402
from tbot.data.archives import symboles_du_bucket, symboles_eligibles  # noqa: E402
from tbot.data.binance_client import (  # noqa: E402
    BACKOFF_INITIAL_S,
    CODES_REJET_DEBIT,
    ERREURS_TRANSITOIRES,
    TENTATIVES_MAX,
    BinanceClient,
)
from tbot.data.klines import KlineStore  # noqa: E402
from tbot.data.universe import ANCRES  # noqa: E402

RACINE_DEFAUT = Path(__file__).resolve().parent.parent / "data" / "klines"

ATTENTE_MAX_S = 120.0
"""Plafond dur d'une attente entre deux tentatives. `Retry-After` vient du
SERVEUR : honore sans plafond, une valeur absurde (ou mal configuree en face)
endormirait un worker des heures au milieu d'une marche de 6-8 h. On attend au
plus deux minutes, puis on retente — et l'epuisement leve, fail-closed."""

PAGES_LISTING_MAX = 50
"""Plafond dur du nombre de pages S3 paginees. Le bucket reel en rend 4
(mesure, cf. task-3-report) : un ordre de grandeur au-dessus du besoin, et une
pagination qui n'en finirait pas est une panne, jamais un cas normal."""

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
    *, racine: Path, telecharger, lister_pages, jusqua: tuple[int, int] | None = None,
    limite_mois: int | None = None, min_heures: float = MIN_HEURES, min_jours: int = MIN_JOURS,
) -> ResultatMarche:
    """Enumere l'univers UNE FOIS (spec §3), puis marche mois par mois.

    `jusqua` omis = le DERNIER mois present au magasin (ruling C15) : la marche
    repasse alors sur tout ce que le magasin SP1 tient deja, ce qui est
    precisement le but — les symboles arrives par la marche (les ilots) doivent
    recevoir le meme segment recent que les paires d'origine, sans quoi le
    bassin de candidats ne serait pas uniforme sur la fenetre."""
    if jusqua is None:
        jusqua = dernier_mois_du_magasin(racine, ANCRES)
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


def _telecharger_reel(url: str, ouvreur=urllib.request.urlopen) -> bytes | None:
    """Un GET HTTPS, TLS verifie par `certifi`, avec retry BORNE — meme motif
    que `tbot.data.binance_client` (`TENTATIVES_MAX`, backoff double,
    erreurs transitoires REUTILISEES, jamais recopiees) : une coupure
    transitoire unique tuait une marche de 6-8 h (ruling C14, run reel
    #2, `TimeoutError` a 212 s / 235 couples). Ce n'est jamais un
    `except: pass` : chaque reprise est logguee (url, motif, tentative),
    et l'epuisement leve fail-closed en nommant l'url et le dernier motif.

    404 = absence licite du couple pour ce mois, jamais retentee. Un HTTP
    4xx hors 404/429/418 (ex. 403) leve immediatement : ce n'est pas une
    panne transitoire, la marteler n'y changerait rien. 429/418 et tout
    5xx sont traites comme transitoires ICI (contrairement au client SP1,
    qui ne reprend jamais un HTTPError) : ce sont des fichiers statiques
    servis par un CDN, pas l'API de trading live dont le ban s'aggrave.
    Le delai `Retry-After`, s'il est communique, prime sur le backoff —
    meme extraction que le client (`BinanceClient._retry_after`).

    `ouvreur` est injectable (defaut `urllib.request.urlopen`) : c'est le
    seul seam qui rend cette fonction testable sans reseau."""
    contexte = ssl.create_default_context(cafile=certifi.where())
    requete = urllib.request.Request(url, headers={"User-Agent": "tbot/0.1"})
    dernier_motif = ""
    for tentative in range(1, TENTATIVES_MAX + 1):
        try:
            with ouvreur(requete, context=contexte, timeout=30) as reponse:
                return reponse.read()
        except urllib.error.HTTPError as erreur:
            if erreur.code == 404:
                return None
            if erreur.code not in CODES_REJET_DEBIT and erreur.code < 500:
                raise
            dernier_motif = f"HTTP {erreur.code}"
            attente = BinanceClient._retry_after(erreur.headers)
        except ERREURS_TRANSITOIRES as erreur:
            dernier_motif = type(erreur).__name__
            attente = None
        if tentative == TENTATIVES_MAX:
            break  # plus rien ne reprend apres celle-ci : ne pas l'annoncer
        if attente is None:
            attente = BACKOFF_INITIAL_S * (2 ** (tentative - 1))
        attente = min(attente, ATTENTE_MAX_S)
        print(
            f"  reprise ({dernier_motif}) tentative {tentative}/{TENTATIVES_MAX}, "
            f"attente {attente:g} s : {url}"
        )
        time.sleep(attente)
    raise ValueError(f"echec apres {TENTATIVES_MAX} tentatives ({dernier_motif}) : {url}")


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
    """Pagine le bucket S3 (NextMarker) jusqu'a `IsTruncated=false`.

    Deux gardes contre une pagination sans fin, qui tournerait en silence avant
    meme que le premier octet de bougie ne soit telecharge : le marqueur doit
    croitre STRICTEMENT (un serveur qui rendrait deux fois le meme ferait
    relire la meme page indefiniment), et le nombre de pages est PLAFONNE."""
    marqueur = ""
    for _ in range(PAGES_LISTING_MAX):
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
        suivant = racine_xml.findtext("{*}NextMarker") or ""
        if not suivant:
            return
        if suivant <= marqueur:
            raise ValueError(
                f"marqueur de pagination qui n'avance pas ({suivant!r} <= {marqueur!r}) "
                f"sur {url} : le listing relirait la meme page sans fin"
            )
        marqueur = suivant
    raise ValueError(
        f"listing du bucket : plafond de {PAGES_LISTING_MAX} pages atteint sans fin de "
        "pagination (le bucket reel en rend 4) — c'est une panne, pas un cas normal"
    )


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Marche a reculons : etend le magasin de bougies vers le passe."
    )
    p.add_argument("--racine", type=Path, default=RACINE_DEFAUT)
    p.add_argument(
        "--jusqua", type=str, default=None,
        help="mois de depart AAAA-MM (tests, chronometrage). Par defaut : le DERNIER "
             "mois present au magasin, lu sur les ancres — jamais une constante.",
    )
    p.add_argument("--limite-mois", type=int, default=None)
    return p


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    resultat = executer_marche(
        racine=args.racine, jusqua=_parse_mois(args.jusqua) if args.jusqua else None,
        telecharger=_telecharger_reel, lister_pages=_lister_pages_reel,
        limite_mois=args.limite_mois,
    )
    print(f"Mois de depart : {formater_mois(resultat.jusqua)}")
    if resultat.arret_mecanique:
        print(f"Marche arretee au mois {formater_mois(resultat.mois_arret)} : {resultat.motif}")
        print(f"debut_ms de la campagne suivante : {resultat.debut_ms}")
    else:
        print(f"Marche interrompue (non mecanique) : {resultat.motif}")
    print(f"Rapport : {args.racine.parent / NOM_RAPPORT}")
    return 0 if resultat.arret_mecanique else 1


if __name__ == "__main__":
    sys.exit(main())
