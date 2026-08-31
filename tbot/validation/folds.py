"""Decoupage en folds purges, avec embargo par variante et tranche de reserve.

Le systeme precedent melangeait ses echantillons avec random.shuffle() avant un
split 80/20 sur des ticks separes de secondes. Ici, aucun parametre n'est choisi
sur des donnees servant ensuite a l'evaluer, et l'embargo empeche qu'un label
calcule en fin de train chevauche le debut du test.
"""

from dataclasses import dataclass

JOUR_MS = 86_400_000
INTERVALLE_MS = 60_000


@dataclass(frozen=True, slots=True)
class Fold:
    """Une fenetre d'apprentissage et sa fenetre de test, separees par l'embargo."""

    index: int
    train_debut_ms: int
    train_fin_ms: int
    test_debut_ms: int
    test_fin_ms: int


def decouper(
    debut_ms: int,
    fin_ms: int,
    horizon_ms: int,
    train_jours: int = 90,
    test_jours: int = 30,
    glissement_jours: int = 30,
    reserve_jours: int = 180,
) -> list[Fold]:
    """Folds glissants, embargo = horizon + 1 barre, reserve retiree d'emblee.

    La reserve n'est pas une precaution decorative : sans elle, une seconde
    classe d'hypotheses ne pourrait jamais etre evaluee sur des donnees jamais
    vues, et « 0 sur N » deviendrait une invitation a essayer une variante de plus.

    La validation de la reserve est INCONDITIONNELLE : une reserve qui ne
    laisse aucune fenetre utile leve toujours, que sa valeur vienne du defaut
    ou d'un appel explicite. Faire dependre ce garde-fou de la façon dont
    l'appelant a tape l'appel rendrait le chemin implicite — celui qu'emprunte
    le pilote de campagne — silencieux face a une reserve mal dimensionnee :
    une erreur de configuration produisant une fenetre trop courte rendrait
    alors une liste vide indiscernable d'un decoupage normal sans fold.
    """
    if horizon_ms <= 0:
        raise ValueError(f"horizon_ms doit etre strictement positif, recu {horizon_ms}")
    fin_utile = fin_ms - reserve_jours * JOUR_MS
    if fin_utile <= debut_ms:
        raise ValueError(
            f"la reserve de {reserve_jours} j depasse la fenetre disponible "
            f"({(fin_ms - debut_ms) / JOUR_MS:.1f} j)"
        )

    embargo_ms = horizon_ms + INTERVALLE_MS
    train_ms = train_jours * JOUR_MS
    test_ms = test_jours * JOUR_MS
    pas_ms = glissement_jours * JOUR_MS

    folds: list[Fold] = []
    train_debut = debut_ms
    while True:
        train_fin = train_debut + train_ms
        test_debut = train_fin + embargo_ms
        test_fin = test_debut + test_ms
        if test_fin > fin_utile:
            break
        folds.append(Fold(len(folds), train_debut, train_fin, test_debut, test_fin))
        train_debut += pas_ms
    return folds
