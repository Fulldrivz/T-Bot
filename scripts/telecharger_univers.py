#!/usr/bin/env python3
"""Telecharge 24 mois de bougies 1 minute et produit le rapport de qualite."""

import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tbot.core.types import Candle  # noqa: E402
from tbot.data.binance_client import BinanceClient, RateLimited  # noqa: E402
from tbot.data.integrity import (  # noqa: E402
    DataQualityReport,
    UnusableData,
    analyser,
    segmenter,
)
from tbot.data.klines import INTERVALLE_MS, KlineStore  # noqa: E402
from tbot.data.universe import selectionner_univers_avec_historique  # noqa: E402

MOIS = 24
TAILLE_UNIVERS = 60
LOT_ECRITURE = 50_000
"""Nombre de bougies accumulees avant une ecriture Parquet.

`KlineStore.ecrire` relit et reecrit tout le fichier de la paire a chaque appel.
Appele une fois par page de 1000 bougies, le cout cumule serait quadratique :
~500 M de lignes reecrites par paire sur 24 mois. En vidant par lots de 50 000,
on tombe a ~20 reecritures par paire, pour ~10 Mo de tampon memoire.
"""
MIN_JOURS = 540
"""~18 mois, seuil de la spec §5.6 : en dessous, une paire n'a pas assez
d'historique pour un walk-forward de 24 mois."""
MIN_HEURES = 8000.0
"""~11 mois de couverture continue. Marge large : les klines Binance sont
continues, donc une paire de 18 mois en fournit environ 13 000."""
CONCURRENCE = 5
"""Nombre de paires telechargees de front. Calcul du poids consomme :

  budget Binance          6000 unites de poids / minute / IP
  cout d'une requete      2 unites (/api/v3/klines, limit=1000)
  plafond theorique       3000 requetes / minute

  debit mesure par thread ~1 requete / seconde (644 s pour ~650 requetes,
                          puis 0.95 s/requete sur 2 paires x 7 jours), soit
                          ~0.83 s de latence reseau + pause_s = 0.12 s
  a 5 threads             ~315 requetes / minute = ~630 unites / minute
  part du budget          ~10 % — il reste ~90 % de marge

Gain mesure a 2 threads : 20.99 s -> 10.73 s sur 2 paires x 7 jours (x1.96,
soit une acceleration quasi lineaire, ce qui confirme que le goulot est bien
la latence en serie et non le budget de poids).

On reste deux ordres de grandeur sous le plafond volontairement : le
depassement se paie par un bannissement d'IP (418 puis 429) de plusieurs
minutes a plusieurs jours, qui couterait bien plus que le facteur 5 gagne.
La marge absorbe aussi les requetes hors telechargement (exchangeInfo,
pre-filtre d'anciennete) et le poids d'un endpoint qui changerait de tarif.
"""
RACINE = Path(__file__).resolve().parent.parent / "data" / "klines"

ENTETE_RAPPORT = (
    "# Rapport de qualite des donnees\n",
    "| Paire | Bougies | Segments | Heures de donnees | Couverture | Jours "
    "| Plus long segment (min) |",
    "|---|---|---|---|---|---|---|",
)


def _nom_paire(symbole: str) -> str:
    """BTCUSDT -> BTC/USDT."""
    return symbole[:-4] + "/USDT"


def _curseur_de_reprise(store: KlineStore, pair: str, debut_ms: int) -> int:
    """Spec S5.2 : reprise sur interruption.

    Sans elle, une coupure apres 45 paires — plusieurs heures — refait tout
    depuis le debut, soit ~63 000 requetes deja payees une fois.
    """
    try:
        deja = store.lire(pair)
    except FileNotFoundError:
        return debut_ms
    if not deja:
        return debut_ms
    reprise = deja[-1].open_time_ms + INTERVALLE_MS
    horodate = datetime.fromtimestamp(reprise / 1000, tz=UTC)
    print(f"  {pair}: reprise a {horodate:%Y-%m-%d %H:%M} UTC ({len(deja)} bougies stockees)")
    return reprise


