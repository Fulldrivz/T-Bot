"""Reprise d'une session depuis ses bases : reconciliation write-ahead, positions, sorties.

Deux bases, deux transactions (spec §2) : une ligne `en_cours_de_fill` du journal live sans
son ecriture au ledger est rejouee avec la MEME cotation et le MEME prix ; l'inverse est
clos au statut final. Rien n'est devine : les barrieres d'un ordre sont relues PAR ORDRE.
"""

from tbot.core.ledger import Ledger
from tbot.poste.fills import DemandeSortie, Intention, Position
from tbot.poste.journal_live import JournalLive


def reconcilier(journal: JournalLive, ledger: Ledger) -> None:
    connues = {r["decision_id"] for r in ledger.raw_rows()}
    for i in journal.intentions("en_cours_de_fill"):
        if i["id"] not in connues:
            ledger.record_entry(i["id"], i["pair"], i["qty"], i["prix"], 0.0, i["t_fill_ms"])
        journal.maj_intention(
            i["id"], "remplie", i["t_fill_ms"], i["cotation_id"], i["prix"], i["qty"]
        )
    fermees = {r["decision_id"] for r in ledger.raw_rows() if r["exit_px"] is not None}
    for s in journal.sorties("en_cours_de_fill"):
        if s["decision_id"] not in fermees:
            ledger.record_exit(s["decision_id"], s["prix"], 0.0, s["t_fill_ms"], s["motif"])
        journal.maj_sortie(s["id"], "fermee", s["t_fill_ms"], s["cotation_id"], s["prix"])


def reconstruire_positions(journal: JournalLive, ledger: Ledger) -> dict[str, Position]:
    intentions = {i["id"]: i for i in journal.intentions()}
    positions = {}
    for r in ledger.raw_rows():
        if r["exit_px"] is not None:
            continue
        i = intentions[r["decision_id"]]
        positions[r["decision_id"]] = Position(
            r["decision_id"],
            r["pair"],
            r["qty"],
            r["entry_px"],
            r["entry_ts_ms"],
            r["entry_px"] * (1 + i["tp_pct"] / 100),
            r["entry_px"] * (1 - i["sl_pct"] / 100),
            r["entry_ts_ms"] + i["horizon_ms"],
            i["origine"],
        )
    return positions


def reconstruire_sorties(journal: JournalLive) -> dict[str, tuple[int, DemandeSortie, str | None]]:
    return {
        s["decision_id"]: (
            s["id"],
            DemandeSortie(s["decision_id"], s["motif"], s["t_declench_ms"]),
            s.get("request_id"),
        )
        for s in journal.sorties("demandee")
    }


def reconstruire_intentions(journal: JournalLive) -> dict[str, tuple[Intention, float | None]]:
    reprises = {}
    for i in journal.intentions("en_attente"):
        intention = Intention(
            i["id"],
            i["origine"],
            i["pair"],
            i["tp_pct"],
            i["sl_pct"],
            i["horizon_ms"],
            i["t_intention_ms"],
            i["request_id"],
        )
        if i["origine"] == "strategy":
            reprises[i["id"]] = (intention, None)  # budget = cash frais compris, a la reprise aussi
            continue
        commande = journal.commande(i["request_id"]) if i["request_id"] else None
        if commande is None:
            raise ValueError(f"intention {i['id']} sans commande d'origine : reprise impossible")
        reprises[i["id"]] = (intention, float(commande["contenu"]["notional"]))
    return reprises


def signaler_trou_de_reprise(journal: JournalLive, etat, config, maintenant_ms: int) -> bool:
    """A la reprise, l'ecart entre la derniere bougie observee et maintenant est un TROU declare
    (incident + segment degrade), jamais un rechauffement implicite (D2, CX-004)."""
    derniere = etat.last_closed_bar_ms
    if derniere is None or maintenant_ms - derniere <= 2 * config.cadence_bougies_ms:
        return False
    debut = derniere + config.cadence_bougies_ms
    journal.enregistrer_incident("trou", debut, {"jusqua_ms": maintenant_ms, "origine": "reprise"})
    etat.segments_degrades.append([debut, maintenant_ms])
    return True
