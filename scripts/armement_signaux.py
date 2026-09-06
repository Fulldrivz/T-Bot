#!/usr/bin/env python3
"""La fabrique par fold : indice + seuils du train + gabarit, pour un signal nomme.

Les signaux d'indice et les seuils sont PAR FOLD ; `strategie_fabrique(variante)`
ne connait pas le fold. Ce module ferme la fabrique sur le fold : le lanceur
appelle `campagne.executer` fold par fold avec la fabrique de chacun. Le harnais
n'est pas touche — `executer([fold], ...)` est semantiquement identique a l'appel
groupe (le `run_id` porte deja le fold), et un test le prouve.
"""

import gzip
import shutil
import sys
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tbot.data.colonnes import (  # noqa: E402
    MarcheAligne,
    PaireColonnes,
    charger,
    fenetre,
)
from tbot.strategie.classement import construire_classement  # noqa: E402
from tbot.strategie.gabarit import StrategieSignal  # noqa: E402
from tbot.strategie.indice import construire_indice  # noqa: E402
from tbot.strategie.seuils import (  # noqa: E402
    FENETRE_REFERENCE_JOURS,
    SeuilNonMesurable,
    heures_favorables,
    seuil_profondeur,
    seuil_proximite,
    seuil_spike,
)
from tbot.strategie.signaux import (  # noqa: E402
    NOMS_SIGNAUX,
    CreuxDeMarche,
    CreuxPartiel,
    FadeDeSpike,
    Profondeur,
    Saisonnalite,
    SelectionTransversale,
    SommetDeMarche,
)
from tbot.validation import campagne  # noqa: E402
from tbot.validation.campagne import (  # noqa: E402
    ResultatFold,
    StrategiePortefeuille,
    Variante,
)
from tbot.validation.folds import Fold  # noqa: E402
from tbot.validation.marche_du_fold import marche_du_fold  # noqa: E402

FabriqueDeVariante = Callable[[Variante], StrategiePortefeuille]
"""Ce qu'attend `campagne.executer` : une strategie NEUVE par variante."""

SIGNAUX_D_INDICE = {"creux_de_marche": CreuxDeMarche, "sommet_de_marche": SommetDeMarche}
"""Les deux signaux de la passe n°1 : armes `classe(indice, fenetre_record_jours)`,
donc leur fenetre vient du LANCEUR."""

FENETRES_DE_CREUX = {"creux_40": 40, "creux_20": 20}
"""Les parametrages NOMMES de `CreuxDeMarche` de la passe n°2 (spec §2).

Ils ne peuvent pas rejoindre `SIGNAUX_D_INDICE` : ce dictionnaire-la est consomme
comme `classe(indice, fenetre_record_jours)`, et `creux_40` porterait alors la
fenetre du lanceur au lieu de la sienne — le tableau annoncerait trois signaux la
ou il n'y en aurait qu'un, mesure trois fois. La fenetre vit donc ICI, epinglee,
et le nom voyage jusqu'au motif d'entree du ledger.
"""

NOMS_D_INDICE = (frozenset(SIGNAUX_D_INDICE) | frozenset(FENETRES_DE_CREUX)
                 | {"creux_partiel", "profondeur"})
"""Les signaux de niveau MARCHE : ils lisent l'indice du fold, jamais les vues des
paires. Ce sont exactement ceux que la passe n°2 met en concurrence."""

FENETRES_TRANSVERSALES = frozenset({5, 10, 20})
"""Les trois fenetres de rendement glissant declarees ex ante (spec SP7 §2).

Elles se construisent ENSEMBLE, en un seul classement par fold : les six signaux
miroirs lisent le meme objet, chacun SA fenetre. Une fenetre est une structure
declaree, pas un reglage — comme les fenetres de creux de SP6."""

PARAMETRES_TRANSVERSAUX = {
    "faible_5": (5, "faible"), "faible_10": (10, "faible"), "faible_20": (20, "faible"),
    "fort_5": (5, "fort"), "fort_10": (10, "fort"), "fort_20": (20, "fort"),
}
"""(fenetre, extremite) de chaque nom transversal — le pendant de `FENETRES_DE_CREUX`.

Le nom voyage jusqu'au motif d'entree du ledger, et il DIT la fenetre : une derive
de `faible_5` vers 7 jours ne casserait rien d'observable — le signal tirerait
simplement sur un autre classement — mais le tableau annoncerait une fenetre que
la mesure n'a pas portee. C'est pourquoi les valeurs sont epinglees, et pourquoi
elles doivent rester exactement les trois de `FENETRES_TRANSVERSALES`.

Les six vont par PAIRES de miroirs : chaque fenetre porte ses deux directions,
sans quoi « faible_L gagne » n'aurait pas de refutateur a sa propre fenetre."""

