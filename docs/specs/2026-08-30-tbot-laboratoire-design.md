# T-Bot — Spécification de conception

**Date :** 2026-08-30
**Statut :** design validé, en attente de relecture avant plan d'implémentation
**Base factuelle :** audit adversarial du bot legacy `trading-bot-kernel-v2-refactor-core`
(13 agents, 6 angles d'audit + 6 réfutations indépendantes + synthèse)

---

## 1. Objectif et contraintes

### 1.1 Objectif

Construire un système capable de **prouver ou réfuter statistiquement l'existence d'un edge net
de coûts** sur les paires crypto USDT de Binance, puis — et seulement si la preuve est obtenue —
d'exécuter cette stratégie en argent réel.

T-Bot est **un instrument de mesure qui, accessoirement, sait trader**. Cette inversion par
rapport au legacy est le projet tout entier.

### 1.2 Contraintes fixées par l'utilisateur

| Contrainte | Valeur | Conséquence |
|---|---|---|
| Capital réel visé | 100 – 500 € | MIN_NOTIONAL 5 USDT → 3 à 5 positions max, ≥ 20 € par position, **aucune sortie partielle** |
| Critère de passage en réel | Battre le buy-and-hold, en walk-forward, net de coûts | Le benchmark est un participant du backtest, pas une note de bas de page |
| Ordre de construction | Le laboratoire avant la stratégie | Rien ne « tourne » avant que l'instrument de mesure soit testé |
| Horizon de détention | **Décidé par la mesure**, pas a priori | Grille de 8 variantes pré-déclarées, correction de multiplicité intégrée |

### 1.3 Le plancher de coût, mesuré

```
Frais Binance spot VIP0 ........ 0,1000 %/côté  (maker = taker, aucun gain maker)
Aller-retour ................... 0,2000 %
Demi-spread médian mesuré ...... 0,0252 %/côté → 0,0504 % AR
────────────────────────────────────────────────────────────
PLANCHER TOTAL ................. 0,2504 %      (retenu : 0,27 %)
Queue p90 ...................... 0,3666 % AR
```

Le coût n'est pas uniforme : de 0,213 % (XPL) à 0,338 % (HOME) selon la paire.
**Filtrer sur le p90 du spread, jamais sur la moyenne.**

### 1.4 La loi du drag

```
drag_annuel = N_trades_par_an × fraction_du_capital_par_trade × 0,27 %
```

| Rythme | Drag annuel |
|---|---|
| Legacy sur ses jours actifs (106 entrées/jour, f = 0,34) | ~2 400 % — 9,7 % du capital **par jour** |
| 3 trades/jour, f = 0,25 | 50,6 % |
| 1 trade / 2 jours, f = 0,25 | **8,4 %** |

**Plafond de conception : 120 à 150 trades par an en réel.** Toute tentative d'accélérer la
preuve en augmentant la fréquence détruit mécaniquement l'edge qu'elle cherche à mesurer.

---

## 2. Ce que l'audit a établi (résumé chiffré)

Ces faits ont survécu à une réfutation adversariale indépendante. Ils justifient chaque
décision d'architecture qui suit.

### 2.1 Le legacy n'a aucun edge démontrable

```
PnL brut sans frais ............................ +35,2023 USDT
PnL affiché par le bot (frais VENTE seulement) . +19,2232 USDT   ← ment d'un facteur 5,86
Frais d'ACHAT jamais déduits ...................  15,9439 USDT
PnL net des DEUX côtés .........................  +3,2794 USDT   sur 15 943,88 de notionnel

Bootstrap 20 000 tirages : IC95 = [−53,43 ; +57,01] · t = 0,116 · P(≤0) = 43,5 %
Profit factor = 1,052
```

Le zéro est au centre de l'intervalle. **La question de l'edge n'a jamais été posée dans des
conditions où elle pouvait recevoir une réponse.**

### 2.2 Le « +1,16 % » est un artefact

99,2 % viennent d'un seul trade (TUT/USDT), entré le 04/08 pour 1,52 USDT de notionnel, sorti
le 26/08 pour +1,1529 USDT. **Zéro tick de marché entre les deux dates** : la position a été
détenue 21,7 jours sans une seule observation de prix ni stop exécutable. Le dénominateur
« 100,00 » vient d'un reset manuel du capital, pas du marché.

### 2.3 L'échantillon est d'une journée, pas de 41

- 11 jours calendaires contiennent des ticks, sur une fenêtre de 42.
- **106 des 158 entrées ont eu lieu le seul 2026-07-16.** Zéro entrée après le 04/08.
- 73 % du jeu de données labellisé vient de ce même jour.
- Après correction de corrélation entre paires (rho = 0,189) : **~20 jours-paires effectifs**.
- Plus long segment continu du dataset : **5,06 heures**. Ce dataset ne peut pas tester un
  horizon supérieur à 4 h.

### 2.4 Le carnet d'ordres était mort-né

```python
# orderbook_depth.py:192
pair = payload.get('s')   # ce champ n'existe pas dans le flux @depth5@100ms
if not pair: return       # 100 % des messages jetés, silencieusement
```

Le flux `@depth{5,10,20}@{100,1000}ms` ne contient que `lastUpdateId`/`bids`/`asks`.
Le flux qui porte `s` (`@depth` diff) utilise `b`/`a`, pas `bids`/`asks`. **Aucun message
Binance ne peut satisfaire les deux conditions.** `depth_pressure` est NULL sur 938 606
lignes sur 938 606 — soit 100 %.

Le `return` ne levant pas d'exception : `last_error = None`, `connected = True`, pendant
41 jours. Les trois détecteurs de santé faisaient tous confiance à ce booléen :

- `startup_preflight_check.py:37` : `connected or (ds is not None)` — le `or` neutralise le test
- `self_healing_streams.py:95` : déclenche sur `connected`, qui valait `True`
- `bot_health_monitor.py:105` : `age = _finite(depth.get('age_ms'), 0.0)` → carnet vide =
  âge 0 ms = « parfaitement frais » = entrée autorisée

### 2.5 Le problème SSL, cause réelle

Ce n'était pas une interception TLS (l'émetteur était `GeoTrust TLS RSA CA G1`, chaîne Binance
authentique). C'est le magasin de certificats OpenSSL **vide** du build framework Python 3.14.
Vérifié sur cette machine le 2026-08-30 :

