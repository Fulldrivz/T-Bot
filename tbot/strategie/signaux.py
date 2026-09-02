"""Les quatre signaux d'entree — chacun UNE hypothese du trader, falsifiable.

`creux_de_marche` teste « record de bas -> acheter » au seul etage ou sa
justification existe (l'indice reconstitue) ; `sommet_de_marche` est son
controle miroir : si le miroir gagne, le momentum regne et la mesure l'aura
dit. Un instrument qui ne peut pas contredire le conseil ne mesure rien.

Tous purs, deterministes, sans etat mutable, sans tirage.
"""

from dataclasses import dataclass
from typing import Protocol

from tbot.data.colonnes import PaireColonnes
from tbot.strategie.indice import IndiceDeMarche

NOMS_SIGNAUX = ("creux_de_marche", "sommet_de_marche", "fade_de_spike", "saisonnalite")


class SignalEntree(Protocol):
    nom: str

    def tire(self, vue: PaireColonnes, ts_ms: int) -> bool: ...


@dataclass(frozen=True, slots=True)
class CreuxDeMarche:
    """L'indice cloture au plus-bas de la fenetre -> la porte d'entree s'ouvre."""

    indice: IndiceDeMarche
    fenetre_jours: int
    nom: str = "creux_de_marche"

    def tire(self, vue: PaireColonnes, ts_ms: int) -> bool:
        return self.indice.record_bas_a(ts_ms, self.fenetre_jours)


@dataclass(frozen=True, slots=True)
class SommetDeMarche:
    """Controle miroir : l'indice cloture au plus-haut -> entrer."""

    indice: IndiceDeMarche
    fenetre_jours: int
    nom: str = "sommet_de_marche"

    def tire(self, vue: PaireColonnes, ts_ms: int) -> bool:
        return self.indice.record_haut_a(ts_ms, self.fenetre_jours)
