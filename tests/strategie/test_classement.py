"""Le classement transversal : quelle paire, plutot que quand.

Les aides `_marche` et `_paire` viennent de `test_indice` — le classement lit
les MEMES closes journaliers que l'indice (`closes_journaliers`), et une fixture
parallele ecrite pour l'occasion masquerait une divergence entre les deux
lectures du meme marche.
"""

import numpy as np
import pytest

from tbot.strategie.classement import ClassementTransversal, construire_classement
from tbot.validation.folds import JOUR_MS
from tests.strategie.test_indice import _marche, _paire

MINUTE_MS = 60_000


def _trois_paires_10j():
    # A monte fort, B plate, C chute — rendements glissants 5 j strictement ordonnes C < B < A
    a = _paire("A/USDT", [100 * 1.02 ** i for i in range(10)])
    b = _paire("B/USDT", [100.0] * 10)
    c = _paire("C/USDT", [100 * 0.98 ** i for i in range(10)])
    return _marche([a, b, c]), ["A/USDT", "B/USDT", "C/USDT"]


CLOSES_CROISEES = {
    "A/USDT": [100.0] * 10,
    "B/USDT": [100.0, 100.0, 100.0, 100.0, 100.0, 100.0, 110.0, 90.0, 100.0, 100.0],
    "C/USDT": [100.0, 100.0, 100.0, 100.0, 100.0, 100.0, 90.0, 110.0, 100.0, 100.0],
}
"""Trois paires dont l'ORDRE des rendements glissants 5 j change d'un jour a
l'autre : au jour 6, C < A < B ; au jour 7, B < A < C. Sans ce croisement, le
verrou tronque/entier serait vide de sens — un classement constant se relit
identique quel que soit l'endroit ou l'on coupe la serie."""

UNIVERS_CROISE = ["A/USDT", "B/USDT", "C/USDT"]


def _classement_croise(n_jours: int = 10) -> ClassementTransversal:
    """Le marche croise, TRONQUE a ses `n_jours` premiers jours."""
    marche = _marche([_paire(p, c[:n_jours]) for p, c in CLOSES_CROISEES.items()])
    return construire_classement(marche, UNIVERS_CROISE, 0, n_jours * JOUR_MS, frozenset({5}))


def test_le_rang_1_est_le_plus_faible_et_l_effectif_est_complet():
    marche, paires = _trois_paires_10j()
    cl = construire_classement(marche, paires, 0, 10 * JOUR_MS, frozenset({5}))
    rangs = cl.rangs_a(8 * JOUR_MS + MINUTE_MS, 5)
    assert rangs["C/USDT"] == (1, 3) and rangs["A/USDT"] == (3, 3)


def test_est_parmi_faible_et_fort_sont_des_miroirs_exacts():
    marche, paires = _trois_paires_10j()
    cl = construire_classement(marche, paires, 0, 10 * JOUR_MS, frozenset({5}))
    ts = 8 * JOUR_MS + MINUTE_MS
    assert cl.est_parmi("C/USDT", ts, 5, 1, "faible") is True
    assert cl.est_parmi("C/USDT", ts, 5, 1, "fort") is False
    assert cl.est_parmi("A/USDT", ts, 5, 1, "fort") is True
    with pytest.raises(ValueError, match="extremite"):
        cl.est_parmi("A/USDT", ts, 5, 1, "milieu")


def test_l_acces_est_borne_au_jour_strictement_clos():
    """Au milieu du jour J, le classement lu est celui du soir de J-1 : le
    verrou tronque/entier, rejoue sur TROIS troncatures.

    Tronquer le marche au present ne change AUCUN classement passe — donc aucun
    classement ne lisait le futur. Le croisement de `CLOSES_CROISEES` fait que
    l'egalite porte sur quelque chose : les rangs du jour 6 et ceux du jour 7
    sont differents, et le rang lu ne bascule qu'a la cloture.
    """
    entier = _classement_croise()
    # Tout le jour 7 durant, c'est le classement du soir du jour 6 qui est lu.
    assert entier.rangs_a(7 * JOUR_MS + MINUTE_MS, 5)["B/USDT"] == (3, 3)
    assert entier.rangs_a(8 * JOUR_MS - MINUTE_MS, 5)["B/USDT"] == (3, 3)
    # A la cloture du jour 7, et pas avant, B devient la plus faible.
    assert entier.rangs_a(8 * JOUR_MS, 5)["B/USDT"] == (1, 3)

    for n_jours in (7, 8, 9):
        tronque = _classement_croise(n_jours)
        ts = n_jours * JOUR_MS + MINUTE_MS
        assert tronque.jours_clos_avant(ts) == entier.jours_clos_avant(ts) == n_jours
        assert tronque.rangs_a(ts, 5) == entier.rangs_a(ts, 5)
        for pair in UNIVERS_CROISE:
            assert (tronque.est_parmi(pair, ts, 5, 1, "faible")
                    is entier.est_parmi(pair, ts, 5, 1, "faible"))


