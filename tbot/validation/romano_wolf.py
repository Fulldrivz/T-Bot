"""Reality Check de White, version pas-a-pas de Romano-Wolf.

Bonferroni suppose des tests independants. Les variantes partagent les memes
donnees, paires et folds : rho inter-variantes mesure 0,695, soit 1,77 a 4,49
tests effectifs, et un FWER reel de 2,89 % au lieu de 5 %. Romano-Wolf
reechantillonne LES MEMES JOURS pour toutes les variantes simultanement, ce qui
absorbe la correlation sans l'estimer, et teste l'hypothese correcte
max_v E[d_t,v] <= 0.

`longueur_bloc` est obligatoire, sans defaut (correction 1, ronde 1) : le
reechantillonnage par BLOCS MOBILES (pas jour par jour) absorbe aussi
l'autocorrelation temporelle du P&L, pas seulement la correlation croisee entre
variantes. Les memes blocs (memes jours de depart) sont tires pour toutes les
variantes a la fois.
"""

import numpy as np

from tbot.validation.bootstrap import TAILLE_LOT, longueur_bloc_adaptee


def _matrice(d_par_variante: dict[str, dict[int, float]]) -> tuple[list[str], np.ndarray]:
    if not d_par_variante:
        raise ValueError("aucune variante a tester")
    noms = sorted(d_par_variante)
    jours = sorted(d_par_variante[noms[0]])
    for nom in noms:
        if sorted(d_par_variante[nom]) != jours:
            raise ValueError(
                f"la variante {nom!r} ne porte pas les memes jours que {noms[0]!r} : "
                "le reechantillonnage commun est ce qui absorbe la correlation"
            )
    return noms, np.asarray(
        [[d_par_variante[nom][j] for j in jours] for nom in noms], dtype=np.float64
    )


def _stats_bootstrap(
    donnees: np.ndarray, n_tirages: int, graine: int, longueur_bloc: int
) -> np.ndarray:
    """Moyennes bootstrap centrees, BLOCS MOBILES, memes jours pour toutes les variantes."""
    if longueur_bloc < 1:
        raise ValueError(f"longueur_bloc doit valoir au moins 1, recu {longueur_bloc}")
    rng = np.random.default_rng(graine)
    n_var, n_jours = donnees.shape
    if longueur_bloc >= n_jours:
        raise ValueError(
            f"longueur_bloc={longueur_bloc} >= {n_jours} jours : "
            "aucun bloc mobile n'est tirable"
        )
    observees = donnees.mean(axis=1)
    n_blocs = int(np.ceil(n_jours / longueur_bloc))
    n_departs = n_jours - longueur_bloc + 1
    decalages = np.arange(longueur_bloc)
    out = np.empty((n_tirages, n_var), dtype=np.float64)
    fait = 0
    while fait < n_tirages:
        lot = min(TAILLE_LOT, n_tirages - fait)
        departs = rng.integers(0, n_departs, size=(lot, n_blocs))
        indices = (departs[:, :, None] + decalages).reshape(lot, -1)[:, :n_jours]
        out[fait : fait + lot] = donnees[:, indices].mean(axis=2).T - observees
        fait += lot
    return out


def romano_wolf(
    d_par_variante: dict[str, dict[int, float]],
    longueur_bloc: int,
    alpha: float = 0.05,
    n_tirages: int = 20_000,
    graine: int = 0,
) -> dict[str, bool]:
    """Quelles variantes battent le benchmark, FWER controle a alpha."""
    noms, donnees = _matrice(d_par_variante)
    observees = donnees.mean(axis=1)
    # UNE seule longueur pour le tirage JOINT : les variantes partagent les memes jours,
    # et c'est ce partage que Romano-Wolf absorbe sans l'estimer. Adapter par variante
    # ferait tirer des blocs differents pour chacune, donc detruirait le partage. La
    # longueur retenue est la plus exigeante que la dependance mesuree justifie.
    longueur_bloc = max(
        longueur_bloc_adaptee(d_par_variante[nom], longueur_bloc) for nom in noms
    )
    centrees = _stats_bootstrap(donnees, n_tirages, graine, longueur_bloc)

    retenues = {nom: False for nom in noms}
    restants = list(range(len(noms)))
    while restants:
        ordre = sorted(restants, key=lambda i: -observees[i])
        candidat = ordre[0]
        seuil = float(np.quantile(centrees[:, restants].max(axis=1), 1 - alpha))
        if observees[candidat] <= seuil:
            break
        retenues[noms[candidat]] = True
        restants.remove(candidat)
    return retenues


def bonferroni(
    d_par_variante: dict[str, dict[int, float]],
    longueur_bloc: int,
    alpha: float = 0.05,
    n_tirages: int = 20_000,
    graine: int = 0,
) -> dict[str, bool]:
    """Repli conservateur, jamais trompeur. Conserve pour comparaison."""
    from tbot.validation.bootstrap import borne_basse

    noms, _ = _matrice(d_par_variante)
    seuil = alpha / len(noms)
    return {
        nom: borne_basse(d_par_variante[nom], longueur_bloc, seuil, n_tirages, graine) > 0
        for nom in noms
    }
