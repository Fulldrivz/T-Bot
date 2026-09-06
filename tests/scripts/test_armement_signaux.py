"""Tests de l'armement : la fabrique fermee sur le fold, et le lanceur fold-par-fold.

Aucune campagne reelle. Le marche synthetique, les folds, les variantes et la
strategie factice viennent TELS QUELS de `tests/validation/test_campagne.py` :
l'equivalence « boucle fold-par-fold == appel groupe » ne vaut que si elle se
prouve sur la fixture du harnais lui-meme, jamais sur une fixture parallele
ecrite pour l'occasion, qui pourrait etre complaisante.

La fenetre de `folds_de_test` (600 minutes de train) ne suffit pas a armer les
signaux — `heures_favorables` exige 100 observations pour CHACUNE des 24 heures
UTC. Les tests de la fabrique se donnent donc un fold plus long sur le MEME
marche synthetique ; seul le decoupage change.

Deux signaux echappent a cette fixture : `creux_partiel` et `profondeur` mesurent
leur seuil en JOURS d'indice (60 j de fenetre de reference plus 30 observations),
la ou 4 000 minutes n'en font que 2,8. Ils recoivent un marche journalier de
120 jours — voir `marche_journalier_et_fold`. Les SIX signaux transversaux le
recoivent aussi : leur plus longue fenetre est de 20 JOURS, et 4 000 minutes n'en
font pas trois.
"""

import dataclasses
import gzip
import re
import shutil
import sqlite3
from pathlib import Path

import numpy as np
import pytest

from scripts import armement_signaux, lancer_campagne, mesurer_signaux
from scripts.armement_signaux import (
    FENETRES_DE_CREUX,
    FENETRES_TRANSVERSALES,
    PARAMETRES_TRANSVERSAUX,
    fabrique_du_fold,
)
from scripts.lancer_campagne import executer_fold_par_fold
from tbot.core.types import Candle
from tbot.data.colonnes import MarcheAligne, PaireColonnes
from tbot.data.klines import KlineStore
from tbot.engine.barrieres import Barrieres
from tbot.strategie.indice import IndiceDeMarche, construire_indice
from tbot.strategie.seuils import (
    FENETRE_REFERENCE_JOURS,
    SeuilNonMesurable,
    heures_favorables,
    seuil_profondeur,
    seuil_proximite,
)
from tbot.strategie.signaux import (
    NOMS_SIGNAUX,
    CreuxDeMarche,
    CreuxPartiel,
    Profondeur,
    SelectionTransversale,
)
from tbot.validation import campagne
from tbot.validation.campagne import Variante
from tbot.validation.folds import JOUR_MS, Fold
from tbot.validation.marche_du_fold import marche_du_fold, paires_du_fold
from tests.validation.test_campagne import (
    StrategieToujours,
    fabrique_conforme,
    folds_de_test,
    preparer_marche,
    sequences_de_trades,
    variantes_de_test,
)

MINUTE_MS = 60_000
HEURE_MS = 3_600_000
TRAIN_MINUTES = 4_000
"""~66 h de train : de quoi peupler les 24 heures UTC (100 observations
chacune, sinon `heures_favorables` leve) et depasser les 1 000 rendements
30 min qu'exige `seuil_spike`."""
EMBARGO_MINUTES = 60
N_BOUGIES = 6_000
VARIANTE = Variante("t", HEURE_MS, Barrieres(3.0, 3.0), 7.0)
BORNES = 2
"""Le B servi par ces tests. DIFFERENT du `k_max` par defaut (3) a dessein : une
fabrique qui coderait ses bornes en dur a 3 au lieu de transmettre celles qu'on
lui donne passerait inapercue sous un B de test egal a 3."""


def marche_et_fold(tmp_path, paires: int = 4) -> tuple:
    """Le marche synthetique de `test_campagne`, sur un fold assez long pour que
    les QUATRE signaux soient armables. Rend (racine, fold, paires du fold)."""
    preparer_marche(tmp_path, paires=paires, n_bougies=N_BOUGIES)
    racine = tmp_path / "klines"
    test_debut = (TRAIN_MINUTES + EMBARGO_MINUTES) * MINUTE_MS
    fold = Fold(0, 0, TRAIN_MINUTES * MINUTE_MS, test_debut, N_BOUGIES * MINUTE_MS)
    return racine, fold, paires_du_fold(racine, fold)


