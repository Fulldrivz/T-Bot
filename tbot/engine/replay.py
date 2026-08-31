"""Rejeu event-driven d'un segment continu.

Etat reinitialise au debut de chaque segment, position fermee de force a la fin,
y compris quand la boucle est interrompue par une exception. C'est ce qui
empeche de fabriquer un trade traversant un blackout, et ce qui empeche une
position orpheline de bloquer la reconciliation.

Le fill respecte l'ordre causal : une decision prise en voyant la bougie i
s'execute a l'ouverture de i+1, jamais a son close. Mesure sur donnees reelles :
un fill au close offrait 0,0275 % par aller-retour, 10,2 % du plancher de cout,
gratuitement a la strategie. Les barrieres (take-profit / stop-loss) sont
evaluees par le moteur, intrabarre, jamais par la strategie.
"""

from dataclasses import dataclass
from typing import Protocol

from tbot.core.ledger import Ledger
from tbot.core.sizing import position_size
from tbot.data.integrity import Segment
from tbot.engine.barrieres import Barrieres, evaluer
from tbot.engine.clock import BoundedView
from tbot.engine.journal import ACTION_ENTREE, ACTION_REJET, Journal


@dataclass(frozen=True, slots=True)
class Intent:
    """Intention d'entree emise par une strategie.

    Le stop n'est plus un prix mais une barriere en pourcentage : c'est le
    moteur qui les evalue, intrabarre, et jamais la strategie.
    """

    pair: str
    barrieres: Barrieres
    raison: str


class Strategy(Protocol):
    """Contrat d'une strategie consommee par replay()."""

    def reset(self) -> None: ...

    def on_bar(self, vue: BoundedView) -> Intent | None: ...


class FermetureImpossible(Exception):
    """La fermeture forcee d'une position a echoue : le run est invalide.

    L'incident d'origine reste accessible via la chaine __context__ / __cause__.
    On ne pretend pas reparer l'irreparable : on nomme la position laissee ouverte
    pour qu'un operateur puisse la retrouver.
    """


def _faute_de_contrat(intent: Intent, pair_du_segment: str) -> str | None:
    """Verifie le contrat qu'une strategie doit respecter.

    Un manquement est un BUG de strategie, pas une condition de marche. Il est
    donc journalise (observabilite) ET releve (bruyant) : le transformer en rejet
    silencieux masquerait le bug, ce qui est exactement le defaut a eviter.

    Le stop n'est plus compare a un prix ici : Barrieres se valide elle-meme
    dans son __post_init__ (tp_pct >= 2 %, sl_pct > 0), avant meme qu'un Intent
    ne puisse exister. Il ne reste donc que deux fautes possibles : une paire
    etrangere au segment, et une raison vide.
    """
    if intent.pair != pair_du_segment:
        return (
            f"paire {intent.pair!r} etrangere au segment {pair_du_segment!r} : contrat de "
            "strategie viole — les prix du segment ne valorisent pas une autre paire"
        )
    if not isinstance(intent.raison, str) or not intent.raison.strip():
        return "raison d'entree vide : contrat de strategie viole"
    return None


def _decision_id(segment: Segment, pair: str, ts_ms: int, run_id: str) -> str:
    """Identifiant d'une decision, prefixe par le run_id qui l'a produite.

    Ce n'est PAS une protection anti-collision supplementaire : les index
    uniques du ledger et du journal portent deja (run_id, decision_id[, action])
    en colonnes separees, donc deux runs de run_id distincts ne collisionnent
    jamais, quel que soit le contenu de decision_id — meme un decision_id brut
    identique entre deux run_id differents passe l'index composite. Le
    benefice ici est la tracabilite : un identifiant auto-descriptif, lisible
    seul et rattachable a son fold, sa variante et son spread sans rejoindre
    la colonne run_id.
    """
    return f"{run_id}|{segment.id}:{pair}:{ts_ms}"


