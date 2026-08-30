"""Comptabilite de T-Bot : une seule fonction de PnL, un seul ledger.

Le legacy avait quatre sommes de PnL divergentes (+19.22, +21.38, -11.59, +24.30)
et un bug de frais cote achat qui gonflait le resultat affiche d'un facteur 5.86.
"""

from tbot.core.costs import FEE_BPS_DEFAUT


def pnl_net(
    entry_px: float,
    exit_px: float,
    qty: float,
    fee_bps: float = FEE_BPS_DEFAUT,
    spread_bps: float = 0.0,
) -> float:
    """PnL net des DEUX cotes, en devise de compte. Aucun arrondi.

    On achete au-dessus du mid (ask) et on vend en dessous (bid), et les frais
    frappent l'achat comme la vente. Le modele de cout fait autorite dans
    costs.round_trip_cost ; cette fonction le reimplemente jambe par jambe
    (deux prix distincts) plutot que de l'appeler sur un notionnel unique.
    test_identite_pnl_net_et_round_trip_cost_sur_grille garantit que les deux
    restent algebriquement en accord a prix constant.
    """
    if qty <= 0:
        raise ValueError(f"qty doit etre strictement positive, recu {qty}")
    if entry_px <= 0 or exit_px <= 0:
        raise ValueError(f"prix doivent etre strictement positifs, recu {entry_px} / {exit_px}")
    if fee_bps < 0 or spread_bps < 0:
        raise ValueError(f"frais et spread ne peuvent pas etre negatifs: {fee_bps} / {spread_bps}")

    taux_frais = fee_bps / 10_000.0
    demi_spread = spread_bps / 20_000.0

    prix_achat = entry_px * (1.0 + demi_spread)
    prix_vente = exit_px * (1.0 - demi_spread)

    debourse = prix_achat * qty * (1.0 + taux_frais)
    encaisse = prix_vente * qty * (1.0 - taux_frais)
    return encaisse - debourse
