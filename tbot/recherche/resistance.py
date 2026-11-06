"""Configurations et decisions experimentales; aucune inscription en campagne."""

from dataclasses import dataclass
from math import isfinite

from tbot.engine.barrieres import Barrieres

MINUTE = 60_000
HEURE = 60 * MINUTE
DEBUT_MS = 1593561600000
FIN_MS = 1767225600000  # 2026-01-01 UTC, exclu, avant toute reserve.


@dataclass(frozen=True)
class VarianteRecherche:
    nom: str
    sorties_atr: bool = True
    filtre_rsi: bool = False
    filtre_tendance: bool = False
    zone_retracement: tuple[float, float] | None = None


VARIANTES = (
    VarianteRecherche("fixe", sorties_atr=False),
    VarianteRecherche("atr"),
    VarianteRecherche("atr_rsi", filtre_rsi=True),
    VarianteRecherche("atr_tendance", filtre_tendance=True),
    VarianteRecherche("atr_fibonacci", zone_retracement=(0.382, 0.618)),
    VarianteRecherche("atr_retracement_temoin", zone_retracement=(0.250, 0.486)),
    VarianteRecherche("atr_rsi_tendance", filtre_rsi=True, filtre_tendance=True),
    VarianteRecherche(
        "atr_complet", filtre_rsi=True, filtre_tendance=True, zone_retracement=(0.382, 0.618)
    ),
)


@dataclass(frozen=True)
class Observation:
    pair: str
    decision_ms: int
    close: float
    resistance: float
    quote_heure: float
    minutes_vivantes: int
    cinq_dernieres_vivantes: bool
    atr_pct: float
    rsi: float
    tendance_btc: bool
    retracement: float

    def __post_init__(self):
        if not DEBUT_MS <= self.decision_ms < FIN_MS:
            raise ValueError("observation hors du perimetre exploratoire")
        if not isfinite(self.close) or self.close <= 0:
            raise ValueError("close absent ou invalide")
        if not isfinite(self.resistance) or not isfinite(self.quote_heure):
            raise ValueError("resistance ou volume absent")


def motif_refus(o: Observation, variante: VarianteRecherche) -> str | None:
    if o.minutes_vivantes < 57 or not o.cinq_dernieres_vivantes or o.quote_heure < 20_000:
        return "liquidite"
    if variante.sorties_atr and (not isfinite(o.atr_pct) or o.atr_pct <= 0):
        return "atr_absent"
    if variante.filtre_rsi and (not isfinite(o.rsi) or not 40 <= o.rsi <= 65):
        return "rsi"
    if variante.filtre_tendance and not o.tendance_btc:
        return "tendance"
    if variante.zone_retracement is not None:
        bas, haut = variante.zone_retracement
        if not isfinite(o.retracement) or not bas <= o.retracement <= haut:
            return "retracement"
    return None


def barrieres(o: Observation, variante: VarianteRecherche) -> Barrieres:
    if not variante.sorties_atr:
        return Barrieres(tp_pct=16.0, sl_pct=8.0)
    if not isfinite(o.atr_pct) or o.atr_pct <= 0:
        raise ValueError("ATR requis, aucun stop de repli")
    stop = min(8.0, max(1.0, 2 * o.atr_pct))
    return Barrieres(tp_pct=2 * stop, sl_pct=stop)
