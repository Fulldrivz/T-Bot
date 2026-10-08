"""Session de simulation : configuration IMMUABLE, etat mutable, magasin data/paper/<id>/.

Changer un champ de configuration = nouvelle session (capital, couts, protections figes).
Le `Ledger` epingle lui aussi capital et frais (P7) : un second demarrage avec d'autres
valeurs leve. Rien ici ne lit le magasin historique ni la reserve (D2).
"""

import json
from dataclasses import asdict, dataclass, field, fields
from math import isfinite
from numbers import Real
from pathlib import Path

from tbot.poste.fills import ModeleFill

LIFECYCLES = ("preparing", "ready", "running", "paused", "draining", "ended", "error")
FEED_HEALTHS = ("fresh", "stale", "disconnected")
MODES_COMPTE = ("manual", "bot")
MODES_FLUX = ("synthetic", "binance")
DEFAUTS = {
    "delai_ms": 2_000,
    "ttl_ms": 60_000,
    "cadence_cotations_ms": 5_000,
    "cadence_bougies_ms": 60_000,
    "max_portfolio_pct": 0.75,
    "horizon_ms": 86_400_000,
    "seed": None,
}


def _reel(
    payload: dict,
    nom: str,
    minimum_exclu: float | None = None,
    maximum_inclus: float | None = None,
) -> float:
    if nom not in payload:
        raise ValueError(f"champ obligatoire absent : {nom}")
    v = payload[nom]
    if isinstance(v, bool) or not isinstance(v, Real) or not isfinite(v):
        raise ValueError(f"{nom} : nombre fini attendu, recu {v!r}")
    if minimum_exclu is not None and v <= minimum_exclu:
        raise ValueError(f"{nom} doit etre > {minimum_exclu}")
    if maximum_inclus is not None and v > maximum_inclus:
        raise ValueError(f"{nom} doit etre <= {maximum_inclus}")
    return float(v)


def _texte(payload: dict, nom: str, choix: tuple[str, ...] | None = None) -> str:
    if nom not in payload:
        raise ValueError(f"champ obligatoire absent : {nom}")
    v = payload[nom]
    if not isinstance(v, str) or not v.strip() or v != v.strip():
        raise ValueError(f"{nom} : texte non vide sans espaces aux extremites, recu {v!r}")
    if nom == "instrument" and " " in v:
        raise ValueError(f"instrument : symbole sans espace attendu, recu {v!r}")
    if choix is not None and v not in choix:
        raise ValueError(f"{nom} hors de {choix} : {v!r}")
    return v


def _politique(p: dict) -> dict | None:
    """Compte bot : `signal_policy` obligatoire et VALIDEE avant toute persistance ; compte
    manuel : ignoree (None). L'import est local : strategie_live tire le catalogue historique."""
    if p["account_mode"] != "bot":
        return None
    politique = p.get("signal_policy")
    if not isinstance(politique, dict):
        raise ValueError("signal_policy : obligatoire pour un compte bot")
    from tbot.poste.strategie_live import politique_depuis

    effectif = {k: p[k] for k in ("stop_loss_pct", "take_profit_pct", "horizon_ms")}
    validee = politique_depuis({**politique, **effectif}, p["instrument"])
    return {"signal": validee.signal, "params": validee.params, "version": validee.version}


