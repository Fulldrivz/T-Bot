import pytest

from tbot.core.types import Candle
from tbot.engine.clock import BoundedView, LookaheadError


def serie(n: int) -> list[Candle]:
    return [
        Candle(open_time_ms=i * 60_000, open=float(i), high=float(i) + 1,
               low=float(i) - 1, close=float(i) + 0.5, volume=1.0)
        for i in range(n)
    ]


def test_now_rend_la_bougie_courante():
    vue = BoundedView(serie(100), index=42)
    assert vue.now.open_time_ms == 42 * 60_000


def test_le_passe_est_accessible():
    vue = BoundedView(serie(100), index=42)
    passe = vue.passe(5)
    assert len(passe) == 5
    assert passe[-1].open_time_ms == 42 * 60_000
    assert passe[0].open_time_ms == 38 * 60_000


def test_lire_le_futur_par_index_positif_leve_lookahead():
    """LE test central de la section 2 : le moteur ne DONNE pas le futur."""
    vue = BoundedView(serie(100), index=42)
    with pytest.raises(LookaheadError):
        _ = vue[43]


def test_la_longueur_vue_s_arrete_a_l_index_courant():
    vue = BoundedView(serie(100), index=42)
    assert len(vue) == 43


def test_index_negatif_lit_le_passe_normalement():
    vue = BoundedView(serie(100), index=42)
    assert vue[-1].open_time_ms == 42 * 60_000
    assert vue[-2].open_time_ms == 41 * 60_000


def test_index_negatif_hors_borne_leve_index_error():
    vue = BoundedView(serie(100), index=2)
    with pytest.raises(IndexError):
        _ = vue[-10]


def test_demander_plus_de_passe_que_disponible_rend_ce_qui_existe():
    vue = BoundedView(serie(100), index=3)
    assert len(vue.passe(50)) == 4


def test_la_vue_ne_peut_pas_etre_mutee():
    vue = BoundedView(serie(100), index=42)
    with pytest.raises(TypeError):
        vue[0] = None


def test_aucun_attribut_ordinaire_n_expose_la_serie():
    """Le chemin accidentel `vue._bougies` ne doit plus exister."""
    vue = BoundedView(serie(100), index=42)
    assert not hasattr(vue, "_bougies")


def test_la_serie_stockee_est_immuable():
    """Un tuple interdit d'injecter une fausse bougie dans la serie du moteur."""
    vue = BoundedView(serie(100), index=42)
    interne = vue._BoundedView__serie
    assert isinstance(interne, tuple)
    with pytest.raises(TypeError):
        interne[0] = None


def test_iterer_sur_la_vue_ne_donne_que_le_passe():
    """`for c in vue` doit s'arreter proprement, jamais lever LookaheadError."""
    vue = BoundedView(serie(100), index=42)
    vues = list(vue)
    assert len(vues) == 43
    assert vues[-1].open_time_ms == 42 * 60_000


def test_le_decoupage_est_refuse_avec_un_message_clair():
    vue = BoundedView(serie(100), index=42)
    with pytest.raises(TypeError, match="decoupage"):
        _ = vue[0:100]
