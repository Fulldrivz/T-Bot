# Décisions prises par l'agent pendant l'exécution de SP1+SP2

**Date :** 2026-08-30
**Branche :** `sp1-sp2-donnees-moteur`
**Plan :** `docs/superpowers/plans/2026-08-30-sp1-sp2-donnees-et-moteur.md`

Ce document liste **toutes** les décisions que j'ai tranchées sans demander, avec leur
justification et leur coût si elles sont fausses. C'est le seul endroit où elles te
parviennent : relis-les et défais ce qui ne te convient pas.

---

Ruling: travailler sur la branche `sp1-sp2-donnees-moteur` en place plutôt que dans un worktree séparé
— le dépôt est neuf (2 commits de docs), il n'y a aucun travail parallèle dont s'isoler, et la Tâche 14
télécharge ~800 Mo dans `data/` qu'un worktree séparerait du projet
— coût si erreur : nul, une branche peut être déplacée dans un worktree à tout moment.

Ruling C1: `Ledger.cash()` était appelé en T13 sans figurer dans les interfaces produites par T5
— ajouté aux Produces de T5 lors de la relecture du plan
— coût si erreur : nul, corrigé avant exécution.

Ruling C2: renommer `Ledger.open_notional()` en `Ledger.unrealized_pnl()`
— le nom `open_notional` désigne un notionnel dans `position_size(open_notional=...)` (T6) mais un PnL
   latent dans `Ledger` (T5) ; deux sens opposés sous le même nom, dans deux fonctions qui se croisent en T13
— aucun test de T5 ne référence ce nom, le renommage est sans risque
— coût si erreur : nul.

Ruling C3: réécrire `Journal.taux_de_rejet()` sans le motif `or 0`, plutôt que d'assouplir le lint de T7
— le lint interdit `or 0` parce que le legacy avait 247 substitutions de valeur absente ; un lint strict
   qu'on élargit dès sa première collision ne vaut rien. Ici `or 0` normalise un NULL d'agrégat SQL, pas
   une donnée de marché — mais la forme explicite `if x is None` est de toute façon plus claire
— coût si erreur : trois lignes plus verbeuses dans `taux_de_rejet()`.

Ruling C4: réécrire `test_le_taux_de_rejet_total_est_une_alerte_fatale` pour qu'il vérifie que le motif
de rejet apparaît dans le message levé, au lieu d'attendre les chaînes "100"/"toutes" que
l'implémentation spécifiée ne produit pas
— le test aurait échoué tel quel ; son intention (un rejet doit être identifiable) est préservée
— coût si erreur : nul, le test reste distinct de celui qui le précède.

Ruling C5: corriger `.gitignore` (`data/` → `/data/`) moi-même, hors boucle de correction
— le défaut est dans un fichier que J'AI écrit en phase de conception, pas dans la sortie de
   l'implémenteur ; il rendait `tbot/data/__init__.py` et `tests/data/__init__.py` invisibles au
   dépôt, donc absents des paquets de relecture des tâches 8 à 14
— vérifié empiriquement : les deux fichiers apparaissent en `??` après correction, pas avant
— coût si erreur : nul, un motif .gitignore plus étroit ne peut rien casser.

Ruling C6: NE PAS refactorer `pnl_net` pour qu'il appelle `round_trip_cost` ; à la place, ajouter un
test de régression qui lie algébriquement les deux formules sur une grille de paramètres.
— `round_trip_cost(notional, ...)` prend UN notionnel, alors que `pnl_net` applique frais et spread à
   deux jambes évaluées à des prix DIFFÉRENTS. Le faire passer par `round_trip_cost` obligerait à
   choisir le notionnel d'entrée ou de sortie et introduirait une erreur proportionnelle à
   (mouvement de prix × taux de frais). L'arithmétique par jambe actuelle est la plus correcte des deux.
— Le risque réel que la règle « un seul endroit calcule un coût » adresse est la divergence
   SILENCIEUSE. Un test qui assère l'identité sur une grille la rend impossible : toute modification
   de `round_trip_cost` casse le test immédiatement et force une décision délibérée.
— coût si erreur : si quelqu'un modifie un jour `round_trip_cost` de façon incompatible avec une
   comptabilité par jambe, le test échoue — ce qui est le comportement voulu, pas un coût.