@dataclass(frozen=True, slots=True)
class ConfigSession:
    id: str
    name: str
    created_at_ms: int
    instrument: str
    initial_capital: float
    account_mode: str
    feed_mode: str
    fee_bps: float
    slippage_bps: float
    risk_pct: float
    max_position_pct: float
    max_portfolio_pct: float
    stop_loss_pct: float
    take_profit_pct: float
    horizon_ms: int
    delai_ms: int
    ttl_ms: int
    cadence_cotations_ms: int
    cadence_bougies_ms: int
    seed: int | None
    market: str = "binance_spot"
    account_currency: str = "USDT"
    creation_request_id: str | None = None
    creation_empreinte: str | None = None
    signal_policy: dict | None = None
    sha_git: str | None = None

    @classmethod
    def depuis_payload(cls, payload: dict, id: str, created_at_ms: int) -> "ConfigSession":
        p = {**DEFAUTS, **payload}
        return cls(
            id=id,
            name=_texte(p, "name"),
            created_at_ms=int(created_at_ms),
            instrument=_texte(p, "instrument"),
            initial_capital=_reel(p, "initial_capital", 0.0),
            account_mode=_texte(p, "account_mode", MODES_COMPTE),
            feed_mode=_texte(p, "feed_mode", MODES_FLUX),
            fee_bps=_reel(p, "fee_bps", -1e-12),
            slippage_bps=_reel(p, "slippage_bps", -1e-12),
            risk_pct=_reel(p, "risk_pct", 0.0, 1.0),
            max_position_pct=_reel(p, "max_position_pct", 0.0, 1.0),
            max_portfolio_pct=_reel(p, "max_portfolio_pct", 0.0, 1.0),
            stop_loss_pct=_reel(p, "stop_loss_pct", 0.0, 1.0),
            take_profit_pct=_reel(p, "take_profit_pct", 0.0),
            horizon_ms=int(_reel(p, "horizon_ms", 0.0)),
            delai_ms=int(_reel(p, "delai_ms", -1e-12)),
            ttl_ms=int(_reel(p, "ttl_ms", 0.0)),
            cadence_cotations_ms=int(_reel(p, "cadence_cotations_ms", 0.0)),
            cadence_bougies_ms=int(_reel(p, "cadence_bougies_ms", 0.0)),
            seed=None if p["seed"] is None else int(p["seed"]),
            signal_policy=_politique(p),
        )

    def effectif_politique(self) -> dict:
        """La configuration EFFECTIVE qui entre dans l'empreinte d'une version (CX-002)."""
        return {
            k: getattr(self, k)
            for k in (
                "stop_loss_pct",
                "take_profit_pct",
                "horizon_ms",
                "fee_bps",
                "slippage_bps",
                "delai_ms",
                "ttl_ms",
                "seed",
                "feed_mode",
            )
        }

    def modele_fill(self) -> ModeleFill:
        return ModeleFill(self.delai_ms, self.ttl_ms, self.slippage_bps, self.cadence_cotations_ms)

    def vers_dict(self) -> dict:
        return asdict(self)


@dataclass
class EtatSession:
    revision: int = 0
    lifecycle: str = "preparing"
    feed_health: str = "disconnected"
    last_closed_bar_ms: int | None = None
    last_quote_received_ms: int | None = None
    decalage_horloge_ms: int | None = None
    equity_max: float | None = None
    segments_degrades: list = field(default_factory=list)
    manual_interventions: int = 0

    def vers_dict(self) -> dict:
        if self.lifecycle not in LIFECYCLES:
            raise ValueError(f"lifecycle inconnu : {self.lifecycle!r}")
        if self.feed_health not in FEED_HEALTHS:
            raise ValueError(f"feed_health inconnu : {self.feed_health!r}")
        return asdict(self)

    @classmethod
    def depuis_dict(cls, d: dict) -> "EtatSession":
        noms = {f.name for f in fields(cls)}
        if set(d) != noms:
            raise ValueError(f"etat de session incomplet ou inconnu : {sorted(set(d) ^ noms)}")
        e = cls(**d)
        e.vers_dict()
        return e


class MagasinSession:
    def __init__(self, racine: Path, id: str) -> None:
        self.id = id
        self.dossier = Path(racine) / id
        self.chemin_journal_live = self.dossier / "live.sqlite"
        self.chemin_ledger = self.dossier / "ledger.sqlite"
        self.chemin_journal_moteur = self.dossier / "journal.sqlite"

    def existe(self) -> bool:
        return (self.dossier / "session.json").exists()

    def ecrire_config(self, c: ConfigSession) -> None:
        self.dossier.mkdir(parents=True, exist_ok=True)
        chemin = self.dossier / "session.json"
        if chemin.exists():
            raise FileExistsError(
                f"configuration deja ecrite : {chemin} (une session est immuable)"
            )
        chemin.write_text(json.dumps(c.vers_dict(), indent=2, ensure_ascii=False, allow_nan=False))

    def lire_config(self) -> ConfigSession:
        return ConfigSession(**json.loads((self.dossier / "session.json").read_text()))

    def ecrire_etat(self, e: EtatSession) -> None:
        tmp = self.dossier / "etat.json.tmp"
        tmp.write_text(json.dumps(e.vers_dict(), indent=2, ensure_ascii=False, allow_nan=False))
        tmp.replace(self.dossier / "etat.json")

    def lire_etat(self) -> EtatSession:
        return EtatSession.depuis_dict(json.loads((self.dossier / "etat.json").read_text()))

    def etat_existe(self) -> bool:
        return (self.dossier / "etat.json").exists()

    @staticmethod
    def lister(racine: Path) -> list[str]:
        racine = Path(racine)
        if not racine.exists():
            return []
        return sorted(p.name for p in racine.iterdir() if (p / "session.json").exists())
