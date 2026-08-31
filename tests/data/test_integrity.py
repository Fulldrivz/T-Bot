import pytest

from tbot.core.types import Candle
from tbot.data.integrity import (
    DataQualityReport,
    Segment,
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
        couverture=1.0, taux_bougies_mortes=0.0,
    )
    with pytest.raises(UnusableData) as exc:
        rapport.raise_if_unusable(min_heures=100.0, min_jours=30)
    assert "heures" in str(exc.value) or "jours" in str(exc.value)


def test_le_rapport_accepte_un_dataset_suffisant():
    rapport = DataQualityReport(
        pair="BTC/USDT", n_bougies=1_000_000, n_segments=40, heures_continues=16_000.0,
        jours_distincts=700, n_doublons=0, plus_long_segment_minutes=44_000.0,
        couverture=1.0, taux_bougies_mortes=0.0,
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
    # heures_continues compte les 2 x 60 bougies observees, pas l'empan 2 x 59 min :
    # une bougie apporte une minute de donnees, y compris la derniere du segment.
    assert r.heures_continues == pytest.approx(2 * 60.0 / 60.0)
    assert r.couverture == pytest.approx(1.0)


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


JOUR_MS = 24 * 60 * 60 * 1000


def test_un_segment_fabrique_avec_un_trou_de_21_jours_est_refuse():
    """LE test de la vague finale : le blackout du legacy ne peut plus etre fabrique.

    segmenter() ne produit jamais un tel segment, mais rien n'obligeait a passer
    par segmenter(). La continuite doit etre un contrat de construction.
    """
    bougies = serie(30, depart=0) + serie(30, depart=21 * JOUR_MS)
    with pytest.raises(ValueError, match="trou"):
        Segment(pair="TUT/USDT", bougies=bougies)


def test_un_segment_aux_bougies_non_triees_est_refuse():
    bougies = serie(30)
    desordonnees = bougies[15:] + bougies[:15]
    with pytest.raises(ValueError):
        Segment(pair="BTC/USDT", bougies=desordonnees)


def test_un_segment_avec_des_horodatages_dupliques_est_refuse():
    bougies = serie(30)
    with pytest.raises(ValueError):
        Segment(pair="BTC/USDT", bougies=[*bougies, bougies[-1]])


def test_un_segment_vide_est_refuse():
    with pytest.raises(ValueError, match="vide"):
        Segment(pair="BTC/USDT", bougies=[])


def test_les_bougies_d_un_segment_ne_peuvent_pas_etre_allongees():
    """Immutabilite reelle, pas de facade : une list dans un frozen dataclass
    laisse `segment.bougies.append(...)` allonger un segment deja valide."""
    seg = segmenter("BTC/USDT", serie(60), min_longueur=10)[0]
    assert isinstance(seg.bougies, tuple)
    with pytest.raises(AttributeError):
        seg.bougies.append(seg.bougies[-1])


def test_un_segment_tolere_les_trous_sous_la_tolerance_declaree():
    """Un segment coupe avec une tolerance large doit rester constructible."""
    bougies = serie(10) + serie(10, depart=15 * INTERVALLE_MS)
    with pytest.raises(ValueError):
        Segment(pair="BTC/USDT", bougies=bougies)
    Segment(pair="BTC/USDT", bougies=bougies, max_trou_intervalles=5)


def test_segmenter_propage_sa_tolerance_aux_segments_produits():
    """Sinon un segment coupe a max_trou_intervalles=5 serait refuse par le defaut de 2."""
    bougies = serie(20) + serie(20, depart=24 * INTERVALLE_MS)
    segs = segmenter("BTC/USDT", bougies, max_trou_intervalles=5, min_longueur=10)
    assert len(segs) == 1
    assert segs[0].max_trou_intervalles == 5


def test_l_id_d_un_segment_est_deterministe_et_porte_la_paire():
    seg = segmenter("BTC/USDT", serie(60, depart=7 * 60_000), min_longueur=10)[0]
    assert seg.id == "BTC/USDT@420000"


def test_segmenter_ne_produit_que_des_segments_valides_sur_une_serie_hostile():
    """Doublons, desordre et trous melanges : aucun Segment invalide ne doit sortir."""
    hostile = (
        serie(40)
        + serie(40)
        + serie(40, depart=100 * INTERVALLE_MS)
        + list(reversed(serie(40, depart=500 * INTERVALLE_MS)))
    )
    segs = segmenter("BTC/USDT", hostile, min_longueur=10)
    assert segs
    for seg in segs:
        Segment(
            pair=seg.pair,
            bougies=seg.bougies,
            max_trou_intervalles=seg.max_trou_intervalles,
        )


def serie_espacee(n: int, pas_intervalles: int, depart: int = 0) -> list[Candle]:
    return [
        Candle(open_time_ms=depart + i * pas_intervalles * INTERVALLE_MS, open=1.0,
               high=1.0, low=1.0, close=1.0, volume=1.0)
        for i in range(n)
    ]


def test_heures_continues_compte_les_donnees_et_non_le_temps_ecoule():
    """MIN_HEURES = 8000 decide de l'univers entier. Mesure avant correction :
    1000 bougies espacees de 3 min (trous toleres) annonçaient 49,95 h pour
    16,67 h de donnees reelles — 3x trop, soit une paire a 33 % de couverture
    franchissant le seuil avec 2 667 h de donnees."""
    bougies = serie_espacee(1000, pas_intervalles=3)
    segments = segmenter("BTC/USDT", bougies, max_trou_intervalles=2, min_longueur=30)
    assert len(segments) == 1, "3 min = trou de 2 bougies, tolere par defaut"
    r = analyser("BTC/USDT", bougies, segments)
    assert r.heures_continues == pytest.approx(1000 / 60.0, rel=1e-9)
    assert r.heures_continues == pytest.approx(16.667, abs=0.01)
    assert r.couverture == pytest.approx(0.334, abs=0.01)


def test_une_serie_dense_annonce_une_couverture_de_un():
    bougies = serie(600)
    segments = segmenter("BTC/USDT", bougies, min_longueur=30)
    r = analyser("BTC/USDT", bougies, segments)
    assert r.heures_continues == pytest.approx(10.0, rel=1e-9)
    assert r.couverture == pytest.approx(1.0, rel=1e-9)


def test_l_empan_et_les_donnees_sont_deux_mesures_distinctes():
    """duree_minutes est un EMPAN, minutes_observees une QUANTITE de donnees."""
    seg = segmenter("BTC/USDT", serie_espacee(100, 3), min_longueur=30)[0]
    assert seg.duree_minutes == pytest.approx(99 * 3.0)
    assert seg.minutes_observees == pytest.approx(100.0)


def test_la_couverture_d_une_serie_vide_est_nulle_sans_planter():
    r = analyser("BTC/USDT", [], [])
    assert r.couverture == 0.0


def test_une_bougie_sans_transaction_coupe_le_segment():
    """16,73 % des bougies reelles ont volume == 0, par series de 79 minutes.
    Les traiter comme des observations, c'est rejouer TUT/USDT a l'heure."""
    vivantes = serie(30)
    morte = Candle(open_time_ms=30 * INTERVALLE_MS, open=1.0, high=1.0,
                   low=1.0, close=1.0, volume=0.0)
    suite = [
        Candle(open_time_ms=(31 + i) * INTERVALLE_MS, open=1.0, high=1.0,
               low=1.0, close=1.0, volume=1.0)
        for i in range(30)
    ]
    segs = segmenter("BTC/USDT", vivantes + [morte] + suite, min_longueur=10)
    assert len(segs) == 2
    assert all(b.volume > 0 for s in segs for b in s.bougies)


def test_une_bougie_morte_isolee_ne_produit_pas_de_segment_d_une_bougie():
    morte = Candle(open_time_ms=0, open=1.0, high=1.0, low=1.0, close=1.0, volume=0.0)
    assert segmenter("BTC/USDT", [morte], min_longueur=1) == []


def test_le_taux_de_bougies_mortes_est_remonte():
    vivantes = serie(90)
    mortes = [
        Candle(open_time_ms=(90 + i) * INTERVALLE_MS, open=1.0, high=1.0,
               low=1.0, close=1.0, volume=0.0)
        for i in range(10)
    ]
    bougies = vivantes + mortes
    r = analyser("BTC/USDT", bougies, segmenter("BTC/USDT", bougies, min_longueur=10))
    assert r.taux_bougies_mortes == pytest.approx(0.10)


def test_un_taux_de_bougies_mortes_excessif_bloque():
    """BNT est a 47,44 % : la paire est inexploitable, pas juste bruitee."""
    r = DataQualityReport(
        pair="BNT/USDT", n_bougies=1000, n_segments=5, heures_continues=20000.0,
        couverture=1.0, jours_distincts=700, n_doublons=0,
        plus_long_segment_minutes=50000.0, taux_bougies_mortes=0.4744,
    )
    with pytest.raises(UnusableData, match="bougies sans transaction"):
        r.raise_if_unusable(min_heures=0.0, min_jours=0, max_taux_mort=0.05)


def test_au_seuil_par_defaut_une_paire_mediane_passe_et_bnt_est_bloque():
    """Distribution mesuree sur les 80 paires : mediane 13,2 %, max 47,4 % (BNT).
    Le defaut 0.30 ne doit pas ecarter l'univers median, seulement les paires
    majoritairement mortes."""
    mediane = DataQualityReport(
        pair="ETH/USDT", n_bougies=1000, n_segments=5, heures_continues=20000.0,
        couverture=1.0, jours_distincts=700, n_doublons=0,
        plus_long_segment_minutes=50000.0, taux_bougies_mortes=0.132,
    )
    mediane.raise_if_unusable(min_heures=0.0, min_jours=0)

    bnt = DataQualityReport(
        pair="BNT/USDT", n_bougies=1000, n_segments=5, heures_continues=20000.0,
        couverture=1.0, jours_distincts=700, n_doublons=0,
        plus_long_segment_minutes=50000.0, taux_bougies_mortes=0.4744,
    )
    with pytest.raises(UnusableData, match="bougies sans transaction"):
        bnt.raise_if_unusable(min_heures=0.0, min_jours=0)
