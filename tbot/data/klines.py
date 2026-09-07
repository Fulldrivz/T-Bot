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

    def divergences(self, pair: str, bougies: list[Candle]) -> int:
        """Combien de bougies DEJA stockees un `ecrire(pair, bougies)` changerait.

        `ecrire` dedoublonne par `open_time_ms` en gardant la DERNIERE version :
        une source qui repasse sur des bougies deja presentes les ecrase donc en
        silence. Ce compte est la trace de ce qui changerait — un COMPTAGE, jamais
        une mesure : comparaison EXACTE des cinq valeurs (o/h/l/c/v), aucune
        tolerance, et zero quand le fichier ou la fenetre demandee sont vides.

        Seule la fenetre couverte par `bougies` est relue (`filters`), ce qui
        laisse Parquet elaguer les groupes de lignes hors bornes : un mois marche
        avant le debut du magasin ne coute alors qu'une lecture de metadonnees.
        """
        chemin = self._chemin(pair)
        if not chemin.exists() or not bougies:
            return 0
        horodatages = [c.open_time_ms for c in bougies]
        stockees = pd.read_parquet(
            chemin,
            filters=[("open_time_ms", ">=", min(horodatages)),
                     ("open_time_ms", "<=", max(horodatages))],
        )
        connues = {
            int(r.open_time_ms): (float(r.open), float(r.high), float(r.low),
                                  float(r.close), float(r.volume))
            for r in stockees.itertuples(index=False)
        }
        return sum(
            1 for c in bougies
            if c.open_time_ms in connues
            and connues[c.open_time_ms] != (c.open, c.high, c.low, c.close, c.volume)
        )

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
