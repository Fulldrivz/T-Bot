"""Valorisation d'une session : marque au bid, equity fail-closed, vues de compte et de positions.

Une marque datee n'est jamais presentee comme fraiche ; sans marque, l'equity est None
(`MissingMark`), jamais un chiffre.
"""

from tbot.core.ledger import MissingMark, pnl_net
from tbot.poste.vues import vue_position


def statut_valorisation(pilote) -> str:
    if not pilote._positions:
        return "fresh"
    if pilote._marque is None:
        return "unavailable"
    age = pilote.horloge.utc_ms() - pilote._marque.t_recu_ms
    return "fresh" if age <= 2 * pilote.config.cadence_cotations_ms else "stale"


def equity(pilote) -> float | None:
    try:
        marks = {} if pilote._marque is None else {pilote.config.instrument: pilote._marque.bid}
        return pilote.ledger.equity(marks)
    except MissingMark:
        return None


def latent_position(pilote, p) -> float:
    """Le latent de CETTE position, frais d'entree ET de sortie compris (pnl_net, spread 0)."""
    return pnl_net(p.entry_px, pilote._marque.bid, p.qty, pilote.config.fee_bps, 0.0)


def latent_total(pilote) -> float:
    """Le latent du ledger sur la marque : Σ des latents par position (identite S6.2)."""
    if not pilote._positions:
        return 0.0
    return pilote.ledger.unrealized_pnl({pilote.config.instrument: pilote._marque.bid})


def suivre_equity(pilote) -> None:
    valeur = equity(pilote)
    if valeur is not None and valeur > pilote.etat.equity_max:
        pilote.etat.equity_max = valeur


def compte(pilote) -> dict:
    valeur = equity(pilote)
    latent = None if valeur is None else latent_total(pilote)
    drawdown = (
        None if valeur is None else (pilote.etat.equity_max - valeur) / pilote.etat.equity_max
    )
    return {
        "cash": pilote.ledger.cash(),
        "equity": valeur,
        "realized_pnl": pilote.ledger.closed_pnl(),
        "unrealized_pnl": latent,
        "drawdown_pct": drawdown,
        "valuation_status": statut_valorisation(pilote),
    }


def positions(pilote) -> list[dict]:
    statut, vues = statut_valorisation(pilote), []
    for decision_id, p in pilote._positions.items():
        latent = None if pilote._marque is None else latent_position(pilote, p)
        vues.append(
            vue_position(
                p,
                pilote._marque,
                statut,
                latent,
                decision_id in pilote._sorties,
                any(fin > p.entree_ms for _, fin in pilote.etat.segments_degrades),
            )
        )
    return vues
