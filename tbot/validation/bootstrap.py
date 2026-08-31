"""Block bootstrap sur l'excedent journalier.

Un bloc est UN JOUR CALENDAIRE, toutes paires ouvertes ce jour-la, tire comme
une unite indivisible. La correlation croisee journaliere mesuree entre paires
est de 0,526 — et non le 0,189 de l'audit, qui etait un rho 1 minute. Si un bloc
valait un couple (paire, jour), le nombre effectif de series serait 1,87 sur 60
et l'intervalle serait 5,7x trop etroit, sur le chiffre exact qui autorise
l'engagement d'argent reel.

CORRECTION 1 (ronde 1) : la spec S7.3 exige longueur de bloc = max(1 jour,
horizon + embargo), pour absorber l'AUTOCORRELATION TEMPORELLE du P&L, pas
seulement la correlation croisee entre paires. Un bootstrap qui tire des jours
un par un (longueur_bloc=1 partout) mesure une couverture de 33,0 % a phi=0,90
et 17,7 % a phi=0,97 au lieu des 95 % annonces — et l'intervalle RETRECIT quand
la dependance augmente, donc ment sans avertir. `longueur_bloc` est desormais
un parametre OBLIGATOIRE, sans defaut : un defaut a 1 reintroduirait le defaut
en silence sur le chemin qu'emprunte le pilote de campagne.
"""

import numpy as np

TAILLE_LOT = 2000
"""Tirages traites par lot, pour borner la memoire : 20 000 x 600 jours en une
seule matrice ferait 96 Mo, et rien n'y oblige."""


def _echantillon(d_par_jour: dict[int, float]) -> np.ndarray:
    if not d_par_jour:
        raise ValueError("serie vide : aucun jour a reechantillonner")
    if len(d_par_jour) < 2:
        raise ValueError(
            f"serie trop courte : {len(d_par_jour)} jour(s), au moins 2 sont "
            "necessaires - une observation unique donne un intervalle degenere "
            "qui franchirait trivialement une porte de decision"
        )
    return np.asarray([d_par_jour[j] for j in sorted(d_par_jour)], dtype=np.float64)


def _moyennes_bootstrap(
    valeurs: np.ndarray, n_tirages: int, graine: int, longueur_bloc: int
) -> np.ndarray:
    """Bootstrap par BLOCS MOBILES : on tire des tranches contigues, pas des jours isoles.

    Un bloc de longueur 1 detruit la structure serielle. Mesure avant correction :
    couverture 33,0 % a phi=0,90 et 17,7 % a phi=0,97, et l'intervalle RETRECIT
    au lieu de s'elargir — il ment sans avertir, sur le chiffre qui autorise
    l'engagement d'argent reel.
    """
    if longueur_bloc < 1:
        raise ValueError(f"longueur_bloc doit valoir au moins 1, recu {longueur_bloc}")
    rng = np.random.default_rng(graine)
    n = valeurs.size
    if longueur_bloc >= n:
        raise ValueError(
            f"longueur_bloc={longueur_bloc} >= {n} observations : "
            "aucun bloc mobile n'est tirable"
        )
    n_blocs = int(np.ceil(n / longueur_bloc))
    n_departs = n - longueur_bloc + 1
    decalages = np.arange(longueur_bloc)
    moyennes = np.empty(n_tirages, dtype=np.float64)
    fait = 0
    while fait < n_tirages:
        lot = min(TAILLE_LOT, n_tirages - fait)
        departs = rng.integers(0, n_departs, size=(lot, n_blocs))
        indices = (departs[:, :, None] + decalages).reshape(lot, -1)[:, :n]
        moyennes[fait : fait + lot] = valeurs[indices].mean(axis=1)
        fait += lot
    return moyennes


def intervalle(
    d_par_jour: dict[int, float],
    longueur_bloc: int,
    alpha: float = 0.05,
    n_tirages: int = 20_000,
    graine: int = 0,
) -> tuple[float, float]:
    """Intervalle de confiance bilateral a (1 - alpha) de la moyenne journaliere.

    longueur_bloc est obligatoire : c'est elle qui absorbe l'autocorrelation
    temporelle. Spec S7.3 : longueur = max(1 jour, horizon + embargo).
    """
    if not 0 < alpha < 1:
        raise ValueError(f"alpha doit etre dans ]0,1[, recu {alpha}")
    moyennes = _moyennes_bootstrap(_echantillon(d_par_jour), n_tirages, graine, longueur_bloc)
    return (
        float(np.quantile(moyennes, alpha / 2)),
        float(np.quantile(moyennes, 1 - alpha / 2)),
    )


def borne_basse(
    d_par_jour: dict[int, float],
    longueur_bloc: int,
    alpha: float = 0.05,
    n_tirages: int = 20_000,
    graine: int = 0,
) -> float:
    """Borne basse UNILATERALE au niveau alpha. C'est elle qui ouvre la porte."""
    if not 0 < alpha < 1:
        raise ValueError(f"alpha doit etre dans ]0,1[, recu {alpha}")
    moyennes = _moyennes_bootstrap(_echantillon(d_par_jour), n_tirages, graine, longueur_bloc)
    return float(np.quantile(moyennes, alpha))


def _serie_ar1(
    rng: np.random.Generator, moyenne_vraie: float, ecart_type: float, n_jours: int, phi: float
) -> np.ndarray:
    """Serie AR(1) de variance stationnaire ecart_type**2. phi=0 -> i.i.d. exact."""
    if not -1 < phi < 1:
        raise ValueError(f"phi doit etre dans ]-1,1[, recu {phi}")
    if phi == 0.0:
        return rng.normal(moyenne_vraie, ecart_type, n_jours)
    sigma_eps = ecart_type * np.sqrt(1 - phi**2)
    eps = rng.normal(0.0, sigma_eps, n_jours)
    serie = np.empty(n_jours, dtype=np.float64)
    serie[0] = rng.normal(moyenne_vraie, ecart_type)
    for t in range(1, n_jours):
        serie[t] = moyenne_vraie + phi * (serie[t - 1] - moyenne_vraie) + eps[t]
    return serie


def couverture_empirique(
    moyenne_vraie: float,
    ecart_type: float,
    n_jours: int,
    n_repetitions: int,
    longueur_bloc: int,
    n_tirages: int = 2000,
    alpha: float = 0.05,
    phi: float = 0.0,
    graine: int = 0,
) -> float:
    """Part des intervalles qui contiennent la moyenne vraie.

    Test bloquant de la spec S7.3 : un intervalle qui n'atteint pas sa
    couverture nominale ment sur exactement le chiffre qui autorise l'argent reel.
    phi != 0 genere une serie AR(1) : mesure si longueur_bloc absorbe la
    dependance temporelle plutot que la correlation croisee seule.
    """
    rng = np.random.default_rng(graine)
    couverts = 0
    for r in range(n_repetitions):
        serie = _serie_ar1(rng, moyenne_vraie, ecart_type, n_jours, phi)
        bas, haut = intervalle(
            dict(enumerate(serie.tolist())),
            longueur_bloc=longueur_bloc,
            alpha=alpha,
            n_tirages=n_tirages,
            graine=r,
        )
        couverts += int(bas <= moyenne_vraie <= haut)
    return couverts / n_repetitions