SIGNAUX_A_SEUIL_D_INDICE = ("creux_partiel", "profondeur")
"""Les deux signaux dont le SEUIL se mesure en jours d'indice, pas en minutes.

`seuil_proximite` et `seuil_profondeur` exigent la fenetre de reference (20 j)
PLUS 30 observations, soit 50 jours de train au moins. La fixture minute de
`marche_et_fold` en porte 2,8 (4 000 minutes) : elle ne peut pas les armer, et
l'allonger a 50 jours de bougies minute couterait 72 000 lignes par paire a
chaque cas parametre. Ils recoivent donc le marche JOURNALIER ci-dessous."""

JOURS_DU_MARCHE_JOURNALIER = 120
TRAIN_JOURS_JOURNALIER = 100
"""Train de 100 jours : `100 - 20 = 80` observations, bien au-dessus du minimum
de 30 — la fixture ne doit pas frole le plancher, sinon elle testerait la levee
au lieu de la mesure."""


def marche_journalier_et_fold(tmp_path, paires: int = 2) -> tuple:
    """UNE bougie par jour sur 120 jours, et un fold dont le train en porte 100.

    L'indice ne lit que le dernier close VIVANT de chaque jour : une bougie
    quotidienne lui suffit, et la fixture tient en 120 lignes par paire au lieu
    des 172 800 qu'exigeraient des bougies minute sur la meme duree. Les prix
    sont non monotones, sinon min et max de chaque fenetre de reference
    tomberaient au meme jour et le seuil serait degenere.
    """
    store = KlineStore(Path(tmp_path) / "klines")
    for k in range(paires):
        bougies = []
        for jour in range(JOURS_DU_MARCHE_JOURNALIER):
            prix = 100.0 * (1.0 + 0.10 * np.sin((jour + 7 * k) / 9.0)
                            + 0.05 * np.cos((jour + 7 * k) / 23.0))
            ts = jour * JOUR_MS + (JOUR_MS - MINUTE_MS)
            bougies.append(Candle(ts, prix, prix, prix, prix, 10.0 + k))
        store.ecrire(f"J{k:02d}/USDT", bougies)
    fold = Fold(0, 0, TRAIN_JOURS_JOURNALIER * JOUR_MS,
                (TRAIN_JOURS_JOURNALIER + 1) * JOUR_MS,
                JOURS_DU_MARCHE_JOURNALIER * JOUR_MS)
    return Path(tmp_path) / "klines", fold, [f"J{k:02d}/USDT" for k in range(paires)]


SIGNAUX_EN_JOURS = (*SIGNAUX_A_SEUIL_D_INDICE, *PARAMETRES_TRANSVERSAUX)
"""Tous ceux qui se mesurent en JOURS et non en minutes : les deux signaux a
percentile d'indice, et les six transversaux dont la plus longue fenetre de
rendement glissant vaut 20 jours."""


def marche_et_fold_pour(tmp_path, nom: str) -> tuple:
    """La fixture qu'un signal donne peut reellement armer — voir
    `SIGNAUX_EN_JOURS`."""
    if nom in SIGNAUX_EN_JOURS:
        return marche_journalier_et_fold(tmp_path)
    return marche_et_fold(tmp_path)


@pytest.mark.parametrize("nom", NOMS_SIGNAUX)
def test_la_fabrique_arme_chaque_variante_avec_ses_barrieres(tmp_path, nom):
    """La fabrique rend une strategie portant LA variante qu'on lui donne : c'est
    par elle que les barrieres et l'horizon geles lient la campagne."""
    racine, fold, paires = marche_et_fold_pour(tmp_path, nom)
    fabrique = fabrique_du_fold(racine, fold, paires, nom, fenetre_record_jours=30,
                                horizons_ms=frozenset({HEURE_MS}), bornes_selection=BORNES)
    strategie = fabrique(VARIANTE)
    assert strategie.variante is VARIANTE
    assert strategie.signal.nom == nom
    assert strategie.variante.barrieres == Barrieres(3.0, 3.0)


def test_un_nom_de_signal_inconnu_leve(tmp_path):
    """Fail-closed AVANT tout chargement : un nom hors `NOMS_SIGNAUX` n'a pas de
    signal de repli, et en fabriquer un silencieusement ferait tourner la
    campagne sur autre chose que ce que le lanceur a nomme."""
    racine, fold, paires = marche_et_fold(tmp_path)
    with pytest.raises(ValueError, match="signal"):
        fabrique_du_fold(racine, fold, paires, "martingale", fenetre_record_jours=30,
                         horizons_ms=frozenset({HEURE_MS}), bornes_selection=BORNES)


def test_une_fabrique_sans_horizon_a_servir_leve(tmp_path):
    """La saisonnalite mesure ses heures PAR HORIZON, et doit le faire avant de
    lacher le marche : une fabrique sans horizon annonce ne peut servir personne."""
    racine, fold, paires = marche_et_fold(tmp_path)
    with pytest.raises(ValueError, match="horizon"):
        fabrique_du_fold(racine, fold, paires, "saisonnalite", fenetre_record_jours=30,
                         horizons_ms=frozenset(), bornes_selection=BORNES)


