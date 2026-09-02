# SP4 — La première stratégie candidate : quatre signaux, un gabarit, une passe

## 1. Pourquoi ce document existe

Le harnais SP3 est livré et mergé (471 tests). La grille est gelée (hash `c184ee9ac8ac792e`,
5 variantes : `1h-tp3-1c1`, `1h-tp5-2c1`, `4h-tp3-1c1`, `4h-tp8-2c1`, `12h-tp8-1c1`) et la
déclaration a consommé un cran : **α = 0,0125 pour la campagne 1, trois verdicts au plus**.
Il n'existe aucune stratégie : le lanceur attend une `strategie_fabrique` injectable, les
SORTIES sont gelées (barrières + horizon de la variante lient la stratégie, contrat vérifié
fail-closed par la campagne), la stratégie ne décide que les ENTRÉES, long-only spot, sur
l'univers top-60 par volume du train, servi dans cet ordre.

SP4 livre : quatre signaux d'entrée falsifiables, la passe de mesure qui les départage sur
le TRAIN seul, le gabarit qui enveloppe le gagnant, et le critère — gelé ici, avant toute
mesure — qui décide si la campagne 1 se lance ou si l'on s'abstient.

## 2. Les décisions du propriétaire

- **Mesurer d'abord, sur le train** (« Mesurer d'abord, sur le TRAIN ») : la famille de
  signal de la campagne 1 est choisie par la mesure, pas par préférence.
