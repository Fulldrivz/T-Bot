"""Deux temps : monotone (delais, TTL) et UTC (audit). Decalage mesure, jamais suppose.

L'horloge monotone ne survit pas a un redemarrage : ce qui doit etre repris (TTL d'une
intention, delai avant fill) se juge aussi en UTC (spec §2).
"""

import time
from collections.abc import Callable
from dataclasses import dataclass
from numbers import Integral
from typing import Protocol

SEUIL_DECALAGE_MS = 5_000
"""Au-dela, I2 devient indecidable : les fills sont suspendus (spec §10)."""


class Horloge(Protocol):
    def utc_ms(self) -> int: ...

    def mono_ns(self) -> int: ...


class HorlogeSysteme:
    def utc_ms(self) -> int:
        return time.time_ns() // 1_000_000

    def mono_ns(self) -> int:
        return time.monotonic_ns()


class HorlogeSimulee:
    def __init__(self, utc_ms: int, mono_ns: int = 0) -> None:
        self._utc_ms, self._mono_ns = int(utc_ms), int(mono_ns)

    def utc_ms(self) -> int:
        return self._utc_ms

    def mono_ns(self) -> int:
        return self._mono_ns

    def avancer(self, ms: int) -> None:
        if isinstance(ms, bool) or not isinstance(ms, Integral) or ms < 0:
            raise ValueError(f"avancer : entier de millisecondes non negatif attendu, recu {ms!r}")
        self._utc_ms += int(ms)
        self._mono_ns += int(ms) * 1_000_000


@dataclass(frozen=True, slots=True)
class Decalage:
    offset_ms: int
    aller_retour_ms: int
    mesure_a_ms: int


def mesurer_decalage(horloge: Horloge, lire_temps_serveur: Callable[[], int]) -> Decalage:
    """offset = serveur - milieu de l'aller-retour local (estimation symetrique classique)."""
    depart_utc, depart_mono = horloge.utc_ms(), horloge.mono_ns()
    serveur = lire_temps_serveur()
    if isinstance(serveur, bool) or not isinstance(serveur, Integral) or serveur < 0:
        raise ValueError(f"temps serveur invalide : {serveur!r}")
    aller_retour = (horloge.mono_ns() - depart_mono) // 1_000_000
    milieu = depart_utc + aller_retour // 2
    return Decalage(int(serveur) - milieu, int(aller_retour), horloge.utc_ms())


def decalage_admissible(d: Decalage) -> bool:
    return abs(d.offset_ms) <= SEUIL_DECALAGE_MS
