# Faisabilité de SP11 sur indices CFD avec 100-500 € — les chiffres avant la stratégie

> Déclaration factuelle du 2026-09-19 (Claude Code, lot FAISA-SP11-001 de `BRAINSTORM.md`).
> Statut : **entrant pour une décision du propriétaire (★5)**, pas une recommandation de
> trader, pas une spécification gelée. Aucun compte, aucun cours, aucun ordre. Les
> spécifications citées sont celles des pages publiques FXCM lues ce jour ; les conditions
> d'un compte réel (entité, marge, spread effectif) peuvent différer et priment.

## 1. Pourquoi ce document existe

Le cadrage SP11 (`docs/specs/2026-09-19-sp11-cadrage-fxcm.md`, §7 et §10) exige que lot
minimal, valeur du point, marge et exposition soient contrôlés avant toute entrée, et
laisse « faisabilité selon capital » en décision ouverte. Ce document fait le calcul avec
les chiffres publics, pour que la décision soit informée. Le cadrage du propriétaire est
inchangé : capital 100-500 €, edge prouvé avant l'argent réel, 150 trades/an au réel.

## 2. Spécifications publiques FXCM relevées le 2026-09-19

| Instrument | Sous-jacent | Valeur du point par contrat | Spread cible | Financement | Dividendes | Source |
|---|---|---:|---:|---|---|---|
| GER30 (DAX) | DAX index future ; 250 contrats FXCM = 1 future | **€0,10 / point** | 1,3 point | oui (rollover) | indice total return : réinvestis, pas d'ajustement | `fxcm.com/eu/help/indices-ger30/` |
| FRA40 (CAC 40) | CAC 40 future ; 100 contrats FXCM = 1 future | **€0,10 / point** | 1 point | oui (rollover) | ajustements la veille du détachement | `fxcm.com/eu/help/indices-fra40/` |

Autres mentions lues : « FXCM indices do not expire » ; « pas de distance minimale de stop »
(FRA40) ; horaires « sujets au changement d'heure » et détaillés dans un PDF séparé (non lu
ici) ; marge « selon le type de compte », visible dans la plateforme (non lue ici).
Règle générale de la clientèle de détail en Europe, **sourcée** : décision ESMA du 23 mars 2018
(communiqué « ESMA agrees to prohibit binary options and restrict CFDs to protect retail
investors », esma.europa.eu, relu le 2026-09-19) : levier maximal **20:1 sur les indices
majeurs** (soit 5 % de marge initiale), 30:1 sur les paires majeures, 10:1 sur les indices non
majeurs, 2:1 sur les crypto-actifs ; **clôture forcée à 50 % de la marge requise** par compte ;
**protection contre le solde négatif** par compte. Ces mesures temporaires ont ensuite été
reprises par les autorités nationales ; l'entité et le statut du compte du propriétaire
(détail ou professionnel) fixent la règle réellement applicable — à relever sur le compte.

## 3. Arithmétique, hypothèses explicites

Niveaux d'indice pris **en ordre de grandeur** ; tout est linéaire, le propriétaire
remplace par le niveau du jour. Capital de référence : 500 € (et 100 € entre parenthèses).

| | GER30 | FRA40 |
|---|---:|---:|
| Niveau supposé | ~20 000 pts | ~8 000 pts |
| Notionnel d'UN contrat (niveau × €0,10) | ~€2 000 | ~€800 |
| Notionnel / capital 500 € (100 €) | 4,0× (20×) | 1,6× (8×) |
| Marge à 5 % pour UN contrat | ~€100 | ~€40 |
| Coût d'un aller-retour au spread CIBLE (payé une fois ; l'exécution réelle n'est pas mesurée ici) | 1,3 pt = **0,0065 %** | 1 pt = **0,0125 %** |
| Même coût, rappel crypto (fee BNB + spread, campagnes 1-2) | 0,22 % | 0,22 % |
| Mouvement adverse de 0,5 % sur UN contrat | €10 = 2,0 % du capital (10 %) | €4 = 0,8 % (4 %) |
| Mouvement adverse de 3 % (journée de crise) sur UN contrat | €60 = 12 % (60 %) | €24 = 4,8 % (24 %) |
| Risque admis par la règle crypto (0,5 % du capital par trade) | €2,50 (€0,50) | €2,50 (€0,50) |
| Stop compatible avec cette règle sur UN contrat | 25 pts = 0,125 % | 25 pts = 0,31 % |

