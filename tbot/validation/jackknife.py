"""Jackknife de bloc : le resultat tient-il sans ses meilleurs jours ?

Remplace le test de concentration a 25 %, mesure comme inerte la ou il devrait
mordre (la part attendue du meilleur trade a n=80 est de 5,3 a 15,0 %, le seuil
ne mord que sous n≈10) et destructeur ailleurs (57 a 73 % des strategies
reellement rentables rejetees a n=80).

`longueur_bloc` est obligatoire, sans defaut (correction 1, ronde 1) : elle est
propagee telle quelle aux trois appels de `borne_basse`, pour que le retrait du
meilleur bloc ou de la queue reste coherent avec la meme structure de
dependance temporelle que la mesure complete.
"""

import math
from dataclasses import dataclass

from tbot.validation.bootstrap import borne_basse


@dataclass(frozen=True, slots=True)
class Robustesse:
    """Trois bornes basses. `tient` exige que les trois restent positives."""

    complet: float
    sans_meilleur: float
    sans_queue: float
    tient: bool


def jackknife_de_bloc(
    d_par_jour: dict[int, float],
    longueur_bloc: int,
    alpha: float = 0.05,
    part_queue: float = 0.05,
    n_tirages: int = 20_000,
    graine: int = 0,
) -> Robustesse:
    """Borne basse sur l'echantillon complet, sans le meilleur bloc, sans la queue.

    Un edge reel est porte par la masse des jours, pas par quelques-uns. Retirer
    les meilleurs blocs et exiger que la borne reste positive teste exactement ca.
    """
    n_queue = math.ceil(part_queue * len(d_par_jour))
    if len(d_par_jour) <= n_queue + 1:
        raise ValueError(
            f"serie trop courte : {len(d_par_jour)} blocs pour en retirer {n_queue}"
        )
    tries = sorted(d_par_jour.items(), key=lambda kv: kv[1])
    complet = borne_basse(d_par_jour, longueur_bloc, alpha, n_tirages, graine)
    sans_meilleur = borne_basse(dict(tries[:-1]), longueur_bloc, alpha, n_tirages, graine)
    sans_queue = borne_basse(dict(tries[:-n_queue]), longueur_bloc, alpha, n_tirages, graine)
    return Robustesse(
        complet=complet,
        sans_meilleur=sans_meilleur,
        sans_queue=sans_queue,
        tient=complet > 0 and sans_meilleur > 0 and sans_queue > 0,
    )
