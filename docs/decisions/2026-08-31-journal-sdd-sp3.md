# Journal SDD — SP3, harnais de validation

Le registre integral du pilotage par sous-agents de SP3 : rulings avec cout-si-faux,
verdicts de relecture, panels adversariaux, mesures. Reference : le meme registre
curate de SP1+SP2 est dans 2026-08-30-rulings-sp1-sp2.md.

# SDD ledger — plan: docs/superpowers/plans/2026-08-31-sp3-harnais-validation.md

Spec: docs/specs/2026-08-31-sp3-harnais-validation-design.md (lue), parente 2026-08-30 (lue)
Branche: sp3-harnais-validation, partie de master @ 7d6675b. 257 tests à l'entrée.
Un téléchargement tourne en tâche de fond, détaché, écrit dans data/ (gitignoré) — ne pas perturber.

## Scan pré-vol — paires de tâches partageant fichier ou interface

| Tâches | Produit → Consommé | Résultat |
|---|---|---|
| T1 → toutes | `Candle` avec slots, `Ledger.notional_deploye` | ✅ |
| T3 → T4, T12, T15 | `Barrieres`, `evaluer`, `SORTIE_TP/SL` | ✅ |
| T4 → T5 | `Intent(pair, barrieres, raison)` — `stop_px` supprimé | ⚠️ **C1** |
| T4 → T5 | `_decision_id` 3 args puis 4 args | ✅ évolution séquentielle, pas contradiction |
| T5 → T14bis | forme du `run_id` | ❌ **C2** contradiction |
| T6 → T8, T14bis | `Fold`, `decouper` | ✅ |
| T7 → T8 | `VolumeStore.moyenne_sur` | ✅ |
| T9 → T10, T11 | `borne_basse`, `TAILLE_LOT` | ✅ |
| T12 → T16 | `Courbe`, `excedent`, les 4 baselines | ✅ |
| T13 → T16 | `Registre`, `hash_grille` | ✅ |
| T14 → T14bis | `PaireColonnes`, `MarcheAligne` | ✅ |
| T14bis → T15, T16 | `effet_minimal_detectable`, `executer` | ✅ |

## Scan pré-vol — cohérence interne de chaque tâche

| Tâche | Résultat |
|---|---|
| T1 | 4 tests, colonne SQL + méthode | ✅ |
| T2 | 4 tests ; le champ est obligatoire sans défaut, cohérent avec `couverture` | ✅ |
| T3 | 7 tests ; priorité SL vérifiée dans la même bougie | ✅ |
| T4 | 4 tests ; `_faute_de_contrat` valide encore `stop_px` | ⚠️ **C1** |
| T5 | 3 tests | ❌ **C2** |
| T6 | 8 tests ; 14 folds recalculés à la main | ✅ |
| T7 | 5 tests ; indice 7 du payload confirmé | ✅ |
| T8 | 4 tests | ✅ |
| T9 | 6 tests ; couverture 400×1500×250 ≈ quelques secondes | ⚠️ **C3** durée |
| T10 | 4 tests | ✅ |
| T11 | 6 tests ; corrélation induite par facteur commun | ✅ |
| T12 | 6 tests ; `long_aleatoire` documenté comme postérieur à la stratégie | ✅ |
| T13 | 7 tests ; somme géométrique < α total | ✅ |
| T14 | 5 tests | ✅ |
| T14bis | 6 tests | ✅ |
| T15 | 4 tests | ✅ |
| T16 | 4 tests | ✅ |

## Rulings du scan pré-vol

Ruling S1 (C1): la Task 4 doit aussi mettre à jour `_faute_de_contrat`, qui valide encore
`intent.stop_px >= prix` alors que `Intent` perd ce champ. Le contrat devient : la paire doit
correspondre au segment, la raison doit être non vide, et les barrières sont validées par leur
propre `__post_init__`. À porter dans le dispatch de la T4.
— coût si erreur : la T4 échouerait à l'exécution sur un AttributeError, immédiatement visible.

Ruling S2 (C2): la forme du `run_id` de la spec §3.3 — `{pair}:{fold}:{horizon}:{schema}:{spread}` —
contredit le régime portefeuille du §2.2. Un portefeuille est UN ledger par (fold, variante),
sinon la contrainte de `k_max` positions simultanées n'est pas applicable et `open_notional` reste
incalculable. **Le §2.2 l'emporte : le `run_id` ne porte pas la paire.** La paire vit dans la
colonne `pair` de chaque ligne du ledger, où elle suffit.
— la Task 5 doit donc écrire ses run_id de test sous la forme `{fold}:{variante}:{spread}`.
— coût si erreur : si un jour on voulait des ledgers par paire, il faudrait les repartitionner ;
   mais le régime portefeuille est une décision du propriétaire du projet, pas une préférence.

Ruling S3 (C3): la durée du test de couverture du bootstrap (400 répétitions × 1500 tirages ×
250 jours) est un risque de lenteur, pas une erreur. Si le test dépasse 30 s, réduire à
200 répétitions **et le signaler**, jamais élargir la fourchette [0,93 ; 0,97] qui est le critère.
— coût si erreur : une couverture mesurée sur moins de répétitions est plus bruitée ; la fourchette
   de ±2 points reste le juge.

## Progression

Tâches 1-3: implémentées par a9c66fdb3e4380c5a (sonnet), DONE, commits 0932a72, 82d141f, 9716a14
  272 tests (257 → 272), ruff vert, 0 violation. Taux de bougies mortes mesuré : 15,01 % sur 10 paires.

