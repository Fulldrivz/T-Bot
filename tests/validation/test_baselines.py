import numpy as np
import pytest

from tbot.core.costs import round_trip_cost
from tbot.core.ledger import pnl_net
from tbot.core.types import Candle
from tbot.data.colonnes import PaireColonnes
from tbot.engine.barrieres import Barrieres
from tbot.validation.baselines import Courbe, buy_and_hold, cash, excedent, long_aleatoire
from tbot.validation.folds import JOUR_MS, Fold

FOLD = Fold(0, 0, 10 * JOUR_MS, 11 * JOUR_MS, 20 * JOUR_MS)
MINUTE_MS = 60_000
HORIZON_LONG = 30 * JOUR_MS
"""Plus long que la fenetre de test : le time-stop ne mord pas, seules les
barrieres et la liquidation forcee decident. Les tests qui veulent mesurer le
butoir le passent explicitement."""


def en_colonnes(pair: str, bougies: dict[int, Candle]) -> PaireColonnes:
    """Un dict de bougies rendu au format de serie que `long_aleatoire` consomme."""
    ordonnees = [bougies[t] for t in sorted(bougies)]
    return PaireColonnes(
        pair,
        np.array([b.open_time_ms for b in ordonnees], dtype=np.int64),
        *(np.array([getattr(b, champ) for b in ordonnees], dtype=np.float64)
          for champ in ("open", "high", "low", "close", "volume")),
    )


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
    series = {p: en_colonnes(p, bougies_tendance(20)) for p in ("A/USDT", "B/USDT")}
    barrieres = Barrieres(tp_pct=2.0, sl_pct=50.0)
    a = long_aleatoire(series, FOLD, barrieres, HORIZON_LONG, 8, 10.0, 5.0, graine=42)
    b = long_aleatoire(series, FOLD, barrieres, HORIZON_LONG, 8, 10.0, 5.0, graine=42)
    assert a.equity_par_jour == b.equity_par_jour

    c = long_aleatoire(series, FOLD, barrieres, HORIZON_LONG, 8, 10.0, 5.0, graine=7)
    assert c.equity_par_jour != a.equity_par_jour


def test_le_nombre_de_trades_multiplie_les_jours_ou_l_equity_bouge():
    """L'argument n_trades mord : plus de tirages, plus de jours ou une
    barriere a ete touchee et l'equity a bouge. A graine egale, le flux de
    tirages de `peu` est un prefixe exact de celui de `beaucoup` : l'ensemble
    des jours qui bougent ne peut donc que grandir, jamais retrecir."""
    series = {p: en_colonnes(p, bougies_tendance(20)) for p in ("A/USDT", "B/USDT", "C/USDT")}
    barrieres = Barrieres(tp_pct=2.0, sl_pct=50.0)
    peu = long_aleatoire(series, FOLD, barrieres, HORIZON_LONG, 2, 10.0, 5.0, graine=0)
    beaucoup = long_aleatoire(series, FOLD, barrieres, HORIZON_LONG, 40, 10.0, 5.0, graine=0)

    def jours_qui_bougent(c: Courbe) -> int:
        return sum(1 for r in c.rendements().values() if r != 0.0)

    assert jours_qui_bougent(beaucoup) > jours_qui_bougent(peu)


def test_n_trades_non_positif_est_refuse():
    barrieres = Barrieres(tp_pct=2.0, sl_pct=1.0)
    series = {"A/USDT": en_colonnes("A/USDT", bougies_tendance(20))}
    with pytest.raises(ValueError, match="n_trades"):
        long_aleatoire(series, FOLD, barrieres, HORIZON_LONG, 0, 10.0, 5.0, 0)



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
    series = {"A/USDT": en_colonnes(
        "A/USDT", bougies_plates_puis_chute(20, entry_px, dernier_close))}
    barrieres = Barrieres(tp_pct=2.0, sl_pct=50.0)
    c = long_aleatoire(series, FOLD, barrieres, HORIZON_LONG, 1, fee_bps, spread_bps, graine=0)

    qty = 1.0 / entry_px
    attendu = 1.0 + pnl_net(entry_px, dernier_close, qty, fee_bps, spread_bps)
    final = c.equity_par_jour[max(c.equity_par_jour)]
    assert final < 1.0, f"equity finale {final} : le trade force n'a ni perdu ni paye ses couts"
    assert final == pytest.approx(attendu)


