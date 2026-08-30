"""Stockage Parquet des bougies. Un fichier par paire.

63 M de bougies (60 paires x 24 mois) tiennent en ~800 Mo en Parquet
compresse, contre 5 a 6 Go en SQLite, avec des lectures colonnaires
10 a 50x plus rapides.
"""

from pathlib import Path

import pandas as pd

from tbot.core.types import Candle

INTERVALLE_MS = 60_000
"""Bougies 1 minute."""

COLONNES = ["open_time_ms", "open", "high", "low", "close", "volume"]


class KlineStore:
    def __init__(self, racine: Path):
        self.racine = Path(racine)
        self.racine.mkdir(parents=True, exist_ok=True)

    def _chemin(self, pair: str) -> Path:
        return self.racine / f"{pair.replace('/', '_')}.parquet"

    def ecrire(self, pair: str, bougies: list[Candle]) -> Path:
        if not bougies:
            raise ValueError(f"refus d'ecrire une liste vide pour {pair!r}")
        nouveau = pd.DataFrame(
            [[c.open_time_ms, c.open, c.high, c.low, c.close, c.volume] for c in bougies],
            columns=COLONNES,
        )
        chemin = self._chemin(pair)
        if chemin.exists():
            nouveau = pd.concat([pd.read_parquet(chemin), nouveau], ignore_index=True)
        nouveau = (
            nouveau.drop_duplicates(subset="open_time_ms", keep="last")
            .sort_values("open_time_ms")
            .reset_index(drop=True)
        )
        nouveau.to_parquet(chemin, index=False, compression="zstd")
        return chemin

    def lire(self, pair: str) -> list[Candle]:
        chemin = self._chemin(pair)
        if not chemin.exists():
            raise FileNotFoundError(f"aucune donnee stockee pour {pair!r} ({chemin})")
        df = pd.read_parquet(chemin).sort_values("open_time_ms")
        return [
            Candle(
                open_time_ms=int(r.open_time_ms), open=float(r.open), high=float(r.high),
                low=float(r.low), close=float(r.close), volume=float(r.volume),
            )
            for r in df.itertuples(index=False)
        ]

    def paires_disponibles(self) -> list[str]:
        return sorted(p.stem.replace("_", "/") for p in self.racine.glob("*.parquet"))
