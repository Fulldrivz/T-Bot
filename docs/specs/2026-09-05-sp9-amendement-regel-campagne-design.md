# SP9 — L'amendement, le re-gel, la campagne 1

## 1. Pourquoi ce document existe

La passe exploratoire (SP8) a trouvé ce que quatre passes cherchaient : le creux d'indice
tenu 1-7 jours à barrières très larges rend +0,9 à +3,3 %/trade net à 0,20 %, les 12
cellules positives, le contrôle discriminant, la cellule vedette robuste (7/2 folds,
+2,76 sans le meilleur, 6 paires, 23 jours sur 14 mois, edge > son propre seuil de
détection au α de campagne). Une seule barre bloque : la médiane ≥ 30 trades/fold —
structurellement inaccessible à un signal d'événements rares, et gelée à l'origine comme
garantie de puissance pour de PETITS edges. Le propriétaire a choisi le paquet complet
(option A, 2026-09-05) : amender la barre par sa raison d'être, payer le cran de re-gel,
lancer la campagne 1.

**Correction au paquet annoncé** : pas de « passe confirmatoire » — le déterminisme
prouvé fait qu'elle reproduirait le tableau exploratoire bit à bit (mêmes fenêtres de
train). La confirmation est LA CAMPAGNE, sur les fenêtres de TEST jamais touchées.

## 2. L'amendement — pré-enregistré ici, avant toute mesure nouvelle

**La barre de fréquence des passes** (« médiane ≥ 30 trades/fold ») **est remplacée par
sa raison d'être** : un couple satisfait la porte de puissance si

    effet_minimal_detectable(sigma_gelé, n_mesuré, α_campagne_courant) ≤ edge_mesuré

— la puissance directement, au lieu de l'heuristique qui l'approximait. Les deux autres
barres NE BOUGENT PAS (edge ≥ 0,5 %/trade ; concentration ≤ 20 %).

**Le risque post-hoc, écrit noir sur blanc** : ceci est la première retouche d'un
critère gelé du projet, décidée APRÈS avoir vu des données qui échouaient à l'ancienne
barre. La défense est triple — l'amendement substitue à une règle son objectif exact ;
il est pré-enregistré avant la seule mesure qui compte (la campagne, sur données
vierges) ; et la campagne garde TOUTES ses barres intactes (4 baselines en conjonction,
edge ≥ 0,5, borne basse > 0,3, n_eff ≥ 30, PuissanceInsuffisante). Si la campagne rend
0/N, l'amendement n'aura excusé aucun verdict — il n'aura ouvert qu'une porte de
tentative. Ce paragraphe est reproduit dans le code (docstring de la porte amendée) et
dans le registre au moment du re-gel.

## 3. Le re-gel — le cran payé, la grille et le signal déclarés

- **Grille v2 = les SIX variantes de la déclaration exploratoire, sans en retirer
  aucune** : `1j-tp8-1c1`, `1j-tp25-1c1`, `3j-tp8-1c1`, `3j-tp25-1c1`, `7j-tp8-1c1`,
  `7j-tp25-1c1` — garder tout le jeu déclaré tue la critique « vous n'avez re-gelé que
  les gagnantes ». Coût : fee 7,5 / spread 5,0 (l'engagement BNB).
- **Le signal qui arme la campagne est déclaré ICI : `creux_40`** — le meilleur couple
  de l'exploratoire (+3,27), choisi sur données de train ; la campagne sur test est
  l'arbitre de ce choix, comme de tout le reste.
- **Les mesures scellées au gel** (`sigma`, `n` par variante, exigées par la déclaration
  ex-ante du lanceur) viennent d'une **passe de paramétrisation étendue** : la grille de
  balayage de `parametriser_grille` s'étend aux horizons {1 j, 3 j, 7 j} × échelles
  {8, 25} (1:1) — même protocole que le gel v1 (mesure mécanique entrée-à-chaque-barre,
  hors réserve), constantes épinglées mises à jour EXPLICITEMENT (les tests d'épinglage
  rendent la retouche bruyante, c'est leur rôle).
- **Le prix, dit avant de payer** : la déclaration du re-gel ajoute une ligne au
  registre → **α de la campagne 1 = 0,00625, et DEUX verdicts au plus** tiennent
  au-dessus du plancher. Irréversible (registre append-only).

## 4. La campagne 1

`python scripts/lancer_campagne.py --signal creux_40` sur la grille v2 — les 9 étapes
existantes, `fee_bps 7,5` traversant (le lanceur gagne le paramètre, câblé aux mêmes
endroits que la passe — SEUL changement de code du lanceur, qui est à 399/400 : **une
extraction préalable est obligatoire**, dette C6/SP7 honorée). Verdict consigné au
registre, en % du notionnel déployé. Codes 0/1/2/3 inchangés.

**Ce que la campagne peut dire** : 1/6 ou plus → le palier suivant du projet (paper
trading selon le cadrage — jamais l'argent réel directement). 0/6 → résultat FINAL
consigné ; il restera UN verdict au-dessus du plancher, et la conduite du §9 s'applique.

## 5. Ce que SP9 ne fait pas

Pas d'argent réel, pas de paper trading (palier suivant, décision séparée), pas de
retouche aux barres de la campagne, pas de nouveau signal, pas de troisième assouplissement
de quoi que ce soit. `mesurer_signaux.py` (400/400) n'est touché que pour l'amendement
du critère — extraction préalable obligatoire là aussi.

## 6. Critère de fin de lot

- [ ] `pytest -q` vert ; ruff ; `check_limits.py tbot` ET `scripts` à 0 (deux invocations).
- [ ] L'amendement en code : la porte de fréquence des passes = EMD ≤ edge, docstring
      portant le §2 verbatim, anciens épinglages de la barre 30 REMPLACÉS explicitement
      (le diff des tests d'épinglage EST le pré-enregistrement visible).
- [ ] `parametriser_grille` étendu mesure les 6 variantes longues hors réserve ; le
      re-gel v2 écrit grille + mesures + déclaration au registre (2 lignes, α=0,00625) —
      exécuté par le contrôleur, tracé au journal.
- [ ] `lancer_campagne` accepte `fee_bps` (extraction préalable faite) et la campagne 1
      a TOURNÉ : verdict consigné (0/6 ou k/6), rapport produit, registre à 3 lignes.
- [ ] Grille v1, artefacts antérieurs : intacts (la v2 est un NOUVEAU fichier, l'ancien
      reste — l'histoire ne s'écrase pas).
