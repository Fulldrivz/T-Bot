#!/usr/bin/env python3
"""La marche a reculons : mois, manifeste, mesurabilite, trous, rapport.

Range a part de `etendre_magasin.py` comme `gardes_campagne` l'est de
`lancer_campagne` : ici la MECANIQUE de la marche (un mois a la fois, la
regle d'arret, la reprise, le rapport) ; la-bas le CLI, le reseau reel et le
cablage. La separation garde le script principal lisible sans traverser la
machinerie, et tient les deux fichiers sous les 400 lignes.

Aucun reseau ici : `telecharger` et le magasin sont injectes par l'appelant,
exactement comme `tbot.data.archives` est un module bibliotheque pur.
"""

import hashlib
import json
import os
import threading
from calendar import monthrange
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from scripts.telecharger_univers import _nom_paire
from tbot.data.archives import bougies_du_zip, url_mensuelle, verifier_checksum
from tbot.data.colonnes import charger
from tbot.data.klines import KlineStore

CONCURRENCE = 5
"""Symboles telecharges de front, PAR MOIS. Meme plafond et meme raisonnement
que `scripts.telecharger_univers.CONCURRENCE` (budget Binance tres au-dessus
du besoin, le goulot mesure est la latence reseau) : les archives sont
servies par un CDN distinct de l'API klines, mais la prudence contre un
bannissement est la meme."""

MINUTES_PAR_HEURE = 60.0
"""Bougies 1 minute : `bougies_vivantes / 60` rend des heures."""

TAILLE_MIN = 60
"""Seuil d'arret de la marche (spec SP10 §3) : sous ce compte de paires
mesurables, le mois arrete la marche. C'est la taille cible de l'univers de
recherche, pas un import de `scripts.telecharger_univers.TAILLE_UNIVERS` —
les deux valent 60 par le meme choix de conception, mais l'un gouverne un
telechargement EN DIRECT (univers actuel), l'autre une marche dans le PASSE ;
les coupler ferait deriver la marche si l'un des deux changeait un jour pour
une raison propre a son contexte."""

NOM_MANIFESTE = "klines_archives_manifest.json"

Mois = tuple[int, int]


def jours_du_mois(mois: Mois) -> int:
    return monthrange(mois[0], mois[1])[1]


def plancher_heures(mois: Mois, min_heures: float, min_jours: int) -> float:
    """La densite de SP1 (`min_heures`/`min_jours` h/jour), au prorata du mois."""
    return min_heures / min_jours * jours_du_mois(mois)


def premier_ms_utc(mois: Mois) -> int:
    return int(datetime(mois[0], mois[1], 1, tzinfo=UTC).timestamp() * 1000)


def mois_suivant(mois: Mois) -> Mois:
    annee, m = mois
    return (annee, m + 1) if m < 12 else (annee + 1, 1)


def mois_precedent(mois: Mois) -> Mois:
    annee, m = mois
    return (annee, m - 1) if m > 1 else (annee - 1, 12)


def formater_mois(mois: Mois) -> str:
    return f"{mois[0]:04d}-{mois[1]:02d}"