Ruling S4: le seuil `max_taux_mort` du plan, fixé à 5 % sans données, est FAUX. Mesuré sur les
80 paires complètes : min 0,0 % (BNB), médiane 13,2 %, max 47,4 % (BNT).
  seuil  5 % -> 27/80 paires gardées
  seuil 20 % -> 60/80
  seuil 30 % -> 75/80
— décision : **0,30**. Il exclut les seules paires réellement dégénérées (BNT 47,4 %, ARK 39,8 %)
  et garde 75 paires sur 80.
— justification de fond : depuis la Task 2, une bougie morte COUPE le segment, donc elle réduit
  déjà `heures_continues`. Le vrai filtre est la continuité (`min_heures`, `min_jours`), et le
  seuil de taux n'est qu'un signal lisible pour les paires majoritairement mortes. À 5 % il
  doublonnait le filtre de continuité en bien plus brutal.
— coût si erreur : une paire à 25 % de bougies mortes produit des segments très fragmentés, que
  le seuil de continuité écarte de toute façon.
— à corriger dans la ronde de correction des tâches 1-3.
Note d'exploitation : le téléchargement de l'univers liquide s'est arrêté à 27/60 retenues, avec
33 « échecs techniques » tous en `URLError Errno 8` (DNS) — la machine s'est endormie. La séparation
échec technique / exclusion légitime a fonctionné : aucune paire n'a été confondue, code de sortie
non nul. Relancé ; la reprise rend les 27 déjà faites gratuites.
Aucun retry ne survit à une mise en veille de plusieurs minutes : c'est la reprise qui est la réponse,
pas un backoff plus long.
Relecture tâches 1-3 (a742f4d1c60bca40c, sonnet) : spec ✅ / qualité à corriger. 1 Critique, 1 Mineur.
  Attaque exécutée : priorité au stop ✅, fill au prix exact de barrière ✅, bornes inclusives et
  cohérentes ✅, entry_px ≤ 0 refusé ✅, bougies mortes absentes de tous les segments ✅, taux calculé
  sur toutes les bougies fournies ✅, série entièrement morte sans division par zéro ✅.

