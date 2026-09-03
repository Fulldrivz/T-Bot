import numpy as np
import pytest

from tbot.data.colonnes import PaireColonnes
from tbot.strategie.signaux import CreuxDeMarche, SommetDeMarche
from tbot.validation.folds import JOUR_MS
from tests.strategie.test_indice import _marche, _paire

MINUTE_MS = 60_000


def _vue_neutre() -> PaireColonnes:
    ts = np.arange(40, dtype=np.int64) * MINUTE_MS
    c = np.full(40, 100.0)
    return PaireColonnes("X/USDT", ts, c, c, c, c, np.full(40, 10.0))


def _indice_en_v():
    from tbot.strategie.indice import construire_indice
    closes = [100.0, 98.0, 96.0, 94.0, 92.0, 95.0, 97.0, 99.0, 101.0, 103.0]
    a = _paire("A/USDT", closes)
    return construire_indice(_marche([a]), ["A/USDT"], 0, 10 * JOUR_MS)


def test_creux_tire_au_record_bas_et_pas_ailleurs():
    signal = CreuxDeMarche(_indice_en_v(), fenetre_jours=5)
    assert signal.nom == "creux_de_marche"
    assert signal.tire(_vue_neutre(), 5 * JOUR_MS + MINUTE_MS) is True     # jour 4 clos : creux
    assert signal.tire(_vue_neutre(), 9 * JOUR_MS + MINUTE_MS) is False    # remontee


def test_sommet_est_le_miroir_exact():
    signal = SommetDeMarche(_indice_en_v(), fenetre_jours=5)
    assert signal.nom == "sommet_de_marche"
    assert signal.tire(_vue_neutre(), 5 * JOUR_MS + MINUTE_MS) is False
    assert signal.tire(_vue_neutre(), 9 * JOUR_MS + MINUTE_MS) is True


def test_les_signaux_d_indice_ignorent_la_paire_interrogee():
    """Le signal est de niveau MARCHE : la meme reponse quelle que soit la vue."""
    signal = CreuxDeMarche(_indice_en_v(), fenetre_jours=5)
    autre = _vue_neutre()
    ts = 5 * JOUR_MS + MINUTE_MS
    assert signal.tire(_vue_neutre(), ts) == signal.tire(autre, ts)


def test_le_signal_est_deterministe_et_pur():
    signal = CreuxDeMarche(_indice_en_v(), fenetre_jours=5)
    ts = 5 * JOUR_MS + MINUTE_MS
    assert [signal.tire(_vue_neutre(), ts) for _ in range(3)] == [True, True, True]


def test_decisions_identiques_a_serie_tronquee_et_entiere():
    """LE verrou d'etancheite : tronquer l'indice au present ne change AUCUNE
    decision passee — donc aucune decision ne lisait le futur."""
    from tbot.strategie.indice import IndiceDeMarche
    entier = _indice_en_v()
    for n_jours in range(5, 10):
        tronque = IndiceDeMarche(
            entier.debut_ms, entier.jours_fin_ms[:n_jours], entier.valeurs[:n_jours]
        )
        ts = n_jours * JOUR_MS + MINUTE_MS
        for cls in (CreuxDeMarche, SommetDeMarche):
            assert cls(entier, 5).tire(_vue_neutre(), ts) == \
                cls(tronque, 5).tire(_vue_neutre(), ts)


def _vue_de(nom: str) -> PaireColonnes:
    """Une vue nue portant le NOM de la paire : c'est tout ce qu'un signal
    transversal lit d'elle — son rang, lui, vit dans le classement du fold."""
    ts = np.arange(40, dtype=np.int64) * MINUTE_MS
    c = np.full(40, 100.0)
    return PaireColonnes(nom, ts, c, c, c, c, np.full(40, 10.0))


CLOSES_TRANSVERSAUX = {
    "A/USDT": [100 * 1.02 ** i for i in range(10)],     # la plus FORTE
    "B/USDT": [100.0] * 10,
    "C/USDT": [100 * 0.98 ** i for i in range(10)],     # la plus FAIBLE
}
UNIVERS_TRANSVERSAL = ["A/USDT", "B/USDT", "C/USDT"]


def _classement(n_jours: int = 10):
    from tbot.strategie.classement import construire_classement
    marche = _marche([_paire(p, c[:n_jours]) for p, c in CLOSES_TRANSVERSAUX.items()])
    return construire_classement(marche, UNIVERS_TRANSVERSAL, 0, n_jours * JOUR_MS,
                                 frozenset({5}))


