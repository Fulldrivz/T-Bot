"""Comptabilite de T-Bot : une seule fonction de PnL, un seul ledger.

Le legacy avait quatre sommes de PnL divergentes (+19.22, +21.38, -11.59, +24.30)
et un bug de frais cote achat qui gonflait le resultat affiche d'un facteur 5.86.
"""

import sqlite3
from pathlib import Path

from tbot.core.costs import FEE_BPS_DEFAUT


def pnl_net(
    entry_px: float,
    exit_px: float,
    qty: float,
    fee_bps: float = FEE_BPS_DEFAUT,
    spread_bps: float = 0.0,
) -> float:
    """PnL net des DEUX cotes, en devise de compte. Aucun arrondi.

    On achete au-dessus du mid (ask) et on vend en dessous (bid), et les frais
    frappent l'achat comme la vente. Le modele de cout fait autorite dans
    costs.round_trip_cost ; cette fonction le reimplemente jambe par jambe
    (deux prix distincts) plutot que de l'appeler sur un notionnel unique.
    test_identite_pnl_net_et_round_trip_cost_sur_grille garantit que les deux
    restent algebriquement en accord a prix constant.
    """
    if qty <= 0:
        raise ValueError(f"qty doit etre strictement positive, recu {qty}")
    if entry_px <= 0 or exit_px <= 0:
        raise ValueError(f"prix doivent etre strictement positifs, recu {entry_px} / {exit_px}")
    if fee_bps < 0 or spread_bps < 0:
        raise ValueError(f"frais et spread ne peuvent pas etre negatifs: {fee_bps} / {spread_bps}")

    taux_frais = fee_bps / 10_000.0
    demi_spread = spread_bps / 20_000.0

    prix_achat = entry_px * (1.0 + demi_spread)
    prix_vente = exit_px * (1.0 - demi_spread)

    debourse = prix_achat * qty * (1.0 + taux_frais)
    encaisse = prix_vente * qty * (1.0 - taux_frais)
    return encaisse - debourse


SCHEMA = """
CREATE TABLE IF NOT EXISTS trades (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id        TEXT    NOT NULL,
    decision_id   TEXT    NOT NULL,
    pair          TEXT    NOT NULL,
    capital_base  REAL    NOT NULL,
    fee_bps       REAL    NOT NULL,
    spread_bps    REAL    NOT NULL,
    qty           REAL    NOT NULL,
    entry_px      REAL    NOT NULL,
    notional      REAL    NOT NULL,
    entry_ts_ms   INTEGER NOT NULL,
    exit_px       REAL,
    exit_ts_ms    INTEGER,
    exit_reason   TEXT,
    pnl           REAL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_run_decision ON trades(run_id, decision_id);
"""


class ReconciliationError(Exception):
    """L'invariant comptable est viole. Le moteur doit s'arreter."""


class MissingMark(Exception):
    """Une position ouverte n'a pas de prix de marche disponible."""