def _tenu_par(fabrique) -> list:
    """Tout ce que la FERMETURE de la fabrique retient.

    On descend les conteneurs et les dataclasses, jamais les classes ni les
    modules : par eux, tout objet du programme serait « atteignable » et la
    mesure ne dirait plus rien.
    """
    a_voir = [cellule.cell_contents for cellule in (fabrique.__closure__ or ())]
    vus: set[int] = set()
    tenus: list = []
    while a_voir:
        objet = a_voir.pop()
        if id(objet) in vus:
            continue
        vus.add(id(objet))
        tenus.append(objet)
        if isinstance(objet, dict):
            a_voir += [*objet.keys(), *objet.values()]
        elif isinstance(objet, list | tuple | set | frozenset):
            a_voir += list(objet)
        elif dataclasses.is_dataclass(objet) and not isinstance(objet, type):
            a_voir += [getattr(objet, champ.name) for champ in dataclasses.fields(objet)]
    return tenus


@pytest.mark.parametrize("nom", NOMS_SIGNAUX)
def test_rien_du_marche_charge_ne_survit_a_la_fabrique(tmp_path, nom):
    """~100 Mo par fold : une fermeture qui capturerait les vues retiendrait le
    marche ENTIER pendant toute la campagne, et l'appel fold-par-fold cumulerait
    un fold apres l'autre au lieu de ne payer qu'un pic transitoire.

    Les vues sont des tranches numpy : elles gardent vivant le tableau source.
    Le test refuse donc a la fois les objets du marche et tout tableau qui n'est
    pas proprietaire de ses donnees.
    """
    racine, fold, paires = marche_et_fold_pour(tmp_path, nom)
    fabrique = fabrique_du_fold(racine, fold, paires, nom, fenetre_record_jours=30,
                                horizons_ms=frozenset({HEURE_MS}), bornes_selection=BORNES)
    tenus = _tenu_par(fabrique)
    assert tenus, f"la fabrique de {nom!r} ne ferme sur rien : le test ne mesure plus rien"
    survivants = [o for o in tenus if isinstance(o, MarcheAligne | PaireColonnes)]
    assert not survivants, f"{len(survivants)} objet(s) du marche retenus par {nom!r}"
    vues = [o for o in tenus if isinstance(o, np.ndarray) and o.base is not None]
    assert not vues, f"{len(vues)} tableau(x) non proprietaire(s) retenu(s) par {nom!r}"
    assert fabrique(VARIANTE).signal.nom == nom      # et elle reste utilisable


def test_la_saisonnalite_sert_les_heures_de_l_horizon_de_la_variante(tmp_path):
    """Precalcul PAR HORIZON : chaque variante recoit les heures mesurees a SON
    horizon, celles-la memes que `heures_favorables` rend sur le train. Un
    horizon jamais annonce leve (KeyError) plutot que de servir ceux d'un autre.
    """
    racine, fold, paires = marche_et_fold(tmp_path)
    horizons = frozenset({HEURE_MS, 2 * HEURE_MS})
    fabrique = fabrique_du_fold(racine, fold, paires, "saisonnalite", 30, horizons, BORNES)

    marche = marche_du_fold(racine, paires, fold)
    vues = {p: marche.vue_a(p, len(marche.horodatages()) - 1) for p in paires}
    for horizon in sorted(horizons):
        attendues = heures_favorables(vues, fold.train_debut_ms, fold.train_fin_ms, horizon)
        variante = Variante(f"v{horizon}", horizon, Barrieres(3.0, 3.0), 7.0)
        assert fabrique(variante).signal.heures == attendues
    with pytest.raises(KeyError):
        fabrique(Variante("jamais", 3 * HEURE_MS, Barrieres(3.0, 3.0), 7.0))


def _rendements(resultats: dict) -> dict:
    return {nom: {index: r.rendement_sur_notionnel for index, r in par_fold.items()}
            for nom, par_fold in resultats.items()}


