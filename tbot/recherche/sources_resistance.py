"""Preparation bornee des observations et des replays, sans campagnes ni reseau."""

import hashlib
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from tbot.recherche import indicateurs
from tbot.recherche.execution import Sortie, rejouer
from tbot.recherche.resistance import (
    DEBUT_MS,
    FIN_MS,
    HEURE,
    MINUTE,
    VARIANTES,
    Observation,
    barrieres,
)


@dataclass
class Echantillon:
    observations: list[Observation]
    sorties: dict[tuple[str, int, str], Sortie]
    axe: np.ndarray
    marques: dict[str, tuple[np.ndarray, np.ndarray]]
    provenance: list[dict]


def empreinte(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def lire_heures(path: Path) -> pd.DataFrame:
    h = pd.read_parquet(path)
    if not isinstance(h.index, pd.DatetimeIndex) or h.index.tz is None:
        raise ValueError("index horaire UTC explicite requis")
    ts = h.index.as_unit("ms").asi8
    if not len(ts) or ts.min() < DEBUT_MS or ts.max() >= FIN_MS:
        raise ValueError("cache horaire hors perimetre")
    if np.any(np.diff(ts) != HEURE):
        raise ValueError("grille horaire non reguliere; garder les trous sous forme NaN")
    return h


def lire_minutes(path: Path) -> pd.DataFrame:
    m = pd.read_parquet(
        path, filters=[("open_time_ms", ">=", DEBUT_MS), ("open_time_ms", "<", FIN_MS)]
    )
    ts = m.open_time_ms.to_numpy(dtype=np.int64)
    if not len(ts) or ts.min() < DEBUT_MS or ts.max() >= FIN_MS or np.any(np.diff(ts) <= 0):
        raise ValueError("minutes hors bornes, vides ou dupliquees")
    if not np.isfinite(m.to_numpy()).all() or (m.volume < 0).any():
        raise ValueError("donnee minute non finie ou volume negatif")
    if (m[["open", "high", "low", "close"]].to_numpy() <= 0).any():
        raise ValueError("prix minute non positif")
    return m


def marques_passees(minutes: pd.DataFrame, axe: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    vivant = minutes.loc[minutes.volume > 0]
    fins = vivant.open_time_ms.to_numpy(dtype=np.int64) + MINUTE
    pos = np.searchsorted(fins, axe, side="right") - 1
    prix = np.full(len(axe), np.nan)
    age = np.full(len(axe), np.iinfo(np.int64).max, dtype=np.int64)
    ok = pos >= 0
    prix[ok] = vivant.close.to_numpy()[pos[ok]]
    age[ok] = axe[ok] - fins[pos[ok]]
    return prix, age


def _profil(h: pd.DataFrame) -> pd.DataFrame:
    r = h.close.pct_change(fill_method=None) * 100
    return pd.DataFrame(
        {
            "r": r,
            "sigma": r.shift(1).rolling(720, min_periods=600).std(),
            "rsi": indicateurs.rsi(h.close),
            "atr_pct": 100 * indicateurs.atr(h) / h.close,
            "ema": indicateurs.ema(h.close),
        }
    )


def _observation(pair, quand, h, profil, btc, profil_btc, minutes) -> Observation:
    idx = h.index.get_loc(quand)
    ligne, b = profil.loc[quand], profil_btc.loc[quand]
    if not b.r < -2 * b.sigma or not abs(ligne.r) < 0.5 * ligne.sigma:
        raise ValueError(f"evenement source non conforme au signal : {pair} {quand}")
    decision = int(quand.value // 1_000_000 + HEURE)
    ts = minutes.open_time_ms.to_numpy()
    lo, hi = np.searchsorted(ts, [decision - HEURE, decision])
    passe = minutes.iloc[lo:hi]
    continu = len(passe) == 60 and np.all(np.diff(passe.open_time_ms) == MINUTE)
    vivant = passe.volume.to_numpy() > 0
    if not continu or passe.close.iloc[-1] != h.close.loc[quand]:
        raise ValueError(f"historique horaire non conforme aux minutes : {pair} {quand}")
    return Observation(
        pair,
        decision,
        float(h.close.loc[quand]),
        float(ligne.r - b.r),
        float((passe.volume * passe.close).sum()),
        int(vivant.sum()),
        bool(vivant[-5:].all()),
        float(ligne.atr_pct),
        float(ligne.rsi),
        bool(np.isfinite(b.ema) and btc.close.loc[quand] > b.ema),
        indicateurs.retracement(h.iloc[: idx + 1]),
    )


def _sorties_de(o: Observation, minutes: pd.DataFrame) -> dict:
    entree = o.decision_ms + MINUTE
    ts = minutes.open_time_ms.to_numpy()
    lo, hi = np.searchsorted(ts, [entree, entree + 25 * HEURE + MINUTE])
    fenetre = minutes.iloc[lo:hi]
    sorties = {
        (o.pair, o.decision_ms, "fixe"): rejouer(fenetre, entree, barrieres(o, VARIANTES[0]))
    }
    if np.isfinite(o.atr_pct) and o.atr_pct > 0:
        sorties[o.pair, o.decision_ms, "atr"] = rejouer(fenetre, entree, barrieres(o, VARIANTES[1]))
    return sorties


def _evenements(source: Path) -> pd.DataFrame:
    e = pd.read_parquet(source / "evenements.parquet", columns=["pair", "family", "time"])
    e = e.loc[e.family == "retard_btc_baisse"].copy()
    if not isinstance(e.time.dtype, pd.DatetimeTZDtype):
        raise ValueError("horodatages sources sans timezone")
    times = e.time.array.as_unit("ms").asi8
    if np.any(times < DEBUT_MS) or np.any(times >= FIN_MS):
        raise ValueError("evenements source hors perimetre")
    if e.duplicated(["pair", "time"]).any():
        raise ValueError("evenements dupliques")
    e = e.loc[times + 26 * HEURE + MINUTE < FIN_MS]
    if e.empty:
        raise ValueError("aucun evenement autorise")
    for _, group in e.groupby("pair"):
        if (group.time.sort_values().diff().dropna() < pd.Timedelta(hours=24)).any():
            raise ValueError("espacement source inferieur a 24h")
    return e


def preparer(source: Path, klines: Path, journal=print) -> Echantillon:
    e = _evenements(source)
    entrees = e.time.array.as_unit("ms").asi8 + HEURE + MINUTE
    axe = np.unique(np.r_[np.arange(DEBUT_MS, FIN_MS, HEURE), entrees, FIN_MS - MINUTE])
    btc = lire_heures(source / "hourly/BTC_USDT.parquet")
    profil_btc = _profil(btc)
    obs, sorties, marques, provenance = [], {}, {}, []
    groupes = list(e.groupby("pair", sort=True))
    for i, (pair, groupe) in enumerate(groupes):
        chemin = klines / f"{pair}.parquet"
        avant = (chemin.stat().st_size, chemin.stat().st_mtime_ns)
        h = lire_heures(source / "hourly" / chemin.name)
        m = lire_minutes(chemin)
        profil = _profil(h)
        marques[pair] = marques_passees(m, axe)
        for quand in groupe.time.sort_values():
            o = _observation(pair, quand, h, profil, btc, profil_btc, m)
            obs.append(o)
            sorties.update(_sorties_de(o, m))
        if avant != (chemin.stat().st_size, chemin.stat().st_mtime_ns):
            raise ValueError(f"source modifiee pendant la lecture : {pair}")
        provenance.append(
            {
                "pair": pair,
                "bytes": avant[0],
                "mtime_ns": avant[1],
                "cache_sha256": empreinte(source / "hourly" / chemin.name),
                "minutes_lues": len(m),
            }
        )
        if (i + 1) % 25 == 0 or i + 1 == len(groupes):
            journal(f"preparation {i + 1}/{len(groupes)} paires")
    return Echantillon(obs, sorties, axe, marques, provenance)
