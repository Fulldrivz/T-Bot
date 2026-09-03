#!/usr/bin/env python3
"""Ce qu'une passe DECLARE avant de mesurer : son jeu de signaux, et son aveu.

Range a part de `mesurer_signaux` comme `gardes_campagne` l'est de
`lancer_campagne`, et pour la meme raison : ici ce qui est GELE AVANT la mesure,
la-bas ce que la mesure decide (agregation, critere, representants, gagnant,
gardes). La separation n'est pas cosmetique — c'est le gel qui fait qu'un « non »
est un resultat plutot qu'un reglage, et il doit se relire sans traverser la
machinerie qui le consomme.
"""

SIGNAUX_PASSE = ("creux_de_marche", "creux_40", "creux_20", "creux_partiel",
                 "profondeur", "sommet_de_marche")
"""LE JEU de la passe n°2, declare AVANT la mesure (spec SP6 §2).

Ce n'est pas `NOMS_SIGNAUX`, qui dit ce qui est ARMABLE : `fade_de_spike` et
`saisonnalite` restent armables par `--signal` mais sortent du JEU — juges a la
passe n°1, ils perdent partout, et les re-mesurer regonflerait le biais de
selection sans apporter d'hypothese nouvelle. Les six retenus sont tous de niveau
indice : c'est la famille contrarienne, elargie.

`sommet_de_marche` y est TOUJOURS. C'est le controle miroir : s'il gagne, la
famille est morte et la mesure l'aura dit. Un jeu sans lui ferait de « creux
gagne » une affirmation sans refutateur, et la garde d'exhaustivite de la passe
le verifie a chaque execution.
"""

PREAMBULE_SELECTION = (
    "{n} cellules mesurees : l'edge du gagnant est optimiste par selection — "
    "la campagne (alpha, Romano-Wolf) reste l'arbitre.")
"""Le §4 de la spec, dit en face sur le livrable lui-meme."""


def preambule_de_selection(n_cellules: int) -> str:
    """L'aveu de biais de selection, avec le compte REEL des cellules.

    Le nombre est CALCULE (signaux du jeu x variantes de la grille), jamais
    recopie : un compte fige mentirait des que la grille ou le jeu change, et
    c'est precisement l'ampleur du biais qu'il sert a dire. `rapport_signaux`
    recoit ce texte et l'imprime ; il ne le decide pas.

    Zero cellule LEVE : une passe qui n'a rien mesure n'a pas de biais a avouer,
    et imprimer « 0 cellules mesurees » sous un tableau vide se lirait comme une
    mesure sans selection.
    """
    if n_cellules <= 0:
        raise ValueError(f"{n_cellules} cellule(s) : une passe qui ne mesure rien "
                         "n'a pas de biais de selection a avouer")
    return PREAMBULE_SELECTION.format(n=n_cellules)


__all__ = ["PREAMBULE_SELECTION", "SIGNAUX_PASSE", "preambule_de_selection"]
