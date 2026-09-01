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

L'ordre de boucle est celui, impose, du rejeu mono-paire (Task 4) : une
intention emise en voyant la barre i se remplit a l'OUVERTURE de i+1, les
barrieres sont evaluees intrabarre par le moteur, et la strategie ne voit que
le passe — ici parce que sa vue est une tranche numpy s'arretant au pas courant.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import numpy as np

from tbot.core.costs import FEE_BPS_DEFAUT
from tbot.core.ledger import Ledger
from tbot.core.sizing import position_size
from tbot.core.types import Candle
from tbot.data.colonnes import OUVERTURE, MarcheAligne, PaireColonnes
from tbot.engine.barrieres import Barrieres, evaluer
from tbot.engine.journal import ACTION_ENTREE, ACTION_REJET, Journal
from tbot.engine.replay import Intent
from tbot.validation.folds import Fold
from tbot.validation.journal_campagne import (
    PAIRE_PORTEFEUILLE,
    PLAFOND_JOURNAL_OCTETS_DEFAUT,
    censurer_kmax,
    verifier_plafond,
)
from tbot.validation.marche_du_fold import marche_du_fold, paires_du_fold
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


def run_id_de(fold_index: int, variante: Variante) -> str:
    """UN run par (fold, variante). La paire n'entre pas dans l'identite."""
    return f"fold{fold_index}|{variante.nom}"


def _ts(ctx: dict, indice: int) -> int:
    return int(ctx["marche"].horodatages()[indice])


def _decision_id(ctx: dict, pair: str, ts_ms: int, phase: str = "") -> str:
    """Identifiant auto-descriptif : run, paire, instant, phase du pas.

    La phase distingue les moments ou la meme paire est jugee au MEME
    horodatage (remplissage, signal, censure, cloture) : sans elle, deux
    lignes de meme cle feraient lever l'index d'unicite du journal."""
    suffixe = f"#{phase}" if phase else ""
    return f"{ctx['ledger'].run_id}|{pair}:{ts_ms}{suffixe}"


def _rejeter(ctx: dict, pair: str, ts_ms: int, raison: str, phase: str = "") -> None:
    """Journalise une contrefactuelle. Un rejet n'engage aucun capital."""
    ctx["journal"].enregistrer(
        _decision_id(ctx, pair, ts_ms, phase), pair, ts_ms, ACTION_REJET, raison
    )


def _bougie(marche: MarcheAligne, pair: str, indice: int) -> Candle:
    """La bougie courante d'une paire, materialisee pour evaluer ses barrieres.

    Seules les positions OUVERTES en produisent une : au plus k_max par pas,
    contre une par paire et par pas si le magasin rendait des objets."""
    v = marche.vue_a(pair, indice)
    return Candle(
        open_time_ms=int(v.open_time_ms[-1]), open=float(v.open[-1]), high=float(v.high[-1]),
        low=float(v.low[-1]), close=float(v.close[-1]), volume=float(v.volume[-1]),
    )


def _notionnel_ouvert(ctx: dict) -> float:
    """Le VRAI notionnel engage : c'est ce qui rend le plafond de 75 % opposant."""
    return sum(pos["notional"] for pos in ctx["ouvertes"].values())


def _equity(ctx: dict, prix: dict) -> float | None:
    """Equity mark-to-market a l'OUVERTURE, ou None si une position ne cote pas.

    A l'OUVERTURE et non au close : elle dimensionne un fill qui s'execute a
    l'ouverture de CETTE barre, instant ou le close n'a pas encore imprime.
    Marquer au close donnait a `position_size` et au plafond de 75 % une barre
    de futur — mesure sur un fold : -3,024911 % contre -3,034081 % honnete,
    soit 0,92 pb offerts a la strategie. Spec S6.1 : aucun prix de la barre de
    decision.

    Aucune valeur de repli : dimensionner sur une equity partiellement inconnue
    substituerait un prix plausible a un prix absent."""
    marks = {p: prix[p][OUVERTURE] for p in ctx["ouvertes"] if p in prix}
    if len(marks) < len(ctx["ouvertes"]):
        return None
    return ctx["ledger"].equity(marks)


