# Pré-inscription de la campagne 2 — extension arrière

## Motif et engagement

La campagne 1 a rendu 0/6. Nous avons décidé de continuer avec le même signal et la même grille, en étendant la fenêtre de données **vers le passé** avec les archives Binance publiques, plutôt que d'attendre le futur. Cette extension est décidée **après** un verdict, et l'histoire des marchés 2017-2024 est publique — aucun protocole n'efface ce que tout le monde sait.

Ce que notre protocole garantit :

- **L'impureté résiduelle, écrite noir sur blanc** : cette extension est décidée APRÈS un 0/6, et l'histoire des marchés 2017-2024 est publique — aucun protocole n'efface ce que tout le monde sait. Ce que le protocole garantit : zéro regard mécanique (aucune mesure, aucune passe, aucune visualisation sur les données nouvelles avant le tir), une borne mécanique, un tir unique. C'est le maximum d'honnêteté disponible sur du rétrospectif.
- zéro mesure, zéro passe, zéro visualisation sur les données nouvelles avant le tir.
- UN SEUL tir ; aucune sélection a posteriori.
- Le registre n'est pas touché par cette pré-inscription — le cran (0,003125) se paie au tir, pas à l'intention.

## Grille, signal et coût

- Grille v2, identique à la campagne 1 : hash `bb85fe3790ef720d`
- Signal : `creux_40` (achat de creux, même paramétrage)
- Coût de passage : fee 7,5

## La borne arrière : règle mécanique

Téléchargement mois par mois, **à reculons depuis 2024-09** (le bord actuel du magasin). À chaque mois M on compte les paires **mesurables** :

```
mesurable(paire, M) ⟺ l'archive du mois existe ET les heures de bougies vivantes
du mois ≥ (MIN_HEURES / MIN_JOURS) × jours(M)
```

(« vivante » = volume > 0, la définition du moteur : une bougie à volume nul est une bougie ABSENTE partout dans le système ; le comptage de la borne dit la même chose.)

La même densité de plancher que SP1 (8000 h / 540 j ≈ 14,8 h/jour), au prorata du mois ; un comptage de bougies, jamais une performance.

**Règle d'arrêt** : Le premier mois où le compte passe sous 60, ou bien où une ancre (BTC/ETH) n'est pas mesurable, arrête la marche. Le téléchargement EST le calcul de la borne : la règle s'arrête, personne ne choisit.

**Formule de `debut_ms`** : `debut_ms` de la campagne 2 = le premier milliseconde UTC du mois SUIVANT le mois d'arrêt. La borne obtenue est consignée ; ce calcul est mécanique, nul choix humain ne l'intervient.

## Fenêtre de données

De la borne mécanique au plus récent disponible au moment du tir — c'est-à-dire le rafraîchissement avant tir via le flux SP1 existant.

## La borne obtenue (factuel, ajouté après la marche)

_À compléter par le contrôleur à l'issue de T6 — ajout strictement factuel, l'historique git fait foi de l'antériorité de la règle._