def test_executer_fold_par_fold_rend_le_meme_resultat_que_l_appel_groupe(tmp_path):
    """Le refactor du lanceur ne change RIEN au resultat : meme fabrique
    fold-agnostique, un appel groupe contre une boucle, resultats identiques.

    L'egalite porte sur les rendements ET sur la sequence de trades de chaque
    run (paire, instants, motif de sortie, prix) : deux campagnes qui rendent
    les memes empreintes ont execute le MEME experiment, au bit pres. C'est ce
    qui autorise a appeler `executer` fold par fold sans toucher au harnais.
    """
    preparer_marche(tmp_path, paires=4, n_bougies=3000)
    racine = tmp_path / "klines"
    folds, variantes = folds_de_test(2), variantes_de_test(2)
    fabrique = fabrique_conforme(StrategieToujours)
    univers = {f.index: paires_du_fold(racine, f) for f in folds}

    groupe = campagne.executer(racine, folds, variantes, fabrique, tmp_path / "a",
                               univers_par_fold=univers)
    boucle = executer_fold_par_fold(racine, folds, variantes, lambda _fold: fabrique,
                                    tmp_path / "b", univers)

    assert _rendements(groupe) == _rendements(boucle)
    assert set(_rendements(boucle)) == {v.nom for v in variantes}
    assert all(set(par_fold) == {f.index for f in folds} for par_fold in boucle.values())
    # `sequences_de_trades` leve si un cote n'a rien execute : l'egalite ne peut
    # pas etre celle de deux campagnes vides.
    assert sequences_de_trades(tmp_path / "a") == sequences_de_trades(tmp_path / "b")


def _indice_journalier(n_jours: int) -> IndiceDeMarche:
    """Un indice nu, un point par jour clos : ce qui compte ici est la GEOMETRIE
    des jours, pas les valeurs — `_fenetre` ne regarde que le nombre de jours clos."""
    jours_fin = (np.arange(n_jours, dtype=np.int64) + 1) * JOUR_MS
    return IndiceDeMarche(0, jours_fin, np.linspace(1.0, 2.0, n_jours))


def test_la_campagne_arme_la_fenetre_de_record_QUE_LA_PASSE_A_MESUREE():
    """R = 60 des deux cotes. La passe ne PEUT pas mesurer R = 90 (son pseudo-fold
    joue les jours 61 a 90 du train), et `record_bas(R=90)` implique
    `record_bas(R=60)` : armer 90 apres avoir mesure 60 deployait un signal
    STRICTEMENT plus rare que celui qui aurait franchi la barre de frequence.
    """
    assert lancer_campagne.FENETRE_RECORD_JOURS == 60
    assert lancer_campagne.FENETRE_RECORD_JOURS == mesurer_signaux.FENETRE_RECORD_PASSE_JOURS


def test_la_fenetre_de_record_de_campagne_laisse_sa_marge_a_la_premiere_decision():
    """Sur la geometrie REELLE de la campagne — train 90 j, embargo horizon + 1 barre —
    exactement 90 jours sont clos a la premiere decision du test.

    A R = 90 la marge etait NULLE : la campagne mourait a sa premiere decision si
    train_jours, l'embargo ou R bougeaient d'un jour, et l'ancienne valeur n'etait
    epinglee par aucun test. A R = 60 il reste 30 jours de marge.
    """
    train_jours, horizon_ms = 90, 12 * HEURE_MS
    indice = _indice_journalier(train_jours + 30)
    test_debut = train_jours * JOUR_MS + horizon_ms + MINUTE_MS   # `decouper` : + 1 barre
    assert indice.jours_clos_avant(test_debut) == train_jours

    marge = indice.jours_clos_avant(test_debut) - lancer_campagne.FENETRE_RECORD_JOURS
    assert marge == 30
    indice.record_bas_a(test_debut, lancer_campagne.FENETRE_RECORD_JOURS)   # ne leve pas
    with pytest.raises(ValueError, match="fenetre de 91 j demandee"):
        indice.record_bas_a(test_debut, train_jours + 1)


def test_un_record_de_90_jours_implique_un_record_de_60_et_jamais_l_inverse():
    """La monotonie qui rend l'ecart 60/90 non neutre, mesuree et non deduite : un
    plus-bas sur 90 j est un plus-bas sur 60 j, l'inverse est faux. C'est pourquoi
    mesurer a 60 et armer a 90 deployait un signal plus rare que le mesure."""
    # Un creux profond au jour 19, une remontee, puis une baisse finale qui fait un
    # plus-bas de 60 jours sans jamais retrouver le creux d'il y a 90 jours.
    valeurs = np.concatenate([np.linspace(2.0, 0.5, 20), np.linspace(0.5, 1.8, 60),
                              np.linspace(1.8, 0.8, 40)])
    indice = IndiceDeMarche(0, (np.arange(120, dtype=np.int64) + 1) * JOUR_MS, valeurs)
    tirs_60 = {j for j in range(90, 120) if indice.record_bas_a(j * JOUR_MS + 1, 60)}
    tirs_90 = {j for j in range(90, 120) if indice.record_bas_a(j * JOUR_MS + 1, 90)}
    assert tirs_90 <= tirs_60
    assert tirs_60 - tirs_90, "R = 90 doit etre STRICTEMENT plus rare, sinon rien n'est montre"


