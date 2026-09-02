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


FENETRE_SPIKE = 30


@dataclass(frozen=True, slots=True)
class FadeDeSpike:
    """« ±6 % en 2 min » du trader, inverse pour du long : une chute violente
    et courte se rachete. Le seuil est le p01 des rendements 30 min du train de
    la paire — jamais un nombre choisi, et mesure par le MEME estimateur que ce
    signal (RULING SP4) : des fenetres DENSES de 31 bougies, sans compactage.

    Compacter d'abord les bougies mortes (les retirer puis mesurer sur ce qui
    reste) ponterait le trou dans le temps — exactement l'erreur que la
    correction de `seuil_spike` a fermee. Le rendement se mesure donc sur les
    31 DERNIERES LIGNES de la vue, telles quelles. Si l'une d'elles est morte
    (volume nul), la fenetre est trouee : ce n'est pas une donnee substituable
    par une autre (S6.2), c'est une hypothese qu'on ne peut simplement pas
    poser sur ce pas — le signal ne tire pas. Le seuil et le signal partagent
    ainsi le meme estimateur, sans quoi le p01 mesurerait une grandeur
    differente de celle comparee au runtime.
    """

    seuils_par_paire: dict[str, float]
    nom: str = "fade_de_spike"

    def tire(self, vue: PaireColonnes, ts_ms: int) -> bool:
        seuil = self.seuils_par_paire[vue.pair]     # KeyError = fail-closed voulu
        largeur = FENETRE_SPIKE + 1
        if len(vue.close) < largeur:
            raise ValueError(
                f"{len(vue.close)} ligne(s) pour {vue.pair!r} : il en faut 31 "
                "pour un rendement 30 minutes"
            )
        if (vue.volume[-largeur:] <= 0.0).any():
            return False               # fenetre trouee : rien a mesurer, on n'entre pas
        rendement = float(vue.close[-1] / vue.close[-largeur] - 1.0)
        return rendement < seuil


HEURE_MS = 3_600_000


@dataclass(frozen=True, slots=True)
class Saisonnalite:
    """Les seances du trader (« 7h-9h », « 10h30 », « 12h30 ») : la crypto cote
    24/7 mais a des seances. Entrer seulement aux heures UTC dont le rendement
    forward net mesure au train est le meilleur (top-3)."""

    heures: frozenset[int]
    nom: str = "saisonnalite"

    def __post_init__(self) -> None:
        if not self.heures:
            raise ValueError("aucune heure favorable : un signal qui ne tire jamais ne mesure rien")
        hors_cadran = self.heures - set(range(24))
        if hors_cadran:
            raise ValueError(f"heure(s) hors cadran : {sorted(hors_cadran)}")

    def tire(self, vue: PaireColonnes, ts_ms: int) -> bool:
        return int((ts_ms // HEURE_MS) % 24) in self.heures
