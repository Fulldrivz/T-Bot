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

import math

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


RACINE_DE_SIX = 6.0 ** 0.5
"""Constante de la regle de Politis-White pour le bootstrap par blocs mobiles."""

PLAFOND_BLOC_PART = 4
"""Un bloc ne depasse jamais n / PLAFOND_BLOC_PART : au-dela ce ne sont plus des blocs
mobiles mais un tirage de deux ou trois morceaux, et l'intervalle degenere. Ce plafond
n'est PAS un garde-fou de puissance — c'est `exiger_puissance` (plancher n_eff = 30) qui
refuse les series trop dependantes, et il reste."""


def longueur_bloc_selon_rho(d_par_jour: dict[int, float]) -> int:
    """Longueur de bloc que la DEPENDANCE MESUREE de la serie justifie (Politis-White).

        L = ceil( (sqrt(6) * rho / (1 - rho^2))^(2/3) * n^(1/3) )

    rho est l'autocorrelation de rang 1 MESUREE sur la serie, jamais un parametre
    suppose : au moment du calcul, le phi vrai n'est pas observable. Une autocorrelation
    nulle ou negative rend 1 — on ne s'accorde jamais plus de structure que la serie n'en
    montre, et le cas independant reste exactement celui que la spec decrit.

    MESURE QUI A FIXE CETTE REGLE (script scratchpad, AR(1) de moyenne 0,5 et ecart-type
    1,0, n = 420 jours — les 14 folds x 30 jours du harnais —, 200 repetitions, 1500
    tirages, CINQ graines : 11, 5, 3, 2026, 20260901). Couverture MINIMALE / MOYENNE sur
    les cinq graines, longueur mediane entre parentheses, zeros initiaux omis :

        regle              phi=0,0           phi=0,3           phi=0,5           phi=0,7
        L=1 (spec seule)     —  / 0,950 (1)   —  / 0,830 (1)   —  / 0,737 (1)   —  / 0,567 (1)
        2 x vif            ,925 / ,941 (3)  ,910 / ,928 (4)  ,895 / ,919 (6)  ,870 / ,905 (12)
        3 x vif            ,935 / ,941 (4)  ,920 / ,939 (6)  ,890 / ,924 (9)  ,880 / ,909 (17)
        4 x vif            ,930 / ,939 (5)  ,910 / ,933 (8)  ,890 / ,926 (12) ,865 / ,908 (23)
        6 x vif            ,935 / ,939 (7)  ,920 / ,936 (12) ,885 / ,924 (18) ,885 / ,907 (34)
        Politis-White <--  ,935 / ,947 (1)  ,920 / ,938 (7)  ,905 / ,926 (11) ,880 / ,910 (17)
        Politis-White x2   ,935 / ,945 (1)  ,915 / ,935 (14) ,875 / ,920 (21) ,870 / ,907 (33)

    Deux lectures, et elles decident :
      - Politis-White est la seule regle mesuree qui ne touche PAS au cas independant
        (L = 1 a phi = 0, couverture 0,947, dans la bande 95 % +/- 2 points de la spec)
        tout en donnant le meilleur minimum a phi = 0,5. Les regles en « k x vif »
        allongent les blocs des phi = 0 et y perdent 0,6 point pour rien.
      - La couverture SATURE vers 0,92-0,93 a phi = 0,5 quelle que soit la regle : de
        2 x vif a Politis-White x2, les blocs vont de 6 a 21 et la couverture ne bouge
        pas. Ce plafond est dans les DONNEES, pas dans l'algorithme — a phi = 0,5 le
        facteur d'inflation de variance vaut 3, donc 420 jours ne portent que ~140
        observations effectives, et l'intervalle percentile sous-couvre a cette taille.
        Allonger encore les blocs ne l'ameliore pas : ca reduit le nombre de blocs
        distincts a tirer.
    """
    n = len(d_par_jour)
    rho = autocorrelation_rang_1(d_par_jour)
    if rho <= 0.0 or n < 2:
        return 1
    facteur = (RACINE_DE_SIX * rho / max(1e-9, 1.0 - rho**2)) ** (2.0 / 3.0)
    return max(1, math.ceil(facteur * n ** (1.0 / 3.0)))


