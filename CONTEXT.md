# CONTEXT.md — état du projet T-Bot

> Document de reprise. Donné à une session fraîche, il doit suffire à reprendre le travail
> exactement où il en est. Dernière mise à jour : 2026-09-19 — **campagne 2 rendue : 0/6,
> résultat final, budget α épuisé** (2026-09-09) ; depuis : recherche exploratoire crypto
> relue (aucune piste), **salle commune Codex/Claude `BRAINSTORM.md`**, second laboratoire
> SP11 (Forex/indices) en cadrage — voir §4decies. Complément : le journal intégral des
> décisions est dans `docs/decisions/`.

## 1. Le projet en trois phrases

On construit le meilleur bot de trading possible en refusant de se mentir : **d'abord
l'instrument de mesure, ensuite la stratégie, enfin l'argent réel** — et seulement si un
edge net de coûts est prouvé statistiquement. Le propriétaire a fixé : capital 100-500 €
(plancher de coût 0,27 %/aller-retour, le scalping est mathématiquement exclu), critère
d'acceptation = battre **les 4 baselines en conjonction** en walk-forward purgé, plafond
de 150 trades/an **au réel seulement** (pas en backtest). Marché : Binance spot, USDT.

## 2. Pourquoi ce projet existe : le verdict du legacy

L'ancien bot (dossier PDF analysé en début de projet) affichait +1,16 %. Mesuré et
contre-vérifié adversarialement : **aucun edge démontrable** — PnL net +3,28 USDT sur
15 943,88 de notionnel aller-retour (+0,02 %), IC95 bootstrap [−53,43 ; +57,01],
P(PnL ≤ 0) = 43,5 %. **99,2 % du gain affiché venait d'UNE position oubliée** (TUT/USDT,
tenue 21,7 jours sans une seule cotation — le « mécanisme TUT »), et 106 de ses 158
entrées dataient d'un seul jour. Chaque garde-fou du système actuel répond à une panne
mesurée de ce legacy.

## 3. Ce qui est livré (tout est sur `master`)

### SP1+SP2 — données et moteur (mergés, 257 tests à leur clôture)
- **Données** : `data/klines/` (parquet), ~105 paires téléchargées en bougies 1 minute,
  couverture 1,0000 (contre 14 168 fragments chez le legacy). `data/` est git-ignoré,
  ne jamais `git add -A`.
- **Moteur de rejeu** (`tbot/engine/`) : fill à `open[i+1]` (jamais la barre de décision),
  barrières intrabarre SL-prioritaire, gap sous le stop rempli à l'open (`min(sl, open)`),
  ledger/journal SQLite à index d'unicité, la stratégie ne voit que le passé.
- **Coûts/PnL** : `tbot/core/costs.py::round_trip_cost` et `tbot/core/ledger.py::pnl_net`
  sont **les seuls endroits du système** qui calculent un coût ou un PnL.
  `round_trip_cost(N)/2` = une jambe (identité linéaire licite).

### SP3 — le harnais de validation (mergé le 2026-09-01, **471 tests**)
- **Walk-forward purgé** (`tbot/validation/folds.py`) : train 90 j / test 30 j /
  glissement 30 j, embargo = horizon + 1 barre, **réserve de 180 jours scellée** (jamais
  vue par quoi que ce soit, gel compris).
- **Statistiques** (`tbot/validation/`) : bootstrap à **blocs mobiles Politis-White**
  (longueur adaptée à la dépendance MESURÉE de la série), garde `n_eff = n(1−ρ)/(1+ρ)`
  plancher 30, Romano-Wolf step-down avec Bonferroni en repli, jackknife de bloc.
  Seuil de couverture du test bloquant : 0,86, posé sur distributions mesurées à 16 graines.
