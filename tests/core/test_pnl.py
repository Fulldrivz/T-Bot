import pytest

from tbot.core.costs import round_trip_cost
from tbot.core.ledger import pnl_net


def test_aller_retour_a_prix_constant_perd_exactement_le_cout():
    """LE test de non-regression du bug legacy.

    broker.py deduisait les frais cote vente uniquement : un aller-retour a prix
    constant y apparaissait a -0.10% au lieu de -0.20%. Sur 158 trades, l'ecart
    accumule valait 15.94 USDT, soit un PnL affiche 5.86x trop eleve.
    """
    qty, px = 10.0, 100.0
    attendu = -round_trip_cost(qty * px, spread_bps=0.0, fee_bps=10.0)
    assert pnl_net(px, px, qty, fee_bps=10.0, spread_bps=0.0) == pytest.approx(attendu, abs=1e-12)


def test_identite_exacte_avec_round_trip_cost_avec_spread():
    """L'identite tient aussi avec le spread : les termes croises s'annulent."""
    qty, px = 7.0, 250.0
    attendu = -round_trip_cost(qty * px, spread_bps=8.0, fee_bps=10.0)
    obtenu = pnl_net(px, px, qty, fee_bps=10.0, spread_bps=8.0)
    assert obtenu == pytest.approx(attendu, abs=1e-9)


def test_un_gain_doit_depasser_le_cout_pour_etre_positif():
    """Un mouvement de 0.12% (la mediane du legacy) est perdant net."""
    qty, px = 10.0, 100.0
    assert pnl_net(px, px * 1.0012, qty, fee_bps=10.0, spread_bps=5.0) < 0


def test_un_mouvement_de_2_pourcent_est_largement_gagnant():
    qty, px = 10.0, 100.0
    pnl = pnl_net(px, px * 1.02, qty, fee_bps=10.0, spread_bps=5.0)
    assert pnl > 0
    assert pnl == pytest.approx(0.02 * qty * px - round_trip_cost(qty * px, 5.0), rel=0.02)


def test_qty_nulle_ou_negative_est_refusee():
    with pytest.raises(ValueError):
        pnl_net(100.0, 101.0, 0.0)
    with pytest.raises(ValueError):
        pnl_net(100.0, 101.0, -1.0)


def test_prix_nul_ou_negatif_est_refuse():
    with pytest.raises(ValueError):
        pnl_net(0.0, 101.0, 1.0)
    with pytest.raises(ValueError):
        pnl_net(100.0, -1.0, 1.0)


def test_aucun_arrondi_a_la_sortie():
    """Le legacy ecrivait f'{pnl:.2f}', faisant disparaitre 23.6% de ses sorties a 0.00."""
    pnl = pnl_net(100.0, 100.0001, 0.05, fee_bps=0.0, spread_bps=0.0)
    assert pnl != 0.0
    assert abs(pnl) < 0.01


@pytest.mark.parametrize("fee_bps", [0.0, 7.5, 10.0, 15.0])
@pytest.mark.parametrize("spread_bps", [0.0, 2.0, 5.04, 12.0])
@pytest.mark.parametrize("qty,px", [(1.0, 100.0), (7.0, 250.0), (0.003, 79018.55)])
def test_identite_pnl_net_et_round_trip_cost_sur_grille(fee_bps, spread_bps, qty, px):
    """`pnl_net` et `round_trip_cost` sont deux implementations du MEME modele de cout.

    Elles sont volontairement separees (pnl_net compte par jambe, a deux prix
    differents), mais elles doivent rester algebriquement identiques a prix constant.
    Ce test est le lien qui rend toute divergence future bruyante.
    """
    attendu = -round_trip_cost(qty * px, spread_bps=spread_bps, fee_bps=fee_bps)
    obtenu = pnl_net(px, px, qty, fee_bps=fee_bps, spread_bps=spread_bps)
    assert obtenu == pytest.approx(attendu, rel=1e-12, abs=1e-12)