def _selection(extremite: str, bornes: int = 1):
    from tbot.strategie.signaux import SelectionTransversale
    return SelectionTransversale(_classement(), 5, bornes, extremite, f"{extremite}_5")


def test_la_selection_tire_pour_ses_elues_et_pour_elles_seules():
    """`tire` EST `est_parmi` : la paire est elue ce jour-la, ou elle ne l'est
    pas. Le classement est l'allocation — le moteur sert les paires dans l'ordre
    de volume et prend les k premieres qui tirent, donc les creneaux de `k_max`
    vont exactement aux elues, sans que le moteur soit touche."""
    faible = _selection("faible")
    ts = 8 * JOUR_MS + MINUTE_MS
    assert faible.nom == "faible_5"
    assert faible.tire(_vue_de("C/USDT"), ts) is True
    assert faible.tire(_vue_de("B/USDT"), ts) is False
    assert faible.tire(_vue_de("A/USDT"), ts) is False


def test_les_deux_extremites_sont_des_miroirs_exacts():
    """Le controle du jeu : si la FORCE gagne, le momentum transversal regne et
    la mesure l'aura dit. Aucune paire ne peut etre elue des deux cotes a la
    fois tant que l'effectif depasse 2 x bornes."""
    faible, fort = _selection("faible"), _selection("fort")
    ts = 8 * JOUR_MS + MINUTE_MS
    for pair in UNIVERS_TRANSVERSAL:
        vue = _vue_de(pair)
        assert not (faible.tire(vue, ts) and fort.tire(vue, ts))
    assert fort.tire(_vue_de("A/USDT"), ts) is True
    assert fort.tire(_vue_de("C/USDT"), ts) is False


def test_la_selection_lit_LA_paire_interrogee_contrairement_aux_signaux_d_indice():
    """Un signal d'indice rend la meme reponse quelle que soit la vue ; un signal
    transversal, non — c'est toute la difference entre « quand » et « quelle
    paire », et c'est ce qui fait de cette famille une hypothese nouvelle."""
    faible = _selection("faible")
    ts = 8 * JOUR_MS + MINUTE_MS
    assert faible.tire(_vue_de("C/USDT"), ts) != faible.tire(_vue_de("A/USDT"), ts)


def test_la_selection_est_deterministe_et_pure():
    faible = _selection("faible")
    ts = 8 * JOUR_MS + MINUTE_MS
    assert [faible.tire(_vue_de("C/USDT"), ts) for _ in range(3)] == [True, True, True]


def test_un_effectif_sous_2B_leve_au_lieu_d_elire_presque_tout_l_univers():
    """3 paires classees, bornes = 2 : le podium designerait deux tiers de
    l'univers. Le signal LEVE plutot que de tirer sur presque tout."""
    with pytest.raises(ValueError, match="effectif 3 au jour 7"):
        _selection("faible", bornes=2).tire(_vue_de("C/USDT"), 8 * JOUR_MS + MINUTE_MS)


def test_decisions_de_selection_identiques_a_marche_tronque_et_entier():
    """LE verrou d'etancheite, porte au classement : tronquer le marche au
    present ne change AUCUNE decision passee — donc aucune decision ne lisait le
    futur."""
    from tbot.strategie.signaux import SelectionTransversale
    for n_jours in (7, 8, 9):
        ts = n_jours * JOUR_MS + MINUTE_MS
        for extremite in ("faible", "fort"):
            entier = SelectionTransversale(_classement(), 5, 1, extremite, "x")
            tronque = SelectionTransversale(_classement(n_jours), 5, 1, extremite, "x")
            for pair in UNIVERS_TRANSVERSAL:
                assert entier.tire(_vue_de(pair), ts) is tronque.tire(_vue_de(pair), ts)


def _vue_avec_chute(pct: float, n: int = 60) -> PaireColonnes:
    """n minutes plates puis une chute de `pct` sur les 30 dernieres (ou moins si n < 30)."""
    closes = np.full(n, 100.0)
    m = min(30, n)
    closes[-m:] = np.linspace(100.0, 100.0 * (1.0 + pct), m)
    ts = np.arange(n, dtype=np.int64) * MINUTE_MS
    return PaireColonnes("X/USDT", ts, closes, closes, closes, closes, np.full(n, 10.0))


def test_fade_tire_sous_le_seuil_et_pas_au_dessus():
    from tbot.strategie.signaux import FadeDeSpike
    signal = FadeDeSpike({"X/USDT": -0.03})
    assert signal.tire(_vue_avec_chute(-0.05), 60 * MINUTE_MS) is True
    assert signal.tire(_vue_avec_chute(-0.01), 60 * MINUTE_MS) is False