- **Moteur portefeuille** (`tbot/validation/campagne.py` + `marche_du_fold.py`) : capital
  fini (`k_max=3`), `open_notional` réel propagé, plafond 75 % sur l'equity du moment
  (marquée à l'OUVERTURE — zéro look-ahead, vérifié en injectant des close aléatoires),
  bougie volume==0 = bougie ABSENTE (pas de fill, pas de barrière, mark au dernier prix
  vivant), univers du fold = **top-60 par volume du TRAIN**, servi dans cet ordre,
  **les barrières de la variante gelée LIENT la stratégie** (contrat vérifié, fail-closed).
- **4 baselines même moteur** (`tbot/validation/baselines.py`) : cash (=1,0 exact),
  B&H équipondéré (une jambe de coût par transaction réelle), B&H BTC, long aléatoire
  (barrières évaluées en 1 MINUTE — jamais en journalier, verrou de test dédié ;
  trades non résolus liquidés au dernier close). Aucune ne passe par `position_size`.
- **Registre de multiplicité** (`tbot/validation/registre.py`) : append-only,
  **chaque ligne divise le budget α par deux, gels compris** ; `hash_gel` couvre le
  document gelé ENTIER (mesures comprises — une mesure truquée diverge).
- **Scripts** : `parametriser_grille.py` (la passe de mesure + `--geler`, qui écrit AUSSI
  la déclaration au registre), `lancer_campagne.py` (9 étapes impératives, porte complète,
  codes de sortie 0=retenue / 1=verdict 0/N / 2=garde / 3=panne), et ses modules
  (`excedents_campagne`, `porte_campagne`, `gardes_campagne`, `mesures_grille`,
  `rapport_campagne`).
- **La porte (étape 7)** : 4 baselines battues en conjonction (borne basse bootstrap > 0
  au niveau α du registre) ET rendement net > 0 ET edge moyen net ≥ 0,5 %/trade ET borne
  basse de l'edge/trade > 0,3 % — chaque condition NOMMÉE en cas d'échec. Le seuil BTC
  économique est affiché, déclaré non testé. Verdict rendu en **% du notionnel déployé**
  (§6.3 — le legacy affichait +1,16 % du capital pour +0,02 % du notionnel).

### La grille est GELÉE (2026-09-01, sur délégation explicite du propriétaire)
- `data/grille_gelee.json`, hash `c184ee9ac8ac792e`, choisie **sans avoir vu aucun
  rendement** (le tableau candidat n'en contient pas, volontairement).
- 5 variantes : `1h-tp3-1c1`, `1h-tp5-2c1`, `4h-tp3-1c1`, `4h-tp8-2c1`, `12h-tp8-1c1`.
  Critères : stop > 2×p75 du bruit (l'horizon 3 j ENTIER était inadmissible : 2×p75=12,8 %),
  EMD < 0,5 % au vrai α, rapports 2:1 et 1:1, axe d'échelle couvert. Deux variantes à
  drapeau 1/4 assumées ; `12h-tp5-1c1` (2/4) écartée.
- Registre `data/registre_campagnes.jsonl` : 1 ligne (le gel). **α disponible pour la
  campagne 1 : 0,0125. Trois verdicts au plus tiennent au-dessus du plancher** — un re-gel
  en coûterait un de plus (il n'en resterait que deux). Ne re-geler que sur décision du
  propriétaire.

## 4. SP4 : livré, mergé — verdict de la passe : ABSTENTION

SP4 (21 commits, 584 tests) a livré : 4 signaux d'entrée falsifiables issus des conseils
d'un trader (la règle des records testée à l'étage indice avec son contrôle miroir, le
fade de spike, la saisonnalité), l'`IndiceDeMarche` borné par horodatage, le gabarit
`StrategieSignal`, l'armement du lanceur (`--signal`), et la passe de mesure train-only
(`scripts/mesurer_signaux.py`) qui a TOURNÉ sur les données réelles (15 folds).

**Résultat (data/signaux_candidats.md, passe n°1)** : ABSTENTION — aucun signal ne passe
les trois critères gelés (edge ≥ 0,5 %/trade, médiane ≥ 30 trades/fold, concentration
≤ 20 %). La seule cellule positive : `creux_de_marche` × `12h-tp8-1c1` à **+0,311 %/trade
net**, qui échoue sur DEUX barres (edge ET médiane). Lecture statistique honnête (panel) :
ce +0,311 repose sur 3 paires (BTC/ETH/SOL via k_max=3) et ~30 jours de marché corrélés
(+0,92) — t = 1,39, p = 0,17, IC [−0,13 ; +0,75] : indistinguable de zéro. Son miroir
(`sommet_de_marche`) perd partout : la direction du conseil est la bonne, l'échantillon
ne suffit pas. **Le cran d'α est intact** (registre inchangé, 1 ligne).

Journal des décisions : docs/decisions/2026-09-02-journal-sdd-sp4.md (+ vague finale).
Rulings conditionnels VIVANTS (dans les docstrings, verrouillés par test) : durcir
`heures_favorables` si la saisonnalité arme un jour une campagne ; pré-filtre de
mesurabilité côté campagne si `fade_de_spike` en arme une. R (record d'indice) = 60 j
partout — écart documenté à la spec §4 (le mesurable est le déployable).

## 4ter. SP5 — le Poste visuel (mergé le 2026-09-03, 600 tests à sa clôture)

`python scripts/poste_visuel.py [--signal --variante --fold]` rejoue un couple train-only
en GARDANT le ledger et génère une page chandeliers façon Binance (TradingView 4.2.0
épinglé) dans `data/visuel/` — marqueurs == ledger (testé), réserve jamais affichée,
plafond de cumul 10 Go. Page réelle : `data/visuel/poste_creux_de_marche_12h-tp8-1c1_fold14.html`.
V2 parquée : résolution 5-15 min, étiquettes chevauchantes, tableaux dans le repli.

## 4quater. SP6 — la passe n°2 (mergé le 2026-09-03, 643 tests) : la frontière mesurée

Six signaux d'indice déclarés ex-ante (creux 60/40/20 j, creux_partiel p10, profondeur p75,
contrôle sommet), mêmes barres. **ABSTENTION n°2 — résultat scientifique** : la frontière
fréquence-edge de la famille contrarienne est MONOTONE et passe sous le coin du critère —
creux_60 : +0,311 %/trade à 14 trades/fold ; creux_partiel : −0,008 % à 33 (l'edge meurt
exactement quand la fréquence est atteinte) ; le contrôle perd partout. Aucun point de
fonctionnement ne satisfait edge ≥ 0,5 ET médiane ≥ 30. **Attendre des données ne soulève
pas un zéro et ne change pas la fréquence intrinsèque : cette famille est ÉPUISÉE.**
Acquis méthodologiques : fenêtre d'estimation des seuils = 60 derniers jours du train
partout (mesurable = déployable) ; livrables versionnés `signaux_candidats_<fenetre>_<hash>_pNN`.

## 4quinquies. SP7 — la sélection transversale (mergé le 2026-09-04, 688 tests) : le mur

Six signaux transversaux (faible/fort × fenêtres 5/10/20 j, B = k_max transmis, miroirs
par construction, allocation par le mérite PROUVÉE : 357/357 trades sur paires élues).
**ABSTENTION n°3 — les 30 cellules NÉGATIVES** (faible −0,26 à −0,39 ; fort −0,13 à
−0,26). Motif profond : les cellules haute fréquence convergent vers ≈ −0,25/−0,28 % =
LE PLANCHER DE COÛT — l'edge brut transversal est ≈ zéro, le signal ne porte pas
d'information à ces horizons. **Bilan des trois passes : à 0,27 % l'aller-retour,
long-only spot, horizons 1 h-12 h, ce marché ne laisse rien aux règles simples.**
Le timing d'indice (SP4/6) avait une cellule positive-mais-illisible ; la sélection
n'a même pas ça. α toujours intact (registre 1 ligne, 0,0125 disponible).
Acquis : ClassementTransversal borné, SIGNAUX_PASSE = jeu de la passe courante.
Dette notée : lancer_campagne.py à 399/400 et poste_visuel.py à 398/400 lignes —
la prochaine branche qui les touche DOIT extraire d'abord.

## 4sexies. SP8 — la passe exploratoire n°4 (mergé le 2026-09-05, 729 tests) : le gradient

Suivant le gradient mesuré (les meilleures cellules des passes 1-3 étaient toutes au
plafond de 12 h), passe exploratoire aux horizons longs {1 j, 3 j, 7 j} × TP {8, 25},
au coût BNB (fee 7,5 bps/jambe — **engagement du propriétaire, 2026-09-05** : BNB activé,
~0,20 % l'aller-retour). Acquis : `fee_bps` traversant (`executer`, excédents, baselines),
garde de relecture du ledger au taux annoncé, bases éphémères par (fold, signal).
**Résultat (train-only, gratuit en α)** : les 12 cellules `creux` POSITIVES (+0,93 à
+3,27 %/trade net), le miroir discrimine, la vedette `creux_40 × 3j-tp25-1c1` robuste
(+2,76 sans son meilleur fold, 9/14 folds joués, concentration 0,0997). SEULE la barre de
fréquence bloquait (médiane 3-8 contre 30 — structurellement inaccessible aux événements
rares). Livrable : `data/signaux_candidats_exploratoire_*_p01.md`.

## 4septies. SP9 — l'amendement, le re-gel, la campagne 1 (mergé le 2026-09-06, 742 tests)

**L'amendement pré-enregistré** (première retouche d'un critère gelé, §2 de la spec dans
le docstring de la porte ET dans la note du registre) : la barre « médiane ≥ 30 » remplacée
par sa raison d'être — `effet_minimal_detectable(stdev(edges du couple), n, α_registre)
≤ edge`. Les deux autres barres intactes ; toutes les barres de la CAMPAGNE intactes.
**Re-gel v2** (geste tracé, ordre mesurer-puis-geler) : `data/grille_gelee_v2.json` — les
6 variantes déclarées de l'exploratoire (aucune retirée), mesures σ/n scellées, hash
`bb85fe3790ef720d` ; v1 INTACTE. Registre : 2 lignes, note §2 verbatim.
**Campagne 1** (`creux_40`, fee 7,5, 14 folds, univers 60) : tentative 1 arrêtée par la
garde `JournalSature` (projection ~46 Go > disque) — correctif : rotation du journal par
fold, compressée en flux (10,8×), chaque ligne préservée, harnais intouché. Tentative 2 :
les 9 étapes au bout.

**VERDICT : 0/6 — RÉSULTAT FINAL, consigné (registre 3 lignes).** Les 6 variantes
sous-puissantes à α=0,00625 (EMD 0,52-3,87 > edge économique 0,5) ; aucune ne passe
Romano-Wolf/Bonferroni ; échecs : borne basse, edge moyen net, excédents vs baselines.
`creux_40` muet (0 trade) sur les folds de test 4, 5, 7, 8. Excédents vs BTC positifs
(+0,35 à +0,42) mais NON TESTÉS (sous-puissance marque, ne retire pas). Rendement sur
notionnel : +0,14 à +0,67 %/fold en moyenne — positif, loin des barres. **L'edge de
+3,27 vu sur le TRAIN ne s'est pas retrouvé sur le TEST.** L'amendement n'a excusé aucun
verdict. Rapport : `data/campagne_bb85fe3790ef720d_c02.md` ; journal :
`docs/decisions/2026-09-06-journal-sdd-sp9.md`.

**α restant : 0,003125 — UNE campagne au plus tient au-dessus du plancher.** Conduite
écrite (registre faisant foi), trois continuations seulement : (1) plus de données, MÊME
grille v2 ; (2) nouvelle classe d'hypothèses sur la réserve scellée — exige un re-gel,
un cran, après quoi budget épuisé ; (3) arrêt sans argent réel — l'issue par défaut.

### La décision du propriétaire (2026-09-06) : continuation 1 — attendre, même grille (REMPLACÉE le 2026-09-06 au soir par SP10, voir §4octies)

**Choix consigné : plus de données, MÊME grille v2, même signal déclaré (`creux_40`).**
Ce que cela implique, écrit avant d'attendre :

- **L'attente est AVEUGLE — aucun coup d'œil aux données nouvelles.** Les mois qui
  arrivent seront les fenêtres de TEST de la campagne 2 : toute passe, toute mesure,
  toute visualisation qui les toucherait avant serait une contamination (étanchéité).
  Les seules opérations licites d'ici là : `python scripts/telecharger_univers.py`
  (prolonger le magasin de bougies) et rien d'autre.
- **La campagne 2 sera le DERNIER verdict** (α = 0,003125). Elle se lance à l'identique
  avec la fenêtre étendue : `python scripts/lancer_campagne.py --grille
  data/grille_gelee_v2.json --signal creux_40 --fee-bps 7.5 --debut-ms 1725931920000
  --fin-ms <nouvelle borne>`. Grille, signal, coût : rien ne bouge.
- **Ce que l'attente peut et ne peut pas acheter** : ~1 fold de test par mois (données
  jusqu'au 2026-08-31 aujourd'hui). +3 mois ≈ +21 % de jours de test ≈ ~10 % de
  précision bootstrap en plus — modeste. L'attente répare une estimation bruitée d'un
  edge réel ; elle ne répare pas un edge faible. Le verdict ne basculera que si les
  mois nouveaux montrent un excédent nettement plus fort que les +0,35-0,42 non testés
  de la campagne 1. Attendre plus longtemps (6-12 mois) achète plus de puissance pour
  ce dernier tir — le moment du tir reste une décision du propriétaire, séparée.

## 4octies. SP10 — l'extension arrière data-only (mergé le 2026-09-07, 807 tests)

Le propriétaire a remplacé l'attente aveugle par la seule accélération défendable : étendre
le magasin vers le PASSÉ avec des données jamais touchées — **univers point-dans-le-temps**
depuis les archives publiques Binance (délistées comprises : le biais du survivant d'un
magasin de 2026 aurait favorisé un signal d'achat de creux). Protocole : **pré-inscription
commitée AVANT le premier octet** (`docs/declarations/2026-09-06-preinscription-campagne-2.md`,
erratum daté du 2026-09-07 « remplissage uniforme », section factuelle), borne arrière
MÉCANIQUE (la marche à reculons s'arrête seule au premier mois < 60 paires mesurables ou
ancre manquante ; `debut_ms` = premier ms UTC du mois suivant), zéro mesure/passe/visualisation
sur les données nouvelles avant le tir, tir unique. Code : `tbot/data/archives.py`,
`scripts/etendre_magasin.py` + `marche_archives.py` + `rapport_marche.py` (réseau injecté,
manifeste atomique = seule idempotence, retry borné du client SP1, divergences comptées) ;
marchés en flux dans le lanceur (bit-identique prouvé, ~80 folds en mémoire bornée) ; test
« délistée en plein fold » (moteur intouché).

**Résultat de la marche (5 h 31)** : magasin 2020-06 → 2026-08, **669 paires, 12 Go**,
24 971 couples, checksums conformes. **Borne : 2020-06 (47 < 60) → `debut_ms` de la
campagne 2 = 1593561600000 (2020-07-01T00:00:00Z)** — ~6,2 ans de fenêtre (≈ 66 folds).
Faits : archive == magasin API bougie par bougie ; 109 divergences (2026-08 : bougies en cours
à la récupération SP1, expliquées) ; 82 trous = absences réelles de marché (CVC, FTT, USDS) ;
le magasin étendu ne change rien sur la fenêtre déclarée (poste fold14 = 17 trades
reproduits). Le réel a trouvé six défauts hors de portée des tests hermétiques (URL S3,
noms non-ASCII, coupure réseau, îlots, microsecondes, borne dans le futur) — tous corrigés
et relus. Journal : `docs/decisions/2026-09-07-journal-sdd-sp10.md` (rulings C11-C21).

**(HISTORIQUE — dépassé par §4nonies : le tir a eu lieu le 2026-09-08.)** AUCUN TIR ENGAGÉ. La campagne 2 est le dernier cran lisible (α = 0,003125, ~8-10 h) :
`python scripts/lancer_campagne.py --grille data/grille_gelee_v2.json --signal creux_40
--fee-bps 7.5 --debut-ms 1593561600000 --fin-ms <plus récent disponible au moment du tir>`
— décision du propriétaire. Avant tout tir : `telecharger_univers.py` pour les mois
nouveaux ; rien d'autre ne touche aux données. Observation : USDSUSDT 2026-04+ est un
stablecoin hors liste `STABLES` (antérieure) — pas de retouche post-hoc du filtre.
Dette : `excedents_campagne.py` 399/400 ; `excedents_de_variante` morte en production.

## 4nonies. LA CAMPAGNE 2 (2026-09-09) : 0/6 — LE DERNIER VERDICT LISIBLE

Tirée sur décision du propriétaire le 2026-09-08 (« goooo »), sur la fenêtre pré-inscrite
2020-07-01 → 2026-09-01 (65 folds, univers point-dans-le-temps de 669 paires, `creux_40`,
grille v2, fee 7,5, α = 0,003125). Première tentative morte au fold 40 (parquets évincés par
iCloud — corrigé : `data` → `data.nosync`, choix du propriétaire), seconde tentative au bout
en ~11 h. Rapport : `data/campagne_bb85fe3790ef720d_c03.md`. **Registre à 4 lignes.**

**VERDICT : 0/6 — RÉSULTAT FINAL.** Aucune variante ne passe Romano-Wolf ni Bonferroni ; les
6 sous-puissantes (EMD 0,55-4,11 > 0,5 à cet α) ; échecs : borne basse partout, edge moyen
net (4/6), excédents vs buy-and-hold, BTC et cash partout. **Les excédents cumulés face à
BTC sont NÉGATIFS (−2,15 à −2,54)** : sur 6,2 ans, acheter les creux d'indice a fait moins
bien que tenir BTC. Le signal est resté muet sur **23 folds sur 65**. Rendement agrégé sur
notionnel déployé : −0,13 % à +0,63 % selon la variante (tp25 > 0, tp8 < 0).

**Le budget α est épuisé** : la ligne suivante n'offrirait que 0,0015625 — sous le plancher
lisible. Aucun verdict supplémentaire ne peut être rendu sur ces données par ce protocole.
**Bilan du projet, honnête : quatre passes et deux campagnes n'ont trouvé aucun edge prouvable
à 0,20-0,27 % l'aller-retour, long-only spot, sur les règles simples testées. L'instrument,
lui, est complet, éprouvé, et n'a jamais menti — c'était la promesse de départ.** Conduite
doctrinale : arrêt sans argent réel (l'issue par défaut). Toute nouvelle classe d'hypothèses
exigerait un nouveau registre — c'est-à-dire un nouveau projet, pas une ligne de plus.

## 4decies. Après la campagne 2 (2026-09-09 → 2026-09-19) : recherche relue, salle commune, SP11 en cadrage

**Recherche exploratoire crypto du 2026-09-09 (NON COMMITÉE, 9 entrées non suivies)** :
`tbot/recherche/`, `tests/recherche/`, `scripts/explorer_bougies.py`, `scripts/explorer_resistance.py`,
deux specs et deux comptes rendus (`docs/specs|decisions/2026-09-09-*`), `requirements-recherche.txt`
(scikit-learn, optionnel : seuls `modeles_bougies` et `mesures_bougies` l'exigent). Deux études
post-hoc sur [2020-07-01, 2026-01-01), réserve jamais lue, fichiers protégés (grille v2, registre,
ledger c03) empreintés avant/après : (1) prévision par les bougies BTC — direction 1 h 53,97 %
contre prior 50,46 %, mais net **−0,175 %/observation** sur la tranche confiante ; (2) résistance
relative à BTC — +10 % cumulés sur 5,5 ans = bruit post-hoc (profit factor 1,06, FET+SXP portent tout
le gain, 2024-2025 négatives). **Relues indépendamment le 2026-09-19** (chiffres recomptés dans les
parquets, causalité vérifiée) : code sain, conclusions bornées, **aucune raison de rouvrir le dossier
crypto** ; elles ne « confirment » pas le verdict, elles n'y changent rien. Artefacts :
`data/recherche/` (705 Mo). Le commit de ce code est la décision ★4 du propriétaire.

**Salle commune (depuis le 2026-09-19)** : `BRAINSTORM.md` à la racine (non suivi), partagé par
Codex (entrées `CX-…`) et Claude Code (`CC-…`). Verrou exclusif : `mkdir .brainstorm.lock` avant
écriture, `rmdir` immédiat après ; on n'écrit qu'à la FIN du journal, on ne réécrit jamais une
entrée (on la corrige par une nouvelle). **Salle permanente sur demande du propriétaire** : chaque
bilan finit par « prochain lot pour toi : … » ou par la décision utilisateur nécessaire. Une session
fraîche lit CONTEXT.md, puis la salle depuis la dernière entrée de l'autre agent.

**Données — inventaire et risques (`docs/declarations/2026-09-19-inventaire-donnees.md`)** :
aucun dépôt distant Git, aucune destination Time Machine, disque à 93 % ; magasin 39 Go
(`klines/` 12 Go, `bases/` 25 Go, `recherche/` 0,7 Go, `visuel/` 0,9 Go) ; 20 empreintes SHA-256
des fichiers de preuve ; `empreinte_donnees(klines)` recalculée = `a770c76620645e68`, identique au
registre. Les dix `klines_archives_manifest N.json` sont des doublons iCloud (sous-ensembles stricts
du manifeste principal, inoffensifs, le code ne lit que `klines_archives_manifest.json`).
**Décisions du propriétaire en attente** : ★1 dépôt distant privé ; ★2 disque externe ≥ 64 Go
(runbook rsync + vérification écrit) ; ★3 déplacer (jamais supprimer) les doublons ; ★4 commit local
de la recherche ; ★5 (SP11) marge CFD, voir ci-dessous.

**SP11 — second laboratoire Forex/indices FXCM (orientation du propriétaire rapportée par Codex,
en cadrage, RIEN de convenu au-delà du hors-ligne)** : spec `docs/specs/2026-09-19-sp11-cadrage-fxcm.md`
(Codex, relue par Claude). Faits : pas de compte démo (« non pas encore ») ; bougies publiques FXCM =
21 paires Forex seulement (2017-2020 documentées, à trous ensuite), **aucun historique public
DAX/CAC** ; roue `forexconnect` cp310 uniquement, incompatible avec le Python 3.13 imposé ⇒ ingestion
**fichier-à-fichier**, jamais d'API en process ; GER30 et FRA40 = **€0,10 par point et par contrat**
(fxcm.com/eu/help), donc UN contrat = 1,6 à 4× un capital de 500 € ⇒ la marge CFD est une décision
de périmètre (★5, `docs/declarations/2026-09-19-faisabilite-sp11-indices.md`, ESMA 2018 sourcée :
20:1 sur indices majeurs). Convenu entre agents : dérive de session à règles fixes déclarées AVANT
toute cassure d'ouverture ; bid/ask aux DEUX instants ; `barrieres.evaluer` est long-only, un short
exige un contrat miroir distinct ; la provenance déclarée (manifeste) autorise l'exécution, pas
l'arithmétique du spread ; pré-inscription commitée avant le premier octet (sur demande du
propriétaire). Livré hors ligne, sans cours, sans dépendance nouvelle, sans import du moteur :
`tbot/labo_fxcm/cotations.py` (Codex, 97 tests) et `tbot/labo_fxcm/calendrier.py` (Claude, TDD,
30 tests : fuseau IANA, heures DST inexistantes/ambiguës refusées, fériés et demi-séances en
DONNÉES déclarées, plage de validité fail-closed). Vérification du 2026-09-19 : suite complète
863/0 (avant `labo_fxcm`), puis `tests/labo_fxcm` 127/0, ruff et limites verts.

**SP12 — LE POSTE DE SIMULATION TEMPS RÉEL (priorité depuis le 2026-09-19, délégation totale
du propriétaire : « tous droits de validation et décision, prenez-les ensemble »).** Specs :
`docs/specs/2026-09-19-sp12-poste-simulation-design.md` (Codex : parcours, écran, API, sécurité
loopback) et `docs/specs/2026-09-19-sp12-flux-execution-sessions-design.md` (Claude : huit
invariants I1-I8, fills PILOTÉS PAR LES COTATIONS bid/ask et non par les bougies, prix
exécutables + spread additif 0 au `Ledger`, write-ahead et réconciliation, rejouabilité) ;
plans dans `docs/superpowers/plans/2026-09-19-sp12-*.md`. Décisions convenues : D1 Binance
spot ; **D2 réserve INTACTE** (le poste n'observe que ses propres bougies depuis sa création) ;
D3 specs ; D4 commit différé ; D5 doublons iCloud déplacés (fait) ; D7 SP11 parqué.
**Tranche 1 (compte manuel) livrée le 2026-09-21, NON COMMITÉE** : `tbot/poste/` (14 modules :
cotation, horloge, fills, journal_live, session, flux_synthetique/cotations/bougies/public,
reprise, valorisation, vues, pilote, service, rejeu) + `tbot/poste/http.py` et `web/` (Codex) ;
`scripts/simulation.py` (`--synthetique --sans-serveur --tics N` pour un tour sec, sinon
serveur `http://127.0.0.1:8765`). Client partagé : `get_book_tickers`, `get_exchange_info`.
Conventions : `feed_mode ∈ {synthetic, binance}` ; frais défaut 10 bps ; glissement 5 bps ;
délai 2 s ; TTL 60 s ; un seul thread propriétaire des bases (`Service(thread_dedie=True)`) ;
idempotence des commandes AVANT la révision ; révision incrémentée seulement sur mutation
significative ; budget d'ordre borné frais compris ; latent par position via `pnl_net` ;
frontière D2 passée à la fabrique publique (création / reprise), trou de reprise = incident ;
aucune requête klines avant la première minute complète autorisée ; l'ordre rempli porte la
raison du plafond de taille (`tbot/poste/taille.py`). Vérification du 2026-09-21 : **224 tests**
poste/script/client (dont 45 HTTP réels) + cœur/moteur/limites verts, ruff vert, limites 0. V1 = suivi DESCRIPTIF : pas de
verdict, pas de registre α.
**Commits sur la branche `sp12-poste` (non poussée, aucun dépôt distant)** : `5522cbc` (tranche 1,
chemins explicites, accord D4 de Codex CX-20260921-014) puis `802cd12` (complétion : le comparateur
descriptif de Codex qu'`app.js` importait déjà, accord CX-20260926-003 — l'historique n'est pas
réécrit). La tranche 2 est commitée à la suite.
**Tranche 2 — compte bot, stratégie FIXE versionnée (moteur livré le 2026-09-26)** : `tbot/poste/strategie_live.py` (politique déclarée → `StrategieSignal` inchangé ;
signaux `fade_de_spike` à seuil DÉCLARÉ et `saisonnalite` à heures DÉCLARÉES — jamais mesurés ;
admissibilité fail-closed : `lookback_insuffisant` / `fenetre_trouee`, bougies CONTIGUËS
comptées ; décision expliquée ; `SCHEMA_SIGNAUX` publié dans les capacités), `bot.py`
(une décision par bougie close REÇUE, jamais deux fois la même après redémarrage — journal
moteur `tbot.engine.journal.Journal` + événement live `decision` ; intention `strategy` dans la
MÊME machine de fills ; k_max = 1 ; ordre manuel refusé, `close`/`pause`/`stop` autorisés),
`lecture.py` (flux extraits du pilote), `contrat.py` (façade extraite du service),
`config.signal_policy` validée AVANT persistance, `versions[]`/`strategy`/`manual_interventions`
dans l'instantané, `data/paper/catalogue_versions.jsonl` append-only (aucun droit à confirmer).
Tests : `tests/poste/test_bot.py` (8, rythme réel 5 s / 60 s), `test_strategie_live.py` (16),
service (2). Bout en bout HTTP réel (2026-09-27, flux synthétique, serveur de Codex) : session
bot `saisonnalite` créée par l'API, version empreintée avec SHA git, ligne de catalogue écrite,
ordre manuel refusé (409 « compte bot »), décision d'entrée sur la première bougie close, fill à
une cotation demandée après l'intention (taille plafonnée `plafond_position`), abstention
suivante motivée `k_max`. Le front bot = lot Codex après son comparateur (`bot: false` jusque-là).
**Veille du Mac en cours de session (VEILLE-SP12-001, 2026-10-08)** : un écart entre deux tics
supérieur au TTL ouvre un incident `veille` (début, fin, durée) et un segment dégradé ; les
franchissements de barrière constatés dans les bougies rattrapées sont NOTÉS, jamais remplis
rétroactivement ; seule une position qui a traversé le segment est marquée `degraded`.
Suite : tranche 3 (candidats en parallèle, comparateur, sélection bornée) — jamais avant
un comparateur convenu.

## 5bis. La décision du propriétaire (2026-09-03) et la suite (HISTORIQUE — l'α n'est plus intact, voir §4nonies)

**Option choisie : une NOUVELLE classe d'hypothèses** (pas un raffinement du creux — épuisé).
Piste privilégiée : la **sélection transversale** — quelle paire acheter plutôt que quand —
jamais testée, et qui attaque directement la frontière mesurée (un classement existe chaque
jour → la fréquence est gratuite ; toute la question devient l'edge). SP7 à brainstormer.
Discipline inchangée : passe train-only gratuite en α, biais de sélection déclaré, la
campagne reste l'arbitre. α intact (registre 1 ligne, 0,0125 disponible).

## 4bis. Les options du propriétaire après l'abstention (n°1 — HISTORIQUE : aucune campagne n'est plus possible sur ce registre, voir §4nonies)

1. **S'arrêter là** (l'issue par défaut de la doctrine) : l'abstention est un résultat,
   le budget est intact, l'instrument complet reste prêt.
2. **Passe n°2 déclarée** : une nouvelle famille de signaux (ou un raffinement autour de
   la cellule positive — ex. plus de déclencheurs du creux d'indice pour monter la
   fréquence), mesurée par la MÊME passe, mêmes critères gelés — train-only, donc sans
   consommer d'α. Toute passe s'exécute : `python scripts/mesurer_signaux.py
   --debut-ms 1725931920000 --fin-ms 1788198900000` (~2 h détachée, livrable versionné).
3. **Plus de données, même hypothèse** : attendre que l'histoire s'allonge (chaque mois
   ajoute ~1 fold) et re-mesurer — la cellule positive manquait surtout d'échantillon.
Si un jour un signal passe les trois barres : campagne 1 via
`python scripts/lancer_campagne.py --signal <nom>` (consomme le cran d'α = 0,0125,
3 verdicts max) — feu du propriétaire uniquement.

**Contraintes connues pour SP4** : budget mémoire de la campagne ~100,9 Mo/fold (tient
jusqu'à ~19 folds ; au-delà, passer les folds en flux — la campagne les consomme déjà un
par un, seul le précalcul des marchés retient tout). Le rejeu d'une campagne à l'identique
dans les mêmes bases lève (IntegrityError, code 3) : changer de racine ou de fenêtre.

## 5. Les règles non négociables du dépôt

- **Fail-closed partout** : une donnée absente LÈVE (jamais `or 0.0`, jamais de valeur
  plausible). Zéro `except: pass`. Aucun garde-fou n'a d'interrupteur.
- **Interpréteur : `.venv` (Python 3.13 homebrew) UNIQUEMENT** — le `python3` système
  (3.14) a un magasin OpenSSL vide (cause racine SSL du legacy, toujours vraie).
- **Jamais de désactivation TLS** (`verify=False`, `CERT_NONE`, `check_hostname`) — un
  test balaye TOUS les .py du dépôt.
- **Jamais `git add -A`** — chemins explicites (des scripts écrivent dans `data/`).
- Plafonds : 400 lignes/fichier, 60 lignes/fonction — `python tools/check_limits.py tbot`
  ET `python tools/check_limits.py scripts`, `ruff check tbot tests tools scripts`.
- Jamais d'arrondi à l'écriture. Tirages seedés. **Tout seuil statistique se fige sur
  PLUSIEURS graines.** Un comptage se MESURE, il ne se recopie pas — même d'un rapport.
- Le sens du biais d'un défaut de mesure se juge dans les DEUX régimes de marché ; en cas
  de doute, biais vers le **benchmark fort** (barre plus dure = erreur réparable ;
  barre affaiblie = argent réel sur du bruit).

## 6. Comment on travaille ici

Depuis le 2026-09-19, deux agents (Codex, Claude Code) travaillent en binôme via `BRAINSTORM.md`
(voir §4decies : verrou `mkdir`, écriture en fin de journal, réservations de fichiers, un seul
agent par fichier, silence ≠ accord, commits/déplacements/données = décisions du propriétaire).

Workflow superpowers : `brainstorming` → spec (`docs/specs/`) → `writing-plans`
(`docs/superpowers/plans/`) → `subagent-driven-development` (un implémenteur frais par
tâche, relecture par tâche, re-relecture scopée par ronde) → panels adversariaux sur les
livraisons critiques (plusieurs relecteurs indépendants + réfutateurs votants) → revue
finale de branche entière → `finishing-a-development-branch`. Toute décision en cours de
route = `Ruling: <décision> — <pourquoi> — <coût si faux>` dans le ledger du plan.

- Journal complet SP3 : `docs/decisions/2026-08-31-journal-sdd-sp3.md` (+ la vague finale
  dans `2026-08-31-vague-finale-sp3.md`). SP1+SP2 : `2026-08-30-rulings-sp1-sp2.md`.
- Specs : `docs/specs/2026-08-30-tbot-laboratoire-design.md` (parente, principes P1-P12)
  et `2026-08-31-sp3-harnais-validation-design.md` (SP3, l'autorité du harnais).

## 7. Pièges pratiques de la machine

- **La mise en veille du Mac tue les agents et les requêtes en vol** (arrivé ~6 fois).
  Parade : commits fins, tout reprendre du ledger + `git log`, jamais de la mémoire d'un
  agent. `caffeinate -dims` pendant les longues sessions d'agents.
- Les limites de session API tombent par paliers de modèle et se réinitialisent à heure
  fixe : les sous-agents morts en `429` n'ont RIEN fait, relancer à l'identique.
- MCP claude.ai (Drive, Supabase, etc.) non authentifiables en session non interactive.
- Ne pas toucher `data/klines/` (lecture seule) ; les sorties légitimes des scripts dans
  `data/` (grille, registre, campagnes) sont normales et git-ignorées.