Deux faits en découlent, indépendants des niveaux exacts :

1. **Le coût par aller-retour au spread cible est 20 à 35 fois plus bas** que celui qui a
   tué toutes les familles crypto. C'est l'argument économique de SP11 ; il reste à confirmer
   en exécution réelle (spread effectif à l'heure de la fenêtre, glissement, financement).
2. **Un seul contrat vaut 1,6 à 4 fois le capital.** Sans marge, aucun des deux indices
   n'est tradable à 500 €, et a fortiori à 100 €. Avec la règle de risque du laboratoire
   crypto (`tbot/core/sizing.py::position_size`, `risk_pct = 0,005`), le stop admissible
   sur un contrat GER30 serait de 25 points, soit 0,125 % — vraisemblablement à l'intérieur
   du bruit d'une heure de DAX (ordre de grandeur de mémoire, **non mesuré ici** : à mesurer
   sur les données quand elles existeront). Cette règle, transposée telle quelle, rend SP11
   inexécutable.

## 4. Ce que cela change pour la doctrine

Le laboratoire crypto est spot, sans levier, et la doctrine n'a jamais eu à se prononcer
sur la marge. Un CFD indice est **intrinsèquement** un produit sur marge : la seule façon
de tenir un contrat avec 500 € est d'accepter une exposition supérieure au capital.
Ce n'est pas un détail d'implémentation, c'est une décision de périmètre. La dérive de
session (cadrage §6) n'a pas de stop : son risque par trade est le mouvement adverse sur
la fenêtre, pas une distance de stop ; la règle de taille doit donc être réécrite pour
SP11, avant tout prix.

## 5. Les trois issues possibles (★5, décision du propriétaire)

| Issue | Ce qu'elle implique | Ce qu'elle coûte |
|---|---|---|
| **A — Marge plafonnée, écrite** | Autoriser la marge CFD avec un plafond de notionnel déclaré (ex. ≤ 2× le capital ⇒ FRA40 un contrat à 500 € ; GER30 exclu sous 1 000 €) et une règle de risque SP11 déclarée (ex. perte maximale tolérée par trade sur un mouvement de 3 % ≤ 5 % du capital) | Une exposition supérieure au capital ; une perte peut dépasser la marge déposée |
| **B — Capital plus élevé** | Relever le capital de SP11 (ex. 2 000-5 000 €) pour que UN contrat respecte une règle de risque proche de celle du crypto | Plus d'argent réel en jeu le jour J ; rien avant un edge prouvé |
| **C — FRA40 seul, un contrat** | Commencer par l'instrument le moins éloigné du capital (un contrat ≈ 1,6× 500 €, donc **avec marge quand même**, plafond ≈ 2×) ; GER30 en second laboratoire | Un seul instrument ⇒ une seule hypothèse, pas de dépendance croisée à contrôler mais pas de diversification ; ne dispense pas de la décision sur la marge |

Aucune de ces issues ne suppose un compte réel : elles conditionnent le **protocole**
(taille, risque, plafond) qui doit être gelé avant la première cotation réelle. La bascule
vers le Forex (micro-lots à ~€1 000 de notionnel, même ordre de grandeur) ne résout pas
la question, elle la déplace.

## 6. Ce que ce document ne dit pas

Il ne mesure aucune performance, ne recommande aucune taille, n'ouvre aucun compte, ne
lit aucun cours. Les niveaux d'indice sont des hypothèses de calcul. Les conditions réelles
(marge, spread effectif, horaires, financement) seront relevées sur le compte du
propriétaire, horodatées, et consignées dans le manifeste SP11 avant toute mesure.