"""Un seuil non mesurable se reconnait desormais a son TYPE — `SeuilNonMesurable` — et
non plus a une correspondance de texte sur le message leve, qu'une reformulation de
`seuils.py` aurait cassee en silence. Elle seule vaut exclusion : tout autre `ValueError`
— colonnes desalignees, fenetre inversee — est un bug, et un bug relu « paire ecartee »
disparaitrait dans une note de bas de tableau."""


def univers_mesurable(
    racine_klines: Path, pseudo: Fold, paires: list[str],
) -> tuple[list[str], list[dict]]:
    """L'univers du pseudo-fold, prive des paires dont le seuil n'est pas mesurable.

    Une paire cotee depuis peu n'a pas les 1000 rendements 30 min qu'exige un p01 honnete
    sur la fenetre de seuils (mesure reelle : `BERA/USDT`, 722). Elle est ECARTEE du
    pseudo-fold ENTIER — pour les quatre signaux, qui competitionnent sur le MEME univers
    ou la comparaison ment. C'est le precedent du harnais : une volatilite non mesurable
    ecarte la paire, elle ne la classe pas plate. L'exclusion est DISCLOSEE au tableau,
    jamais silencieuse. Rend (retenues, ecartees).
    """
    retenues: list[str] = []
    ecartees: list[dict] = []
    for pair in paires:
        # Les colonnes de la SEULE fenetre de seuils, paire par paire : un
        # `MarcheAligne` refuserait une vue sur une paire qui ne cote pas au
        # dernier pas — c'est-a-dire precisement celles qu'on vient chercher.
        colonnes = fenetre(charger(racine_klines, pair),
                           pseudo.train_debut_ms, pseudo.train_fin_ms)
        try:
            seuil_spike(colonnes, pseudo.train_debut_ms, pseudo.train_fin_ms)
        except SeuilNonMesurable as motif:
            # Un bug reste un bug : toute autre ValueError n'est pas rattrapee ici.
            ecartees.append({"paire": pair, "raison": str(motif)})
            continue
        retenues.append(pair)
    return retenues, ecartees


def _vues_completes(marche: MarcheAligne, paires: list[str]) -> dict[str, PaireColonnes]:
    """Les colonnes entieres du fold, par paire. Ce sont des TRANCHES numpy :
    elles retiennent le tableau source, donc elles ne doivent jamais survivre a
    `fabrique_du_fold`."""
    n = len(marche.horodatages())          # methode, pas attribut : c'est l'axe commun
    return {p: marche.vue_a(p, n - 1) for p in paires}


def _signal_d_indice(nom_signal: str, indice, fold: Fold, fenetre_record_jours: int):
    """Le signal de niveau MARCHE portant ce nom, arme sur l'indice du fold.

    Trois parametrages, et c'est pourquoi un seul dictionnaire ne suffit pas :
    les deux signaux de la passe n°1 recoivent la fenetre du LANCEUR ; `creux_40`
    et `creux_20` portent la LEUR, epinglee dans `FENETRES_DE_CREUX` ; les deux
    signaux a percentile portent la fenetre de reference de la famille ET un
    seuil mesure sur le TRAIN de ce fold — `seuil_proximite` / `seuil_profondeur`,
    qui LEVENT si le train est trop court plutot que de servir un nombre choisi.

    Le seuil est mesure avec la MEME fenetre de reference que celle armee ici :
    un percentile mesure sur une fenetre et compare a une autre au runtime
    jugerait une grandeur qu'il n'a pas mesuree (precedent seuil_spike/FadeDeSpike).
    """
    if nom_signal in SIGNAUX_D_INDICE:
        return SIGNAUX_D_INDICE[nom_signal](indice, fenetre_record_jours)
    if nom_signal in FENETRES_DE_CREUX:
        return CreuxDeMarche(indice, FENETRES_DE_CREUX[nom_signal], nom=nom_signal)
    train = (indice, fold.train_debut_ms, fold.train_fin_ms)
    if nom_signal == "creux_partiel":
        return CreuxPartiel(indice, FENETRE_REFERENCE_JOURS, seuil_proximite(*train))
    return Profondeur(indice, FENETRE_REFERENCE_JOURS, seuil_profondeur(*train))


