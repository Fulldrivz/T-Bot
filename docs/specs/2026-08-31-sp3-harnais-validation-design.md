# SP3 — Le harnais de validation — Spécification

**Date :** 2026-08-31
**Statut :** design corrigé après attaque adversariale, en attente de relecture
**Spec parente :** `docs/specs/2026-08-30-tbot-laboratoire-design.md` (§7 et §8, que ce document
remplace et précise)
**Base :** 5 lentilles d'attaque indépendantes sur le design initial — **5 verdicts « design à
corriger » sur 5**, 9 constats bloquants et 12 importants, tous mesurés sur les données réelles.

---

## 1. Pourquoi ce document existe

Le design initial de SP3, présenté et approuvé en conversation, a été soumis à cinq attaques
indépendantes avant d'être figé. Le verdict est sans appel et tient en une phrase :

> Le design est structurellement capable de délivrer un verdict « passe » sur du bruit : quatre
> défauts indépendants poussent tous dans le même sens — un IC 5,7× trop étroit, un univers
> choisi avec +15,3 %/an d'information du futur, un fill d'une barre en avance qui offre 10,2 %
> du plancher de coût, et une porte d'acceptation dont le benchmark contraignant (le cash) est
> absent — de sorte que la seule chose que SP3 existe pour rendre impossible, une preuve d'edge
> qui n'en est pas une, est exactement ce qu'il produirait s'il était lancé tel quel.

Ce document est le design corrigé. Chaque décision porte la mesure qui la justifie.

---

## 2. Les deux décisions prises par le propriétaire du projet

### 2.1 Le critère d'acceptation

Le critère initial — « battre le buy-and-hold » — s'est révélé simultanément **trop facile** et
**impossible**, mesuré sur la fenêtre de test :

```
buy-and-hold équipondéré .... −69,7 à −78,4 %   (0 paire positive sur 60, drawdown −86,6 %)
buy-and-hold BTC ............ −22,1 %
toujours en cash ............   0,0 %
```

Un bot à **−10 %** battait deux des trois benchmarks et ouvrait l'autorisation de capital réel,
alors que ne rien faire rend 0 %. Et dans l'autre sens, prouver statistiquement un excédent de
+20 points/an contre BTC demande **105 ans** de données ; contre le B&H équipondéré, **165 ans**.

**Décision retenue :** la porte exige les **quatre baselines simultanément**, cash inclus
(§7 ci-dessous), **plus** un rendement absolu net strictement positif. La contrainte qui mord
devient le cash, c'est-à-dire « PnL net > 0 », dont l'effet minimal détectable est de **16,0 %/an**
à K = 3 — décidable. « Battre BTC » est conservé comme **seuil économique en point-estimé**,
explicitement déclaré **non testé statistiquement**.

### 2.2 Le plafond de fréquence

**Décision retenue :** le plafond de 150 trades/an du §1.4 de la spec parente **ne s'applique
qu'au réel**. Le backtest tourne sans bride.

Justification mesurée : sous plafond, la campagne produit 246 trades et **5 variantes sur 8
n'ont aucune puissance** ; à 1 h l'edge requis dépasse **116 % du mouvement médian disponible**,
tandis qu'à 12 h et 3 j où l'edge est plausible il n'y a pas assez de trades pour le détecter —
une inversion structurelle. Sans plafond : 3 000 à 57 600 trades par variante, puissance
suffisante partout.

**À assumer par écrit, et assumé ici :** la campagne mesure un régime de fréquence supérieur à
celui du déploiement. Ce qui est conservé du §1.4 est sa conclusion vraie — **l'edge brut par
trade doit dépasser 0,27 %** — et le drag de frais reste intégralement facturé dans le PnL net.
Le plafond redevient ce qu'il est : une contrainte de dimensionnement en réel, pas une loi de marché.

---

## 3. Ce qui manque au moteur et doit être construit

L'attaque a établi que **trois briques nécessaires n'existent pas**. Elles sont du périmètre SP3.

### 3.1 Les sorties sur barrière (bloquant)

