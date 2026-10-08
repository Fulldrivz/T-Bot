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
