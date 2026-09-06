# Journal SDD — SP9 : l'amendement, le re-gel, la campagne 1

Plan : `docs/superpowers/plans/2026-09-05-sp9-amendement-regel-campagne.md` —
spec : `docs/specs/2026-09-05-sp9-amendement-regel-campagne-design.md`.
Branche `sp9-amendement-campagne`, commits `93f2e64..ac3c34d`, 742 tests.

## Ce qui a été livré

- **T1** (`93f2e64`) : dette honorée — `mesurer_signaux.py` 400→324 (compagnon
  `agregats_de_passe`), `lancer_campagne.py` 400→310 (compagnon
  `grille_de_campagne`). Zéro test édité.
- **T2** (`66e1817`) : l'amendement pré-enregistré — la barre « médiane ≥ 30
  trades/fold » remplacée par sa raison d'être :
  `effet_minimal_detectable(stdev(edges du couple), n, α_registre) ≤ edge`.
  Le §2 de la spec vit dans le docstring de la porte (mutation → échec).
  `TRADES_MINIMUM_MEDIAN` n'existe plus ; le diff d'épinglage EST le
  pré-enregistrement.
- **T3** (`9920157`) : la grille de balayage s'étend aux horizons {1 j, 3 j,
  7 j} × TP {8, 25} (32 combinaisons historiques épinglées verbatim, +5
  longues) ; `--geler --sortie-gel` versionne le gel sans toucher v1.
- **T4** (`600e28e`) : `--fee-bps` traversant jusqu'au verdict, en-tête de
  coût aller-retour dans le rapport.
- **Ronde 1** (`3693fc9`) : champ `note` du registre (verbatim, clé absente
  sans note, note blanche lève) ; garde du registre vide ou absent — un
  registre perdu rendait la barre plus LÂCHE (α 0,025), la porte lève
  désormais avant toute mesure.
- **T6-fix** (`ac3c34d`) : rotation du journal de campagne par fold,
  compressée en flux (gzip, 10,8× mesuré) — chaque ligne préservée, plafond
  par fold par construction, harnais intouché.

## Les gestes du contrôleur (tracés)

- **T5, re-gel v2** (ordre C7 : mesure lue PUIS gel) :
  `data/grille_gelee_v2.json` — 6 variantes déclarées, mesures scellées
  (σ, n), hash de gel `bb85fe3790ef720d`, sha256
  `f7ce2205c2e98e90…`. **v1 intacte** (sha256 `631c02d2…` identique
  avant/après). Registre passé à 2 lignes avec la note §2 relue verbatim.
  **α disponible : 0,00625.**
- **T6, campagne 1** : tentative 1 arrêtée par `JournalSature` (10,52 Go /
  10 Go après 19/84 couples, ~46 Go projetés pour 38 Gi libres) — registre
  intact, aucun verdict écrit, la garde a fait son travail. Tentative 2
  (après T6-fix) : les 9 étapes, 14 folds, 60 paires, ~8,7 h réel (veille
  machine incluse).

## Le verdict de la campagne 1 — 0/6, RÉSULTAT FINAL

Registre à **3 lignes** : `campagne 2, alpha_consomme 0.00625, verdict 0/6,
sha ac3c34d…, grille bb85fe3790ef720d`. Rapport :
`data/campagne_bb85fe3790ef720d_c02.md`.

- La déclaration ex-ante marquait les 6 variantes **sous-puissantes** à
  α = 0,00625 (EMD 0,52 à 3,87 % contre un edge économique de 0,5 %).
- Aucune ne passe Romano-Wolf ni le repli Bonferroni ; conditions en échec
  partout : borne basse de l'edge, edge moyen net, excédents contre les
  baselines (buy-and-hold, BTC, cash, et long aléatoire pour 4 variantes
  sur 6).
- Les sommes d'excédents vs BTC sont positives (+0,35 à +0,42) mais **non
  testées** — la sous-puissance marque, ne retire jamais.
- `creux_40` n'a ouvert **aucun trade** sur les folds 4, 5, 7 et 8 — le
  signal d'événements rares est resté muet sur ces fenêtres de test.
- Rendements sur notionnel déployé (moyenne des folds, ledger relu) :
  +0,14 % à +0,67 % selon la variante — positifs, mais très loin des barres.

L'edge de +3,27 %/trade vu à l'exploratoire sur le TRAIN ne s'est pas
retrouvé sur le TEST aux barres de campagne. L'amendement n'a excusé aucun
verdict : il n'a ouvert qu'une porte de tentative, exactement comme le §2
l'écrivait.

## Conduite (écrite par la campagne, registre faisant foi)

« 0 sur N » est un résultat final. Trois continuations légitimes, et trois
seulement : (1) plus de données, MÊME grille ; (2) une nouvelle classe
d'hypothèses sur la tranche de réserve scellée — exige un re-gel, un cran,
après quoi il ne reste de budget que pour UNE campagne ; (3) arrêt sans
argent réel — l'issue par défaut. La décision revient au propriétaire.

## Rulings du lot

- **C1** : la note du registre — champ optionnel `note` (clé omise, jamais
  null), `--note` au gel ; irrattrapable après le premier `--geler`.
- **C2** : σ de la porte = écart-type des edges du COUPLE (plus spécifique
  que le σ de variante du gel) — erratum au journal, pas de retouche de spec.
- **C3** : la campagne facture 0,22 % (spread 7,0 par défaut) contre 0,20 %
  annoncé BNB — conservateur, on ne « corrige » pas.
- **C7** : mesurer PUIS geler — le contrôleur lit le tableau avant le geste.
- **C8** : rien dans les étapes 4-9 ne lit `journal.sqlite` — rotation par
  fold compressée, ni troncature ni échantillonnage, harnais intouché.
- **C9** : bases de la run avortée supprimées avant relance (collision de
  run_id documentée dans `campagne.run_id_de`).
- **C10** : pas de re-revue de branche entière — chaque commit a été revu
  (revue finale + deux relectures scopées par exécution).

## Incidents honnêtes

- Deux sous-agents coupés en pleine attente (fin de tour sur pause) — repris
  par message, aucun travail perdu. Un implémenteur coupé par limite de
  session en écrivant sa réponse : le commit et le rapport étaient déjà sur
  disque ; la relecture a tourné sur un modèle différent.
- Ligne de résumé pytest absente en sortie redirigée sur la suite complète
  (environnement, antérieur au lot) — contourné par comptage des points et
  code de sortie, signalé aux relectures.