```
python3 (3.14.4)        cafile = None                              STORE_OK = False
homebrew python3.13.5   cafile = /opt/homebrew/etc/openssl@3/...   STORE_OK = True
```

Le correctif `certifi` existait déjà dans le code, mais `ssl_stream_hardener.py:25` posait
`BOT_WS_SSL_VERIFY=0` **inconditionnellement au démarrage**, court-circuitant le correctif
pour masquer le symptôme.

### 2.6 L'état du code

```
235 modules .py, 31 591 lignes, créés en 15 jours (114 fichiers le seul 17 juillet)
classe Bot ................. 4 234 lignes, 154 méthodes
_open_position() ........... 749 lignes, 71 try, 40 « qty *= »
imports de bot.py .......... 150 modules locaux, dont 146 sous try/except
handlers d'exception ....... 967, dont 403 en « except: pass », 93,7 % sans aucun log
autorité sur la taille ..... 27 modules définissent size_multiplier(), 18 chaînés
tests ...................... 0 import pytest/unittest, 3 asserts au total
max_positions en config .... 1        positions simultanées observées : jusqu'à 55
capital ..................... a basculé 5 fois entre 100 et 10 000 USDT dans le même ledger
```

### 2.7 Deux découvertes qui économisent des semaines

**Le regret de sortie est sous le coût.** Médian 0,0143 %, moyen 0,1721 %, contre un plancher
de 0,27 %. 137 des 158 sorties sont sous le seuil.
→ **Ne pas investir une ligne dans les trailing stops, les sorties partielles ou l'optimisation
des sorties.** Sept modules du legacy s'en occupaient. Le problème n'a jamais été là.

**Aucun rejet n'a jamais été journalisé** : 158 décisions enregistrées, 158 entrées, zéro rejet.
Donc aucune contrefactuelle, donc la sélectivité du filtre est immesurable.

---

## 3. Principes d'architecture non négociables

Chaque principe répond à un mode de panne mesuré du legacy.