def test_fade_ignore_les_bougies_mortes_dans_son_lookback():
    from tbot.strategie.signaux import FadeDeSpike
    vue = _vue_avec_chute(-0.05)
    vue.volume[-15:] = 0.0        # la moitie de la chute est portee par des mortes
    # Les 30 derniers closes VIVANTS ne chutent que de ~ -2.4 % : sous -3 % ? Non.
    signal = FadeDeSpike({"X/USDT": -0.03})
    assert signal.tire(vue, 60 * MINUTE_MS) is False


def test_fade_sans_seuil_pour_la_paire_leve():
    from tbot.strategie.signaux import FadeDeSpike
    with pytest.raises(KeyError):
        FadeDeSpike({}).tire(_vue_avec_chute(-0.05), 60 * MINUTE_MS)


def test_fade_avec_moins_de_31_vivantes_leve():
    from tbot.strategie.signaux import FadeDeSpike
    vue = _vue_avec_chute(-0.05, n=20)
    with pytest.raises(ValueError, match="31"):
        FadeDeSpike({"X/USDT": -0.03}).tire(vue, 20 * MINUTE_MS)


def test_saisonnalite_tire_aux_heures_favorables_seulement():
    from tbot.strategie.signaux import Saisonnalite
    signal = Saisonnalite(frozenset({3, 7, 21}))
    vue = _vue_neutre()
    ts_h3 = 3 * 3_600_000 + 5 * MINUTE_MS
    ts_h4 = 4 * 3_600_000 + 5 * MINUTE_MS
    assert signal.tire(vue, ts_h3) is True
    assert signal.tire(vue, ts_h4) is False


def test_saisonnalite_sans_heure_leve():
    from tbot.strategie.signaux import Saisonnalite
    with pytest.raises(ValueError, match="heure"):
        Saisonnalite(frozenset())


def test_creux_partiel_tire_pres_du_bas_et_pas_loin():
    """Le declencheur CONTINU du creux : l'indice cloture a moins de `seuil`
    au-dessus de son plus-bas de la fenetre. Au voisinage du creux il tire, en
    haut de la remontee il ne tire pas."""
    from tbot.strategie.signaux import CreuxPartiel
    signal = CreuxPartiel(_indice_en_v(), fenetre_jours=5, seuil=0.05)
    assert signal.nom == "creux_partiel"
    assert signal.tire(_vue_neutre(), 5 * JOUR_MS + MINUTE_MS) is True    # au creux : 0.0
    assert signal.tire(_vue_neutre(), 6 * JOUR_MS + MINUTE_MS) is True    # 3,26 % au-dessus
    assert signal.tire(_vue_neutre(), 9 * JOUR_MS + MINUTE_MS) is False   # 9,78 % au-dessus


def test_creux_partiel_ouvre_STRICTEMENT_plus_de_jours_que_le_record():
    """Sa raison d'etre : plus de jours declencheurs, sans diluer la regle. Tout
    jour de record de bas est un jour de creux partiel ; l'inverse est faux des
    que le seuil est positif. Si l'inclusion n'etait pas stricte, le signal
    n'ajouterait rien a `creux_de_marche` et la passe n°2 mesurerait un doublon."""
    from tbot.strategie.signaux import CreuxPartiel
    indice = _indice_en_v()
    partiel = CreuxPartiel(indice, fenetre_jours=5, seuil=0.05)
    record = CreuxDeMarche(indice, fenetre_jours=5)
    jours = [j * JOUR_MS + MINUTE_MS for j in range(5, 10)]
    tirs_partiel = {ts for ts in jours if partiel.tire(_vue_neutre(), ts)}
    tirs_record = {ts for ts in jours if record.tire(_vue_neutre(), ts)}
    assert tirs_record < tirs_partiel


def test_le_seuil_est_atteint_INCLUSIVEMENT_des_deux_cotes():
    """`<=` pour la proximite, `>=` pour la profondeur : a seuil exactement
    egal a la mesure, le signal tire. Un `<` strict rendrait le p10 muet sur le
    jour meme qui l'a defini."""
    from tbot.strategie.signaux import CreuxPartiel, Profondeur
    indice = _indice_en_v()
    ts = 6 * JOUR_MS + MINUTE_MS
    proximite, drawdown = indice.proximite_du_bas_a(ts, 5), indice.drawdown_a(ts, 5)
    assert CreuxPartiel(indice, 5, proximite).tire(_vue_neutre(), ts) is True
    assert Profondeur(indice, 5, drawdown).tire(_vue_neutre(), ts) is True