def _engager(
    ctx: dict, pair: str, intent: Intent, qty: float, entry_px: float, ts: int,
    equity: float, ouvert: float,
) -> None:
    """Engage le capital, PUIS l'etat interne, journalise en dernier.

    Meme ordre qu'au rejeu mono-paire : un journal-d'abord laisserait une ligne
    d'entree fantome sans trade, et un etat interne pose apres le journal
    laisserait, si celui-ci tombe, une position engagee que la boucle ne suit
    pas — donc que la cloture de fold ne fermerait pas."""
    decision_id = _decision_id(ctx, pair, ts)
    ctx["ledger"].record_entry(decision_id, pair, qty, entry_px, ctx["variante"].spread_bps, ts)
    ctx["ouvertes"][pair] = {
        "decision_id": decision_id,
        "barrieres": intent.barrieres,
        "entry_px": entry_px,
        "notional": qty * entry_px,
        "entree_ts_ms": ts,
    }
    ctx["journal"].enregistrer(
        decision_id, pair, ts, ACTION_ENTREE, intent.raison,
        # Les DEUX termes du plafond portefeuille au moment ou il a ete
        # applique : sans eux, une exposition relevee dans le ledger ne serait
        # rapportable qu'au capital de depart, jamais au plafond reellement
        # oppose (75 % de l'equity, qui en derive des le premier trade ferme).
        {"qty": qty, "prix": entry_px, "equity": equity, "notional_ouvert": ouvert},
    )


def _tenter_ouverture(ctx: dict, pair: str, intent: Intent, prix: dict, ts: int) -> None:
    """Remplit une intention a l'ouverture du pas courant, sous les plafonds."""
    if len(ctx["ouvertes"]) >= ctx["k_max"]:
        _rejeter(ctx, pair, ts, f"k_max={ctx['k_max']} positions deja ouvertes")
        return
    equity = _equity(ctx, prix)
    if equity is None:
        _rejeter(ctx, pair, ts, "portefeuille non valorisable : une position ouverte ne cote pas")
        return
    entry_px = prix[pair][OUVERTURE]
    _, stop_px = intent.barrieres.prix(entry_px)
    ouvert = _notionnel_ouvert(ctx)
    qty = position_size(equity=equity, entry_px=entry_px, stop_px=stop_px, open_notional=ouvert)
    if qty <= 0.0:
        _rejeter(ctx, pair, ts, "taille nulle : notional sous le minimum ou plafond atteint")
        return
    _engager(ctx, pair, intent, qty, entry_px, ts, equity, ouvert)


def _remplir_en_attente(ctx: dict, indice: int, prix: dict) -> None:
    """Etape 1 du pas : les intentions du pas precedent se remplissent ICI."""
    en_attente, ctx["en_attente"] = ctx["en_attente"], {}
    ts = _ts(ctx, indice)
    for pair, intent in en_attente.items():
        if pair not in prix:
            _rejeter(ctx, pair, ts, "paire sans cotation a l'ouverture : intention abandonnee")
            continue
        _tenter_ouverture(ctx, pair, intent, prix, ts)


def _fermer(ctx: dict, pair: str, prix_sortie: float, ts: int, raison: str) -> None:
    ctx["ledger"].record_exit(
        ctx["ouvertes"][pair]["decision_id"], prix_sortie, ctx["variante"].spread_bps, ts, raison
    )
    del ctx["ouvertes"][pair]


def _fermer_les_touchees(ctx: dict, indice: int, prix: dict) -> None:
    """Etape 2 du pas : barrieres de TOUTES les positions, puis butoir d'horizon.

    Une position dont la paire ne cote pas ici n'est ni evaluee ni fermee : on
    ne la valorise pas au prix d'une autre minute. Elle est reprise des que sa
    paire cote, et fermee d'office a la cloture du fold sinon."""
    ts = _ts(ctx, indice)
    for pair, pos in list(ctx["ouvertes"].items()):
        if pair not in prix:
            continue
        touche = evaluer(pos["barrieres"], pos["entry_px"], _bougie(ctx["marche"], pair, indice))
        if touche is not None:
            raison, prix_sortie = touche
            _fermer(ctx, pair, prix_sortie, ts, raison)
            continue
        if ts - pos["entree_ts_ms"] >= ctx["variante"].horizon_ms:
            _fermer(ctx, pair, prix[pair][OUVERTURE], ts, "horizon")