def _selection_transversale(
    nom_signal: str, marche: MarcheAligne, paires: list[str], fold: Fold, bornes: int,
) -> SelectionTransversale:
    """Le signal transversal portant ce nom, arme sur LE classement du fold.

    Le classement se construit UNE fois, avec les TROIS fenetres ensemble : c'est
    le meme objet qui sert `faible_5` et `fort_20`, et le construire fenetre par
    fenetre reparcourrait trois fois les memes closes journaliers.

    Il couvre train ET test, comme l'indice : il est LU pendant le test, et
    `ClassementTransversal` ne rend que les jours clos avant l'instant demande.

    `bornes` vient de l'APPELANT — le `k_max` de la campagne, le `K_MAX_PASSE` de
    la passe. Une constante locale dupliquee ici ferait elire un nombre de paires
    sans rapport avec la capacite du portefeuille sous laquelle le signal serait
    ensuite compare, puis deploye. C'est pourquoi `fabrique_du_fold` l'exige de
    TOUS ses appelants plutot que de lui donner un defaut : un defaut de 3 se
    confondrait avec le `k_max` transmis, donc passerait inapercu le jour ou
    l'appelant cesserait de le transmettre. La porte est ICI, ou la valeur est lue.
    """
    if bornes <= 0:
        raise ValueError(f"bornes_selection doit etre strictement positif, recu {bornes} : "
                         "un signal transversal qui n'elit personne ne mesure rien")
    classement = construire_classement(marche, paires, fold.train_debut_ms,
                                       fold.test_fin_ms, FENETRES_TRANSVERSALES)
    lookback, extremite = PARAMETRES_TRANSVERSAUX[nom_signal]
    return SelectionTransversale(classement, lookback, bornes, extremite, nom_signal)


def fabrique_du_fold(
    racine_klines: Path, fold: Fold, paires: list[str], nom_signal: str,
    fenetre_record_jours: int, horizons_ms: frozenset[int], bornes_selection: int,
) -> FabriqueDeVariante:
    """Construit indice et seuils du TRAIN du fold, puis rend la fabrique.

    TOUT ce qui depend du marche (indice, seuils, heures) est precalcule ICI,
    avant le retour : le marche sort de portee et `executer` rechargera le
    sien. Pic transitoire d'un fold (~100 Mo), documente au budget
    d'`excedents_campagne`. Une fermeture qui capturerait `vues` retiendrait le
    marche entier pendant TOUTE la campagne — c'est la fuite que cette
    structure interdit, et qu'un test mesure sur la fermeture rendue.

    `horizons_ms` : les horizons DISTINCTS des variantes a servir — la
    saisonnalite mesure ses heures par horizon, et doit le faire avant de
    lacher le marche. Un horizon jamais annonce leve a l'appel, plutot que de
    servir les heures d'un autre.

    `bornes_selection` : B, le nombre de paires elues par les signaux transversaux
    — OBLIGATOIRE pour TOUS les noms (raison : `_selection_transversale`).

    RULING SP4 — SI `fade_de_spike` ARME UNE CAMPAGNE : le pre-filtre de
    mesurabilite (`univers_mesurable`) doit s'appliquer AU CHEMIN DE CAMPAGNE
    d'abord. Il n'est appele aujourd'hui que par la passe de departage ;
    `lancer_campagne._fabrique_par_fold` appelle cette fabrique sans filtre, et une
    paire dont le seuil n'est pas mesurable y ferait lever `seuil_spike` en pleine
    campagne au lieu d'etre ecartee et disclosee. Ce ruling ne vit nulle part
    ailleurs dans le depot : un repertoire de travail nettoye l'effacerait sans
    trace, et la campagne consomme un cran d'alpha irreversible.
    """
    if nom_signal not in NOMS_SIGNAUX:
        raise ValueError(f"signal inconnu : {nom_signal!r} (attendus : {NOMS_SIGNAUX})")
    if not horizons_ms:
        raise ValueError("aucun horizon : une fabrique sans variante a servir n'existe pas")
    marche = marche_du_fold(racine_klines, paires, fold)
    if nom_signal in PARAMETRES_TRANSVERSAUX:
        croise = _selection_transversale(nom_signal, marche, paires, fold, bornes_selection)
        return lambda variante: StrategieSignal(croise, variante)
    if nom_signal in NOMS_D_INDICE:
        # L'indice couvre train ET test : il est LU pendant le test, et
        # `IndiceDeMarche` ne rend que les jours clos avant l'instant demande.
        indice = construire_indice(marche, paires, fold.train_debut_ms, fold.test_fin_ms)
        signal_fixe = _signal_d_indice(nom_signal, indice, fold, fenetre_record_jours)
        return lambda variante: StrategieSignal(signal_fixe, variante)
    vues = _vues_completes(marche, paires)
    if nom_signal == "fade_de_spike":
        seuils = {p: seuil_spike(v, fold.train_debut_ms, fold.train_fin_ms)
                  for p, v in vues.items()}
        del vues, marche                                 # rien du marche ne survit
        signal_spike = FadeDeSpike(seuils)
        return lambda variante: StrategieSignal(signal_spike, variante)
    # saisonnalite : les heures se mesurent PAR HORIZON, toutes maintenant.
    heures_par_horizon = {h: heures_favorables(vues, fold.train_debut_ms, fold.train_fin_ms, h)
                          for h in sorted(horizons_ms)}
    del vues, marche                                     # rien du marche ne survit

    def fabrique(variante: Variante) -> StrategiePortefeuille:
        return StrategieSignal(Saisonnalite(heures_par_horizon[variante.horizon_ms]), variante)

    return fabrique


