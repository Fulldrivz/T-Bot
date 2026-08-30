import pytest

from tbot.core.sizing import position_size


def test_taille_derivee_du_risque_par_unite():
    """equity 1000, risque 2% = 20 USDT ; stop a 5% sous l'entree = 5 USDT/unite -> 4 unites."""
    qty = position_size(equity=1000.0, entry_px=100.0, stop_px=95.0, open_notional=0.0,
                        risk_pct=0.02, max_position_pct=1.0, max_portfolio_pct=1.0)
    assert qty == pytest.approx(4.0)


def test_le_plafond_par_position_borne_la_taille():
    qty = position_size(equity=1000.0, entry_px=100.0, stop_px=99.9, open_notional=0.0,
                        risk_pct=0.02, max_position_pct=0.25, max_portfolio_pct=1.0)
    assert qty * 100.0 == pytest.approx(250.0)


def test_le_plafond_portefeuille_borne_la_taille():
    """LE test de non-regression : le legacy a ouvert 3 positions = 99.99% d'exposition en 4s."""
    qty = position_size(equity=1000.0, entry_px=100.0, stop_px=99.9, open_notional=700.0,
                        risk_pct=0.50, max_position_pct=1.0, max_portfolio_pct=0.75)
    assert qty * 100.0 == pytest.approx(50.0)


def test_trois_entrees_consecutives_ne_depassent_jamais_le_plafond():
    equity, ouvert = 1000.0, 0.0
    for _ in range(3):
        qty = position_size(equity=equity, entry_px=100.0, stop_px=99.0, open_notional=ouvert,
                            risk_pct=0.50, max_position_pct=0.34, max_portfolio_pct=0.75)
        ouvert += qty * 100.0
    assert ouvert <= 750.0 + 1e-9, f"exposition {ouvert} depasse le plafond de 750"


def test_sous_le_min_notional_la_taille_est_zero():
    """Fail-closed : on refuse plutot que d'envoyer un ordre non executable."""
    qty = position_size(equity=100.0, entry_px=100.0, stop_px=99.0, open_notional=74.0,
                        risk_pct=0.02, max_portfolio_pct=0.75, min_notional=5.0)
    assert qty == 0.0


def test_portefeuille_deja_plein_donne_zero():
    qty = position_size(equity=1000.0, entry_px=100.0, stop_px=99.0, open_notional=750.0,
                        max_portfolio_pct=0.75)
    assert qty == 0.0


def test_stop_au_dessus_de_l_entree_est_refuse():
    with pytest.raises(ValueError):
        position_size(equity=1000.0, entry_px=100.0, stop_px=101.0, open_notional=0.0)


def test_equity_nulle_donne_zero():
    assert position_size(equity=0.0, entry_px=100.0, stop_px=99.0, open_notional=0.0) == 0.0


def test_la_fonction_est_pure():
    """Aucun size_multiplier externe, aucun etat : deux appels identiques
    donnent le meme resultat."""
    args = dict(equity=1000.0, entry_px=100.0, stop_px=98.0, open_notional=100.0)
    assert position_size(**args) == position_size(**args)
