"""Les regles PURES de la strategie du proprietaire sur le K40 (demande du 2026-10-08).

« Le RSI a 30 pour acheter, a 70 pour vendre ; stop suiveur ; 5 lots par position ; premiere
position stop suiveur a -25 avec un pas de 8 ; un nouveau RSI a 30 n'ouvre une position que si la
premiere est en gain d'au moins 5 euros ; uniquement sur le K40. »

Lecture retenue (BRAINSTORM CC-20261008-030), chaque choix etant un PARAMETRE et non du code :
- long seulement ; entree quand le RSI de Wilder PASSE a 30 ou dessous sur une bougie close
  (pas a chaque bougie ou il y reste) ; sortie de TOUTES les positions quand le RSI >= 70 ;
- stop suiveur a la francaise (IG, ProRealTime) : distance `stop_initial_points` derriere le
  meilleur bid depuis l'entree, deplace par pas de `pas_suiveur_points`, jamais redescendu ;
- renforcement : seulement si la PREMIERE position a un gain latent (au bid) >= `gain_min_ajout`
  euros, et jamais plus de `max_positions` positions.
Aucun flux, aucun compte, aucun etat mutable : le moteur appelant decide quand et a quel prix
executer (cotation demandee apres la decision, comme partout dans le poste).
"""

import math
from dataclasses import dataclass, replace
from numbers import Integral, Real

from tbot.core.types import Candle

MINUTE_MS = 60_000


def _fini(nom: str, v, minimum_exclu: float | None = None, minimum_inclus: float | None = None):
    if isinstance(v, bool) or not isinstance(v, Real) or not math.isfinite(v):
        raise ValueError(f"{nom} : nombre fini attendu, recu {v!r}")
    if minimum_exclu is not None and v <= minimum_exclu:
        raise ValueError(f"{nom} doit etre > {minimum_exclu}, recu {v}")
    if minimum_inclus is not None and v < minimum_inclus:
        raise ValueError(f"{nom} doit etre >= {minimum_inclus}, recu {v}")


def _entier(nom: str, v, minimum: int) -> None:
    if isinstance(v, bool) or not isinstance(v, Integral) or v < minimum:
        raise ValueError(f"{nom} : entier >= {minimum} attendu, recu {v!r}")


@dataclass(frozen=True, slots=True)
class ParametresRsiSuiveur:
    valeur_point_par_lot: float  # euros par point et par lot : propre au contrat, jamais devine
    lots: float = 5
    periode_rsi: int = 14
    minutes_par_bougie: int = 5  # HYPOTHESE a confirmer par le proprietaire
    seuil_achat: float = 30.0
    seuil_vente: float = 70.0
    stop_initial_points: float = 25.0
    pas_suiveur_points: float = 8.0
    gain_min_ajout: float = 5.0  # euros, au bid
    max_positions: int = 2  # HYPOTHESE a confirmer par le proprietaire

    def __post_init__(self) -> None:
        _fini("valeur_point_par_lot", self.valeur_point_par_lot, minimum_exclu=0.0)
        _fini("lots", self.lots, minimum_exclu=0.0)
        _fini("stop_initial_points", self.stop_initial_points, minimum_exclu=0.0)
        _fini("pas_suiveur_points", self.pas_suiveur_points, minimum_exclu=0.0)
        _fini("gain_min_ajout", self.gain_min_ajout, minimum_inclus=0.0)
        _fini("seuil_achat", self.seuil_achat)
        _fini("seuil_vente", self.seuil_vente)
        if not 0.0 < self.seuil_achat < self.seuil_vente < 100.0:
            raise ValueError("0 < seuil_achat < seuil_vente < 100 attendu")
        _entier("periode_rsi", self.periode_rsi, 2)
        _entier("minutes_par_bougie", self.minutes_par_bougie, 1)
        _entier("max_positions", self.max_positions, 1)


@dataclass(frozen=True, slots=True)
class PositionSuivie:
    id: str
    entree: float
    entree_ms: int
    lots: float
    meilleur: float
    stop: float

    def __post_init__(self) -> None:
        """Une position incoherente ne se construit pas (revue de securite du 2026-10-08) :
        meme construite a la main, elle porte un stop strictement sous son meilleur prix."""
        if not isinstance(self.id, str) or not self.id.strip():
            raise ValueError("id de position vide")
        _fini("entree", self.entree, minimum_exclu=0.0)
        _entier("entree_ms", self.entree_ms, 0)
        _fini("lots", self.lots, minimum_exclu=0.0)
        _fini("meilleur", self.meilleur, minimum_inclus=self.entree)
        _fini("stop", self.stop)
        if not self.stop < self.meilleur:
            raise ValueError(f"stop {self.stop} doit rester sous le meilleur prix {self.meilleur}")


