"""Strategie FIXE pour le poste : politique DECLAREE -> `StrategieSignal` ; bougies OBSERVEES ->
`PaireColonnes` ; admissibilite fail-closed ; decision expliquee.

Tranche 2 (BRAINSTORM CC-027) : deux signaux mono-instrument a lookback court, parametres
declares (jamais mesures sur un train : ce serait de la selection) ; une politique est une
VERSION, empreintee ; changer une politique = nouvelle session. Le gabarit historique
`StrategieSignal.decider` est reutilise tel quel : la vue est bornee au passe observe.
"""

import hashlib
import json
from dataclasses import dataclass
from math import isfinite
from numbers import Integral, Real

import numpy as np

from tbot.data.colonnes import PaireColonnes
from tbot.engine.barrieres import Barrieres
from tbot.engine.replay import Intent
from tbot.strategie.gabarit import LOOKBACK_MAX_MINUTES, StrategieSignal
from tbot.strategie.signaux import FENETRE_SPIKE, FadeDeSpike, Saisonnalite
from tbot.validation.campagne import Variante

MINUTE_MS = 60_000
HEURE_MS = 3_600_000
SIGNAUX = ("fade_de_spike", "saisonnalite")
LOOKBACKS_MINUTES = {"fade_de_spike": FENETRE_SPIKE + 1, "saisonnalite": 1}
"""Bougies observees necessaires pour poser une decision (31 pour un rendement 30 min)."""
COLONNES = ("open", "high", "low", "close", "volume")
SCHEMA_SIGNAUX = [
    {
        "name": "fade_de_spike",
        "lookback_bars": FENETRE_SPIKE + 1,
        "params_schema": {
            "seuil_pct": {
                "type": "number",
                "max_exclusive": 0,
                "default": -1.5,
                "unit": "% sur 30 min",
                "required": True,
            }
        },
        "description": "achat apres une chute de 30 minutes sous le seuil declare",
    },
    {
        "name": "saisonnalite",
        "lookback_bars": 1,
        "params_schema": {
            "heures": {"type": "array[int 0..23]", "min_items": 1, "default": [7], "required": True}
        },
        "description": "achat a la cloture des heures UTC declarees",
    },
]
"""Ce que `capabilities.signals` publie a l'ecran (CX-002) : formes, bornes, defauts."""


@dataclass(frozen=True, slots=True)
class PolitiqueFixe:
    signal: str
    params: dict
    version: str
    variante: Variante
    empreinte: str
    pair: str

    def strategie(self) -> StrategieSignal:
        if self.signal == "fade_de_spike":
            seuil = float(self.params["seuil_pct"]) / 100.0
            return StrategieSignal(FadeDeSpike({self.pair: seuil}), self.variante)
        return StrategieSignal(Saisonnalite(frozenset(self.params["heures"])), self.variante)


@dataclass(frozen=True, slots=True)
class Decision:
    intent: Intent | None
    details: dict
    ts_decision_ms: int


def _params_valides(signal: str, params: dict) -> dict:
    if not isinstance(params, dict):
        raise ValueError("params : dictionnaire attendu")
    if signal == "fade_de_spike":
        seuil = params.get("seuil_pct")
        if (
            isinstance(seuil, bool)
            or not isinstance(seuil, Real)
            or not isfinite(seuil)
            or seuil >= 0
        ):
            raise ValueError(f"seuil_pct : nombre fini strictement negatif attendu, recu {seuil!r}")
        return {"seuil_pct": float(seuil)}
    heures = params.get("heures")
    if (
        not isinstance(heures, list)
        or not heures
        or any(
            isinstance(h, bool) or not isinstance(h, Integral) or not 0 <= h <= 23 for h in heures
        )
    ):
        raise ValueError(f"heures : liste non vide d'entiers 0..23 attendue, recu {heures!r}")
    return {"heures": sorted({int(h) for h in heures})}


