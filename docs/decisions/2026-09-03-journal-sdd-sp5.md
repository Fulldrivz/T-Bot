# Journal SDD — SP5, le Poste visuel

# SDD ledger — plan: docs/superpowers/plans/2026-09-02-sp5-poste-visuel.md

Spec: docs/specs/2026-09-02-sp5-poste-visuel-design.md. Base: master (SP4, 584 tests).
Branche: sp5-poste-visuel (depot principal, regime habituel).

## Scan de pre-vol

| Paire / tache | Produit vs consomme | Constat |
|---|---|---|
| T1->T2 | dict {identite, par_paire, equity, agregats} -> rendre_page/ecrire_page | coherent, cles citees des deux cotes |
| T1->T3 | rejouer_et_garder + main (defauts) -> run reel | coherent |
| T2 interne | JSON embarque trie (sort_keys) vs sha-determinisme | coherent |
| chaque tache | tests vs code | corps en commentaires-contrats (precedent SP4 t.8, assume) ; fixtures reutilisees de test_campagne |
| T1 interne | pseudo-fold deja pre-reserve par construction vs garde frontiere | la garde est la ceinture, testee — pas de conflit |

Ruling: les 3 taches partent en UN dispatch (opus, 3 commits, une relecture du tout) — sous-systeme
  petit et couple (T2 cable dans T1, T3 exerce les deux) ; une revue fragmentee n'aurait pas de
  surface propre. Cout si faux : un diff de relecture plus gros.
Ruling: la relecture de lot TIENT LIEU de revue finale de branche (3 taches, ~500 lignes, un seul
  perimetre) — le modele le plus capable (opus) et le diff de branche entier. Cout si faux : un
  angle rate sur un outil qui n'ecrit rien hors data/visuel.

Tâches 1-3: DONE (80d3433, 8e97f32, 4be60dd) — 596 tests (+12). Livraison reelle : page 14,1 Mo,
  fold 14, 17 trades (SOL 7/BTC 5/ETH 5), sorties horizon 9/SL 4/fin 3/TP 1, arbre_propre=true,
  geometrie bit-a-bit celle de la passe (ts_max == publie). Deviation disclosee : equity en ordre
  CHRONOLOGIQUE de sortie (raw_rows trie par paire — un cumul dans cet ordre ne serait pas une
  equity) — a juger en relecture. 6 preoccupations dont : journal 805 Mo/rejeu jamais lu sans
  garde (a la relecture), page 14 Mo sans borne (v2), rendu jamais VU par personne (la relecture
  aura playwright), frontiere_reserve 2 s/appel (parque).
Tâches 1-3: relecture finale de branche dispatch (opus, avec verification navigateur playwright).
Revue finale (a8e0f83e2ea7a0de6, opus, 3 reprises apres stalls/veille) : Conformite ACCEPTÉ,
  Qualite ACCEPTÉ, 3 reserves non bloquantes. VU au navigateur : chandeliers + marqueurs + equity
  == ledger, 0 erreur console, CDN 200, repli verifie CDN coupe. 17 trades == COUNT(*), 9 champs x
  17 en repr() exact. Deviation equity ACCEPTABLE (chronologique exige par spec+lib, valeur finale
  bit-a-bit). 8c RETIRE (0,04 s mesure, pas 2 s).
Ruling: vague unique = C1 (sort_keys detruit l'ordre de volume des onglets + docstring fausse —
  invisible au fold 14 par chance alphabetique) + C2 (equity sans test, 3 assertions) + 8a
  (disclosure du poids du journal + verifier_plafond oppose a data/visuel avant rejeu).
Ruling (PARQUES) : 8b resolution de page (v2 — 2360 bougies visibles max sur 43200, le correctif
  est la resolution 5-15 min qui divise poids ET rend lisible) ; nits visuels (etiquettes
  chevauchantes, repli sans tableaux) -> v2 ; C3 KeyError=code 2 coherent avec le lanceur, assume.
Vague finale: livree (3067800) — 600 tests (+4). ordre_paires embarque (sort_keys garde pour le
  reste), equity testee (tolerance 1e-12 = TOLERANCE_CROISEMENT, 2 ordres de sommation ; points =
  instants de sortie distincts, 12 pour 17 trades reels), plafond de cumul oppose a data/visuel
  avec residu passe a verifier_plafond. poste_visuel.py a 399/400 (note SP suivant).
Vague finale: re-relecture scopee dispatch (sonnet).
Vague finale: re-relecture (a70aeef7c25051441, sonnet) : ACCEPTÉ — mutations mordantes sur equity
  reelle, cas C1 independant (QQQ/BBB/KKK), format d'impression rejoue caractere pour caractere,
  cablage du plafond espionne jusqu'a verifier_plafond. PARQUE (note) : commentaire du test C2
  dit « meme tolerance que le croisement » — en realite 1e-12 relatif vs 1e-9 absolu, plus strict
  et de nature differente ; le test mord, la prose est imprecise (SP suivant).
Tâches 1-3: complete (commits 80d3433..3067800, 1 vague — 600 tests)
=== SP5 LIVRE — cloture ===
