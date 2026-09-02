# Vague finale — arbitrages du contrôleur sur la revue de branche

Source : revue-finale.json (4 dimensions, 138 contrats, refutateurs majoritairement morts —
constats arbitrés par le contrôleur sur les mesures fournies, vérifiées localement quand porteur).

## À CORRIGER dans la vague (un commit par thème, ordre imposé)

**T1 — Les barrières gelées lient la campagne (grave, mesuré : 3 variantes → sha identiques).**
`strategie_fabrique` reçoit la `Variante` ; `_verifier_contrat` refuse (fail-closed) toute intention
dont les barrières diffèrent de `variante.barrieres` ; l'horizon de la variante borne le time-stop.
Test qui verrouille : deux variantes aux barrières différentes ⇒ séquences de trades différentes
(l'empreinte sha du panel comme technique).

**T2 — Bougie morte = bougie absente, dans le moteur de campagne (grave, confirmé 3/3 réfutateurs).**
Une bougie volume==0 : pas de fill, pas d'évaluation de barrière, pas de mark de sizing à son prix
(dernier prix VIVANT pour l'equity). Test : le scénario du panel (fenêtre 100 % morte) ⇒ ZÉRO trade
(l'ancien code en ouvrait 23). Cohérence doctrinale : c'est §6.2, le mécanisme TUT.

**T3 — L'univers du fold sélectionne et ordonne (grave mesuré : tête alphabétique servie).**
`taille` réelle (défaut lu de la spec §4), l'ordre PAR VOLUME DU TRAIN de paires_du_fold est
préservé jusqu'à `_ouvrir_si_possible` (plus de sorted(prix)). Test : la paire au plus gros volume
train est interrogée la première ; une paire hors top-N n'est jamais tradée.
(Révise mon parcage antérieur « priorité alphabétique = choix SP4 » : le classement de la spec
était JETÉ, pas seulement l'ordre d'allocation.)

**T4 — Même univers des deux côtés de la barre (moyen, mesuré : 16 trades hors univers benchmark).**
Les paires écartées par series_journalieres (fenêtre trouée) sont écartées AVANT la campagne :
un seul univers par fold, servi à la stratégie ET aux baselines. Fail-closed si l'écart persiste.

**T5 — long_aleatoire évalue ses barrières en 1 minute (grave, mesuré : SL forcé 12-31 % en
journalier vs ~0 % en minute — baseline écrasée, barre AFFAIBLIE).** _simuler_un_trade reçoit la
série minute de la paire tirée ; sortie à la première barrière en minute, time-stop à l'horizon.

**T6 — La porte oppose les seuils du §7.5 (moyen).** porte_complete ajoute : edge moyen net/trade
≥ 0,5 % ET borne basse unilatérale de l'edge/trade > 0,3 % — conditions NOMMÉES dans echecs.

**T7 — Le coût du verdict ≥ plancher S1.3 (moyen, mesuré : 0,25 % vs 0,27 %).**
SPREAD_BPS_DEFAUT du lanceur passe à 7,0 (2×10 + 7 = 27 bps aller-retour), docstring citant S1.3
et le slippage jamais mesuré que le plancher couvre.

**T8 — La chaîne gel → déclaration → lancement aboutit (grave, mesuré : EXIT=2 sur le chemin
légitime).** `--geler` écrit AUSSI la ligne de déclaration au registre (hash_gel, alpha à
consommer, verdict "gel"). Le document gelé porte sa provenance : fenêtre de mesure, frontière de
réserve (ancre globale), empreinte du magasin, sha_git. Le lanceur ajoute une garde : refus si sa
fenêtre mord la frontière consignée au gel (règle l'ancre per-paire vs globale). --racine route
aussi les SORTIES du script.

**T9 — L'identité du run porte la campagne (grave, mesuré : 2e campagne lit les trades de la 1re).**
Les bases vivent dans racine/<hash_gel[:8]>-<hash_donnees[:8]>/ et run_id est préfixé du hash_gel
court. Test : deux campagnes successives dans la même racine ⇒ ledgers disjoints, comptes intacts.

**T10 — Un fold sans trade est un résultat, pas un crash (moyen, mesuré : ValueError à l'étape 4
emporte toute la campagne).** n_trades==0 sur (fold,variante) ⇒ long_aleatoire := cash pour ce
fold (0 opération = 0 opération, documenté), campagne complète, verdict honnête.

**T11 — Petites contraintes de vérité (un commit) :** rapport nommé campagne_<hash>_<c NN>.md
(plus d'écrasement) ; la ligne de verdict au registre porte la fenêtre exécutée ; codes de sortie
0=retenue, 1=0/N, 2=garde, 3=panne technique ; test anti-TLS balayant TOUS les .py du dépôt ;
.superpowers/ dans .gitignore ; test du fill à open[i+1] sur le MOTEUR DE CAMPAGNE ; test de
_VolumeDesColonnes contre VolumeStore sur une paire réelle.

**T12 — Couverture aux rho intermédiaires (grave, confirmé 2/3 : 0,823 à φ=0,3, 0,740 à φ=0,5,
0,567 à φ=0,7, TOUS passent le garde-fou actuel).** La longueur de bloc s'adapte à la dépendance
MESURÉE : longueur = max(règle actuelle, longueur dérivée du rho de la série au moment du calcul
— mesure la règle candidate AVANT de la figer, documente la mesure). Un test BLOQUANT à φ=0,5 avec
le seuil que TA mesure justifie (écrit avec la mesure dans le docstring, écart à la spec §7.3
documenté). Le garde-fou n_eff reste.

## PARQUÉ avec ruling (ne pas toucher)

- Embargo unique au plus long horizon : direction conservatrice (embargo plus grand que dû). SP4.
- d_t = PnL réalisé au jour de sortie, pas equity marquée : série plus grumeleuse ⇒ variance plus
  haute ⇒ intervalles plus larges ⇒ barre plus dure. Conservateur aux horizons courts de la
  grille. Documenté, revisité si un horizon > 3 j entre en grille.
- B&H jamais rebalancé DANS un fold de 30 j : à fenêtre = période de rebalancement,
  l'équipondération d'entrée EST le rebalancement mensuel. Documenter dans baselines.
- Tamper-evidence du registre (chaînage de hash) : SP4.
- Commit 241adb5 arbre rouge : historique, on ne réécrit pas. Consigné.
- VolumeStore sans appelant : le test T11 couvre l'équivalence ; le retrait éventuel est SP4.
- INTERVALLE_MS/JOUR_MS définis deux fois : consolidation cosmétique, SP4.
- DataQualityReport sans contrôle debut/fin ; règle de pondération non déclarée : la garde de
  frontière T8 couvre le risque opérant ; le reste est documentation SP4.