| # | Principe | Panne qu'il rend impossible |
|---|---|---|
| P1 | **Une donnée absente n'est pas additionnable.** `Reading(value, source, age_ms)` où `value=None` interdit l'arithmétique. Zéro `or 0.0`, zéro `_finite(x, 0.0)`. | 829 sites `_finite()`, 247 `or 0.0`, et trois conventions incompatibles pour la même donnée absente (0.0 / 0.5 / exclusion) |
| P2 | **Fail-closed, sans interrupteur configurable.** Donnée absente → taille = 0. Jamais de valeur de repli. | `min_depth_quote = 10 000` en repli, qui a produit les entrées à 3 400 USDT |
| P3 | **Zéro `except: pass`**, vérifié par lint bloquant en CI. Tout `except` relance, journalise avec un compteur nommé, ou bascule un état de dégradation explicite. | 403 `except: pass` ; l'écriture des features elle-même était en `except: pass` |
| P4 | **La santé se mesure en « messages parsés ET acceptés depuis 60 s > 0 »**, jamais en `connected`. Un taux de rejet de 100 % dans un parseur est une alerte fatale. | 41 jours de flux vide avec `connected = True` |
| P5 | **Quorum déclaré.** Si l'ensemble des capteurs présents diffère de celui du backtest qui a validé l'edge, la décision est **refusée**, jamais repondérée. | `contributions['orderbook'] = 0.5` sur 158/158 avec son poids maintenu au dénominateur |
| P6 | **Une seule source de vérité comptable.** Les vues dérivées se calculent à la lecture. Jamais d'arrondi à l'écriture. | 4 sommes de PnL divergentes ; `f"{pnl:.2f}"` faisant disparaître 23,6 % des sorties dans du bruit à 0,00 |
| P7 | **Chaque ligne porte `run_id` + `capital_base` + `fee_bps` + `spread_bps_at_fill` + `decision_id`.** Interdiction d'appender après un changement de capital ou de config. | Deux échelles de capital séparées d'un facteur 100 dans le même `trades.csv` |
| P8 | **Identifiant de décision explicite** propagé de l'intention au fill à la sortie. Aucun appariement heuristique nulle part. | Jointure LIFO par paire, 67,7 % des lignes exposées, 12 paires provablement mal appariées |
| P9 | **Le moteur ne donne pas accès aux données futures.** Le handler reçoit une vue en lecture seule bornée à `t`. Le look-ahead devient impossible, pas seulement interdit. | `random.shuffle()` avant le split 80/20 sur des ticks séparés de secondes |
| P10 | **Interdiction de l'accuracy et du winrate comme critère d'acceptation.** Métrique de décision nette de coûts uniquement. Le winrate n'est rapporté qu'à titre descriptif, à côté du ratio gain/perte. | Winrate 73,6 % pour −11,59 USDT ; régime `trend_up` à 74,6 % de winrate pour −15,43 USDT |
| P11 | **Plafonds durs vérifiés en CI** : aucun fichier > 400 lignes, aucune fonction > 60 lignes, graphe de dépendances acyclique. | Classe-dieu de 4 234 lignes, ≥ 4 cycles d'import |
| P12 | **Time-stop dur.** Une position dont la derniere bougie recue date de plus de **3 intervalles** (3 min en 1 m) est signalee non couverte ; au-dela de **15 intervalles** elle est fermee de force. Et toute position depassant **2x l horizon cible** declenche une alerte. | TUT détenue 21,7 jours sans une observation de prix — et c'est 99,2 % du résultat affiché |

---

## 4. Architecture

```
tbot/
├── data/          ingestion + intégrité       →  aucune série trouée ne passe en aval
├── core/          types, coûts, comptabilité  →  UNE seule fonction pnl_net()
├── engine/        replay event-driven         →  chronologie stricte, par segment
├── validation/    walk-forward + bootstrap    →  3 benchmarks obligatoires
├── strategy/      ≤ 5 paramètres              →  une seule à la fois, testable
└── live/          paper puis réel             →  réutilise engine/, zéro code dupliqué
```

**Règle structurante :** `live/` n'a pas son propre moteur. Le paper et le réel exécutent
exactement le même code de décision, de coût et de comptabilité que le backtest. Le legacy
avait deux chemins — c'est pourquoi ses backtests ne disaient rien de son comportement réel.

