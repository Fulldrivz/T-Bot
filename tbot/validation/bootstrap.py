"""Block bootstrap sur l'excedent journalier.

Un bloc est UN JOUR CALENDAIRE, toutes paires ouvertes ce jour-la, tire comme
une unite indivisible. La correlation croisee journaliere mesuree entre paires
est de 0,526 — et non le 0,189 de l'audit, qui etait un rho 1 minute. Si un bloc
valait un couple (paire, jour), le nombre effectif de series serait 1,87 sur 60
et l'intervalle serait 5,7x trop etroit, sur le chiffre exact qui autorise
l'engagement d'argent reel.
"""

import numpy as np

TAILLE_LOT = 2000
"""Tirages traites par lot, pour borner la memoire : 20 000 x 600 jours en une
seule matrice ferait 96 Mo, et rien n'y oblige."""


def _echantillon(d_par_jour: dict[int, float]) -> np.ndarray:
    if not d_par_jour:
        raise ValueError("serie vide : aucun jour a reechantillonner")
    return np.asarray([d_par_jour[j] for j in sorted(d_par_jour)], dtype=np.float64)


def _moyennes_bootstrap(
    valeurs: np.ndarray, n_tirages: int, graine: int
) -> np.ndarray:
    rng = np.random.default_rng(graine)
    n = valeurs.size
    moyennes = np.empty(n_tirages, dtype=np.float64)
    fait = 0
    while fait < n_tirages:
        lot = min(TAILLE_LOT, n_tirages - fait)
        indices = rng.integers(0, n, size=(lot, n))
        moyennes[fait : fait + lot] = valeurs[indices].mean(axis=1)
        fait += lot
    return moyennes


def intervalle(
    d_par_jour: dict[int, float],
    alpha: float = 0.05,
    n_tirages: int = 20_000,
    graine: int = 0,
) -> tuple[float, float]:
    """Intervalle de confiance bilateral a (1 - alpha) de la moyenne journaliere."""
    if not 0 < alpha < 1:
        raise ValueError(f"alpha doit etre dans ]0,1[, recu {alpha}")
    moyennes = _moyennes_bootstrap(_echantillon(d_par_jour), n_tirages, graine)
    return (
        float(np.quantile(moyennes, alpha / 2)),
        float(np.quantile(moyennes, 1 - alpha / 2)),
    )


def borne_basse(
    d_par_jour: dict[int, float],
    alpha: float = 0.05,
    n_tirages: int = 20_000,
    graine: int = 0,
) -> float:
    """Borne basse UNILATERALE au niveau alpha. C'est elle qui ouvre la porte."""
    if not 0 < alpha < 1:
        raise ValueError(f"alpha doit etre dans ]0,1[, recu {alpha}")
    moyennes = _moyennes_bootstrap(_echantillon(d_par_jour), n_tirages, graine)
    return float(np.quantile(moyennes, alpha))


def couverture_empirique(
    moyenne_vraie: float,
    ecart_type: float,
    n_jours: int,
    n_repetitions: int,
    n_tirages: int = 2000,
    alpha: float = 0.05,
    graine: int = 0,
) -> float:
    """Part des intervalles qui contiennent la moyenne vraie.

    Test bloquant de la spec S7.3 : un intervalle qui n'atteint pas sa
    couverture nominale ment sur exactement le chiffre qui autorise l'argent reel.
    """
    rng = np.random.default_rng(graine)
    couverts = 0
    for r in range(n_repetitions):
        serie = rng.normal(moyenne_vraie, ecart_type, n_jours)
        bas, haut = intervalle(
            dict(enumerate(serie.tolist())), alpha=alpha, n_tirages=n_tirages, graine=r
        )
        couverts += int(bas <= moyenne_vraie <= haut)
    return couverts / n_repetitions