def _verifier_page(pair: str, bougies: list[Candle], curseur: int) -> None:
    """Le tri croissant des klines est documente par l'API, jamais garanti par elle.

    Une page desordonnee ferait soit reculer le curseur — boucle infinie — soit
    sauter en avant, et le trou serait alors silencieux dans le livrable.
    Trois lignes de verification contre cinq heures de telechargement.
    """
    if bougies[0].open_time_ms < curseur:
        raise ValueError(
            f"{pair}: page anterieure au curseur — premiere bougie "
            f"{bougies[0].open_time_ms} < curseur {curseur}"
        )
    precedente = bougies[0]
    for suivante in bougies[1:]:
        if suivante.open_time_ms <= precedente.open_time_ms:
            raise ValueError(
                f"{pair}: page non strictement croissante — {precedente.open_time_ms} "
                f"suivi de {suivante.open_time_ms}"
            )
        precedente = suivante


def telecharger_paire(client: BinanceClient, store: KlineStore, symbole: str, debut_ms: int):
    pair = _nom_paire(symbole)
    curseur, total = _curseur_de_reprise(store, pair, debut_ms), 0
    tampon: list = []
    maintenant_ms = int(datetime.now(tz=UTC).timestamp() * 1000)
    while curseur < maintenant_ms:
        bougies = client.get_klines(symbole, "1m", curseur, limit=1000)
        if not bougies:
            break
        _verifier_page(pair, bougies, curseur)
        tampon.extend(bougies)
        total += len(bougies)
        curseur = bougies[-1].open_time_ms + INTERVALLE_MS
        if len(tampon) >= LOT_ECRITURE:
            store.ecrire(pair, tampon)
            tampon = []
            # Une ligne par vidage, pas par page : sous concurrence, un
            # affichage a chaque page entrelacerait les paires illisiblement.
            print(f"  {pair}: {total} bougies")
    if tampon:
        store.ecrire(pair, tampon)
    print(f"  {pair}: {total} bougies")
    return pair


@dataclass(frozen=True)
class ResultatPaire:
    """Issue d'une paire. Exactement un de `ligne` / `echec` est renseigne.

    `technique` separe les deux natures d'echec. Une exclusion legitime
    (historique insuffisant) est normale et attendue ; une panne technique
    (reseau, integrite, parsing) est anormale et doit rendre le run non nul.
    Les confondre ferait passer une coupure reseau sur 60 paires pour un
    succes assorti d'un rapport vide.
    """

    symbole: str
    pair: str
    ligne: str | None
    echec: str | None
    technique: bool = False


def _ligne_rapport(r: DataQualityReport) -> str:
    return (
        f"| {r.pair} | {r.n_bougies} | {r.n_segments} | {r.heures_continues:.0f} "
        f"| {r.couverture:.3f} | {r.jours_distincts} "
        f"| {r.plus_long_segment_minutes:.0f} |"
    )


def _traiter_symbole(
    client, store: KlineStore, symbole: str, debut_ms: int, min_heures: float, min_jours: int
) -> ResultatPaire:
    """Corps d'un worker : telechargement puis analyse d'UNE paire.

    Thread-safety verifiee, pas supposee : `KlineStore.ecrire` relit, fusionne
    et reecrit le fichier de la paire, il n'est donc PAS thread-safe. Ici chaque
    thread traite un symbole distinct et `KlineStore._chemin` derive le nom du
    fichier du SEUL argument `pair` — deux threads ne touchent jamais le meme
    fichier, et le store ne porte aucun etat mutable partage (juste `racine`).
    C'est cette disjonction des chemins, et elle seule, qui rend l'appel sur.
    """
    pair = telecharger_paire(client, store, symbole, debut_ms)
    bougies = store.lire(pair)
    segments = segmenter(pair, bougies)
    rapport = analyser(pair, bougies, segments)
    try:
        rapport.raise_if_unusable(min_heures=min_heures, min_jours=min_jours)
    except UnusableData as insuffisant:
        # Exclusion, pas abandon : une paire trop recente n'a pas assez
        # d'historique pour un walk-forward, les autres restent valides.
        return ResultatPaire(symbole, pair, None, str(insuffisant))
    return ResultatPaire(symbole, pair, _ligne_rapport(rapport), None)


