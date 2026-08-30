"""Le seul endroit du systeme qui calcule un cout d'execution.

Le legacy avait un forfait de slippage de 0.05%/cote enfoui dans config.yaml,
adosse a aucune mesure. Son resultat basculait de +11.20 a -7.35 USDT selon
l'hypothese retenue, invisiblement.
"""

FEE_BPS_DEFAUT = 10.0
"""Binance spot VIP0 : 0.10% par cote. Maker = taker, aucun gain maker."""

PLANCHER_COUT_PCT = 0.27
"""Plancher de cout aller-retour retenu par la spec (S1.3).

Le plancher mesure (0.20% de frais + 0.0504% de spread median) vaut 0.2504%.
La spec arrondit vers le haut a 0.27% pour couvrir un slippage jamais mesure.
"""


def round_trip_cost(notional: float, spread_bps: float, fee_bps: float = FEE_BPS_DEFAUT) -> float:
    """Cout total d'un aller-retour, en devise de compte.

    On achete a l'ask (mid + demi-spread) et on vend au bid (mid - demi-spread),
    donc le spread complet est paye exactement une fois sur l'aller-retour.
    Les frais, eux, sont payes sur les deux cotes.
    """
    if notional <= 0:
        raise ValueError(f"notional doit etre strictement positif, recu {notional}")
    if spread_bps < 0:
        raise ValueError(f"spread_bps ne peut pas etre negatif, recu {spread_bps}")
    if fee_bps < 0:
        raise ValueError(f"fee_bps ne peut pas etre negatif, recu {fee_bps}")

    cout_frais = 2.0 * notional * fee_bps / 10_000.0
    cout_spread = notional * spread_bps / 10_000.0
    return cout_frais + cout_spread
