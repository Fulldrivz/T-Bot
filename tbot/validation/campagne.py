"""L'orchestrateur de campagne, au niveau PORTEFEUILLE.

Regime decide au S2.2 : `k_max` positions simultanees TOUTES PAIRES
CONFONDUES, avancees en pas de temps synchronise. Evaluer chaque paire
isolement puis additionner supposerait un capital infini et ignorerait que
deux signaux simultanes se disputent le meme argent — un rejeu mono-paire
independant mesurerait un systeme ~1 000x plus rapide que celui deploye.

Trois consequences structurelles :
  - `run_id` ne porte PAS la paire : un portefeuille est UN ledger par
    (fold, variante). Un ledger par paire rendrait `k_max` inapplicable et
    `open_notional` incalculable.
  - `position_size` recoit le VRAI `open_notional`. Code en dur a 0.0, le
    plafond portefeuille de 75 % ne serait jamais opposant : k_max positions
    a 25 % chacune atteindraient 125 %.
  - Isolation PAR FOLD : `Ledger` et `Journal` neufs par couple. Sans cela
    `cash()` cumule tout le run et la taille de position derive de -26,2 %
    entre le fold 0 et le fold 5.

Le pas de temps lui-meme — l'ordre impose fill / barrieres / decision — vit
dans `pas_de_campagne`, avec le detail de ce qui le rend non negociable.

LE COUT TRAVERSE : `executer` recoit `fee_bps` et le donne au `Ledger` de chaque
couple, qui le facture aux deux jambes et l'ecrit ligne a ligne. Il n'est plus un
forfait du module parce que les deux cotes de toute comparaison paient le meme
cout, ou la comparaison ment : `excedents_campagne` sert le MEME nombre aux
baselines, et un moteur restant a son forfait pendant qu'elles baissent (BNB :
7,5 bps/cote au lieu de 10) offrirait la difference a la strategie. Le defaut ne
bouge pas — `FEE_BPS_DEFAUT` — et `_executer_un_fold` l'exige SANS defaut, sans
quoi un appelant qui cesserait de le transmettre facturerait un taux jamais
declare. Un taux negatif leve a l'entree : une subvention, pas un cout.

LA VARIANTE GELEE LIE LA CAMPAGNE : `strategie_fabrique` RECOIT la variante,
et le moteur refuse toute intention dont les barrieres ne sont pas les siennes.
Sans cette laisse, trois des quatre variantes gelees etaient le meme
experiment, sequence de trades identique au bit pres.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import numpy as np

from tbot.core.costs import FEE_BPS_DEFAUT
from tbot.core.ledger import Ledger
from tbot.data.colonnes import MarcheAligne, PaireColonnes
from tbot.engine.barrieres import Barrieres
from tbot.engine.journal import Journal
from tbot.engine.replay import Intent
from tbot.validation.folds import Fold
from tbot.validation.journal_campagne import PLAFOND_JOURNAL_OCTETS_DEFAUT, verifier_plafond
from tbot.validation.marche_du_fold import marche_du_fold, paires_du_fold
from tbot.validation.pas_de_campagne import avancer_un_pas, cloturer_fold
from tbot.validation.verdict import ResultatFold, effet_minimal_detectable, rendement_sur_notionnel

# `effet_minimal_detectable` et la normalisation S6.3 vivent dans `verdict` ;
# ils restent lisibles ici, car c'est l'orchestrateur qui les rend au harnais.
__all__ = [
    "ResultatFold", "StrategiePortefeuille", "Variante", "effet_minimal_detectable",
    "executer", "rendement_sur_notionnel", "run_id_de",
]

CAPITAL_BASE = 10_000.0
"""Capital de depart de CHAQUE couple (fold, variante), jamais cumule."""

@dataclass(frozen=True, slots=True)
class Variante:
    """Un jeu de parametres evalue sur tous les folds. Compte au budget S7.3."""

    nom: str
    horizon_ms: int
    barrieres: Barrieres
    spread_bps: float

    def __post_init__(self) -> None:
        if not self.nom.strip():
            raise ValueError("une variante sans nom ne peut pas etre tracee dans le registre")
        if self.horizon_ms <= 0:
            raise ValueError(f"horizon_ms doit etre strictement positif, recu {self.horizon_ms}")
        if self.spread_bps < 0:
            raise ValueError(f"spread_bps ne peut pas etre negatif, recu {self.spread_bps}")


class StrategiePortefeuille(Protocol):
    """Contrat d'une strategie consommee par la campagne.

    `decider` recoit les colonnes de la paire TRONQUEES au pas courant : le
    futur n'est pas interdit, il n'est pas la.
    """

    def reset(self) -> None: ...

    def decider(self, vue: PaireColonnes) -> Intent | None: ...


def run_id_de(fold_index: int, variante: Variante, prefixe: str = "") -> str:
    """UN run par (fold, variante). La paire n'entre pas dans l'identite.

    `prefixe` porte la CAMPAGNE — le hash de gel court, que le pilote passe. Sans lui, deux
    campagnes successives dans le meme repertoire de bases partagent leurs run_id : la
    seconde relit les trades de la premiere sous le meme identifiant (mesure : 68 lignes
    apres la campagne 1, 135 apres la 2e, sous `fold0|12h-tp2-2c1`), ce qui gonfle le
    `n_trades` qui dimensionne la baseline « a nombre d'operations egal » et rabat les
    sorties hors fenetre sur le premier ou le dernier jour.
    """
    return f"{prefixe}|fold{fold_index}|{variante.nom}" if prefixe else \
        f"fold{fold_index}|{variante.nom}"


def _executer_un_fold(
    marche: MarcheAligne, ordre: list[str], fold: Fold, variante: Variante,
    strategie: StrategiePortefeuille, racine_bases: Path, k_max: int,
    plafond_journal_octets: int, fee_bps: float, prefixe_run: str = "",
) -> ResultatFold:
    """Rejoue un couple (fold, variante) et rend son verdict.

    `ordre` est l'univers du fold CLASSE PAR VOLUME DU TRAIN, tel que
    `paires_du_fold` le rend. Il traverse l'orchestrateur intact jusqu'a
    l'etape de decision : c'est lui qui decide quelles paires sont servies
    quand `k_max` borne la capacite."""
    run_id = run_id_de(fold.index, variante, prefixe_run)
    chemin_journal = racine_bases / "journal.sqlite"
    ctx = {
        "marche": marche, "variante": variante, "k_max": k_max, "strategie": strategie,
        "ledger": Ledger(racine_bases / "ledger.sqlite", run_id, CAPITAL_BASE, fee_bps),
        "journal": Journal(chemin_journal, run_id, batch=True),
        "chemin_journal": chemin_journal, "plafond_journal_octets": plafond_journal_octets,
        "ouvertes": {}, "en_attente": {}, "indice": 0, "dernier_vivant": {},
        "ordre": list(ordre),
    }
    strategie.reset()
    try:
        axe = marche.horodatages()
        depart = int(np.searchsorted(axe, fold.test_debut_ms, side="left"))
        fin = int(np.searchsorted(axe, fold.test_fin_ms, side="left"))
        if fin - depart < 2:
            raise ValueError(
                f"fenetre de test du fold {fold.index} trop courte : {fin - depart} pas")
        ctx["indice"] = depart
        try:
            for indice in range(depart, fin):
                ctx["indice"] = indice
                avancer_un_pas(ctx, indice, fin)
        finally:
            # Meme sur interruption : une position orpheline bloquerait la
            # reconciliation et reproduirait le defaut du systeme precedent. La
            # cloture se fait a la barre REELLEMENT atteinte : fermer a la
            # derniere barre du test apres une interruption au milieu vaudrait
            # remplir a un prix que le moteur n'a jamais vu.
            try:
                cloturer_fold(ctx, ctx["indice"])
            finally:
                # Imbrique : une cloture qui leve ne doit pas emporter la piste
                # d'audit du fold, qui est ce qu'on veut lire apres un incident.
                ctx["journal"].flush()
        verifier_plafond(ctx["chemin_journal"], ctx["plafond_journal_octets"])
        ctx["ledger"].reconcile(marks={})
        return ResultatFold(
            rendement=(ctx["ledger"].cash() - CAPITAL_BASE) / CAPITAL_BASE,
            rendement_sur_notionnel=rendement_sur_notionnel(ctx["ledger"]),
        )
    finally:
        # Les deux connexions sqlite sont rendues ICI, apres le verdict et apres
        # le flush : rien n'est commite ni annule par la fermeture, la piste
        # d'audit du fold est intacte. Le pilote de la passe supprime ensuite le
        # repertoire du couple, et `rmtree` sur des bases encore ouvertes ne rend
        # pas les blocs au systeme de fichiers.
        ctx["journal"].close()
        ctx["ledger"].close()


def executer(
    racine_klines: Path, folds: Iterable[Fold], variantes: Iterable[Variante],
    strategie_fabrique: Callable[[Variante], StrategiePortefeuille], racine_bases: Path,
    k_max: int = 3, plafond_journal_octets: int = PLAFOND_JOURNAL_OCTETS_DEFAUT,
    univers_par_fold: dict[int, list[str]] | None = None, prefixe_run: str = "",
    fee_bps: float = FEE_BPS_DEFAUT,
) -> dict[str, dict[int, ResultatFold]]:
    """Rejoue toutes les variantes sur tous les folds, au niveau portefeuille.

    Rend {nom de variante: {index de fold: ResultatFold}}, jamais cumule d'un
    fold a l'autre. Une strategie NEUVE par couple : `strategie_fabrique` est
    rappelee a chaque fois, AVEC la variante — c'est ainsi qu'une strategie
    sait sous quelles barrieres et quel horizon elle tourne, et le moteur
    refuse ensuite toute intention qui s'en ecarterait.
    `plafond_journal_octets` s'oppose a chaque fold.

    `univers_par_fold` impose l'univers, DEJA classe par volume : c'est par la
    que le pilote sert le MEME univers a la strategie et aux baselines. Le
    laisser a None fait recalculer `paires_du_fold`, ce qui convient a un usage
    isole mais laisserait les deux cotes de la barre diverger dans le harnais —
    mesure : 13 trades sur une paire que le benchmark avait ecartee.

    `prefixe_run` entre dans l'identite de chaque run : c'est ce qui cloisonne deux
    campagnes qui partagent un repertoire de bases.

    `fee_bps` est le taux facture a chaque jambe, ecrit ligne a ligne au ledger —
    doctrine du cout traversant en tete de module. Defaut inchange."""
    racine_klines, racine_bases = Path(racine_klines), Path(racine_bases)
    variantes = list(variantes)
    if k_max <= 0:
        raise ValueError(f"k_max doit etre strictement positif, recu {k_max}")
    if fee_bps < 0:
        # A l'ENTREE : un cout negatif est une subvention, et le decouvrir au
        # premier `record_exit` aurait deja consomme le rejeu.
        raise ValueError(f"fee_bps ne peut pas etre negatif, recu {fee_bps}")
    if not variantes:
        raise ValueError("aucune variante a executer")
    resultats: dict[str, dict[int, ResultatFold]] = {v.nom: {} for v in variantes}
    if len(resultats) != len(variantes):
        raise ValueError("deux variantes portent le meme nom : leurs runs se confondraient")
    racine_bases.mkdir(parents=True, exist_ok=True)

    for fold in folds:
        # L'univers du fold est classe par volume du train : cet ordre est
        # SERVI au moteur, il n'est pas informatif. Le retrier alphabetiquement
        # jetterait la selection que `paires_du_fold` vient de faire.
        paires = (paires_du_fold(racine_klines, fold) if univers_par_fold is None
                  else list(univers_par_fold[fold.index]))
        if not paires:
            raise ValueError(f"univers vide au fold {fold.index} : rien a rejouer")
        marche = marche_du_fold(racine_klines, paires, fold)
        for variante in variantes:
            resultats[variante.nom][fold.index] = _executer_un_fold(
                marche, paires, fold, variante, strategie_fabrique(variante), racine_bases,
                k_max, plafond_journal_octets, fee_bps, prefixe_run,
            )
    return resultats
