import pytest

from tbot.core.costs import FEE_BPS_DEFAUT, PLANCHER_COUT_PCT, round_trip_cost


def test_frais_seuls_sur_les_deux_cotes():
    """1000 USDT a 10 bps/cote = 2.00 USDT aller-retour."""
    assert round_trip_cost(1000.0, spread_bps=0.0, fee_bps=10.0) == pytest.approx(2.0)


def test_spread_compte_une_fois_en_aller_retour():
    """On achete a l'ask et on vend au bid : le spread complet est paye une fois."""
    assert round_trip_cost(1000.0, spread_bps=5.0, fee_bps=0.0) == pytest.approx(0.5)


def test_cout_total_reproduit_le_plancher_mesure():
    """Le plancher de la spec : 0.20% de frais + 0.0504% de spread median."""
    cout = round_trip_cost(1000.0, spread_bps=5.04, fee_bps=10.0)
    assert cout / 1000.0 * 100 == pytest.approx(0.2504, abs=1e-4)


def test_le_plancher_de_reference_est_bien_declare():
    assert PLANCHER_COUT_PCT == 0.27
    assert FEE_BPS_DEFAUT == 10.0


def test_notional_nul_ou_negatif_est_refuse():
    with pytest.raises(ValueError):
        round_trip_cost(0.0, spread_bps=5.0)
    with pytest.raises(ValueError):
        round_trip_cost(-100.0, spread_bps=5.0)


def test_spread_negatif_est_refuse():
    with pytest.raises(ValueError):
        round_trip_cost(1000.0, spread_bps=-1.0)


def test_le_cout_est_lineaire_en_notional():
    assert round_trip_cost(2000.0, 5.0) == pytest.approx(2 * round_trip_cost(1000.0, 5.0))