def _verifier_contrat(ctx: dict, intent: Intent, pair: str, ts: int) -> None:
    """Un manquement est un BUG de strategie : journalise ET releve. Le
    transformer en rejet silencieux masquerait le bug."""
    if intent.pair != pair:
        faute = (f"paire {intent.pair!r} etrangere a la paire interrogee {pair!r} : contrat de "
                 "strategie viole — les prix interroges ne valorisent pas une autre paire")
    elif not isinstance(intent.raison, str) or not intent.raison.strip():
        faute = "raison d'entree vide : contrat de strategie viole"
    else:
        return
    _rejeter(ctx, pair, ts, faute, phase="signal")
    raise ValueError(faute)


def _ouvrir_si_possible(ctx: dict, indice: int, prix: dict, fin: int) -> None:
    """Etape 3 du pas : la strategie decide, tant qu'il reste de la place.

    La capacite compte les positions ouvertes ET les intentions en attente :
    une intention est une position a l'ouverture suivante, et l'omettre
    laisserait k_max + len(en_attente) positions coexister. Chaque paire
    interrogee produit une ligne de journal, entree ou rejet ; celles que la
    capacite epuisee laisse de cote sont declarees en bloc (censure)."""
    capacite = ctx["k_max"] - len(ctx["ouvertes"]) - len(ctx["en_attente"])
    ts = _ts(ctx, indice)
    disponibles = sorted(prix)
    examinees = 0
    for pair in disponibles:
        if capacite <= 0:
            break
        examinees += 1
        if pair in ctx["ouvertes"] or pair in ctx["en_attente"]:
            continue
        intent = ctx["strategie"].decider(ctx["marche"].vue_a(pair, indice))
        if intent is None:
            _rejeter(ctx, pair, ts, "aucun signal", phase="signal")
            continue
        _verifier_contrat(ctx, intent, pair, ts)
        if indice + 1 >= fin:
            _rejeter(ctx, pair, ts, "aucune ouverture suivante dans le test", phase="signal")
            continue
        ctx["en_attente"][pair] = intent
        capacite -= 1
    if examinees < len(disponibles):
        # Ces paires n'ont pas ete refusees : elles n'ont pas ete VUES. Sans
        # cette ligne, leur absence du journal serait indiscernable d'un refus.
        censurer_kmax(ctx["journal"], _decision_id(ctx, PAIRE_PORTEFEUILLE, ts, "censure"),
                      ts, len(disponibles) - examinees, len(disponibles))


def _avancer_un_pas(ctx: dict, indice: int, fin: int) -> None:
    """Un pas de temps, dans l'ordre exact impose par le look-ahead."""
    prix = ctx["marche"].prix_a(indice)
    _remplir_en_attente(ctx, indice, prix)
    _fermer_les_touchees(ctx, indice, prix)
    _ouvrir_si_possible(ctx, indice, prix, fin)


def _derniere_bougie(marche: MarcheAligne, pair: str, indice: int) -> Candle:
    """La bougie de `pair` au pas `indice`, ou a sa derniere cotation anterieure."""
    for j in range(indice, -1, -1):
        try:
            return _bougie(marche, pair, j)
        except KeyError:
            continue
    raise KeyError(f"{pair!r} n'a aucune cotation jusqu'au pas {indice}")


