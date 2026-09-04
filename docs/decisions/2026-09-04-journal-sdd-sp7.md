# Journal SDD — SP7, la sélection transversale

# SDD ledger — plan: docs/superpowers/plans/2026-09-03-sp7-selection-transversale.md

Spec: docs/specs/2026-09-03-sp7-selection-transversale-design.md. Base: master (SP6, 643 tests).
Branche: sp7-selection-transversale.

## Scan de pre-vol

| Paire / tache | Produit vs consomme | Constat |
|---|---|---|
| T1->T2 | ClassementTransversal (rangs_a, est_parmi) -> SelectionTransversale.tire | signatures coherentes ; extremite {"faible","fort"} des deux cotes |
| T2->T3 | NOMS_SIGNAUX 14 + fabrique(bornes_selection) -> SIGNAUX_PASSE (6 transversaux) + K_MAX_PASSE transmis | le plan nomme le point d'appel du lanceur (_fabrique_par_fold) a mettre a jour aussi |
| T1 interne | _closes_journaliers reutilise depuis indice.py (promotion si prive) | le calcul vit a UN endroit — pas de duplication |
| T1 interne | egalites departagees par l'ordre de `paires` (l'univers) | teste dans les deux sens par inversion d'ordre |
| T2 interne | bornes_selection OBLIGATOIRE pour les noms transversaux, signature a choisir proprement | disclose exige par le plan |
| T3 interne | fixture de passe peut etre trop plate pour des signaux RELATIFS | le plan anticipe l'ajustement disclose |
| T4 | passe reelle detachee, sentinelle | precedent etabli |

Ruling: T1+T2+T3 en UN dispatch (opus, 3 commits), relecture du tout tenant lieu de revue finale
  (petite branche, un perimetre — precedent SP5/SP6), T4 par le controleur apres re-relecture.
  Cout si faux : un angle rate, rattrape par les epinglages et le tableau reel.

Tâches 1-3: DONE (0114750, d497592, 6a9cdbb) — 688 tests (+45). Deux trous auto-fermes (constante
  == litteral indistinguable : k_max fige au lanceur, bornes=3 cote passe — tests qui DEPLACENT la
  constante). Disclosures : bornes_selection obligatoire pour les 14 noms (precedent
  fenetre_record) + poste_visuel mis a jour (revele par la suite) ; un classement par appel
  fabrique portant les 3 fenetres (pas de cache global mutable) ; fixture a 6 paires (2xB minimum
  lisible — 3 paires mouraient sur la garde d'effectif). Preoccupations notees : suite a 7 min 46,
  lanceur/poste a 1-2 lignes du plafond, fixture sans marge d'effectif, cout des classements
  reels, profil disque du regime sature a surveiller en T4.
Tâches 1-3: relecture finale de lot dispatch (opus — tient lieu de revue de branche).
Revue finale (a37c1a295e53299d8, opus) : conformite ACCEPTÉ, qualite ACCEPTÉ, D1/D2/D3
  ACCEPTABLES (D2 : 86 s redondants = 0,48 % du budget, remede minimal note ; pre-vol reel :
  effectif min 54 vs 6 exiges). Allocation par merite PROUVEE : 357/357 trades sur paires elues.
Ruling (PARQUES, aucun bloquant) : C1 assertion des comptes moins forte qu'annoncee (la dispersion
  reelle est dans les JEUX de paires — vrai, note) ; C2 regime degenere effectif==2B des miroirs
  en fixture (discle ici-meme au journal) ; C3 debut_ms jamais relu (precedent indice) ; C4
  docstring podium 3-sur-4 (cosmetique) ; C5 close nul leverait (fail-closed voulu, jamais observe
  sur 15 folds) ; C6 lanceur 399/poste 398 lignes (dette ouverte, prochaine branche qui les touche
  DOIT extraire d'abord).
Tâches 1-3: complete (commits 0114750..6a9cdbb, 0 ronde — 688 tests)
Tâche 4: chronometrage 1 fold lance.
Tâche 4: chronometrage — 160 s/fold (7x plus rapide que la passe n°2 : 3 paires elues par barre).
  Projection ~40 min / 15 folds. Anecdote du fold 0 : fort_20 y "gagne" (1 fold = rien). PASSE N°3
  lancee detachee (log data/mesure_signaux_p03.log, exit .exit, sentinelle 2 h).
Tâche 4: PASSE N°3 TERMINEE — code 1, ABSTENTION, LES 30 CELLULES NEGATIVES. Frequence gratuite
  tenue (medianes 194-2342, concentration ~0,01) : la reponse est sur l'edge seul — faible -0,26 a
  -0,39, fort -0,13 a -0,26 (la force « perd moins », rien de plus). Motif : les cellules haute
  frequence convergent vers ~-0,25/-0,28 = LE PLANCHER DE COUT — edge brut ~zero, le signal ne
  porte pas d'information a ces horizons. Trois familles mesurees, un meme mur : 0,27 % ne laisse
  rien aux regles simples sur ce marche. Residu de veille fold3-fort_10 nettoye. Alpha intact.
Tâche 4: complete (passe reelle livree, artefact _p02)
=== SP7 LIVRE — cloture ===