def _engager(
    ctx: dict, decision_id: str, intent: Intent, qty: float, prix_fill: float, vue: BoundedView
) -> None:
    """Engage le capital, PUIS l'etat interne, journalise en dernier.

    Ordre inverse de SP2 pour une entree ACCEPTEE. Un journal-d'abord suivi
    d'un echec de record_entry laissait une ligne "entry" fantome sans trade
    (trace sans capital, divergence ledger/journal — le mode du systeme
    precedent) : le ledger passe donc en premier. Mais un ledger-d'abord dont
    l'etat interne (ctx["ouverte"]) ne prend effet qu'apres le journal laisse,
    si le journal tombe a son tour, une ligne de ledger que le moteur ne suit
    pas : le `finally` de replay() ne la ferme pas (ouverte is None), et le
    systeme echoue OUVERT — capital engage, position jamais suivie ni
    signalee. L'etat interne prend donc effet des que le capital est engage,
    avant le journal, qui reste la derniere etape car il n'engage plus rien.
    """
    ctx["ledger"].record_entry(
        decision_id, intent.pair, qty, prix_fill, ctx["spread_bps"], vue.now.open_time_ms
    )
    ctx["ouverte"] = {
        "decision_id": decision_id,
        "barre_entree": len(vue) - 1,
        "barrieres": intent.barrieres,
        "entry_px": prix_fill,
    }
    ctx["journal"].enregistrer(
        decision_id, intent.pair, vue.now.open_time_ms, ACTION_ENTREE, intent.raison,
        {"qty": qty, "prix": prix_fill},
    )


def _ouvrir(
    ctx: dict, segment: Segment, vue: BoundedView, intent: Intent, prix_fill: float
) -> bool:
    """Tente d'ouvrir une position au prix_fill (l'ouverture de la barre courante).

    Renvoie True si ouverte. prix_fill est fourni par l'appelant : cette
    fonction ne lit plus vue.now.close, qui serait un look-ahead d'une barre.
    """
    decision_id = _decision_id(segment, intent.pair, vue.now.open_time_ms, ctx["ledger"].run_id)

    faute = _faute_de_contrat(intent, segment.pair)
    if faute is not None:
        # Un rejet n'engage rien : la ligne de journal precede toujours, sans risque
        # de divergence puisqu'aucune ecriture de ledger ne peut la contredire.
        ctx["journal"].enregistrer(
            decision_id, intent.pair, vue.now.open_time_ms, ACTION_REJET, faute,
            {"prix": prix_fill},
        )
        raise ValueError(faute)

    _, sl = intent.barrieres.prix(prix_fill)
    qty = position_size(
        equity=ctx["ledger"].cash(),
        entry_px=prix_fill,
        stop_px=sl,
        open_notional=0.0,
    )
    if qty <= 0.0:
        ctx["journal"].enregistrer(
            decision_id, intent.pair, vue.now.open_time_ms, ACTION_REJET,
            "taille nulle : notional sous le minimum ou plafond atteint",
            {"prix": prix_fill},
        )
        return False

    _engager(ctx, decision_id, intent, qty, prix_fill, vue)
    return True


def _fermer(ctx: dict, vue: BoundedView, raison: str, prix_fill: float) -> None:
    ctx["ledger"].record_exit(
        ctx["ouverte"]["decision_id"], prix_fill, ctx["spread_bps"],
        vue.now.open_time_ms, raison,
    )
    ctx["ouverte"] = None
    ctx["fermes"] += 1


