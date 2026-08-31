"""Volume quote journalier, stocke par paire.

Sert exclusivement a reconstruire l'univers a chaque fold sur le volume du
TRAIN. Trier par la liquidite d'aujourd'hui vaut +15,3 %/an d'information du
futur, mesure : univers ex-ante -8,086 %/mois contre post-hoc -6,893 %/mois.
"""

import json
from pathlib import Path


class VolumeStore:
    def __init__(self, racine: Path):
        self.racine = Path(racine)
        self.racine.mkdir(parents=True, exist_ok=True)

    def _chemin(self, pair: str) -> Path:
        return self.racine / f"{pair.replace('/', '_')}.json"

    def ecrire(self, pair: str, series: list[tuple[int, float]]) -> Path:
        if not series:
            raise ValueError(f"refus d'ecrire une serie vide pour {pair!r}")
        chemin = self._chemin(pair)
        chemin.write_text(json.dumps({str(t): v for t, v in series}))
        return chemin

    def lire(self, pair: str) -> dict[int, float]:
        chemin = self._chemin(pair)
        if not chemin.exists():
            raise FileNotFoundError(f"aucun volume stocke pour {pair!r} ({chemin})")
        return {int(t): float(v) for t, v in json.loads(chemin.read_text()).items()}

    def moyenne_sur(self, pair: str, debut_ms: int, fin_ms: int) -> float:
        """Volume quote moyen sur une fenetre. Leve si la fenetre est vide.

        Fail-closed : une paire sans volume sur la fenetre du train n'est pas
        une paire a volume nul, c'est une paire dont on ne sait rien.
        """
        valeurs = [v for t, v in self.lire(pair).items() if debut_ms <= t < fin_ms]
        if not valeurs:
            raise ValueError(
                f"aucun volume pour {pair!r} entre {debut_ms} et {fin_ms} — "
                "impossible de la classer, et inventer un zero la ferait "
                "silencieusement disparaitre du classement"
            )
        return sum(valeurs) / len(valeurs)