Ruling S5: le Critique est réel — un gap qui ouvre au-delà du stop renvoie le prix de la barrière,
jamais coté dans la bougie (mesuré : fill 99 contre une plage réelle 89–91, soit 8 à 10 % du prix
d'entrée escamotés à chaque sortie en gap, systématiquement en faveur du bot).
— MAIS le correctif proposé par le relecteur est inversé : `max(sl, open)` donne max(99, 90) = 99,
   c'est-à-dire le prix fautif lui-même. Sur une position longue, un gap SOUS le stop remplit plus
   bas, donc c'est `min(sl, open)`.
— décision : côté stop, `fill = min(sl, bougie.open)`. Côté take-profit, **on garde `tp` inchangé** :
   une bougie qui ouvre au-dessus du TP pourrait remplir mieux, mais s'attribuer ce cadeau serait le
   biais optimiste symétrique. La règle devient : le fill n'est jamais meilleur que la barrière, et
   jamais meilleur que ce que la bougie permet.
— coût si erreur : le stop est légèrement pessimiste si le marché rebondit dans la bougie après avoir
   ouvert sous le stop ; c'est le sens de prudence acceptable pour un instrument qui décide d'engager
   de l'argent réel.

Ruling S4 (rappel, à appliquer dans la même ronde) : `max_taux_mort` 0,05 → 0,30, mesuré sur 80 paires
  (médiane 13,2 %, 5 % ne garderait que 27/80, 30 % en garde 75/80).

Tâches 1-3: fix round 1/5 lancé (base 9716a14)
Tâches 1-3: fix round 1/5 (Critique gap + seuil 0,30; commit 732451c; 276 tests)
Tâches 1-3: re-relecture (af2a9000124d86661, haiku) : 3/3 TRAITÉS, attaque rejouée (gap bas → 90,
  gap haut → 102 jamais 110, seuil bloque à 31 % et accepte 29 %), aucun test d'origine altéré.
Tâches 1-3: complete (commits 7d6675b..732451c, 1 ronde, relecture propre — 276 tests)
Tâches 4-5: implémentées par a0ca9f276c2986f7c (sonnet), DONE, commits bdc9ff6 + d19448f — 282 tests, batch x161
Relecture tâches 4-5 (abb186e417bacae7c, sonnet) : spec ❌ / qualité à corriger. 1 Critique, 1 Important.
  9 points d'attaque exécutés : fill à open[i+1] ✅, rejet sur dernière barre ✅, barrière évaluée dès
  la barre d'ouverture ✅ cohérent, doublon journal refusé ✅, batch invisible avant flush ✅, aucune
  fuite de cash entre run_id ✅, LookaheadError ✅, un seul fill au close ✅.
  Suppression de `test_un_stop_invalide_est_journalise_avant_de_lever` : vérifiée LÉGITIME — le chemin
  n'existe plus (Barrieres garantit géométriquement sl < entry_px), la couverture vit ailleurs.

Ruling S6: le Critique est réel, et c'est MA décision d'ordonnancement de la tâche 5 qui l'a créé.
J'avais imposé `record_entry` avant `journal.enregistrer`. Effet de bord non vu : `ctx["ouverte"]`
n'est peuplé qu'APRÈS le journal, donc une panne du journal laisse une ligne de ledger ouverte que le
moteur ne suit pas — le `finally` ne la ferme pas (`ouverte is None`), `FermetureImpossible` ne se
déclenche pas, et `reconcile()` n'est jamais appelé. Le système échoue OUVERT, capital engagé.
— décision : peupler `ctx["ouverte"]` immédiatement après `record_entry`, avant le journal. L'ordre
   ledger-avant-journal est conservé (il évite la ligne fantôme), mais le suivi interne prend effet
   dès que le capital est engagé — c'est la seule séquence où le garde-fou couvre les deux pannes.
— coût si erreur : nul, l'état interne n'est pas persistant.

Ruling S7 (Important) : le test de collision entre variantes ne discrimine pas — l'index unique
`(run_id, decision_id)` protège déjà depuis la création du Ledger, indépendamment du contenu de
`_decision_id`. Le commentaire qui prétend le contraire est factuellement faux.
— décision : corriger le commentaire plutôt que de gonfler le test. Le vrai bénéfice du `run_id`
   dans l'identifiant est la traçabilité d'un identifiant auto-descriptif, pas une protection
   anti-collision supplémentaire. Dire vrai vaut mieux qu'un test décoratif.
— coût si erreur : nul.

Tâches 4-5: fix round 1/5 lancé (base d19448f)
Tâches 4-5: fix round 1/5 (Critique fail-open + commentaire faux; commit 83c1326; 283 tests; _engager extrait pour rester sous 60 lignes)
Tâches 4-5: re-relecture (a48dde6563e8a827b, haiku) : 2/2 TRAITÉS. Panne du journal à l'entrée →
  exception levée, 0 position orpheline. Extraction de `_engager()` sans changement d'ordre.
Tâches 4-5: complete (commits 732451c..83c1326, 1 ronde, relecture propre — 283 tests)
Tâches 6-8: implémentées par a6659c8336ab256e0 (sonnet), DONE, commits dc65e21 + 526f75b + cb379aa — 300 tests, 14 folds
Relecture tâches 6-8 (a35a622cf59a82875, sonnet) : spec ❌ / qualité à corriger. 1 Important, 2 Mineurs.
  11 points d'attaque exécutés. Tâches 7 et 8 conformes sans réserve : indice 7 confirmé, fail-closed
  sur fenêtre vide, classement sur les 30 derniers jours du train seulement, aucune fuite du futur
  (volume énorme injecté APRÈS train_fin → classement inchangé).

Ruling S8 (Important) : la sentinelle `reserve_jours=None` fait dépendre la validation de la MANIÈRE
d'appeler plutôt que des valeurs. Mesuré : mêmes 100 j de fenêtre et 180 j de réserve → `[]` en
silence si implicite, `ValueError` si explicite.
— la contradiction de mon brief est réelle : `test_une_fenetre_trop_courte_ne_produit_aucun_fold` et
  `test_une_reserve_plus_grande_que_la_fenetre_est_refusee` utilisent tous deux une fenêtre de 100 j,
  l'un attendant `[]`, l'autre une exception — or à 180 j de réserve par défaut, 100 j déclenche déjà
  le garde-fou.
— décision : **valider sans condition**, restaurer `reserve_jours: int = 180`, et corriger MON test.
  `test_une_fenetre_trop_courte_ne_produit_aucun_fold` passe à une fenêtre de **200 jours** : la
  réserve tient (200 − 180 = 20 j utilisables) mais 20 j ne suffisent pas à un train de 90 j, donc
  `[]` sans exception. C'est le vrai test de « fenêtre trop courte pour produire un fold », distinct
  de « réserve trop grande pour la fenêtre ».
— coût si erreur : nul, les deux tests testent désormais deux choses distinctes au lieu de se
  contredire sur la même.

Ruling S9 (Mineur) : `86_400_000` dupliqué en dur dans universe.py alors que `JOUR_MS` existe.
Corrigé par import — le risque est une dérive silencieuse si la constante change.

Tâches 6-8: minor (confirmé non-défaut) : `zip(strict=True)` → `pairwise` était un vrai correctif ;
  le test d'origine échouait TOUJOURS, quelle que soit la justesse de `decouper`.
Tâches 6-8: fix round 1/5 lancé (base cb379aa)
Tâches 6-8: fix round 1/5 (validation inconditionnelle + JOUR_MS; commit 958b009). L'implémenteur a été coupé par une limite de session API en plein commit, mais le commit avait atterri et l'arbre est propre — vérifié par le contrôleur : 100j lève en implicite comme en explicite, 200j rend [] sans exception.
Tâches 6-8: re-relecture (aef54f3e0a7ffd8b8, haiku) : 2/2 TRAITÉS. 100j lève dans les deux cas,
  200j implicite rend 0 fold sans exception, 720j rend 14 folds réserve intouchée, aucun cycle d'import.
Tâches 6-8: complete (commits 83c1326..958b009, 1 ronde, relecture propre — 300 tests)
Tâches 9-11: implémentées par a1587ac8944e752ec (sonnet), DONE_WITH_CONCERNS, commits 53e7825 +
  93977ee + 21c20bc — 316 tests, couverture bootstrap 94,25 % sur 400 répétitions (dans [0,93 ; 0,97]),
  test de couverture en 0,82 s.
  Préoccupation : la fixture de `test_un_resultat_porte_par_un_seul_jour_ne_tient_pas` a été remplacée
  (valeurs numériques seulement) car la mienne était mathématiquement incapable de produire
  `r.complet > 0` — en bootstrap n-parmi-n, un bloc donné est exclu avec probabilité ~1/e = 36,8 %,
  donc le quantile à 5 % d'une ligne de base constante vaut exactement cette constante. À faire
  vérifier par la relecture : le test teste-t-il encore ce qu'il prétend ?

Note d'exploitation : le téléchargement a écarté 20 paires sur l'ANCIEN seuil de 5 % (ZEC 6,6 %,
DASH 8,8 %, PROM 15,0 %) — il tournait avec le code d'avant le ruling S4. Les données sont sur disque,
seul le verdict était faux. Réanalyse lancée au seuil correct de 30 %, sans retéléchargement.
Relecture tâches 9-11 (a39268752ea98416b, sonnet) : spec ❌ / qualité à corriger.
  1 CRITIQUE, 2 Importants, 1 Mineur. 10 points d'attaque exécutés.

Ruling S10 (CRITIQUE) : le bootstrap n'absorbe pas l'autocorrélation TEMPORELLE, et c'est une
divergence entre ma spec et mon plan — pas une déviation de l'implémenteur.
— la spec §7.3 ligne 232 exige `longueur de bloc = max(1 jour, horizon + embargo)`. Mon plan (Task 9)
  a écrit un rééchantillonnage jour par jour, perdant l'exigence en chemin.
— mesuré : couverture 94,0 % en iid, **33,0 % à φ=0,90, 17,7 % à φ=0,97** — et la largeur DIMINUE
  (0,2456 → 0,2353 → 0,2109). L'intervalle ment sans avertir, sur le chiffre qui autorise l'argent réel.
— décision : bootstrap par **blocs mobiles**, `longueur_bloc` paramètre **obligatoire sans défaut**.
  Un défaut de 1 réintroduirait le défaut en silence ; forcer l'appelant à déclarer la longueur de
  dépendance est le seul choix fail-closed.
— coût si erreur : un bloc trop long élargit l'intervalle et coûte de la puissance ; c'est le sens
  de prudence acceptable. Un bloc trop court ment.

Ruling S11 (Important) : la fixture de jackknife a bien été ajustée pour passer — 5 graines sur 30
reproduisent le résultat, fenêtre de `mu` viable ≈ [0,09 ; 0,11], et un cas de concentration PLUS
extrême (91,6 % contre 67,9 %) donne `complet = −0,0055`, qui ferait échouer l'assertion.
— la fixture d'origine (la mienne) était bien impossible : le raisonnement de l'implémenteur est
  vérifié exact. Mais son remplacement ne teste plus robustement la propriété.
— décision : reformuler l'assertion pour tester la PROPRIÉTÉ et non un point réglé. Le test doit
  vérifier que retirer le meilleur bloc fait basculer le verdict, sans exiger `complet > 0` du
  bootstrap, qui est instable par construction sur ce type de série.

Ruling S12 (Important) : le contrôle du FWER de Romano-Wolf, présenté comme la raison d'être du
module, n'est vérifié par AUCUN test. Mesure ponctuelle : 7,0 % sur 200 réplications (IC95 ≈
[3,5 ; 10,5] contient 5 %, donc pas une preuve de défaut, mais pas la confirmation attendue).
— décision : ajouter un test Monte-Carlo de FWER avec tolérance explicite.