---

## 5. Section 1 — La couche de données

### 5.1 Problème résolu

11 jours exploitables → ~700. Et l'impossibilité structurelle de laisser passer un trou.

### 5.2 `klines_downloader`

- Endpoint `/api/v3/klines`, intervalle **1 minute**
- **24 mois** d'historique, ~**60 paires**
- Reprise sur interruption, respect du rate-limit (poids 2 par requête, 6 000/min)
- Stockage **Parquet partitionné** : `data/klines/{PAIR}/{YYYY}.parquet`

### 5.3 `integrity` — le contrat central

```
Une série trouée n'est JAMAIS réparée. Elle est découpée en Segments.

Segment = plage continue sans trou > tolérance (défaut : 2 bougies manquantes)
  → toute analyse s'exécute PAR SEGMENT
  → état de la stratégie réinitialisé au début de chaque segment
  → toute position ouverte fermée de force à la fin du segment
```

C'est ce qui empêche mécaniquement de fabriquer un trade traversant un blackout — la cause des
`label_120s = −2 192 %` du legacy et de son TUT/USDT détenu 21,7 jours à l'aveugle.

### 5.4 `DataQualityReport` — émis à chaque run, bloquant

Champs obligatoires : nombre de segments, heures continues totales, jours calendaires distincts,
taux de cotations dupliquées, nombre de labels rejetés pour cause de trou, couverture par paire.

**Hors plage attendue → le moteur refuse de produire un chiffre de performance.**
Pas un avertissement : un refus.

### 5.5 `spread_model` — l'incertitude devient un axe

Les klines historiques ne contiennent pas de bid/ask. Le spread est donc une **hypothèse
explicite**, jamais une constante enfouie :

```
Tout résultat est produit sur la grille  0 / 5 / 10 / 15 bps
→ la sortie n'est pas un nombre, c'est une COURBE DE FRAGILITÉ
```

Une stratégie gagnante seulement à 0 bps n'est pas fragile : elle est fausse, et la courbe le
montre d'un coup d'œil. Le legacy avait un forfait de 0,05 %/côté adossé à aucune mesure ; son
résultat basculait de +11,20 à −7,35 USDT selon l'hypothèse, invisiblement.

### 5.6 Biais de survie — déclaré et neutralisé

L'univers est constitué de paires **actuellement cotées** ayant ≥ 18 mois d'historique. C'est un
biais de survie, et il est **assumé explicitement** plutôt que masqué.

Il est neutralisé par construction du critère : **le benchmark buy-and-hold est calculé sur le
même univers et la même fenêtre que la stratégie.** Le biais gonfle les deux identiquement, donc
il s'annule dans la comparaison — qui est le seul chiffre sur lequel une décision est prise.
Les rendements absolus, eux, restent biaisés à la hausse et ne servent jamais de critère.

---

## 6. Section 2 — Le moteur et la comptabilité

### 6.1 Les quatre fonctions uniques

| Fonction | Règle |
|---|---|
| `round_trip_cost(pair, notional, spread_bps, fee_bps)` | **Aucun autre endroit du code ne calcule un coût.** |
| `pnl_net(entry_px, exit_px, qty, fee_rate, spread_bps)` | Déduit **les deux côtés**. Jamais d'arrondi à l'écriture. |
| `position_size(equity, entry, stop, max_portfolio_exposure)` | Fonction **pure**. Aucun `size_multiplier`, jamais. Plafond au niveau **portefeuille**, pas seulement par position. Uniquement des `min()`, jamais de `max()` dans un garde-fou. |
| `engine.replay(segment, strategy)` | Chronologie stricte, vue en lecture seule bornée à `t`. |

### 6.2 L'invariant comptable — testé, bloquant, à chaque cycle

```
somme(pnl_net des positions fermées) + valeur(positions ouvertes)
    ==  equity − capital_initial              à 1e-9 près

Violation → le moteur S'ARRÊTE.
```

C'est le test unique qui aurait attrapé les 15,94 USDT de frais manquants en cinq secondes
au lieu de 41 jours.

### 6.3 Le journal de décisions

