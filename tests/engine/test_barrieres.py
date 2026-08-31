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
