# Prevision par les bougies : protocole exploratoire v0

Statut : recherche descriptive POST-HOC, pas de verdict alpha, pas d'ordre reel.
Les donnees 2020-2025 ont deja ete examinees dans d'autres recherches. Une
evaluation chronologique interne ne les transforme pas en reserve independante.
La campagne gelee et son registre ne changent pas.

## Question

Les corps, meches et sequences de bougies ajoutent-ils de l'information sur
le mouvement futur, au-dela des rendements passes, de la volatilite et du volume ?
Le marche de depart est BTC_USDT. Aucune extrapolation au Forex ou aux indices.
Bougies horaires closes; previsions a 1 h, 4 h et 24 h.

## Perimetre et cibles

- Sources deja autorisees : [2020-07-01, 2026-01-01) UTC. Aucune reserve lue.
- Une observation est datee de la cloture de son heure, pas de son ouverture.
- Entree theorique une minute apres la decision; sortie exactement H heures
  apres cette entree. Prix d'ouverture de minutes avec volume strictement positif.
- Une entree ou sortie manquante reste non mesurable, sans prix de repli.
  La prevision est tout de meme produite si les caracteristiques sont disponibles.
- Cible binaire : rendement futur strictement positif contre non-hausse
  (baisse OU egalite). Les egalites sont comptees dans les diagnostics.
- Les taux de bonne direction ne sont PAS des gains : calculer aussi le rendement
  d'un achat hypothetique net via `pnl_net`, frais 7.5 bps/jambe, spread 7 bps.
  Ces observations se chevauchent et ne constituent pas un portefeuille executable.

## Caracteristiques, connues a la decision

- Contexte : rendements 1/3/6/24 h, volatilite passee 24 h, ATR14 / close,
  RSI14, distance a EMA24 et EMA200, volume relatif aux 24 heures precedentes.
- Geometrie : corps signe / amplitude, meches haute et basse / amplitude,
  position de cloture, amplitude / ATR precedent, sur les trois dernieres heures.
- Structure : distance aux extremes des 24 heures precedentes, compression des
  trois heures precedentes, bougie incluse/englobante par ses extremes.
- Volume : rapport au volume precedent et moyenne des 168 heures precedentes.
- Les indicateurs deja presents sont reutilises. Aucun remplissage des trous.
  Une bougie vraiment plate a corps/meches nuls et cloture relative 0.5 par
  convention explicite; une donnee manquante ne devient jamais une bougie plate.

## Cinq previsions comparees, pas de recherche de parametres

1. `prior` : frequence de hausse observee dans l'apprentissage, constante.
2. `logistique_contexte` : contexte seul, StandardScaler appris sur le train,
   regression logistique C=0.1, max_iter=1000.
3. `logistique_bougies` : meme modele, avec toutes les caracteristiques.
4. `arbres_contexte` : HistGradientBoostingClassifier, contexte seul, 100 iterations,
   learning_rate
   0.05, max_leaf_nodes=7, max_depth=3, min_samples_leaf=200,
   l2_regularization=10, early_stopping=False, random_state=13.
5. `arbres_bougies` : les memes arbres avec toutes les caracteristiques.

Le controle `arbres_contexte` a ete ajoute pendant l'implementation, AVANT toute
mesure, pour separer l'effet de la geometrie de celui d'un modele non lineaire.

Bibliotheque : scikit-learn 1.7.2, dependance optionnelle de recherche.
Pas d'early stopping avec partition aleatoire, pas de melange train/test,
pas de seuil choisi pour maximiser un resultat deja observe.

## Chronologie et diagnostics

Debut d'evaluation : 2021-01-01; une fenetre par trimestre jusqu'a fin 2025.
Apprentissage croissant sur tout le passe autorise. Une observation d'apprentissage
doit avoir son prix de sortie connu STRICTEMENT avant debut_test moins une heure.
Minimum 2 000 observations d'apprentissage. Les transformations sont ajustees
uniquement sur cet apprentissage; predictions avant toute lecture des cibles test
par le modele. Les cibles sont separees des colonnes de caracteristiques.

Publier Brier, log-loss, exactitude, comparaison au prior, chaque annee et
calibration par tranches fixes de probabilite. Pas de p-value de campagne ni
de promesse de calibration hors de ces diagnostics historiques.
Seuils descriptifs fixes : p(hausse)>=0.60 et p(hausse)<=0.40. Entre les deux,
abstention. Publier la couverture et les nombres de jours distincts; si un groupe
est vide, le dire. Ne pas baisser un seuil pour faire apparaitre des signaux.

Cinq motifs fixes et leurs miroirs sont mesures descriptivement : rejet de meche
apres mouvement contraire, avalement du corps, cassure 24h avec volume, fausse
cassure 24h, sortie de compression 3h. Les definitions vivent dans le code declare.
Les dix motifs au total (cinq haussiers et cinq baissiers) sont tous publies,
meme faibles, absents ou contraires a l'intuition; leurs occurrences se chevauchent.
Pas d'importances de variables utilisees pour retoucher les regles apres mesure.

## Interpretation

Un score de direction proche de son prior et un Brier sans amelioration ne
justifient pas une prevision exploitable. Un motif frequent n'implique pas une
rentabilite, ni que ses occurrences sont independantes. Tout candidat retenu
apres cette exploration demande un protocole et des donnees independantes.
La sortie ne sera jamais presentee comme une prevision actuelle de BTC.

References techniques :
[validation temporelle](https://scikit-learn.org/1.7/modules/generated/sklearn.model_selection.TimeSeriesSplit.html),
[regression logistique](https://scikit-learn.org/1.7/modules/generated/sklearn.linear_model.LogisticRegression.html),
[arbres de gradient](https://scikit-learn.org/1.7/modules/generated/sklearn.ensemble.HistGradientBoostingClassifier.html).