**Chaque candidat évalué produit une ligne** — entré ou rejeté — avec sa raison structurée.
Le legacy n'a journalisé que des entrées (158/158), rendant la sélectivité de son filtre
définitivement immesurable. C'est aussi la seule façon de répondre un jour à « pourquoi
pas de trade ».

### 6.4 Tests

| Test | Ce qu'il aurait attrapé dans le legacy |
|---|---|
| Fixture de payload Binance authentique par parseur | Le carnet mort-né, **en 1 seconde** |
| Échec si un parseur produit zéro sortie sur la fixture | 41 jours de flux vide |
| Réconciliation comptable (§6.2) | Les 15,94 USDT de frais d'achat |
| Invariance : échec si variance nulle sur les 1 000 derniers échantillons | Les 7 features constantes sur 21 |
| Intégration : après un cycle, chaque table d'observabilité a ≥ 1 ligne | La table `events` à 0 ligne |
| CI : fichier ≤ 400 L, fonction ≤ 60 L, graphe acyclique | La classe-dieu de 4 234 lignes |
| Audit de lookahead sur les indicateurs repris du legacy | Non vérifié dans le legacy |

---

## 7. Section 3 — Le harnais de validation

### 7.1 Walk-forward purgé

```
Train 90 jours → embargo (= horizon max du label) → Test 30 jours
Glissement de 30 jours → ~21 folds sur 24 mois
```

L'embargo entre train et test évite la fuite par chevauchement de labels. Aucun paramètre
choisi sur des données servant ensuite à l'évaluer.

### 7.2 Block bootstrap par jour

Le bootstrap iid sous-estime massivement l'intervalle sur des trades groupés par session.
Le rééchantillonnage se fait **par bloc journalier**, 20 000 tirages.

**Correction obligatoire reprise du legacy :** son `bootstrap_ci` utilise `q_low=0.05 /
q_high=0.95`, ce qui est un **IC à 90 %**, pas 95 %. Et son `confidence_positive` est la
fraction de moyennes bootstrap positives — **ce n'est pas une p-valeur** et ne doit jamais
être présentée comme telle.

### 7.3 Les trois benchmarks obligatoires

Aucun résultat n'est accepté sans être comparé, **sur la même fenêtre et le même univers** :

1. **Buy-and-hold équipondéré** de l'univers
2. **Buy-and-hold BTC/USDT**
3. **Long aléatoire** avec le même schéma de barrières et le même nombre de trades

### 7.4 Correction de multiplicité — déclarée avant le premier run

Grille pré-déclarée : **4 horizons (1 h / 4 h / 12 h / 3 j) × 2 schémas de barrières = 8 variantes.**

**Bonferroni sur 8 : α global 5 % → α par variante 0,625 %.**

Le nombre de variantes testées est gelé avant le premier run. En ajouter une invalide la
campagne en cours. (Dans le legacy, aucune des 89 paires ne survivait à Bonferroni : la
meilleure, KAITO 8/8, sortait à p = 0,348 corrigé.)

### 7.5 Test de concentration — rejet automatique

```
Si la meilleure sortie unique > 25 % du PnL net total → le run NE PROUVE RIEN.
```

Legacy : top-1 = 353 % du net ; TUT = 99,2 % du résultat final.

### 7.6 Contraintes de réalisme héritées de l'audit

- **Interdit :** TP ≤ 1 % (breakeven 63,5 à 77 %, indéfendable)
- **Interdit :** SL plus serré que 2 × le bruit p75 de l'horizon visé (à 1 h : p75 de |r| =
  1,36 % → SL ≥ 1,5 %)
- **Interdit :** sorties partielles à 100–500 € (MIN_NOTIONAL 5 USDT rendrait chaque jambe
  non exécutable)
- **Interdit :** tout horizon < 15 min — éliminé par la mesure, pas par préférence : mouvement
  médian 0,042 à 0,094 % contre 0,27 % de coût, 37,1 % des rendements à 1 min exactement nuls,
  pas de cotation supérieur au mouvement médian sur plusieurs paires, et **même un oracle
  parfait y perd −0,156 %/trade**

---

## 8. Section 4 — Les stratégies

### 8.1 S0 — Les baselines, avant toute stratégie