def test_le_rendement_classe_se_mesure_contre_la_borne_J_MOINS_L():
    """Recalcul a la main, sur un marche ou un decalage d'UN JOUR de la borne
    basse INVERSE le classement.

    Au jour 7, lookback 5 : la borne est le jour 2. X y cote 100 et cloture le
    jour 7 a 100 — rendement nul, rang 1. Y cote 100 au jour 2 et 105 au jour 7
    — +5 %, rang 2. Mesuree contre le jour 3 (l'erreur d'un cran), X ferait
    +11,1 % et le podium serait exactement l'inverse.
    """
    x = _paire("X/USDT", [100.0, 100.0, 100.0, 90.0, 95.0, 95.0, 95.0, 100.0, 100.0, 100.0])
    y = _paire("Y/USDT", [100.0, 100.0, 100.0, 100.0, 100.0, 100.0, 100.0, 105.0, 105.0, 105.0])
    cl = construire_classement(_marche([x, y]), ["X/USDT", "Y/USDT"], 0, 10 * JOUR_MS,
                               frozenset({5}))
    assert cl.rangs_a(8 * JOUR_MS + MINUTE_MS, 5) == {"X/USDT": (1, 2), "Y/USDT": (2, 2)}


def test_une_paire_muette_a_une_borne_est_absente_du_classement_du_jour():
    """B sans cotation vivante au jour 2 : absente du classement du jour 7
    (dont la borne basse EST le jour 2), effectif reduit a 2, les autres rangs
    resserres. Jamais un rendement fabrique contre sa derniere cotation vivante
    — l'indice fait ce report parce qu'il moyenne ; un classement, lui, compare,
    et comparer un rendement 5 j a un rendement 6 j n'est plus un classement.
    """
    a = _paire("A/USDT", [100 * 1.02 ** i for i in range(10)])
    b = _paire("B/USDT", [100.0] * 10)
    c = _paire("C/USDT", [100 * 0.98 ** i for i in range(10)])
    b.volume[2] = 0.0
    paires = ["A/USDT", "B/USDT", "C/USDT"]
    cl = construire_classement(_marche([a, b, c]), paires, 0, 10 * JOUR_MS, frozenset({5}))

    jour_7 = cl.rangs_a(8 * JOUR_MS + MINUTE_MS, 5)
    assert "B/USDT" not in jour_7
    assert jour_7 == {"C/USDT": (1, 2), "A/USDT": (2, 2)}
    assert cl.est_parmi("B/USDT", 8 * JOUR_MS + MINUTE_MS, 5, 1, "faible") is False
    # Jour 8 : la borne basse est le jour 3, ou B cote — elle revient, effectif 3.
    assert cl.rangs_a(9 * JOUR_MS + MINUTE_MS, 5) == {
        "C/USDT": (1, 3), "B/USDT": (2, 3), "A/USDT": (3, 3)}


def test_un_effectif_sous_2B_leve_a_la_lecture():
    """3 paires classables, bornes = 2 : un podium de 2 sur 3 classees serait un
    hasard, pas une selection. La levee NOMME le jour, sinon le rapport de panne
    ne dirait pas ou l'univers s'est vide."""
    marche, paires = _trois_paires_10j()
    cl = construire_classement(marche, paires, 0, 10 * JOUR_MS, frozenset({5}))
    ts = 8 * JOUR_MS + MINUTE_MS
    assert cl.est_parmi("C/USDT", ts, 5, 1, "faible") is True     # 3 >= 2 x 1 : lisible
    with pytest.raises(ValueError, match="effectif 3 au jour 7"):
        cl.est_parmi("C/USDT", ts, 5, 2, "faible")


def test_les_egalites_se_departagent_par_l_ordre_de_l_univers():
    """Deux paires au MEME rendement glissant : celle qui vient plus tot dans
    `paires` — l'univers du fold, ordonne par volume du train — prend le rang le
    plus faible. Prouve dans les DEUX sens : sans le second appel, un tri stable
    sur le nom des paires passerait le test."""
    a = _paire("A/USDT", [100.0] * 10)
    b = _paire("B/USDT", [200.0] * 10)          # niveau different, rendement identique : 0
    c = _paire("C/USDT", [100 * 0.98 ** i for i in range(10)])
    marche = _marche([a, b, c])
    ts = 8 * JOUR_MS + MINUTE_MS

    def rangs(univers):
        return construire_classement(marche, univers, 0, 10 * JOUR_MS,
                                     frozenset({5})).rangs_a(ts, 5)

    dans_l_ordre = rangs(["A/USDT", "B/USDT", "C/USDT"])
    inverse = rangs(["B/USDT", "A/USDT", "C/USDT"])
    assert dans_l_ordre["A/USDT"] == (2, 3) and dans_l_ordre["B/USDT"] == (3, 3)
    assert inverse["B/USDT"] == (2, 3) and inverse["A/USDT"] == (3, 3)
    assert dans_l_ordre["C/USDT"] == inverse["C/USDT"] == (1, 3)


