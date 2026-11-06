# Resistance BTC v0 : resultats et strategie candidate

## Decision

**Aucune strategie validee pour le reel.** Le prototype est implemente dans
`tbot/recherche`, sans branchement au bot actif ni au lanceur de campagne.
Le candidat a conserver pour la recherche est `atr_rsi_tendance`, sans Fibonacci.
C'est un choix POST-HOC parmi huit variantes, pas un resultat confirmatoire.
La grille gelee, le registre alpha et le ledger de campagne restent inchanges.

Le resultat n'est pas une strategie "en beton" : le faible gain historique ne
resiste pas au stress de cout eleve, et les deux dernieres annees sont negatives.
Il serait trompeur d'empiler de nouveaux indicateurs jusqu'a embellir ce passe.

## Ce qui a ete mesure

- Crypto spot Binance, pas Forex, DAX ou CAC 40.
- Juillet 2020 a decembre 2025, toutes annees deja observees : aucune reserve lue.
- 6 226 occurrences sources, 426 paires et 728 947 273 bougies minute preparees.
- Huit variantes declarees avant ce calcul, trois niveaux de cout, sans
  optimisation automatique des seuils. Specification dans
  `docs/specs/2026-09-09-resistance-btc-exploratoire.md`.
- Portefeuille initial 500 USDT, trois positions maximum, risque nominal au stop
  de 0.5 % par position, plafond 20 % par position et 60 % au total.
- Entrees decalees d'une minute, sorties minute, volume nul et prix manquants
  explicites, meme moteur de PnL/barrieres/taille que T-Bot.