Ruling C7: traiter comme bloquants les 2 Mineurs qui cassent `ruff check` (ligne 101 car > 100 dans
test_smoke.py ; B017 `pytest.raises(Exception)` dans test_types.py), au lieu de les différer.
— le critère de fin de lot du plan exige `ruff check` propre ; un mineur qui casse un critère de
   sortie n'est pas mineur.
— coût si erreur : nul.

Ruling C8: corriger le docstring de `PLANCHER_COUT_PCT` (dit 0,2504 % mais la constante vaut 0,27).
— la spec §1.3 arrondit délibérément 0,2504 % à 0,27 % pour couvrir un slippage jamais mesuré ; le
   docstring omettait cette justification, ce qui faisait passer un choix prudent pour une erreur.
— coût si erreur : nul, c'est de la documentation.

Ruling C9: le critère de fin de lot « 95 tests » du plan est désormais faux et doit être lu comme un
plancher, pas une égalité.
— la ronde de correction 1 a ajouté un test paramétré sur 48 combinaisons (grille fee × spread × qty/px)
   qui n'existait pas au moment où j'ai écrit le plan ; le total est déjà à 94 après 7 tâches sur 14
— coût si erreur : nul, un critère « au moins N » est strictement plus sûr qu'un « exactement N ».
Relecture tâches 6-7 (a81e61b84bc597caa, sonnet) : spec ✅ / qualité à corriger.
  1 Critique (trou dans _except_pass), 1 Mineur (_substitutions faux positif sur commentaire de fin de ligne).
  Arithmétique des 4 plafonds de la tâche 6 refaite indépendamment : conforme (340/340/70, cumul 750 exact).

Ruling C10: corriger le trou de `_except_pass` — traiter comme vide tout handler dont les nœuds
non-Pass sont uniquement des `ast.Expr` à valeur constante (chaîne ou Ellipsis).
— le relecteur a démontré le contournement en exécutant l'outil : `except Exception: ...` renvoie `[]`.
   `...` est une construction Python standard, pas un contournement délibéré ; n'importe qui peut
   l'écrire sans intention. La tâche 7 existe uniquement pour empêcher le retour des 403 `except: pass`
   du legacy — un vérificateur qui en rate un donne une fausse assurance, pire que pas de vérificateur.
— coût si erreur : un handler légitimement vide devrait être annoté explicitement, ce qui est souhaitable.

Ruling C11: corriger aussi le Mineur `_substitutions` (commentaire de fin de ligne), contrairement à la
règle « les mineurs ne rentrent pas dans la boucle ».
— il est load-bearing pour les tâches 8 à 14 : mes propres docstrings discutent explicitement les
   substitutions `or 0` du legacy, et un commentaire de fin de ligne mentionnant `or 0` ferait échouer
   `check_limits` à tort, bloquant une tâche pour une fausse alerte.
— coût si erreur : nul, le filtre reste strict sur le code réel.
Tâches 6-7: fix round 1/5 (2 constats traités, 3 tests de non-régression ajoutés; commit eaf1362)
Tâches 6-7: re-relecture ronde 1 (a4eddb34d73bd285e, haiku) : 2/2 constats TRAITÉS, vérifiés en exécutant
  réellement le vérificateur. MAIS 1 régression Importante introduite par le diff de correction.

Ruling C12: la régression `split("#",1)[0]` entre dans la boucle (ronde 2), corrigée par `tokenize`.
— le split naïf tronque aussi sur un `#` situé DANS une chaîne : `s = 'a#b' or 0.0` n'est plus détecté.
   C'est un faux négatif dans le garde-fou, exactement la classe de défaut qu'on vient de corriger à la
   ronde 1 ; accepter un trou connu dans le lint une ronde après en avoir bouché un autre serait incohérent.
— la suggestion fautive vient de MOI (message de la ronde 1), pas de l'implémenteur.
— coût si erreur : `tokenize` est exact sur ce point ; en cas d'échec de tokenisation le repli garde la
   ligne entière, donc sur-signale au lieu de sous-signaler — fail-closed, cohérent avec le principe P2.
