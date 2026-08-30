"""Rejeu event-driven d'un segment continu.

Etat reinitialise au debut de chaque segment, position fermee de force a la fin.
C'est ce qui empeche de fabriquer un trade traversant un blackout.
"""

from dataclasses import dataclass

from tbot.core.ledger import Ledger
from tbot.core.sizing import position_size
from tbot.data.integrity import Segment
from tbot.engine.clock import BoundedView
from tbot.engine.journal import ACTION_ENTREE, ACTION_REJET, Journal


@dataclass(frozen=True)
class Intent:
    """Intention d'entree emise par une strategie."""

    pair: str
    stop_px: float
    raison: str


def _ouvrir(ctx: dict, vue: BoundedView, intent: Intent) -> bool:
    """Tente d'ouvrir une position. Renvoie True si ouverte."""
    prix = vue.now.close
    qty = position_size(
        equity=ctx["ledger"].cash(),
        entry_px=prix,
        stop_px=intent.stop_px,
        open_notional=0.0,
    )
    decision_id = f"{intent.pair}-{vue.now.open_time_ms}"
    if qty <= 0.0:
        ctx["journal"].enregistrer(
            decision_id, intent.pair, vue.now.open_time_ms, ACTION_REJET,
            "taille nulle : notional sous le minimum ou plafond atteint",
            {"prix": prix, "stop": intent.stop_px},
        )
        return False
    ctx["ledger"].record_entry(
        decision_id, intent.pair, qty, prix, ctx["spread_bps"], vue.now.open_time_ms
    )
    ctx["journal"].enregistrer(
        decision_id, intent.pair, vue.now.open_time_ms, ACTION_ENTREE, intent.raison,
        {"qty": qty, "prix": prix},
    )
    ctx["ouverte"] = {"decision_id": decision_id, "barre_entree": len(vue) - 1}
    return True


def _fermer(ctx: dict, vue: BoundedView, raison: str) -> None:
    ctx["ledger"].record_exit(
        ctx["ouverte"]["decision_id"], vue.now.close, ctx["spread_bps"],
        vue.now.open_time_ms, raison,
    )
    ctx["ouverte"] = None
    ctx["fermes"] += 1


def replay(
    segment: Segment,
    strategie,
    ledger: Ledger,
    journal: Journal,
    spread_bps: float = 5.0,
    max_hold_bars: int = 720,
) -> int:
    """Rejoue un segment. Renvoie le nombre de trades fermes."""
    strategie.reset()
    ctx = {
        "ledger": ledger, "journal": journal, "spread_bps": spread_bps,
        "ouverte": None, "fermes": 0,
    }
    # BoundedView convertit sa serie en tuple a la construction ; convertir ici
    # une seule fois evite de recopier toute la serie a chaque barre (O(n^2)).
    bougies = tuple(segment.bougies)
    for i in range(len(bougies)):
        vue = BoundedView(bougies, i)
        if ctx["ouverte"] is not None:
            age = i - ctx["ouverte"]["barre_entree"]
            if age >= max_hold_bars:
                _fermer(ctx, vue, "time_stop")
                continue
        intent = strategie.on_bar(vue)
        if intent is not None and ctx["ouverte"] is None:
            _ouvrir(ctx, vue, intent)

    if ctx["ouverte"] is not None:
        _fermer(ctx, BoundedView(bougies, len(bougies) - 1), "fin_de_segment")
    return ctx["fermes"]
