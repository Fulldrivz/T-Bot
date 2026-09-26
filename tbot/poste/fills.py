"""Execution simulee, pilotee par les COTATIONS (spec §3-§4). Module pur : aucun etat.

I2 : une intention emise a t_i ne se remplit qu'a une cotation dont la requete est
PARTIE a t_requete >= t_i + delai, recente (age <= 2 x cadence). I5 : prix executables
explicites, glissement dans le sens defavorable. I6 : toute sortie au bid moins glissement.
"""

from dataclasses import dataclass
from math import floor, isfinite
from numbers import Integral, Real

from tbot.poste.cotation import CotationSpot

ORIGINES = frozenset({"manual", "strategy", "candidate"})


def _entier_non_negatif(nom: str, v: int, strict: bool = False) -> None:
    if isinstance(v, bool) or not isinstance(v, Integral) or v < 0 or (strict and v == 0):
        attendu = "strictement positif" if strict else "non negatif"
        raise ValueError(f"{nom} : entier {attendu} attendu, recu {v!r}")


def _reel(
    nom: str, v: float, minimum_exclu: float | None = None, minimum_inclus: float | None = None
) -> None:
    if isinstance(v, bool) or not isinstance(v, Real) or not isfinite(v):
        raise ValueError(f"{nom} : nombre fini attendu, recu {v!r}")
    if minimum_exclu is not None and v <= minimum_exclu:
        raise ValueError(f"{nom} doit etre > {minimum_exclu}, recu {v}")
    if minimum_inclus is not None and v < minimum_inclus:
        raise ValueError(f"{nom} doit etre >= {minimum_inclus}, recu {v}")


@dataclass(frozen=True, slots=True)
class ModeleFill:
    delai_ms: int
    ttl_ms: int
    glissement_bps: float
    cadence_cotations_ms: int

    def __post_init__(self) -> None:
        _entier_non_negatif("delai_ms", self.delai_ms)
        _entier_non_negatif("ttl_ms", self.ttl_ms, strict=True)
        _entier_non_negatif("cadence_cotations_ms", self.cadence_cotations_ms, strict=True)
        _reel("glissement_bps", self.glissement_bps, minimum_inclus=0.0)


@dataclass(frozen=True, slots=True)
class Intention:
    id: str
    origine: str
    pair: str
    tp_pct: float
    sl_pct: float
    horizon_ms: int
    t_intention_ms: int
    request_id: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.id, str) or not self.id.strip():
            raise ValueError("id d'intention vide")
        if self.origine not in ORIGINES:
            raise ValueError(f"origine inconnue {self.origine!r}")
        if not isinstance(self.pair, str) or not self.pair.strip():
            raise ValueError("pair vide")
        _reel("tp_pct", self.tp_pct, minimum_exclu=0.0)
        _reel("sl_pct", self.sl_pct, minimum_exclu=0.0)
        _entier_non_negatif("horizon_ms", self.horizon_ms, strict=True)
        _entier_non_negatif("t_intention_ms", self.t_intention_ms)


@dataclass(frozen=True, slots=True)
class FiltresSymbole:
    pas_qty: float
    min_notional: float

    def __post_init__(self) -> None:
        _reel("pas_qty", self.pas_qty, minimum_exclu=0.0)
        _reel("min_notional", self.min_notional, minimum_inclus=0.0)

    def arrondir(self, qty: float) -> float:
        _reel("qty", qty, minimum_inclus=0.0)
        return floor(qty / self.pas_qty + 1e-12) * self.pas_qty


def cotation_admissible(
    intention_ms: int, c: CotationSpot, m: ModeleFill, maintenant_ms: int
) -> bool:
    requete_apres = c.t_requete_ms >= intention_ms + m.delai_ms
    return requete_apres and maintenant_ms - c.t_recu_ms <= 2 * m.cadence_cotations_ms


def prix_entree(c: CotationSpot, m: ModeleFill) -> float:
    return c.ask * (1.0 + m.glissement_bps / 10_000.0)