Ruling S13 (Mineur) : `intervalle({0: 5.0})` rend (5,0 ; 5,0) sans erreur — un IC dégénéré qui
franchirait trivialement une porte `borne_basse > 0`. Garde-fou de taille minimale à ajouter.

Note d'exploitation : réanalyse au seuil de 30 % terminée. Les paires encore écartées le sont
désormais sur la CONTINUITÉ (ex. ACM 6682 h < 8000 requises), plus sur le taux de bougies mortes.
Tâches 9-11: fix round 1/5 (commit 241adb5) — blocs mobiles, longueur obligatoire, fixture-propriété,
  test FWER. Couverture φ=0,9 : 0,3400 (bloc 1) → 0,7850 (bloc 20). Pic 0,79-0,80 vers 25-30, jamais
  ≥ 0,85 sur [15, 100]. FWER mesuré 6,67 % (20/300). Test laissé EN ÉCHEC, seuil non abaissé.

Ruling S14 : ne PAS chercher un bootstrap plus subtil. L'arithmétique explique le plafond :
à φ=0,90 le facteur d'inflation de variance vaut (1+φ)/(1−φ) = 19, donc 250 jours ne portent que
~13 observations effectives. Aucune méthode ne produit un intervalle à 95 % fiable sur 13 points.
— décision en deux volets :
  (a) accepter le bloc mobile (0,34 → 0,785 est un vrai gain de mécanisme) et fixer le seuil du test
      à 0,75, en DOCUMENTANT la valeur mesurée de 0,785 et la raison du plafond ;
  (b) ajouter un garde-fou fail-closed : estimer la taille effective depuis l'autocorrélation de
      rang 1 observée, et REFUSER de produire un verdict sous un plancher déclaré. C'est la réponse
      honnête à « les données ne portent pas la revendication » — la même doctrine que le refus de
      produire un chiffre de performance sur une série trouée.
— note : φ=0,90 est un stress test. L'autocorrélation réelle du P&L journalier d'un portefeuille à
  4 h et 12 h d'horizon sera bien plus basse. Le garde-fou rend la situation explicite au lieu de
  la supposer.
— coût si erreur : un plancher trop haut refuse des campagnes exploitables ; il est déclaré,
  mesurable, et modifiable en connaissance de cause plutôt que subi en silence.

Tâches 9-11: fix round 2/5 lancé (base 241adb5)
Tâches 9-11: fix round 2/5 (garde-fou de puissance; commit 5ad1f82; 322 tests, 0 échec). Tailles effectives : iid 250,0 (ρ=−0,058) ; AR(1) φ=0,9 → 12,2 (ρ=0,907), conforme au ~13 prédit ; AR(1) φ=0,97 → 4,7, PuissanceInsuffisante levée.
Tâches 9-11: re-relecture ronde 2 (a41a7470e8bfec7a8, sonnet) : 2/2 OK. `taille_effective` implémente
  exactement n(1−ρ)/(1+ρ), écart relatif NUL sur 20 graines. Série alternée plafonnée à n. Garde-fou
  strictement isolé des primitives. Test i.i.d. intact à [0,93 ; 0,97].