Le premier livrable du laboratoire n'est pas une stratégie, ce sont les **lignes de référence** :
buy-and-hold équipondéré, buy-and-hold BTC, long aléatoire sous barrières, et la ligne
« toujours en cash ». Tant que ces quatre courbes ne sont pas produites et réconciliées, aucune
stratégie n'est écrite.

### 8.2 S1 — Momentum temporel

Première stratégie candidate, choisie parce qu'elle a un **prior documenté** sur presque toutes
les classes d'actifs et qu'elle est peu paramétrée.

| Paramètre | Rôle |
|---|---|
| `lookback` | fenêtre de calcul du momentum |
| `n_positions` | positions simultanées (3 à 5) |
| `tp_pct` / `sl_pct` | barrières (issues de la grille §7.4) |
| `max_hold` | time-stop dur |
| `spread_max_bps` | filtre de paire, sur le **p90** du spread |

**Six paramètres libres au total pour tout le système.** Le legacy en avait 246 dans le seul
`strategy.py`, soit 0,64 trade par paramètre. À ce ratio, aucun edge n'est distinguable du bruit.

### 8.3 Univers de trading

L'univers de **recherche** est de ~60 paires ; l'univers de **trading** sera de **5 à 10 paires**.
Le legacy tradait 95 paires pour 158 entrées, soit 1,7 trade par paire — aucune conclusion par
paire n'y était possible.

---

## 9. Le critère de passage en réel — gelé avant la première ligne de stratégie

Ce critère est écrit ici, avant tout résultat. **Toute modification ultérieure invalide la
campagne en cours.**

### 9.1 Seuils

Palier 1 — autorisation de **100 € réels**, sizing minimal (5 à 10 € par position) :
- ≥ 80 trades fermés hors échantillon
- borne basse de l'IC95 (block bootstrap par jour) du PnL net **strictement > 0**
- les 3 benchmarks du §7.3 battus simultanément
- test de concentration du §7.5 passé
- seuil de significativité corrigé selon §7.4

Palier 2 — montée à **500 €** :
- ≥ 250 trades fermés cumulés
- edge médian ≥ 0,5 % net par trade
- mêmes conditions que le palier 1, maintenues

### 9.2 Ce que ces seuils coûtent en temps

Avec un horizon non-scalping et 100–500 € de capital, la phase de preuve **se compte en mois,
pas en semaines**. Ordre de grandeur assumé : **palier 1 (80 trades) en 6 à 10 mois**, **palier 2
(250 trades cumulés) en 18 à 30 mois** au plafond de 120–150 trades/an du §1.4. En paper le drag
ne coûte rien, donc la phase de recherche peut aller nettement plus vite que la phase réelle. C'est le prix de la preuve demandée, et il n'y a pas de raccourci : accélérer
en tradant plus détruit l'edge mesuré (§1.4).

Le palier 1 existe précisément pour commencer à mesurer le **slippage réel** tôt — la seule
chose que le paper ne peut pas produire, et dont le legacy n'a jamais eu une seule observation
(`fill_events` : 0 ligne, probabilité de fill codée en dur à 1.0).

### 9.3 Règles annexes non négociables

1. Le paper trading utilise **exactement le même code d'exécution et de calcul de coûts** que le réel.
2. Aucune métrique d'apprentissage en devise : tout en **pourcentage du notionnel** (invariant d'échelle).
3. Le nombre de variantes testées entre dans le seuil (§7.4).

---

## 10. Décisions techniques tranchées

| Décision | Choix | Justification |
|---|---|---|
| Interpréteur | **Python 3.13 (homebrew)** | Mesuré le 2026-08-30 : `python3` 3.14.4 a `cafile = None` et un magasin OpenSSL **vide** — la cause racine exacte du problème SSL du legacy, encore présente sur cette machine. homebrew 3.13.5 : magasin valide. |
| TLS | `certifi` passé **explicitement**, aucun interrupteur de désactivation | `ssl_stream_hardener.py:25` posait `BOT_WS_SSL_VERIFY=0` inconditionnellement, masquant un problème que le code savait déjà résoudre |
| Stockage marché | **Parquet** partitionné par paire | ~63 M bougies (60 paires x 24 mois x ~43 800 min) : ~800 Mo en Parquet compressé contre ~5 à 6 Go en SQLite, avec des lectures colonnaires 10 à 50× plus rapides |
| Stockage ledger / runs | **SQLite** | Transactionnel, requêtable, adapté à des dizaines de milliers de lignes |
| Dépendances | `pandas`, `numpy`, `pyarrow`, `requests`, `pytest`, `ruff` | Minimales et ennuyeuses. Le legacy avait 235 modules et zéro test. |
| Versioning | **git dès la première ligne** | Le legacy n'avait aucun dépôt : impossible de dire quel changement du 17 juillet a cassé quoi |
| Historique | 24 mois, ~60 paires, bougies 1 min | Couvre au moins un régime haussier et un baissier ; ~21 folds de walk-forward |

