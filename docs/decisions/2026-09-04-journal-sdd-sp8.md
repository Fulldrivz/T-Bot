# Journal SDD — SP8, la passe exploratoire longue

# SDD ledger — plan: docs/superpowers/plans/2026-09-04-sp8-passe-exploratoire-longue.md

Spec: docs/specs/2026-09-04-sp8-passe-exploratoire-longue-design.md. Base: master (SP7, 688 tests).
Branche: sp8-passe-exploratoire.

## Scan de pre-vol

| Paire / tache | Produit vs consomme | Constat |
|---|---|---|
| T1->T2 | executer(fee_bps) + excedents(fee_bps) -> mode hypothetique transmet fee du document | coherent, 5 sites de FEE_BPS_DEFAUT nommes avec lignes |
| T2 interne | declaration JSON ecrite AVANT le code qui la lit (Step 1) | l'engagement precede la mesure — voulu |
| T2 interne | lecteur refuse hash_gel ET exige exploratoire:true ; signaux bornes a NOMS_SIGNAUX | double verrou coherent |
| T2 interne | censure lue du ledger dans mesurer_couple (qui lit deja ts_max) | meme source, pas de recalcul |
| T2 interne | horizon 7 j vs fenetre de jeu 29 j : censure structurelle ~25 % | affichee, pas contournee (spec §6) |
| T1 interne | defauts inchanges -> les 688 tests d'avant doivent passer tels quels | critere de fin explicite |
| interdits | lancer_campagne.py (399) et poste_visuel.py (398) intouchables | verifie au diff de branche |

Ruling: T1+T2 en UN dispatch (opus, 2 commits), relecture du tout tenant lieu de revue finale
  (branche courte, un perimetre — precedent SP5-SP7), T3 par le controleur apres re-relecture.
  Cout si faux : un angle rate, rattrape par epinglages et tableau reel.

Tâches 1-2: DONE (26cd948, 2b5cf36) — 710 tests (+22), 688 d'avant inchanges a T1, mutation du
  fichier de declaration mordante. Ecarts discloses : series_journalieres SANS fee_bps (elle ne
  facture rien — un parametre ignore serait une API qui ment ; mon plan sur-listait) ; garde neuve
  dans courbe_strategie (ledger ecrit a un autre taux que l'annonce -> leve) ; compagnon
  jeu_de_passe (geometrie gelee), decision au script, re-exports stables. Interdits respectes
  (lanceur/poste intouches). Preoccupations : mesurer_signaux 399/400 ; Identite.hash_gel
  bi-semantique (cle json historique) ; relancer l'exploratoire n'est garde que par le bandeau.
Tâches 1-2: relecture finale de lot dispatch (opus).
Revue finale (a4b1d205748a05ac1, opus) : conformite ACCEPTÉ, qualite ACCEPTÉ, D1/D2/D3 ACCEPTABLES
  (55 controles, 0 KO, censure recomptee en SQL, mutation de declaration mordante).
Ruling (PARQUES, 6 constats non bloquants) : (1) cout_aller_retour_pct re-derive le cout a la main
  (rapport_signaux:244) — violation douce du « seul endroit », egale aux valeurs reelles, divergente
  aux exotiques : A CORRIGER par la prochaine branche qui touche rapport_signaux ; (2) deux
  variantes homonymes non refusees au lecteur (meurent en aval, fail-closed tardif — note) ;
  (3) mesurer_signaux a 400/400 SOUS LA METRIQUE DE L'OUTIL (pas 399 wc -l) : zero marge, toute
  retouche future = extraction OBLIGATOIRE d'abord ; (4) poste_visuel garde FEE_BPS_DEFAUT en dur —
  une cellule exploratoire s'y re-mesurerait a 10,0 : note pour un futur --fee-bps du poste ;
  (5) Identite.hash_gel bi-semantique, surcharge contenue (aucun consommateur registre) ;
  (6) prose a 100 colonnes, cosmetique. 
Tâches 1-2: complete (commits 26cd948..2b5cf36, 0 ronde — 710 tests)
Tâche 3: chronometrage 1 fold lance.
Tâche 3: chrono — 1er essai GARDE « aucun fold » (embargo 7 j : il faut ~127 j utiles, la fenetre
  de chrono n'en avait que 121 — la garde a fait son travail) ; fenetre elargie a 308 j -> 1 fold,
  413 s. Projection ~96 min / 14 folds (l'embargo long mange le 15e). PASSE EXPLORATOIRE lancee
  detachee (log data/mesure_signaux_expl.log, exit .exit, sentinelle 3 h).
Tâche 3: PASSE EXPLORATOIRE TERMINEE — code 1 (la barre de frequence seule bloque TOUT). LE
  RESULTAT : le gradient EXPLOSE aux horizons longs — les 12 cellules creux positives (+0,93 a
  +3,27 %/trade net a 0,20 %), la barre d'edge pulverisee partout, le controle negatif a 1-3 j.
  Decomposition de la cellule vedette (creux_40 x 3j-tp25) : 7/2 folds positifs, +2,76 sans le
  meilleur fold, 6 paires, 23 jours distincts sur 14 mois, EMD propre ~2,8 < edge 3,27 MEME au
  alpha de campagne. Caveats honnetes : n=63, selection sur 18 cellules, entrees intra-episode
  correlees, controle bruite-positif a 7 j (n=40, mediane 0), censure 14-25 % aux horizons longs.
  La barre mediane>=30 est STRUCTURELLEMENT inaccessible aux signaux rares — le noeud de la
  decision du proprietaire (pre-ecrit en spec §6). Alpha intact.
Tâche 3: complete (passe exploratoire livree)
=== SP8 LIVRE — cloture ===