`record_exit` n'est aujourd'hui atteignable que par `time_stop` et par la fermeture de fin de
segment. `grep` de `tp_pct|sl_pct|barriere` dans `tbot/` : **0 occurrence hors docstrings**. Les
variantes et la baseline « long aléatoire » sont donc non produisibles.

**Contrat :** les barrières sont déclarées à l'ouverture et évaluées **par le moteur**, jamais par
la stratégie. Évaluation **intrabarre sur (low, high)**, fill **au prix de la barrière**.
Convention gelée : **le SL est prioritaire** quand les deux barrières sont touchées dans la même
bougie. L'écart mesuré entre les deux conventions est de **0,001 point de pourcentage** sur le PnL
moyen — le choix est gratuit, mais il doit être écrit pour ne pas être renégocié après coup.

### 3.2 L'isolation par fold (bloquant)

`_ouvrir` passe `equity=ledger.cash()`, et `cash()` somme **tous** les trades du `run_id` sans
borne de fold. Mesure sur six folds disjoints perdants : 1000 → 941,07 → 885,62 → 833,43 →
784,32 → 738,10 → **694,61**, soit **−26,2 % de taille de position** entre le fold 0 et le fold 5.
Ce n'est plus du walk-forward.

**Contrat :** un `Ledger` **et** un `Journal` neufs par triplet (paire, fold, variante).
Effet de bord bénéfique : `cash()` est un scan Python linéaire à 0,57 µs/trade, donc un ledger
mutualisé sur ~10⁶ trades coûterait **~79 h** à lui seul.

### 3.3 L'unicité des identifiants (bloquant)

`_decision_id` ne porte pas la variante : collision garantie entre variantes du même fold, donc
`IntegrityError`. Et la ligne `entry` du journal est écrite **avant** `record_entry`, donc l'échec
laisse **2 lignes de journal pour 1 trade de ledger** — le mode de divergence exact du système
précédent. Le `Journal` n'a par ailleurs **aucun index unique**.

**Contrat :** `run_id = f"{pair}:{fold}:{horizon}:{schema}:{spread_bps}"`, découlant de §3.2 ;
`UNIQUE INDEX ON decisions(run_id, decision_id, action)` ; ledger et journal écrits dans une
transaction commune, ou l'ordre inversé.

---

## 4. L'univers, reconstruit par fold

Le tri par liquidité **d'aujourd'hui** appliqué à 24 mois de données est un look-ahead de
sélection, **mesuré** : univers ex-ante (top-20 par volume à la fin du train) **−8,086 %/mois**
contre univers post-hoc **−6,893 %/mois**, soit une prime de sélection de **+1,192 %/mois =
+15,3 %/an**, t = 1,99, positive sur 16 folds sur 20 (test des signes p = 0,0118). C'est un
plancher : la mesure porte sur 60 paires déjà pré-filtrées, le design en trie 60 parmi ~450.

**Contrat :** l'univers est **reconstruit à chaque fold**, sur le volume quote des **30 derniers
jours du train**. Les baselines sont recalculées sur l'univers du fold. Aucune information
postérieure à la fin du train n'entre dans la sélection.

**Approvisionnement du volume :** par klines **journalières** (`interval=1d`), une requête par
paire pour 24 mois. Cela évite d'ajouter une colonne aux 60,9 M de bougies déjà téléchargées.

**Plancher de volatilité :** porté de 0,15 %/h à **0,20 %/h**, et **calculé dans le train du
fold**. Le seuil initial était inerte : le minimum mesuré est 0,481 %/h (BTC) sur l'ensemble, et
0,331 %/h sur la pire fenêtre de train. La liste `STABLES` est conservée en premier passage, pour
éviter de télécharger une stablecoin avant de découvrir qu'elle est plate.

---

## 5. Le walk-forward corrigé

```
train 90 j  →  embargo = horizon + 1 barre  →  test 30 j  →  glissement 30 j
```

**14 folds, 420 jours de test.** L'étendue mesurée est de 720,2 jours, dont les **180 derniers
sont scellés en tranche de réserve** (§9) et retirés du walk-forward. Il reste 540,2 jours, donc
`floor((540,2 − 123)/30) + 1 = 14`.

