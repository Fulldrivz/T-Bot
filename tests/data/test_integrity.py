import pytest

from tbot.core.types import Candle
from tbot.data.integrity import (
    DataQualityReport,
    UnusableData,
    analyser,
    segmenter,
)
from tbot.data.klines import INTERVALLE_MS


def serie(n: int, depart: int = 0) -> list[Candle]:
    return [
        Candle(open_time_ms=depart + i * INTERVALLE_MS, open=1.0, high=1.0, low=1.0,
               close=1.0, volume=1.0)
        for i in range(n)
    ]


def test_une_serie_continue_donne_un_seul_segment():
    segs = segmenter("BTC/USDT", serie(100), min_longueur=30)
    assert len(segs) == 1
    assert len(segs[0].bougies) == 100


def test_un_trou_coupe_la_serie_en_deux_segments():
    """LE test central : une serie trouee n'est jamais reparee, elle est coupee."""
    gauche = serie(50, depart=0)
    droite = serie(50, depart=50 * INTERVALLE_MS + 10 * INTERVALLE_MS)
    segs = segmenter("BTC/USDT", gauche + droite, max_trou_intervalles=2, min_longueur=30)
    assert len(segs) == 2
    assert len(segs[0].bougies) == 50
    assert len(segs[1].bougies) == 50


def test_un_trou_d_une_bougie_ne_coupe_pas_avec_la_tolerance_par_defaut():
    s = serie(30) + serie(30, depart=31 * INTERVALLE_MS)
    segs = segmenter("BTC/USDT", s, max_trou_intervalles=2, min_longueur=10)
    assert len(segs) == 1


def test_les_segments_trop_courts_sont_ecartes():
    s = serie(50) + serie(5, depart=100 * INTERVALLE_MS)
    segs = segmenter("BTC/USDT", s, min_longueur=30)
    assert len(segs) == 1
    assert len(segs[0].bougies) == 50


def test_le_blackout_de_21_jours_du_legacy_ne_produit_aucun_segment_traversant():
    """Le legacy a detenu TUT 21.7 jours sans une observation de prix."""
    jour_ms = 24 * 60 * 60 * 1000
    s = serie(60, depart=0) + serie(60, depart=21 * jour_ms)
    segs = segmenter("TUT/USDT", s, min_longueur=30)
    assert len(segs) == 2
    for seg in segs:
        assert seg.duree_minutes < 120


def test_duree_minutes_est_correcte():
    segs = segmenter("BTC/USDT", serie(60), min_longueur=10)
    assert segs[0].duree_minutes == pytest.approx(59.0)


def test_le_rapport_refuse_un_dataset_trop_maigre():
    """Le dataset du legacy : 11 jours calendaires, plus long segment 5.06 h."""
    rapport = DataQualityReport(
        pair="BTC/USDT", n_bougies=100, n_segments=2, heures_continues=1.5,
        jours_distincts=1, n_doublons=0, plus_long_segment_minutes=45.0,
    )
    with pytest.raises(UnusableData) as exc:
        rapport.raise_if_unusable(min_heures=100.0, min_jours=30)
    assert "heures" in str(exc.value) or "jours" in str(exc.value)


def test_le_rapport_accepte_un_dataset_suffisant():
    rapport = DataQualityReport(
        pair="BTC/USDT", n_bougies=1_000_000, n_segments=40, heures_continues=16_000.0,
        jours_distincts=700, n_doublons=0, plus_long_segment_minutes=44_000.0,
    )
    rapport.raise_if_unusable(min_heures=100.0, min_jours=30)


def test_analyser_sur_le_blackout_de_21_jours_du_legacy():
    """Le cas reel : deux ilots de donnees separes par un trou de 21 jours."""
    jour_ms = 24 * 60 * 60 * 1000
    bougies = serie(60, depart=0) + serie(60, depart=21 * jour_ms)
    segments = segmenter("TUT/USDT", bougies, min_longueur=30)
    r = analyser("TUT/USDT", bougies, segments)
    assert r.n_bougies == 120
    assert r.n_segments == 2
    assert r.jours_distincts == 2
    assert r.n_doublons == 0
    assert r.plus_long_segment_minutes == pytest.approx(59.0)
    assert r.heures_continues == pytest.approx(2 * 59.0 / 60.0)


def test_analyser_compte_les_doublons_d_horodatage():
    bougies = serie(30) + serie(30)
    segments = segmenter("BTC/USDT", bougies, min_longueur=10)
    r = analyser("BTC/USDT", bougies, segments)
    assert r.n_bougies == 60
    assert r.n_doublons == 30


def test_analyser_compte_les_jours_distincts_en_utc():
    """Une serie continue franchissant minuit UTC compte deux jours."""
    jour_ms = 24 * 60 * 60 * 1000
    bougies = serie(30, depart=jour_ms - 30 * INTERVALLE_MS) + serie(30, depart=jour_ms)
    segments = segmenter("BTC/USDT", bougies, min_longueur=10)
    r = analyser("BTC/USDT", bougies, segments)
    assert r.n_segments == 1
    assert r.jours_distincts == 2


def test_analyser_sur_une_serie_vide_ne_plante_pas():
    """Fail-closed : zero partout, jamais une valeur fabriquee."""
    r = analyser("BTC/USDT", [], [])
    assert r.n_bougies == 0
    assert r.n_segments == 0
    assert r.heures_continues == 0.0
    assert r.jours_distincts == 0
    assert r.n_doublons == 0
    assert r.plus_long_segment_minutes == 0.0


def test_la_chaine_analyser_puis_raise_if_unusable_refuse_un_dataset_troue():
    """C'est cette chaine complete qui protege le livrable de la tache 14."""
    jour_ms = 24 * 60 * 60 * 1000
    bougies = serie(60, depart=0) + serie(60, depart=21 * jour_ms)
    segments = segmenter("TUT/USDT", bougies, min_longueur=30)
    r = analyser("TUT/USDT", bougies, segments)
    with pytest.raises(UnusableData):
        r.raise_if_unusable(min_heures=100.0, min_jours=30)
