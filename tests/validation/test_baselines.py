import pytest

from tbot.core.costs import round_trip_cost
from tbot.core.ledger import pnl_net
from tbot.core.types import Candle
from tbot.engine.barrieres import Barrieres
from tbot.validation.baselines import Courbe, buy_and_hold, cash, excedent, long_aleatoire
from tbot.validation.folds import JOUR_MS, Fold

FOLD = Fold(0, 0, 10 * JOUR_MS, 11 * JOUR_MS, 20 * JOUR_MS)


def prix_plats(n_jours: int, valeur: float = 100.0) -> dict[int, float]:
    return {j * JOUR_MS: valeur for j in range(n_jours)}


def bougies_tendance(n_jours: int, taux: float = 0.05) -> dict[int, Candle]:
    """Bougies degenerees (open=high=low=close) qui croissent de `taux` par jour.

    Une seule croissance suffit a franchir un take-profit de 2 % des le
    lendemain de l'entree, quel que soit le jour d'entree : chaque trade se
    resout deterministement sur exactement un jour.
    """
    out = {}
    for j in range(n_jours):
        valeur = 100.0 * (1.0 + taux) ** j
        out[j * JOUR_MS] = Candle(j * JOUR_MS, valeur, valeur, valeur, valeur, 1.0)
    return out


def bougies_plates_puis_chute(
    n_jours: int, valeur: float = 100.0, chute: float = 95.0
) -> dict[int, Candle]:
    """Bougies constantes, sauf le tout dernier jour qui chute d'un coup.

    Avec sl_pct=50 dans le test, ni le plateau ni la chute ne touchent
    jamais de barriere : aucune sortie ne se declenche avant la fin de la
    fenetre. Le plateau couvre tous les jours d'entree possibles (le dernier
    jour ne peut jamais etre tire comme entree), donc le prix d'entree est
    TOUJOURS `valeur`, quel que soit le tirage aleatoire de la date - ce qui
    rend le PnL attendu calculable sans deviner ce que `rng` tire.
    """
    out = {
        j * JOUR_MS: Candle(j * JOUR_MS, valeur, valeur, valeur, valeur, 1.0)
        for j in range(n_jours - 1)
    }
    out[(n_jours - 1) * JOUR_MS] = Candle((n_jours - 1) * JOUR_MS, chute, chute, chute, chute, 1.0)
    return out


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



def test_le_buy_and_hold_facture_une_jambe_par_transaction_pas_un_aller_retour():
    """Ronde 1 : round_trip_cost(N) couvre deja l'aller ET le retour. L'appeler
    en entier une fois a l'entree et une fois a la sortie facturerait deux
    allers-retours pour une seule detention - facteur 2 mesure : 0,00325 au
    lieu de 0,001625. Une seule paire, prix constants, aucun rebalancement
    possible : le seul cout est une jambe a l'entree et une jambe a la sortie."""
    prix = {"A/USDT": prix_plats(20)}
    c = buy_and_hold(prix, FOLD, fee_bps=10.0, spread_bps=5.0)
    attendu = 1.0 - round_trip_cost(1.0, 5.0, 10.0) / 2 - round_trip_cost(1.0, 5.0, 10.0) / 2
    assert c.equity_par_jour[max(c.equity_par_jour)] == pytest.approx(attendu)


def test_long_aleatoire_est_reproductible_a_graine_egale():
    prix = {p: bougies_tendance(20) for p in ("A/USDT", "B/USDT")}
    barrieres = Barrieres(tp_pct=2.0, sl_pct=50.0)
    a = long_aleatoire(prix, FOLD, barrieres, n_trades=8, fee_bps=10.0, spread_bps=5.0, graine=42)
    b = long_aleatoire(prix, FOLD, barrieres, n_trades=8, fee_bps=10.0, spread_bps=5.0, graine=42)
    assert a.equity_par_jour == b.equity_par_jour

    c = long_aleatoire(prix, FOLD, barrieres, n_trades=8, fee_bps=10.0, spread_bps=5.0, graine=7)
    assert c.equity_par_jour != a.equity_par_jour


def test_le_nombre_de_trades_multiplie_les_jours_ou_l_equity_bouge():
    """L'argument n_trades mord : plus de tirages, plus de jours ou une
    barriere a ete touchee et l'equity a bouge. A graine egale, le flux de
    tirages de `peu` est un prefixe exact de celui de `beaucoup` : l'ensemble
    des jours qui bougent ne peut donc que grandir, jamais retrecir."""
    prix = {p: bougies_tendance(20) for p in ("A/USDT", "B/USDT", "C/USDT")}
    barrieres = Barrieres(tp_pct=2.0, sl_pct=50.0)
    peu = long_aleatoire(prix, FOLD, barrieres, n_trades=2, fee_bps=10.0, spread_bps=5.0, graine=0)
    beaucoup = long_aleatoire(
        prix, FOLD, barrieres, n_trades=40, fee_bps=10.0, spread_bps=5.0, graine=0
    )

    def jours_qui_bougent(c: Courbe) -> int:
        return sum(1 for r in c.rendements().values() if r != 0.0)

    assert jours_qui_bougent(beaucoup) > jours_qui_bougent(peu)


def test_n_trades_non_positif_est_refuse():
    barrieres = Barrieres(tp_pct=2.0, sl_pct=1.0)
    with pytest.raises(ValueError, match="n_trades"):
        long_aleatoire({"A/USDT": {}}, FOLD, barrieres, 0, 10.0, 5.0, 0)



def test_un_trade_jamais_sorti_par_barriere_est_liquide_de_force_au_dernier_close():
    """Ronde 2 : sans liquidation forcee, un trade qui ne touche jamais de
    barriere disparaissait sans PnL ni cout, comme s'il n'avait jamais
    existe (mesure du relecteur : equity finale exactement 1.0 malgre 20
    trades nominalement ouverts, sur une fenetre baissiere qui ne touche
    jamais un SL a 50 %). Prix constant sur tout le plateau d'entree possible,
    seul le dernier jour chute : le prix d'entree est independant du tirage
    de la date, donc l'attendu est une expression exacte, pas une constante
    devinee."""
    entry_px, dernier_close = 100.0, 95.0
    fee_bps, spread_bps = 10.0, 5.0
    prix = {"A/USDT": bougies_plates_puis_chute(20, entry_px, dernier_close)}
    barrieres = Barrieres(tp_pct=2.0, sl_pct=50.0)
    c = long_aleatoire(
        prix, FOLD, barrieres, n_trades=1, fee_bps=fee_bps, spread_bps=spread_bps, graine=0
    )

    qty = 1.0 / entry_px
    attendu = 1.0 + pnl_net(entry_px, dernier_close, qty, fee_bps, spread_bps)
    final = c.equity_par_jour[max(c.equity_par_jour)]
    assert final < 1.0, f"equity finale {final} : le trade force n'a ni perdu ni paye ses couts"
    assert final == pytest.approx(attendu)
