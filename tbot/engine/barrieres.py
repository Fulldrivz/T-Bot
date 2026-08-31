"""Barrieres de sortie, evaluees par le moteur et jamais par la strategie.

Le systeme precedent laissait chaque module decider de ses sorties : 7 modules
d'exit concurrents, et un regret de sortie median de 0,0143 % — sous le plancher
de cout. Ici la regle est unique, declaree a l'ouverture, et le moteur l'applique.
"""

from dataclasses import dataclass

from tbot.core.types import Candle

SORTIE_TP = "take_profit"
SORTIE_SL = "stop_loss"

TP_MINIMUM_PCT = 2.0
"""Spec parente S7.6 : sous 2 %, le winrate d'equilibre passe de 56,8 % a
63,5 % puis 77 %, ce qu'aucun modele ne tient."""


@dataclass(frozen=True, slots=True)
class Barrieres:
    """Take-profit et stop-loss, en pourcentage du prix d'entree."""

    tp_pct: float
    sl_pct: float

    def __post_init__(self) -> None:
        if self.tp_pct < TP_MINIMUM_PCT:
            raise ValueError(
                f"tp_pct={self.tp_pct} sous le minimum de {TP_MINIMUM_PCT} % "
                "(spec S7.6 : winrate d'equilibre indefendable en dessous)"
            )
        if self.sl_pct <= 0:
            raise ValueError(f"sl_pct doit etre strictement positif, recu {self.sl_pct}")

    def prix(self, entry_px: float) -> tuple[float, float]:
        """Prix absolus (take_profit, stop_loss) pour une entree donnee."""
        if entry_px <= 0:
            raise ValueError(f"entry_px doit etre strictement positif, recu {entry_px}")
        return entry_px * (1 + self.tp_pct / 100.0), entry_px * (1 - self.sl_pct / 100.0)


def evaluer(barrieres: Barrieres, entry_px: float, bougie: Candle) -> tuple[str, float] | None:
    """Une barriere a-t-elle ete touchee dans cette bougie ?

    Evaluation INTRABARRE sur (low, high) : une bougie dont le close revient
    entre les deux barrieres a pu les traverser. Le fill se fait AU PRIX DE LA
    BARRIERE, pas au close.

    Convention gelee : si les deux barrieres sont dans la meme bougie, le stop
    l'emporte. On ne sait pas dans quel ordre le prix les a touchees, et retenir
    la plus favorable serait s'offrir un resultat.

    Le fill n'est JAMAIS meilleur que ce que la bougie permet. Un gap qui ouvre
    sous le stop (open < sl) ne peut pas remplir a sl : ce prix n'a jamais ete
    cote. Cote stop, le fill est donc min(sl, bougie.open) — jamais plus haut
    que l'ouverture. Cote take-profit, la meme logique voudrait un plafond a
    l'ouverture pour un gap au-dessus du TP, mais s'attribuer ce meilleur prix
    serait le biais optimiste symetrique : le TP reste fixe a sa barriere.
    """
    tp, sl = barrieres.prix(entry_px)
    if bougie.low <= sl:
        # Un gap qui OUVRE sous le stop remplit a l'ouverture, pas a la barriere :
        # 99 n'a jamais ete cote dans une bougie dont la plage est 89-91. Mesure de
        # l'ecart avant correction : 8 a 10 % du prix d'entree, toujours en faveur
        # du bot. Le fill n'est jamais meilleur que ce que la bougie permet.
        return SORTIE_SL, min(sl, bougie.open)
    if bougie.high >= tp:
        return SORTIE_TP, tp
    return None
