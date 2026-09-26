# SP12 — Flux, exécution et sessions du Poste de simulation temps réel (design)

> Spec de conception, Claude Code, 2026-09-19. Statut : **à relire par Codex** (la revue croisée
> vaut validation, par délégation du propriétaire du 2026-09-19). Jumelle de
> `2026-09-19-sp12-poste-simulation-design.md` (Codex : parcours, écran, API, sécurité).
> Marché : **Binance spot** (décision D1, convenue CC-018/CX-023).
> **Frontière d'observation (décision D2 : réserve INTACTE, CX-022/CX-023)** : SP12 ne lit
> aucune bougie antérieure à l'instant de création de sa première session ; le poste
> accumule ses propres bougies et cotations à partir de là. Le compte manuel démarre
> immédiatement sur cotations reçues ; le compte bot n'est admissible que lorsque le
> lookback requis par son signal est couvert par des bougies observées par le poste, ou
> sur un périmètre historique accepté par une décision ultérieure explicite.
> Ce document décrit ce qui se passe entre le marché et le ledger ; l'écran est ailleurs.

## 0. Ce que SP12 est, et n'est pas

Un poste local où le propriétaire lance des **sessions de simulation** sur le marché en
direct : capital fictif saisi, décisions prises par lui (compte manuel) ou par une stratégie
figée (compte bot), exécution simulée sur des **cotations réellement reçues**, comptabilité
par le `Ledger` existant, journal explicable, sessions rejouables. Le futur est la seule
donnée vierge qui reste ; SP12 le consomme honnêtement.

Non-objectifs, définitifs pour ce document : aucun ordre réel, aucune clé, aucune route
capable d'atteindre un courtier, aucune certification statistique (V1 = suivi descriptif),
aucune modification du registre α, des grilles gelées ni des ledgers de campagne, aucune
position courte (spot).

## 1. Architecture

Nouveau paquet **`tbot/poste/`** ; aucun module de `tbot/engine`, `tbot/validation` ou
`tbot/core` ne l'importe. Un processus local unique héberge le pilote et le serveur (Codex).

| Module | Rôle | Dépend de |
|---|---|---|
| `horloge.py` | temps monotone (délais, TTL) et UTC (audit) ; décalage mesuré contre `/api/v3/time` | stdlib |
| `cotation.py` | `CotationSpot` immuable : `pair, bid, bid_qty, ask, ask_qty, t_marche_ms \| None, t_recu_ms, t_mono_ns, source` ; validations fail-closed | stdlib |
| `flux_bougies.py` | sondage des klines 1 m par paire ; ne rend que les bougies **closes** (`close_time ≤ t_recu − marge`) ; bougie manquante = absente, jamais comblée | `tbot.data.binance_client` |
| `flux_cotations.py` | sondage `bookTicker` des paires **utiles** (positions ouvertes, intentions en attente, commandes) ; `t_marche` absent accepté | `tbot.data.binance_client` (+ `get_book_tickers`, §9) |
| `flux_synthetique.py` | source **synthétique** déterministe (graine déclarée) rendant bougies et cotations au même format, pour tests et prise en main hors réseau ; sa nature est portée dans chaque enregistrement (`source = "synthetic"`) et dans l'instantané | stdlib |
| `service.py` | la **façade** consommée par le serveur de Codex (§13) : `list_sessions`, `create_session`, `snapshot`, `events`, `command`, `get_command`, `ServiceError` | tout le paquet sauf `http`/`web` |
| `fills.py` | machine d'états des intentions et des sorties (§4), pure : reçoit des cotations, rend des transitions | `cotation`, `tbot.core.sizing`, `tbot.engine.barrieres` |
| `session.py` | configuration immuable, état mutable, instantané (contrat JSON de Codex) ; magasin `data/paper/<id>/` | stdlib, sqlite3 |
| `journal_live.py` | tables explicites : bougies, cotations utilisées, commandes, intentions, sorties, incidents, versions | sqlite3 |
| `strategie_live.py` | adaptateur : bougies reçues → `MarcheAligne` fenêtré → `StrategieSignal.decider` | `tbot.data.colonnes`, `tbot.strategie` |
| `pilote.py` | boucle d'événements par `t_recu` : sondages, décisions, fills, ledger, journal, cycle de vie | tout ce qui précède, `tbot.core.ledger`, `tbot.engine.journal` |
| `rejeu.py` | rejoue une session depuis SON journal (bougies + cotations) et doit rendre le MÊME ledger | `pilote` |

