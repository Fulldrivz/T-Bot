# Journal SDD — SP6, la passe n°2

# SDD ledger — plan: docs/superpowers/plans/2026-09-03-sp6-passe-2.md

Spec: docs/specs/2026-09-03-sp6-passe-2-design.md. Base: master (SP5, 600 tests).
Branche: sp6-passe-2.

## Scan de pre-vol

| Paire / tache | Produit vs consomme | Constat |
|---|---|---|
| T1->T2 | proximite_du_bas_a/drawdown_a + seuil_proximite/seuil_profondeur -> CreuxPartiel/Profondeur et fabrique | signatures coherentes des deux cotes |
| T2->T3 | NOMS_SIGNAUX (8) et cablage -> SIGNAUX_PASSE (6) itere par la passe | T3 change la boucle de NOMS_SIGNAUX vers SIGNAUX_PASSE et la garde d'exhaustivite l.326 — nomme dans le plan |
| T2 interne | SIGNAUX_D_INDICE appelle classe(indice, fenetre_record) — les nouveaux ont d'autres parametres | le plan l'anticipe : branches nommees hors du dict |
| T1 interne | seuils mesures sur jours clos du train, fenetre de reference 60 j, minimum 30 jours | coherent avec l'exigence spec (>= 30 jours clos) |
| T4 | passe reelle detachee, sentinelle controleur | precedent etabli, sequencement post-relecture |

Ruling: T1+T2+T3 partent en UN dispatch (opus, 3 commits) — meme sous-systeme, T3 depend de T2 ;
  une relecture du tout puis T4 par le controleur. La relecture de lot tient lieu de revue finale
  (petite branche, un perimetre — precedent SP5). Cout si faux : un angle rate, rattrape par les
  epinglages et le tableau reel.

Tâches 1-3: DONE (ee6a749, 430838c, d905802) — 640 tests (+40), 12/12 mutations mordues (dont
  « retirer le controle du jeu » — pas mordue au 1er essai, epinglage renforce). 5 coupures de
  veille traversees, purge de bytecode bornee au code (find . parcourait .venv et data/).
Ruling: W=20 j pour creux_partiel/profondeur APPROUVE — le 60 j du §2 est arithmetiquement
  infaisable dans le pseudo-fold (fenetre de 60 mange les 60 jours de seuils : 0 observation,
  mesure et leve par SeuilNonMesurable) ; 20 est la plus longue fenetre DEJA DECLAREE au §2 qui
  laisse une marge (40 obs). L'arithmetique est epinglee. Cout si faux : l'hypothese testee est
  « proximite du bas de 20 j », pas 60 — a dire au tableau.
Ruling (a implementer en ronde post-relecture, AVANT T4) : la fenetre d'ESTIMATION des seuils
  = les 60 DERNIERS jours du train recu, partout — en passe (train de 60 j : tout), en campagne
  (train de 90 j : les 60 derniers). Sans cela le seuil de campagne differerait de celui que la
  passe a mesure (40 vs 70 obs) — la classe de defaut que le ruling « mesurable = deployable »
  (SP4-W4) a deja tuee pour R. Cout si faux : un seuil de campagne non mesure par la passe.
Tâches 1-3: relecture dispatch (sonnet).
Tâches 1-3: relecture (a61685d456bdc7549, sonnet) : conformite ACCEPTÉ, qualite ACCEPTÉ, D1 et D2
  ACCEPTABLES (arithmetique reproduite : 0 obs a W=60, 40 a W=20 ; fixture 66 j : 5/6 tirent).
  2 mineurs differes : docstrings « 62 j » perimees (l.92,106), « 24 a 96 barres » imprecis
  (18-72 reel). 43 verifications de formule a la main, 0 ecart.
Tâches 1-3: ronde 1 dispatch (ruling fenetre d'estimation + 2 poussieres).
Tâches 1-3: ronde 1 (12c5e29) — 643 tests (+3), 3/3 mutations mordues. FENETRE_ESTIMATION_JOURS=60,
  borne sur l'ECHANTILLON (le lookback de chaque observation reste libre). Preuve a deux regimes
  (seuils bornes != train entier, == 60 derniers). L'epinglage compte double : 60->90 serait
  invisible en passe, visible seulement l'alpha consomme. Poussieres corrigees (66 j, 18-72).
Tâches 1-3: re-relecture scopee dispatch (sonnet).
Tâches 1-3: re-relecture ronde 1 (ac27114849d4fefe1, sonnet) : ACCEPTÉ — controle positif/negatif
  de la portee de lecture (jours 10-30 perturbes -> seuil bouge ; jours 0-9 -> rien), train 50 j =
  30 obs pile sans remplissage, 49 j leve, mutation 60->90 mord 3 tests. Mineur differe : la
  docstring « 24 a 96 barres » du code (heritee de d905802) reste fausse — corrigee au rapport
  seulement (poussiere pour la prochaine branche).
Tâches 1-3: complete (commits ee6a749..12c5e29, 1 ronde — 643 tests)
Tâche 4: chronometrage 1 fold lance (6 signaux, ~1,5x la passe n°1 attendu).
Tâche 4: chronometrage — 1176 s/fold (4x la passe n°1 : 30 couples, signaux plus ouvrants).
  Projection ~5 h CPU / 15 folds. PASSE N°2 lancee detachee (log data/mesure_signaux_p02.log,
  exit data/mesure_signaux_p02.exit, sentinelle 8 h).
Tâche 4: PASSE N°2 TERMINEE — code 1, ABSTENTION. LE RESULTAT : la frontiere frequence-edge de la
  famille contrarienne, mesuree monotone — creux_60 +0,311 %/14 tf, creux_40 +0,270/14,
  creux_20 +0,067/25, creux_partiel -0,008/33 (passe la frequence, edge mort), profondeur
  -0,048/43, sommet (controle) negatif partout. AUCUN point de fonctionnement ne satisfait les
  deux barres — la frontiere passe sous le coin du critere. Attendre des donnees ne souleve pas
  un zero et ne change pas la frequence intrinseque : l'option « attendre » est morte pour CETTE
  famille. Cran d'alpha intact.
Tâche 4: complete (passe reelle livree, artefact versionne _p01 du schema neuf)
=== SP6 LIVRE — cloture ===