- **La matière première** : les conseils d'un trader de 20 ans d'expérience (indices
  CAC40/DAX). Le laboratoire ne les croit ni ne les rejette : il les classe en hypothèses
  mesurables sur crypto spot ou en hors-marché (VIX, calendrier économique, carnet
  d'ordres, rollover : données absentes, non testables, hors campagne).
- **La correction du propriétaire, structurante** : la règle des records (« record de
  bas → acheter, record de haut → vendre ») ne vaut, chez ce trader, QUE pour l'indice —
  sa justification est la reconstitution (« un indice est fait pour monter : si une
  société se casse la gueule, il la change »). Une paire crypto isolée n'a pas ce
  mécanisme (B&H d'univers mesuré : −70 à −78 %). La règle se teste donc au seul objet
  de notre marché qui EST un indice reconstitué : **l'univers top-60 lui-même**,
  recomposé à chaque fold. Jamais au niveau de la paire.

## 3. L'interface `Signal`

Une fonction **pure et déterministe** : étant donné le passé, entrer ou non. Pas d'état
propre entre folds, pas de hasard, pas d'écriture, pas de réseau.

- **Signaux de paire** : entrée = les colonnes de la paire tronquées au pas courant
  (la `PaireColonnes` que le moteur donne déjà à `decider`), lookback plafonné à
  **7 jours de minutes** (10 080 barres) — borne de mémoire, et garantie que toute
  fenêtre de train l'alimente.
- **Signaux d'indice** : entrée = un objet `IndiceDeMarche` construit PAR FOLD — la série
  JOURNALIÈRE de l'indice équipondéré de l'univers du fold, calculée de nos propres
  bougies (close par jour, moyenne équipondérée des rendements, base 1,0 au début du
  fold). Son accès est borné par horodatage : `valeur_a(ts)` et `record_bas_a(ts)` /
  `record_haut_a(ts)` ne lisent que les jours strictement clos avant `ts`. Garantie du
  même grade que `vue_a` (précédent BoundedView) : l'accès accidentel au futur est
  impossible, le contournement délibéré reste un mensonge au harnais, pas un accident —
  et un test le prouve en comparant les décisions à série tronquée et à série entière.
- **Aucun seuil choisi à la main** : tout seuil interne est un **percentile mesuré sur le
  TRAIN du fold courant**, recalculé à chaque fold — le geste de l'univers reconstruit.
  Zéro paramètre libre global, zéro fuite.

## 4. Les quatre signaux

| Signal | Niveau | Hypothèse (source trader) | Règle d'entrée | Seuil, gelé par |
|---|---|---|---|---|
| `creux_de_marche` | indice | « record de bas → acheter », là où la reconstitution existe | l'indice clôture un jour au plus-bas des R jours précédents → la porte s'ouvre pour les barres du jour suivant, entrées dans l'ordre de volume tant que la condition tient | R = longueur du train (90 j) — « annuel/semestriel » est inobservable sur un train de 90 j, on prend le record que le fold peut voir |
| `sommet_de_marche` | indice | **contrôle miroir** : « record de haut → vendre », testé par l'inverse | l'indice clôture au plus-haut des R jours précédents → entrer | R = 90 j, miroir exact |
| `fade_de_spike` | paire | « ±6 % en 2 min », inversé pour du long : la réversion violente courte est microstructurelle, pas indicielle | rendement 30 min de la paire < seuil → entrer à la barre suivante | seuil = p01 des rendements 30 min de LA paire sur le train du fold |
| `saisonnalite` | paire | les séances (« 7h-9h », « 10h30 », « 12h30 ») — la crypto cote 24/7 mais a des séances | entrer seulement pendant les k heures UTC favorables | top-3 heures par rendement forward net moyen à l'horizon de la variante, mesuré sur le train du fold |

Le couple `creux_de_marche` / `sommet_de_marche` teste la phrase centrale du trader à
l'étage où il l'a dite. Si `sommet_de_marche` gagne, le momentum règne sur ce marché et
la mesure l'aura dit — c'est le rôle du contrôle : un instrument qui ne peut pas
contredire le conseil ne mesure rien.

## 5. La passe de mesure (`scripts/mesurer_signaux.py`)

Le jumeau de la passe de grille, un étage au-dessus. Pour chaque fold (le MÊME `decouper`
que la campagne utilisera : train 90 j / test 30 j / glissement 30 j, réserve 180 j
scellée) × chaque signal × chacune des 5 variantes gelées :

- entrées aux barres où le signal tire, **sur la fenêtre de TRAIN uniquement** — la passe
  ne lit jamais une barre de test ni de réserve, par construction ET par un test qui le
  prouve ;
- sorties par les barrières et l'horizon de la variante, sémantique du moteur (première
  barrière touchée en minute, stop prioritaire, time-stop à l'open) ;
- coûts au plancher S1.3 : **0,27 % l'aller-retour** ;
- trades non chevauchants par paire, univers du fold dans l'ordre de volume.

Sorties : `data/signaux_candidats.md` (le tableau brut) et `data/signaux_candidats.json`.
Par (signal × variante), agrégé sur les folds en pondérant par le nombre de trades :
**edge net par trade (%), nombre de trades par fold (médiane), concentration** =
max sur les jours de |PnL du jour| / Σ|PnL des jours| — la leçon des 106 entrées en un
jour du legacy.

## 6. Le critère de lancement — gelé ici, avant toute mesure

Le gagnant est le **SIGNAL** dont le meilleur couple (signal × variante) a le plus haut
edge net par trade agrégé — et la campagne 1 passe ce signal sur **les 5 variantes de la
grille gelée entière** (une variante se marque, ne se retire jamais). Le couple porteur
doit satisfaire LES TROIS :

1. **edge net train ≥ 0,5 %/trade** — la même barre que la porte du §7.5 : un signal qui
   ne la montre pas sur train ne la passera pas sur test ;
2. **médiane ≥ 30 trades par fold** — sous quoi la puissance statistique de la campagne
   est illusoire (plancher `n_eff` du harnais) ;
3. **concentration ≤ 20 %** — aucun jour ne porte plus d'un cinquième du PnL absolu.

**Si aucun couple ne satisfait tout : PAS de campagne.** L'abstention est consignée avec
ses chiffres dans `data/signaux_candidats.md`, et le cran d'α reste au registre. C'est un
résultat, pas un échec — la moitié de la valeur du laboratoire est de savoir ne pas tirer.

La campagne 1, si un gagnant existe, se lance **sur décision explicite du propriétaire**
(elle consomme le cran d'α) : `python scripts/lancer_campagne.py` avec le gabarit armé du
gagnant. Aucune métrique n'est ajoutée après coup ; toute retouche des règles ou des
percentiles de ce document après la première exécution de la passe est un re-gel de fait,
et se paie comme tel (visible au diff git — la passe imprime le SHA du code qui la produit).

## 7. Le gabarit `StrategieSignal`

L'unique enveloppe, implémentant le protocole existant `StrategiePortefeuille`
(`reset()`, `decider(vue: PaireColonnes) -> Intent | None`) :

- construite par `strategie_fabrique(variante)` avec : le signal gagnant, la `Variante`
  (ses barrières signent chaque intention — le contrat que la campagne vérifie déjà en
  fail-closed), et pour les signaux d'indice l'`IndiceDeMarche` du fold ;
- le câblage par fold de l'`IndiceDeMarche` (la fabrique doit recevoir de quoi le
  construire fold par fold) est un point d'implémentation du plan : la contrainte de la
  spec est que l'indice soit borné par horodatage et construit du seul marché du fold ;
- une position par paire, pas de ré-entrée tant qu'elle vit ; la sélectivité vient du
  signal, la discipline (`k_max`, plafond 75 %, ordre de volume, bougies mortes) vient
  du harnais, inchangé ;
- `reset()` remet à zéro tout état interne — un état qui survivrait au fold est une fuite.

## 8. Garde-fous contre nous-mêmes

- **Une passe.** Ses paramètres vivent dans le code versionné ; le tableau imprime le SHA.
- **Train-only prouvé** : un test échoue si une barre de test ou de réserve entre dans la
  mesure (même mécanique de preuve que la troncature de réserve de la passe de grille).
- **Percentiles, pas nombres** : tout seuil est un percentile du train du fold — les
  quatre signaux totalisent 4 règles et 0 nombre magique ajustable.
- **Le contrôle est obligatoire** : la passe rend TOUJOURS les quatre signaux, jamais un
  sous-ensemble — retirer le contrôle après coup serait choisir son miroir.
- **Déterminisme** : aucun tirage dans les signaux ni le gabarit ; deux passes identiques
  rendent des tableaux bit-à-bit identiques.

## 9. Ce que SP4 ne fait pas

Aucun ML, aucun signal composite, aucune nouvelle sortie (les barrières sont gelées),
aucun ordre réel, aucun dashboard, aucune donnée externe (pas de VIX, pas de calendrier
économique, pas de carnet d'ordres). Pas de re-gel de grille. La campagne 1 n'est PAS
lancée par SP4 : SP4 arme le lanceur et s'arrête au feu du propriétaire.

## 10. Critère de fin de lot

- [ ] `pytest -q` vert, `ruff check tbot tests tools scripts` vert,
      `check_limits.py tbot` ET `scripts` à 0 violation.
- [ ] Les 4 signaux existent, purs et déterministes, seuils par percentile du train du
      fold — un test par signal le prouve.
- [ ] `IndiceDeMarche` borné par horodatage ; le test « décisions identiques à série
      tronquée et entière » passe.
- [ ] La passe tourne sur les données réelles et produit `data/signaux_candidats.md` avec
      les 4 signaux × 5 variantes, le SHA du code, et la preuve train-only.
- [ ] Un gagnant est désigné selon le §6, OU l'abstention est consignée avec ses chiffres.
- [ ] `StrategieSignal` passe le contrat des barrières de la campagne (test d'intégration
      sur un fold court réel).
- [ ] Aucun élément du §9 n'est entré dans le lot.