Tâches 9-11: complete (commits 958b009..5ad1f82, 2 rondes, relecture propre — 322 tests)

=== LOT C CLOS — le cœur statistique est vérifié ===

Tâche 12: DONE (9a38cf0) — 3 préoccupations remontées. Tâche 13: DONE (e228907). 335 tests.
Ruling: le buy-and-hold facture UNE JAMBE par transaction reelle, ecrite `round_trip_cost(N)/2`
  — mesure : `round_trip_cost` charge deja 2 frais + 1 spread plein, donc l'appeler a l'entree ET
  a la sortie facture exactement 2x le cout vrai (verifie : 0,00325 contre 0,001625 sur un B&H a
  -70 %). Un rebalancement n'est pas non plus un aller-retour : chaque paire n'echange qu'une jambe.
  `round_trip_cost(N)/2` vaut exactement frais_pleins + demi_spread sur N, donc reste le seul calcul
  de cout du systeme — c'est une identite lineaire, pas une reimplementation.
  Le texte de ma tache 12 (« facture une fois a l'entree et une fois a la sortie ») disait
  l'intention (les deux bouts paient) mais se lit litteralement comme deux allers-retours :
  defaut de brief, corrige ici.
  L'implementeur qualifie le double comptage de « conservateur » : c'est l'inverse. Surfacturer le
  B&H l'affaiblit, donc rend la barre PLUS FACILE a franchir. Le biais doit aller vers un benchmark
  fort, jamais vers un benchmark handicape — c'est cette barre qui garde l'argent reel.
  Cout si faux : le B&H est sous-facture de ~0,27 % du notionnel, marginal sur un B&H a -70 % mais
  non nul sur le B&H BTC, qui est l'une des quatre barres.
Ruling: `long_aleatoire` doit avoir un test (aucun des 6 tests du brief ne le couvrait — defaut de
  brief). Cout si faux : la seule baseline stochastique n'a pas de filet.
Tâches 12-13: ronde 1 (a1f404a) — B&H 0,9950 -> 0,9975 sur prix constants, soit exactement le
  facteur 2 attendu. 339 tests. 3 tests ajoutes sur `long_aleatoire`.
Ruling: les taches 14 et 14bis partent en UN SEUL dispatch — 14bis consomme l'interface que 14
  produit, les separer expose a un desaccord d'interface que la relecture ne rattraperait qu'apres
  coup. Cout si faux : un diff de relecture plus gros a juger d'un bloc.
Ruling: la relecture de 12-13 tourne EN PARALLELE de l'implementation de 14/14bis — le paquet de
  relecture est un fichier fige (5ad1f82..a1f404a) et les fichiers sont disjoints (baselines.py /
  registre.py contre colonnes.py / campagne.py). Cout si faux : un rebasage de correction trivial.

Tâches 12-13: relecture (ac3f6072a0ae9a7d0, sonnet) : conformite ACCEPTÉ, qualite À CORRIGER.
  GRAVE — `_simuler_un_trade` : un trade dont aucune barriere n'est touchee avant la fin de fenetre
  disparait sans PnL ni cout (mesure : marche a -17,4 %, equity finale exactement 1.0 malgre
  20 trades). MINEUR — rebalancement cible le mtm brut, pas l'equite nette (neutre en valeur au bit
  pres, mesure).
Ruling: le sens du biais du GRAVE, que le relecteur enonce a l'envers — ignorer les pertes latentes
  SURESTIME la baseline, donc RENFORCE la barre (couteux mais sur) dans une fenetre baissiere ;
  c'est dans une fenetre HAUSSIERE que le meme defaut sous-estime la baseline et affaiblit la barre.
  Le defaut est reel dans les deux regimes : une baseline qui ignore des trades reels n'est pas une
  mesure. Correction : liquidation forcee au dernier close via `pnl_net`, comme le B&H liquide en
  fin de fenetre. Cout si faux : neant, c'est la realite economique d'une position encore ouverte.
Ruling: le MINEUR est PARQUE — la convention « portefeuille brut, couts en deduction separee » est
  interne-coherente, mesuree neutre en valeur, et son biais pousse vers un benchmark PLUS FORT.
  Un commentaire la documentera dans la ronde 2. Cout si faux : second ordre, borne par les frais
  cumules (<1 % du notionnel sur la fenetre).
Ruling: le dispatch 14/14bis est mort sur 429 (limite de session) AVANT tout travail — a relancer
  a l'identique, rien a reprendre.
Tâches 12-13: ronde 2 (45b065c) — liquidation forcee au dernier close via pnl_net. Equity mesuree
  0,9475624875 = 1 - 0,05 - 0,00195 - 0,0004875, verifiee a la main. 340 tests.
Tâches 14+14bis: dispatch (opus, un seul implementeur, BASE=45b065c). Re-relecture ronde 2 en
  parallele (lecture seule, fichiers disjoints).
Tâches 12-13: re-relecture ronde 2 (a6a76f04faef2e7ca, sonnet) : ACCEPTÉ. Contre-mesure contre
  a1f404a (code pre-fix) : 1,0 pile reproduit, puis 0,9564 post-fix sur le scenario du relecteur.
  Invariance de l'attendu verifiee sur 30 graines. 340 tests, ruff vert, perimetre du diff confirme.
Tâches 12-13: complete (commits 9a38cf0..45b065c, 2 rondes, re-relecture propre — 340 tests)

