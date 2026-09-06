"""Les constantes GELEES de la spec, epinglees verbatim.

Ces nombres sont les plus porteurs du lot : ils sont geles AVANT toute mesure, et
c'est ce gel qui fait qu'un « non » est un resultat plutot qu'un reglage. Ils
n'etaient pourtant asseres nulle part. Les tests du critere n'utilisaient que des
litteraux ENCADRANTS — edge 0.3 doit echouer et 0.9 passer, mediane 10 echouer et
40 passer, concentration 0.35 echouer et 0.10 passer — ce qui borne les seuils
dans des intervalles larges : (0.3 ; 0.9], (10 ; 40], [0.10 ; 0.35).

Mesure de la vague finale : sous mutation `EDGE_MINIMAL_PCT` 0.5 -> 0.31 et
`TRADES_MINIMUM_MEDIAN` 30 -> 14, la suite ENTIERE restait verte — et le verdict
de la passe reelle basculait d'ABSTENTION a « GAGNANT : creux_de_marche ». Sous
mutation du defaut `k` de `heures_favorables` 3 -> 24, la saisonnalite tirait
24 h sur 24, cessant d'etre un signal de seance, et la suite restait verte elle
aussi. Une derive de constante gelee doit MORDRE, pas passer.

SP9 amende UNE de ces barres et une seule : la barre de frequence
(`TRADES_MINIMUM_MEDIAN = 30`) est REMPLACEE par sa raison d'etre, la puissance.
Le diff de ces epinglages EST le pre-enregistrement de l'amendement — c'est
pour cela qu'on ne le retire pas en silence : l'ancienne constante doit avoir
DISPARU, et le test l'exige explicitement. Les deux autres barres de la passe
(edge 0,5 %/trade, concentration 0,20) et TOUTES les barres de la campagne ne
bougent pas.

L'egalite est verbatim, jamais un encadrement : c'est le point du test. Les
defauts de signature sont lus par `inspect`, parce que c'est le defaut lui-meme
qu'une mutation deplace.
"""

import inspect

import pytest

from scripts import armement_signaux, jeu_de_passe, lancer_campagne, mesurer_signaux
from tbot.strategie import seuils
from tbot.strategie.seuils import (
    heures_favorables,
    seuil_profondeur,
    seuil_proximite,
    seuil_spike,
)
from tbot.strategie.signaux import NOMS_SIGNAUX
from tbot.validation import campagne
from tbot.validation.verdict import PUISSANCE_DEFAUT


def defaut(fonction, parametre: str):
    """Le defaut declare d'un parametre. Leve s'il n'en a pas : un parametre
    devenu obligatoire n'est pas « un defaut inchange »."""
    valeur = inspect.signature(fonction).parameters[parametre].default
    if valeur is inspect.Parameter.empty:
        raise ValueError(f"{fonction.__name__}({parametre}) n'a plus de defaut")
    return valeur


def test_les_deux_barres_INCHANGEES_du_critere_de_lancement():
    """§6 : edge net train >= 0,5 %/trade, concentration <= 20 %. Ces deux-la ne
    bougent PAS — l'amendement de SP9 ne touche que la troisieme.

    La derive qui passait la suite est exactement celle qui transforme
    l'abstention reelle (+0,311 %/trade) en GAGNANT : relacher l'edge a 0,31
    suffirait a lui seul."""
    assert mesurer_signaux.EDGE_MINIMAL_PCT == 0.5
    assert mesurer_signaux.CONCENTRATION_MAX == 0.20


def test_la_barre_de_frequence_a_DISPARU_au_profit_de_la_puissance():
    """L'amendement pre-enregistre de SP9, epingle par son ABSENCE.

    « mediane >= 30 trades/fold » etait une heuristique de puissance : elle
    garantissait assez de tirages pour qu'un PETIT edge soit detectable. Elle est
    remplacee par la puissance elle-meme — `EMD(sigma du couple, n, alpha) <=
    edge`. La laisser vivre a cote de la nouvelle porte laisserait deux barres
    coexister sans qu'on sache laquelle a recale quoi ; ce test exige donc que la
    constante ait disparu, et il MORD si quelqu'un la remet.

    Ce diff est le pre-enregistrement visible : il est ecrit AVANT la campagne 1,
    la seule mesure qui compte, sur des donnees jamais vues.
    """
    assert not hasattr(mesurer_signaux, "TRADES_MINIMUM_MEDIAN")
    assert "trades_minimum_median" not in mesurer_signaux.critere_de(0.00625)


