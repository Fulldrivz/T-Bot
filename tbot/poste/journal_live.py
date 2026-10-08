"""Journal live du poste : tables explicites, append-only (seul `statut` change), evenements.

Chaque ecriture ajoute UNE ligne d'evenement `{id, ts_ms, type, message, details}` : c'est ce
que la facade `events()` sert a l'ecran (contrat CX-024), et ce que le rejeu (I8) relit.
"""

import json
import sqlite3
from dataclasses import asdict
from pathlib import Path

from tbot.poste.cotation import CotationSpot
from tbot.poste.fills import DemandeSortie, Intention

SCHEMA = """
CREATE TABLE IF NOT EXISTS evenements (id INTEGER PRIMARY KEY AUTOINCREMENT, ts_ms INTEGER NOT NULL,
    type TEXT NOT NULL, message TEXT NOT NULL, details TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS cotations (id INTEGER PRIMARY KEY AUTOINCREMENT, pair TEXT NOT NULL,
    bid REAL NOT NULL, bid_qty REAL NOT NULL, ask REAL NOT NULL, ask_qty REAL NOT NULL,
    t_requete_ms INTEGER NOT NULL, t_recu_ms INTEGER NOT NULL, t_mono_ns INTEGER NOT NULL,
    t_marche_ms INTEGER, source TEXT NOT NULL, utilisee_pour TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS bougies (pair TEXT NOT NULL, open_time_ms INTEGER NOT NULL,
    open REAL NOT NULL, high REAL NOT NULL, low REAL NOT NULL, close REAL NOT NULL,
    volume REAL NOT NULL, t_recu_ms INTEGER NOT NULL, source TEXT NOT NULL,
    PRIMARY KEY (pair, open_time_ms));
CREATE TABLE IF NOT EXISTS commandes (request_id TEXT PRIMARY KEY, action TEXT NOT NULL,
    contenu TEXT NOT NULL, statut TEXT NOT NULL, t_recu_ms INTEGER NOT NULL, resultat TEXT);
CREATE TABLE IF NOT EXISTS intentions (id TEXT PRIMARY KEY, origine TEXT NOT NULL,
    pair TEXT NOT NULL, tp_pct REAL NOT NULL, sl_pct REAL NOT NULL, horizon_ms INTEGER NOT NULL,
    t_intention_ms INTEGER NOT NULL, request_id TEXT, statut TEXT NOT NULL, cotation_id INTEGER,
    prix REAL, qty REAL, t_fill_ms INTEGER, motif TEXT);
CREATE TABLE IF NOT EXISTS sorties (id INTEGER PRIMARY KEY AUTOINCREMENT, decision_id TEXT NOT NULL,
    motif TEXT NOT NULL, t_declench_ms INTEGER NOT NULL, statut TEXT NOT NULL,
    cotation_id INTEGER, prix REAL, t_fill_ms INTEGER, request_id TEXT);
CREATE TABLE IF NOT EXISTS incidents (id INTEGER PRIMARY KEY AUTOINCREMENT, type TEXT NOT NULL,
    debut_ms INTEGER NOT NULL, fin_ms INTEGER, details TEXT NOT NULL);
"""


class ConflitCommande(RuntimeError):
    """Meme request_id, contenu different : jamais deux ordres sous un identifiant."""


def _lignes(curseur) -> list[dict]:
    return [dict(r) for r in curseur]


def _json(valeur) -> str:
    return json.dumps(valeur, sort_keys=True, ensure_ascii=False, allow_nan=False)


