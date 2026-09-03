"""Le classement transversal de l'univers du fold : quelle paire, plutot que quand.

Deux passes ont epuise la famille du TIMING contrarien d'indice — sa frontiere
frequence-edge est monotone et passe sous le coin du critere. La famille jamais
testee est la SELECTION : classer chaque jour les paires de l'univers entre
elles et n'acheter que les elues. Son atout structurel attaque exactement la
frontiere mesuree — un classement existe CHAQUE JOUR, la frequence est gratuite,
et toute la mesure se concentre sur l'edge.

Le rang 1 est le plus FAIBLE rendement glissant. Ce n'est pas une convention
neutre : c'est l'hypothese contrarienne du trader, portee de l'indice a la
coupe transversale. `est_parmi(..., "fort")` est son controle miroir exact — si
la force gagne, le momentum transversal regne et la mesure l'aura dit.

Garantie d'acces (meme grade que `IndiceDeMarche`, precedent BoundedView) :
`rangs_a` et `est_parmi` ne lisent que les jours STRICTEMENT clos avant
`ts_ms`. L'acces accidentel au futur est impossible ; le contournement delibere
(lire `.rangs` directement) reste un mensonge au harnais, pas un accident — et
le test « classements identiques a marche tronque et entier » le verrouille.

Le calcul des closes journaliers n'est PAS redit ici : il vient de
`indice.closes_journaliers`. Une seconde definition de « le close du jour »
ferait de l'indice et du classement deux lectures du meme marche qui ne se
recoupent plus.
"""

from dataclasses import dataclass

import numpy as np

from tbot.data.colonnes import MarcheAligne
from tbot.strategie.indice import closes_journaliers
from tbot.validation.folds import JOUR_MS

EXTREMITES = ("faible", "fort")
"""Les deux bouts du classement, et rien entre les deux.

Un troisieme mot — « milieu », « median » — designerait une regle que personne
n'a declaree avant la mesure : la levee est la porte fermee de cette famille."""


def _rangs_par_jour(
    par_paire: dict[str, dict[int, float]], paires: list[str], lookback: int, n_jours: int,
) -> dict[int, dict[str, tuple[int, int]]]:
    """Pour chaque jour clos classable, le rang de chaque paire et l'effectif.

    Le rendement glissant est `close[j] / close[j - lookback] - 1`, mesure sur
    les closes VIVANTS des DEUX bornes. Une paire muette a l'une d'elles est
    ABSENTE du classement de ce jour : l'indice, lui, mesure contre la derniere
    cotation vivante parce qu'il MOYENNE, mais un classement COMPARE — et
    comparer un rendement 5 j a un rendement 6 j n'est plus un classement.

    Tri croissant sur le couple (rendement, index dans `paires`) : a rendement
    egal, la paire la plus tot dans l'univers du fold — l'ordre de volume du
    train — prend le rang le plus faible. Deterministe, jamais un tirage.
    """
    par_jour: dict[int, dict[str, tuple[int, int]]] = {}
    for jour in range(lookback, n_jours):
        mesures: list[tuple[float, int, str]] = []
        for index, pair in enumerate(paires):
            journaliers = par_paire[pair]
            close, ancre = journaliers.get(jour), journaliers.get(jour - lookback)
            if close is None or ancre is None:
                continue
            mesures.append((close / ancre - 1.0, index, pair))
        if not mesures:
            raise ValueError(
                f"aucune paire classable au jour {jour} pour un lookback de {lookback} j : "
                "aucune des paires de l'univers ne cote aux DEUX bornes du rendement, et "
                "un classement vide se lirait « personne n'est elu » la ou la donnee manque"
            )
        mesures.sort()
        effectif = len(mesures)
        par_jour[jour] = {pair: (rang, effectif)
                          for rang, (_r, _i, pair) in enumerate(mesures, start=1)}
    return par_jour


