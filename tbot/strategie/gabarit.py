"""L'unique enveloppe qui porte un signal en campagne.

La selectivite vient du signal ; la discipline (k_max, plafond 75 %, ordre de
volume, bougies mortes, contrat des barrieres) vient du harnais, inchange. Le
gabarit est SANS ETAT : `reset()` n'a rien a remettre a zero, et c'est teste —
un etat qui survivrait au fold serait une fuite.
"""

from dataclasses import dataclass

from tbot.data.colonnes import PaireColonnes, dernieres
from tbot.engine.replay import Intent
from tbot.strategie.signaux import SignalEntree
from tbot.validation.campagne import Variante

MINUTE_MS = 60_000

LOOKBACK_MAX_MINUTES = 10_080
"""7 jours de barres : le plafond de lookback des signaux de paire (§3).

La spec le donne comme « borne de memoire, et garantie que toute fenetre de train
l'alimente ». Le nombre n'existait ni en constante, ni en garde, ni en test : le
contrat etait tenu de fait — `FadeDeSpike` lit 31 barres, `Saisonnalite` et les
deux signaux d'indice n'en lisent aucune — mais rien n'empechait un cinquieme
signal de paire de lire la vue entiere, c'est-a-dire tout le train du fold.

La garde est structurelle plutot que declarative : le gabarit ne PEUT pas servir
davantage, puisqu'il borne la vue avant de la passer. Elle ne change rien aux
quatre signaux (le dernier horodatage, donc l'instant de decision, est identique)
et coute une tranche numpy par decision — 2,4 us mesurees, soit ~6 s par couple
de la passe reelle, contre le risque qu'un futur signal lise 90 jours de barres.
"""


@dataclass(frozen=True, slots=True)
class StrategieSignal:
    signal: SignalEntree
    variante: Variante

    def reset(self) -> None:
        """Rien a effacer : le gabarit est pur. La methode existe parce que le
        protocole l'exige, et le test verifie qu'elle ne change rien."""

    def decider(self, vue: PaireColonnes) -> Intent | None:
        ts_decision = int(vue.open_time_ms[-1]) + MINUTE_MS   # la cloture de la barre courante
        # Le signal ne voit jamais plus que le plafond de lookback du §3. La
        # derniere barre — donc l'instant de decision — est la meme des deux cotes.
        if not self.signal.tire(dernieres(vue, LOOKBACK_MAX_MINUTES), ts_decision):
            return None
        return Intent(vue.pair, self.variante.barrieres, f"signal:{self.signal.nom}")