def test_profondeur_tire_en_solde_et_pas_au_sommet():
    """Le drawdown depuis le plus-haut de la fenetre depasse le seuil -> entrer.
    Au creux du V il est de 8 %, au sommet de la remontee il est nul."""
    from tbot.strategie.signaux import Profondeur
    signal = Profondeur(_indice_en_v(), fenetre_jours=5, seuil=0.05)
    assert signal.nom == "profondeur"
    assert signal.tire(_vue_neutre(), 5 * JOUR_MS + MINUTE_MS) is True    # 8 % sous le haut
    assert signal.tire(_vue_neutre(), 9 * JOUR_MS + MINUTE_MS) is False   # au plus-haut : 0.0


def test_les_nouveaux_signaux_ignorent_la_paire_interrogee_et_sont_purs():
    """Comme les deux anciens : signaux de niveau MARCHE, deterministes."""
    from tbot.strategie.signaux import CreuxPartiel, Profondeur
    ts = 5 * JOUR_MS + MINUTE_MS
    for signal, attendu in ((CreuxPartiel(_indice_en_v(), 5, 0.05), True),
                            (Profondeur(_indice_en_v(), 5, 0.05), True)):
        assert [signal.tire(_vue_neutre(), ts) for _ in range(3)] == [attendu] * 3
        assert signal.tire(_vue_avec_chute(-0.05), ts) is attendu


def test_les_nouveaux_signaux_passent_le_verrou_tronque_entier():
    """LE verrou d'etancheite, etendu aux QUATRE noms de la famille elargie :
    tronquer l'indice au present ne change AUCUNE decision passee."""
    from tbot.strategie.indice import IndiceDeMarche
    from tbot.strategie.signaux import CreuxPartiel, Profondeur
    entier = _indice_en_v()
    for n_jours in range(5, 10):
        tronque = IndiceDeMarche(
            entier.debut_ms, entier.jours_fin_ms[:n_jours], entier.valeurs[:n_jours]
        )
        ts = n_jours * JOUR_MS + MINUTE_MS
        for construire in (lambda i: CreuxDeMarche(i, 5, nom="creux_40"),
                           lambda i: CreuxDeMarche(i, 5, nom="creux_20"),
                           lambda i: CreuxPartiel(i, 5, 0.05),
                           lambda i: Profondeur(i, 5, 0.05)):
            assert construire(entier).tire(_vue_neutre(), ts) == \
                construire(tronque).tire(_vue_neutre(), ts)


def test_un_creux_de_marche_peut_porter_un_autre_nom_sans_changer_de_regle():
    """`creux_40` et `creux_20` sont des PARAMETRAGES nommes de `CreuxDeMarche`,
    pas des classes nouvelles : le nom voyage jusqu'au motif d'entree du ledger,
    la regle ne bouge pas."""
    indice = _indice_en_v()
    ts = 5 * JOUR_MS + MINUTE_MS
    nomme = CreuxDeMarche(indice, 5, nom="creux_40")
    assert nomme.nom == "creux_40"
    assert nomme.tire(_vue_neutre(), ts) == CreuxDeMarche(indice, 5).tire(_vue_neutre(), ts)


def test_le_tuple_des_noms_porte_les_quatorze_signaux_armables():
    """`NOMS_SIGNAUX` est ce que `--signal` et `fabrique_du_fold` acceptent. Les
    huit anciens gardent leur nom EXACT : les passes n°1 et n°2 et le registre
    doivent rester relisibles. Les six derniers sont la famille transversale du
    §2 de SP7, DECLAREE avant toute mesure."""
    from tbot.strategie.signaux import NOMS_SIGNAUX
    assert NOMS_SIGNAUX == ("creux_de_marche", "sommet_de_marche", "fade_de_spike",
                            "saisonnalite", "creux_40", "creux_20", "creux_partiel",
                            "profondeur", "faible_5", "faible_10", "faible_20",
                            "fort_5", "fort_10", "fort_20")


def test_les_six_transversaux_vont_par_paires_de_miroirs():
    """Chaque fenetre declaree porte SES DEUX directions. Retirer `fort_10` ne
    casserait rien d'observable — la passe tournerait, plus vite meme — mais
    « faible_10 gagne » n'aurait plus de refutateur a sa propre fenetre."""
    from tbot.strategie.signaux import NOMS_SIGNAUX
    fenetres = sorted(int(n.removeprefix("faible_")) for n in NOMS_SIGNAUX
                      if n.startswith("faible_"))
    assert fenetres == [5, 10, 20]
    for fenetre in fenetres:
        assert f"fort_{fenetre}" in NOMS_SIGNAUX, "un miroir manque a sa fenetre"