def test_sans_signal_le_lanceur_n_invente_aucune_strategie():
    """Le defaut n'est pas une strategie neutre, c'est un refus : `_strategie_absente`
    leve. `_fabrique_par_fold` doit le rendre TEL QUEL pour chaque fold, sans jamais
    le remplacer par un signal choisi a la place de l'operateur."""
    fabrique = lancer_campagne._fabrique_par_fold(
        Path("."), {}, [], None, lancer_campagne._strategie_absente, 3)
    fold = Fold(0, 0, 1, 2, 3)
    assert fabrique(fold) is lancer_campagne._strategie_absente
    with pytest.raises(NotImplementedError):
        fabrique(fold)(VARIANTE)


def test_le_lanceur_transmet_SON_k_max_comme_B_de_la_selection(monkeypatch):
    """`--k-max` decide combien de positions le portefeuille tient ; B decide
    combien de paires sont elues. Ce sont la MEME valeur, et le lanceur la
    transmet — un 3 fige dans `_fabrique_par_fold` ferait elire trois paires
    pendant que le moteur en tiendrait cinq, ou l'inverse, sans que rien ne le
    dise. La mutation « figer 3 ici » ne cassait aucun test avant celui-ci.
    """
    recu: dict = {}

    def espion(*args):
        recu["bornes"] = args[-1]
        return None

    monkeypatch.setattr(lancer_campagne, "fabrique_du_fold", espion)
    for k_max in (3, 5):
        fabrique = lancer_campagne._fabrique_par_fold(
            Path("."), {0: ["A/USDT"]}, [VARIANTE], "faible_5",
            lancer_campagne._strategie_absente, k_max)
        fabrique(Fold(0, 0, 1, 2, 3))
        assert recu["bornes"] == k_max


def test_le_flag_signal_est_clos_sur_les_noms_connus(tmp_path, monkeypatch):
    """Le choix de la CLI est restreint a `NOMS_SIGNAUX` : un nom libre laisserait
    la campagne s'armer d'autre chose que ce que le registre pourra relire, et
    n'echouerait qu'apres le chargement du premier marche."""
    recu: dict = {}

    def faux_lancer(**kwargs):
        recu.clear()
        recu.update(kwargs)
        return 0

    monkeypatch.setattr(lancer_campagne, "charger_grille",
                        lambda _chemin: {"variantes": [{"horizon_ms": HEURE_MS}]})
    monkeypatch.setattr(lancer_campagne, "lancer", faux_lancer)
    commun = ["--registre", str(tmp_path / "r.jsonl"), "--bases", str(tmp_path / "bases"),
              "--sortie", str(tmp_path / "out"), "--klines", str(tmp_path / "klines"),
              "--debut-ms", "0", "--fin-ms", str(400 * JOUR_MS)]

    assert lancer_campagne.main([*commun, "--signal", "fade_de_spike"]) == 0
    assert recu["nom_signal"] == "fade_de_spike"
    assert lancer_campagne.main(commun) == 0
    assert recu["nom_signal"] is None
    assert recu["strategie_fabrique"] is lancer_campagne._strategie_absente
    with pytest.raises(SystemExit):
        lancer_campagne.main([*commun, "--signal", "martingale"])


def test_le_ruling_conditionnel_de_fade_de_spike_survit_dans_le_code():
    """Le ruling « si fade_de_spike arme une campagne, le pre-filtre de
    mesurabilite doit s'appliquer au chemin de campagne d'abord » ne vivait qu'a
    UN endroit du disque, sous un repertoire git-ignore. `univers_mesurable` n'est
    appele que par la passe de departage, et `_fabrique_par_fold` appelle
    `fabrique_du_fold` sans filtre : rien dans le code ne disait qu'il devrait en
    porter un si fade etait arme."""
    doc = fabrique_du_fold.__doc__
    assert "RULING SP4" in doc
    assert "univers_mesurable" in doc
    assert "CHEMIN DE CAMPAGNE" in doc


