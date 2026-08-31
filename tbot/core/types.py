"""Types fondamentaux de T-Bot.

Principe P1 de la spec : une donnee absente n'est pas additionnable.
Le legacy substituait 0.0, 0.5 ou une exclusion selon le module — trois
conventions incompatibles pour la meme donnee manquante.
"""

from dataclasses import dataclass


class MissingData(Exception):
    """Levee quand du code tente de lire une valeur absente."""


@dataclass(frozen=True)
class Reading:
    """Une mesure qui peut etre absente, et qui refuse de se faire oublier.

    Aucune methode arithmetique n'est definie : toute tentative d'additionner
    ou multiplier une Reading leve TypeError. Pour obtenir le nombre, il faut
    appeler .require() explicitement, ce qui leve MissingData si la valeur
    manque.
    """

    value: float | None
    source: str
    age_ms: float | None = None

    @property
    def is_present(self) -> bool:
        return self.value is not None

    def require(self) -> float:
        if self.value is None:
            raise MissingData(
                f"lecture absente (source={self.source!r}) — "
                "fail-closed : aucune valeur de repli n'est autorisee"
            )
        return self.value

    def __float__(self) -> float:
        return self.require()


@dataclass(frozen=True, slots=True)
class Candle:
    """Une bougie OHLCV. Immuable, validee a la construction."""

    open_time_ms: int
    open: float
    high: float
    low: float
    close: float
    volume: float

    def __post_init__(self) -> None:
        for nom in ("open", "high", "low", "close"):
            valeur = getattr(self, nom)
            if valeur <= 0:
                raise ValueError(
                    f"bougie a {self.open_time_ms}: {nom}={valeur} — un prix de marche est "
                    "strictement positif. pnl_net applique deja cette regle ; les deux "
                    "contrats doivent coincider."
                )
        if self.high < self.low:
            raise ValueError(
                f"bougie incoherente a {self.open_time_ms}: high={self.high} < low={self.low}"
            )
        if self.volume < 0:
            raise ValueError(f"volume negatif a {self.open_time_ms}: {self.volume}")
