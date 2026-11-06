"""Mesures bid/ask validees, sans supposer liquidite ou disponibilite du courtier."""

from collections.abc import Sequence
from dataclasses import dataclass
from math import isfinite
from numbers import Integral, Real

MINUTE_MS = 60_000


def _identite(instrument: str, source: str) -> None:
    for nom, valeur in (("instrument", instrument), ("source", source)):
        if not isinstance(valeur, str) or not valeur.strip() or valeur != valeur.strip():
            raise ValueError(f"{nom} doit etre un texte non vide, sans espaces aux extremites")


def _millisecondes(valeur: int) -> int:
    if isinstance(valeur, bool) or not isinstance(valeur, Integral) or valeur < 0:
        raise ValueError("horodatage attendu en millisecondes UTC entieres non negatives")
    return int(valeur)


def _prix(valeur: float) -> None:
    if isinstance(valeur, bool) or not isinstance(valeur, Real):
        raise ValueError("prix numerique attendu")
    try:
        valide = isfinite(valeur) and valeur > 0
    except OverflowError:
        valide = False
    if not valide:
        raise ValueError("prix strictement positif et fini attendu")


@dataclass(frozen=True, slots=True)
class OHLC:
    open: float
    high: float
    low: float
    close: float

    def __post_init__(self) -> None:
        for prix in (self.open, self.high, self.low, self.close):
            _prix(prix)
        if self.low > self.high or not (
            self.low <= self.open <= self.high and self.low <= self.close <= self.high
        ):
            raise ValueError("OHLC incoherent : open et close doivent etre entre low et high")


@dataclass(frozen=True, slots=True)
class Cotation:
    instrument: str
    source: str
    event_time_ms: int
    available_at_ms: int
    bid: float
    ask: float

    def __post_init__(self) -> None:
        _identite(self.instrument, self.source)
        evenement = _millisecondes(self.event_time_ms)
        disponible = _millisecondes(self.available_at_ms)
        _prix(self.bid)
        _prix(self.ask)
        if disponible < evenement:
            raise ValueError("disponibilite anterieure a la cotation")
        if self.bid > self.ask:
            raise ValueError("spread croise : bid superieur a ask")


@dataclass(frozen=True, slots=True)
class BougieMinuteBidAsk:
    instrument: str
    source: str
    open_time_ms: int
    available_at_ms: int
    bid: OHLC
    ask: OHLC

    def __post_init__(self) -> None:
        _identite(self.instrument, self.source)
        ouverture = _millisecondes(self.open_time_ms)
        disponible = _millisecondes(self.available_at_ms)
        if ouverture % MINUTE_MS:
            raise ValueError("ouverture non alignee sur la grille minute UTC")
        if disponible < ouverture + MINUTE_MS:
            raise ValueError("bougie incomplete a sa date de disponibilite")
        if not isinstance(self.bid, OHLC) or not isinstance(self.ask, OHLC):
            raise ValueError("bid et ask doivent etre des OHLC valides")
        if self.bid.open > self.ask.open or self.bid.close > self.ask.close:
            raise ValueError("spread croise a l'ouverture ou a la cloture")


type Mesure = Cotation | BougieMinuteBidAsk


def disponible_a(mesure: Mesure, decision_ms: int) -> bool:
    """Respecte la disponibilite fournie, sans inventer une latence historique."""
    decision = _millisecondes(decision_ms)
    if not isinstance(mesure, (Cotation, BougieMinuteBidAsk)):
        raise ValueError("mesure bid/ask attendue")
    return int(mesure.available_at_ms) <= decision


def valider_sequence(mesures: Sequence[Mesure]) -> None:
    """Refuse doublons/desordre sans trier ; les trous restent inchanges.

    Une sequence porte un type, un instrument et une source. Plusieurs quotes
    dans la meme milliseconde exigeraient un numero de sequence non modele ici.
    Cette validation n'etablit ni calendrier de cotation ni couverture suffisante.
    """
    if not mesures:
        raise ValueError("sequence vide")
    premiere = mesures[0]
    if not isinstance(premiere, (Cotation, BougieMinuteBidAsk)):
        raise ValueError("mesure bid/ask attendue")
    precedent = -1
    for mesure in mesures:
        if type(mesure) is not type(premiere):
            raise ValueError("types de mesures heterogenes")
        if (mesure.instrument, mesure.source) != (premiere.instrument, premiere.source):
            raise ValueError("instrument ou source heterogene")
        instant = int(
            mesure.event_time_ms if isinstance(mesure, Cotation) else mesure.open_time_ms
        )
        if instant <= precedent:
            raise ValueError("doublon ou desordre temporel")
        precedent = instant