Le chiffre de 20 folds / 600 jours, obtenu sur l'étendue complète, **n'est pas disponible** : la
tranche de réserve est le prix à payer pour qu'une seconde classe d'hypothèses reste évaluable un
jour sur des données jamais vues. Ce coût est assumé et chiffré ici plutôt que découvert plus tard :
**30 % de folds en moins**, et un effet minimal détectable dégradé d'un facteur `sqrt(20/14) = 1,20`.

**Embargo par variante**, et non fixe : la valeur minimale correcte est `horizon + 1 barre`. À 3
jours d'horizon, un embargo de 3 jours est court d'une barre. Un embargo variable rend jusqu'à
2,96 jours par fold aux horizons courts.

**Fenêtre unique et déclarée :** les paires n'ont pas toutes 20 folds — 15 pour les plus récentes,
20 pour BTC et ETH. Une paire courte pèserait **1,33× moins** dans le pool, en silence, ce qui
casse l'argument de neutralisation du biais de survie du §5.6 de la spec parente (il ne tient que
si stratégie et benchmark portent sur la **même** fenêtre). **Contrat :** un seul passage de
20 folds sur une fenêtre commune ; `DataQualityReport` contrôle `debut_ms`/`fin_ms` attendus ;
la règle de pondération est déclarée.

**Débordement interdit :** 10,00 % des entrées du test à 3 jours sortent après la fin du test.
Tout trade encore ouvert à la dernière barre du test est fermé d'office à cette barre.

---

## 6. Les fills, les bougies mortes, le dimensionnement

### 6.1 Fill à l'ouverture suivante (important)

Remplir à `vue.now.close` est un look-ahead d'une barre. Part **directionnelle** mesurée :
−0,01376 %/barre en moyenne, soit **0,0275 % par aller-retour = 10,2 % du plancher de coût**,
offert gratuitement à la stratégie.

**Contrat :** entrée et sortie remplies à `open[i+1]`. Un test échoue si un prix de fill est lu
sur la barre de décision.

### 6.2 Les bougies sans transaction (important)

**16,73 %** des 60,9 M de bougies ont `volume == 0` — BNT 47,44 %, ARK 39,77 % — par séries
allant jusqu'à **79 minutes consécutives**. `segmenter` en détecte **zéro** : 60 segments pour
60 paires. C'est le mécanisme de la position TUT tenue 21,7 jours sans une cotation, reproduit à
l'échelle de l'heure.

**Contrat :** une bougie sans transaction est une bougie **absente** au sens du contrat de
`Segment`. Entrée **et** sortie y sont interdites. Le taux est remonté par `DataQualityReport` et
devient bloquant au-delà d'un seuil déclaré.

### 6.3 Le dimensionnement (important)

`open_notional=0.0` est codé en dur dans `_ouvrir` : le plafond portefeuille de 75 % n'est
**jamais** opposant. Et le plafond de 25 % mord sur toute la grille — notionnel **250,00 invariant**
pour un SL de 1 %, 2 %, 3 % **et** 5 %. La stratégie déploie 25 % du capital, le buy-and-hold 100 % :
la comparaison est faussée d'un facteur 4. Le `Ledger` ne stocke par ailleurs **aucun notionnel**,
donc la normalisation exigée par le §9.3.2 de la spec parente n'est pas calculable.

**Contrat :** le vrai `open_notional` est propagé ; les baselines passent par un chemin dédié
**sans** `position_size` ; le verdict est rendu **en pourcentage du notionnel déployé des deux
côtés**, et le notionnel est stocké dans le ledger.

---

## 7. Les quatre baselines et la porte d'acceptation

### 7.1 Les quatre lignes

Produites **avant** toute stratégie, par le **même moteur** et le **même modèle de coûts** :

1. **Buy-and-hold équipondéré** de l'univers du fold, **rebalancé mensuellement à chaque fold**,
   les coûts de rebalancement facturés. Sans rebalancement, un B&H équipondéré dérive vers une
   concentration sur les gagnants et cesse d'être équipondéré.