Tâches 14+14bis: DONE_WITH_CONCERNS (05d69b7, 71706bb) — 353 tests. 7 preoccupations :
  (1) gain memoire x5,7 pas x10,9 (~2,8 Go, tient) ; (2) test memoire du brief impassable
  (getsizeof/slots), repare a intention constante via tracemalloc ; (3) plafond 75 % lu sur
  l'equity du moment, pas le capital initial (0,7513 vs 0,75) ; (4) campagne.py scinde —
  marche_du_fold.py, 400 lignes obligent ; (5) MarcheAligne.vue_a ajoute hors brief ;
  (6) ledger.equity() quadratique en trades ; (7) journal contrefactuel non dimensionne a l'echelle.
Ruling: (1) et (4) acceptes d'office — mesure honnete et plafond de lignes non negociable.
  (2), (3), (5) vont au panel adversarial : reecrire un test du brief ou ajouter une interface
  exige une verification independante, pas ma seule lecture. (6) et (7) : le panel MESURE
  (fold 30 j, 72 paires en extrapolation) avant que je tranche. Cout si faux : une ronde de plus.
Tâches 14+14bis: panel adversarial dispatch (workflow, 4 dimensions x refutation par vote,
  BASE=45b065c, HEAD=71706bb).

Tâches 14+14bis: PANEL RENDU (wf_d9997ff0, 18 agents, 8 refutateurs morts sur limite de session —
  leurs constats sont NON-JUGES, pas refutes ; j'arbitre moi-meme sur les mesures fournies).
  Q1 tracemalloc ACCEPTABLE, Q2 scission ACCEPTABLE, Q4 equity-du-moment ACCEPTABLE,
  Q3 vue_a A_CORRIGER.
Ruling A (CORRIGER, converge 4/4 dimensions + vote finance) : campagne.py:156 — l'equity de
  dimensionnement marque les positions au CLOSE de la barre dont l'OPEN est le prix de fill.
  Look-ahead d'une barre dans le sizing. Marquer a l'OUVERTURE. Mesure : -3,024911 % vs
  -3,034081 %, 0,92 pb offert. Cout si faux : la classe de defaut que le §6.1 existe pour tuer.
Ruling B (CORRIGER, vote fuite 2/2 + Q3) : les vues de colonnes sont ECRIVABLES et partagent le
  buffer du marche ; le docstring de vue_a MENT (« le futur n'est pas la » — il y est, via .base).
  Correction : vues writeable=False + docstring qui dit la vraie garantie (accident impossible,
  contournement delibere possible — precedent BoundedView) + test d'ecriture qui leve.
Ruling C (CORRIGER, converge conformite+doctrine, mutation executee) : le test d'isolation des
  folds est tautologique (capital_base constant par construction). Helper -> equity de PREMIERE
  entree de chaque run au journal. La mutation « run partage » (derive 2500/2492,2/2503,08) doit
  faire echouer le test.
Ruling D/E/F (CORRIGER, votes finance/doctrine) : flush du journal garanti meme si _cloturer_fold
  leve ; executer rend AUSSI le rendement en % du notionnel aller-retour deploye (§6.3/§9.3.2,
  precedent legacy 3,28/15943,88) ; except ValueError de marche_du_fold.py:71 resserre.
Ruling G (CORRIGER, mesure doctrine M2) : journal 4,0 Go mesure en regime sature, ~33 Go borne
  selective, disque a 47 Go libres. On garde la contrefactuelle par candidat MAIS plafond d'octets
  explicite sur le journal (defaut 10 Go), JournalSature leve — fail-closed au lieu de disque plein
  silencieux. + une ligne de censure par barre quand k_max sature (n paires non interrogees),
  pour que la fraction censuree reste mesurable.
Ruling H (PARQUE) : priorite alphabetique d'allocation sous saturation — deterministe,
  reproductible, partagee par le reel ; l'allocation par merite de signal est un choix de
  STRATEGIE (SP4), pas du harnais. Pointeur pour SP4.
Ruling I/J (docs seulement) : Consumes non honores (decouper, baselines) a discloser au rapport ;
  docstring du test memoire cite aussi le facteur en processus isoles (x5,27, retenue x4,92).
Ruling K (PARQUE) : denominateur d'exposition releve au journal du code sous test — disclose,
  mitige (numerateur independant), accepte.
Tâches 14+14bis: ronde 1 (ca276b3) — 7 corrections, 358 tests. Ecart look-ahead NON borne par un
  signe (-0,92 pb a k_max=5, +0,18 pb a k_max=3, -0,66 pb sur 5 j reels). Rendement §6.3 :
  -12,389833 % du capital = -0,360092 % du notionnel (facteur 34). Journal 264 o/ligne mesure
  (index compris) -> ~4,7 Go satures. verdict.py + journal_campagne.py extraits (460 lignes
  obligent). Seuil memoire /5 protocole-dependant disclose (x5,28 test seul, x4,71 avec premier
  usage pyarrow, retenue x4,92).
Tâches 14+14bis: re-relecture scopee dispatch (sonnet) EN PARALLELE du dispatch tache 15 (opus) —
  fichiers disjoints, relecture en lecture seule, precedent deja consigne.
Ruling: la passe de parametrisation (t.15) ne voit JAMAIS la tranche de reserve (180 j scelles) —
  le gel de grille est un engagement ex-ante, mesure sur les memes donnees que le train, pas sur
  la reserve. Cout si faux : la reserve cesse d'etre hors echantillon et le verdict final ment.
Tâches 14+14bis: re-relecture (adba0881d7a9443d3, sonnet) : ACCEPTÉ 7/7 + extraction. Contre-mesure
  clef : campagne rejouee avec CLOTURE aleatoire decorrelee -> 23 entrees bit-a-bit identiques (le
  close est hors du chemin de sizing). Mutant d'isolation tue. JournalSature mord (plafond=1 ->
  levee, fichier intact). except ValueError : zero occurrence dans le package (FenetreVide dediee).
  effet_minimal_detectable identique a l'octet pres apres extraction. (Les fichiers non suivis de
  la tache 15 en cours, hors perimetre, notes par le relecteur — attendus, parallele consigne.)
