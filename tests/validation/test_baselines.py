import pytest

from tbot.validation.baselines import Courbe, buy_and_hold, cash, excedent
from tbot.validation.folds import JOUR_MS, Fold

FOLD = Fold(0, 0, 10 * JOUR_MS, 11 * JOUR_MS, 20 * JOUR_MS)


def prix_plats(n_jours: int, valeur: float = 100.0) -> dict[int, float]:
    return {j * JOUR_MS: valeur for j in range(n_jours)}


def test_le_cash_vaut_exactement_zero():
    """Le zero de reference, et la contrainte qui mord : un B&H a -78 % se bat
    en ne passant aucun ordre."""
    c = cash(FOLD)
    assert all(v == pytest.approx(1.0) for v in c.equity_par_jour.values())
    assert all(r == 0.0 for r in c.rendements().values())


def test_un_marche_plat_laisse_le_buy_and_hold_sous_zero():
    """Il paie l'aller-retour : un B&H sans couts truquerait la comparaison."""
    prix = {"A/USDT": prix_plats(20), "B/USDT": prix_plats(20)}
    c = buy_and_hold(prix, FOLD, fee_bps=10.0, spread_bps=5.0)
    final = c.equity_par_jour[max(c.equity_par_jour)]
    assert final < 1.0, f"equity finale {final} : les couts ne sont pas factures"


def test_le_buy_and_hold_suit_le_marche():
    prix = {"A/USDT": {j * JOUR_MS: 100.0 * (1.01**j) for j in range(20)}}
    c = buy_and_hold(prix, FOLD, fee_bps=0.0, spread_bps=0.0)
    assert c.equity_par_jour[max(c.equity_par_jour)] > 1.05


def test_le_rebalancement_ramene_les_poids_a_l_equiponderation():
    """Sans rebalancement, un B&H equipondere derive vers les gagnants et
    cesse d'etre equipondere."""
    prix = {
        "FUSEE/USDT": {j * JOUR_MS: 100.0 * (1.2**j) for j in range(20)},
        "PLAT/USDT": prix_plats(20),
    }
    avec = buy_and_hold(prix, FOLD, fee_bps=0.0, spread_bps=0.0, rebalance_jours=1)
    sans = buy_and_hold(prix, FOLD, fee_bps=0.0, spread_bps=0.0, rebalance_jours=10_000)
    dernier = max(avec.equity_par_jour)
    assert avec.equity_par_jour[dernier] < sans.equity_par_jour[dernier]


def test_l_excedent_est_la_difference_des_rendements_journaliers():
    a = Courbe("a", {0: 1.0, JOUR_MS: 1.10, 2 * JOUR_MS: 1.21})
    b = Courbe("b", {0: 1.0, JOUR_MS: 1.05, 2 * JOUR_MS: 1.05})
    d = excedent(a, b)
    assert d[JOUR_MS] == pytest.approx(0.05)
    assert d[2 * JOUR_MS] == pytest.approx(0.10)


def test_deux_courbes_aux_jours_differents_sont_refusees():
    a = Courbe("a", {0: 1.0, JOUR_MS: 1.1})
    b = Courbe("b", {0: 1.0, 2 * JOUR_MS: 1.1})
    with pytest.raises(ValueError, match="memes jours"):
        excedent(a, b)
