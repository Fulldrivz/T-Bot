# SP8 — La passe exploratoire n°4 : le gradient des horizons longs

## 1. Pourquoi ce document existe

Trois passes ont cartographié trois familles sous les mêmes barres, et un seul gradient
monte : les meilleures cellules de chaque signal étaient au plafond de la grille (12 h),
et le creux d'indice passe de −0,21 % (1 h) à +0,31 % (12 h). Les horizons au-delà n'ont
jamais été testés — la grille s'y interdisait parce que les stops y étaient sous le
bruit, mais un schéma sans stop serré n'a jamais été dans la grammaire. SP8 prolonge la
mesure là où elle pointe : {1 j, 3 j, 7 j}, train-only, **zéro α consommé**. Si une
cellule franchit, la suite est un re-gel PAYANT (un cran — il ne resterait que 2
verdicts) puis une passe confirmatoire : la décision se prendra avec le tableau en main.

## 2. Les décisions du propriétaire

- **Suivre le gradient** (option 1 du bilan des trois passes, 2026-09-04).
- **Engagement BNB** : les frais seront payés en BNB au réel (−25 %). Le coût mesuré
  devient **fee 7,5 bps/côté + spread 5 bps = 0,20 %/aller-retour** — le mesuré est le
  déployable. Les trois barres du critère NE BOUGENT PAS (0,5 %/trade, 30 trades/fold
  médians, concentration ≤ 20 %) : baisser une barre parce que les coûts baissent serait
  du magasinage de critère.

## 3. Les variantes hypothétiques — déclarées ici, hors grille gelée

Six : horizons **{1 j, 3 j, 7 j}** × barrières **{tp8-sl8, tp25-sl25}**, toutes 1:1
(les 2:1 ont perdu sur les trois passes). `tp25-sl25` est le quasi time-only : la sortie
est l'horizon, la barrière un stop-catastrophe. Noms : `1j-tp8-1c1`, `1j-tp25-1c1`,
`3j-tp8-1c1`, `3j-tp25-1c1`, `7j-tp8-1c1`, `7j-tp25-1c1`. Spread 5,0 bps (BNB).

Ces variantes ne sont PAS dans la grille gelée et n'y entrent pas par cette passe :
l'artefact porte un bandeau **EXPLORATOIRE** et son verdict n'arme rien — un
franchissement justifie seulement d'envisager le re-gel, au prix d'un cran d'α.

## 4. Les signaux — trois, pour un biais de sélection minimal

`creux_de_marche` (le porteur du gradient), `creux_40`, `sommet_de_marche` (LE
contrôle). 18 cellules. Tous existent — SP8 n'écrit aucun signal.

## 5. Ce que SP8 ajoute au code (et rien d'autre)

- **`fee_bps` traverse le moteur** : `campagne.executer` accepte `fee_bps: float =
  FEE_BPS_DEFAUT` et le transmet au `Ledger` (campagne.py:117) ; `excedents_campagne`
  reçoit le même `fee_bps` pour les baselines et `courbe_strategie` (les cinq sites où
  `FEE_BPS_DEFAUT` est codé aujourd'hui) — les DEUX côtés de toute comparaison paient le
  même coût, ou la comparaison ment. Élargissement d'API sans changement de défaut :
  les 688 tests existants passent inchangés.
- **Le mode hypothétique de la passe** : `mesurer_signaux.py --grille-hypothetique
  <fichier.json>` — un document {variantes:[{nom, horizon_ms, tp_pct, sl_pct}],
  fee_bps, spread_bps, signaux:[noms]} SANS hash de gel, chargé par un lecteur dédié
  qui refuse tout document portant `hash_gel` (une grille gelée passe par le chemin
  normal, jamais par ici). En mode hypothétique : le jeu de signaux vient du document
  (borné aux noms de `NOMS_SIGNAUX`), le coût aussi, le bandeau EXPLORATOIRE est imprimé
  en tête du `.md` avec la phrase « un franchissement n'arme RIEN — il justifie un
  re-gel, au coût d'un cran d'α », et le nom du livrable porte `exploratoire`.
- **La colonne de censure** : par cellule, la part des trades sortis en `fin_de_fold`
  — à 7 j dans une fenêtre de jeu de 29 j, ~un quart des entrées tardives seront
  censurées, et le tableau doit le montrer plutôt que le laisser deviner.
- Le document hypothétique de CETTE passe est écrit par le plan (fichier versionné du
  dépôt, pas un artefact de data/) : la déclaration ex-ante est dans git.

## 6. Les vérités dites d'avance

La barre de fréquence échouera probablement encore pour le creux aux horizons longs
(les records restent rares, les positions occupent leurs créneaux plus longtemps). La
passe le dira tel quel. Si le tableau montre « edge fort, fréquence faible », la
décision de payer le cran de re-gel se prendra avec ces chiffres — on ne pré-tord
aucune barre, on ne promet aucun franchissement.

## 7. Ce que SP8 ne fait pas

Pas de re-gel, pas de campagne, pas de nouveau critère, pas de signal neuf, pas de
retouche à la grille gelée ni au registre, pas d'asymétrique. Les artefacts antérieurs
restent intacts.

## 8. Critère de fin de lot

- [ ] `pytest -q` vert ; ruff vert ; `check_limits.py tbot` ET `scripts` à 0.
- [ ] `fee_bps` traverse moteur ET baselines (un test prouve l'égalité des coûts des
      deux côtés à fee 7,5 ; les défauts inchangés — 688 tests d'avant intacts).
- [ ] Le mode hypothétique refuse un document avec `hash_gel` (testé) ; le bandeau et
      la phrase d'armement figurent dans le `.md` (testé) ; la colonne de censure est
      exacte sur un cas construit (testé).
- [ ] La passe exploratoire a tourné sur les données réelles : 3 signaux × 6 variantes,
      coût 0,20 %, verdict sous les barres INCHANGÉES, censure affichée.
- [ ] Grille gelée, registre, artefacts antérieurs : intacts au hash près.
- [ ] Dette honorée si touchée : `lancer_campagne.py` (399) et `poste_visuel.py` (398)
      ne sont PAS modifiés par ce lot — s'il fallait y toucher, extraire d'abord.
