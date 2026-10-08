"""Lecture des flux d'une session : cotation du tic, sante du flux, bougies closes.

Extrait du pilote (limite de 400 lignes). Fonctions prenant le pilote : elles ecrivent
le journal live et l'etat, jamais le ledger. Une erreur de flux est un INCIDENT, jamais
une panne de session ; une cotation d'une autre paire est un bug (levee).
"""

from tbot.core.types import Candle
from tbot.poste.cotation import CotationSpot

ERREURS_FLUX = (ConnectionError, OSError, ValueError, TimeoutError)


def source_de(pilote) -> str:
    return "synthetic" if pilote.config.feed_mode == "synthetic" else "binance_public"


def sante_du_flux(pilote, maintenant: int) -> None:
    depuis = pilote.etat.last_quote_received_ms
    if depuis is None:
        depuis = pilote.config.created_at_ms
    if maintenant - depuis >= pilote.config.ttl_ms:
        pilote.etat.feed_health = "disconnected"
    elif pilote._tics_sans_cotation >= 2:
        pilote.etat.feed_health = "stale"


def lire_cotation(pilote, maintenant: int) -> CotationSpot | None:
    """La cotation du tic, journalisee AVANT tout usage ; None sur coupure (incident ouvert
    une seule fois par coupure)."""
    try:
        cotation = pilote.cotations.cotation()
    except ERREURS_FLUX as exc:
        pilote._tics_sans_cotation += 1
        if pilote._incident_flux is None:
            pilote._mutation = True
            pilote._incident_flux = pilote.journal.enregistrer_incident(
                "flux", maintenant, {"erreur": f"{type(exc).__name__}: {exc}"}
            )
        sante_du_flux(pilote, maintenant)
        return None
    if cotation.pair != pilote.config.instrument:
        raise ValueError(f"cotation {cotation.pair!r} etrangere a {pilote.config.instrument!r}")
    pilote.journal.enregistrer_cotation(cotation, "tick")
    pilote._marque, pilote._tics_sans_cotation = cotation, 0
    if pilote._incident_flux is not None:
        pilote.journal.clore_incident(pilote._incident_flux, maintenant)
        pilote._incident_flux, pilote._mutation = None, True
    pilote.etat.last_quote_received_ms, pilote.etat.feed_health = cotation.t_recu_ms, "fresh"
    return cotation


def lire_bougies(pilote, maintenant: int) -> list[Candle]:
    """Les bougies closes NOUVELLES (a la cadence declaree), journalisees ; jamais bloquant.
    Rend la liste recue pour que le bot decide sur la derniere ; [] sinon."""
    if maintenant - pilote._derniere_lecture_bougies_ms < pilote.config.cadence_bougies_ms:
        return []
    pilote._derniere_lecture_bougies_ms = maintenant
    try:
        nouvelles = pilote.bougies.bougies_closes(maintenant)
    except ERREURS_FLUX as exc:
        pilote.journal.enregistrer_incident(
            "bougies", maintenant, {"erreur": f"{type(exc).__name__}: {exc}"}
        )
        return []
    for b in nouvelles:
        pilote.journal.enregistrer_bougie(
            pilote.config.instrument,
            b.open_time_ms,
            b.open,
            b.high,
            b.low,
            b.close,
            b.volume,
            maintenant,
            source_de(pilote),
        )
        pilote.etat.last_closed_bar_ms = b.open_time_ms
    return list(nouvelles)


def detecter_veille(pilote, maintenant: int) -> tuple[int, int] | None:
    """Le processus est reste vivant mais l'horloge a saute (veille du Mac) : l'ecart entre
    deux tics depasse le TTL. Rend le segment (debut, fin) ; ne journalise rien (I3, §7)."""
    precedent, pilote._dernier_tic_ms = pilote._dernier_tic_ms, maintenant
    if precedent is None or maintenant - precedent <= pilote.config.ttl_ms:
        return None
    return precedent, maintenant


def _franchissements(pilote, debut: int, fin: int, bougies: list[Candle]) -> list[dict]:
    """Pour chaque position tenue pendant l'absence, la PREMIERE barriere touchee par une bougie
    du segment. Constat seulement : la sortie se remplira a une cotation recue apres le retour."""
    notes = []
    for decision_id, p in pilote._positions.items():
        for b in bougies:
            if not (debut <= b.open_time_ms < fin and b.open_time_ms >= p.entree_ms):
                continue
            barriere = (
                "stop_loss" if b.low <= p.sl_px else "take_profit" if b.high >= p.tp_px else None
            )
            if barriere is not None:
                notes.append(
                    {
                        "decision_id": decision_id,
                        "barriere": barriere,
                        "open_time_ms": b.open_time_ms,
                    }
                )
                break
    return notes


def declarer_veille(pilote, segment: tuple[int, int], bougies: list[Candle]) -> None:
    """Incident `veille` clos (debut, fin, duree, franchissements) et segment degrade."""
    debut, fin = segment
    details = {
        "duree_ms": fin - debut,
        "franchissements": _franchissements(pilote, debut, fin, bougies),
    }
    incident = pilote.journal.enregistrer_incident("veille", debut, details)
    pilote.journal.clore_incident(incident, fin)
    pilote.etat.segments_degrades.append([debut, fin])
    pilote._mutation = True
