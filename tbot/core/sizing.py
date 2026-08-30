"""Le seul endroit du systeme qui calcule une taille de position.

Le legacy avait 27 modules definissant size_multiplier(), dont 18 chaines
multiplicativement sur qty, et un garde-fou ecrit `max(quote_to_deploy,
cash * sweep_pct)` — un plafond qui ecrasait VERS LE HAUT.
"""

MIN_NOTIONAL_BINANCE = 5.0
"""MIN_NOTIONAL spot Binance, en USDT."""


def position_size(
    equity: float,
    entry_px: float,
    stop_px: float,
    open_notional: float,
    risk_pct: float = 0.02,
    max_position_pct: float = 0.25,
    max_portfolio_pct: float = 0.75,
    min_notional: float = MIN_NOTIONAL_BINANCE,
) -> float:
    """Quantite a acheter. Fonction pure, sans etat, sans multiplicateur externe.

    Tous les plafonds sont des min(). Aucun max() n'est autorise ici : un
    garde-fou qui peut augmenter une taille n'est pas un garde-fou.
    """
    if entry_px <= 0:
        raise ValueError(f"entry_px doit etre strictement positif, recu {entry_px}")
    if stop_px >= entry_px:
        raise ValueError(f"stop_px ({stop_px}) doit etre sous entry_px ({entry_px}) pour un long")
    if equity <= 0:
        return 0.0

    risque_par_unite = entry_px - stop_px
    notional_par_risque = (equity * risk_pct / risque_par_unite) * entry_px

    plafond_position = equity * max_position_pct
    plafond_portefeuille = equity * max_portfolio_pct - open_notional

    notional = min(notional_par_risque, plafond_position, plafond_portefeuille)

    if notional < min_notional:
        return 0.0
    return notional / entry_px
