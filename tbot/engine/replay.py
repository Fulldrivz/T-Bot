"""Rejeu event-driven d'un segment continu.

Etat reinitialise au debut de chaque segment, position fermee de force a la fin,
y compris quand la boucle est interrompue par une exception. C'est ce qui
empeche de fabriquer un trade traversant un blackout, et ce qui empeche une
position orpheline de bloquer la reconciliation.
"""

from dataclasses import dataclass
from typing import Protocol

from tbot.core.ledger import Ledger
from tbot.core.sizing import position_size
from tbot.data.integrity import Segment
from tbot.engine.clock import BoundedView
from tbot.engine.journal import ACTION_ENTREE, ACTION_REJET, Journal


@dataclass(frozen=True)
class Intent:
    """Intention d'entree emise par une strategie."""

    pair: str
    stop_px: float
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


def _faute_de_contrat(intent: Intent, prix: float, pair_du_segment: str) -> str | None:
    """Verifie le contrat qu'une strategie doit respecter.

    Un manquement est un BUG de strategie, pas une condition de marche. Il est
    donc journalise (observabilite) ET releve (bruyant) : le transformer en rejet
    silencieux masquerait le bug, ce qui est exactement le defaut a eviter.
    """
    if intent.pair != pair_du_segment:
        return (
            f"paire {intent.pair!r} etrangere au segment {pair_du_segment!r} : contrat de "
            "strategie viole — les prix du segment ne valorisent pas une autre paire"
        )
    if not isinstance(intent.raison, str) or not intent.raison.strip():
        return "raison d'entree vide : contrat de strategie viole"
    if intent.stop_px >= prix:
        return f"stop_px ({intent.stop_px}) au-dessus du prix ({prix}) : contrat de strategie viole"
    return None


def _decision_id(segment: Segment, pair: str, ts_ms: int) -> str:
    """Identifiant unique d'une decision, porte par le segment qui l'a produite."""
    return f"{segment.id}:{pair}:{ts_ms}"


def _ouvrir(ctx: dict, segment: Segment, vue: BoundedView, intent: Intent) -> bool:
    """Tente d'ouvrir une position. Renvoie True si ouverte."""
    prix = vue.now.close
    decision_id = _decision_id(segment, intent.pair, vue.now.open_time_ms)

    faute = _faute_de_contrat(intent, prix, segment.pair)
    if faute is not None:
        ctx["journal"].enregistrer(
            decision_id, intent.pair, vue.now.open_time_ms, ACTION_REJET, faute,
            {"prix": prix, "stop": intent.stop_px},
        )
        raise ValueError(faute)

    qty = position_size(
        equity=ctx["ledger"].cash(),
        entry_px=prix,
        stop_px=intent.stop_px,
        open_notional=0.0,
    )
    if qty <= 0.0:
        ctx["journal"].enregistrer(
            decision_id, intent.pair, vue.now.open_time_ms, ACTION_REJET,
            "taille nulle : notional sous le minimum ou plafond atteint",
            {"prix": prix, "stop": intent.stop_px},
        )
        return False

    ctx["journal"].enregistrer(
        decision_id, intent.pair, vue.now.open_time_ms, ACTION_ENTREE, intent.raison,
        {"qty": qty, "prix": prix},
    )
    ctx["ledger"].record_entry(
        decision_id, intent.pair, qty, prix, ctx["spread_bps"], vue.now.open_time_ms
    )
    ctx["ouverte"] = {"decision_id": decision_id, "barre_entree": len(vue) - 1}
    return True


def _fermer(ctx: dict, vue: BoundedView, raison: str) -> None:
    ctx["ledger"].record_exit(
        ctx["ouverte"]["decision_id"], vue.now.close, ctx["spread_bps"],
        vue.now.open_time_ms, raison,
    )
    ctx["ouverte"] = None
    ctx["fermes"] += 1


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
        "ouverte": None, "fermes": 0, "barre_courante": 0,
    }
    # BoundedView convertit sa serie en tuple a la construction ; convertir ici
    # une seule fois evite de recopier toute la serie a chaque barre (O(n^2)).
    bougies = tuple(segment.bougies)
    termine = False
    try:
        for i in range(len(bougies)):
            ctx["barre_courante"] = i
            vue = BoundedView(bougies, i)
            if ctx["ouverte"] is not None:
                age = i - ctx["ouverte"]["barre_entree"]
                if age >= max_hold_bars:
                    _fermer(ctx, vue, "time_stop")
                    continue
            intent = strategie.on_bar(vue)
            if intent is not None:
                if ctx["ouverte"] is None:
                    _ouvrir(ctx, segment, vue, intent)
                else:
                    ctx["journal"].enregistrer(
                        _decision_id(segment, intent.pair, vue.now.open_time_ms),
                        intent.pair, vue.now.open_time_ms, ACTION_REJET,
                        "position deja ouverte : une seule position a la fois",
                        {"decision_ouverte": ctx["ouverte"]["decision_id"]},
                    )
        termine = True
    finally:
        # Une position orpheline bloque la reconciliation et reproduit le defaut
        # du systeme precedent : une position tenue sans donnees ni stop executable.
        if ctx["ouverte"] is not None:
            derniere = BoundedView(bougies, ctx["barre_courante"])
            raison = "fin_de_segment" if termine else "segment_interrompu"
            try:
                _fermer(ctx, derniere, raison)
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