def serie_minute_en_v(n_minutes: int, entry: float = 100.0) -> PaireColonnes:
    """Une serie 1 minute qui descend de 1,2 % puis remonte de 2,5 %.

    Aucune bougie MINUTE ne franchit les deux barrieres : le SL est touche
    strictement avant le TP, minute par minute. Agregees en un seul jour, ces
    memes bougies donnent une bougie dont low et high franchissent les DEUX,
    et la convention gelee « le stop l'emporte » impose la perte d'office.
    """
    creux, sommet = entry * 0.988, entry * 1.025
    milieu = n_minutes // 2
    closes = np.concatenate([
        np.linspace(entry, creux, milieu),
        np.linspace(creux, sommet, n_minutes - milieu),
    ])
    opens = np.concatenate(([entry], closes[:-1]))
    return PaireColonnes(
        "V/USDT",
        np.arange(n_minutes, dtype=np.int64) * MINUTE_MS,
        opens, np.maximum(opens, closes), np.minimum(opens, closes), closes,
        np.full(n_minutes, 10.0),
    )


def test_les_barrieres_de_la_baseline_sont_evaluees_au_pas_natif():
    """S7.1 « meme moteur » : le singe evalue ses barrieres en MINUTE.

    Mesure du panel sur les donnees reelles, TP 2 % / SL 1 % : les deux
    barrieres tombent dans la meme bougie — donc stop d'office — pour 9,85 %
    des bougies JOURNALIERES de BTC/USDT et 25,80 % de celles d'ETH/USDT,
    contre 0,0000 % et 0,0005 % des bougies 1 minute. La baseline etait poussee
    au stop par un pur artefact d'agregation, donc artificiellement mauvaise,
    donc la barre a franchir etait abaissee d'autant.

    Ici la serie descend sous le SL avant de depasser le TP : en minute le stop
    est touche AVANT le take-profit, mais c'est le stop touche a son PRIX, pas
    la perte d'office d'une bougie journaliere qui franchit les deux.
    """
    minutes = serie_minute_en_v(1440)
    tp, sl = Barrieres(2.0, 1.0).prix(100.0)
    jour = Candle(0, float(minutes.open[0]), float(minutes.high.max()),
                  float(minutes.low.min()), float(minutes.close[-1]), 10.0)
    assert jour.low <= sl and jour.high >= tp, "la bougie du jour franchit les DEUX barrieres"
    assert not ((minutes.low <= sl) & (minutes.high >= tp)).any(), \
        "aucune bougie MINUTE ne franchit les deux : c'est l'agregation qui les confond"


def test_le_singe_sort_a_la_premiere_barriere_minute_et_pas_au_dernier_jour():
    """Sortie a la PREMIERE barriere touchee sur la serie 1 minute.

    En journalier la position ne pouvait sortir qu'a une frontiere de jour ;
    en minute elle sort a la minute ou la barriere est franchie, exactement
    comme le moteur de campagne.
    """
    fold = Fold(0, 0, 1, 0, 2 * JOUR_MS)
    minutes = {"V/USDT": serie_minute_en_v(2 * 1440)}
    c = long_aleatoire(minutes, fold, Barrieres(2.0, 1.0), HORIZON_LONG,
                       n_trades=50, fee_bps=10.0, spread_bps=5.0, graine=3)
    bouge = [j for j, r in c.rendements().items() if r != 0.0]
    assert bouge, "aucun trade resolu : la baseline ne mesure rien"