def test_les_quatre_nouveaux_noms_sont_servis_avec_les_bons_parametres(tmp_path):
    """`creux_40`/`creux_20` sont des `CreuxDeMarche` a fenetre 40 et 20 ;
    `creux_partiel`/`profondeur` portent la fenetre de reference de la famille et
    le seuil-percentile mesure sur le TRAIN du fold.

    L'egalite du seuil est EXACTE, pas approchee : la fabrique doit appeler la
    fonction de `seuils.py` sur la meme fenetre, pas recalculer une variante.
    """
    racine, fold, paires = marche_journalier_et_fold(tmp_path)
    indice = construire_indice(marche_du_fold(racine, paires, fold), paires,
                               fold.train_debut_ms, fold.test_fin_ms)

    def signal_de(nom):
        return fabrique_du_fold(racine, fold, paires, nom, fenetre_record_jours=30,
                                horizons_ms=frozenset({HEURE_MS}),
                                bornes_selection=BORNES)(VARIANTE).signal

    for nom, fenetre in FENETRES_DE_CREUX.items():
        signal = signal_de(nom)
        assert isinstance(signal, CreuxDeMarche)
        assert signal.nom == nom
        assert signal.fenetre_jours == fenetre

    partiel = signal_de("creux_partiel")
    assert isinstance(partiel, CreuxPartiel)
    assert partiel.nom == "creux_partiel"
    assert partiel.fenetre_jours == FENETRE_REFERENCE_JOURS
    assert partiel.seuil == seuil_proximite(indice, fold.train_debut_ms, fold.train_fin_ms)

    profondeur = signal_de("profondeur")
    assert isinstance(profondeur, Profondeur)
    assert profondeur.nom == "profondeur"
    assert profondeur.fenetre_jours == FENETRE_REFERENCE_JOURS
    assert profondeur.seuil == seuil_profondeur(indice, fold.train_debut_ms, fold.train_fin_ms)


def test_la_fenetre_des_nouveaux_creux_ne_depend_PAS_du_parametre_de_record(tmp_path):
    """`SIGNAUX_D_INDICE` appelle `classe(indice, fenetre_record_jours)` : les
    quatre nouveaux noms ne passent PAS par ce dictionnaire, sinon `creux_40`
    porterait la fenetre du lanceur au lieu de la sienne — et le tableau
    annoncerait quatre signaux la ou il n'y en aurait qu'un, quatre fois."""
    racine, fold, paires = marche_journalier_et_fold(tmp_path)
    for record in (30, 90):
        fenetres = {}
        for nom in ("creux_40", "creux_20", "creux_partiel", "profondeur"):
            signal = fabrique_du_fold(racine, fold, paires, nom, fenetre_record_jours=record,
                                      horizons_ms=frozenset({HEURE_MS}),
                                      bornes_selection=BORNES)(VARIANTE).signal
            fenetres[nom] = signal.fenetre_jours
        assert fenetres == {"creux_40": 40, "creux_20": 20,
                            "creux_partiel": FENETRE_REFERENCE_JOURS,
                            "profondeur": FENETRE_REFERENCE_JOURS}


def test_un_train_trop_court_pour_le_seuil_d_indice_leve_plutot_que_d_inventer(tmp_path):
    """La fenetre de reference mange le debut du train : un train de 25 jours
    n'offre que 5 observations. La fabrique LEVE — un seuil par defaut ferait
    tirer le signal sur un nombre que personne n'a mesure."""
    racine, _fold, paires = marche_journalier_et_fold(tmp_path)
    court = Fold(0, 0, 25 * JOUR_MS, 26 * JOUR_MS, 40 * JOUR_MS)
    for nom in ("creux_partiel", "profondeur"):
        with pytest.raises(SeuilNonMesurable, match="5 jour"):
            fabrique_du_fold(racine, court, paires, nom, fenetre_record_jours=60,
                             horizons_ms=frozenset({HEURE_MS}), bornes_selection=BORNES)


def _signal_transversal(racine, fold, paires, nom, bornes=BORNES):
    return fabrique_du_fold(racine, fold, paires, nom, fenetre_record_jours=30,
                            horizons_ms=frozenset({HEURE_MS}),
                            bornes_selection=bornes)(VARIANTE).signal


def test_les_six_noms_transversaux_sont_servis_avec_leur_fenetre_et_leur_extremite(tmp_path):
    """Chaque nom porte SA fenetre et SA direction, epinglees dans
    `PARAMETRES_TRANSVERSAUX` — jamais celle du lanceur, jamais celle d'un
    voisin. Le nom voyage jusqu'au motif d'entree du ledger : `faible_10` qui
    classerait sur 5 jours ferait annoncer au tableau une fenetre que la mesure
    n'a pas portee."""
    racine, fold, paires = marche_journalier_et_fold(tmp_path)
    assert len(PARAMETRES_TRANSVERSAUX) == 6
    for nom, (lookback, extremite) in PARAMETRES_TRANSVERSAUX.items():
        signal = _signal_transversal(racine, fold, paires, nom)
        assert isinstance(signal, SelectionTransversale)
        assert (signal.nom, signal.lookback_jours, signal.extremite) == (nom, lookback, extremite)