def test_le_critere_publie_est_exactement_le_critere_applique():
    """Source unique : le dictionnaire imprime au tableau EST celui que
    `passe_le_critere` oppose. Un tableau qui annoncerait une autre barre que
    celle appliquee serait un faux.

    Il n'est plus une CONSTANTE : la porte de puissance depend de l'alpha
    disponible au registre, donc du nombre de crans deja payes. Le critere est
    donc une FONCTION de cet alpha, et le livrable imprime l'alpha qu'il a
    reellement oppose."""
    assert mesurer_signaux.critere_de(0.00625) == {
        "edge_minimal_pct": 0.5,
        "alpha": 0.00625,
        "puissance": PUISSANCE_DEFAUT,
        "concentration_max": 0.20,
    }
    assert PUISSANCE_DEFAUT == 0.80
    assert mesurer_signaux.critere_de(0.0125)["alpha"] == 0.0125


def test_le_cout_aller_retour_de_la_passe_est_le_plancher_de_la_spec():
    """S1.3 : 2 x 10 bps de frais + 7 bps de spread = 0,27 % l'aller-retour. A
    5 bps la campagne facturait le spread median NU et perdait la marge de
    slippage que la spec avait ajoutee pour proteger la barre."""
    assert mesurer_signaux.SPREAD_BPS_PASSE == 7.0
    assert mesurer_signaux.GEOMETRIE["spread_bps"] == 7.0


def test_le_seuil_de_spike_est_le_p01_sur_mille_observations_au_moins():
    """S6.2 : p01 des rendements 30 min VIVANTS, et pas moins de 1000
    observations pour un percentile honnete — c'est ce plancher qui a ecarte
    BERA/USDT (722) plutot que de lui inventer un seuil."""
    assert defaut(seuil_spike, "percentile") == 1.0
    assert defaut(seuil_spike, "minimum_obs") == 1000


def test_la_saisonnalite_retient_TROIS_heures_et_pas_le_cadran_entier():
    """§4 : top-3 des heures UTC. A k = 24 la saisonnalite tire 24 h sur 24,
    c'est-a-dire cesse d'etre un signal de seance ; a k = 1 elle devient muette.
    Les deux derives passaient la suite entiere."""
    assert defaut(heures_favorables, "k") == 3


def test_la_fenetre_de_record_vaut_soixante_jours_des_deux_cotes():
    """Le signal MESURE doit etre le signal DEPLOYABLE. Mesurer a 60 et armer a
    90 deployait un signal strictement plus rare que celui qui aurait franchi la
    barre de frequence (37 jours ouverts sur 450 contre 30)."""
    assert mesurer_signaux.FENETRE_RECORD_PASSE_JOURS == 60
    assert lancer_campagne.FENETRE_RECORD_JOURS == 60
    assert mesurer_signaux.GEOMETRIE["fenetre_record_jours"] == 60


def test_le_regime_de_capacite_vaut_trois_positions_simultanees():
    """`k_max` decide QUI est trade : les paires sont servies dans l'ordre de
    volume et la capacite s'epuise au 3e creneau. Le regime de la comparaison
    doit etre celui du deploiement, sinon la selection ne vaut rien."""
    assert mesurer_signaux.K_MAX_PASSE == 3
    assert mesurer_signaux.GEOMETRIE["k_max"] == 3
    assert defaut(campagne.executer, "k_max") == 3


def test_la_geometrie_du_pseudo_fold_est_celle_qui_a_ete_gelee():
    """60 j de seuils, 1 j de purge — la purge excede l'horizon maximal de 12 h
    de la grille. Raccourcir la fenetre de seuils reviendrait a choisir la
    geometrie apres avoir vu les donnees."""
    assert mesurer_signaux.SEUILS_JOURS == 60
    assert mesurer_signaux.PURGE_JOURS == 1


def test_les_percentiles_de_la_passe_2_sont_ceux_de_la_spec():
    """§2 : `creux_partiel` = p10 de `valeur/min_60j - 1`, `profondeur` = p75 des
    drawdowns. A p50 le « creux partiel » tirerait un jour sur deux et cesserait
    d'etre un creux ; a p25 la « profondeur » tirerait hors des soldes. Les deux
    derives laissent la suite entiere verte si le defaut n'est pas asserte."""
    assert defaut(seuil_proximite, "percentile") == 10.0
    assert defaut(seuil_profondeur, "percentile") == 75.0


def test_le_minimum_d_observations_d_un_seuil_d_indice_vaut_trente_jours():
    """§3 : « minimum d'observations exige (>= 30 jours clos, sinon leve) ». Sous
    ce plancher, un percentile est du bruit — et un seuil de bruit arme un signal
    que personne n'a mesure."""
    assert defaut(seuil_proximite, "minimum_jours") == 30
    assert defaut(seuil_profondeur, "minimum_jours") == 30