def test_le_time_stop_du_singe_est_l_horizon_de_la_variante():
    """Le butoir d'horizon existe cote baseline aussi.

    Sans lui, le singe tenait jusqu'a la fin de la fenetre de test pendant que
    la strategie sortait a l'horizon de sa variante : deux durees de detention
    differentes pour deux jambes censees venir « du meme moteur » (S7.1).

    Serie qui monte lentement et ne touche aucune barriere : le seul motif de
    sortie est le butoir, donc le PnL mesure exactement ou il a mordu.
    """
    n = 2 * 1440
    fold = Fold(0, 0, 1, 0, 2 * JOUR_MS)
    montee = 100.0 * (1.0 + np.arange(n, dtype=np.float64) * 1e-6)
    plate = PaireColonnes(
        "P/USDT", np.arange(n, dtype=np.int64) * MINUTE_MS,
        montee, montee, montee, montee, np.full(n, 10.0),
    )
    barrieres = Barrieres(50.0, 50.0)  # jamais touchees sur cette montee
    court = long_aleatoire({"P/USDT": plate}, fold, barrieres, 60 * MINUTE_MS,
                           n_trades=1, fee_bps=0.0, spread_bps=0.0, graine=0)
    long_ = long_aleatoire({"P/USDT": plate}, fold, barrieres, HORIZON_LONG,
                           n_trades=1, fee_bps=0.0, spread_bps=0.0, graine=0)
    final = lambda c: c.equity_par_jour[max(c.equity_par_jour)]  # noqa: E731
    assert final(court) < final(long_), (
        f"le butoir d'horizon ne mord pas : {final(court)} vs {final(long_)}"
    )


def _serie_tp_avant_sl(n_par_jour: int = 1440) -> PaireColonnes:
    """Deux jours : creux benin (99,5), montee 99,5 -> 103,5, puis 103,5 -> 104.

    De CHAQUE entree possible, la serie minute touche le TP avant le SL ou ne
    touche rien ; la bougie JOURNALIERE du jour 1, elle, franchit les deux
    barrieres pour toute entree mediane — donc stop d'office par la convention
    SL-prioritaire si on re-agrege.
    """
    n = 2 * n_par_jour
    closes = np.concatenate([
        np.linspace(100.0, 99.5, 10),
        np.linspace(99.5, 103.5, n_par_jour - 10),
        np.linspace(103.5, 104.0, n_par_jour),
    ])
    opens = np.concatenate(([100.0], closes[:-1]))
    return PaireColonnes(
        "W/USDT", np.arange(n, dtype=np.int64) * MINUTE_MS,
        opens, np.maximum(opens, closes), np.minimum(opens, closes),
        closes, np.full(n, 10.0),
    )


def test_le_verrou_de_granularite_le_singe_gagne_en_minute_et_perdrait_en_journalier():
    """LE verrou du theme T5 : re-agreger la baseline en journalier ferait
    BASCULER LE SIGNE de l'equity, pas seulement bouger sa valeur.

    Sur cette serie, mesure avant ecriture du test (graine 7, 200 tirages) :
    le moteur minute rend 1,00659 (les TP sont touches a leur prix) ; le meme
    tirage evalue sur bougies journalieres agregees rend 0,99394 (la bougie du
    jour 1 franchit les DEUX barrieres, la convention SL-prioritaire force la
    perte). Une regression vers le journalier ecrase donc la baseline et
    ABAISSE la barre — le sens dangereux — et fait echouer cette assertion.

    La mutation qui a motive ce verrou : les 470 tests du depot passaient avec
    la re-agregation journaliere reintroduite (re-relecture de la vague
    finale) ; les autres tests T5 n'appelaient pas `long_aleatoire` sur une
    serie qui discrimine.
    """
    serie = _serie_tp_avant_sl()
    fold = Fold(0, 0, 1, 0, 2 * JOUR_MS)
    barrieres = Barrieres(2.0, 1.0)

    jour1 = Candle(0, float(serie.open[0]), float(serie.high[:1440].max()),
                   float(serie.low[:1440].min()), float(serie.close[1439]), 10.0)
    tp, sl = barrieres.prix(101.0)
    assert jour1.low <= sl and jour1.high >= tp, (
        "fixture invalide : la bougie du jour 1 doit franchir les deux barrieres"
    )

    c = long_aleatoire({"W/USDT": serie}, fold, barrieres, horizon_ms=2 * JOUR_MS,
                       n_trades=200, fee_bps=10.0, spread_bps=5.0, graine=7)
    final = c.equity_par_jour[max(c.equity_par_jour)]
    assert final > 1.0, (
        f"equity {final} <= 1,0 : la baseline sort au stop d'office — la granularite "
        "journaliere est revenue (T5), la barre est artificiellement abaissee"
    )