def _cloturer_fold(ctx: dict, dernier: int) -> None:
    """Aucune position ne deborde du fold : tout est ferme a la derniere barre.

    10,00 % des entrees a 3 jours deborderaient sinon, et une position
    orpheline bloquerait la reconciliation. Une paire qui ne cote plus est
    fermee a sa DERNIERE cotation connue — jamais au prix d'une autre paire,
    jamais a zero. Seul fill au close du moteur : il n'existe pas d'ouverture
    suivante dans la fenetre de test."""
    ts = _ts(ctx, dernier)
    for pair in list(ctx["en_attente"]):
        # Phase propre : sur interruption, la meme paire a pu etre rejetee au
        # remplissage du MEME pas, et deux lignes de meme cle feraient lever
        # l'index d'unicite du journal — masquant l'incident d'origine.
        _rejeter(ctx, pair, ts, "fin de fold : intention jamais executable", phase="cloture")
    ctx["en_attente"].clear()
    for pair in list(ctx["ouvertes"]):
        bougie = _derniere_bougie(ctx["marche"], pair, dernier)
        _fermer(ctx, pair, bougie.close, bougie.open_time_ms, "fin_de_fold")


def _executer_un_fold(
    marche: MarcheAligne, fold: Fold, variante: Variante, strategie: StrategiePortefeuille,
    racine_bases: Path, k_max: int, plafond_journal_octets: int,
) -> ResultatFold:
    """Rejoue un couple (fold, variante) et rend son verdict."""
    run_id = run_id_de(fold.index, variante)
    chemin_journal = racine_bases / "journal.sqlite"
    ctx = {
        "marche": marche, "variante": variante, "k_max": k_max, "strategie": strategie,
        "ledger": Ledger(racine_bases / "ledger.sqlite", run_id, CAPITAL_BASE, FEE_BPS_DEFAUT),
        "journal": Journal(chemin_journal, run_id, batch=True),
        "chemin_journal": chemin_journal, "plafond_journal_octets": plafond_journal_octets,
        "ouvertes": {}, "en_attente": {}, "indice": 0,
    }
    strategie.reset()
    axe = marche.horodatages()
    depart = int(np.searchsorted(axe, fold.test_debut_ms, side="left"))
    fin = int(np.searchsorted(axe, fold.test_fin_ms, side="left"))
    if fin - depart < 2:
        raise ValueError(f"fenetre de test du fold {fold.index} trop courte : {fin - depart} pas")
    ctx["indice"] = depart
    try:
        for indice in range(depart, fin):
            ctx["indice"] = indice
            _avancer_un_pas(ctx, indice, fin)
    finally:
        # Meme sur interruption : une position orpheline bloquerait la
        # reconciliation et reproduirait le defaut du systeme precedent. La
        # cloture se fait a la barre REELLEMENT atteinte : fermer a la
        # derniere barre du test apres une interruption au milieu vaudrait
        # remplir a un prix que le moteur n'a jamais vu.
        try:
            _cloturer_fold(ctx, ctx["indice"])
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


def executer(
    racine_klines: Path, folds: Iterable[Fold], variantes: Iterable[Variante],
    strategie_fabrique: Callable[[], StrategiePortefeuille], racine_bases: Path, k_max: int = 3,
    plafond_journal_octets: int = PLAFOND_JOURNAL_OCTETS_DEFAUT,
) -> dict[str, dict[int, ResultatFold]]:
    """Rejoue toutes les variantes sur tous les folds, au niveau portefeuille.

    Rend {nom de variante: {index de fold: ResultatFold}}, jamais cumule d'un
    fold a l'autre. Une strategie NEUVE par couple : `strategie_fabrique` est
    rappelee a chaque fois. `plafond_journal_octets` s'oppose a chaque fold."""
    racine_klines, racine_bases = Path(racine_klines), Path(racine_bases)
    variantes = list(variantes)
    if k_max <= 0:
        raise ValueError(f"k_max doit etre strictement positif, recu {k_max}")
    if not variantes:
        raise ValueError("aucune variante a executer")
    resultats: dict[str, dict[int, ResultatFold]] = {v.nom: {} for v in variantes}
    if len(resultats) != len(variantes):
        raise ValueError("deux variantes portent le meme nom : leurs runs se confondraient")
    racine_bases.mkdir(parents=True, exist_ok=True)

    for fold in folds:
        marche = marche_du_fold(racine_klines, paires_du_fold(racine_klines, fold), fold)
        for variante in variantes:
            resultats[variante.nom][fold.index] = _executer_un_fold(
                marche, fold, variante, strategie_fabrique(), racine_bases, k_max,
                plafond_journal_octets,
            )
    return resultats