def _tourner_le_journal(racine_bases: Path, index_fold: int) -> Path:
    """Comprime `journal.sqlite` en flux vers `journal.fold{index_fold}.sqlite.gz`,
    puis supprime le brut : le fold suivant repart d'un journal neuf.

    Chaque ligne est preservee — ni troncature ni echantillonnage, la doctrine de
    `journal_campagne` est respectee a la lettre : le plafond refuse d'amputer, la
    rotation n'ampute rien. Le plafond devient ainsi PAR FOLD par construction : le
    fichier repart de zero a chaque fold, le `Journal` du harnais le recree a
    l'ouverture suivante. Le verdict ne lit jamais le journal ; seules les
    relectures d'audit le font, apres decompression (gunzip).

    Un fichier tourne DEJA PRESENT leve (ValueError nommant le chemin) — meme
    doctrine que la collision de run_id documentee en tete de `campagne.run_id_de` :
    deux runs dans le meme repertoire de bases se confondraient. Un `journal.sqlite`
    ABSENT apres le fold leve aussi, sans rien supprimer : un fold qui n'aurait rien
    journalise est un incident, pas un cas silencieux. `gzip.open` en flux avec
    `shutil.copyfileobj` : jamais le fichier entier (plusieurs Go au regime sature)
    en memoire.
    """
    brut = Path(racine_bases) / "journal.sqlite"
    tourne = Path(racine_bases) / f"journal.fold{index_fold}.sqlite.gz"
    if tourne.exists():
        raise ValueError(
            f"journal deja tourne pour le fold {index_fold} : {tourne} existe deja — "
            "deux runs dans le meme repertoire de bases se confondraient"
        )
    if not brut.exists():
        raise ValueError(
            f"journal absent apres le fold {index_fold} : {brut} — un fold qui n'aurait "
            "rien journalise est un incident, pas un cas silencieux"
        )
    with brut.open("rb") as source, gzip.open(tourne, "wb") as destination:
        shutil.copyfileobj(source, destination)
    brut.unlink()
    return tourne


def executer_fold_par_fold(
    racine_klines: Path, folds: list[Fold], variantes: list[Variante],
    fabrique_de_fold: Callable[[Fold], FabriqueDeVariante],
    racine_bases: Path, univers_par_fold: dict[int, list[str]], prefixe_run: str = "",
    **kwargs,
) -> dict[str, dict[int, ResultatFold]]:
    """`campagne.executer`, un fold a la fois : c'est ainsi qu'une fabrique fermee sur le fold
    (indice, seuils du train) devient possible SANS TOUCHER AU HARNAIS.

    `strategie_fabrique(variante)` ne connait pas le fold, or les signaux d'indice et les seuils
    sont par fold. Plutot que d'elargir le contrat du harnais, on l'appelle avec `folds=[fold]`
    et la fabrique de ce fold-la. `executer([fold], ...)` est semantiquement identique a l'appel
    groupe — le `run_id` porte deja le fold, et l'orchestrateur ne cumule rien d'un fold a
    l'autre — et un test le prouve : memes rendements, memes sequences de trades au bit pres.

    Le journal partage du repertoire de bases tourne APRES chaque fold (voir
    `_tourner_le_journal`) : la campagne 1 a ete arretee par la garde de plafond a
    10,52 Go apres 19/84 couples, faute de quoi elle en aurait projete ~46 Go. Le
    verdict ne lit jamais le journal — seules les baselines lisent le ledger — donc
    la rotation ne change aucun rendement, seulement l'empreinte disque.
    """
    resultats: dict[str, dict[int, ResultatFold]] = {v.nom: {} for v in variantes}
    for fold in folds:
        partiel = campagne.executer(
            racine_klines, [fold], variantes, fabrique_de_fold(fold), racine_bases,
            univers_par_fold={fold.index: univers_par_fold[fold.index]},
            prefixe_run=prefixe_run, **kwargs,
        )
        for nom, par_fold in partiel.items():
            resultats[nom].update(par_fold)
        _tourner_le_journal(racine_bases, fold.index)
    return resultats