2. **Buy-and-hold BTC/USDT.**
3. **Long aléatoire** sous les mêmes barrières, au même nombre de trades, instants tirés
   uniformément sur la fenêtre de test.
4. **Toujours en cash** — rendement 0 %, aucun coût, par construction.

### 7.2 La statistique de décision

La statistique n'est plus le PnL par trade mais l'**excédent journalier** :

```
d_t = r_bot,t − r_benchmark,t
```

série **journalière d'équity totale, cash inclus**, les deux jambes nettes de coûts. Tout
l'appareil statistique s'applique à `d_t`.

### 7.3 Le bloc bootstrap

Le bloc était sous-spécifié sur la dimension qui décide. La corrélation croisée **journalière**
mesurée entre paires est de **0,526** — et non le 0,189 de l'audit, qui était un rho **1 minute**.
Si un bloc valait un couple (paire, jour), le nombre effectif de séries serait
`60 / (1 + 59 × 0,526) = 1,87 sur 60`, et l'intervalle de confiance serait **5,7× trop étroit**,
sur le chiffre exact qui autorise l'engagement d'argent réel.

**Contrat :** un bloc est **un jour calendaire, toutes paires ouvertes ce jour-là, tiré comme une
unité indivisible**. Longueur de bloc = `max(1 jour, horizon + embargo)` — l'ICC intra-jour mesuré
est de 0,087 à 12 h et 0,235 à 3 j. 20 000 tirages, IC 95 % réel.

**Test bloquant :** couverture vérifiée sur données synthétiques à rho connu, exigée à 95 % ± 2 points.

### 7.4 La porte

La porte exige **les quatre conditions simultanément** (test intersection-union — exiger les
quatre en conjonction **ne demande aucune correction de multiplicité**, et l'écrire évite une
sur-correction), **plus** :

- rendement absolu **net > 0**
- borne basse unilatérale de `moyenne(d_t) > 0` contre **chacune** des quatre baselines
- **seuil économique** : `somme(d_t)` contre BTC **strictement positive sur la fenêtre de test
  agrégée**, en point-estimé, **déclaré non testé statistiquement**. C'est un rendement cumulé
  net de coûts, pas un ratio ajusté du risque : le quadrant ambigu est déjà tranché ci-dessous,
  et empiler une seconde métrique ne ferait qu'offrir un second chemin de sortie.

Le quadrant ambigu — « +2 % avec 3 % de drawdown contre +5 % avec 60 % de drawdown » — est
**pré-tranché ici** : il **ne passe pas** le palier 1 et retourne en recherche.

### 7.5 Le seuil, unique

La spec parente contenait deux seuils contradictoires : « borne basse de l'IC95 > 0 » (α = 5 %)
**et** « seuil corrigé §7.4 » (α = 0,625 %). À n = 80 et σ = 1,341 %/trade, cela fait
**0,294 %/trade contre 0,410 %/trade**, soit **39 % d'edge exigé d'écart**, au choix de l'exécutant.

**Contrat :** une seule porte, une seule fonction dont la signature **exige** `alpha`. Le mot
« IC95 » disparaît du critère.

Le critère « edge **médian** ≥ 0,5 % » du palier 2 est également retiré : sous un schéma 2:1, la
médiane vaut le SL tant que le taux de TP est sous 50 % — médiane mesurée **−1,25 %** à 12 h.
Exiger +0,5 % de médiane revient à exiger un winrate > 50 %, soit 8 points au-dessus du breakeven,
ce que le principe P10 interdit. Il devient : **edge moyen net ≥ 0,5 %/trade, borne basse
unilatérale > 0,3 %**. La médiane et le winrate restent descriptifs.

### 7.6 Le test de concentration, remplacé

Le seuil à 25 % est inerte là où il devrait mordre et bruyant ailleurs : sous barrières le gain
est plafonné, la part attendue du meilleur trade à n = 80 est de 5,3 à 15,0 %, donc le seuil ne
mord que sous n ≈ 10 ; mais à edge réel exactement au seuil il rejette à tort **15,1 à 20,3 %**
des runs, et **à n = 80 il rejette 57 à 73 % des stratégies réellement rentables**. Appliqué par
jour — le vrai mode de panne du système précédent, 106 entrées le même jour — il rejette 61 à 100 %.