class Ledger:
    """Source de verite unique. Les vues derivees se calculent a la lecture."""

    TOLERANCE = 1e-9

    def __init__(self, db_path: str | Path, run_id: str, capital_base: float, fee_bps: float):
        self.run_id = run_id
        self.capital_base = capital_base
        self.fee_bps = fee_bps
        self.conn = sqlite3.connect(str(db_path))
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def record_entry(
        self, decision_id: str, pair: str, qty: float, entry_px: float,
        spread_bps: float, ts_ms: int,
    ) -> None:
        """Ouvre une position. Meme contrat que pnl_net et Candle : une ligne
        acceptee ici doit rester fermable et l'invariant calculable."""
        if qty <= 0:
            raise ValueError(f"qty doit etre strictement positive, recu {qty}")
        if entry_px <= 0:
            raise ValueError(f"entry_px doit etre strictement positif, recu {entry_px}")
        if spread_bps < 0:
            raise ValueError(f"spread_bps ne peut pas etre negatif, recu {spread_bps}")
        self._refuser_si_config_a_change()

        notional = qty * entry_px
        self.conn.execute(
            "INSERT INTO trades (run_id, decision_id, pair, capital_base, fee_bps, spread_bps,"
            " qty, entry_px, notional, entry_ts_ms) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (self.run_id, decision_id, pair, self.capital_base, self.fee_bps,
             spread_bps, qty, entry_px, notional, ts_ms),
        )
        self.conn.commit()

    def _refuser_si_config_a_change(self) -> None:
        """P7 : interdiction d'appender apres un changement de capital ou de config.

        capital_base s'annule algebriquement des deux cotes de l'invariant S6.2 :
        reconcile() reste vert quelle que soit l'echelle, et ne peut donc pas
        attraper ce defaut. C'est litteralement celui du legacy, dont le capital
        a bascule cinq fois entre 100 et 10 000 USDT dans le meme ledger.
        """
        row = self.conn.execute(
            "SELECT capital_base, fee_bps FROM trades WHERE run_id=? LIMIT 1", (self.run_id,)
        ).fetchone()
        if row is None:
            return
        if row["capital_base"] != self.capital_base:
            raise ValueError(
                f"run {self.run_id!r} deja ecrit avec capital_base={row['capital_base']}, "
                f"refus d'appender avec capital_base={self.capital_base} — "
                "un run porte une seule echelle de capital (P7)"
            )
        if row["fee_bps"] != self.fee_bps:
            raise ValueError(
                f"run {self.run_id!r} deja ecrit avec fee_bps={row['fee_bps']}, "
                f"refus d'appender avec fee_bps={self.fee_bps} — "
                "un run porte un seul modele de cout (P7)"
            )

    def record_exit(
        self, decision_id: str, exit_px: float, spread_bps: float, ts_ms: int, reason: str
    ) -> float:
        row = self.conn.execute(
            "SELECT * FROM trades WHERE run_id=? AND decision_id=?", (self.run_id, decision_id)
        ).fetchone()
        if row is None:
            raise KeyError(f"aucune entree pour decision_id={decision_id!r}")
        if row["exit_px"] is not None:
            raise ValueError(f"decision {decision_id!r} deja sortie a {row['exit_ts_ms']}")

        pnl = pnl_net(row["entry_px"], exit_px, row["qty"], self.fee_bps, spread_bps)
        self.conn.execute(
            "UPDATE trades SET exit_px=?, exit_ts_ms=?, exit_reason=?, pnl=?"
            " WHERE run_id=? AND decision_id=?",
            (exit_px, ts_ms, reason, pnl, self.run_id, decision_id),
        )
        self.conn.commit()
        return pnl

    def closed_pnl(self) -> float:
        row = self.conn.execute(
            "SELECT COALESCE(SUM(pnl), 0.0) AS s FROM trades"
            " WHERE run_id=? AND exit_px IS NOT NULL", (self.run_id,)
        ).fetchone()
        return float(row["s"])

    def unrealized_pnl(self, marks: dict[str, float]) -> float:
        """PnL latent des positions ouvertes. PAS un notionnel : voir Ruling C2."""
        total = 0.0
        for row in self.conn.execute(
            "SELECT pair, qty, entry_px, spread_bps FROM trades"
            " WHERE run_id=? AND exit_px IS NULL", (self.run_id,)
        ):
            pair = row["pair"]
            if pair not in marks:
                raise MissingMark(
                    f"aucun prix de marche pour la position ouverte {pair!r} — "
                    "fail-closed : la valorisation n'est jamais inventee"
                )
            total += pnl_net(
                row["entry_px"], marks[pair], row["qty"], self.fee_bps, row["spread_bps"]
            )
        return total

    def cash(self) -> float:
        """Chemin INDEPENDANT : le cash reellement debite et credite.

        C'est ce chemin qui, dans le legacy, etait juste (equity_snapshots
        reconciliait a 1e-9) alors que la colonne pnl mentait de 15.94 USDT.
        """
        cash = self.capital_base
        for row in self.conn.execute(
            "SELECT qty, entry_px, exit_px, spread_bps FROM trades WHERE run_id=?",
            (self.run_id,),
        ):
            taux = self.fee_bps / 10_000.0
            demi = row["spread_bps"] / 20_000.0
            cash -= row["entry_px"] * (1 + demi) * row["qty"] * (1 + taux)
            if row["exit_px"] is not None:
                cash += row["exit_px"] * (1 - demi) * row["qty"] * (1 - taux)
        return cash

    def _valeur_positions_ouvertes(self, marks: dict[str, float]) -> float:
        total = 0.0
        for row in self.conn.execute(
            "SELECT pair, qty, spread_bps FROM trades WHERE run_id=? AND exit_px IS NULL",
            (self.run_id,),
        ):
            if row["pair"] not in marks:
                raise MissingMark(f"aucun prix de marche pour {row['pair']!r}")
            demi = row["spread_bps"] / 20_000.0
            taux = self.fee_bps / 10_000.0
            total += marks[row["pair"]] * (1 - demi) * row["qty"] * (1 - taux)
        return total

    def equity(self, marks: dict[str, float]) -> float:
        return self.cash() + self._valeur_positions_ouvertes(marks)

    def reconcile(self, marks: dict[str, float]) -> None:
        """L'invariant de la spec §6.2. Violation => le moteur s'arrete."""
        gauche = self.closed_pnl() + self.unrealized_pnl(marks)
        droite = self.cash() + self._valeur_positions_ouvertes(marks) - self.capital_base
        ecart = abs(gauche - droite)
        if ecart > self.TOLERANCE:
            raise ReconciliationError(
                f"invariant comptable viole de {ecart:.12f} "
                f"(somme_pnl={gauche:.12f}, cash-derive={droite:.12f})"
            )

    def notional_deploye(self) -> float:
        """Somme des notionnels engages. Base de normalisation du verdict.

        Une strategie qui deploie 25 % du capital et un buy-and-hold qui en
        deploie 100 % ne sont comparables qu'en pourcentage de cette base.
        """
        row = self.conn.execute(
            "SELECT COALESCE(SUM(notional), 0.0) AS s FROM trades WHERE run_id=?",
            (self.run_id,),
        ).fetchone()
        return float(row["s"])

    def close(self) -> None:
        """Ferme la connexion sqlite. IDEMPOTENT : deux appels ne levent pas.

        AJOUT D'API, sans effet sur la comptabilite : rien n'est commite ni annule
        ici, chaque ecriture l'a deja ete par la methode qui l'a faite. La passe
        supprime le repertoire de bases de chaque couple des ses metriques
        extraites ; `rmtree` ne fait qu'un `unlink`, et POSIX ne rend les blocs
        qu'a la fermeture du DERNIER descripteur. Sans fermeture explicite, l'heure
        a laquelle chaque base est reellement rendue au systeme etait decidee par le
        ramasse-miettes — mesure : jusqu'a quatre couples deja supprimes encore
        alloues en meme temps, 11 980 800 o non rendus contre 4 173 824 o budgetes
        (facteur 2,87), et un `journal.sqlite-journal` orphelin observe en reel.
        """
        self.conn.close()

    def raw_rows(self) -> list[dict]:
        """Toutes les lignes du run, TRIEES par `decision_id`.

        L'ORDER BY n'est pas decoratif. `courbe_strategie` empile ses edges dans
        cet ordre, donc c'est l'ordre de SOMMATION en virgule flottante du chiffre
        que le tableau des signaux publie a 17 chiffres significatifs et qui sert
        d'ancre d'audit. Sans lui, l'ordre venait du plan de requete : le
        planificateur satisfaisait le WHERE par `idx_run_decision` et rendait deja
        les lignes triees par `decision_id` — le tri explicite conserve donc
        exactement le meme resultat — mais un ANALYZE, une autre version de sqlite
        ou un index supplementaire l'auraient change, et avec lui les derniers bits
        de l'ancre. Determinisme de principe, et non plus seulement de fait.
        """
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM trades WHERE run_id=? ORDER BY decision_id", (self.run_id,)
        )]
