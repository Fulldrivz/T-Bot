"""L'unique enveloppe qui porte un signal en campagne.

La selectivite vient du signal ; la discipline (k_max, plafond 75 %, ordre de
volume, bougies mortes, contrat des barrieres) vient du harnais, inchange. Le
gabarit est SANS ETAT : `reset()` n'a rien a remettre a zero, et c'est teste —
un etat qui survivrait au fold serait une fuite.
"""

from dataclasses import dataclass

from tbot.data.colonnes import PaireColonnes
from tbot.engine.replay import Intent
from tbot.strategie.signaux import SignalEntree
from tbot.validation.campagne import Variante

MINUTE_MS = 60_000


@dataclass(frozen=True, slots=True)
class StrategieSignal:
    signal: SignalEntree
    variante: Variante

    def reset(self) -> None:
        """Rien a effacer : le gabarit est pur. La methode existe parce que le
        protocole l'exige, et le test verifie qu'elle ne change rien."""

    def decider(self, vue: PaireColonnes) -> Intent | None:
        ts_decision = int(vue.open_time_ms[-1]) + MINUTE_MS   # la cloture de la barre courante
        if not self.signal.tire(vue, ts_decision):
            return None
        return Intent(vue.pair, self.variante.barrieres, f"signal:{self.signal.nom}")
