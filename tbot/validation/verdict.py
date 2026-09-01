"""Comment se rend un verdict, et ce qu'il faut pour qu'il puisse trancher.

Deux questions distinctes de l'orchestration, et posees AVANT elle :
  - sur quelle base normaliser un resultat (spec S6.3 : le notionnel deploye,
    pas le capital de depart) ;
  - quel ecart la campagne est seulement capable de detecter, une fois le
    budget de multiplicite paye sur alpha.
"""

import math
from dataclasses import dataclass
from statistics import NormalDist

from tbot.core.ledger import Ledger

PUISSANCE_DEFAUT = 0.80
"""Puissance visee pour l'effet minimal detectable (S7.3)."""


@dataclass(frozen=True, slots=True)
class ResultatFold:
    """Le verdict d'un couple (fold, variante), sous ses DEUX normalisations."""

    rendement: float
    """PnL net rapporte au capital de depart du fold."""

    rendement_sur_notionnel: float
    """PnL net rapporte au notionnel deploye (spec S6.3)."""


def rendement_sur_notionnel(ledger: Ledger) -> float:
    """PnL net / somme des notionnels d'entree. Le verdict du S6.3.

    Une strategie qui deploie 25 % du capital et un buy-and-hold qui en deploie
    100 % ne sont comparables que sur cette base. Le legacy annoncait
    « +1,16 % du capital » pour +3,28 USDT sur 15 943,88 de notionnel deploye,
    soit +0,0206 % — un facteur 56 sur le chiffre qui autorise l'engagement.
    """
    pnl = ledger.closed_pnl()
    notionnel = ledger.notional_deploye()
    if notionnel <= 0.0:
        if pnl != 0.0:
            raise ValueError(
                f"PnL de {pnl} pour un notionnel deploye de {notionnel} — un resultat "
                "sans capital engage n'est pas normalisable, et le rendre nul le ferait "
                "passer pour une absence de resultat"
            )
        return 0.0
    return pnl / notionnel


def effet_minimal_detectable(
    sigma: float, n: int, alpha: float, puissance: float = PUISSANCE_DEFAUT
) -> float:
    """Ecart de moyenne detectable a `alpha` bilateral et `puissance` donnee.

    Sert a savoir AVANT de lancer si la campagne peut trancher : sous le budget
    de multiplicite du registre alpha tombe a 0,00625, et l'effet detectable
    croit d'autant. Il decroit en 1/sqrt(n) — la seule facon d'abaisser la
    barre sans relacher le seuil.
    """
    if sigma <= 0:
        raise ValueError(f"sigma doit etre strictement positif, recu {sigma}")
    if n <= 0:
        raise ValueError(f"n doit etre strictement positif, recu {n}")
    if not 0.0 < alpha < 1.0:
        raise ValueError(f"alpha doit etre dans ]0,1[, recu {alpha}")
    if not 0.0 < puissance < 1.0:
        raise ValueError(f"puissance doit etre dans ]0,1[, recu {puissance}")
    loi = NormalDist()
    return (loi.inv_cdf(1.0 - alpha / 2.0) + loi.inv_cdf(puissance)) * sigma / math.sqrt(n)