def test_la_fenetre_de_reference_tient_DANS_la_fenetre_de_seuils_de_la_passe():
    """L'arithmetique qui fixe cette fenetre — et la seule raison qu'elle ne
    vaille pas les 60 j du §2 de la spec.

    La passe estime ses seuils sur `SEUILS_JOURS` = 60 jours de train (geometrie
    gelee), et une fenetre de reference de W jours mange les W premiers : il ne
    reste que `60 - W` jours mesurables. A W = 60 il en reste ZERO — mesure sur
    la passe synthetique : « 0 jour(s) mesurable(s) entre 0 et 5184000000 », la
    passe entiere mourait en garde. Le plancher de 30 observations impose donc
    W <= 30, et 20 est la plus longue fenetre DEJA declaree au §2 (20 / 40 / 60)
    qui le respecte.

    Ce test est la disclosure de cette contrainte : remettre 60 le fait echouer
    AVANT que la passe ne meure sur les donnees reelles, et allonger
    `SEUILS_JOURS` sans rien d'autre le fait echouer aussi."""
    assert seuils.FENETRE_REFERENCE_JOURS == 20
    mesurables = mesurer_signaux.SEUILS_JOURS - seuils.FENETRE_REFERENCE_JOURS
    assert mesurables >= defaut(seuil_proximite, "minimum_jours")
    assert mesurables >= defaut(seuil_profondeur, "minimum_jours")


def test_la_fenetre_d_ESTIMATION_du_seuil_est_celle_du_train_de_la_passe():
    """LE SEUIL DEPLOYE DOIT ETRE LE SEUIL MESURE — le ruling « mesurable =
    deployable » de SP4-W4, applique aux seuils comme il l'a ete au R du record.

    L'echantillon d'un seuil d'indice est borne aux 60 DERNIERS jours du train
    recu. Sans cette borne, la fenetre d'estimation serait celle de l'appelant :
    60 j pour le pseudo-fold de la passe, 90 pour une campagne — deux
    distributions, deux seuils, et le signal arme porterait un nombre que la
    passe n'a jamais mesure. A 90 la mutation ne casse rien d'observable en
    passe (le train n'y fait que 60 j) : elle ne se verrait qu'en campagne, une
    fois l'alpha consomme. C'est pourquoi elle est epinglee ici.
    """
    assert seuils.FENETRE_ESTIMATION_JOURS == 60
    assert seuils.FENETRE_ESTIMATION_JOURS == mesurer_signaux.SEUILS_JOURS


def test_les_fenetres_des_creux_raccourcis_sont_vingt_et_quarante():
    """§2 : `creux_40` et `creux_20`. Une derive de 40 vers 45 ne casserait rien
    d'observable — le signal tirerait simplement un peu moins souvent — mais le
    tableau annoncerait une fenetre que la mesure n'a pas portee."""
    assert armement_signaux.FENETRES_DE_CREUX == {"creux_40": 40, "creux_20": 20}


def test_les_quatorze_noms_armables_sont_ceux_du_registre_et_des_specs():
    """Les QUATRE premiers ne bougent pas : la passe n°1 et le `--signal` du
    lanceur doivent rester relisibles au caractere pres. Les quatre suivants sont
    l'elargissement declare au §2 de SP6, les six derniers la famille
    transversale declaree au §2 de SP7."""
    assert NOMS_SIGNAUX == ("creux_de_marche", "sommet_de_marche", "fade_de_spike",
                            "saisonnalite", "creux_40", "creux_20", "creux_partiel",
                            "profondeur", "faible_5", "faible_10", "faible_20",
                            "fort_5", "fort_10", "fort_20")
    assert set(armement_signaux.NOMS_D_INDICE) == {
        "creux_de_marche", "sommet_de_marche", "creux_40", "creux_20",
        "creux_partiel", "profondeur"}


def test_les_trois_fenetres_transversales_sont_celles_declarees_ex_ante():
    """§2 de SP7 : {5, 10, 20} jours de rendement glissant, declarees AVANT la
    mesure comme les fenetres de creux de SP6.

    Une derive de 5 vers 7 ne casserait rien d'observable — le signal tirerait
    simplement sur un autre classement — mais `faible_5` annoncerait au tableau
    une fenetre que la mesure n'a pas portee. Le dictionnaire ET le frozenset
    sont epingles, et leur ACCORD aussi : construire {7, 10, 20} pendant que
    `faible_5` demande 5 ferait lever « lookback jamais construit » en pleine
    passe, apres des heures de mesure."""
    declarees = frozenset({5, 10, 20})
    assert declarees == armement_signaux.FENETRES_TRANSVERSALES
    assert armement_signaux.PARAMETRES_TRANSVERSAUX == {
        "faible_5": (5, "faible"), "faible_10": (10, "faible"), "faible_20": (20, "faible"),
        "fort_5": (5, "fort"), "fort_10": (10, "fort"), "fort_20": (20, "fort")}
    fenetres = {lookback for lookback, _e in armement_signaux.PARAMETRES_TRANSVERSAUX.values()}
    assert fenetres == armement_signaux.FENETRES_TRANSVERSALES


