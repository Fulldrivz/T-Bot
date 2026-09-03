"""Les seuils des signaux : des percentiles mesures sur le train du fold.

Aucun seuil n'est un nombre choisi. Le percentile est la seule liberte, il est
fixe par la spec (p01 pour le spike, top-3 pour les heures, p10 pour la
proximite du bas et p75 pour la profondeur), et il se recalcule a CHAQUE fold
sur son train — le geste de l'univers reconstruit. Une fenetre trop pauvre pour
etre mesuree LEVE : un seuil par defaut serait un mensonge.
"""

import numpy as np

from tbot.data.colonnes import PaireColonnes
from tbot.strategie.indice import IndiceDeMarche
from tbot.validation.folds import JOUR_MS


class SeuilNonMesurable(ValueError):
    """La fenetre est trop pauvre pour que le seuil s'y mesure — pas un bug.

    C'est la SEULE cause qui vaut exclusion d'une paire de l'univers d'un fold
    (mesure reelle : `BERA/USDT`, 722 rendements 30 min pour 1000 exiges). Le
    lecteur la reconnaissait jusqu'ici par correspondance de TEXTE sur le message
    leve — un couplage entre deux fichiers qu'une reformulation aurait casse en
    silence. Un type le dit sans ambiguite ; toute autre `ValueError` — colonnes
    desalignees, fenetre inversee — reste un bug et remonte, car un bug relu
    « paire ecartee » disparaitrait dans une note de bas de tableau.

    Sous-classe de `ValueError` : les gardes existantes qui l'attrapent par ce
    type continuent de le faire, et le code de sortie 2 ne change pas.
    """


FENETRE_SPIKE_MINUTES = 30
HEURE_MS = 3_600_000
MINUTE_MS = 60_000


def _closes_vivants(
    colonnes: PaireColonnes, debut_ms: int, fin_ms: int
) -> tuple[np.ndarray, np.ndarray]:
    masque = (colonnes.open_time_ms >= debut_ms) & (colonnes.open_time_ms < fin_ms) \
        & (colonnes.volume > 0.0)
    return colonnes.open_time_ms[masque], colonnes.close[masque]


def _rendements_30_vivants(closes: np.ndarray, vivant: np.ndarray) -> np.ndarray:
    """Rendements a 30 pas sur des fenetres de 31 bougies TOUTES vivantes.

    Compacter d'abord les bougies mortes (les retirer puis glisser sur le
    tableau resultant) ponterait le trou dans le temps et fabriquerait un
    faux rendement a chaque bord de la zone morte. La fenetre glisse donc sur
    le tableau dense (une ligne par minute, S6.2), et une fenetre touchant la
    moindre bougie morte est simplement exclue de l'echantillon.
    """
    largeur = FENETRE_SPIKE_MINUTES + 1
    if len(closes) < largeur:
        return np.empty(0, dtype=np.float64)
    fenetres_vivantes = np.lib.stride_tricks.sliding_window_view(vivant, largeur).all(axis=1)
    r30 = closes[FENETRE_SPIKE_MINUTES:] / closes[:-FENETRE_SPIKE_MINUTES] - 1.0
    return r30[fenetres_vivantes]


def seuil_spike(
    colonnes: PaireColonnes, debut_ms: int, fin_ms: int,
    percentile: float = 1.0, minimum_obs: int = 1000,
) -> float:
    """p01 des rendements sur 30 bougies VIVANTES consecutives (S6.2)."""
    masque = (colonnes.open_time_ms >= debut_ms) & (colonnes.open_time_ms < fin_ms)
    closes = colonnes.close[masque]
    vivant = colonnes.volume[masque] > 0.0
    r30 = _rendements_30_vivants(closes, vivant)
    if len(r30) < minimum_obs:
        raise SeuilNonMesurable(
            f"{len(r30)} rendement(s) 30 min vivant(s) pour {colonnes.pair!r} : "
            f"il en faut au moins {minimum_obs} pour un percentile honnete"
        )
    return float(np.percentile(r30, percentile))


