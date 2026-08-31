import pytest

from tbot.core.types import Candle
from tbot.engine.barrieres import SORTIE_SL, SORTIE_TP, Barrieres, evaluer


def bougie(high: float, low: float) -> Candle:
    return Candle(open_time_ms=0, open=100.0, high=high, low=low, close=100.0, volume=1.0)


def test_les_prix_de_barriere_sont_derives_du_prix_d_entree():
    b = Barrieres(tp_pct=2.0, sl_pct=1.0)
    tp, sl = b.prix(100.0)
    assert tp == pytest.approx(102.0)
    assert sl == pytest.approx(99.0)


def test_le_take_profit_est_touche_et_remplit_a_son_prix():
    b = Barrieres(tp_pct=2.0, sl_pct=1.0)
    assert evaluer(b, 100.0, bougie(high=102.5, low=99.5)) == (SORTIE_TP, pytest.approx(102.0))


def test_le_stop_loss_est_touche_et_remplit_a_son_prix():
    b = Barrieres(tp_pct=2.0, sl_pct=1.0)
    assert evaluer(b, 100.0, bougie(high=101.0, low=98.5)) == (SORTIE_SL, pytest.approx(99.0))


def test_aucune_barriere_touchee_rend_none():
    b = Barrieres(tp_pct=2.0, sl_pct=1.0)
    assert evaluer(b, 100.0, bougie(high=101.0, low=99.5)) is None


def test_les_deux_barrieres_dans_la_meme_bougie_donnent_le_stop():
    """Convention gelee. L'ecart mesure entre les deux conventions est de
    0,001 point de pourcentage sur le PnL moyen : le choix est gratuit, mais
    il doit etre ecrit pour ne pas etre renegocie apres coup."""
    b = Barrieres(tp_pct=2.0, sl_pct=1.0)
    assert evaluer(b, 100.0, bougie(high=103.0, low=98.0))[0] == SORTIE_SL


def test_un_take_profit_sous_2_pourcent_est_refuse():
    """Spec parente S7.6 : le winrate d'equilibre y devient indefendable."""
    with pytest.raises(ValueError, match="2"):
        Barrieres(tp_pct=1.0, sl_pct=0.5)


def test_un_stop_nul_ou_negatif_est_refuse():
    with pytest.raises(ValueError):
        Barrieres(tp_pct=2.0, sl_pct=0.0)
    with pytest.raises(ValueError):
        Barrieres(tp_pct=2.0, sl_pct=-1.0)


def test_un_gap_sous_le_stop_remplit_a_l_ouverture_et_non_a_la_barriere():
    """99 n'a jamais ete cote dans une bougie dont la plage est 89-91 : 8 a 10 %
    du prix d'entree escamotes a chaque sortie en gap, toujours en faveur du bot."""
    b = Barrieres(tp_pct=2.0, sl_pct=1.0)
    gap = Candle(open_time_ms=0, open=90.0, high=91.0, low=89.0, close=90.5, volume=1.0)
    raison, prix = evaluer(b, 100.0, gap)
    assert raison == SORTIE_SL
    assert prix == pytest.approx(90.0), f"fill a {prix}, jamais cote dans [89, 91]"


def test_un_stop_touche_sans_gap_remplit_bien_a_la_barriere():
    b = Barrieres(tp_pct=2.0, sl_pct=1.0)
    normale = Candle(open_time_ms=0, open=100.0, high=101.0, low=98.5, close=99.5, volume=1.0)
    assert evaluer(b, 100.0, normale) == (SORTIE_SL, pytest.approx(99.0))


def test_un_gap_au_dessus_du_take_profit_ne_s_attribue_pas_le_cadeau():
    """Le biais optimiste symetrique : on ne reclame jamais mieux que la barriere."""
    b = Barrieres(tp_pct=2.0, sl_pct=1.0)
    gap = Candle(open_time_ms=0, open=110.0, high=112.0, low=109.0, close=111.0, volume=1.0)
    assert evaluer(b, 100.0, gap) == (SORTIE_TP, pytest.approx(102.0))
