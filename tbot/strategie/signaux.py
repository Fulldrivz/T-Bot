"""Les signaux d'entree — chacun UNE hypothese du trader, falsifiable.

`creux_de_marche` teste « record de bas -> acheter » au seul etage ou sa
justification existe (l'indice reconstitue) ; `sommet_de_marche` est son
controle miroir : si le miroir gagne, le momentum regne et la mesure l'aura
dit. Un instrument qui ne peut pas contredire le conseil ne mesure rien.

La passe n°1 a rendu une abstention : la famille contrarienne d'indice est la
seule positive, et elle echoue sur la FREQUENCE (mediane 14 trades/fold contre
30 exiges). SP6 elargit donc CETTE famille — `creux_40` et `creux_20` raccourcissent
la fenetre du record, `CreuxPartiel` et `Profondeur` remplacent l'egalite stricte
au minimum par un percentile du train. Plus de jours declencheurs, meme regle,
memes barres. Les quatre anciens noms ne bougent pas : la passe n°1 et le
registre doivent rester relisibles.

La passe n°2 a rendu une abstention elle aussi : la frontiere frequence-edge de
cette famille est monotone et passe sous le coin du critere. SP7 change donc de
FAMILLE, sans rien retirer : `SelectionTransversale` ne demande plus « quand
acheter » mais « quelle paire » — un classement existe CHAQUE JOUR, la frequence
est gratuite, et toute la mesure se concentre sur l'edge. Six noms, trois
fenetres declarees x deux directions : les miroirs sont la moitie du jeu.

Tous purs, deterministes, sans etat mutable, sans tirage.
"""

from dataclasses import dataclass
from typing import Protocol

from tbot.data.colonnes import PaireColonnes
from tbot.strategie.classement import ClassementTransversal
from tbot.strategie.indice import IndiceDeMarche

NOMS_SIGNAUX = ("creux_de_marche", "sommet_de_marche", "fade_de_spike", "saisonnalite",
                "creux_40", "creux_20", "creux_partiel", "profondeur",
                "faible_5", "faible_10", "faible_20", "fort_5", "fort_10", "fort_20")
"""Tout ce qu'un `--signal` ou une `fabrique_du_fold` accepte d'armer.

Ce n'est PAS le jeu d'une passe : `mesurer_signaux.SIGNAUX_PASSE` declare, lui,
les signaux qu'une passe donnee met en concurrence. Les quatre premiers noms sont
ceux de la passe n°1, inchanges au caractere pres ; les quatre suivants
l'elargissement de la passe n°2 ; les SIX derniers la famille transversale de la
passe n°3, appariee par construction — `faible_L` et `fort_L` vont par deux, et
retirer un miroir priverait son hypothese de refutateur."""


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


@dataclass(frozen=True, slots=True)
class CreuxPartiel:
    """L'indice cloture a MOINS DE `seuil` au-dessus de son plus-bas de la
    fenetre -> la porte s'ouvre.

    L'elargissement du `creux_de_marche` : la ou celui-ci exige l'egalite stricte
    au minimum (un seul jour sur la fenetre, d'ou la mediane de 14 trades/fold qui
    a fait echouer la passe n°1), celui-ci ouvre le voisinage du creux. `seuil`
    n'est jamais un nombre choisi : c'est le p10 de la distribution du TRAIN,
    mesure par `seuils.seuil_proximite` avec la MEME fenetre de reference que
    celle armee ici — sans quoi le percentile mesurerait une grandeur differente
    de celle comparee au runtime (precedent seuil_spike/FadeDeSpike).

    Comparaison INCLUSIVE : a seuil exactement egal a la mesure, le signal tire.
    Un `<` strict rendrait le p10 muet sur le jour meme qui l'a defini.
    """

    indice: IndiceDeMarche
    fenetre_jours: int
    seuil: float
    nom: str = "creux_partiel"

    def tire(self, vue: PaireColonnes, ts_ms: int) -> bool:
        return bool(self.indice.proximite_du_bas_a(ts_ms, self.fenetre_jours) <= self.seuil)


@dataclass(frozen=True, slots=True)
class Profondeur:
    """Le drawdown de l'indice depuis son plus-haut de la fenetre depasse
    `seuil` -> la porte s'ouvre.

    « Acheter en solde » : l'hypothese contrarienne mesuree en AMPLITUDE de
    baisse plutot qu'en position relative au plus-bas. `seuil` est le p75 de la
    distribution du train (`seuils.seuil_profondeur`), meme fenetre de reference
    que celle armee ici, et comparaison INCLUSIVE pour la meme raison que
    `CreuxPartiel`.
    """

    indice: IndiceDeMarche
    fenetre_jours: int
    seuil: float
    nom: str = "profondeur"

    def tire(self, vue: PaireColonnes, ts_ms: int) -> bool:
        return bool(self.indice.drawdown_a(ts_ms, self.fenetre_jours) >= self.seuil)


@dataclass(frozen=True, slots=True)
class SelectionTransversale:
    """La paire est parmi les `bornes` plus faibles (ou plus fortes) de l'univers
    en rendement glissant `lookback_jours` -> la porte d'entree s'ouvre.

    UNE classe, DEUX directions : `extremite` vaut « faible » (l'hypothese
    contrarienne, portee de l'indice a la coupe transversale) ou « fort » (son
    controle miroir — si la force gagne, le momentum transversal regne). Un
    miroir n'est pas une variante optionnelle : c'est ce qui rend « faible
    gagne » refutable.

    `bornes` = B est la CAPACITE du portefeuille (`k_max`), transmise, jamais une
    constante locale dupliquee : on elit autant de paires qu'on peut en tenir.
    Le moteur sert les paires dans l'ordre de volume et prend les k premieres qui
    tirent ; un signal transversal ne tirant QUE pour ses B elues, les creneaux de
    `k_max` vont exactement aux paires classees. Le classement EST l'allocation,
    sans que le moteur soit touche — et sans ponderation par rang.

    Le bornage temporel vit tout entier dans `ClassementTransversal` : ce signal
    ne connait ni les jours ni les closes, il pose une question et transmet la
    reponse.
    """

    classement: ClassementTransversal
    lookback_jours: int
    bornes: int
    extremite: str
    nom: str

    def tire(self, vue: PaireColonnes, ts_ms: int) -> bool:
        return self.classement.est_parmi(vue.pair, ts_ms, self.lookback_jours,
                                         self.bornes, self.extremite)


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
