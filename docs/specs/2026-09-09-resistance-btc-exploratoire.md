# Resistance relative a BTC : laboratoire exploratoire v0

Statut : exploration POST-HOC, aucune validation, aucun ordre reel. Le verdict
`creux_40` et son registre sont fermes et restent intacts. Cette recherche ne
reinitialise pas un budget alpha. Source : exploration du 2026-09-09,
`/private/tmp/tbot-exploration-20260909`, dont les premieres mesures sont deja vues.

## Question et bornes

Les cryptos qui resistent a un choc baissier horaire de BTC gardent-elles un
interet apres execution minute, gestion du risque et limitation du portefeuille ?
Bougies autorisees : [2020-07-01, 2026-01-01) UTC. Aucune extension vers la reserve
du 2026-03-04T17:19Z. Toutes les annees, y compris 2025, sont exploratoires.

Le signal reprend les occurrences deja definies : BTC r1h < -2 sigma horaire
des 720 heures precedentes; |r1h paire| < 0.5 sigma propre. Top 60 quotidien
par liquidite passee, espacement 24 h par paire. Les rendements futurs contenus
dans l'ancien fichier d'evenements ne sont pas fournis a la strategie.

## Regles posees avant cette nouvelle mesure

- Liquidite obligatoire : >=57 minutes avec volume sur les 60 dernieres minutes
  closes, cinq dernieres minutes vivantes, volume quote approche >=20 000 USDT/h.
- Entree a la minute exactement une minute APRES la cloture horaire du signal;
  si cette minute manque ou n'a aucun volume, annulation, sans prix de repli.
- Un signal ne reserve pas la place d'un autre candidat non rempli au meme instant :
  choix des trois places disponibles AVANT de verifier les ouvertures.
- Detention maximale 24 h. A echeance : premiere minute vivante dans l'heure qui
  suit; jamais fermeture retroactive au dernier prix avant une interruption.
- Stops/TP intraminute : fonction `tbot.engine.barrieres.evaluer`, stop prioritaire
  si les deux sont touches; gap sous stop rempli a l'open. A l'echeance, sortie
  au prix d'ouverture, sans lire le high/low de cette minute pour la choisir.
- Une sortie impossible reste explicitement non resolue. Le portefeuille concerne
  est invalide, arrete ses nouvelles entrees et presente un scenario de perte totale
  de cette position, jamais une execution fictive a prix zero.
- Simulation : 500 USDT initiaux, risque nominal au stop 0.5 % du capital,
  au plus trois positions, 20 % par position et 60 % du portefeuille; taille
  <=1 % du volume quote de l'heure du signal; minimum notionnel du moteur.
- Priorite : resistance relative horaire decroissante, puis volume, puis symbole.
  Taille et valorisation utilisent uniquement des prix disponibles a l'instant.
- Marques agees de plus de 15 minutes : nouvelles entrees bloquees. Drawdown
  mesure sur grille horaire, pas presente comme drawdown intraminute garanti.
- Frais 7.5 bps par jambe, spread 7 bps; deux stress : spread 17 et 32 bps.
  Les prix OHLCV ne remplacent pas le carnet ni les regles historiques des lots.

## Huit variantes, sans recherche automatique de seuils

1. `fixe` : stop 8 %, TP 16 %.
2. `atr` : stop 2 ATR14 horaires / close du signal, borne a [1 %, 8 %], TP 2R.
3. `atr_rsi` : ATR + RSI14 de Wilder entre 40 et 65 inclus.
4. `atr_tendance` : ATR + BTC au-dessus de son EMA200 horaire.
5. `atr_fibonacci` : ATR + retracement dans [0.382, 0.618].
6. `atr_retracement_temoin` : ATR + zone [0.250, 0.486], meme largeur que Fibonacci.
7. `atr_rsi_tendance` : ATR + RSI + tendance.
8. `atr_complet` : ATR + RSI + tendance + Fibonacci.

Fibonacci : plus-bas puis plus-haut chronologiquement ordonnes dans les 168
heures deja closes, retracement = (haut-close)/(haut-bas). Si ordre inverse,
donnees trouees ou amplitude nulle, le filtre refuse. Aucun pivot confirme avec
des bougies futures. Le temoin sert a ne pas attribuer aux ratios de Fibonacci
un effet provenant simplement d'un retracement quelconque.

RSI et ATR sont amorces par une moyenne arithmetique puis lissage Wilder;
EMA amorcee par SMA200. Les trous reinitialisent les lissages, sans remplissage.
Pour une serie parfaitement plate, RSI=50 par convention explicite.

## Mesure et conduite

Comparer les huit variantes aux trois couts, les annees et les pertes extremes;
publier aussi les refus de liquidite, tailles nulles, sorties retardees et non
resolues. Ne pas supprimer une variante qui echoue. Pas de nouveau p-value de
campagne, pas de selection automatique d'un gagnant, pas de branchement au live.
Les indicateurs ne seront recommandes que comme hypotheses si leur contribution
est stable; une hausse du score in-sample ne constitue pas une validation.

Le module reste sous `tbot/recherche`, avec une commande distincte du lanceur
de campagne. Les calculs de barrieres, taille et PnL reutilisent les fonctions
existantes. Sources et configurations sont empreintees avant les mesures.

Definitions : [RSI](https://www.fidelity.com/learning-center/trading-investing/technical-analysis/technical-indicator-guide/RSI),
[ATR](https://www.fidelity.com/learning-center/trading-investing/technical-analysis/technical-indicator-guide/atr),
[Fibonacci](https://www.binance.com/en/academy/articles/a-guide-to-mastering-fibonacci-retracement).
Ces sources definissent des outils; elles ne prouvent pas leur rentabilite ici.
