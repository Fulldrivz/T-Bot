"""L'indice equipondere de l'univers du fold, en journalier, borne par horodatage.

La regle des records du trader (« record de bas -> acheter ») ne vaut que pour un
indice reconstitue — c'est sa justification meme (« si une societe se casse la
gueule, il la change »). Le seul objet de notre marche qui EST un indice
reconstitue, c'est l'univers top-60 par volume, recompose a chaque fold. Cet
indice-la se calcule ici, de nos propres bougies.

Garantie d'acces (meme grade que `vue_a`, precedent BoundedView) : `valeur_a`,
`record_bas_a`, `record_haut_a`, `proximite_du_bas_a` et `drawdown_a` ne lisent
que les jours STRICTEMENT clos avant `ts_ms`. L'acces accidentel au futur est
impossible ; le contournement delibere (lire `.valeurs` directement) reste un
mensonge au harnais, pas un accident — et
le test « decisions identiques a serie tronquee et entiere » le verrouille.
"""

from dataclasses import dataclass

import numpy as np

from tbot.data.colonnes import MarcheAligne
from tbot.validation.folds import JOUR_MS


def closes_journaliers(
    marche: MarcheAligne, pair: str, debut_ms: int, fin_ms: int
) -> dict[int, float]:
    """Le dernier close VIVANT de chaque jour (S6.2 : volume 0 = pas de cote).

    PUBLIQUE parce qu'elle a un SECOND consommateur : `strategie.classement`
    mesure ses rendements glissants sur les memes closes journaliers que
    l'indice. Le calcul vit a UN endroit — deux copies deriveraient, et deux
    definitions de « le close du jour » feraient de l'indice et du classement
    deux lectures du meme marche qui ne se recoupent plus.
    """
    n = len(marche.horodatages())
    vue = marche.vue_a(pair, n - 1)
    dans_fenetre = (vue.open_time_ms >= debut_ms) & (vue.open_time_ms < fin_ms)
    vivant = vue.volume > 0.0
    ts = vue.open_time_ms[dans_fenetre & vivant]
    closes = vue.close[dans_fenetre & vivant]
    par_jour: dict[int, float] = {}
    for t, c in zip(ts.tolist(), closes.tolist(), strict=True):
        par_jour[(int(t) - debut_ms) // JOUR_MS] = float(c)   # le dernier ecrase : close du soir
    return par_jour


_closes_journaliers = closes_journaliers
"""Alias prive conserve : le nom d'origine reste lisible dans les relectures
et les journaux de SP3 a SP6, qui le citent."""


@dataclass(frozen=True, slots=True)
class IndiceDeMarche:
    """Serie journaliere de l'indice, base 1.0 au soir du premier jour."""

    debut_ms: int
    jours_fin_ms: np.ndarray   # instant de cloture de chaque jour, croissant
    valeurs: np.ndarray        # valeur de l'indice au soir de ce jour

    def jours_clos_avant(self, ts_ms: int) -> int:
        return int(np.searchsorted(self.jours_fin_ms, ts_ms, side="right"))

    def valeur_a(self, ts_ms: int) -> float:
        n = self.jours_clos_avant(ts_ms)
        if n == 0:
            raise ValueError(f"aucun jour d'indice clos avant {ts_ms} : rien a lire")
        return float(self.valeurs[n - 1])

    def _fenetre(self, ts_ms: int, fenetre_jours: int) -> np.ndarray:
        if fenetre_jours <= 0:
            raise ValueError(f"fenetre_jours doit etre strictement positif, recu {fenetre_jours}")
        n = self.jours_clos_avant(ts_ms)
        if n < fenetre_jours:
            raise ValueError(
                f"fenetre de {fenetre_jours} j demandee, {n} jour(s) clos avant {ts_ms} : "
                "un record ne se mesure pas sur un historique plus court que sa fenetre"
            )
        return self.valeurs[n - fenetre_jours:n]

    def record_bas_a(self, ts_ms: int, fenetre_jours: int) -> bool:
        f = self._fenetre(ts_ms, fenetre_jours)
        return bool(f[-1] <= f.min())

    def record_haut_a(self, ts_ms: int, fenetre_jours: int) -> bool:
        f = self._fenetre(ts_ms, fenetre_jours)
        return bool(f[-1] >= f.max())

    def proximite_du_bas_a(self, ts_ms: int, fenetre_jours: int) -> float:
        """De COMBIEN l'indice cloture au-dessus de son plus-bas de la fenetre :
        `valeur / min(fenetre) - 1`, en fraction.

        C'est la version CONTINUE de `record_bas_a`, qui n'en dit que le cas
        limite : 0.0 exactement au record de bas, 0.03 trois pour cent plus
        haut. Elle existe pour que le declencheur du creux puisse etre un
        percentile du train plutot que l'egalite stricte au minimum — plus de
        jours declencheurs, sans diluer la regle.

        Jamais negatif : la valeur du jour est DANS sa propre fenetre, donc le
        minimum lui est inferieur ou egal. Meme grade d'acces que les records —
        `_fenetre` ne rend que les jours clos avant `ts_ms`, et le bornage vit a
        CET endroit seul.
        """
        f = self._fenetre(ts_ms, fenetre_jours)
        return float(f[-1] / f.min() - 1.0)

    def drawdown_a(self, ts_ms: int, fenetre_jours: int) -> float:
        """La baisse depuis le plus-haut de la fenetre : `1 - valeur / max(fenetre)`.

        Le miroir de `proximite_du_bas_a`, et la version continue de
        `record_haut_a` : 0.0 exactement au record de haut, 0.20 vingt pour cent
        sous lui. Jamais negatif, pour la meme raison, et borne par la meme porte.
        """
        f = self._fenetre(ts_ms, fenetre_jours)
        return float(1.0 - f[-1] / f.max())


def construire_indice(
    marche: MarcheAligne, paires: list[str], debut_ms: int, fin_ms: int
) -> IndiceDeMarche:
    """Moyenne equiponderee des rendements journaliers des paires cotees.

    Une paire sans cotation vivante un jour donne est ABSENTE de la moyenne de
    ce jour (l'indice des survivants-du-jour — c'est une entree de signal, pas
    un benchmark) ; son retour est mesure contre sa DERNIERE cotation vivante.
    Un jour ou AUCUNE paire ne cote leve : un indice sans constituant n'existe
    pas, et le taire fabriquerait un plateau silencieux.
    """
    if not paires:
        raise ValueError("aucune paire : un indice sans constituant n'existe pas")
    n_jours = (fin_ms - debut_ms) // JOUR_MS
    if n_jours < 2:
        raise ValueError(
            f"fenetre de {n_jours} jour(s) : un indice journalier exige au moins 2 jours"
        )
    par_paire = {p: closes_journaliers(marche, p, debut_ms, fin_ms) for p in paires}
    valeurs = [1.0]
    derniers = {p: cj.get(0) for p, cj in par_paire.items()}
    for jour in range(1, n_jours):
        rendements = []
        for p, cj in par_paire.items():
            close = cj.get(jour)
            ancre = derniers[p]
            if close is None or ancre is None:
                if close is not None:
                    derniers[p] = close
                continue
            rendements.append(close / ancre - 1.0)
            derniers[p] = close
        if not rendements:
            raise ValueError(f"aucune paire cotee au jour {jour} : l'indice n'a pas de valeur")
        valeurs.append(valeurs[-1] * (1.0 + sum(rendements) / len(rendements)))
    jours_fin = debut_ms + (np.arange(n_jours, dtype=np.int64) + 1) * JOUR_MS
    return IndiceDeMarche(debut_ms, jours_fin, np.asarray(valeurs, dtype=np.float64))