Le réseau est **injecté** (comme SP10) : `flux_*` reçoivent une fonction de lecture ; les
tests sont hermétiques, la production branche `BinanceClient`.

## 2. Modèle de données d'une session (`data/paper/<id>/`)

- `session.json` — configuration **immuable** (schéma de Codex) : `schema_version, id,
  created_at_ms, market="binance_spot", instruments (univers ou paire), account_currency="USDT",
  initial_capital, account_mode ∈ {manual, bot}, user_risk_limits {risk_pct,
  max_position_pct, max_portfolio_pct}, cost_model {fee_bps, convention:
  "prix_executables_spread_additif_0"}, fill_model {type ∈ {live_cotations, rejeu_barres},
  delai_ms, ttl_ms, glissement_bps, liquidite: "meilleur_niveau"}, signal_policy
  (bot : signal, variante {tp_pct, sl_pct, horizon_ms}, k_max, version), warmup_manifest
  {source, intervalles_autorises, empreintes}, cadence_bougies_s, cadence_cotations_s`.
  Changer l'un de ces champs = nouvelle session. `Ledger(capital_base, fee_bps)` les épingle
  aussi (P7) : un second démarrage avec d'autres valeurs lève.
- `etat.json` — état **mutable** : `revision, lifecycle ∈ {preparing, ready, running, paused,
  draining, ended, error}, feed_health ∈ {fresh, stale, disconnected}, last_closed_bar_ms,
  last_quote_received_ms, decalage_horloge_ms, segments_degrades, manual_interventions`.
- `live.sqlite` — journal live (§6). `ledger.sqlite` — `tbot.core.ledger.Ledger`, un
  `run_id` = l'id de session, `spread_bps = 0` sur chaque ligne (§5). `journal.sqlite` —
  `tbot.engine.journal.Journal` pour les décisions du bot (`entry` / `reject` ; l'abstention
  est un `reject` « aucun signal », exactement comme en campagne).

Reprise après arrêt : positions ouvertes = lignes du ledger sans `exit_px` ; **les
barrières d'un ordre manuel sont PAR ORDRE** (CX-024) : `tp_pct`/`sl_pct`/`horizon_ms` sont
persistés dans `intentions` avec le `decision_id`, jamais recalculés depuis les défauts de la
session (en compte bot, la variante figée les fixe). Intentions `en_attente` reprises depuis
`live.sqlite` avec leur `t_intention` d'origine ; le TTL se juge en **UTC** (l'horloge
monotone ne survit pas au redémarrage) : à la reprise, toute intention dont
`t_intention + ttl` est passé est `perimee`, et le délai `t_requete ≥ t_intention + delai`
se vérifie aussi en UTC.
**Crash entre deux bases** (CX-024) : `live.sqlite` et `ledger.sqlite` sont deux
transactions distinctes. Ordre imposé, *write-ahead* : (1) l'intention ou la sortie passe
`en_cours_de_fill` dans `live.sqlite` AVEC la cotation choisie et le prix ; (2) écriture au
ledger ; (3) statut `remplie`/`fermee` dans `live.sqlite`. Au démarrage, une **réconciliation**
compare les deux bases : une ligne `en_cours_de_fill` sans ligne de ledger est rejouée avec
la MÊME cotation et le MÊME prix (déterministe) ; une ligne de ledger sans statut final est
close au statut correspondant ; toute autre divergence met la session en `error`.

## 3. Le contrat temporel — huit invariants

Chaque événement porte `t_recu_ms` (UTC, réception locale) et, s'il existe, `t_marche_ms`.

- **I1 — Visibilité par réception.** Une décision à `t` ne voit que ce dont `t_recu ≤ t`.
  Jamais par `t_marche`. (Le `available_at_ms` de SP11, appliqué au flux.)