class JournalLive:
    def __init__(self, chemin: str | Path) -> None:
        self.conn = sqlite3.connect(str(chemin))
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        colonnes = {r[1] for r in self.conn.execute("PRAGMA table_info(sorties)")}
        if "request_id" not in colonnes:  # bases creees avant CX-008
            self.conn.execute("ALTER TABLE sorties ADD COLUMN request_id TEXT")
        self.conn.commit()

    def _evenement(self, ts_ms: int, type_: str, message: str, details: dict) -> None:
        self.conn.execute(
            "INSERT INTO evenements (ts_ms, type, message, details) VALUES (?,?,?,?)",
            (ts_ms, type_, message, _json(details)),
        )

    def _exiger(self, table: str, cle: str, valeur) -> None:
        if self.conn.execute(f"SELECT 1 FROM {table} WHERE {cle}=?", (valeur,)).fetchone() is None:
            raise KeyError(f"{table} : {cle}={valeur!r} inconnu")

    # --- cotations et bougies -------------------------------------------------------------

    def enregistrer_cotation(self, c: CotationSpot, utilisee_pour: str) -> int:
        cur = self.conn.execute(
            "INSERT INTO cotations (pair, bid, bid_qty, ask, ask_qty, t_requete_ms, t_recu_ms,"
            " t_mono_ns, t_marche_ms, source, utilisee_pour) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                c.pair,
                c.bid,
                c.bid_qty,
                c.ask,
                c.ask_qty,
                c.t_requete_ms,
                c.t_recu_ms,
                c.t_mono_ns,
                c.t_marche_ms,
                c.source,
                utilisee_pour,
            ),
        )
        details = asdict(c) | {"id": cur.lastrowid, "utilisee_pour": utilisee_pour}
        self._evenement(c.t_recu_ms, "cotation", f"{c.pair} bid {c.bid} / ask {c.ask}", details)
        self.conn.commit()
        return int(cur.lastrowid)

    def cotation(self, id_: int) -> dict:
        row = self.conn.execute("SELECT * FROM cotations WHERE id=?", (id_,)).fetchone()
        if row is None:
            raise KeyError(f"cotation {id_} inconnue")
        return dict(row)

    def cotations(self) -> list[dict]:
        return _lignes(self.conn.execute("SELECT * FROM cotations ORDER BY id"))

    def enregistrer_bougie(
        self, pair, open_time_ms, open, high, low, close, volume, t_recu_ms, source
    ) -> None:
        try:
            self.conn.execute(
                "INSERT INTO bougies VALUES (?,?,?,?,?,?,?,?,?)",
                (pair, open_time_ms, open, high, low, close, volume, t_recu_ms, source),
            )
        except sqlite3.IntegrityError as exc:
            raise ValueError(f"bougie dupliquee : {pair} {open_time_ms}") from exc
        self._evenement(
            t_recu_ms,
            "bougie",
            f"{pair} bougie {open_time_ms} close {close}",
            {"pair": pair, "open_time_ms": open_time_ms, "close": close},
        )
        self.conn.commit()

    def bougies(self, pair: str, limite: int | None = None) -> list[dict]:
        """Les bougies observees de `pair`, ordonnees ; `limite` = les N dernieres seulement."""
        if limite is None:
            return _lignes(
                self.conn.execute(
                    "SELECT * FROM bougies WHERE pair=? ORDER BY open_time_ms", (pair,)
                )
            )
        lignes = _lignes(
            self.conn.execute(
                "SELECT * FROM bougies WHERE pair=? ORDER BY open_time_ms DESC LIMIT ?",
                (pair, limite),
            )
        )
        return lignes[::-1]

    def enregistrer_decision(self, ts_ms: int, message: str, details: dict) -> None:
        """Evenement live `decision` (entree ou abstention du bot), pour l'ecran ; le journal
        moteur reste la piste d'audit."""
        self._evenement(ts_ms, "decision", message, details)
        self.conn.commit()

    # --- commandes ------------------------------------------------------------------------

    def enregistrer_commande(
        self, request_id: str, action: str, contenu: dict, t_recu_ms: int
    ) -> None:
        existante = self.commande(request_id)
        if existante is not None:
            if existante["action"] != action or existante["contenu"] != contenu:
                raise ConflitCommande(f"request_id {request_id!r} deja utilise, contenu different")
            return
        self.conn.execute(
            "INSERT INTO commandes (request_id, action, contenu, statut, t_recu_ms)"
            " VALUES (?,?,?,?,?)",
            (request_id, action, _json(contenu), "recue", t_recu_ms),
        )
        self._evenement(
            t_recu_ms,
            "commande",
            f"commande {action} recue",
            {"request_id": request_id, "action": action, "statut": "recue"},
        )
        self.conn.commit()

    def maj_commande(self, request_id: str, statut: str, resultat: dict | None, t_ms: int) -> None:
        self._exiger("commandes", "request_id", request_id)
        self.conn.execute(
            "UPDATE commandes SET statut=?, resultat=? WHERE request_id=?",
            (statut, _json(resultat) if resultat is not None else None, request_id),
        )
        self._evenement(
            t_ms,
            "commande",
            f"commande {statut}",
            {"request_id": request_id, "statut": statut, "resultat": resultat},
        )
        self.conn.commit()

    def commande(self, request_id: str) -> dict | None:
        row = self.conn.execute(
            "SELECT * FROM commandes WHERE request_id=?", (request_id,)
        ).fetchone()
        if row is None:
            return None
        d = dict(row)
        d["contenu"] = json.loads(d["contenu"])
        d["resultat"] = json.loads(d["resultat"]) if d["resultat"] else None
        return d

    def commandes(self) -> list[dict]:
        return [
            self.commande(r["request_id"])
            for r in self.conn.execute("SELECT request_id FROM commandes ORDER BY t_recu_ms, rowid")
        ]

    # --- intentions et sorties ------------------------------------------------------------

    def enregistrer_intention(self, i: Intention) -> None:
        self.conn.execute(
            "INSERT INTO intentions (id, origine, pair, tp_pct, sl_pct, horizon_ms, t_intention_ms,"
            " request_id, statut) VALUES (?,?,?,?,?,?,?,?,?)",
            (
                i.id,
                i.origine,
                i.pair,
                i.tp_pct,
                i.sl_pct,
                i.horizon_ms,
                i.t_intention_ms,
                i.request_id,
                "en_attente",
            ),
        )
        self._evenement(
            i.t_intention_ms,
            "intention",
            f"intention d'achat {i.pair} en attente",
            asdict(i) | {"statut": "en_attente"},
        )
        self.conn.commit()

    def maj_intention(
        self, id_: str, statut: str, t_ms: int, cotation_id=None, prix=None, qty=None, motif=None
    ) -> None:
        self._exiger("intentions", "id", id_)
        self.conn.execute(
            "UPDATE intentions SET statut=?, cotation_id=?, prix=?, qty=?, t_fill_ms=?, motif=?"
            " WHERE id=?",
            (statut, cotation_id, prix, qty, t_ms if statut == "remplie" else None, motif, id_),
        )
        self._evenement(
            t_ms,
            "intention",
            f"intention {statut}" + (f" : {motif}" if motif else ""),
            {"id": id_, "statut": statut, "prix": prix, "qty": qty, "motif": motif},
        )
        self.conn.commit()

    def intentions(self, statut: str | None = None) -> list[dict]:
        if statut is None:
            return _lignes(
                self.conn.execute("SELECT * FROM intentions ORDER BY t_intention_ms, id")
            )
        return _lignes(
            self.conn.execute(
                "SELECT * FROM intentions WHERE statut=? ORDER BY t_intention_ms, id", (statut,)
            )
        )

    def enregistrer_sortie(self, d: DemandeSortie, request_id: str | None = None) -> int:
        cur = self.conn.execute(
            "INSERT INTO sorties (decision_id, motif, t_declench_ms, statut, request_id)"
            " VALUES (?,?,?,?,?)",
            (d.decision_id, d.motif, d.t_declench_ms, "demandee", request_id),
        )
        self._evenement(
            d.t_declench_ms,
            "sortie",
            f"sortie demandee : {d.motif}",
            asdict(d) | {"id": cur.lastrowid, "statut": "demandee", "request_id": request_id},
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def maj_sortie(self, id_: int, statut: str, t_ms: int, cotation_id=None, prix=None) -> None:
        self._exiger("sorties", "id", id_)
        self.conn.execute(
            "UPDATE sorties SET statut=?, cotation_id=?, prix=?, t_fill_ms=? WHERE id=?",
            (statut, cotation_id, prix, t_ms if statut == "fermee" else None, id_),
        )
        self._evenement(
            t_ms, "sortie", f"sortie {statut}", {"id": id_, "statut": statut, "prix": prix}
        )
        self.conn.commit()

    def sorties(self, statut: str | None = None) -> list[dict]:
        if statut is None:
            return _lignes(self.conn.execute("SELECT * FROM sorties ORDER BY id"))
        return _lignes(
            self.conn.execute("SELECT * FROM sorties WHERE statut=? ORDER BY id", (statut,))
        )

    # --- incidents et evenements ----------------------------------------------------------

    def enregistrer_incident(self, type_: str, debut_ms: int, details: dict) -> int:
        cur = self.conn.execute(
            "INSERT INTO incidents (type, debut_ms, details) VALUES (?,?,?)",
            (type_, debut_ms, _json(details)),
        )
        self._evenement(
            debut_ms,
            "incident",
            f"incident {type_}",
            {"id": cur.lastrowid, "type": type_, "details": details},
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def clore_incident(self, id_: int, fin_ms: int) -> None:
        self._exiger("incidents", "id", id_)
        self.conn.execute("UPDATE incidents SET fin_ms=? WHERE id=?", (fin_ms, id_))
        self._evenement(fin_ms, "incident", "incident clos", {"id": id_, "fin_ms": fin_ms})
        self.conn.commit()

    def incidents(self) -> list[dict]:
        lignes = _lignes(self.conn.execute("SELECT * FROM incidents ORDER BY id"))
        for ligne in lignes:
            ligne["details"] = json.loads(ligne["details"])
        return lignes

    def evenements(self, after: int = 0, limit: int = 100) -> tuple[list[dict], int]:
        if limit <= 0 or after < 0:
            raise ValueError("after >= 0 et limit > 0 attendus")
        lignes = _lignes(
            self.conn.execute(
                "SELECT * FROM evenements WHERE id > ? ORDER BY id LIMIT ?", (after, limit)
            )
        )
        for ligne in lignes:
            ligne["details"] = json.loads(ligne["details"])
        return lignes, (lignes[-1]["id"] if lignes else after)

    def close(self) -> None:
        self.conn.close()
