"""Journal de decisions : chaque candidat evalue produit une ligne, entre ou rejete.

Le legacy n'a journalise que des entrees (158/158). Sans contrefactuelle,
la selectivite de son filtre etait definitivement immesurable — la synthese
de l'audit qualifie ce manque de "le plus actionnable et le moins contestable".
"""

import json
import sqlite3
from pathlib import Path

ACTION_ENTREE = "entry"
ACTION_REJET = "reject"
ACTIONS_VALIDES = frozenset({ACTION_ENTREE, ACTION_REJET})

SCHEMA = """
CREATE TABLE IF NOT EXISTS decisions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id      TEXT    NOT NULL,
    decision_id TEXT    NOT NULL,
    pair        TEXT    NOT NULL,
    ts_ms       INTEGER NOT NULL,
    action      TEXT    NOT NULL,
    raison      TEXT    NOT NULL,
    details     TEXT
);
CREATE INDEX IF NOT EXISTS idx_run_action ON decisions(run_id, action);
CREATE UNIQUE INDEX IF NOT EXISTS idx_unicite ON decisions(run_id, decision_id, action);
"""


class Journal:
    def __init__(self, db_path: str | Path, run_id: str, batch: bool = False):
        self.run_id = run_id
        # Mode batch : une seule transaction pour tout le fold, voir flush().
        # Le commit par ligne coute 300,0 us contre 1,4 us en batch (facteur 214).
        self.batch = batch
        self.conn = sqlite3.connect(str(db_path))
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def enregistrer(
        self, decision_id: str, pair: str, ts_ms: int, action: str,
        raison: str, details: dict | None = None,
    ) -> None:
        if action not in ACTIONS_VALIDES:
            raise ValueError(f"action inconnue {action!r}, attendu {sorted(ACTIONS_VALIDES)}")
        if not isinstance(raison, str) or not raison.strip():
            raise ValueError("une raison non vide est obligatoire, meme pour un rejet")
        self.conn.execute(
            "INSERT INTO decisions (run_id, decision_id, pair, ts_ms, action, raison, details)"
            " VALUES (?,?,?,?,?,?,?)",
            (self.run_id, decision_id, pair, ts_ms, action, raison,
             json.dumps(details) if details is not None else None),
        )
        if not self.batch:
            self.conn.commit()

    def flush(self) -> None:
        """Commite les ecritures accumulees. Obligatoire en mode batch.

        Le commit par ligne coute 300,0 us contre 1,4 us en batch — facteur 214,
        et c'est le goulot qui rend le budget de la campagne indetermine entre
        18 minutes et 38,9 heures. Une transaction par fold suffit.
        """
        self.conn.commit()

    def close(self) -> None:
        """Ferme la connexion sqlite. IDEMPOTENT : deux appels ne levent pas.

        Ne commite rien : en mode batch c'est `flush()` qui le fait, et le faire ici
        transformerait une fermeture en ecriture. Voir `Ledger.close` pour la mesure
        qui motive l'ajout — un repertoire de bases supprime dont les descripteurs
        restaient ouverts n'etait pas rendu au systeme de fichiers.
        """
        self.conn.close()

    def taux_de_rejet(self) -> float:
        row = self.conn.execute(
            "SELECT COUNT(*) AS total,"
            " SUM(CASE WHEN action=? THEN 1 ELSE 0 END) AS rejets"
            " FROM decisions WHERE run_id=?", (ACTION_REJET, self.run_id),
        ).fetchone()
        total = row["total"] if row["total"] is not None else 0
        if total == 0:
            return 0.0
        rejets = row["rejets"] if row["rejets"] is not None else 0
        return rejets / total

    def rows(self) -> list[dict]:
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM decisions WHERE run_id=? ORDER BY id", (self.run_id,)
        )]