**Contrat :** remplacé par un **jackknife de bloc**. La borne basse doit rester > 0 (a) sur
l'échantillon complet, (b) après retrait du bloc le plus favorable, (c) après retrait des
`ceil(0,05 × B)` blocs les plus favorables. Coût mesuré : **5 à 11 points de puissance**.

---

## 8. La grille, et pourquoi elle n'est pas encore gelée

Le design initial gelait 4 horizons × 2 schémas de barrières. **La mesure montre que l'axe des
horizons ne discrimine presque pas** : la part de sorties au time-stop est de 61,7 % à 1 h,
22,0 % à 4 h, 5,2 % à 12 h et **0,1 % à 3 j** ; entre 12 h et 3 j, seuls **5 % des trades**
diffèrent (455,7 contre 448,0 par 30 jours). À l'inverse, **l'échelle de barrière** — retirée du
design initial au motif qu'elle serait « déjà couverte par les horizons » — fait passer de
**448,0 à 110,5 trades par 30 jours** à horizon fixe.

Deux contraintes de la spec parente entrent par ailleurs en collision, et personne ne l'avait vu :

```
§7.6  TP ≥ 2 %                     (breakeven indéfendable en dessous)
§7.6  SL ≥ 2 × bruit p75 de l'horizon
      → p75 |r| = 1,362 % à 1 h, 2,731 % à 4 h, 4,731 % à 12 h
      → SL ≥ 2,72 % à 1 h, 5,46 % à 4 h, 9,46 % à 12 h
      → sous un rapport 2:1, TP ≥ 5,4 % / 10,9 % / 18,9 %
```

Un TP de 18,9 % à 12 h effondre le nombre de trades. **Ces deux contraintes sont incompatibles
telles qu'écrites.**

**Contrat : la grille n'est pas gelée par raisonnement, elle est gelée par mesure.** La première
tâche de SP3 est une **passe de paramétrisation bornée**, exécutée sur les données réelles, qui
produit pour chaque combinaison (horizon, échelle, rapport) admissible :

- le nombre de trades attendu par variante et par fold
- l'effet minimal détectable au niveau α retenu
- le respect ou non des deux contraintes du §7.6, et lequel des deux doit être assoupli
- le taux de sorties au time-stop, qui mesure si l'horizon discrimine réellement

**La grille retenue est alors gelée, avec son hash, avant la première campagne.** Cible : **4 à 6
variantes** sur les axes qui discriminent réellement.

**Multiplicité :** l'outil primaire est le **Reality Check de White en version pas-à-pas
Romano-Wolf**, qui réutilise exactement le block bootstrap du §7.3 — on rééchantillonne les mêmes
jours pour toutes les variantes et le benchmark simultanément — absorbe la corrélation sans
l'estimer, et teste l'hypothèse correcte `max_v E[d_t,v] ≤ 0`. Le rho inter-variantes mesuré est
de **0,695**, soit 1,77 à 4,49 tests effectifs : Bonferroni y donne un FWER réel de 2,89 % au lieu
de 5 %. Bonferroni est **conservé comme repli documenté** — conservateur, jamais trompeur.

**Les paramètres non gelés sont interdits.** La spec parente laissait `lookback`, `n_positions` et
`spread_max_bps` libres, sans les compter. Pour chacun : soit une valeur fixée a priori et
justifiée, soit une règle déterministe exécutée **dans le train** de chaque fold sans intervention
humaine. Tout paramètre qui n'est ni l'un ni l'autre **multiplie la grille**.

---

## 9. La conduite si aucune variante ne passe

C'est l'issue la plus probable au vu des chiffres, et elle doit être écrite **avant** de connaître
le résultat — sinon la tentation d'une neuvième variante devient irrésistible, et c'est ainsi
qu'un laboratoire honnête devient un générateur de faux positifs.

