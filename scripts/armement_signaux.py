#!/usr/bin/env python3
"""La fabrique par fold : indice + seuils du train + gabarit, pour un signal nomme.

Les signaux d'indice et les seuils sont PAR FOLD ; `strategie_fabrique(variante)`
ne connait pas le fold. Ce module ferme la fabrique sur le fold : le lanceur
appelle `campagne.executer` fold par fold avec la fabrique de chacun. Le harnais
n'est pas touche — `executer([fold], ...)` est semantiquement identique a l'appel
groupe (le `run_id` porte deja le fold), et un test le prouve.
"""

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


def fabrique_du_fold(
    racine_klines: Path, fold: Fold, paires: list[str], nom_signal: str,
    fenetre_record_jours: int, horizons_ms: frozenset[int],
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
    return resultats