def test_les_bornes_sont_CELLES_TRANSMISES_jamais_une_constante_locale(tmp_path):
    """B = `k_max`, transmis. Une fabrique qui coderait 3 en dur ferait elire
    trois paires quel que soit le regime de capacite sous lequel le signal est
    compare puis deploye — et `lancer_campagne` expose `--k-max`."""
    racine, fold, paires = marche_journalier_et_fold(tmp_path)
    for bornes in (1, 2, 4):
        for nom in ("faible_5", "fort_20"):
            assert _signal_transversal(racine, fold, paires, nom, bornes).bornes == bornes


def test_des_bornes_non_positives_levent_plutot_que_d_elire_personne(tmp_path):
    """Un signal qui n'elit personne ne mesure rien : la porte est a l'armement,
    pas au premier pas de marche."""
    racine, fold, paires = marche_journalier_et_fold(tmp_path)
    for bornes in (0, -1):
        with pytest.raises(ValueError, match="bornes_selection"):
            _signal_transversal(racine, fold, paires, "faible_5", bornes)


def test_le_classement_se_construit_UNE_FOIS_avec_les_TROIS_fenetres_ensemble(tmp_path,
                                                                              monkeypatch):
    """Un classement par fabrique, portant les trois fenetres du jeu — jamais un
    classement par fenetre.

    Les trois lookbacks parcourent les MEMES closes journaliers : les construire
    separement relirait trois fois le meme marche, et rien ne garantirait plus
    que `faible_5` et `fort_5` lisent le meme classement. L'espion compte les
    appels ET verifie ce qu'ils portent.
    """
    appels: list = []
    vrai = armement_signaux.construire_classement

    def espion(marche, paires, debut_ms, fin_ms, lookbacks_jours):
        appels.append((lookbacks_jours, debut_ms, fin_ms))
        return vrai(marche, paires, debut_ms, fin_ms, lookbacks_jours)

    monkeypatch.setattr(armement_signaux, "construire_classement", espion)
    racine, fold, paires = marche_journalier_et_fold(tmp_path)
    for nom in PARAMETRES_TRANSVERSAUX:
        _signal_transversal(racine, fold, paires, nom)
    assert appels == [(FENETRES_TRANSVERSALES, fold.train_debut_ms, fold.test_fin_ms)] * 6
    # Le classement couvre train ET test : il est LU pendant le test, borne au
    # jour clos. Le borner au train le rendrait muet des la premiere decision.
    assert fold.test_fin_ms > fold.train_fin_ms


def test_les_parametres_transversaux_couvrent_exactement_les_noms_armables(tmp_path):
    """Les cles du dictionnaire SONT les noms transversaux de `NOMS_SIGNAUX`, et
    ses fenetres SONT `FENETRES_TRANSVERSALES`. Un nom arme sans parametrage
    leverait un KeyError en pleine passe ; une fenetre hors du frozenset ne
    serait jamais construite et le signal lirait un classement inexistant."""
    assert set(PARAMETRES_TRANSVERSAUX) == {n for n in NOMS_SIGNAUX
                                            if n.startswith(("faible_", "fort_"))}
    assert {lookback for lookback, _e in PARAMETRES_TRANSVERSAUX.values()} == \
        FENETRES_TRANSVERSALES
    assert {e for _l, e in PARAMETRES_TRANSVERSAUX.values()} == {"faible", "fort"}
    racine, fold, paires = marche_journalier_et_fold(tmp_path)
    for nom in PARAMETRES_TRANSVERSAUX:
        classement = _signal_transversal(racine, fold, paires, nom).classement
        assert set(classement.rangs) == set(FENETRES_TRANSVERSALES)


def test_les_signaux_transversaux_elisent_reellement_B_paires_par_jour(tmp_path):
    """Bout du cablage : sur un fold a 6 paires, `faible_2` elit exactement les
    deux plus faibles et `fort_2` les deux plus fortes, sans recouvrement. Sans
    cette mesure, la fabrique pourrait armer un signal qui ne tire jamais."""
    racine, fold, paires = marche_journalier_et_fold(tmp_path, paires=6)
    marche = marche_du_fold(racine, paires, fold)
    ts = (TRAIN_JOURS_JOURNALIER + 5) * JOUR_MS + MINUTE_MS
    vues = {p: marche.vue_a(p, len(marche.horodatages()) - 1) for p in paires}
    faible = _signal_transversal(racine, fold, paires, "faible_5")
    fort = _signal_transversal(racine, fold, paires, "fort_5")
    elues_faibles = {p for p, v in vues.items() if faible.tire(v, ts)}
    elues_fortes = {p for p, v in vues.items() if fort.tire(v, ts)}
    assert len(elues_faibles) == len(elues_fortes) == BORNES
    assert not (elues_faibles & elues_fortes)