def dernier_mois_du_magasin(racine: Path, ancres: tuple[str, ...]) -> Mois:
    """Le mois calendaire UTC du DERNIER horodatage des ancres au magasin.

    C'est de la que la marche part, a reculons — jamais d'une constante gravee
    dans le code (ruling C15). Le premier run reel l'a montre : partir de
    2024-08 en fige, c'est ecrire 163 symboles-ILOTS qui n'ont QUE ce mois-la,
    dont le segment 2024-09 -> 2026-08 ne sera jamais rempli — un bassin de
    candidats non uniforme sur la fenetre de la campagne. Le bord du magasin,
    lui, avance a chaque rafraichissement SP1 : il faut le LIRE.

    Les colonnes (`tbot.data.colonnes.charger`) plutot que `KlineStore.lire` :
    materialiser 1,1 million de `Candle` par ancre pour n'en garder qu'un
    horodatage couterait 95 % du chargement pour rien (mesure de S2.2). Une
    ancre absente LEVE : sans bord il n'y a pas de fenetre, et aucun mois de
    repli ne serait plausible.
    """
    derniers = []
    for symbole in ancres:
        try:
            colonnes = charger(racine, _nom_paire(symbole))
        except FileNotFoundError as absente:
            raise ValueError(
                f"ancre {symbole} absente du magasin ({racine}) : le mois de depart de "
                "la marche se derive du bord du magasin, et une ancre manquante ne se "
                "remplace par aucun mois par defaut"
            ) from absente
        derniers.append(int(colonnes.open_time_ms.max()))
    borne = datetime.fromtimestamp(max(derniers) // 1000, UTC)
    return (borne.year, borne.month)


def charger_manifeste(chemin: Path) -> dict[tuple[str, str], dict]:
    """Le manifeste EST la verite de reprise : un couple present ne se
    retelecharge pas (spec §4). Absent du disque = marche jamais lancee ici."""
    if not chemin.exists():
        return {}
    brut = json.loads(chemin.read_text(encoding="utf-8"))
    return {(e["symbole"], e["mois"]): e for e in brut}


def _ecrire_manifeste(chemin: Path, manifeste: dict[tuple[str, str], dict]) -> None:
    """Ecriture ATOMIQUE et TRIEE du manifeste (ruling C19).

    Reecrit en entier apres CHAQUE couple reussi, et seule source de reprise :
    une ecriture en place interrompue (kill, veille du Mac, disque plein)
    laisserait un JSON tronque, et des heures de marche deja faite seraient
    perdues au rechargement. Le `.tmp` est un FRERE (meme systeme de fichiers,
    donc `os.replace` est atomique) : le fichier final passe d'un contenu
    complet au suivant, jamais par un etat intermediaire.

    Les entrees sortent triees par (symbole, mois) — `sort_keys` ne range que
    les cles DANS chaque entree, pas les entrees entre elles : deux marches
    equivalentes doivent rendre le meme fichier, octet pour octet.
    """
    entrees = sorted(manifeste.values(), key=lambda e: (e["symbole"], e["mois"]))
    temporaire = chemin.with_name(f"{chemin.name}.tmp")
    temporaire.write_text(json.dumps(entrees, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(temporaire, chemin)


@dataclass(frozen=True, slots=True)
class ResultatSymboleMois:
    symbole: str
    present: bool
    mesurable: bool
    divergentes: int | None = None
    """Bougies deja au magasin que CE telechargement change (ruling C20).
    `None` = couple repris du manifeste, donc non mesure par ce run — jamais
    zero, qui se lirait comme « verifie, aucun ecart »."""


def _est_mesurable(bougies_vivantes: int, plancher_h: float) -> bool:
    return (bougies_vivantes / MINUTES_PAR_HEURE) >= plancher_h


def _traiter_symbole_mois(
    symbole: str, mois: Mois, telecharger: Callable[[str], bytes | None], store: KlineStore,
    manifeste: dict, verrou: threading.Lock, chemin_manifeste: Path, plancher_h: float,
) -> ResultatSymboleMois:
    """Un couple (symbole, mois) : reprise si deja au manifeste, sinon
    telecharge-verifie-parse-ecrit-consigne. Fail-closed : un checksum faux
    LEVE avant tout ecrit (ni magasin, ni manifeste).

    Le MANIFESTE est la seule source d'idempotence (ruling C15) : un couple
    qui en est absent se retelecharge meme si le parquet porte deja le mois.
    Le magasin SP1 n'est ni special ni protege — `KlineStore.ecrire`
    dedoublonne par `open_time_ms`, donc la fusion d'un mois deja present est
    un no-op sur des donnees identiques (verifie : BTCUSDT 2024-10, archive et
    API, 44 640 bougies communes, 0 difference o/h/l/c/v)."""
    mois_str = formater_mois(mois)
    cle = (symbole, mois_str)
    with verrou:
        entree = manifeste.get(cle)
    if entree is not None:
        mesurable = _est_mesurable(entree["bougies_vivantes"], plancher_h)
        return ResultatSymboleMois(symbole, True, mesurable)

    url_zip, url_checksum = url_mensuelle(symbole, mois[0], mois[1])
    zip_octets = telecharger(url_zip)
    if zip_octets is None:
        return ResultatSymboleMois(symbole, False, False)
    checksum_octets = telecharger(url_checksum)
    if checksum_octets is None:
        raise ValueError(
            f"zip present mais checksum absent (404) pour {symbole} {mois_str} — "
            "jamais d'ecriture sur des octets dont l'origine n'est pas prouvee"
        )
    nom_attendu = f"{symbole}-1m-{mois[0]:04d}-{mois[1]:02d}.zip"
    verifier_checksum(zip_octets, checksum_octets.decode("utf-8"), nom_attendu)
    bougies = bougies_du_zip(zip_octets)
    bougies_vivantes = sum(1 for c in bougies if c.volume > 0)
    paire = _nom_paire(symbole)
    divergentes = store.divergences(paire, bougies)
    if bougies:
        store.ecrire(paire, bougies)
    nouvelle_entree = {
        "symbole": symbole, "mois": mois_str,
        "sha256": hashlib.sha256(zip_octets).hexdigest(),
        "bougies": len(bougies), "bougies_vivantes": bougies_vivantes,
        "bougies_divergentes": divergentes,
    }
    with verrou:
        manifeste[cle] = nouvelle_entree
        _ecrire_manifeste(chemin_manifeste, manifeste)
    return ResultatSymboleMois(
        symbole, True, _est_mesurable(bougies_vivantes, plancher_h), divergentes
    )


def _traiter_mois(
    symboles: list[str], mois: Mois, telecharger, store: KlineStore,
    manifeste: dict, chemin_manifeste: Path, plancher_h: float,
    max_workers: int = CONCURRENCE,
) -> dict[str, ResultatSymboleMois]:
    """Un mois, tous les symboles, CONCURRENCE bornee (motif SP1).

    Un Ctrl-C annule les taches non demarrees au lieu de vider la file : les
    couples deja consignes avant l'interruption restent acquis (reprise)."""
    verrou = threading.Lock()
    resultats: dict[str, ResultatSymboleMois] = {}
    executeur = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="archives")
    try:
        futures = {
            executeur.submit(
                _traiter_symbole_mois, symbole, mois, telecharger, store,
                manifeste, verrou, chemin_manifeste, plancher_h,
            ): symbole
            for symbole in symboles
        }
        for future, symbole in futures.items():
            resultats[symbole] = future.result()
    except BaseException:
        executeur.shutdown(wait=False, cancel_futures=True)
        raise
    executeur.shutdown(wait=True)
    return resultats


def trous_d_archives(presence: dict[str, dict[str, bool]]) -> list[tuple[str, str]]:
    """Un symbole absent (404) d'un mois SANDWICHE entre deux mois presents
    (l'un plus recent, l'un plus ancien, tous deux DANS la marche) est un
    trou de l'archive. Un symbole simplement pas-encore-liste ou delisté aux
    bords de la fenetre marchee n'en est pas un — voir spec SP10 §4 : le
    secours API (T6) comble les trous, pas les extremites d'anciennete."""
    trous: list[tuple[str, str]] = []
    for symbole in sorted(presence):
        par_mois = presence[symbole]
        mois_tries = sorted(par_mois)
        for i, mois in enumerate(mois_tries):
            if par_mois[mois]:
                continue
            avant = any(par_mois[m] for m in mois_tries[:i])
            apres = any(par_mois[m] for m in mois_tries[i + 1 :])
            if avant and apres:
                trous.append((symbole, mois))
    return trous


@dataclass(frozen=True, slots=True)
class ResultatMarche:
    """L'issue d'une marche : soit un arret MECANIQUE (la regle a tranche,
    `debut_ms` est derive), soit une simple limite de test/chronometrage
    (`--limite-mois`) qui n'engage AUCUNE borne — ce n'est jamais un geste
    du controleur, seulement un filet pour les tests et le chronometrage."""

    jusqua: Mois
    mois_arret: Mois | None
    motif: str
    debut_ms: int | None
    comptes: dict[str, int]
    mois_couverts: list[Mois]
    trous: list[tuple[str, str]]
    n_symboles: int
    arret_mecanique: bool
    divergences: list[tuple[str, str, int]]
    """(symbole, mois, compte) des couples dont l'archive a change au moins une
    bougie deja stockee — comptes par CE run seulement (ruling C20)."""


def _motif_arret(mois_str: str, n_mesurables: int, ancres_absentes: list[str], seuil: int) -> str:
    if ancres_absentes:
        return f"ancre non mesurable au mois {mois_str} : {', '.join(ancres_absentes)}"
    return f"{n_mesurables} < {seuil} paires mesurables au mois {mois_str}"


def marche_a_reculons(
    *, symboles: list[str], jusqua: Mois, telecharger: Callable[[str], bytes | None],
    store: KlineStore, chemin_manifeste: Path, limite_mois: int | None = None,
    min_heures: float, min_jours: int, ancres: tuple[str, ...], taille_min: int = TAILLE_MIN,
) -> ResultatMarche:
    """Le calcul de la borne EST le telechargement (spec §3) : chaque mois est
    telecharge, compte, puis juge ; le premier mois qui echoue arrete tout,
    et personne d'autre que la regle ne choisit ou elle s'arrete."""
    manifeste = charger_manifeste(chemin_manifeste)
    presence: dict[str, dict[str, bool]] = {s: {} for s in symboles}
    comptes: dict[str, int] = {}
    mois_couverts: list[Mois] = []
    divergences: list[tuple[str, str, int]] = []
    mois = jusqua
    while limite_mois is None or len(mois_couverts) < limite_mois:
        plancher_h = plancher_heures(mois, min_heures, min_jours)
        resultats = _traiter_mois(
            symboles, mois, telecharger, store, manifeste, chemin_manifeste, plancher_h
        )
        mois_str = formater_mois(mois)
        for symbole, r in resultats.items():
            presence[symbole][mois_str] = r.present
            if r.divergentes:
                divergences.append((symbole, mois_str, r.divergentes))
        mesurables = {s for s, r in resultats.items() if r.mesurable}
        comptes[mois_str] = len(mesurables)
        mois_couverts.append(mois)
        ancres_absentes = [a for a in ancres if a not in mesurables]
        if ancres_absentes or len(mesurables) < taille_min:
            motif = _motif_arret(mois_str, len(mesurables), ancres_absentes, taille_min)
            if len(mois_couverts) == 1:
                # Ruling C18 : un arret mecanique EXIGE qu'au moins un mois ait
                # FRANCHI la regle. Le mois de depart etant lu du magasin (C15), il
                # peut tomber sur un mois dont l'archive n'est pas encore publiee
                # (Binance publie le mois M au debut de M+1) : tout serait 404, zero
                # mesurable, et la regle poserait une borne dans le FUTUR en sortant
                # 0. Ici on LEVE : pas de borne, pas de rapport, pas de succes.
                raise ValueError(
                    f"la marche echoue des son PREMIER mois ({mois_str}) : {motif} — "
                    "aucun mois franchi, donc aucune borne : archive non publiee "
                    "(Binance publie le mois M au debut de M+1) ou magasin en avance "
                    "sur les archives. Relancer avec un --jusqua explicite sur un mois "
                    "publie ; ne jamais consigner de borne issue de ce run."
                )
            return ResultatMarche(
                jusqua, mois, motif, premier_ms_utc(mois_suivant(mois)), comptes,
                mois_couverts, trous_d_archives(presence), len(symboles), True,
                divergences,
            )
        mois = mois_precedent(mois)
    return ResultatMarche(
        jusqua, None, "limite de mois atteinte (test/chronometrage, non mecanique)", None,
        comptes, mois_couverts, trous_d_archives(presence), len(symboles), False,
        divergences,
    )
