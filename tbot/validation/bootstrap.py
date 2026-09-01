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

CORRECTION 1 (ronde 2) : a phi=0,90 le facteur d'inflation de variance
(1+rho)/(1-rho) vaut 19, donc 250 jours ne portent que ~13 observations
effectives — aucune methode ne produit d'intervalle a 95 % fiable sur si peu de
donnees. Le plafond est dans les donnees, pas dans l'algorithme. La reponse
n'est pas de mieux estimer un intervalle que les donnees ne portent pas, c'est
de refuser d'en produire un : voir `taille_effective` et `exiger_puissance`.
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


def _lots_d_indices(n: int, n_tirages: int, graine: int, longueur_bloc: int):
    """Matrices d'indices du bootstrap par BLOCS MOBILES, rendues par lots.

    UNIQUE implementation du tirage : toute statistique reechantillonnee du
    harnais passe par ici, sinon deux schemas de blocs cohabiteraient et le
    « meme bloc partout » du S7.3 ne serait plus verifiable.

    Un bloc de longueur 1 detruit la structure serielle. Mesure avant
    correction : couverture 33,0 % a phi=0,90 et 17,7 % a phi=0,97, et
    l'intervalle RETRECIT au lieu de s'elargir — il ment sans avertir, sur le
    chiffre qui autorise l'engagement d'argent reel.
    """
    if longueur_bloc < 1:
        raise ValueError(f"longueur_bloc doit valoir au moins 1, recu {longueur_bloc}")
    if longueur_bloc >= n:
        raise ValueError(
            f"longueur_bloc={longueur_bloc} >= {n} observations : "
            "aucun bloc mobile n'est tirable"
        )
    rng = np.random.default_rng(graine)
    n_blocs = int(np.ceil(n / longueur_bloc))
    n_departs = n - longueur_bloc + 1
    decalages = np.arange(longueur_bloc)
    fait = 0
    while fait < n_tirages:
        lot = min(TAILLE_LOT, n_tirages - fait)
        departs = rng.integers(0, n_departs, size=(lot, n_blocs))
        yield fait, (departs[:, :, None] + decalages).reshape(lot, -1)[:, :n]
        fait += lot


def _moyennes_bootstrap(
    valeurs: np.ndarray, n_tirages: int, graine: int, longueur_bloc: int
) -> np.ndarray:
    """Moyenne de chaque reechantillon par blocs mobiles."""
    moyennes = np.empty(n_tirages, dtype=np.float64)
    for debut, indices in _lots_d_indices(valeurs.size, n_tirages, graine, longueur_bloc):
        moyennes[debut : debut + indices.shape[0]] = valeurs[indices].mean(axis=1)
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


def borne_basse_par_trade(
    edges_par_jour: dict[int, list[float]],
    longueur_bloc: int,
    alpha: float = 0.05,
    n_tirages: int = 20_000,
    graine: int = 0,
) -> float:
    """Borne basse UNILATERALE de l'edge moyen net PAR TRADE (spec S7.5).

    Le bloc reste le JOUR CALENDAIRE — l'unite indivisible du S7.3 — mais la
    statistique recalculee sur chaque tirage est la moyenne par TRADE : somme
    des edges des jours tires divisee par le NOMBRE de trades tires. Moyenner
    des moyennes journalieres donnerait le meme poids a un jour d'un trade et a
    un jour de vingt, alors que le §7.5 parle d'un edge par trade (n = 80,
    sigma = 1,341 %/trade dans son propre chiffrage).

    Un jour sans trade compte comme un jour a zero trade : il entre dans le
    tirage (c'est un jour de la fenetre) sans peser sur la moyenne. Un tirage
    qui ne ramenerait AUCUN trade n'a pas de moyenne : il est ecarte, et si
    aucun tirage n'en ramene, la fonction leve plutot que de rendre un chiffre.
    """
    if not 0 < alpha < 1:
        raise ValueError(f"alpha doit etre dans ]0,1[, recu {alpha}")
    if not edges_par_jour:
        raise ValueError("aucun jour : la borne basse de l'edge par trade n'existe pas")
    jours = sorted(edges_par_jour)
    sommes = np.array([float(sum(edges_par_jour[j])) for j in jours], dtype=np.float64)
    comptes = np.array([len(edges_par_jour[j]) for j in jours], dtype=np.float64)
    if comptes.sum() <= 0:
        raise ValueError(
            "aucun trade sur la fenetre : un edge par trade ne se calcule pas sur zero "
            "operation, et le rendre nul le ferait passer pour un edge mesure"
        )
    moyennes: list[np.ndarray] = []
    for _, indices in _lots_d_indices(sommes.size, n_tirages, graine, longueur_bloc):
        n_tires = comptes[indices].sum(axis=1)
        utilisables = n_tires > 0
        moyennes.append(sommes[indices].sum(axis=1)[utilisables] / n_tires[utilisables])
    tirees = np.concatenate(moyennes)
    if tirees.size == 0:
        raise ValueError("aucun reechantillon ne ramene un seul trade : borne indefinie")
    return float(np.quantile(tirees, alpha))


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


