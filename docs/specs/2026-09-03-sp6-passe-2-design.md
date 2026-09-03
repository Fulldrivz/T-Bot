# SP6 — La passe n°2 : élargir le creux d'indice, sous les mêmes barres

## 1. Pourquoi ce document existe

La passe n°1 (SP4) a rendu une abstention honnête et un diagnostic précis : la famille
contrarienne d'indice (« record de bas → acheter ») est la seule positive
(+0,311 %/trade sur `creux_de_marche × 12h-tp8-1c1`), son miroir perd partout, et elle
échoue sur la fréquence (médiane 14 trades/fold < 30) et sur l'edge (0,311 < 0,5).
Le propriétaire a choisi de continuer : SP6 élargit CETTE famille — plus de jours
déclencheurs, sans diluer la règle — et la re-mesure par la même passe, sous les MÊMES
critères gelés. Train-only : **aucun α consommé**.

## 2. Le jeu de signaux de la passe n°2 — déclaré ici, avant toute mesure

Six signaux, tous de niveau indice, tous à seuils-percentiles du train du fold :

| Signal | Règle | Seuil, gelé par |
|---|---|---|
| `creux_60` | le `creux_de_marche` de SP4, inchangé | — (la référence : tout gain se mesure contre elle) |
| `creux_40` | `CreuxDeMarche(fenetre_jours=40)` | — (paramètre existant) |
| `creux_20` | `CreuxDeMarche(fenetre_jours=20)` | — (paramètre existant) |
| `creux_partiel` | l'indice clôture à moins de x % au-dessus de son plus-bas de 60 j | x = **p10** de la distribution train de `valeur/min_60j − 1` |
| `profondeur` | le drawdown de l'indice depuis son plus-haut de 60 j dépasse y % | y = **p75** de la distribution train des drawdowns |
| `sommet_60` | le `sommet_de_marche` de SP4, inchangé | — (LE contrôle : s'il gagne, la famille est morte) |

Retiré au YAGNI : `porte_prolongee` (« N jours après le record ») — N serait un nombre
choisi à la main, et `creux_partiel` étend déjà les déclencheurs par percentile.

## 3. Ce que SP6 ajoute au code (et rien d'autre)

- `IndiceDeMarche` : deux accesseurs bornés du même grade que les records —
  `proximite_du_bas_a(ts, fenetre_jours)` = `valeur/min(fenêtre) − 1` et
  `drawdown_a(ts, fenetre_jours)` = `1 − valeur/max(fenêtre)` — lecture des seuls jours
  clos, vérifiés par le verrou « décisions identiques à série tronquée et entière ».
- `tbot/strategie/seuils.py` : `seuil_proximite(indice, debut_ms, fin_ms, percentile=10.0)`
  et `seuil_profondeur(indice, debut_ms, fin_ms, percentile=75.0)` — mesurés sur les jours
  clos du TRAIN du fold, minimum d'observations exigé (≥ 30 jours clos, sinon lève).
- `tbot/strategie/signaux.py` : `CreuxPartiel(indice, fenetre_jours, seuil)` et
  `Profondeur(indice, fenetre_jours, seuil)` — purs, gelés, déterministes.
  `NOMS_SIGNAUX` s'étend aux six noms du §2 (les trois `creux_*` sont des paramétrages
  nommés de `CreuxDeMarche`).
- `scripts/armement_signaux.py` : `fabrique_du_fold` sert les six noms (fenêtres 20/40/60
  et seuils calculés par fold) ; `--signal` du lanceur les accepte donc aussi.
- `scripts/mesurer_signaux.py` : la passe itère sur les six. Rien d'autre ne change —
  géométrie, critères (0,5 / 30 / 0,20), coût 0,27 %, R d'affichage, étanchéité par fold,
  bases éphémères, livrable versionné (le même couple fenêtre+grille produira `_p02`).

## 4. Le biais de sélection, dit en face

Six signaux × 5 variantes = 30 cellules : l'edge du gagnant est **optimiste par
sélection** — c'est mécanique, et c'est pourquoi la barre de lancement (0,5 %) siège
au-dessus de l'effet minimal détectable, et pourquoi la campagne (α = 0,0125,
Romano-Wolf) reste l'arbitre unique. Le tableau de la passe n°2 imprime cette phrase.
Les critères ne bougent pas ; toute retouche après la première exécution serait un
re-gel de fait, visible au diff.

## 5. Ce que SP6 ne fait pas

Pas de nouveau critère, pas de retouche à la grille gelée ni au registre, pas de
campagne, pas de signal de paire, pas de changement d'univers ni de k_max, pas de
données externes. Les rulings conditionnels de SP4 restent en vigueur.

## 6. Critère de fin de lot

- [ ] `pytest -q` vert ; ruff vert ; `check_limits.py tbot` ET `scripts` à 0.
- [ ] Les 2 accesseurs et les 2 seuils testés (bornage, percentile exact, levées) ;
      les 2 signaux testés (tire/ne tire pas, déterminisme, verrou tronqué/entier) ;
      les 6 noms servis par `fabrique_du_fold` (testé).
- [ ] Les constantes nouvelles épinglées (p10, p75, fenêtres 20/40/60) — les mutations
      mordent.
- [ ] La passe n°2 a tourné sur les données réelles : livrable `_p02` versionné, six
      signaux × 5 variantes, préambule de biais de sélection imprimé, verdict rendu
      (gagnant selon le critère gelé, ou abstention chiffrée).
- [ ] Grille, registre, artefacts `_p01` : intacts au hash près.
