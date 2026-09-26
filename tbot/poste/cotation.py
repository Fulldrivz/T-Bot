"""Cotation bid/ask RECUE : deux horodatages locaux, un horodatage de marche optionnel.

`t_marche_ms` est absent quand la source ne le fournit pas (bookTicker REST) ; il n'est
JAMAIS fabrique depuis `t_recu_ms`. La visibilite se juge par `t_recu_ms` (I1) ; le fill
exige une requete PARTIE apres l'intention (I2), d'ou `t_requete_ms`.
"""

from dataclasses import dataclass
from math import isfinite
from numbers import Integral, Real

SOURCES = frozenset({"binance_public", "synthetic", "rejeu"})


def _prix(nom: str, valeur: float) -> None:
    invalide = isinstance(valeur, bool) or not isinstance(valeur, Real)
    if invalide or not isfinite(valeur) or valeur <= 0:
        raise ValueError(f"{nom} : nombre fini strictement positif attendu, recu {valeur!r}")


def _horodatage(nom: str, valeur: int) -> None:
    if isinstance(valeur, bool) or not isinstance(valeur, Integral) or valeur < 0:
        raise ValueError(f"{nom} : horodatage entier non negatif attendu, recu {valeur!r}")


@dataclass(frozen=True, slots=True)
class CotationSpot:
    pair: str
    bid: float
    bid_qty: float
    ask: float
    ask_qty: float
    t_requete_ms: int
    t_recu_ms: int
    t_mono_ns: int
    source: str
    t_marche_ms: int | None = None

    def __post_init__(self) -> None:
        pair_valide = isinstance(self.pair, str) and self.pair.strip() == self.pair != ""
        if not pair_valide:
            raise ValueError(f"pair : texte non vide sans espaces attendu, recu {self.pair!r}")
        if self.source not in SOURCES:
            raise ValueError(f"source inconnue {self.source!r}, attendu {sorted(SOURCES)}")
        for nom in ("bid", "bid_qty", "ask", "ask_qty"):
            _prix(nom, getattr(self, nom))
        if self.bid > self.ask:
            raise ValueError(f"spread croise : bid {self.bid} > ask {self.ask}")
        for nom in ("t_requete_ms", "t_recu_ms", "t_mono_ns"):
            _horodatage(nom, getattr(self, nom))
        if self.t_marche_ms is not None:
            _horodatage("t_marche_ms", self.t_marche_ms)
        if self.t_recu_ms < self.t_requete_ms:
            raise ValueError("reception anterieure a la requete")