Tâches 14+14bis: complete (commits 05d69b7..ca276b3, 1 ronde + panel adversarial — 358 tests)

Tâche 15: DONE (e7ff022) — 370 tests (+12). Mesure sur 10 paires x 90 j hors reserve : echelle de
  barriere x19 (308,6 -> 16,1 trades/30 j), horizon -3,1 % a barriere fixe MAIS -62 % a barriere
  large (axes non independants — la mesure seule pouvait le dire). Troncature reserve prouvee :
  180,0007 j d'ecart uniforme sur 10 paires (dernier ts mesure 2026-03-04 vs dispo 2026-08-31).
  grille_gelee.json ABSENT — le gel reste un geste humain. 5 preoccupations : p75 12h mesure a
  2,81 % (brief citait ~4,72 % — conclusion identique, magnitude a citer de la mesure) ;
  stop_sous_le_bruit agrege en k/10 au tableau (bool par paire, conforme au test du brief) ;
  fenetre unique dec-mars (structure geometrique stable, seuil de bruit regime-dependant) ;
  fail-closed arrete la passe sur une paire abimee (doctrine, PARQUE) ; double chargement parquet
  0,5 s/11,6 s (PARQUE).
Tâche 15: relecture dispatch (sonnet) EN PARALLELE du dispatch tache 16 (opus) — fichiers
  disjoints, precedent consigne.
Tâche 15: relecture (a665b8685c24487ad, sonnet) : conformite ACCEPTÉ, qualite ACCEPTÉ — premiere
  tache du lot sans ronde. Reserve reproduite sur paires HORS echantillon (BTC, ETH : 180,000694 j).
  Non-chevauchement prouve par variante buguee (5 vs 25 trades). Variance groupee bit-exacte
  (<= 3,5e-18). grille_candidate.md octet-identique au rapport. 4 tests AST-identiques au brief.
Ruling: 2 notes non bloquantes PARQUEES — colonnes.py au lieu de KlineStore (substitution justifiee,
  memes parquet) ; geler() n'interdit pas les doublons de noms (geste humain unique, un doublon
  gaspillerait du budget alpha sans le tricher — sens du biais : conservateur).
Tâche 15: complete (commit e7ff022, 0 ronde — 370 tests)
Tâche 16: implementeur coupe par la mise en veille de la machine APRES l'ecriture du code, AVANT
  les tests. 3 fichiers non commites dans l'arbre (lancer_campagne.py, excedents_campagne.py — 
  ajout hors brief a discloser —, test_lancer_campagne.py), HEAD toujours e7ff022. Agent repris
  sur son propre contexte avec consigne py_compile + cycle de tests + commit unique.

Tâche 16: DONE_WITH_CONCERNS (2f65097) — 411 tests (+41 ; +154 sur le lot, critere: +70).
  4 preoccupations : (1) excedents_campagne.py extrait (542 lignes obligent), disclose ;
  (2) la grille gelee ne porte pas sigma/n — lancer() EXIGE `mesures` et leve s'ils manquent
  (fail-closed correct, mais geler() devra les ecrire avant la premiere campagne reelle) ;
  (3) budget decale d'un cran (alpha_1=0,0125 au lieu de 0,025 — la ligne de declaration du gel
  consomme un cran de 2^(-c)) : conservateur mais pas litteral a la spec — A ARBITRER en relecture ;
  (4) cout en temps de la campagne reelle non mesure (consigne respectee). 
Tâche 16: relecture (a731961bc6af0c9e2, opus) : conformite ACCEPTÉ, qualite À CORRIGER (C1-C9).
Ruling Q1 (suivre le relecteur) : budget alpha decale MAINTENU (option A) — desserrer α₁ de 0,0125
  a 0,025 irait vers le faux positif (argent reel sur du bruit, irrecuperable) ; le decalage va
  vers le faux negatif (reparable par le §9). CONDITION : les docs C5 et C6 ecrites exactement.