Tâches 6-7: fix round 2/5 (régression tokenize traitée; commit c74e97d; 18 tests, 6/6 cas conformes)
Tâches 6-7: re-relecture ronde 2 (aa2dc907f1657f470, haiku) : TRAITÉ, aucune régression.
  Contournements testés et détectés : chaînes multi-lignes, f-strings, chaînes brutes, bytes.
Tâches 6-7: complete (commits e9260b9..c74e97d, 2 rondes, relecture propre)
Tâche 8: implémentée par a0798ad1e25b455f6 (sonnet), DONE, commit b6cd4cd — 105 tests, fixture réelle 12 colonnes.

Ruling C13: la ligne « Produces » du brief 8 annonce `get_klines(...) -> list[list]` alors que le code
verbatim du même brief renvoie `list[Candle]`. L'implémenteur a suivi le code — c'est le bon choix.
— l'annotation du bloc Interfaces était une erreur de ma part au moment d'écrire le plan ; le code et
   les tests sont cohérents entre eux, seule l'annotation ne l'était pas.
— coût si erreur : nul, aucun appelant n'existe encore ; la tâche 14 consommera `list[Candle]`.
Relecture tâche 8 (ae318094e7c314eee, sonnet) : spec ✅ / qualité à corriger.
  Fixture authentifiée indépendamment (n_trades entier non quoté, close_time = open_time + 59999,
  horodatage du jour). Aucun chemin de retour silencieux : le bug exact du legacy est structurellement absent.

Ruling C14: corriger le comptage partiel des rejets (constat Important) malgré mon instruction contraire.
— j'avais explicitement écrit à l'implémenteur « le brief ne te demande pas de gérer ce cas, ne l'ajoute
   pas » pour les bougies aberrantes. Le relecteur a raison contre moi : un compteur de rejets INCOMPLET
   est une version plus subtile du mensonge du legacy. `rejets` afficherait vide pendant que des messages
   sont jetés — c'est « connected=True alors que rien ne parse », un étage plus bas.
— coût si erreur : quelques lignes de plus dans parse_klines ; le risque inverse (un compteur qui ment)
   est celui qui a coûté 41 jours au système précédent.

Ruling C15: accepter que `None` tombe désormais dans `payload_non_liste` et non `payload_vide`,
contrairement à mon instruction de la ronde 1.
— `None` n'est effectivement pas une liste ; le motif est plus informatif que `payload_vide`. Le test
   `test_un_payload_vide_est_un_rejet_compte_pas_un_silence` utilise `[]` et passe toujours.
— coût si erreur : nul, aucun appelant ne discrimine ces deux motifs.

Ruling C16: corriger le constat Important — ajouter des tests pour `analyser()`.
— c'est la fonction qui alimente `raise_if_unusable`, c'est-à-dire le garde-fou qui empêche exactement
   la répétition de l'incident à 21,7 jours de trou motivant toute la tâche 10 ; elle est consommée
   directement par la tâche 14 pour produire le rapport qualité qui conditionne le livrable de SP1.
   Une fonction fail-closed critique sans filet de régression est un vrai trou.
— coût si erreur : cinq tests de plus.

Ruling C17: REQUALIFIER en Important le Mineur sur `KlineStore.ecrire` et amender la tâche 14.
— le relecteur l'a classé Mineur « selon la fréquence d'appel réelle, hors périmètre de ce diff ». Je
   tiens le contexte inter-tâches qu'il n'a pas : `scripts/telecharger_univers.py` (tâche 14) appelle
   `ecrire` une fois par page de 1 000 bougies, soit ~1 000 fois par paire pour 24 mois. Chaque appel
   relit et réécrit tout le fichier → écritures cumulées ~500 M de lignes par paire, ~30 G sur 60 paires.
   Le téléchargement deviendrait infaisable.
— décision : `ecrire` garde sa sémantique (fusion + déduplication + tri, qui est correcte) ; c'est la
   tâche 14 qui doit accumuler et vider par lots d'environ 50 000 bougies, ce qui borne la mémoire et
   ramène le nombre de réécritures à ~20 par paire. Amendement à porter dans le dispatch de la tâche 14.
— coût si erreur : si les lots sont trop gros, la mémoire monte ; 50 000 bougies ≈ 10 Mo, très large marge.