---

## 11. Ce qu'on emporte du legacy — 1 700 lignes sur 31 591 (5,4 %)

**À copier puis mettre sous test avant tout usage :**

1. `scientific_utils.py` (270 L) — seul code statistiquement correct du dépôt.
   **Trois corrections obligatoires :** `bootstrap_ci` est un IC à 90 % et non 95 % ;
   `confidence_positive` n'est pas une p-valeur ; le bootstrap iid doit devenir un block
   bootstrap par jour.
2. `strategy.py::compute_indicators` L152-343 uniquement — 68 colonnes, pandas vectorisé, sans
   état. **À auditer pour lookahead bias avant tout usage.**
3. `exchange_filter_validator.py` (121 L) — LOT_SIZE / MIN_NOTIONAL / précision Binance.
4. `price_stream.py` (323 L) — le `bookTicker` fonctionne, prouvé par 938 606 lignes.
   Corriger le SSL à la source.
5. `db.py` (197 L) — le schéma SQLite tient la charge. Point de départ, pas tel quel.

**Ce qu'on n'emporte pas : 222 modules, 27 191 lignes (86 %).** Notamment `bot.py` en entier,
les 27 `size_multiplier`, tout le pipeline `ai_*`, `orderbook_depth.py` (parseur mort-né),
`ssl_stream_hardener.py`, les 147 modules boilerplate, et `config.yaml` (1 514 lignes,
189 sections) — **T-Bot vise moins de 15 paramètres libres au total.**

---

## 12. Hors périmètre — décisions explicites de ne pas faire

| Exclu | Raison mesurée |
|---|---|
| Trailing stops, sorties partielles, optimisation des sorties | Regret de sortie médian 0,0143 %, **sous** le plancher de coût de 0,27 %. 137/158 sorties sous le seuil. Sept modules du legacy pour un problème inexistant. |
| Order book / profondeur | Pas de bid/ask historique dans les klines. À réintroduire seulement si la collecte temps réel du palier 1 le justifie. |
| Machine learning | 0,64 trade par paramètre dans le legacy. Un modèle n'est envisageable qu'après qu'une règle simple ait prouvé un edge. |
| News, dérivés, multi-exchange, liquidations | Aucune de ces couches n'a jamais été mesurée comme contributive. Elles reviendront par A/B test, une par une, ou pas du tout. |
| Scalping < 15 min | Éliminé par la mesure : même un oracle parfait y perd −0,156 %/trade. |
| Dashboard | Après la preuve, pas avant. Le legacy avait 6 dashboards et aucune réconciliation comptable. |

---

## 13. Découpage en sous-projets

Chaque sous-projet a son propre cycle spec → plan → implémentation → tests verts.

| # | Sous-projet | Livrable vérifiable |
|---|---|---|
| SP1 | Couche de données | 24 mois × 60 paires téléchargés, segmentés, `DataQualityReport` produit et vert |
| SP2 | Moteur + comptabilité | Invariant §6.2 vert sur un jeu de test ; journal de décisions écrivant entrées **et** rejets |
| SP3 | Harnais de validation | Les 4 baselines du §8.1 produites, walk-forward et block bootstrap opérationnels |
| SP4 | Stratégie S1 + campagne | Les 8 variantes évaluées, verdict par rapport aux 3 benchmarks |
| SP5 | Paper live | Même code que le backtest, `fill_events` alimentée, réconciliation continue |

**SP1 et SP2 sont indissociables** : un moteur sans données fiables ne mesure rien, des données
sans comptabilité fiable ne prouvent rien. Ils forment le premier lot.