@dataclass(frozen=True, slots=True)
class ClassementTransversal:
    """Les rangs de chaque jour clos, par fenetre de lookback.

    `rangs[lookback][jour]` vaut `{paire: (rang, effectif)}` — rang 1 = le plus
    FAIBLE rendement, effectif = le nombre de paires classees CE jour-la (jamais
    la taille de l'univers, qu'une paire muette ne rejoint pas).
    """

    debut_ms: int
    jours_fin_ms: np.ndarray                                 # cloture de chaque jour, croissant
    rangs: dict[int, dict[int, dict[str, tuple[int, int]]]]  # lookback -> jour -> paire -> rang

    def jours_clos_avant(self, ts_ms: int) -> int:
        return int(np.searchsorted(self.jours_fin_ms, ts_ms, side="right"))

    def _classement_du_jour(
        self, ts_ms: int, lookback_jours: int,
    ) -> tuple[int, dict[str, tuple[int, int]]]:
        """(jour lu, ses rangs) — le classement du dernier jour STRICTEMENT clos.

        Le bornage vit a CET endroit seul : tout ce qui lit le classement passe
        par ici, et rien d'autre ne touche `jours_fin_ms`.
        """
        if lookback_jours not in self.rangs:
            raise ValueError(
                f"lookback de {lookback_jours} j jamais construit (construits : "
                f"{sorted(self.rangs)}) : servir la fenetre la plus proche ferait tirer "
                "un signal sur un classement qui n'est pas le sien")
        n = self.jours_clos_avant(ts_ms)
        if n == 0:
            raise ValueError(f"aucun jour clos avant {ts_ms} : rien a classer")
        jour, par_jour = n - 1, self.rangs[lookback_jours]
        if jour not in par_jour:
            raise ValueError(
                f"jour {jour} : moins de {lookback_jours} jour(s) le precedent dans la "
                "fenetre du fold, et un rendement glissant ne se mesure pas sur un "
                "historique plus court que sa propre fenetre")
        return jour, par_jour[jour]

    def rangs_a(self, ts_ms: int, lookback_jours: int) -> dict[str, tuple[int, int]]:
        """`{paire: (rang, effectif)}` au soir du dernier jour clos avant `ts_ms`.

        COPIE : ce dictionnaire est lu par chaque paire a chaque barre, et un
        appelant qui le viderait par megarde changerait silencieusement les
        decisions de toutes les suivantes.
        """
        return dict(self._classement_du_jour(ts_ms, lookback_jours)[1])

    def est_parmi(
        self, pair: str, ts_ms: int, lookback_jours: int, bornes: int, extremite: str,
    ) -> bool:
        """`pair` est-elle parmi les `bornes` plus faibles (ou plus fortes) ?

        Un effectif inferieur a `2 x bornes` LEVE en nommant le jour : un podium
        de 3 sur 4 classees serait un hasard, pas une selection, et le rendre
        « vrai » ferait entrer le signal sur presque tout l'univers.

        Une paire absente du classement du jour rend False — elle n'est pas
        elue, et elle n'est pas non plus une erreur : c'est la convention
        d'exclusion de l'indice (jamais remplissage), portee au classement.
        """
        if extremite not in EXTREMITES:
            raise ValueError(f"extremite inconnue : {extremite!r} (attendues : {EXTREMITES})")
        if bornes <= 0:
            raise ValueError(f"bornes doit etre strictement positif, recu {bornes}")
        jour, rangs = self._classement_du_jour(ts_ms, lookback_jours)
        effectif = len(rangs)
        if effectif < 2 * bornes:
            raise ValueError(
                f"effectif {effectif} au jour {jour} (clos a "
                f"{int(self.jours_fin_ms[jour])}) : il en faut {2 * bornes} pour un podium "
                f"de {bornes} — en dessous, l'election designe presque tout l'univers")
        entree = rangs.get(pair)
        if entree is None:
            return False
        rang = entree[0]
        return rang <= bornes if extremite == "faible" else rang > effectif - bornes


def construire_classement(
    marche: MarcheAligne, paires: list[str], debut_ms: int, fin_ms: int,
    lookbacks_jours: frozenset[int],
) -> ClassementTransversal:
    """Le classement du fold, toutes fenetres demandees construites ENSEMBLE.

    Un seul parcours des closes journaliers sert les trois fenetres du jeu
    ({5, 10, 20}) : les six signaux miroirs partagent alors l'objet, et le
    classement d'un fold ne se recalcule pas une fois par fenetre.

    La fenetre couvre train ET test : le classement est LU pendant le test, et
    `ClassementTransversal` ne rend que les jours clos avant l'instant demande.

    Leve plutot que de servir un classement muet : un lookback plus long que la
    fenetre ne classerait aucun jour, et un jour ou aucune paire ne cote aux
    deux bornes n'a pas de classement du tout.
    """
    if not paires:
        raise ValueError("aucune paire : un classement transversal sans univers ne classe rien")
    if not lookbacks_jours:
        raise ValueError("aucun lookback : un classement sans fenetre ne mesure aucun rendement")
    non_positifs = sorted(n for n in lookbacks_jours if n <= 0)
    if non_positifs:
        raise ValueError(f"lookback(s) non strictement positif(s) : {non_positifs}")
    n_jours = (fin_ms - debut_ms) // JOUR_MS
    trop_longs = sorted(n for n in lookbacks_jours if n >= n_jours)
    if trop_longs:
        raise ValueError(
            f"fenetre de {n_jours} jour(s) pour le(s) lookback(s) {trop_longs} : aucun jour "
            "ne serait classable, et un classement muet ne se distingue pas d'un classement "
            "ou personne n'est elu")
    par_paire = {p: closes_journaliers(marche, p, debut_ms, fin_ms) for p in paires}
    rangs = {n: _rangs_par_jour(par_paire, paires, n, n_jours) for n in sorted(lookbacks_jours)}
    jours_fin = debut_ms + (np.arange(n_jours, dtype=np.int64) + 1) * JOUR_MS
    return ClassementTransversal(debut_ms, jours_fin, rangs)