class Sentinelle:
    """Memorise le premier rejet de debit et condamne les taches suivantes.

    Sans elle, le pool continue de depiler la file pendant que le thread
    principal remonte l'exception : des requetes partent APRES le 429 —
    mesure : 2 au lieu de 1 sur un univers de 60 paires a un seul thread.
    C'est exactement ce que le garde-fou doit empecher, puisque chaque
    requete emise pendant un rejet fait escalader Binance vers un ban.
    """

    def __init__(self):
        self._verrou = threading.Lock()
        self._rejet: RateLimited | None = None

    def verifier(self) -> None:
        """Leve si le run est deja condamne, avant toute requete reseau."""
        with self._verrou:
            rejet = self._rejet
        if rejet is not None:
            raise rejet

    def signaler(self, rejet: RateLimited) -> None:
        with self._verrou:
            if self._rejet is None:
                self._rejet = rejet


class ClientsParThread:
    """Fabrique paresseuse : un BinanceClient par thread, jamais partage.

    Le client porte `rejets`, un dict mutable incremente a chaque rejet de
    parsing. Partager l'instance entre threads corromprait ce comptage — la
    seule trace qu'un flux a ete mal parse — par des lectures-ecritures
    concurrentes sur les memes cles.
    """

    def __init__(self, fabrique):
        self._fabrique = fabrique
        self._local = threading.local()

    def client(self):
        client = getattr(self._local, "client", None)
        if client is None:
            client = self._fabrique()
            self._local.client = client
        return client


def _recolter(symbole: str, future) -> ResultatPaire:
    """Une panne de paire devient un ECHEC TECHNIQUE, jamais une exclusion.

    `RateLimited` n'est deliberement pas rattrapee : continuer a emettre
    pendant un rejet de debit fait escalader Binance du 429 vers un
    bannissement. `BaseException` (KeyboardInterrupt, SystemExit) ne l'est
    pas davantage — une interruption arrete le run, elle ne devient pas une
    ligne de rapport.
    """
    try:
        return future.result()
    except RateLimited:
        raise
    except Exception as erreur:
        return ResultatPaire(
            symbole,
            _nom_paire(symbole),
            None,
            f"{type(erreur).__name__}: {erreur}",
            technique=True,
        )


def telecharger_univers(
    univers: list[str],
    store: KlineStore,
    debut_ms: int,
    fabrique_client=BinanceClient,
    max_workers: int = CONCURRENCE,
    min_heures: float = MIN_HEURES,
    min_jours: int = MIN_JOURS,
    sur_resultat=None,
) -> list[ResultatPaire]:
    """Telecharge l'univers en parallele AU NIVEAU DES PAIRES.

    Les pages d'une meme paire restent sequentielles : leur curseur se deduit
    de la page precedente. Le goulot mesure est la latence reseau (~1 s par
    requete), pas le budget de poids — voir CONCURRENCE.

    Les resultats sont recoltes par le thread principal dans l'ordre de
    soumission, et non par `as_completed` : le rapport et la liste des ecartees
    sont ainsi identiques a ceux de la version sequentielle, et restent
    mono-thread — aucun verrou a tenir, aucune ecriture concurrente.
    """
    clients = ClientsParThread(fabrique_client)
    sentinelle = Sentinelle()

    def travail(symbole: str) -> ResultatPaire:
        sentinelle.verifier()
        try:
            return _traiter_symbole(
                clients.client(), store, symbole, debut_ms, min_heures, min_jours
            )
        except RateLimited as rejet:
            sentinelle.signaler(rejet)
            raise

    resultats: list[ResultatPaire] = []
    executeur = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="klines")
    try:
        futures = [executeur.submit(travail, symbole) for symbole in univers]
        for symbole, future in zip(univers, futures, strict=True):
            resultats.append(_recolter(symbole, future))
            if sur_resultat is not None:
                sur_resultat(resultats)
    except BaseException:
        # Le gestionnaire de contexte appellerait `shutdown(wait=True)`, qui
        # vide la file entiere avant de propager : sur un run de 3 h, un Ctrl-C
        # a la 10e minute ne rendrait la main qu'a la fin.
        executeur.shutdown(wait=False, cancel_futures=True)
        raise
    executeur.shutdown(wait=True)
    return resultats