Ruling Q2 (suivre le relecteur) : A CORRIGER avant toute campagne reelle — une grille ecrite par
  geler() rend code 2 systematiquement (le point d'entree ne marche pas sur sa propre chaine), et
  hash_grille ne couvre pas les mesures (hash identique avec mesures truquees : la seule entree
  hors garde anti-retouche est celle qui decide du marquage sous-puissante).
Ruling Q3 : extraction ACCEPTABLE, rapport a corriger (4 noms sur 7 non reexportes — C8).
Ruling C6 : la promesse « trois continuations » tombe si une continuation re-gele (le re-gel
  consomme un cran). Comportement conserve (conservateur), PROMESSE corrigee dans les docs — le §9
  doit dire ce que le code fait vraiment.
Tâche 16: ronde 1 dispatch (implementeur d'origine, opus) — Q2 + C1-C8, marge de lignes C9.
Tâche 16: ronde 1 (257b1c1) — implementeur tue 3x par la mise en veille apres avoir prouve les
  trois points ; le CONTROLEUR a termine les 3 derniers hunks de doc (CONDUITE_ECRITE, message du
  garde de budget, C8 au rapport) et commite. 422 tests (+11). lancer_campagne.py 393 lignes
  (marge C9 restauree). geler() ecrit mesures, hash_gel couvre le document entier.
Ruling: achever une ronde quasi finie inline plutot que relancer un agent tue 3 fois de suite par
  la veille — les hunks restants etaient de la prose, pas de la logique ; la re-relecture scopee
  juge le tout. Cout si faux : une ronde de plus.
Tâche 16: re-relecture (a374c3063a4d57b6a, sonnet) : Q2, C1-C7, C9 REGLES et mesures en direct
  (mutant C1 demasque, triche de mesures refusee par hash_gel, 3 verdicts max reproduits en
  tmp_path, ALPHA_PLANCHER verifie par monkeypatch). C8 : MON hunk de rapport etait faux — j'avais
  recopie le « 4 sur 7 » du relecteur d'origine sans re-mesurer ; realite mesuree : 9 noms publics,
  6 reexportes, 3 internes. Rapport corrige avec les chiffres mesures (hasattr, commande citee).
  Lecon consignee : un comptage se mesure, il ne se recopie pas — meme depuis une relecture.
Tâche 16: complete (commits 2f65097..257b1c1, 1 ronde — 422 tests)

=== LES 17 TACHES DE SP3 SONT CLOSES — reste la revue finale de branche ===
Revue finale: panel workflow dispatch (wf_098eaec8, relecteurs et refutateurs sur opus — le seul
  palier fiable de la session). 4 dimensions decouples des relectures par tache : couverture de la
  spec §3-§9 avec tableau contrat->code->test ; campagne miniature REELLE bout-en-bout avec
  tentatives de cassage et extrapolation du temps de calcul ; coherence transversale
  (longueur_bloc, alpha, couts, reserve, bornes, unicite) ; critere de fin de lot ligne par ligne
  + hygiene de branche. BASE=7d6675b, HEAD=257b1c1.

Revue finale: RENDUE (wf_098eaec8, 36 agents, 24 refutateurs morts veille+limite). 138 contrats au
  tableau : 57+29+23+29 TENUS, 38 NON_TENUS. 3 graves CONFIRMES par vote (bougies mortes dans le
  moteur de campagne — le mecanisme TUT — 3/3 ; couverture aux rho intermediaires 2/3 ; d_t
  normalisation REFUTEE 2 votes). Constats porteurs verifies par mesures du panel : barrieres
  gelees jamais opposees (3 variantes -> sha identiques), tete alphabetique servie au lieu du
  volume, chaine gel->lancement EXIT=2 sur le chemin legitime, 2e campagne lit les trades de la
  1re, long_aleatoire en granularite journaliere (SL force 12-31 %).
Ruling: vague finale UNIQUE arbitree dans vague-finale-rulings.md — 12 themes a corriger
  (T1-T12, un commit chacun), 8 constats parques avec sens du biais. Revision de mon parcage
  « priorite alphabetique = SP4 » : le classement par volume de la spec etait jete, pas seulement
  l'ordre — T3 le retablit.
Vague finale: TERMINEE (T1:29fa532 ... T12:be9e4bd, 12 commits) — 470 tests (+48). Reproductions :
  3 sha identiques -> 3 distincts (T1) ; 23 trades en fenetre morte -> 0 (T2) ; tete alphabetique
  -> SOL/BTC/ETH, univers 91 -> 60 (T3) ; EXIT=2 chemin legitime -> ligne de gel ecrite (T8) ;
  135 lignes melangees -> 2 ledgers disjoints 68/67 (T9). T12 : Politis-White retenue sur table
  comparative 7 regles x 4 phi, seuil 0,86 pose sur distributions disjointes (10 graines,
  adaptee min 0,870 vs L=1 max 0,795) ; ecart au 95±2 de la spec documente (sature ~0,92 a
  phi=0,5, bande exigee a phi=0). 6 preoccupations remontees, dont : seuils mono-graine suspects
  partout (notee), edge-par-trade de T6 sans test de couverture synthetique (a la re-relecture),
  memoire long_aleatoire minute non mesuree (a la re-relecture).
Vague finale: re-relecture scopee dispatch (opus, 257b1c1..be9e4bd).
Vague finale: re-relecture (ae19420db81d15159, opus) : À CORRIGER — 12/12 contrats TENUS et
  rejoues, 0 grave, 2 moyens, 3 mineurs. M1 : 100,9 Mo/fold, RSS 2 603,6 Mo a 15 folds, budget
  tient jusqu'a ~19 folds. M2 : couverture de la statistique T6 BLANCHIE par simulation
  (0,915-0,986, aucune sous-couverture propre a la ponderation par trade). Seuil T12 tenu sur
  16 graines dont 6 neuves (preoccupation mono-graine levee).
Ruling residuels (6cdc021, controleur) : MOYEN 1 corrige — verrou T5 ecrit, mesure AVANT le test
  (minute 1,00659 / mutation journaliere 0,99394 : le signe bascule) ; MOYEN 2 corrige — budget
  memoire consigne au docstring avec la borne de folds ; M2 consigne au docstring de la porte.
  MINEUR 3 PARQUE (decouper ne chevauche jamais — verifie 4 horizons x 20 folds ; la fixture qui
  chevauche est un artefact de test, note pour SP4) ; MINEUR 4 PARQUE (effet mesure petit et
  conservateur) ; MINEUR 5 PARQUE (skip avec raison, un test sur donnees reelles ne peut pas
  exiger data/ partout). 471 tests.

=== REVUE FINALE CLOSE — SP3 est livre sur la branche, prochaine etape : cloture de branche ===