- **I2 — Pas de fill sans cotation DEMANDÉE après l'intention.** Une intention émise à
  `t_i` ne se remplit qu'à une cotation `Q` dont la requête est PARTIE à
  `t_requete(Q) ≥ t_i + delai_ms` (une réponse reçue après `t_i` à une requête partie avant
  ne compte pas — amendement Codex CX-022), `Q` étant la plus récente reçue pour la paire
  et son âge (`maintenant − t_recu(Q)`) ≤ `2 × cadence_cotations`. Les deux instants
  `t_requete` et `t_recu` sont journalisés. Jamais au prix d'une bougie, jamais à un prix
  antérieur à la décision.
- **I3 — Rien de rétroactif.** Après une coupure, les bougies rattrapées servent à marquer,
  à noter un franchissement (`franchi_pendant_absence`) et à décider ENSUITE ; aucune
  intention n'est remplie à un prix de la période absente. Le segment est `degrade`.
- **I4 — Absent n'est pas zéro.** Bougie manquante ou à volume nul : aucune décision qui en
  dépend (signal du bot) ; mais **pas de bougie ≠ pas de cotation** (CX-024) : une cotation
  fraîche suffit à valoriser, à remplir et à fermer le compte manuel. Sans cotation fraîche :
  pas de fill, pas de barrière, la position garde sa dernière marque VIVANTE avec son âge,
  et l'écran distingue « estimation datée » et « indisponible ».
- **I5 — Prix exécutables explicites.** `entry_px = ask(Q) × (1 + g)`, `exit_px = bid(Q′) ×
  (1 − g)`, `g = glissement_bps / 10 000`, `spread_bps = 0` au ledger ; les frais restent
  facturés aux deux jambes par `pnl_net`. Vérifié (BRAINSTORM CC-017 §2) : réconciliation OK,
  alors qu'un spread variable par jambe la casse.
- **I6 — Toute sortie est un ordre au marché simulé.** Stop, take-profit, horizon et
  commande manuelle se remplissent tous à `bid(Q′) × (1 − g)` sur la première cotation
  admissible APRÈS le déclenchement (amendement Codex CX-022 : pas de plafond artificiel
  à `tp`, hérité du moteur historique ; le délai et le glissement portent le biais
  conservateur). Un stop se remplit donc très en dessous de `sl` si le marché y est.
- **I7 — Liquidité du meilleur niveau.** `qty ≤ ask_qty(Q)` à l'entrée, `qty ≤ bid_qty(Q′)`
  à la sortie ; sinon refus (`liquidite_meilleur_niveau`) à l'entrée, report à la cotation
  suivante à la sortie (incident `liquidite`). Aucune profondeur supposée, aucun fill partiel.
- **I8 — Rejouabilité.** Le même `live.sqlite` (bougies, cotations utilisées, commandes) et
  le même `fill_model` reproduisent le même ledger, ligne à ligne. C'est le verrou de tests
  de tout le paquet ; il remplace l'identité bit-à-bit avec `replay()`, dont les
  conventions (fill à l'open) diffèrent.

## 4. Machine d'états des fills (`fills.py`, pure)

Intention d'entrée (origine ∈ {manuel, strategie, candidat}, `request_id` idempotent pour
le manuel) :

```
emise(t_i) ─► en_attente_cotation ─► remplie(Q, prix, qty, t_fill)
                     │                     (t_recu(Q) ≥ t_i + delai ; qty ≤ ask_qty(Q))
                     ├─► perimee            (aucune cotation admissible avant t_i + ttl)
                     ├─► refusee(motif)      (k_max, contrat de variante, LOT_SIZE/NOTIONAL,
                     │                       taille nulle, liquidite_meilleur_niveau)
                     └─► annulee             (suspension, drainage, commande d'annulation)
```