class PuissanceInsuffisante(Exception):
    """Levee quand la taille effective d'une serie est sous le plancher requis."""


PLANCHER_TAILLE_EFFECTIVE = 30
"""Nombre minimal d'observations INDEPENDANTES pour qu'un intervalle veuille dire
quelque chose. En dessous, on refuse plutot que d'afficher une borne que les
donnees ne portent pas."""


def autocorrelation_rang_1(d_par_jour: dict[int, float]) -> float:
    """Correlation entre la serie et elle-meme decalee d'un jour."""
    valeurs = _echantillon(d_par_jour)
    ecarts = valeurs - valeurs.mean()
    denom = float(np.sum(ecarts**2))
    if denom == 0.0:
        return 0.0
    return float(np.sum(ecarts[1:] * ecarts[:-1]) / denom)


def taille_effective(d_par_jour: dict[int, float]) -> float:
    """Nombre d'observations independantes equivalentes.

    Pour un processus a autocorrelation rho, le facteur d'inflation de variance
    vaut (1 + rho) / (1 - rho) : a rho = 0,90 il vaut 19, donc 250 jours ne
    portent que ~13 observations. Un intervalle calcule sur 13 points ne peut pas
    tenir sa couverture nominale, quelle que soit la methode.

    Une autocorrelation negative ou nulle rend la taille brute : on ne s'accorde
    jamais plus d'information que d'observations reelles.
    """
    n = len(d_par_jour)
    rho = autocorrelation_rang_1(d_par_jour)
    if rho <= 0:
        return float(n)
    facteur_inflation = (1 + rho) / (1 - rho)
    return n / facteur_inflation


def exiger_puissance(
    d_par_jour: dict[int, float], plancher: int = PLANCHER_TAILLE_EFFECTIVE
) -> float:
    """Renvoie la taille effective, ou leve si elle est sous le plancher.

    Fail-closed : produire une borne basse sur une serie trop dependante serait
    exactement le defaut du systeme precedent — un intervalle qui a l'air etroit
    et ne couvre rien. N'est PAS appelee par `intervalle` ni `borne_basse` : ce
    sont des primitives, et certains usages legitimes (le balayage de couverture)
    travaillent volontairement sur des series courtes. C'est au pilote de
    campagne de l'appeler avant de produire un verdict.
    """
    n_eff = taille_effective(d_par_jour)
    if n_eff < plancher:
        raise PuissanceInsuffisante(
            f"{n_eff:.1f} observations effectives sur {len(d_par_jour)} jours "
            f"(autocorrelation {autocorrelation_rang_1(d_par_jour):.3f}) < {plancher} requises : "
            "les donnees ne portent pas d'intervalle de confiance"
        )
    return n_eff
