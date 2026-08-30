"""Integrite des series : une serie trouee n'est jamais reparee, elle est coupee.

Le legacy avait 11 jours calendaires sur 42, avec des trous de 5, 5 et 21 jours,
et son plus long segment continu faisait 5.06 h. Ses labels traversaient les
blackouts, produisant des `label_120s` allant de -2192% a +2271%.
"""

from dataclasses import dataclass
from datetime import UTC, datetime

from tbot.core.types import Candle
from tbot.data.klines import INTERVALLE_MS


class UnusableData(Exception):
    """Le dataset ne permet pas de produire un chiffre de performance."""


@dataclass(frozen=True)
class Segment:
    """Plage continue de bougies, sans trou superieur a la tolerance.

    La continuite est validee A LA CONSTRUCTION, pas par convention d'appel :
    un Segment fabrique a la main ne peut pas contenir de blackout. C'est la
    seule garantie qui empeche de rejouer une position tenue sans cotation.
    """

    pair: str
    bougies: tuple[Candle, ...]
    max_trou_intervalles: int = 2

    def __post_init__(self) -> None:
        object.__setattr__(self, "bougies", tuple(self.bougies))
        if not self.bougies:
            raise ValueError(f"segment vide pour {self.pair!r}")
        seuil = (self.max_trou_intervalles + 1) * INTERVALLE_MS
        precedente = self.bougies[0]
        for suivante in self.bougies[1:]:
            ecart = suivante.open_time_ms - precedente.open_time_ms
            if ecart <= 0:
                raise ValueError(
                    f"{self.pair}: bougies non triees ou dupliquees a "
                    f"{suivante.open_time_ms} (ecart {ecart} ms)"
                )
            if ecart > seuil:
                raise ValueError(
                    f"{self.pair}: trou de {ecart / 60000:.1f} min a "
                    f"{precedente.open_time_ms} — un segment est continu par construction"
                )
            precedente = suivante

    @property
    def id(self) -> str:
        """Identifiant deterministe d'un segment, pour tracer les decisions."""
        return f"{self.pair}@{self.bougies[0].open_time_ms}"

    @property
    def duree_minutes(self) -> float:
        """EMPAN temporel : ecart entre la premiere et la derniere bougie.

        Ne dit RIEN de la quantite de donnees observees : 1000 bougies espacees
        de 3 minutes (trous toleres) ont un empan de 50 h pour 16,7 h de donnees.
        Pour une quantite de donnees, voir minutes_observees.
        """
        if len(self.bougies) < 2:
            return 0.0
        span = self.bougies[-1].open_time_ms - self.bougies[0].open_time_ms
        return span / 60_000.0


def segmenter(
    pair: str,
    bougies: list[Candle],
    max_trou_intervalles: int = 2,
    min_longueur: int = 30,
) -> list[Segment]:
    """Decoupe une serie en segments continus. Aucune interpolation, jamais."""
    if not bougies:
        return []
    ordonnees = sorted(bougies, key=lambda c: c.open_time_ms)
    seuil_ms = (max_trou_intervalles + 1) * INTERVALLE_MS

    def _clore(accumule: list[Candle]) -> None:
        if len(accumule) >= min_longueur:
            # La tolerance est propagee : un segment coupe a 5 intervalles serait
            # refuse par le defaut de 2 du contrat Segment.
            segments.append(
                Segment(pair=pair, bougies=accumule, max_trou_intervalles=max_trou_intervalles)
            )

    segments: list[Segment] = []
    courant: list[Candle] = [ordonnees[0]]
    for precedente, suivante in zip(ordonnees, ordonnees[1:], strict=False):
        ecart = suivante.open_time_ms - precedente.open_time_ms
        if ecart == 0:
            # Doublon exact d'horodatage : compte et bloquant dans DataQualityReport,
            # jamais empile dans un Segment, dont le contrat exige la stricte croissance.
            continue
        if ecart > seuil_ms:
            _clore(courant)
            courant = []
        courant.append(suivante)
    _clore(courant)
    return segments


@dataclass(frozen=True)
class DataQualityReport:
    """Emis a chaque run. Hors plage => refus de produire un chiffre."""

    pair: str
    n_bougies: int
    n_segments: int
    heures_continues: float
    jours_distincts: int
    n_doublons: int
    plus_long_segment_minutes: float

    def raise_if_unusable(self, min_heures: float = 100.0, min_jours: int = 30) -> None:
        problemes = []
        if self.heures_continues < min_heures:
            problemes.append(
                f"{self.heures_continues:.1f} heures continues < {min_heures} requises"
            )
        if self.jours_distincts < min_jours:
            problemes.append(f"{self.jours_distincts} jours distincts < {min_jours} requis")
        if self.n_doublons > 0:
            problemes.append(f"{self.n_doublons} doublons de temps non deduplique")
        if problemes:
            raise UnusableData(
                f"{self.pair}: dataset inexploitable — " + " ; ".join(problemes)
            )


def analyser(pair: str, bougies: list[Candle], segments: list[Segment]) -> DataQualityReport:
    temps = [c.open_time_ms for c in bougies]
    jours = {
        datetime.fromtimestamp(t / 1000, tz=UTC).date() for t in temps
    }
    return DataQualityReport(
        pair=pair,
        n_bougies=len(bougies),
        n_segments=len(segments),
        heures_continues=sum(s.duree_minutes for s in segments) / 60.0,
        jours_distincts=len(jours),
        n_doublons=len(temps) - len(set(temps)),
        plus_long_segment_minutes=max((s.duree_minutes for s in segments), default=0.0),
    )
