# CONTEXT.md — état du projet T-Bot

> Document de reprise. Donné à une session fraîche, il doit suffire à reprendre le travail
> exactement où il en est. Dernière mise à jour : 2026-09-01, master à `c20caaa`.
> Complément : le journal intégral des décisions est dans `docs/decisions/`.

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

## 4. Ce qu'il reste à faire : SP4

**Aucune stratégie n'existe** — c'est voulu, SP3 livre l'instrument. SP4 = écrire la
première stratégie candidate et la faire passer sous la porte :

1. **Brainstorming SP4 d'abord** (superpowers:brainstorming, chemin architectural) : quelle
   classe de signal, sur quel sous-ensemble de l'univers, avec quelle règle d'entrée —
   les SORTIES sont déjà gelées (les barrières/horizon de la variante lient la stratégie).
2. La stratégie s'injecte : `lancer_campagne.lancer(strategie_fabrique=...)` où la
   fabrique reçoit la `Variante`. Interface : `StrategiePortefeuille` (voir
   `tbot/validation/campagne.py`).
3. Lancer la campagne : `python scripts/lancer_campagne.py` (grille et registre par
   défaut dans `data/`). La déclaration ex ante s'imprime AVANT tout run.
4. **Si verdict 0/N** : c'est un résultat final consigné. Trois continuations légitimes
   (§9) : plus de données même grille / nouvelle classe d'hypothèses sur la réserve
   scellée / arrêt sans argent réel (l'issue par défaut). Attention : une continuation
   qui re-gèle ne laisse qu'une campagne après elle.
5. Si une variante passe : palier suivant du projet (paper trading, puis réel aux
   conditions du cadrage — jamais avant).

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