def _traiter_barre(ctx: dict, segment: Segment, strategie: Strategy, vue: BoundedView,
                    i: int, n: int, max_hold_bars: int) -> None:
    """Un pas de la boucle de replay, dans l'ordre exact impose par le look-ahead.

    1. Une intention de la barre precedente se remplit a CETTE ouverture.
    2. Les barrieres sont evaluees sur la bougie courante, intrabarre.
    3. La strategie decide, en ne voyant que le passe.
    """
    if ctx["en_attente"] is not None:
        intent = ctx["en_attente"]
        ctx["en_attente"] = None
        _ouvrir(ctx, segment, vue, intent, prix_fill=vue.now.open)

    if ctx["ouverte"] is not None:
        touche = evaluer(ctx["ouverte"]["barrieres"], ctx["ouverte"]["entry_px"], vue.now)
        if touche is not None:
            raison, prix = touche
            _fermer(ctx, vue, raison, prix_fill=prix)
            return
        if i - ctx["ouverte"]["barre_entree"] >= max_hold_bars:
            _fermer(ctx, vue, "time_stop", prix_fill=vue.now.open)
            return

    intent = strategie.on_bar(vue)
    if intent is None:
        return
    if ctx["ouverte"] is not None or ctx["en_attente"] is not None:
        ctx["journal"].enregistrer(
            _decision_id(segment, intent.pair, vue.now.open_time_ms, ctx["ledger"].run_id),
            intent.pair, vue.now.open_time_ms, ACTION_REJET,
            "position deja ouverte ou entree deja en attente",
        )
        return
    if i + 1 >= n:
        ctx["journal"].enregistrer(
            _decision_id(segment, intent.pair, vue.now.open_time_ms, ctx["ledger"].run_id),
            intent.pair, vue.now.open_time_ms, ACTION_REJET,
            "aucune ouverture suivante disponible : intention non executable",
        )
        return
    ctx["en_attente"] = intent


def replay(
    segment: Segment,
    strategie: Strategy,
    ledger: Ledger,
    journal: Journal,
    spread_bps: float = 5.0,
    max_hold_bars: int = 720,
) -> int:
    """Rejoue un segment. Renvoie le nombre de trades fermes."""
    strategie.reset()
    ctx = {
        "ledger": ledger, "journal": journal, "spread_bps": spread_bps,
        "ouverte": None, "en_attente": None, "fermes": 0, "barre_courante": 0,
    }
    # BoundedView convertit sa serie en tuple a la construction ; convertir ici
    # une seule fois evite de recopier toute la serie a chaque barre (O(n^2)).
    bougies = tuple(segment.bougies)
    n = len(bougies)
    termine = False
    try:
        for i in range(n):
            ctx["barre_courante"] = i
            vue = BoundedView(bougies, i)
            _traiter_barre(ctx, segment, strategie, vue, i, n, max_hold_bars)
        termine = True
    finally:
        # Une position orpheline bloque la reconciliation et reproduit le defaut
        # du systeme precedent : une position tenue sans donnees ni stop executable.
        if ctx["ouverte"] is not None:
            derniere = BoundedView(bougies, ctx["barre_courante"])
            raison = "fin_de_segment" if termine else "segment_interrompu"
            try:
                # Seul fill au close qui subsiste dans tout le moteur : il n'existe
                # pas d'ouverture suivante pour fermer cette position (c'est la
                # derniere barre du segment, ou une interruption l'y a laissee).
                # Concerne au plus une barre par segment.
                _fermer(ctx, derniere, raison, prix_fill=derniere.now.close)
            # BaseException et non Exception : un KeyboardInterrupt pendant la
            # fermeture forcee laissait une position orpheline SANS lever
            # FermetureImpossible. Le `raise ... from` conserve la chaine,
            # donc rien n'est avale.
            except BaseException as echec:
                raise FermetureImpossible(
                    f"position {ctx['ouverte']['decision_id']} laissee OUVERTE : {echec}"
                ) from echec
    # Aucune position n'est ouverte a ce stade (fermeture forcee garantie ci-dessus),
    # donc marks={} est toujours suffisant. Spec S6.2 : l'invariant est verifie par
    # le moteur, pas par la bonne volonte de l'appelant.
    ledger.reconcile(marks={})
    return ctx["fermes"]