**« 0 sur N » est un résultat final**, consigné avec `run_id`, SHA git et hash de grille. **Aucune
variante supplémentaire n'est jamais évaluée sur les mêmes données.** Trois continuations
légitimes, et trois seulement :

1. **Plus de données**, avec la **même** grille.
2. **Une nouvelle classe d'hypothèses**, évaluée sur une **tranche de réserve scellée aujourd'hui** —
   concrètement, les **6 derniers mois sont exclus du walk-forward dès maintenant** et ne seront
   ouverts qu'une seule fois.
3. **Arrêt sans argent réel**, qui est l'**issue par défaut**.

**Budget de multiplicité inter-campagnes :** trois campagnes à FWER 5 % font **14,3 %** global, soit
une chance sur sept d'engager de l'argent sur du bruit. Le budget est `α_c = 5 % × 2^(−c)`, dont la
somme reste sous 5 % quel que soit le nombre de campagnes, tenu dans un **registre append-only**
(grille gelée, hash des données, α consommé, verdict). Le lanceur **lit** ce registre et **refuse**
de produire un verdict si la grille exécutée ne correspond pas au hash enregistré. Une règle en
markdown n'est pas contraignante ; un registre lu par le code l'est.

---

## 10. Le budget de calcul

Le coût de la campagne est aujourd'hui indéterminé **entre 18 minutes et 38,9 heures**, et le
goulot est le `commit()` par ligne du `Journal` : **300,0 µs/ligne contre 1,4 µs en batch, soit un
facteur 214**.

**Contrat :** une transaction par fold ; une ligne de journal par **intent émis**, jamais par barre
balayée.

Deux chiffres du design initial étaient faux et sont corrigés ici : l'empreinte est de **543 Mo
par paire** et non 210 — le DataFrame **et** la liste de `Candle` coexistent dans
`KlineStore.lire()` — et `slots=True` ne rend que **8,8 %**, les flottants boxés dominant.
La matérialisation des `Candle` représente **95 % du coût de chargement** (1,211 s sur 1,28 s).
`slots=True` est conservé parce qu'il est gratuit, mais le vrai levier est de **garder la paire en
colonnes numpy** : gain mesuré **×10,9 en mémoire**.

**Déclaration ex ante obligatoire :** avant chaque run, le lanceur imprime, pour chaque variante,
l'effet minimal détectable au niveau α retenu et à la taille d'échantillon attendue, **en regard de
l'edge requis pour battre chaque benchmark**. Une variante dont la porte statistique dépasse la
porte économique est marquée **sous-puissante** dans le rapport — pas retirée, ce serait modifier
la grille — et son échec ne devra **jamais** être lu comme une absence d'edge.

---

## 11. Ce que SP3 ne fait pas

Aucune stratégie apprise, aucun ML, aucun dashboard, aucun ordre réel. **La stratégie S1 reste
SP4.** SP3 livre l'instrument, les quatre baselines et la grille gelée par mesure — sans quoi une
stratégie n'a rien contre quoi être jugée.

---

## 12. Critère de fin de lot

- [ ] Les trois briques manquantes du §3 sont construites et testées : sorties sur barrière,
      isolation par fold, unicité des identifiants
- [ ] Le fill à `open[i+1]` est en place, avec le test qui échoue sur un fill lu à la barre de décision
- [ ] Les bougies à volume nul sont traitées comme absentes, taux remonté et bloquant
- [ ] L'univers est reconstruit par fold sur le volume du train, sans information postérieure
- [ ] Le block bootstrap passe le test de couverture à 95 % ± 2 points sur données synthétiques
- [ ] Les quatre baselines sont produites par le même moteur, et réconciliées entre elles
- [ ] La passe de paramétrisation a produit son tableau, et la grille est gelée avec son hash
- [ ] Le registre de multiplicité existe, est lu par le lanceur, et refuse un verdict hors grille
- [ ] La déclaration ex ante des effets minimaux détectables est imprimée avant tout run
- [ ] La tranche de réserve — 6 derniers mois — est scellée et exclue du walk-forward
