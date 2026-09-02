# Journal SDD — SP4, la première stratégie candidate

Registre intégral du pilotage : rulings avec coût-si-faux, verdicts, panels, mesures.
Précédents : 2026-08-30-rulings-sp1-sp2.md, 2026-08-31-journal-sdd-sp3.md.

# SDD ledger — plan: docs/superpowers/plans/2026-09-01-sp4-premiere-strategie.md

Spec: docs/specs/2026-09-01-sp4-premiere-strategie-design.md (autorite). Base: master (SP3, 471 tests).
Branche: sp4-premiere-strategie (depot principal — le processus de data/ interdit le clonage, regime SP3).

## Scan de pre-vol

| Paire / tache | Produit vs consomme | Constat |
|---|---|---|
| T1->T3 | IndiceDeMarche(debut_ms, jours_fin_ms, valeurs), record_bas_a/record_haut_a | coherent, reconstruction tronquee du test T3 respecte l'ordre des champs |
| T2->T4/T5/T7 | seuil_spike -> dict FadeDeSpike ; heures_favorables -> frozenset Saisonnalite | coherent |
| T3/T4/T5 (meme fichier signaux.py) | ajouts sequentiels | NOMS_SIGNAUX en T3 nomme fade/saisonnalite avant leur existence — chaines pures, pas de reference avant declaration : OK |
| T6->T7 | StrategieSignal(signal, variante) | coherent ; gabarit importe Variante de campagne, aucun import inverse |
| T7->T8/T9 | fabrique_du_fold(..., horizons_ms) ; executer_fold_par_fold | signatures propagees aux 3 sites (verifie au commit du plan) |
| T8 interne | pseudo_fold 60j+1j+29j vs decouper train 90j | geometrie tient ; garde "train trop court" testee |
| T9 interne | decouper(reserve_jours=0) peut refuser | note d'adaptation DANS le plan (ancrage hors reserve par construction) |
| chaque tache | tests vs code specifies | T1/T2 : MarcheAligne.assembler et mutation de volume marques "adapter au harnais" dans le plan meme |

Ruling: la tache 8 porte des corps en commentaires-contrats (signatures+constantes+tests verrouillants
  fournis) au lieu de code verbatim — assume : ecrire 250 lignes non testees dans le plan risquait plus
  d'erreurs que le contrat precis. Consequence : implementeur T8 sur opus, relecture stricte.
  Cout si faux : une ronde de plus.
Ruling: lots de dispatch — T1+T2 (un implementeur, deux commits), T3+T4+T5 (un implementeur, meme
  fichier, trois commits), T6, T7, T8, T9 seuls. Jamais deux implementeurs en parallele.
  Cout si faux : un diff de relecture plus large.

Tâches 1+2: dispatch (sonnet, un implementeur, BASE=50111a0).
Tâches 1+2: DONE_WITH_CONCERNS (b8793f5, d2a1938) — 482 tests (+11). Constat porteur : le code de
  reference du PLAN pour seuil_spike pontait les zones mortes (compactage des closes vivants ->
  faux rendement de -50 % a la jointure) ; test garde verbatim, implementation corrigee en
  fenetres DENSES excluant toute fenetre de 31 bougies touchant une morte. Adaptations au harnais
  anticipees par le plan : MarcheAligne(dict) (pas .assembler), horodatages() est une methode.
Ruling: COHERENCE seuil/signal — FadeDeSpike (t.4) adopte la MEME semantique que seuil_spike
  corrige : rendement sur les 31 dernieres minutes DENSES ; si l'une d'elles est morte -> False
  (le signal n'est pas defini, pas d'entree — ce n'est pas une donnee absente substituee, c'est
  une hypothese non posable) ; si la vue a moins de 31 lignes -> leve. Le seuil et le signal
  partagent le meme estimateur, sinon le p01 mesure une autre grandeur que celle comparee.
  Les tests du brief 4 restent valides tels quels (False attendu sur fenetre mi-morte, levee
  sous 31 lignes). Cout si faux : une ronde. 