Ruling C18 — CORRECTION DE MON RULING PRÉLIMINAIRE SUR LE WORKTREE.
J'avais écrit au démarrage : « travailler sur la branche en place plutôt que dans un worktree — coût si
erreur : nul ». **C'était faux, et voici la preuve.** Pendant que l'implémenteur des tâches 9-10 écrivait
`tests/data/test_integrity.py`, j'ai lancé `git add -A && git commit` pour committer un amendement du
plan. Les deux agents partagent le même arbre de travail et le même index : mes 54 lignes de tests
d'autrui se sont retrouvées dans le commit `9d86ad3` intitulé « plan: amender la tache 14 ».

Ruling C19: corriger le Critique par tuple + name mangling, ET corriger le docstring qui surpromet.
— stocker un `tuple` tue le vecteur de mutation (le plus dangereux : la liste EST `segment.bougies`) ;
   le name mangling (`__serie`) tue le chemin accidentel — `vue._bougies` n'existe plus.
— un contournement DÉLIBÉRÉ reste possible (`vue._BoundedView__serie`). C'est irréductible en Python :
   même une closure se lit via `__closure__`. Donc la garantie honnête est « impossible par accident,
   contournement délibéré visible en relecture », pas « impossible ».
— **le docstring doit dire exactement ça.** Surpromettre une garantie est le défaut même qui a coûté
   41 jours au legacy (`connected = True` sur un flux mort). Un module qui promet plus qu'il ne tient
   est la maladie, pas le remède.
— coût si erreur : `tuple(bougies)` est O(1) si l'appelant passe déjà un tuple ; la tâche 13 devra
   construire `tuple(segment.bougies)` une fois avant sa boucle, sinon le coût devient quadratique.

