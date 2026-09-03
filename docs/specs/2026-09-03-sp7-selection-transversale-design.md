# SP7 — La sélection transversale : quelle paire, plutôt que quand

## 1. Pourquoi ce document existe

Deux passes ont épuisé la famille du timing contrarien d'indice : sa frontière
fréquence-edge est monotone et passe sous le coin du critère (journal SP6). La grande
famille jamais testée est la SÉLECTION : classer chaque jour les paires de l'univers
entre elles et n'acheter que les élues. Son atout structurel attaque exactement la
frontière mesurée — un classement existe chaque jour, la fréquence est gratuite, toute
la mesure se concentre sur l'edge. Décision du propriétaire : cette famille, passe n°3,
train-only, zéro α consommé.

## 2. Le jeu de signaux de la passe n°3 — déclaré ici, avant toute mesure

Six signaux, trois fenêtres déclarées × deux directions — **les miroirs sont la moitié
du jeu** :

| Signal | Règle : la paire tire si elle est parmi les… | Fenêtre L |
|---|---|---|
| `faible_5` / `faible_10` / `faible_20` | **B plus faibles** de l'univers en rendement glissant L jours | 5 / 10 / 20 j |
| `fort_5` / `fort_10` / `fort_20` | **B plus fortes** (les contrôles : si la force gagne, le momentum transversal règne) | 5 / 10 / 20 j |

**B = `k_max` (3)** — pas un nombre choisi : la capacité du portefeuille. On élit autant
qu'on peut tenir. Les fenêtres {5, 10, 20} sont déclarées ex-ante, comme les fenêtres
de creux de SP6 (une fenêtre est une structure déclarée ; un seuil est un percentile).

Conséquence d'allocation, voulue : le moteur sert les paires dans l'ordre de volume et
prend les k premières qui tirent — un signal transversal ne tire QUE pour ses B élues,
donc les créneaux de `k_max` vont exactement aux paires classées. Le classement EST
l'allocation, sans modifier le moteur.

## 3. Ce que SP7 ajoute au code (et rien d'autre)

- **`ClassementTransversal`** (`tbot/strategie/classement.py`) : construit PAR FOLD du
  marché du fold — pour chaque jour clos, le rendement glissant L jours de chaque paire
  (dernier close vivant du jour J contre celui du jour J−L ; une paire sans cotation
  vivante à l'une des deux bornes est ABSENTE du classement de ce jour — convention de
  l'indice, exclusion jamais remplissage). Accès borné par horodatage :
  `rangs_a(ts_ms, lookback_jours) -> dict[pair, (rang, effectif)]` et
  `est_parmi(pair, ts_ms, lookback_jours, bornes: int, extremite: str) -> bool`
  (extremite ∈ {"faible", "fort"}) — lecture des seuls jours strictement clos, verrou
  « décisions identiques à série tronquée et entière ». Un jour dont l'effectif classé
  est inférieur à `2 × B` lève à la lecture (un podium de 3 sur 4 classées serait un
  hasard, pas une sélection) ; un jour sans aucun classement possible lève à la
  construction.
- **`SelectionTransversale`** (`tbot/strategie/signaux.py`) : une classe, deux
  directions — `SelectionTransversale(classement, lookback_jours, bornes, extremite,
  nom)` ; pure, gelée, `tire` = `est_parmi(vue.pair, ts, L, B, extremite)`. Les six
  noms du §2 entrent dans `NOMS_SIGNAUX` (qui passe à 14) ; `fabrique_du_fold` les sert
  (B = le `k_max` de la campagne, transmis — jamais une constante locale dupliquée).
- **La passe n°3** : `SIGNAUX_PASSE` devient le jeu des six du §2 — le jeu dans le code
  est celui de la passe COURANTE, chaque passe étant figée par son SHA imprimé dans
  l'artefact (les artefacts antérieurs sont versionnés et conservés). Préambule de
  biais de sélection inchangé (30 cellules). Rien d'autre ne change : géométrie,
  critères (0,5 / 30 / 0,20), coût 0,27 %, étanchéité par fold, bases éphémères,
  livrable versionné (même fenêtre + grille → `_p02` du schéma).

## 4. Les égalités de rang, tranchées d'avance

Deux paires au même rendement glissant : départage par ordre de l'univers du fold
(le volume du train) — déterministe, déjà servi par le harnais, jamais un tirage.
Documenté dans le docstring et testé.

## 5. Ce que SP7 ne fait pas

Pas de nouveau critère, pas de retouche à la grille ni au registre, pas de campagne,
pas de pondération par rang (équi-notionnel via `position_size`, inchangé), pas de
données externes. Les rulings conditionnels antérieurs restent en vigueur.

## 6. Critère de fin de lot

- [ ] `pytest -q` vert ; ruff vert ; `check_limits.py tbot` ET `scripts` à 0.
- [ ] `ClassementTransversal` testé : rendements glissants exacts (recalcul à la main),
      bornage (verrou tronqué/entier), paires muettes exclues jamais remplies, effectif
      < 2B lève, égalités départagées par l'ordre d'univers.
- [ ] Les six signaux servis par `fabrique_du_fold` avec B = k_max transmis (testé) ;
      constantes épinglées (fenêtres {5,10,20}, le jeu des six, B lié à k_max — les
      mutations mordent, y compris « retirer un miroir du jeu »).
- [ ] La passe n°3 a tourné sur les données réelles : livrable versionné, six signaux ×
      5 variantes, verdict selon les critères INCHANGÉS (gagnant ou abstention chiffrée).
- [ ] Grille, registre, artefacts antérieurs (`_p01`, ancien schéma, `data/visuel/`) :
      intacts au hash près.