def rsi_wilder(closes: list[float], periode: int) -> list[float | None]:
    """RSI de Wilder (moyennes amorcees par la moyenne simple, puis lissage 1/periode).
    None tant que `periode` variations n'existent pas ; 50 sur une serie plate."""
    _entier("periode", periode, 1)
    for c in closes:
        _fini("close", c, minimum_exclu=0.0)
    sortie: list[float | None] = [None] * len(closes)
    if len(closes) <= periode:
        return sortie
    variations = [b - a for a, b in zip(closes, closes[1:], strict=False)]
    gain = sum(max(v, 0.0) for v in variations[:periode]) / periode
    perte = sum(max(-v, 0.0) for v in variations[:periode]) / periode
    sortie[periode] = _rsi(gain, perte)
    for i in range(periode, len(variations)):
        v = variations[i]
        gain = (gain * (periode - 1) + max(v, 0.0)) / periode
        perte = (perte * (periode - 1) + max(-v, 0.0)) / periode
        sortie[i + 1] = _rsi(gain, perte)
    return sortie


def _rsi(gain: float, perte: float) -> float:
    if gain + perte == 0.0:
        return 50.0
    if perte == 0.0:
        return 100.0
    return 100.0 - 100.0 / (1.0 + gain / perte)


def agreger(bougies: list[Candle], minutes: int) -> list[Candle]:
    """Bougies de `minutes` minutes, COMPLETES seulement (toutes leurs minutes presentes) : une
    minute absente rend la bougie absente — jamais une bougie fabriquee sur un trou."""
    _entier("minutes", minutes, 1)
    largeur = minutes * MINUTE_MS
    groupes: dict[int, list[Candle]] = {}
    precedent = None
    for b in bougies:
        if b.open_time_ms % MINUTE_MS:
            raise ValueError(f"bougie hors de la grille minute UTC a {b.open_time_ms}")
        if precedent is not None and b.open_time_ms <= precedent:
            raise ValueError(f"bougies hors ordre ou dupliquees a {b.open_time_ms}")
        precedent = b.open_time_ms
        groupes.setdefault(b.open_time_ms // largeur, []).append(b)
    sortie = []
    for cle in sorted(groupes):
        g = groupes[cle]
        if len(g) != minutes:
            continue
        sortie.append(
            Candle(
                cle * largeur,
                g[0].open,
                max(x.high for x in g),
                min(x.low for x in g),
                g[-1].close,
                sum(x.volume for x in g),
            )
        )
    return sortie


def ouvrir(id_: str, entree: float, entree_ms: int, p: ParametresRsiSuiveur) -> PositionSuivie:
    _fini("entree", entree, minimum_exclu=0.0)
    return PositionSuivie(
        id_, entree, int(entree_ms), p.lots, entree, entree - p.stop_initial_points
    )


def suivre(pos: PositionSuivie, bid: float, p: ParametresRsiSuiveur) -> PositionSuivie:
    """Le stop suit le meilleur bid par pas entiers, et ne redescend jamais."""
    _fini("bid", bid, minimum_exclu=0.0)
    meilleur = max(pos.meilleur, bid)
    pas = math.floor((meilleur - pos.entree) / p.pas_suiveur_points) if meilleur > pos.entree else 0
    candidat = pos.entree - p.stop_initial_points + pas * p.pas_suiveur_points
    return replace(pos, meilleur=meilleur, stop=max(pos.stop, candidat))


def gain_latent(pos: PositionSuivie, bid: float, p: ParametresRsiSuiveur) -> float:
    """Gain latent en euros au bid (ce qu'une cloture rendrait maintenant, hors commission)."""
    _fini("bid", bid, minimum_exclu=0.0)
    return (bid - pos.entree) * pos.lots * p.valeur_point_par_lot


def _rsi_valide(nom: str, v: float | None) -> None:
    """None = indisponible (explicite) ; sinon un RSI fini dans [0, 100], ou ca LEVE : un NaN
    ne doit jamais se transformer en « pas de signal » ni en « pas de sortie »."""
    if v is not None:
        _fini(nom, v, minimum_inclus=0.0)
        if v > 100.0:
            raise ValueError(f"{nom} hors de [0, 100] : {v}")


def decision_bougie(
    positions: list[PositionSuivie],
    rsi_prec: float | None,
    rsi: float | None,
    bid: float,
    p: ParametresRsiSuiveur,
) -> tuple[str | None, str]:
    """(action, motif) a la cloture d'une bougie ; action ∈ {ouvrir, fermer_tout, None}. Le motif
    est TOUJOURS rendu : une abstention s'explique comme une entree.

    Le renforcement juge la PLUS ANCIENNE position (entree_ms, puis id), jamais le premier
    element de la liste recue : l'ordre d'appel ne change pas la regle."""
    _fini("bid", bid, minimum_exclu=0.0)
    _rsi_valide("rsi_prec", rsi_prec)
    _rsi_valide("rsi", rsi)
    if rsi_prec is None or rsi is None:
        return None, "rsi_indisponible"
    if positions and rsi >= p.seuil_vente:
        return "fermer_tout", "rsi_vente"
    if not rsi_prec > p.seuil_achat >= rsi:
        return None, "pas_de_passage_sous_le_seuil"
    if not positions:
        return "ouvrir", "rsi_achat"
    if len(positions) >= p.max_positions:
        return None, "maximum_de_positions"
    premiere = min(positions, key=lambda x: (x.entree_ms, x.id))
    if gain_latent(premiere, bid, p) < p.gain_min_ajout:
        return None, "premiere_position_pas_assez_gagnante"
    return "ouvrir", "rsi_achat_renforcement"
