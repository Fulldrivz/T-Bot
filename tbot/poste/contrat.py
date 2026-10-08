"""Le contrat de la facade (CX-022, gele) : erreurs, provenance, empreintes, corps de commandes.

Extrait de `service.py` (limite de 400 lignes). Rien ici ne touche un pilote : fonctions pures
et une source de flux indisponible, explicite.
"""

import json
import subprocess
from pathlib import Path

from tbot.poste.session import ConfigSession


class ServiceError(RuntimeError):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


class SourceIndisponible:
    """Flux public sans fabrique : chaque lecture est une coupure explicite, jamais un prix."""

    def cotation(self, t_requete_ms=None):
        raise ConnectionError("flux public indisponible dans ce processus")

    def bougies_closes(self, jusqua_ms):
        raise ConnectionError("flux public indisponible dans ce processus")


def _sha_git() -> str | None:
    """Le SHA du code qui tourne, pour la provenance d'une version ; None si git est absent."""
    racine = Path(__file__).resolve().parents[2]
    try:
        sortie = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=racine,
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return sortie.stdout.strip() or None


def _versions(config: ConfigSession, strategie: dict | None) -> list[dict]:
    if strategie is None:
        return []
    return [
        {
            "id": strategie["version"],
            "fingerprint": strategie["fingerprint"],
            "policy": {"signal": strategie["signal"], "params": strategie["params"]},
            "effective": config.effectif_politique(),
            "sha_git": config.sha_git,
            "declared_at_ms": config.created_at_ms,
            "active_from_ms": config.created_at_ms,
        }
    ]


def _request_id(payload: dict) -> str:
    rid = payload.get("request_id") if isinstance(payload, dict) else None
    if not isinstance(rid, str) or not rid.strip():
        raise ServiceError(400, "bad_request", "request_id obligatoire")
    return rid


def _empreinte(valeur) -> str:
    return json.dumps(valeur, sort_keys=True, ensure_ascii=False, default=str)


def _contenu(action: str, payload: dict) -> dict:
    """Le contenu canonique d'une commande, tel que le pilote le journalise."""
    if action == "order":
        try:
            return {
                "notional": float(payload.get("notional")),
                "stop_loss_pct": float(payload.get("stop_loss_pct")),
                "take_profit_pct": float(payload.get("take_profit_pct")),
            }
        except (TypeError, ValueError) as exc:
            raise ServiceError(
                400, "bad_request", "notional, stop_loss_pct, take_profit_pct numeriques attendus"
            ) from exc
    if action == "close":
        return {"decision_id": payload.get("decision_id")}
    return {}