def politique_depuis(d: dict, pair: str) -> PolitiqueFixe:
    """Valide une politique declaree ; toute valeur absente ou hors contrat LEVE."""
    signal = d.get("signal")
    if signal not in SIGNAUX:
        raise ValueError(f"signal inconnu {signal!r}, attendu {SIGNAUX}")
    params = _params_valides(signal, d.get("params", {}))
    version = d.get("version")
    if not isinstance(version, str) or not version.strip():
        raise ValueError("version : texte non vide attendu")
    tp_pct, sl_pct = float(d["take_profit_pct"]) * 100.0, float(d["stop_loss_pct"]) * 100.0
    variante = Variante(f"{signal}@{version}", int(d["horizon_ms"]), Barrieres(tp_pct, sl_pct), 0.0)
    identite = {
        "signal": signal,
        "params": params,
        "version": version,
        "tp_pct": tp_pct,
        "sl_pct": sl_pct,
        "horizon_ms": variante.horizon_ms,
        "pair": pair,
    }
    empreinte = hashlib.sha256(json.dumps(identite, sort_keys=True).encode()).hexdigest()[:16]
    return PolitiqueFixe(signal, params, version, variante, empreinte, pair)


def vue_depuis_bougies(rows: list[dict], pair: str, lookback_minutes: int) -> PaireColonnes | None:
    """Les `lookback_minutes` dernieres bougies OBSERVEES, en colonnes ; None si aucune."""
    if not rows:
        return None
    ts = np.array([int(r["open_time_ms"]) for r in rows], dtype=np.int64)
    if np.any(np.diff(ts) <= 0):
        raise ValueError(f"bougies observees hors ordre ou dupliquees pour {pair!r}")
    tranche = rows[-lookback_minutes:]
    colonnes = {c: np.array([float(r[c]) for r in tranche], dtype=np.float64) for c in COLONNES}
    return PaireColonnes(
        pair,
        ts[-lookback_minutes:],
        colonnes["open"],
        colonnes["high"],
        colonnes["low"],
        colonnes["close"],
        colonnes["volume"],
    )


def _contigues(rows: list[dict]) -> int:
    """Bougies CONTIGUES (pas d'une minute) en remontant depuis la derniere observee."""
    n = 0
    for i in range(len(rows) - 1, -1, -1):
        if i < len(rows) - 1 and rows[i + 1]["open_time_ms"] - rows[i]["open_time_ms"] != MINUTE_MS:
            break
        n += 1
    return n


def admissibilite(p: PolitiqueFixe, rows: list[dict]) -> tuple[bool, str | None, dict]:
    """(admissible, motif, detail) : lookback couvert ET fenetre sans minute manquante."""
    requis, observe = LOOKBACKS_MINUTES[p.signal], len(rows)
    detail = {"observed": observe, "required": requis, "contiguous": _contigues(rows)}
    if observe < requis:
        return False, "lookback_insuffisant", detail
    fenetre = rows[-requis:]
    creneaux = (int(fenetre[-1]["open_time_ms"]) - int(fenetre[0]["open_time_ms"])) // MINUTE_MS + 1
    if creneaux != requis:
        return False, "fenetre_trouee", detail | {"manquantes": creneaux - requis}
    return True, None, detail


def _expliquer(p: PolitiqueFixe, vue: PaireColonnes, ts_decision_ms: int) -> dict:
    if p.signal == "saisonnalite":
        return {"heure_utc": int((ts_decision_ms // HEURE_MS) % 24), "heures": p.params["heures"]}
    largeur = FENETRE_SPIKE + 1
    vivante = bool((vue.volume[-largeur:] > 0.0).all())
    rendement = float(vue.close[-1] / vue.close[-largeur] - 1.0) * 100.0
    return {
        "rendement_30min_pct": rendement,
        "seuil_pct": p.params["seuil_pct"],
        "fenetre_vivante": vivante,
    }


def decider(p: PolitiqueFixe, rows: list[dict]) -> Decision:
    """Decision sur les bougies observees : intention aux barrieres de la variante, ou None,
    TOUJOURS avec ses details (explicabilite). Exige l'admissibilite : sinon LEVE."""
    ok, motif, detail = admissibilite(p, rows)
    if not ok:
        raise ValueError(f"decision non admissible : {motif} {detail}")
    vue = vue_depuis_bougies(rows, p.pair, LOOKBACK_MAX_MINUTES)
    ts_decision = int(vue.open_time_ms[-1]) + MINUTE_MS
    intent = p.strategie().decider(vue)
    details = _expliquer(p, vue, ts_decision) | {"tire": intent is not None, "version": p.version}
    return Decision(intent, details, ts_decision)