def longueur_bloc_adaptee(d_par_jour: dict[int, float], longueur_minimale: int) -> int:
    """max(regle de la spec, longueur que le rho MESURE justifie), plafonnee.

    La regle du S7.3 — max(1 jour, horizon + embargo) — vaut 1 jour aux horizons 1 h et
    4 h, c'est-a-dire deux des quatre horizons de la grille : le bootstrap y redevient un
    tirage jour par jour, et la couverture tombe a 0,777 a phi = 0,5 et 0,627 a phi = 0,7
    (mesure ci-dessus) alors que le garde-fou n_eff laisse passer les deux cas. La regle
    de la spec reste un PLANCHER — elle absorbe l'horizon et l'embargo, que le rho de rang
    1 ne voit pas —, la dependance mesuree peut l'elever, jamais l'abaisser.

    ECART A LA SPEC S7.3, assume et documente : la longueur n'est plus une fonction du
    seul horizon, elle depend aussi de la serie. Le sens est conservateur — un bloc plus
    long donne un intervalle plus LARGE, donc une borne basse plus basse, donc une porte
    plus dure a ouvrir.
    """
    n = len(d_par_jour)
    plafond = max(1, n // PLAFOND_BLOC_PART)
    return min(max(longueur_minimale, longueur_bloc_selon_rho(d_par_jour)), plafond)


def _bloc_effectif(
    d_par_jour: dict[int, float], longueur_bloc: int, adapter_au_rho: bool
) -> int:
    """La longueur reellement opposee. `adapter_au_rho=False` n'existe que pour MESURER
    la regle elle-meme : c'est ainsi que le defaut d'origine reste reproductible."""
    return longueur_bloc_adaptee(d_par_jour, longueur_bloc) if adapter_au_rho else longueur_bloc


def intervalle(
    d_par_jour: dict[int, float],
    longueur_bloc: int,
    alpha: float = 0.05,
    n_tirages: int = 20_000,
    graine: int = 0,
    adapter_au_rho: bool = True,
) -> tuple[float, float]:
    """Intervalle de confiance bilateral a (1 - alpha) de la moyenne journaliere.

    longueur_bloc est obligatoire : c'est le PLANCHER du S7.3, max(1 jour, horizon +
    embargo). La longueur reellement opposee est `longueur_bloc_adaptee`, qui l'eleve
    quand la serie montre plus de dependance que l'horizon n'en annonce.
    """
    if not 0 < alpha < 1:
        raise ValueError(f"alpha doit etre dans ]0,1[, recu {alpha}")
    bloc = _bloc_effectif(d_par_jour, longueur_bloc, adapter_au_rho)
    moyennes = _moyennes_bootstrap(_echantillon(d_par_jour), n_tirages, graine, bloc)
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
    adapter_au_rho: bool = True,
) -> float:
    """Borne basse UNILATERALE au niveau alpha. C'est elle qui ouvre la porte.

    `longueur_bloc` est le plancher du S7.3 ; la dependance mesuree peut l'elever."""
    if not 0 < alpha < 1:
        raise ValueError(f"alpha doit etre dans ]0,1[, recu {alpha}")
    bloc = _bloc_effectif(d_par_jour, longueur_bloc, adapter_au_rho)
    moyennes = _moyennes_bootstrap(_echantillon(d_par_jour), n_tirages, graine, bloc)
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

    La longueur de bloc s'adapte a la dependance mesuree de la serie des edges moyens
    journaliers, comme pour toute autre serie du harnais.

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
    moyennes_par_jour = {
        j: (float(sum(edges_par_jour[j])) / len(edges_par_jour[j])) if edges_par_jour[j] else 0.0
        for j in jours
    }
    longueur_bloc = longueur_bloc_adaptee(moyennes_par_jour, longueur_bloc)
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
    adapter_au_rho: bool = True,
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
            adapter_au_rho=adapter_au_rho,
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
