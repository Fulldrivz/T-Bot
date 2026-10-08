"""Quantite d'un ordre manuel ET la raison du plafond qui a prime — transparence pour l'ecran.

Miroir exact de `tbot.core.sizing.position_size` (risque, position, portefeuille), auquel
s'ajoutent le budget saisi FRAIS COMPRIS (CX-006) et le cash disponible frais compris. Tous
les plafonds sont des min() ; `position_size` reste l'autorite pour le minimum notionnel.
"""

from tbot.core.sizing import position_size
from tbot.poste.fills import FiltresSymbole
from tbot.poste.session import ConfigSession


def quantite_et_raison(
    config: ConfigSession,
    filtres: FiltresSymbole,
    equity: float,
    cash: float,
    notionnel_ouvert: float,
    prix: float,
    stop_px: float,
    budget: float | None,
) -> tuple[float, str]:
    """(qty, raison) ; raison ∈ {budget, plafond_risque, plafond_position, plafond_portefeuille,
    plafond_cash}. En cas d'egalite, le budget saisi est la raison la plus lisible."""
    frais = 1 + config.fee_bps / 10_000
    candidats = {
        "plafond_risque": equity * config.risk_pct / (prix - stop_px) * prix,
        "plafond_position": equity * config.max_position_pct,
        "plafond_portefeuille": equity * config.max_portfolio_pct - notionnel_ouvert,
        "plafond_cash": cash / frais,
    }
    if budget is not None:  # None = compte bot : aucun plafond saisi, la regle decide
        candidats["budget"] = budget / frais
    raison = min(candidats, key=lambda k: (candidats[k], k != "budget"))
    par_regle = position_size(
        equity,
        prix,
        stop_px,
        notionnel_ouvert,
        risk_pct=config.risk_pct,
        max_position_pct=config.max_position_pct,
        max_portfolio_pct=config.max_portfolio_pct,
        min_notional=filtres.min_notional,
    )
    qty = min(candidats.get("budget", cash) / prix, par_regle, candidats["plafond_cash"] / prix)
    return qty, raison