def test_un_jour_sans_aucun_classement_leve_a_la_construction():
    """Aucune paire ne cote au jour 0 : le jour 5 (borne basse = jour 0) n'a
    aucun rendement glissant a classer. Un classement vide se lirait « personne
    n'est elu » alors que c'est la donnee qui manque — il leve, et nomme le
    jour."""
    a = _paire("A/USDT", [100 * 1.02 ** i for i in range(10)])
    b = _paire("B/USDT", [100.0] * 10)
    a.volume[0] = 0.0
    b.volume[0] = 0.0
    with pytest.raises(ValueError, match="aucune paire classable au jour 5"):
        construire_classement(_marche([a, b]), ["A/USDT", "B/USDT"], 0, 10 * JOUR_MS,
                              frozenset({5}))


def test_un_lookback_jamais_construit_leve_plutot_que_d_en_servir_un_autre():
    """Lire un lookback absent doit lever : servir le plus proche construit
    ferait tirer `faible_20` sur un classement a 5 jours."""
    marche, paires = _trois_paires_10j()
    cl = construire_classement(marche, paires, 0, 10 * JOUR_MS, frozenset({5}))
    with pytest.raises(ValueError, match="lookback"):
        cl.rangs_a(8 * JOUR_MS + MINUTE_MS, 3)
    with pytest.raises(ValueError, match="lookback"):
        cl.est_parmi("A/USDT", 8 * JOUR_MS + MINUTE_MS, 3, 1, "faible")


def test_un_jour_sans_assez_d_historique_pour_le_lookback_leve_a_la_lecture():
    """Au jour 3, un rendement glissant 5 j n'existe pas. Il leve — un rang
    rendu sur un historique plus court que la fenetre annoncee mesurerait autre
    chose que ce que le nom du signal declare."""
    marche, paires = _trois_paires_10j()
    cl = construire_classement(marche, paires, 0, 10 * JOUR_MS, frozenset({5}))
    with pytest.raises(ValueError, match="jour 3"):
        cl.rangs_a(4 * JOUR_MS + MINUTE_MS, 5)
    with pytest.raises(ValueError, match="aucun jour clos"):
        cl.rangs_a(0, 5)


def test_une_fenetre_plus_courte_que_le_lookback_leve_a_la_construction():
    """6 jours de fenetre pour un lookback de 20 : aucun jour ne serait
    classable, et le classement serait muet sans jamais le dire."""
    marche, paires = _trois_paires_10j()
    with pytest.raises(ValueError, match="20"):
        construire_classement(marche, paires, 0, 6 * JOUR_MS, frozenset({5, 20}))
    with pytest.raises(ValueError, match="lookback"):
        construire_classement(marche, paires, 0, 10 * JOUR_MS, frozenset())
    with pytest.raises(ValueError, match="paire"):
        construire_classement(marche, [], 0, 10 * JOUR_MS, frozenset({5}))


def test_les_rangs_rendus_sont_une_copie_du_classement_stocke():
    """`rangs_a` rend une COPIE : le classement du fold est lu par toutes les
    paires a chaque barre, et un appelant qui le viderait par megarde
    changerait silencieusement les decisions des paires suivantes."""
    marche, paires = _trois_paires_10j()
    cl = construire_classement(marche, paires, 0, 10 * JOUR_MS, frozenset({5}))
    ts = 8 * JOUR_MS + MINUTE_MS
    rangs = cl.rangs_a(ts, 5)
    rangs.clear()
    assert cl.rangs_a(ts, 5)["C/USDT"] == (1, 3)


def test_les_trois_lookbacks_se_construisent_ensemble_et_se_lisent_separement():
    """UN classement, plusieurs fenetres : les six signaux du jeu partagent
    l'objet, chacun lisant SA fenetre. Un lookback plus long classe sur un
    intervalle plus large, donc pas forcement dans le meme ordre."""
    marche, paires = _trois_paires_10j()
    cl = construire_classement(marche, paires, 0, 10 * JOUR_MS, frozenset({5, 8}))
    ts = 9 * JOUR_MS + MINUTE_MS
    assert cl.rangs_a(ts, 5)["C/USDT"] == (1, 3)
    assert cl.rangs_a(ts, 8)["C/USDT"] == (1, 3)
    assert cl.rangs_a(ts, 8)["A/USDT"] == (3, 3)


def test_le_classement_ne_retient_rien_du_marche_charge():
    """Le classement survit a la fabrique du fold : s'il retenait une vue numpy,
    il retiendrait le marche entier (~100 Mo) pendant toute la campagne."""
    marche, paires = _trois_paires_10j()
    cl = construire_classement(marche, paires, 0, 10 * JOUR_MS, frozenset({5}))
    assert isinstance(cl.jours_fin_ms, np.ndarray)
    assert cl.jours_fin_ms.base is None, "le classement retient une VUE du marche"
