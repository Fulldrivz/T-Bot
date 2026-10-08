"""Le compte bot (tranche 2) : une strategie FIXE versionnee decide sur les bougies closes RECUES.

Une decision par bougie nouvelle, jamais deux fois la meme (persistant : le journal moteur
`tbot.engine.journal.Journal`, comme en campagne) ; chaque decision — entree OU abstention —
est journalisee avec ses details, et emise comme evenement live `decision` pour l'ecran.
Une intention en attente ou une position ouverte compte dans k_max = 1. Preparation
EXPLICITE tant que le lookback n'est pas couvert par des bougies CONTIGUES observees.
"""

import json
from datetime import UTC, datetime

from tbot.engine.journal import ACTION_ENTREE, ACTION_REJET, Journal
from tbot.poste.fills import Intention
from tbot.poste.strategie_live import (
    LOOKBACK_MAX_MINUTES,
    LOOKBACKS_MINUTES,
    PolitiqueFixe,
    admissibilite,
    decider,
    politique_depuis,
)

OCCUPE = "position deja ouverte ou entree en attente"


class BotSession:
    def __init__(self, pilote) -> None:
        config = pilote.config
        self.politique: PolitiqueFixe = politique_depuis(
            config.signal_policy | config.effectif_politique(), config.instrument
        )
        self.journal_moteur = Journal(pilote.magasin.chemin_journal_moteur, config.id)
        row = self.journal_moteur.conn.execute(
            "SELECT MAX(ts_ms) AS t FROM decisions WHERE run_id=?", (config.id,)
        ).fetchone()
        self.derniere_bougie_decidee_ms: int | None = (
            None if row["t"] is None else int(row["t"]) - 60_000
        )
        self.derniere_decision_ms: int | None = None if row["t"] is None else int(row["t"])

    # --- decision --------------------------------------------------------------------------------

    def decider(self, pilote, nouvelles: list, maintenant: int) -> None:
        """Une decision sur la DERNIERE bougie nouvelle, si elle n'a pas deja ete jugee."""
        if not nouvelles or pilote.etat.lifecycle != "running":
            return
        derniere = nouvelles[-1].open_time_ms
        if (
            self.derniere_bougie_decidee_ms is not None
            and derniere <= self.derniere_bougie_decidee_ms
        ):
            return
        rows = pilote.journal.bougies(pilote.config.instrument, limite=LOOKBACK_MAX_MINUTES)
        ok, motif, detail = admissibilite(self.politique, rows)
        ts_decision = derniere + 60_000
        decision_id = f"{pilote.config.id}|{pilote.config.instrument}:{ts_decision}"
        if not ok:
            self._journaliser(
                pilote,
                decision_id,
                ts_decision,
                ACTION_REJET,
                f"{motif} {detail}",
                {"admissible": False, "motif": motif, **detail},
                maintenant,
            )
        elif pilote._positions or pilote._intentions or pilote._sorties:
            self._journaliser(
                pilote,
                decision_id,
                ts_decision,
                ACTION_REJET,
                OCCUPE,
                {"admissible": True, "motif": "k_max"},
                maintenant,
            )
        else:
            d = decider(self.politique, rows)
            if d.intent is None:
                self._journaliser(
                    pilote,
                    decision_id,
                    ts_decision,
                    ACTION_REJET,
                    "aucun signal",
                    d.details,
                    maintenant,
                )
            else:
                self._entrer(pilote, decision_id, d, maintenant)
        self.derniere_bougie_decidee_ms, self.derniere_decision_ms = derniere, maintenant
        pilote._mutation = True

    def _entrer(self, pilote, decision_id: str, d, maintenant: int) -> None:
        b, v = self.politique.variante.barrieres, self.politique.variante
        intention = Intention(
            decision_id,
            "strategy",
            pilote.config.instrument,
            b.tp_pct,
            b.sl_pct,
            v.horizon_ms,
            maintenant,
            None,
        )
        pilote.journal.enregistrer_intention(intention)
        pilote._intentions[decision_id] = (intention, None)  # budget = cash frais compris
        self._journaliser(
            pilote,
            decision_id,
            d.ts_decision_ms,
            ACTION_ENTREE,
            d.intent.raison,
            d.details,
            maintenant,
        )

    def _journaliser(
        self,
        pilote,
        decision_id: str,
        ts_ms: int,
        action: str,
        raison: str,
        details: dict,
        maintenant: int,
    ) -> None:
        self.journal_moteur.enregistrer(
            decision_id, pilote.config.instrument, ts_ms, action, raison, details
        )
        heure = datetime.fromtimestamp(ts_ms / 1000, tz=UTC).strftime("%H:%M")
        verbe = "entree" if action == ACTION_ENTREE else f"abstention ({raison})"
        pilote.journal.enregistrer_decision(
            maintenant,
            f"{heure} {self.politique.signal} {self.politique.version} : {verbe}",
            {
                "decision_id": decision_id,
                "action": action,
                "raison": raison,
                "ts_ms": ts_ms,
                "details": details,
            },
        )

    # --- vues ------------------------------------------------------------------------------------

    def decisions(self) -> list[dict]:
        lignes = self.journal_moteur.rows()
        for ligne in lignes:
            ligne["details"] = json.loads(ligne["details"]) if ligne["details"] else None
        return lignes

    def vue(self, pilote) -> dict:
        rows = pilote.journal.bougies(pilote.config.instrument, limite=LOOKBACK_MAX_MINUTES)
        ok, motif, detail = admissibilite(self.politique, rows)
        return {
            "version": self.politique.version,
            "signal": self.politique.signal,
            "fingerprint": self.politique.empreinte,
            "params": self.politique.params,
            "state": "ready" if ok else "preparing",
            "admissible": ok,
            "reason": motif,
            "observed_bars": detail.get("observed", 0),
            "contiguous_bars": detail.get("contiguous", 0),
            "required_bars": LOOKBACKS_MINUTES[self.politique.signal],
            "last_decision_ms": self.derniere_decision_ms,
        }

    def close(self) -> None:
        self.journal_moteur.close()