def prix_sortie(c: CotationSpot, m: ModeleFill) -> float:
    return c.bid * (1.0 - m.glissement_bps / 10_000.0)


def perimee(i: Intention, m: ModeleFill, maintenant_ms: int) -> bool:
    return maintenant_ms >= i.t_intention_ms + m.ttl_ms


@dataclass(frozen=True, slots=True)
class Position:
    decision_id: str
    pair: str
    qty: float
    entry_px: float
    entree_ms: int
    tp_px: float
    sl_px: float
    horizon_fin_ms: int
    origine: str

    def __post_init__(self) -> None:
        _reel("qty", self.qty, minimum_exclu=0.0)
        _reel("entry_px", self.entry_px, minimum_exclu=0.0)
        _reel("tp_px", self.tp_px, minimum_exclu=0.0)
        _reel("sl_px", self.sl_px, minimum_exclu=0.0)
        if not self.sl_px < self.entry_px < self.tp_px:
            raise ValueError("barrieres incoherentes : sl < entree < tp attendu")
        _entier_non_negatif("entree_ms", self.entree_ms)
        _entier_non_negatif("horizon_fin_ms", self.horizon_fin_ms)
        if self.origine not in ORIGINES:
            raise ValueError(f"origine inconnue {self.origine!r}")


@dataclass(frozen=True, slots=True)
class Fill:
    intention_id: str
    cotation: CotationSpot
    prix: float
    qty: float
    t_fill_ms: int


@dataclass(frozen=True, slots=True)
class Refus:
    intention_id: str
    motif: str
    t_ms: int


@dataclass(frozen=True, slots=True)
class DemandeSortie:
    decision_id: str
    motif: str
    t_declench_ms: int


def tenter_fill_entree(
    i: Intention,
    c: CotationSpot | None,
    m: ModeleFill,
    maintenant_ms: int,
    qty: float,
    filtres: FiltresSymbole,
) -> Fill | Refus | None:
    """Fill | Refus | None (pas encore). L'ordre des refus est celui de la spec §4."""
    if perimee(i, m, maintenant_ms):
        return Refus(i.id, "perimee", maintenant_ms)
    if c is None or c.pair != i.pair:
        return None
    if not cotation_admissible(i.t_intention_ms, c, m, maintenant_ms):
        return None
    prix = prix_entree(c, m)
    quantite = filtres.arrondir(qty)
    if quantite <= 0.0:
        return Refus(i.id, "taille_nulle", maintenant_ms)
    if quantite * prix < filtres.min_notional:
        return Refus(i.id, "notionnel_minimum", maintenant_ms)
    if quantite > c.ask_qty:
        return Refus(i.id, "liquidite_meilleur_niveau", maintenant_ms)
    return Fill(i.id, c, prix, quantite, maintenant_ms)


def motif_sortie(p: Position, c: CotationSpot, maintenant_ms: int) -> str | None:
    """Sur UNE cotation, stop et take-profit sont exclusifs : sl < tp et un seul bid."""
    if c.pair != p.pair:
        raise ValueError(f"cotation {c.pair!r} etrangere a la position {p.pair!r}")
    if c.bid <= p.sl_px:
        return "stop_loss"
    if c.bid >= p.tp_px:
        return "take_profit"
    if maintenant_ms >= p.horizon_fin_ms:
        return "horizon"
    return None


def tenter_fill_sortie(
    d: DemandeSortie, p: Position, c: CotationSpot | None, m: ModeleFill, maintenant_ms: int
) -> Fill | None:
    """Toute sortie = ordre au marche simule au bid glisse (I6) ; None tant que rien n'est
    admissible. Une sortie insuffisamment liquide reste demandee : jamais supprimee (I7)."""
    if c is None or c.pair != p.pair:
        return None
    if not cotation_admissible(d.t_declench_ms, c, m, maintenant_ms) or p.qty > c.bid_qty:
        return None
    return Fill(d.decision_id, c, prix_sortie(c, m), p.qty, maintenant_ms)