def test_chaque_fenetre_transversale_porte_SES_DEUX_directions():
    """Les miroirs sont la MOITIE du jeu (§2). Retirer `fort_10` ne casserait
    rien d'observable — la passe tournerait, plus vite meme — mais « faible_10
    gagne » n'aurait plus de refutateur a sa propre fenetre, exactement comme
    un jeu sans `sommet_de_marche` a la passe n°2."""
    parametres = armement_signaux.PARAMETRES_TRANSVERSAUX
    for fenetre in sorted(armement_signaux.FENETRES_TRANSVERSALES):
        assert parametres[f"faible_{fenetre}"] == (fenetre, "faible")
        assert parametres[f"fort_{fenetre}"] == (fenetre, "fort")
        assert f"faible_{fenetre}" in NOMS_SIGNAUX and f"fort_{fenetre}" in NOMS_SIGNAUX


def test_le_B_de_la_selection_est_la_capacite_du_portefeuille_transmise():
    """B = `k_max`, jamais une constante locale : on elit autant de paires qu'on
    peut en tenir. `fabrique_du_fold` l'EXIGE de tous ses appelants — un defaut
    de 3 se confondrait avec le `k_max` transmis et passerait inapercu le jour
    ou l'appelant cesserait de le transmettre."""
    parametre = inspect.signature(armement_signaux.fabrique_du_fold).parameters
    assert "bornes_selection" in parametre
    assert parametre["bornes_selection"].default is inspect.Parameter.empty
    assert "k_max" in inspect.signature(lancer_campagne._fabrique_par_fold).parameters


def test_le_jeu_de_la_passe_3_est_gele_avec_ses_trois_miroirs():
    """Le jeu declare ex ante (§2 de SP7), et ses trois controles dedans.

    Retirer `fort_10` du tuple ne casserait RIEN d'observable — la passe
    tournerait, plus vite meme, et rendrait un tableau d'apparence normale — mais
    « faible_10 gagne » n'aurait plus de refutateur A SA PROPRE FENETRE : c'est
    exactement la mutation que ce test existe pour mordre, et c'est celle que la
    passe n°2 mordait deja sur `sommet_de_marche`. Ajouter un signal au jeu gonfle
    le biais de selection sans hypothese nouvelle, et le compte imprime au livrable
    suivrait sans que personne l'ait decide.
    """
    assert jeu_de_passe.SIGNAUX_PASSE == (
        "faible_5", "faible_10", "faible_20", "fort_5", "fort_10", "fort_20")
    for fenetre in (5, 10, 20):
        assert f"fort_{fenetre}" in jeu_de_passe.SIGNAUX_PASSE, "un miroir manque au jeu"
    assert mesurer_signaux.SIGNAUX_PASSE is jeu_de_passe.SIGNAUX_PASSE
    assert set(jeu_de_passe.SIGNAUX_PASSE) == set(armement_signaux.PARAMETRES_TRANSVERSAUX)


def test_le_jeu_de_la_passe_est_un_sous_ensemble_STRICT_des_noms_armables():
    """Un signal du jeu doit etre armable, sinon la passe meurt au premier fold ;
    et le jeu doit etre STRICTEMENT plus petit — les huit noms des passes n°1 et
    n°2 restent armables par `--signal` mais ont deja ete juges, et les re-mesurer
    regonflerait le biais sans hypothese nouvelle."""
    assert set(jeu_de_passe.SIGNAUX_PASSE) < set(NOMS_SIGNAUX)
    assert set(NOMS_SIGNAUX) - set(jeu_de_passe.SIGNAUX_PASSE) == {
        "creux_de_marche", "sommet_de_marche", "fade_de_spike", "saisonnalite",
        "creux_40", "creux_20", "creux_partiel", "profondeur"}


def test_le_compte_de_cellules_du_preambule_suit_le_jeu_et_la_grille():
    """30 cellules = 6 signaux x 5 variantes de la grille gelee. Le texte est
    formate, jamais recopie : un compte fige survivrait a un changement de jeu."""
    attendu = len(jeu_de_passe.SIGNAUX_PASSE) * 5
    assert attendu == 30
    assert f"{attendu} cellules mesurees" in jeu_de_passe.preambule_de_selection(attendu)
    assert "optimiste par selection" in jeu_de_passe.preambule_de_selection(attendu)
    assert "Romano-Wolf" in jeu_de_passe.preambule_de_selection(attendu)
    # Un compte fige rendrait « 30 cellules » quel que soit le jeu : on l'exerce
    # sur un AUTRE nombre, sinon la mutation passerait sous le test.
    assert "6 cellules mesurees" in jeu_de_passe.preambule_de_selection(6)
    with pytest.raises(ValueError, match="cellule"):
        jeu_de_passe.preambule_de_selection(0)
