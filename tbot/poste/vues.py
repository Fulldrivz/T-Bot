"""Dictionnaires d'ecran (contrat CX-022/§13) : construits a la lecture, jamais stockes."""

from tbot.poste.cotation import CotationSpot
from tbot.poste.fills import Position

STATUTS_ORDRE = {
    "en_attente": "pending",
    "en_cours_de_fill": "pending",
    "remplie": "filled",
    "perimee": "expired",
    "refusee": "refused",
    "annulee": "cancelled",
}
STATUTS_SORTIE = {"demandee": "pending", "en_cours_de_fill": "pending", "fermee": "filled"}


def vue_position(
    p: Position,
    marque: CotationSpot | None,
    statut_valo: str,
    latent: float | None,
    sortie_demandee: bool,
    degrade: bool,
) -> dict:
    return {
        "decision_id": p.decision_id,
        "pair": p.pair,
        "qty": p.qty,
        "entry_px": p.entry_px,
        "entry_ts_ms": p.entree_ms,
        "stop_px": p.sl_px,
        "take_profit_px": p.tp_px,
        "horizon_end_ms": p.horizon_fin_ms,
        "mark_bid": None if marque is None else marque.bid,
        "mark_ts_ms": None if marque is None else marque.t_recu_ms,
        "valuation_status": statut_valo,
        "unrealized_pnl": latent,
        "status": "exit_requested" if sortie_demandee else "open",
        "origin": p.origine,
        "degraded": degrade,
    }


def vue_entree(ligne: dict) -> dict:
    return {
        "request_id": ligne["request_id"],
        "kind": "entry",
        "pair": ligne["pair"],
        "status": STATUTS_ORDRE[ligne["statut"]],
        "created_ms": ligne["t_intention_ms"],
        "filled_ms": ligne["t_fill_ms"],
        "fill_px": ligne["prix"],
        "qty": ligne["qty"],
        "reason": ligne["motif"],
        "origin": ligne["origine"],
        "quote_id": ligne["cotation_id"],
        "decision_id": ligne["id"],
    }


def vue_sortie(
    ligne: dict, pair: str, qty: float | None, request_id: str | None, origine: str
) -> dict:
    return {
        "request_id": request_id,
        "kind": "exit",
        "pair": pair,
        "status": STATUTS_SORTIE[ligne["statut"]],
        "created_ms": ligne["t_declench_ms"],
        "filled_ms": ligne["t_fill_ms"],
        "fill_px": ligne["prix"],
        "qty": qty,
        "reason": ligne["motif"],
        "origin": origine,
        "quote_id": ligne["cotation_id"],
        "decision_id": ligne["decision_id"],
    }


def vues_ordres(journal, ledger, sorties_en_cours: dict) -> list[dict]:
    intentions = {i["id"]: i for i in journal.intentions()}
    quantites = {r["decision_id"]: r["qty"] for r in ledger.raw_rows()}
    vues = [vue_entree(i) for i in intentions.values()]
    for s in journal.sorties():
        i = intentions[s["decision_id"]]
        request_id = (
            s.get("request_id") or sorties_en_cours.get(s["decision_id"], (None, None, None))[2]
        )
        vues.append(
            vue_sortie(s, i["pair"], quantites.get(s["decision_id"]), request_id, i["origine"])
        )
    return sorted(vues, key=lambda o: (o["created_ms"], o["kind"]))


def vues_bougies(journal, pair: str, limite: int = 600) -> list[dict]:
    lignes = journal.bougies(pair)[-limite:]
    return [
        {
            "time": b["open_time_ms"] // 1000,
            "open": b["open"],
            "high": b["high"],
            "low": b["low"],
            "close": b["close"],
            "volume": b["volume"],
        }
        for b in lignes
    ]