Ruling C20: corriger aussi les 2 Importants (protocole d'itération cassé, `raison=None` non validée).
— `for c in vue` lève `LookaheadError` au lieu de s'arrêter : une stratégie honnête écrivant du Python
   parfaitement naturel casse le moteur. Correction par un `__iter__` explicite borné au passé.
— `raison=None` lève une `AttributeError` cryptique au lieu du `ValueError` prévu pour la raison vide.
— coût si erreur : nul.

Ruling C21: corriger par trois changements structurels, pas par des rustines locales.
  (a) try/finally autour de la boucle : la fermeture forcée s'exécute AUSSI sur le chemin d'erreur,
      avec une raison distincte `segment_interrompu` pour que le ledger dise pourquoi.
  (b) inverser l'ordre dans `_ouvrir` : journal AVANT ledger. Une ligne de journal est de
      l'observabilité, une ligne de ledger est du capital — si l'un des deux doit manquer, ce n'est
      pas le capital qui doit être engagé en aveugle.
  (c) valider le contrat de stratégie en tête de `_ouvrir` (raison non vide, stop sous le prix), et en
      cas de manquement : journaliser le rejet PUIS relever.
— point de doctrine tranché : un `stop_px` au-dessus du prix est un BUG de stratégie, pas une condition
  de marché. Le transformer en rejet silencieux masquerait le bug — c'est la maladie du legacy. Il doit
  donc être à la fois journalisé (observabilité) et relevé (bruyant). Les deux, pas l'un ou l'autre.
— coût si erreur : si un jour on veut qu'un segment fautif soit sauté plutôt que propagé, il faudra un
  type d'exception dédié ; aujourd'hui `ValueError` suffit et reste attrapable par l'appelant.

Ruling C22: définir le `Protocol` Strategy annoncé dans les interfaces du brief mais jamais écrit.
— le brief le liste dans « Produces » ; il documente le contrat que les tâches SP4 devront respecter.
— coût si erreur : nul, un Protocol n'a aucun effet à l'exécution.

Ruling C23: corriger la régression à sa CAUSE RACINE, pas seulement à son symptôme.
— le déclencheur trouvé par le relecteur est un `close = -5.0`, que `Candle.__post_init__` accepte
  aujourd'hui : il ne valide que `high >= low` et `volume >= 0`. Or `pnl_net` exige des prix
  strictement positifs. **Deux composants du même système ont des contrats de validité différents** —
  c'est ça, le vrai défaut, et il produira des rendements infinis en SP3 si on le laisse.
— décision : (a) `Candle` refuse tout prix ≤ 0, ce qui aligne son contrat sur celui de `pnl_net` et
  rend le déclencheur inatteignable depuis des données valides ; (b) le `finally` enveloppe quand même
  `_fermer` dans une exception nommée `FermetureImpossible` chaînée, en défense en profondeur.
— coût assumé : (a) casse les aides de test qui construisent des bougies avec `float(i)` à partir de 0
  (prix nuls et `low` négatifs) dans les tâches 11 et 13 ; il faut les décaler. C'est du travail en plus
  en fin de parcours, et je le fais quand même : reporter une mine connue parce qu'on est tard dans le
  chantier est exactement le raisonnement qui a produit le système précédent.
Tâche 13: fix round 2/5 (Candle valide les prix > 0 + FermetureImpossible; commit 7e64f25; 160 tests; seule l'aide de test_clock.py décalée)
Tâche 13: re-relecture ronde 2 (a9f3a40e258ff2fd8, sonnet) : 2/2 TRAITÉS. Validation de prix testée
  contre des données Binance légitimes : micro-prix 1e-8 accepté, volume 0 accepté, bougie plate
  acceptée, fixture réelle parsée sans rejet. Seule l'aide `serie()` de test_clock.py décalée, aucune
  assertion modifiée. Chaîne FermetureImpossible → OperationalError → RuntimeError vérifiée.
Tâche 13: complete (commits 55d4fba..7e64f25, 2 rondes, relecture propre)

Ruling C24: la tâche 14 est livrée en deux temps — implémentation + tests + vérification bout-en-bout
à PETITE échelle (2 paires, ~2 jours) d'abord, puis lancement séparé du téléchargement complet.
— le téléchargement de 24 mois × 60 paires prend plusieurs heures et ~800 Mo ; le faire à l'intérieur
  de la boucle de relecture bloquerait celle-ci pendant des heures sans rien prouver de plus : une
  exécution à petite échelle emprunte exactement le même chemin de code.
— coût si erreur : si un défaut n'apparaît qu'à grande échelle (rate-limit, mémoire), il sera visible
  au lancement complet et corrigeable sans refaire la relecture.

Ruling C25: rattraper dans la tâche 14 le trou de couverture différé de la tâche 8.
— `get_klines` et `get_exchange_symbols` ne sont testés nulle part sur tout SP1 ; la logique de
  filtrage quoteAsset/status de `get_exchange_symbols` n'a jamais été exercée. La tâche 14 est le
  premier endroit où ces deux méthodes sont réellement consommées.
— coût si erreur : deux tests de plus, avec `_get` monkeypatché pour éviter le réseau.
Tâche 14: implémentée par a245235aac9d749f5 (sonnet), DONE, commit 2e20a3b — 167 tests.
  Vérification bout-en-bout 2 paires / 2 jours : 2880 bougies/paire, 0 rejet, 1 segment continu,
  47.98 h, Parquet 87 721 o et 74 438 o. Trou de couverture de la tâche 8 comblé (2 tests monkeypatchés).

Ruling C26: mon estimation de taille dans la spec (~800 Mo) est probablement basse d'un facteur ~2.
— mesuré : 87 721 o pour 2 880 bougies ≈ 30 o/bougie. Sur ~1 M bougies × 60 paires → ~1,8 Go.
  La compression Parquet s'améliore sur de gros fichiers (dictionnaire, séries plus longues), donc le
  chiffre réel sera entre les deux, mais 800 Mo était optimiste.
— coût si erreur : de l'espace disque ; à corriger dans la spec au bilan final.
Relecture tâche 14 (aceca3ea71bce3e76, sonnet) : spec ✅ / qualité à corriger.
  1 Critique + 4 Importants + 3 Mineurs, tous trouvés par des cas écrits au-delà des 5 tests fournis.

Ruling C27 (Critique): `raise_if_unusable` doit EXCLURE la paire, pas tuer le run, et le rapport doit
s'écrire au fur et à mesure.
— le brief dit lui-même « cette paire doit être exclue de l'univers, pas rafistolée » ; le code abandonne
  tout. Après 45 paires téléchargées (des heures), une 46e sous le seuil ferait perdre le rapport entier.
— coût si erreur : nul, l'exclusion est le comportement documenté.

Ruling C28 (Important): `selectionner_univers(taille=1)` perd silencieusement ETHUSDT alors que la
docstring garantit les deux ancres. Décision : lever `ValueError` si `taille` est inférieur au nombre
d'ancres présentes — demander moins de paires que les benchmarks obligatoires est une violation de contrat.
— coût si erreur : un appelant qui voulait vraiment 1 paire devra le dire autrement.

Ruling C29 (Important): le garde-fou ne teste que la liste brute. Un exchange ne renvoyant que des
stablecoins produit `[]` sans erreur, et `main()` écrirait un rapport vide sans que rien n'alerte.
Décision : vérifier aussi la liste filtrée.

Ruling C31 (Important): aligner le seuil du script sur la spec §5.6.
— la spec exige « ≥ 18 mois d'historique » ; le script applique `min_jours=30`. Écart réel entre le
  document de conception et le code, hérité de mon plan.
— décision : `min_jours=540` (≈18 mois) et `min_heures=8000` (≈11 mois de couverture continue, marge
  large puisque les klines Binance sont continues). Les paires trop récentes seront exclues et
  journalisées — ce qui est exactement l'intention de la spec.
— coût si erreur : un univers plus petit que 60 paires si peu de paires ont 18 mois d'historique ; le
  rapport le dira explicitement, ce qui vaut mieux qu'un univers gonflé de paires sans profondeur.

Ruling C32: lancer UNE seule vague de correction couvrant 14 items, dans cet ordre de priorité.
BLOQUANTS
  C1  `reconcile()` n'est JAMAIS appelé par le moteur. La spec §6.2 dit « à chaque cycle, le moteur
      s'arrête ». L'invariant fonctionne (il détecte le bug de frais du legacy) mais son déclenchement
      dépend de « l'appelant y a-t-il pensé » — donc c'est un interrupteur, ce que P2 interdit.
  C2  `Segment` ne valide RIEN. Le relecteur a rejoué le blackout de 21,7 jours et obtenu un trade de
      +188 USDT fabriqué à travers le trou, invariant vert. C'est TUT/USDT reconstitué sur du code
      écrit pour l'empêcher. La garantie tenait par convention d'appel, pas par construction.
  C3  49 candidats évalués sur 50 ne produisent aucune ligne. `taux_de_rejet()` renvoie 0.0 — le
      chiffre exact du legacy (158 entrées / 0 rejet), dans le module écrit pour le corriger.
  I2  `record_entry` accepte qty<=0 et entry_px<=0 que `pnl_net` et `Candle` refusent → ligne
      empoisonnée, invariant incalculable, position infermable. Même classe que la divergence
      Candle/pnl_net déjà corrigée, à un troisième point du contrat.
  #9  `decision_id` sans run_id ni segment → collision GARANTIE au premier walk-forward de SP3.
PRINCIPES NOMMÉS, BON MARCHÉ
  I1 (P7) capital_base modifiable en cours de run, non détecté — le défaut §2.6 du legacy
  I5 (P8) `Intent.pair` jamais confronté à `Segment.pair` : un trade DOGE comptabilisé aux prix BTC
  I6 (P9) `_index` inscriptible : seconde porte vers le futur, non documentée
  I7 (P11) détection de cycle inexistante, linter jamais lancé sur scripts/ et tools/
LIVRABLE SP1
  I3  `heures_continues` mesure du temps écoulé, pas des données : 49,95 h annoncées pour 16,67 h
      réelles. Or MIN_HEURES=8000 décide de l'univers entier.
  I9  reprise sur interruption absente (spec §5.2) : une coupure à la 45e paire refait tout
  #12 tri croissant des klines supposé, jamais vérifié → boucle infinie ou trou silencieux
ROBUSTESSE
  I10 `_corrompre_pour_test` livrée dans le ledger de production
  M4  `except Exception` dans le finally : un KeyboardInterrupt laisse une position orpheline en silence

Ruling C33: NE PAS lancer le téléchargement complet avant cette vague. I3 change la sémantique du
seuil qui décide de l'univers et I9 ajoute la reprise — lancer 5 h de téléchargement avant serait à refaire.

