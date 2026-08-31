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


RESERVE_JOURS_DEFAUT = 180


def decouper(
    debut_ms: int,
    fin_ms: int,
    horizon_ms: int,
    train_jours: int = 90,
    test_jours: int = 30,
    glissement_jours: int = 30,
    reserve_jours: int | None = None,
) -> list[Fold]:
    """Folds glissants, embargo = horizon + 1 barre, reserve retiree d'emblee.

    La reserve n'est pas une precaution decorative : sans elle, une seconde
    classe d'hypotheses ne pourrait jamais etre evaluee sur des donnees jamais
    vues, et « 0 sur N » deviendrait une invitation a essayer une variante de plus.

    `reserve_jours` omis (None) retient la reserve par defaut de
    `RESERVE_JOURS_DEFAUT` jours SANS jamais lever : une fenetre trop courte
    pour l'exploiter rend alors une liste vide. Une valeur EXPLICITE qui
    depasse la fenetre disponible, elle, est une faute de l'appelant et leve
    — on ne remet jamais en cause son propre defaut, seulement une
    surcharge explicite.
    """
    if horizon_ms <= 0:
        raise ValueError(f"horizon_ms doit etre strictement positif, recu {horizon_ms}")
    reserve_explicite = reserve_jours is not None
    if reserve_jours is None:
        reserve_jours = RESERVE_JOURS_DEFAUT
    fin_utile = fin_ms - reserve_jours * JOUR_MS
    if reserve_explicite and fin_utile <= debut_ms:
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