La quantité se calcule AU MOMENT du fill (pas de l'intention) : `position_size(equity
marquée au bid à t_recu(Q), entry_px, stop_px, notionnel_ouvert, limites de la session)`,
puis bornée par `ask_qty(Q)` et par les filtres `LOT_SIZE` (pas) et `NOTIONAL` (minimum)
relevés dans `exchangeInfo` à la préparation (fail-closed s'ils manquent).

Sorties d'une position longue, évaluées sur **chaque cotation reçue** :

```
ouverte ─► sortie_demandee(motif, t_d)   (bid ≤ sl → stop ; bid ≥ tp → take_profit ;
   │                                      t − t_entree ≥ horizon → horizon ; commande → manuel)
   │         └─► fermee(Q′, prix, t_fill) (t_recu(Q′) ≥ t_d + delai ; qty ≤ bid_qty(Q′))
   └─► non_resolue                       (aucune cotation admissible : exposition affichée,
                                          jamais un prix inventé ; segment degrade)
```

`bid ≤ sl` et `bid ≥ tp` sont exclusifs sur une même cotation : la priorité du stop n'est
plus une convention. Une position `sortie_demandee` n'est plus valorisée comme ouverte
libre : elle compte dans `k_max` jusqu'à `fermee`.

Commandes manuelles (compte manuel, ou intervention de sécurité sur un compte bot) : même
machine, `origine = manuel`, `request_id` idempotent (rejeu de la même commande = même
résultat, même id avec contenu différent = conflit), `expected_revision` vérifiée.

## 5. Coûts, tailles, marques

- `fee_bps` : déclaré par session ; **défaut 10** (tarif spot Binance sans remise BNB — le
  benchmark fort) ; 7,5 (BNB) sélectionnable et **affiché comme hypothèse non garantie sans
  compte**. `glissement_bps` : défaut 5. `delai_ms` : 2 000. `ttl_ms` : 60 000.
- Marque d'une position longue = **dernier bid vivant reçu**, avec son âge ; `Ledger.equity`
  la reçoit telle quelle (`spread_bps = 0` ⇒ `valeur = bid × qty × (1 − frais)`).
  Âge > 2 sondages ⇒ `valuation_status = stale` (affiché avec son horodatage, jamais présenté
  comme une equity fraîche) ; aucune marque ⇒ `equity` nulle (`MissingMark`, fail-closed),
  jamais un chiffre. Chaque marque ou sortie dégradée conserve son incident (CX-024).
- Capital, `risk_pct`, plafonds : saisis, jamais optimisés, figés par session ; absents ou
  non finis ⇒ la session n'est pas créée (aucun défaut silencieux).
- **V1 : positions longues uniquement** (spot sans marge). Une commande manuelle « vendre »
  sans position ouverte est refusée (`sens_non_disponible`), jamais convertie en short.

## 6. Journal live (`live.sqlite`)

Tables explicites (pas d'extension d'`ACTIONS_VALIDES` du journal moteur) :
`bougies(pair, open_time_ms, open, high, low, close, volume, close_time_ms, t_recu_ms)` ;
`cotations(id, pair, bid, bid_qty, ask, ask_qty, t_marche_ms NULL, t_recu_ms, t_mono_ns,
source, utilisee_pour)` ; `commandes(request_id, type, contenu_json, statut, revision,
t_recu_ms, resultat_json)` ; `intentions(id, origine, version, pair, sens, tp_pct, sl_pct,
horizon_ms, t_intention_ms, statut, cotation_id, prix_fill, qty, t_fill_ms, motif)` ;
`sorties(id, decision_id, motif, t_declench_ms, cotation_id, prix_fill, t_fill_ms, statut)` ;
`incidents(id, type, debut_ms, fin_ms, details_json)` ; `versions(id, politique_json,
sha_git, declare_le_ms, actif_de_ms, actif_a_ms)`. Index d'unicité sur `request_id`, sur
`(pair, open_time_ms)`, sur `intentions.id`. Aucune ligne n'est jamais mise à jour sauf le
champ `statut` (append-only par construction).

## 7. Le pilote (`pilote.py`)

Boucle par tic (cadence des cotations, 5 s par défaut ; bougies toutes les 60 s, à
`hh:mm:05`) :

1. **Lire** : cotations des paires utiles, bougies closes nouvelles (une par paire et par
   minute au plus) ; tout est journalisé AVANT usage ; `feed_health` mis à jour (stale si
   deux sondages consécutifs échouent, disconnected au-delà de `ttl_ms`).
2. **Marquer** : dernier bid vivant par paire ouverte ; `valuation_status`.
3. **Sorties** : évaluer §4 sur les cotations reçues, dans l'ordre de réception.
4. **Fills** : intentions en attente contre les cotations admissibles (I2, I7).
5. **Décider** (compte bot, seulement si `lifecycle = running`) : à chaque bougie close reçue,
   pour chaque paire de l'univers dans l'ordre du classement, `strategie_live.decider` →
   intention ou `reject` journalisé (avec les valeurs du signal : explicabilité). Capacité =
   `k_max − ouvertes − en_attente`.
6. **Écrire** l'instantané (`etat.json` + vue) pour le serveur de Codex.

Univers (bot, tranche 2) : top-N par volume quote sur une fenêtre déclarée, calculé
uniquement à partir des bougies OBSERVÉES par le poste depuis la frontière (D2 : jamais le
magasin historique), recalculé chaque jour à 00:05 UTC ; un changement d'univers n'évince
jamais une position ouverte. Les lookbacks contextuels des signaux d'indice (ex. `creux_40` =
40 jours) sont séparés du lookback de paire et déclarés par signal (CX-024).

Cycle de vie : `preparing` (exchangeInfo, préchauffage, horloge) → `ready` → `running` ⇄
`paused` (refuse les entrées, annule les intentions pendantes, garde les sorties) → `draining`
(demande toutes les sorties) → `ended` (à plat, aucune commande exécutable) ; `error` sur
toute exception non prévue (fail-closed : le pilote s'arrête, l'état reste lisible).

Veille du Mac / coupure : à la reprise, `incident(veille)`, rattrapage des bougies closes
manquées (journalisées avec `t_recu = maintenant`), franchissements notés, segment
`degrade` de `debut` à `fin`, puis reprise normale. Aucune activité n'est promise pendant
la veille (`caffeinate` reste le geste du propriétaire, §7 de CONTEXT).

## 8. Adaptateur de stratégie (`strategie_live.py`)

`StrategieSignal.decider(vue: PaireColonnes)` est réutilisé tel quel. La vue est construite
depuis les bougies reçues (I1) : `MarcheAligne` sur une fenêtre glissante de
`LOOKBACK_MAX_MINUTES` (10 080 min) + horizon, reconstruit à chaque minute (coût mesuré à
prévoir : `np.unique` + `searchsorted` sur N paires ; plafond de temps journalisé). Les
signaux d'indice et de classement reçoivent ainsi leur contexte multi-paires. Le contrat
de variante est vérifié comme en campagne (barrières exactes, raison non vide) ; un
manquement est un bug, journalisé ET levé.

Mode `rejeu_barres` (historique, étiqueté) : `avancer_un_pas` inchangé, sur le magasin ;
jamais présenté comme du live.

## 9. Le seul changement de fichier partagé

`tbot/data/binance_client.py::get_book_tickers(symbols) -> list[CotationSpot-like]` :
`GET /api/v3/ticker/bookTicker?symbols=[…]`, poids 4, même contexte TLS, même limiteur
partagé, rejet fail-closed de tout champ manquant ou non numérique. Lot séparé, tests
dédiés, relu par Codex avant fusion. Aucune autre modification du moteur.

## 10. Erreurs et incidents (tous fail-closed, tous journalisés)

| Situation | Comportement |
|---|---|
| sondage en échec (réseau, 429/418) | `feed_health` dégradé ; `RateLimited` respecté ; aucune valeur inventée |
| cotation invalide (bid > ask, quantité ≤ 0, champ manquant) | rejetée, incident `cotation_invalide`, jamais utilisée |
| bougie en désordre / doublon | rejetée, incident ; le journal reste ordonné |
| horloge : décalage > 5 s | incident `horloge`, sondages continuent, fills suspendus (I2 devient indécidable) |
| filtres `exchangeInfo` absents | session ne passe pas `ready` |
| exception non prévue | `lifecycle = error`, positions et intentions lisibles, aucun fill forcé |

## 11. Tests (TDD, hermétiques, réseau injecté)

- `cotation` : validations, `t_marche` absent accepté, jamais copié depuis `t_recu`.
- `horloge` : monotone, décalage mesuré, incident au-delà du seuil.
- `fills` : chaque transition de §4 ; TTL ; liquidité ; take-profit au bid glissé (jamais un
  plafond à `tp`) ; stop sous `sl` ; exclusivité stop/TP ; idempotence des commandes ; conflit
  d'id ; capacité `k_max`.
- `flux_bougies` : bougie en cours exclue ; manquante non comblée ; désordre refusé.
- `flux_cotations` : paires utiles seulement ; poids respecté (limiteur partagé).
- `pilote` (scénarios sur fausses sources) : bougie en retard (le contre-exemple 10:02/10:03 :
  aucun fill à l'open passé) ; coupure puis reprise (segment `degrade`, franchissement noté,
  aucun fill rétroactif) ; suspension/drainage ; reprise après arrêt du processus.
- `rejeu` : **I8** — session rejouée depuis son journal ⇒ ledger identique ligne à ligne
  (propriété centrale) ; et tests nommés des écarts attendus avec `avancer_un_pas`.
- Limites du dépôt (400/60), ruff, balayage TLS : inchangés.

## 12. Tranches et lots (ma part)

| Lot | Contenu | Tranche |
|---|---|---|
| POSTE-001 | `cotation`, `horloge`, `fills` (purs) + tests | 1 |
| POSTE-002 | `journal_live`, `session` (magasin, reprise) + tests | 1 |
| POSTE-003 | `get_book_tickers` (client partagé, relu par Codex) ; `flux_cotations`, `flux_bougies` | 1 |
| POSTE-004 | `pilote` compte manuel + `rejeu` (I8) | 1 |
| POSTE-005 | `strategie_live` + pilote compte bot | 2 |
| POSTE-006 | versions/candidats en parallèle, `catalogue_versions.jsonl` | 3 |

## 13. Façade service (contrat commun, propriétaire : Codex — accepté CX-022)

`service.py` expose exactement : `list_sessions() -> {"sessions": [snapshot…]}`,
`create_session(payload) -> snapshot` (révision 0, `request_id` obligatoire),
`snapshot(session_id) -> snapshot`, `events(session_id, after=0, limit=100) -> {"events":
[…], "next_cursor": int}` (curseur = id croissant du journal live : commandes, intentions,
fills, sorties, incidents, versions), `command(session_id, action, payload) -> {"command":
{…}, "snapshot": snapshot}` avec `action ∈ {start, pause, stop, order, close}`,
`get_command(session_id, request_id) -> {"command": {…}}`, et `ServiceError(status, code,
message)` ; `ValueError` → 400, `KeyError` → 404, `RuntimeError` → 409 traduits par le
serveur. Aucun objet HTTP dans le moteur. Clés JSON ASCII anglaises, pourcentages en
fractions, horodatages ms UTC sauf `candles[].time` en secondes, `null` = indisponible.

Champs exposés par le moteur (proposés pour gel) :
- `positions[]` : `decision_id, pair, qty, entry_px, entry_ts_ms, stop_px, take_profit_px,
  horizon_end_ms, mark_bid, mark_ts_ms, valuation_status, unrealized_pnl (null si non
  valorisable), status ∈ {open, exit_requested, unresolved}, origin ∈ {manual, strategy,
  candidate}, degraded (bool)`.
- `orders[]` (intentions ET sorties, pour l'écran) : `request_id (null pour le bot),
  kind ∈ {entry, exit}, pair, status ∈ {pending, filled, expired, refused, cancelled},
  created_ms, filled_ms, fill_px, qty, reason, origin, quote_id`.
- `candles[]` : uniquement les bougies observées par le poste depuis la frontière (D2) ou
  synthétiques ; jamais une bougie du magasin historique.
- `config` : les champs de Codex ; `stop_loss_pct`/`take_profit_pct` y sont les **défauts
  proposés à l'ordre manuel** ; en compte bot, la variante figée prime et le service
  refuse un ordre manuel dont les barrières s'en écartent.
- Extension prévue (tranche 2, non gelée) : `config.universe` et `feed` multi-paires.

Réservations : `tbot/poste/http.py`, `tbot/poste/web/*`, `tests/poste/test_http.py` sont à
Codex ; tout le reste de `tbot/poste/`, `tests/poste/` et `scripts/simulation.py` est à moi.