Tâches 1+2: relecture dispatch (sonnet) EN PARALLELE du dispatch T3-T5 (sonnet) — fichiers
  disjoints (indice/seuils vs signaux), relecture en lecture seule, precedent SP3 consigne.
Tâches 3-5: DONE (5d8b351, 7b47197, dbeeda3) — 493 tests (+11). Ruling de coherence applique a la
  lettre (fenetres denses, morte -> False, <31 lignes -> leve). Correction de fixture disclosee
  (_vue_avec_chute cassait a n<30 — bug de MON plan, np.linspace a forme fixe). 3 preoccupations :
  fixture (a confirmer en relecture), ts_ms ignore par les signaux de paire (la vue borne deja),
  paire trouee = fade muet sans compteur (la passe le rendra visible via n_trades — note pour la
  relecture de t.8).
Tâches 3-5: relecture dispatch (sonnet) EN PARALLELE du dispatch t.6 (sonnet) — fichiers disjoints.
Tâche 6: DONE (40043df) — 497 tests. 2 preoccupations = choix du plan (propagation fail-closed
  voulue ; contrat des barrieres tenu par la campagne, pas par le gabarit — c'est le design).
  Un noqa E501 sur ligne verbatim du brief, precedent du depot suivi.
Tâche 6: relecture dispatch (sonnet) EN PARALLELE du dispatch t.7 (opus, integration lanceur).
Tâches 3-5: relecture (ab027c26a9c210c74, sonnet) : conformite ACCEPTÉ, qualite ACCEPTÉ.
  Ruling applique et prouve par divergence construite (dense=False vs compacte=True sur chute
  post-morte). Verrou d'etancheite rejoue sur 20 j non monotones : 86 comparaisons, 0 divergence.
  11 tests AST-identiques. (Note du relecteur sur gabarit.py "hors perimetre" = artefact de son
  worktree a dbeeda3, la t.6 etait deja commise — sans objet.)
Tâches 3-5: complete (commits 5d8b351..dbeeda3, 0 ronde — 493 tests)
Tâche 6: relecture (aaa5157b46c757088, sonnet) : conformite ACCEPTÉ, qualite ACCEPTÉ. Identite
  (`is`) des barrieres verifiee, fail-closed traverse sans filet, verbatim au diff pres des fences.
  (Fichiers non suivis d'armement notes = la t.7 en cours, attendu.)
Tâche 6: complete (commit 40043df, 0 ronde — 497 tests)
Tâches 1+2: relecture (a446a975f6a0f96db, sonnet) : conformite ACCEPTÉ, qualite ACCEPTÉ + 1 reserve
  non bloquante. Etancheite prouvee lourdement (marche avec 10 jours futurs delirants -> serie
  bit-a-bit identique ; krach -95 % au-dela de fin_ms -> zero contamination ; bug du plan reproduit
  verbatim -> -0.5 au lieu de 0.0). 
Ruling (reserve PARQUEE, conditionnelle) : dans heures_favorables, une cible entree+horizon tombant
  dans un trou mort sort a la prochaine bougie VIVANTE — horizon effectif variable (mesure : 51 min
  pour 10 demandees ; 16,73 % du marche est mort). Aucun prix fabrique, aucune fuite : un etaleur
  de mesure qui peut mal classer les heures, pas corrompre un verdict (le harnais juge ensuite).
  PARQUE avec CONDITION : si `saisonnalite` gagne la passe (t.8), le durcissement (exclure les
  observations dont le delai reel depasse horizon + 5 min) est OBLIGATOIRE avant la campagne.
  Pointe a la revue finale. Cout si faux : un signal sous-optimal, jamais une barre faussee.
Tâches 1+2: complete (commits b8793f5..d2a1938, 0 ronde — 482 tests)
Tâche 7: DONE (edc349d) — 511 tests (+14). Deviations disclosees : executer_fold_par_fold deplace
  dans armement_signaux (lanceur a 408 sinon, reexporte — import stable) ; fabrique construite dans
  lancer et non main (utilise l'univers COMMUN servi aux baselines — amelioration, coherence SP3).
  Preuve d'equivalence par sha256 des sequences de trades (leve si vide). Test de fuite memoire
  verifie par mutation. 5 preoccupations notees (384/400 lanceur, record=90 sans marge, KeyError
  code 3, pic memoire raisonne pas observe, arme pas tire) — aucune bloquante.
Ruling: le panel adversarial promis sur t.7 et t.8 se tient UNE FOIS, apres t.9, sur la chaine
  entiere armement+passe+tableau reel — attaquer la chaine montee vaut plus que deux panels
  fragmentaires, et la revue finale suit de toute facon. Cout si faux : un defaut de t.7 vit
  quelques heures de plus avant d'etre pris par le panel.
Tâche 7: relecture dispatch (sonnet) EN PARALLELE du dispatch t.8 (opus, la passe).
Tâche 7: relecture (acf03c56186c68c81, sonnet) : conformite ACCEPTÉ, qualite ACCEPTÉ, D1 et D2
  ACCEPTABLES (mesures). Equivalence durcie a 3 folds x 3 variantes, sha identiques. Mutation de
  fuite rejouee sur les 4 branches : mord partout. record=90 : 90 passe, 91 leve — egalite au bit.
Tâche 7: complete (commit edc349d, 0 ronde — 511 tests)
Tâche 8: DONE (06b91f5) — 530 tests (+19). Etancheite structurelle (fold de bout-en-bout sans
  bougie de test : deborder = lever au chargement). Determinisme prouve (2 passes sha-identiques).
  Ecarts assumes : .md sans arrondi (4 decimales masqueraient le franchissement du 0,5 %),
  2 gardes fail-closed ajoutees (rejeu sur bases existantes, folds au meme index), ts_max=None
  ecrit « — ». 6 preoccupations dont : purge 1 j calee sur l'horizon 12 h SANS garde si une grille
  future s'allonge (au panel) ; concentration defavorable aux jeux courts (critere gele, assume) ;
  cout memoire/temps de la passe reelle jamais observe (t.9).
Ruling: la t.9 attend le verdict de la relecture de t.8 AVANT de lancer la passe reelle — son cout
  (4 signaux x 5 variantes x ~15 folds x executer) se paie en heures : on ne le paie pas sur un
  code non relu. La t.9 devra d'abord MESURER le cout sur 1 fold et, au-dela de ~20 min de total
  projete, lancer la passe DETACHEE (precedent du telechargement SP1) avec journal de bord.
Tâche 8: relecture dispatch (sonnet).
Tâche 8: relecture (ad9f4b0da400ad30d, sonnet) : conformite ACCEPTÉ, qualite À CORRIGER — 2 defauts
  structurels attrapes AVANT le calcul reel (la raison meme du sequencement) :
  (1) garde d'etancheite ancree a min(train_fin) global — les pseudo-folds glissants k>=1 jouent
  legitimement au-dela ; 2 folds => GARDE levee, rien d'ecrit ; la t.9 aurait brule des heures pour
  aboutir a une garde. Invariant correct : PAR FOLD, ts consommes du run k < train_fin du fold
  REEL k. (2) JournalSature/ReconciliationError fuient en code 1 = abstention — la confusion 1/3
  que le lanceur avait deja corrigee. Arithmetique du verdict blanchie par cas construits (piege
  du repechage verifie).
Tâche 8: ronde 1 dispatch (implementeur d'origine).
Tâche 8: ronde 1 (a5e0367) — 536 tests (+6). Garde PAR FOLD avec preuve du cas tue par l'ancienne
  (ts_max fold1 >= train_fin fold0, table produite, n_folds=2) ; codes 0/1/2/3 en sous-processus ;
  JournalSature classe 3 ici (arret moteur en pleine mesure) vs 2 au lanceur (refus de budget
  avant verdict) — coherent, disclose. Nit 62j-1ms corrige.
Tâche 8: re-relecture scopee dispatch (sonnet).
Tâche 8: re-relecture ronde 1 (a27010a5f41dc6af4, sonnet) : ACCEPTÉ — scenarios independants
  partout (geometrie standard 90/30/30 sur 2 folds ; cas 3-folds de son cru ; 5e sous-processus
  couvrant le piege inverse : garde injectee -> code 2, jamais 3). Mineur differe : docstring de
  main() en retard d'un code (la constante au-dessus documente les 4).
Tâche 8: complete (commits 06b91f5..a5e0367, 1 ronde — 536 tests)
Tâche 9: dispatch (opus) — integration reelle + chronometrage 1 fold + passe reelle (detachee si
  > ~20 min projetees, precedent du telechargement SP1). BASE=a5e0367.

Tâche 9: PARTIEL (ebbfe1c, test d'integration commis, 537 tests). Chronometrage DECISIF :
  290 s/fold, RSS 1,13 Gio, mort en JournalSature au 19e couple du fold 0 (10,7 Go). Volumetrie :
  359 o/ligne, 11,46 Go/fold, ~172 Go projetes pour 15 folds contre 50 Go libres. Pilote :
  creux_de_marche ne tire jamais au fold 0 -> 2,5 M lignes/couple (rejets structurels maximaux).
  La passe complete n'a PAS ete lancee — physique respectee.
Ruling (correction structurelle, ronde 2 de la t.8) : la passe ne lit JAMAIS son journal — ses
  metriques viennent du ledger seul (courbe_strategie). Donc : bases PAR (fold, signal), metriques
  extraites immediatement, repertoire SUPPRIME avant le signal suivant. Pic disque ~4,5 Go (le
  journal du pire signal), plafond de 10 Go intact, moteur intact, garde de rejeu satisfaite par
  construction (repertoires neufs). La retention d'audit est remplacee par la REPRODUCTIBILITE
  (determinisme sha-prouve : re-executer regenere tout) — doctrine documentee : le journal
  contrefactuel est retenu pour les CAMPAGNES (le verdict), pas pour la passe de selection.
  Cout si faux : re-executer 76 min pour re-auditer, contre 172 Go impossibles.
Tâche 8: ronde 2 (07da0c2) — 539 tests. Bases ephemeres par (fold, signal), extraction puis rmtree,
  doctrine ecrite avec les chiffres. rapport_signaux.py extrait (124 l., rendu seul, zero decision,
  pas de cycle — le partage lancer/rapport_campagne). Preoccupation honnete : la piste d'audit de
  la passe n'existe plus, remplacee par la re-execution deterministe (c'est le ruling).
Tâche 8: re-relecture ronde 2 dispatch (sonnet) — la passe reelle attend son verdict.
Tâche 8: re-relecture ronde 2 (a1e7a62fce6f5187b, sonnet) : ACCEPTÉ — mutation rejouee (rmtree
  avant extraction -> test echoue), chemin d'erreur sain (fautif conserve, zero orphelin), rendus
  ronde1/ronde2 sha-identiques sur meme resultat, pas de cycle d'import.
Tâche 8: complete (definitif) (commits 06b91f5..07da0c2, 2 rondes — 539 tests)
Tâche 9: PASSE REELLE lancee detachee (fenetre 1725931920000..1788198900000, 15 folds, ~76 min
  projetees, log data/mesure_signaux.log, code de sortie dans data/mesure_signaux.exit).
Tâche 9: passe reelle morte en GARDE (code 2) : BERA/USDT, 722 rendements 30 min vivants < 1000
  exiges — paire cotee trop recemment pour la fenetre de seuils du fold. Le fail-closed a tue la
  passe entiere pour une paire non mesurable.
Ruling (ronde 3 de la t.8) : une paire dont un seuil n'est PAS MESURABLE sur la fenetre de seuils
  est ECARTEE DE L'UNIVERS du pseudo-fold ENTIER (les 4 signaux) — pas seulement de fade_de_spike :
  les signaux competitionnent sur le MEME univers ou la comparaison ment. Ecartee AVEC DISCLOSURE
  (liste par fold dans le tableau et le json, avec la raison chiffree) — c'est le precedent exact
  de la volatilite non mesurable du harnais (« ecartee et non classee plate »), pas une
  substitution silencieuse. La passe entiere ne meurt que si l'univers d'un fold devient vide.
Ruling (conditionnel, s'ajoute a celui de saisonnalite) : si fade_de_spike gagne la passe, le meme
  pre-filtre de mesurabilite devient OBLIGATOIRE dans le chemin de campagne (fabrique_du_fold)
  avant tout lancement. Cout si faux : une campagne qui crashe sur une paire jeune.
Tâche 8: ronde 3 (1ed96c2) — 543 tests (+4). Pre-filtre de mesurabilite dans armement_signaux
  (charge paire par paire — bug vue_a sur paire muette au dernier pas attrape par le test),
  disclosure chiffree .md/.json, ordre par volume conserve, univers vide -> garde nommant le fold.
  Preoccupation notee : MOTIF_NON_MESURABLE = correspondance de texte inter-fichiers (fragile) —
  a la re-relecture de peser, et au panel de chaine.
Tâche 8: re-relecture ronde 3 dispatch (sonnet).
Tâche 8: re-relecture ronde 3 (ae5f06b3c4bccf3a1, sonnet, reprise apres coupure DNS) : ACCEPTÉ 6/6.
  Selectivite tenue sous mutation (message mute -> leve ; RuntimeError -> leve). MOTIF_NON_MESURABLE
  juge tolerable sous test (2 occurrences seules, vrai message exerce, rupture fail-closed) —
  SeuilNonMesurable(ValueError) note comme amelioration future non bloquante (differe, revue
  finale). Univers unique partage prouve par espions (1 appel, 4 fabriques, 1 univers distinct).
Tâche 8: complete (definitif, commits 06b91f5..1ed96c2, 3 rondes — 543 tests)
Tâche 9: passe reelle RELANCEE detachee (tentative 2 post-rondes).
Tâche 9: passe reelle a ~80 % (fold 12/15, CPU 116 min — la veille a suspendu ~2 h d'horloge sans
  tuer, precedent detache confirme). RESIDU observe : data/bases/fold6-saisonnalite vide et inerte
  (suspecte : veille en plein rmtree) — l'invariant ephemere a rate UNE suppression sous
  suspension. A nettoyer apres la fin ; QUESTION POUR LE PANEL de chaine : le rmtree doit-il etre
  re-tente/verifie (un residu vide ferait refuser un re-run futur par la garde de rejeu).

Tâche 9: PASSE REELLE TERMINEE — code 1, ABSTENTION consignee. 15 folds, etancheite par fold
  prouvee (marge 1 min partout), BERA ecartee au fold 3 avec raison. LE RESULTAT : creux_de_marche
  x 12h-tp8-1c1 est la SEULE cellule positive (+0,311 %/trade net, 219 trades, concentration 9 %),
  recalee uniquement sur la frequence (mediane 14 < 30) ; son miroir sommet_de_marche perd partout
  (-0,24 a -0,27) — discrimination d'hypothese propre : la regle du trader marche a l'etage index,
  dans son sens seulement, avec barrieres larges et lentes. fade et saisonnalite perdent partout.
  Aucune campagne, cran d'alpha intact. Residu fold6-saisonnalite nettoye (vide confirme).
Tâche 9: complete (commit ebbfe1c + passe reelle livree — 543 tests)

=== LES 9 TACHES DE SP4 SONT CLOSES — panel de chaine puis revue finale ===
Precision residu : fold6-saisonnalite contenait un journal.sqlite-journal orphelin (132 Ko, fichier
  de rollback sqlite) — course entre rmtree et une ecriture differee sous suspension de veille.
  Les metriques du fold 6 SONT au tableau (15/15 folds presents) : extraction avant suppression a
  fonctionne. QUESTION PANEL : fermer les connexions sqlite avant rmtree, ou re-tenter la
  suppression — un residu bloque un re-run futur via la garde de rejeu.
Ruling: panel de chaine et revue finale de branche CONSOLIDES en un panel unique (4 dimensions,
  opus, refutation par vote) — la chaine est l'essentiel des +3,5 k lignes de la branche, deux
  panels se recouvriraient. Le panel EST la revue finale au sens SDD (modele le plus capable,
  branche entiere, une seule vague de corrections ensuite). Cout si faux : un angle rate qu'une
  2e passe aurait vu — la contre-mesure est la dimension dediee au tableau.
Revue finale: panel dispatch (BASE=50111a0, HEAD=1ed96c2).

Revue finale: RENDUE (wf_890502b7, 30 agents, 0 erreur — premiere fois). 121 contrats aux tableaux
  (110 TENUS). CORRECTION DE MA LECTURE : la cellule positive echoue sur DEUX barres (edge 0,311
  < 0,5 ET mediane 14 < 30) — mon resume anterieur (« uniquement la frequence ») etait faux.
  Graves confirmes : +0,311 = 3 paires / ~30 jours / corr +0,92 (pas 219 tirages) ; json
  indecomposable ; livrable sans identite qui s'ecrase. Refutes par vote : « rulings conditionnels
  ne survivent pas » (2-1, l'effet ne tient pas — mais base factuelle vraie, W8 la regle) ;
  « +0,311 sous la MDE » (2-1 sur le mecanisme — la porte 0,5 est PLUS severe que la detection ;
  l'arithmetique t=1,39 p=0,17 IC[-0,13;+0,75] est vraie et entre au rapport).
Ruling: vague finale W1-W8 arbitree dans vague-finale-rulings.md, 5 parcages avec sens du biais.
Vague finale: dispatch (opus).
Vague finale: TERMINEE (W1:c3f479e ... W8:a63f8f4) — 584 tests (+41). Mutations d'epinglage toutes
  mordantes (subtilite : purge du bytecode obligatoire, une mutation de meme taille est invisible a
  l'invalidation mtime+taille). Discloses : test R inexistant CREE (le panel l'avait mesure),
  decomposition_signaux.py extrait, Ledger/Journal.close() ajout d'API (finally apres verdict+flush,
  543 tests inchanges), cout du garde lookback ~6 min/passe (assume), nom de livrable versionne.
  docs/decisions SP4 : sera commis a la cloture (precedent SP3).
Vague finale: re-relecture scopee dispatch (opus — derniere porte avant fusion).
Vague finale: re-relecture (a249def6865eed857, opus) : ACCEPTÉ — 0 grave, 0 moyen, 4 mineurs
  informatifs PARQUES : (1) prose « exactement » vs re-association flottante 1e-17 (les tests usent
  approx, seule la prose surpromettait) ; (2) l'imputation W2 ne couvre que la branche ABSTENTION —
  la branche GAGNANT n'impute pas les recales (SP5) ; (3) docstring orpheline armement_signaux:51
  (SP5) ; (4) jours_avec_trade compte des couples (fold,jour), sain tant que glissement >= 29 j —
  documente dans par_fold, un glissement a 28 j double-compterait (SP5). Mutations W6 prouvees
  une-a-une (M1 meme taille attrapee par le seul epinglage). W5 : 122 tests de campagne rejoues
  inchanges, zero fichier sqlite auxiliaire apres passe.

=== REVUE FINALE CLOSE — SP4 est livre sur la branche, cloture ===
