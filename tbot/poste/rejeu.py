"""Rejeu d'une session depuis SON journal : memes cotations, memes commandes, meme ledger (I8).

Seules les cotations de tic (`utilisee_pour = "tick"`) pilotent le rejeu ; les cotations
re-journalisees au fill en sont des copies. Les commandes sont rejouees a leur `t_recu`.
"""

import sqlite3
from dataclasses import replace
from pathlib import Path

from tbot.poste.cotation import CotationSpot
from tbot.poste.fills import FiltresSymbole
from tbot.poste.horloge import HorlogeSimulee
from tbot.poste.journal_live import JournalLive
from tbot.poste.pilote import Pilote
from tbot.poste.service import FILTRES_SYNTHETIQUES
from tbot.poste.session import MagasinSession

COLONNES_COMPAREES = (
    "decision_id",
    "pair",
    "capital_base",
    "fee_bps",
    "spread_bps",
    "qty",
    "entry_px",
    "notional",
    "entry_ts_ms",
    "exit_px",
    "exit_ts_ms",
    "exit_reason",
    "pnl",
)


class SourceRejeu:
    def __init__(self, cotations: list[CotationSpot]) -> None:
        self._file = list(cotations)

    def cotation(self, t_requete_ms: int | None = None) -> CotationSpot:
        if not self._file:
            raise ConnectionError("journal epuise : aucune cotation a rejouer")
        return self._file.pop(0)

    def bougies_closes(self, jusqua_ms: int) -> list:
        return []


def _cotation_depuis(ligne: dict) -> CotationSpot:
    return CotationSpot(
        ligne["pair"],
        ligne["bid"],
        ligne["bid_qty"],
        ligne["ask"],
        ligne["ask_qty"],
        ligne["t_requete_ms"],
        ligne["t_recu_ms"],
        ligne["t_mono_ns"],
        "rejeu",
        ligne["t_marche_ms"],
    )


def _programme(
    journal: JournalLive,
) -> tuple[list[tuple[int, int, str, dict | None]], list[CotationSpot]]:
    ticks = [_cotation_depuis(c) for c in journal.cotations() if c["utilisee_pour"] == "tick"]
    etapes = [(c.t_recu_ms, 1, "tick", None) for c in ticks]
    for cmd in journal.commandes():
        etapes.append((cmd["t_recu_ms"], 0, "commande", cmd))
    etapes.sort(key=lambda e: (e[0], e[1]))
    return etapes, ticks


def _appliquer(pilote: Pilote, cmd: dict) -> None:
    action, contenu, rid = cmd["action"], cmd["contenu"], cmd["request_id"]
    if action == "order":
        pilote.ordre_achat(
            rid, contenu["notional"], contenu["stop_loss_pct"], contenu["take_profit_pct"]
        )
    elif action == "close":
        pilote.fermer(rid, contenu["decision_id"])
    else:
        {"start": pilote.demarrer, "pause": pilote.suspendre, "stop": pilote.drainer}[action]()


def rejouer(
    source: MagasinSession, racine_cible: Path, filtres: FiltresSymbole = FILTRES_SYNTHETIQUES
) -> Path:
    config = replace(source.lire_config(), feed_mode="synthetic")
    journal_source = JournalLive(source.chemin_journal_live)
    try:
        etapes, ticks = _programme(journal_source)
    finally:
        journal_source.close()
    cible = MagasinSession(racine_cible, source.id)
    cible.ecrire_config(config)
    horloge = HorlogeSimulee(config.created_at_ms)
    pilote = Pilote(config, cible, horloge, SourceRejeu(ticks), SourceRejeu([]), filtres)
    try:
        for t_ms, _, genre, cmd in etapes:
            horloge.avancer(max(0, t_ms - horloge.utc_ms()))
            if genre == "commande":
                _appliquer(pilote, cmd)
            else:
                pilote.tick()
    finally:
        pilote.close()
    return cible.chemin_ledger


def _lignes(chemin: Path) -> list[tuple] | None:
    if not Path(chemin).exists():
        return None
    conn = sqlite3.connect(str(chemin))
    try:
        colonnes = ", ".join(COLONNES_COMPAREES)
        return [
            tuple(r) for r in conn.execute(f"SELECT {colonnes} FROM trades ORDER BY decision_id")
        ]
    finally:
        conn.close()


def ledgers_identiques(a: Path, b: Path) -> bool:
    la, lb = _lignes(a), _lignes(b)
    return la is not None and lb is not None and la == lb