def _comptes_run_id(chemin_sqlite: Path) -> dict[str, int]:
    """{run_id: nombre de lignes} du journal a ce chemin — l'egalite que le test
    de rotation oppose porte sur ce dictionnaire ENTIER, pas sur sa somme."""
    conn = sqlite3.connect(chemin_sqlite)
    lignes = conn.execute("SELECT run_id, COUNT(*) FROM decisions GROUP BY run_id").fetchall()
    conn.close()
    return dict(lignes)


def test_la_rotation_preserve_chaque_ligne_du_journal(tmp_path):
    """2 folds x 2 variantes, sur le marche synthetique de
    `test_executer_fold_par_fold_rend_le_meme_resultat_que_l_appel_groupe`.

    Apres la boucle : un `journal.fold{i}.sqlite.gz` par fold, aucun
    `journal.sqlite` brut. En decompressant chaque `.gz`, l'union des
    (run_id, compte de lignes) egale EXACTEMENT ce que l'appel groupe
    `campagne.executer` (sans rotation) journalise dans son propre repertoire —
    egalite stricte par run_id, jamais un simple total qu'une ligne perdue ici
    et gagnee la pourrait satisfaire sans que rien ne l'ait vu.
    """
    preparer_marche(tmp_path, paires=4, n_bougies=3000)
    racine = tmp_path / "klines"
    folds, variantes = folds_de_test(2), variantes_de_test(2)
    fabrique = fabrique_conforme(StrategieToujours)
    univers = {f.index: paires_du_fold(racine, f) for f in folds}

    campagne.executer(racine, folds, variantes, fabrique, tmp_path / "groupe",
                      univers_par_fold=univers)
    attendu = _comptes_run_id(tmp_path / "groupe" / "journal.sqlite")
    assert attendu, "le journal groupe n'a rien journalise : le test ne mesure plus rien"

    bases = tmp_path / "boucle"
    executer_fold_par_fold(racine, folds, variantes, lambda _fold: fabrique, bases, univers)

    assert not (bases / "journal.sqlite").exists(), "le brut aurait du etre tourne puis supprime"
    obtenu: dict[str, int] = {}
    for fold in folds:
        tourne = bases / f"journal.fold{fold.index}.sqlite.gz"
        assert tourne.exists(), f"{tourne} manquant : le fold {fold.index} n'a pas tourne"
        decompresse = tmp_path / f"decompresse_{fold.index}.sqlite"
        with gzip.open(tourne, "rb") as source, decompresse.open("wb") as destination:
            shutil.copyfileobj(source, destination)
        obtenu.update(_comptes_run_id(decompresse))
    assert obtenu == attendu


def test_un_journal_tourne_deja_present_leve(tmp_path):
    """Un `journal.fold0.sqlite.gz` deja present AVANT la boucle leve une
    ValueError nommant le chemin — meme doctrine que la collision de run_id
    documentee en tete de `campagne.run_id_de` : deux runs dans le meme
    repertoire de bases se confondraient. Le brut du fold n'est PAS supprime :
    l'audit survit a l'incident, et le fichier tourne factice n'est pas ecrase.
    """
    preparer_marche(tmp_path, paires=4, n_bougies=3000)
    racine = tmp_path / "klines"
    folds, variantes = folds_de_test(1), variantes_de_test(1)
    fabrique = fabrique_conforme(StrategieToujours)
    univers = {f.index: paires_du_fold(racine, f) for f in folds}
    bases = tmp_path / "bases"
    bases.mkdir(parents=True)
    tourne = bases / "journal.fold0.sqlite.gz"
    tourne.write_bytes(b"factice")

    with pytest.raises(ValueError, match=re.escape(str(tourne))):
        executer_fold_par_fold(racine, folds, variantes, lambda _fold: fabrique, bases, univers)

    assert (bases / "journal.sqlite").exists(), "le brut doit survivre a l'incident"
    assert tourne.read_bytes() == b"factice", "le fichier tourne ne doit jamais etre ecrase"


def test_le_journal_absent_apres_le_fold_leve(tmp_path):
    """Donnee absente leve : un fold qui n'aurait rien journalise est un
    incident, jamais un cas silencieux — meme quand aucun fichier tourne ne
    fait deja obstacle."""
    bases = tmp_path / "bases"
    bases.mkdir(parents=True)
    with pytest.raises(ValueError, match="absent"):
        armement_signaux._tourner_le_journal(bases, 0)