def _section(titre: str, entrees: list[str]) -> list[str]:
    if not entrees:
        return []
    return ["", f"## {titre} ({len(entrees)})", ""] + entrees


def rendre_rapport(resultats: list[ResultatPaire]) -> str:
    """Deux sections distinctes : une exclusion normale ne se lit pas comme une panne."""
    lignes = list(ENTETE_RAPPORT)
    ecartees = [
        f"- {r.pair} : {r.echec}" for r in resultats if r.ligne is None and not r.technique
    ]
    pannes = [f"- {r.pair} : {r.echec}" for r in resultats if r.technique]
    lignes += [r.ligne for r in resultats if r.ligne is not None]
    corps = (
        lignes
        + _section("Paires ecartees", ecartees)
        + _section("Echecs techniques", pannes)
    )
    return "\n".join(corps) + "\n"


def _univers_prefiltre(client: BinanceClient) -> list[str]:
    """Selection filtree sur l'anciennete AVANT tout telechargement.

    Le seuil est pose a MIN_JOURS, pas a debut_ms : c'est MIN_JOURS que
    `raise_if_unusable` exigera a l'arrivee. Tester a debut_ms (24 mois)
    ecarterait des paires de 20 mois pourtant exploitables.

    Sans ce pre-filtre, une paire trop recente coutait ~1000 requetes — de
    l'ordre de 17 minutes — avant d'etre jetee sur son nombre de jours.
    """
    seuil_ms = int((datetime.now(tz=UTC) - timedelta(days=MIN_JOURS)).timestamp() * 1000)
    return selectionner_univers_avec_historique(client, seuil_ms, taille=TAILLE_UNIVERS)


def main() -> int:
    store = KlineStore(RACINE)
    univers = _univers_prefiltre(BinanceClient())
    debut_ms = int((datetime.now(tz=UTC) - timedelta(days=MOIS * 30)).timestamp() * 1000)
    print(f"Univers: {len(univers)} paires, {MOIS} mois, {CONCURRENCE} en parallele\n")
    rapport = RACINE.parent / "rapport_qualite.md"

    def sur_resultat(resultats: list[ResultatPaire]) -> None:
        # Ecriture incrementale depuis le thread principal : des heures de
        # telechargement ne doivent pas etre perdues si une paire echoue.
        dernier = resultats[-1]
        if dernier.echec is not None:
            print(f"  {dernier.pair}: ECARTEE — {dernier.echec}")
        rapport.write_text(rendre_rapport(resultats))

    resultats = telecharger_univers(univers, store, debut_ms, sur_resultat=sur_resultat)
    rapport.write_text(rendre_rapport(resultats))
    retenues = sum(1 for r in resultats if r.ligne is not None)
    pannes = sum(1 for r in resultats if r.technique)
    print(
        f"\nRapport ecrit: {rapport} — {retenues} paires retenues, "
        f"{len(resultats) - retenues - pannes} ecartees, {pannes} echecs techniques"
    )
    # Code non nul des que l'univers demande n'est pas integralement livre :
    # un rapport partiel ne doit jamais se lire comme un succes.
    return 1 if pannes or retenues < len(univers) else 0


if __name__ == "__main__":
    sys.exit(main())