Artefacts complets : `data/recherche/resistance_btc_v0_20260909/`.
`declaration.json` contient les configurations et empreintes prises avant mesure;
`resultats.json`, `rapport.md` et les parquets contiennent les 24 simulations.
Le cache source utilise etait `/private/tmp/tbot-exploration-20260909`.
Une copie durable est conservee dans `data/recherche/exploration_source_20260909`.
Relance descriptive uniquement, vers un nouveau dossier (le lanceur refuse
d'ecraser les resultats existants) :

```sh
.venv/bin/python -B scripts/explorer_resistance.py \
  --source-exploration data/recherche/exploration_source_20260909 \
  --sortie data/recherche/resistance_btc_reproduction
```

Une reproduction des memes donnees ne constitue pas un nouveau test independant.

## Comparaisons exploitables

Cout de base : 7.5 bps de commission par jambe et 7 bps de spread, soit environ
0.22 % aller-retour. Rendements cumules, et non rendements annuels.

| Variante | Trades | Capital final USDT | Rendement | Drawdown horaire |
|---|---:|---:|---:|---:|
| ATR + tendance BTC | 642 | 492.22 | -1.56 % | -29.86 % |
| ATR + Fibonacci | 555 | 435.34 | -12.93 % | -27.15 % |
| ATR + retracement temoin | 585 | 430.60 | -13.88 % | -31.81 % |
| ATR + RSI + tendance BTC | 556 | 550.02 | +10.00 % | -14.95 % |
| ATR + RSI + tendance + Fibonacci | 194 | 442.31 | -11.54 % | -19.44 % |

Trois autres variantes, `fixe`, `atr` et `atr_rsi`, ont une sortie non resolue.
Leur simulation bloque ensuite les nouvelles entrees et applique un scenario
explicite de perte totale a cette position. Leurs capitaux finaux ne sont donc
PAS des performances de portefeuilles normalement executes sur toute la periode.
Les zeros annuels apres arret de `atr_rsi` ne sont pas de la stabilite.

- `fixe` et `atr` : FTM_USDT, entree 2025-01-13 02:01 UTC;
  sortie toujours indisponible a la limite du 2025-01-14 03:01 UTC.
- `atr_rsi` : HNT_USDT, entree 2022-10-13 11:01 UTC;
  sortie toujours indisponible a la limite du 2022-10-14 12:01 UTC.

Cela signale un besoin de traitement des interruptions de cotation et des
evenements de marche, pas une permission de supprimer ces trades a posteriori.
La cause de chaque interruption n'a pas ete etablie par ce calcul.

## Ce que les indicateurs apportent ici

L'ajout du RSI a ATR + tendance ameliore descriptivement le portefeuille dans
cette comparaison. Cela ne prouve ni une causalite, ni la robustesse du filtre.
L'ATR est un outil de dimensionnement de la sortie; son avantage economique
sur un stop fixe n'est pas etabli, les variantes sans filtre etant interrompues.

Fibonacci n'apporte pas de justification suffisante : sa variante seule reste
perdante, son temoin aussi, et son ajout au candidat fait passer le rendement
de +10.00 % a -11.54 %. Ce constat concerne CES ancres et CES seuils, pas toutes
les strategies possibles utilisant Fibonacci.

Definitions utilisees :
[RSI](https://www.fidelity.com/learning-center/trading-investing/technical-analysis/technical-indicator-guide/RSI),
[ATR](https://www.fidelity.com/learning-center/trading-investing/technical-analysis/technical-indicator-guide/atr),
[Fibonacci](https://www.binance.com/en/academy/articles/a-guide-to-mastering-fibonacci-retracement).
Ces references expliquent les indicateurs; les chiffres ci-dessus viennent
uniquement de la simulation locale.

## Regles du candidat, deja implementees

1. Univers liquide constitue avec les donnees des 30 jours precedents.
   Signal : chute horaire de BTC sous -2 ecarts-types de ses 720 heures
   precedentes; variation absolue de la paire sous 0.5 ecart-type propre.
2. Confirmer BTC au-dessus de son EMA200 horaire et RSI14 de Wilder de la paire
   entre 40 et 65. Les indicateurs n'utilisent que des bougies closes.
3. Exiger au moins 57 minutes avec volume sur 60, les cinq dernieres vivantes
   et au moins 20 000 USDT de volume horaire approche.
4. Classer par resistance relative, puis liquidite et symbole; retenir les
   places disponibles avant de verifier les remplissages. Acheter une minute
   apres la cloture du signal; annuler si aucun prix executable dans le modele.
5. Stop = 2 ATR14 horaires, converti en pourcentage du close du signal et borne
   entre 1 % et 8 %; objectif = deux fois cette distance; horizon 24 heures.
6. Taille selon les plafonds ci-dessus, limitee aussi a 1 % du volume horaire;
   pas de renforcement, pas de levier, pas de vente a decouvert.
7. Cote trop ancienne : nouvelles entrees bloquees. Sortie impossible pendant
   plus d'une heure apres echeance : simulation invalide, aucune fausse execution.

Le stop ne garantit pas une perte maximale : gaps, frais et liquidite peuvent
augmenter la perte. Ce sont des parametres de simulation, pas une recommandation
de montant a engager en reel.

Convention conservatrice deja appliquee au calcul : a l'echeance, y compris
si la premiere cotation vivante est retardee, un open au-dessus du take-profit
est rempli au take-profit, sans s'attribuer l'amelioration du gap. Un open
sous le stop est rempli a cet open defavorable. Cette asymetrie penalise la
strategie ; elle ne constitue pas une modelisation de file d'attente reelle.

## Fragilites du candidat

- 556 trades mais seulement 225 jours d'entree distincts : les observations
  ne constituent pas 556 paris independants. 229 paires sont representees.
- 500 -> 550.02 USDT en 5.5 ans, environ 1.75 % annualise sur la fenetre totale.
  Profit factor 1.059; 42.63 % de trades gagnants.
- Annees : 2020 partiel +11.62 %, 2021 +11.26 %, 2022 -7.42 %, 2023 +5.34 %,
  2024 -0.73 %, 2025 -8.51 %.
- Cout aller-retour 0.32 % : +2.98 % cumules; cout 0.47 % : -6.72 % cumules.
- Attribution descriptive : FET et SXP contribuent ensemble +50.08 USDT,
  contre +50.02 USDT pour tout le portefeuille. Le reste contribue -0.06 USDT.
  Ce n'est PAS un rejeu sans ces paires : retirer des positions changerait
  l'allocation. Cela montre neanmoins une concentration du gain net.
- Frais uniformes supposes, pas de carnet historique, pas d'arrondis historiques
  aux lots et ticks. Le drawdown horaire peut manquer des creux intraminute.
- Le BTC conserve a 100 % donne +858.67 % sur cette fenetre dans le modele.
  Expositions et risques tres differents : aucun excedent ajuste du risque
  ne peut etre deduit de cette seule comparaison.

## Prochaine etape utile

Conserver ces resultats, y compris les echecs. Ne pas activer le candidat en
reel ni modifier les seuils sur les memes donnees pour retrouver un gain.
La priorite technique est de mesurer les executions en simulation temps reel
(spread, slippage, tailles autorisees, interruptions de cotation). La priorite
de recherche est une comparaison a exposition similaire et une evaluation
sur donnees vraiment independantes, selon un protocole declare avant lecture.
Le budget alpha historique n'est pas reinitialise par cette nouvelle recherche.

## Verification logicielle

204 tests cibles reussis : recherche, moteur, comptabilite/taille et contraintes
structurelles; 28 de ces tests couvrent le nouveau laboratoire. Ruff et les
limites de taille de fichiers/fonctions passent. Les 24 simulations ont termine
et les empreintes des trois fichiers proteges sont inchangees.

La suite elargie, hors trois modules susceptibles de lire le magasin reel, a
ete interrompue pendant sa collecte sans executer de tests, y compris lors de
l'essai sans reecriture des assertions. Elle n'est donc pas declaree reussie.

Maintenance du 2026-09-19 apres revue Claude Code : la borne de debut du rejeu
utilise maintenant la constante DEBUT_MS au lieu de sa valeur dupliquee ;
cinq tests ajoutent une verification de borne et des gaps a l'echeance.
Aucune etude relancee, aucun resultat ni declaration reecrit. Les empreintes
de code dans les artefacts restent celles du calcul original du 2026-09-09.