def _rendements_par_heure(
    ts: np.ndarray, closes: np.ndarray, horizon_ms: int, cout_pct: float,
) -> dict[int, list[float]]:
    sorties = np.searchsorted(ts, ts + horizon_ms, side="left")
    par_heure: dict[int, list[float]] = {h: [] for h in range(24)}
    for i, j in enumerate(sorties.tolist()):
        if j >= len(ts):
            continue                       # pas de sortie observable : pas une observation
        heure = int(((int(ts[i]) + MINUTE_MS) // HEURE_MS) % 24)   # heure de la DECISION (close)
        par_heure[heure].append((closes[j] / closes[i] - 1.0) * 100.0 - cout_pct)
    return par_heure


def heures_favorables(
    par_paire: dict[str, PaireColonnes], debut_ms: int, fin_ms: int, horizon_ms: int,
    k: int = 3, cout_pct: float = 0.27, minimum_obs_par_heure: int = 100,
) -> frozenset[int]:
    """Les k heures UTC au meilleur rendement forward NET a l'horizon donne.

    RULING SP4, reserve t.1-2 — SI CE SIGNAL ARME UNE CAMPAGNE : exclure d'abord les
    observations dont le delai reel depasse horizon + 5 min. `_rendements_par_heure`
    place la sortie par `np.searchsorted(ts, ts + horizon_ms)` sur des horodatages
    DEJA filtres vivants : une cible tombant dans un trou de cotation ressort a la
    bougie vivante suivante, si loin soit-elle, et le rendement compte alors pour
    l'horizon annonce sans l'avoir tenu. Le durcissement n'est pas applique ici — la
    passe de departage n'a designe aucun signal — mais il est OBLIGATOIRE avant tout
    armement de campagne sur la saisonnalite. Ce ruling ne vit nulle part ailleurs
    dans le depot : un repertoire de travail nettoye l'effacerait sans trace.
    """
    if not par_paire:
        raise ValueError("aucune paire : des heures favorables ne se mesurent pas dans le vide")
    cumul: dict[int, list[float]] = {h: [] for h in range(24)}
    for colonnes in par_paire.values():
        ts, closes = _closes_vivants(colonnes, debut_ms, fin_ms)
        for h, obs in _rendements_par_heure(ts, closes, horizon_ms, cout_pct).items():
            cumul[h].extend(obs)
    trop_pauvres = [h for h, obs in cumul.items() if len(obs) < minimum_obs_par_heure]
    if trop_pauvres:
        raise ValueError(
            f"heure(s) {sorted(trop_pauvres)} sous-echantillonnee(s) "
            f"(< {minimum_obs_par_heure} obs) : le classement serait du bruit"
        )
    moyennes = {h: sum(obs) / len(obs) for h, obs in cumul.items()}
    return frozenset(sorted(moyennes, key=moyennes.get, reverse=True)[:k])


FENETRE_REFERENCE_JOURS = 20
"""La fenetre de reference des deux signaux a percentile, en jours.

Le seuil et le signal partagent le MEME estimateur (precedent
`seuil_spike`/`FadeDeSpike`) : mesurer la distribution sur une fenetre et
comparer le runtime a une autre ferait du seuil le percentile d'une grandeur
DIFFERENTE de celle qu'il juge. Cette constante est donc LA fenetre des deux
cotes, et c'est la geometrie de la passe qui la borne.

POURQUOI 20 ET NON 60 (la valeur du §2 de la spec SP6) — c'est une contrainte
arithmetique, pas un reglage. La passe estime ses seuils sur `SEUILS_JOURS` = 60
jours de train (geometrie gelee, epinglee), et une fenetre de reference de W
jours mange les W premiers : il ne reste que `60 - W` jours mesurables. A W = 60
il en reste ZERO — mesure sur la passe synthetique : « 0 jour(s) mesurable(s)
entre 0 et 5184000000 ». Le plancher de 30 observations impose donc W <= 30, et
20 est la plus longue fenetre DEJA DECLAREE au §2 (20 / 40 / 60) qui le
respecte, avec 10 observations de marge la ou W = 30 n'en laisserait aucune.

Ce que cela change, dit en face : `creux_partiel` est le voisinage du plus-bas
de 20 jours, pas de 60, et `profondeur` la baisse depuis le plus-haut de 20
jours. La famille reste contrarienne et l'elargissement reste reel (un
percentile ouvre strictement plus de jours qu'un record), mais l'horizon des
deux signaux a percentile est plus court que celui de `creux_de_marche`. La
correction est faite AVANT la premiere execution de la passe n°2 — apres, elle
aurait ete un re-gel de fait (§4).
"""


FENETRE_ESTIMATION_JOURS = 60
"""Les derniers jours du train sur lesquels un seuil d'indice s'estime.

LE SEUIL DEPLOYE DOIT ETRE LE SEUIL MESURE — c'est le ruling « mesurable =
deployable » de SP4-W4, celui qui a ramene le R du record de 90 a 60 des deux
cotes. Sans cette borne, la fenetre d'estimation serait celle du train RECU :
60 jours pour la passe (pseudo-fold) mais 90 pour une campagne, sur deux
distributions differentes. Le signal arme en campagne porterait alors un seuil
que la passe n'a jamais mesure, et la selection ne vaudrait plus rien.

Borne donc l'estimation aux `FENETRE_ESTIMATION_JOURS` DERNIERS jours de
[debut_ms ; fin_ms) : en passe le train fait exactement 60 jours et la borne ne
retire rien ; en campagne il en fait 90 et seuls les 60 derniers comptent. Les
jours anterieurs restent lisibles par la fenetre de REFERENCE de chaque
observation (elle regarde en arriere depuis le jour mesure) — ce qui est borne
ici, c'est l'echantillon, pas le passe qu'une observation consulte.
"""


def _observations_d_indice(
    indice: IndiceDeMarche, debut_ms: int, fin_ms: int, accesseur, minimum_jours: int,
) -> np.ndarray:
    """La distribution journaliere d'un accesseur d'indice sur [debut_ms ; fin_ms).

    Un jour compte SI ET SEULEMENT SI sa fenetre de reference est pleine : les
    premiers jours de la fenetre de mesure n'ont pas 60 jours derriere eux, et
    les mesurer sur une fenetre tronquee melangerait deux grandeurs dans un
    seul percentile. Ils sont donc ecartes du comptage, pas comble.

    L'echantillon est de plus borne aux `FENETRE_ESTIMATION_JOURS` DERNIERS
    jours de la fenetre demandee : le seuil deploye doit etre le seuil mesure,
    et un train de 90 j ne doit pas produire un autre seuil qu'un train de 60 j
    (voir la docstring de la constante).

    D'ou le prix a payer, qui n'est pas negociable : une fenetre de mesure de
    D jours ne rend que `D - FENETRE_REFERENCE_JOURS` observations, et c'est ce
    calcul qui fixe la fenetre de reference elle-meme (voir sa docstring). Sous `minimum_jours`, la
    fonction LEVE — un seuil par defaut serait un mensonge, et un `np.percentile`
    sur un tableau vide rendrait un `nan` qui ne compare jamais vrai, rendant le
    signal silencieusement muet.
    """
    if fin_ms <= debut_ms:
        raise ValueError(f"fenetre de mesure vide : debut_ms={debut_ms} >= fin_ms={fin_ms}")
    # Le seuil deploye doit etre le seuil mesure : l'echantillon est borne aux
    # derniers jours, quelle que soit la longueur du train recu.
    debut_estimation = max(debut_ms, fin_ms - FENETRE_ESTIMATION_JOURS * JOUR_MS)
    observations = []
    for ts in indice.jours_fin_ms.tolist():
        if not debut_estimation <= ts < fin_ms:
            continue
        if indice.jours_clos_avant(int(ts)) < FENETRE_REFERENCE_JOURS:
            continue                # fenetre de reference incomplete : pas une observation
        observations.append(accesseur(int(ts), FENETRE_REFERENCE_JOURS))
    if len(observations) < minimum_jours:
        raise SeuilNonMesurable(
            f"{len(observations)} jour(s) mesurable(s) entre {debut_ms} et {fin_ms} : "
            f"il en faut au moins {minimum_jours} pour un percentile honnete, et la "
            f"fenetre de reference de {FENETRE_REFERENCE_JOURS} j mange autant de jours "
            "au debut de la fenetre de mesure"
        )
    return np.asarray(observations, dtype=np.float64)


def seuil_proximite(
    indice: IndiceDeMarche, debut_ms: int, fin_ms: int,
    percentile: float = 10.0, minimum_jours: int = 30,
) -> float:
    """p10 de `valeur/min(fenetre de reference) - 1` sur les jours clos du train.

    Le declencheur de `creux_partiel` : l'indice cloture a moins de x % au-dessus
    de son plus-bas de `FENETRE_REFERENCE_JOURS` jours, ou x est ce percentile —
    le dixieme des jours du train les plus proches de leur plus-bas. p10 et non
    un nombre choisi : le seuil se recalcule a CHAQUE fold sur SON train, comme
    tous les autres.
    """
    observations = _observations_d_indice(
        indice, debut_ms, fin_ms, indice.proximite_du_bas_a, minimum_jours)
    return float(np.percentile(observations, percentile))


def seuil_profondeur(
    indice: IndiceDeMarche, debut_ms: int, fin_ms: int,
    percentile: float = 75.0, minimum_jours: int = 30,
) -> float:
    """p75 de `1 - valeur/max(fenetre de reference)` sur les jours clos du train.

    Le declencheur de `profondeur` : le drawdown depuis le plus-haut de
    `FENETRE_REFERENCE_JOURS` jours depasse y, ou y est ce percentile — le quart
    des jours du train les plus en solde. Le miroir de `seuil_proximite`, et le
    meme geste : mesure sur le train du fold, jamais un nombre pose a la main.
    """
    observations = _observations_d_indice(
        indice, debut_ms, fin_ms, indice.drawdown_a, minimum_jours)
    return float(np.percentile(observations, percentile))
