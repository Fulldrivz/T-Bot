"""Les seuils des signaux : des percentiles mesures sur le train du fold.

Aucun seuil n'est un nombre choisi. Le percentile est la seule liberte, il est
fixe par la spec (p01 pour le spike, top-3 pour les heures), et il se recalcule
a CHAQUE fold sur son train — le geste de l'univers reconstruit. Une fenetre
trop pauvre pour etre mesuree LEVE : un seuil par defaut serait un mensonge.
"""

import numpy as np

from tbot.data.colonnes import PaireColonnes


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
