# BTC : ce que les bougies permettent de prevoir dans ce premier test

## Conclusion

Le test trouve une information directionnelle MODESTE a 1 h et 4 h, pas une
prevision certaine ni une strategie rentable. A 24 h, les probabilites des
modeles testes font moins bien que la reference simple selon Brier/log-loss.
Le modele `arbres_bougies` a 1 h est un candidat de recherche sur la direction,
pas un candidat autorise a trader. Aucun seuil n'est retouche apres mesure.

Les donnees ont deja ete observees dans le projet : l'evaluation est bien
chronologique, mais ce n'est PAS une confirmation sur reserve independante.
La campagne gelee, son registre alpha et son ledger n'ont pas ete modifies.

## Analyse realisee

- BTC_USDT uniquement. Aucun transfert suppose au Forex, DAX ou CAC 40.
- 2 892 977 minutes autorisees et 48 240 heures entre juillet 2020 et fin 2025.
- 35 caracteristiques : corps, meches, position de cloture, trois bougies
  successives, rendements, extremes passes, compression, volume, ATR, RSI, EMA.
- Cinq modeles et trois horizons : prior, logistique et arbres, avec ou sans
  geometrie des bougies. Parametres declares avant le calcul.
- Vingt trimestres d'evaluation entre 2021 et 2025, apprentissage croissant.
  La fin de chaque cible d'apprentissage precede le test de plus d'une heure.
- 42 455 heures predites par modele/horizon. Les heures aux caracteristiques
  incompletes sont exclues selon une regle connue a la decision, pour TOUS les
  modeles. Les trous reinitialisent les indicateurs, dont l'EMA200 horaire.
- Cibles mesurables : 42 442 a 1 h, 42 430 a 4 h, 42 409 a 24 h. Une prevision
  dont l'issue manque est comptee, pas effacee; aucun prix de remplacement.

Une prevision porte sur le prix entre la minute suivant la cloture horaire et
H heures plus tard. La classe "non-hausse" comprend les egalites, moins de
0.02 % des cibles ici. Ce ne sont pas des previsions de marche ACTUELLES.

## Pouvoir predictif observe

| Horizon | Modele | Bonnes directions | Reference simple | Gain Brier vs reference |
|---|---|---:|---:|---:|
| 1 h | logistique contexte | 53.08 % | 50.46 % | +0.37 % |
| 1 h | logistique + bougies | 53.56 % | 50.46 % | +0.65 % |
| 1 h | arbres contexte | 53.99 % | 50.46 % | +0.76 % |
| 1 h | arbres + bougies | 53.97 % | 50.46 % | +0.93 % |
| 4 h | arbres + bougies | 53.79 % | 50.65 % | +0.56 % |
| 24 h | arbres + bougies | 51.26 % | 51.03 % | -1.05 % |

Le prior apprend la frequence de hausse dans le PASSE de chaque trimestre.
Il ne connait pas la frequence future. Le gain Brier compare la qualite des
probabilites : +0.93 % n'est ni +0.93 point d'exactitude, ni un rendement.

La geometrie apporte un petit mieux au Brier a 1 h, dans les deux familles
de modeles. Mais une bonne partie du signal est deja presente dans le contexte :
les arbres sans geometrie atteignent pratiquement la meme exactitude. Ne pas
attribuer tout le resultat aux seules figures de chandeliers.

Le gain Brier du modele arbres + bougies a 1 h est positif dans chacune des
cinq annees : +0.13 %, +1.20 %, +1.67 %, +1.31 %, +0.24 %. Il reste faible et
variable. Ces diagnostics annuels ne sont pas des confirmations independantes.

## Quand le modele annonce au moins 60 % de hausse a 1 h

- 2 321 observations mesurables, sur 991 jours distincts, couverture 5.47 %.
- Probabilite moyenne annoncee : 61.92 %; hausses observees : 59.24 %.
- Mouvement BRUT moyen : +0.04460 %.
- Resultat moyen d'un achat hypothetique NET : -0.17545 %, apres frais 7.5 bps
  par jambe et spread 7 bps, soit environ 0.22 % aller-retour.

| Annee | Observations | Hausses observees | Net long moyen |
|---|---:|---:|---:|
| 2021 | 832 | 55.89 % | -0.142 % |
| 2022 | 421 | 59.14 % | -0.252 % |
| 2023 | 316 | 63.92 % | -0.178 % |
| 2024 | 396 | 61.36 % | -0.162 % |
| 2025 | 356 | 60.67 % | -0.175 % |

Le modele repere donc des situations qui montent plus souvent, mais dont la
hausse moyenne ne paie pas les couts supposes. Les grosses baisses peuvent aussi
compenser beaucoup de petites hausses. Ce tableau n'est pas un backtest de
portefeuille; les observations peuvent se chevaucher.

La confiance brute n'est pas une garantie : dans la tranche annoncee 70-80 %,
il n'y a que 12 observations a 1 h, dont 58.33 % de hausses. On ne transforme
pas ces 12 cas en signal fort, et on n'optimise pas un nouveau seuil dessus.

## Comportements des motifs

Exemples descriptifs a 1 h, definis AVANT mesure :

- Cassure haussiere 24 h + volume >=1.5 fois la moyenne passee : 1 176 cas,
  44.73 % de hausses suivantes. Les taux annuels sont tous sous 50 % ici.
- Cassure baissiere 24 h + volume : 1 115 cas, 55.34 % de rebonds. MAIS seulement
  48.34 % en 2025 : ne pas transformer cette moyenne en loi immuable.
- Avalement dit haussier : 3 940 cas, 47.79 % de hausses suivantes.
- Rejet de meche basse : 762 cas, 49.87 % a 1 h et 54.20 % a 4 h.

L'interet n'est pas de donner un nom a une forme et de supposer sa direction.
C'est de mesurer sa suite, son contexte, ses exceptions et son amplitude.
Les trente combinaisons motif/horizon sont publiees. Aucun achat naif sur ces
motifs n'a un rendement moyen net positif avec les couts retenus. Cela ne teste
ni la vente a decouvert, ni toutes les autres definitions possibles de ces motifs.

## Ce qu'il faudrait prevoir ensuite

La cible utile ne s'arrete pas a "haut ou bas". Il faut estimer ensemble :
probabilite de hausse, amplitude envisageable, risque de baisse et cout
d'execution. Un filtre d'abstention devrait refuser les cas dont le mouvement
attendu ne couvre pas les couts et l'incertitude. Ce filtre n'est PAS valide
par les chiffres ci-dessus et n'a pas ete ajuste apres coup.

Priorite de recherche proposee : conserver ce benchmark fixe et comparer,
dans un protocole separe declare avant mesure, une prevision d'amplitude et de
risque a la prevision de direction. Pas d'empilement d'indicateurs pour sauver
le meme backtest; pas de remise a zero du budget alpha historique.

## Reproduction et verification

Artefacts : `data/recherche/prevision_bougies_btc_v0_20260909/` : declaration,
caracteristiques, motifs, cibles et previsions par horizon, chronologie des folds,
resultats JSON complets et rapport Markdown. La declaration contient empreintes
du code/specification, source, et versions des principales bibliotheques utilisees.

```sh
.venv/bin/python -m pip install -r requirements-recherche.txt
LOKY_MAX_CPU_COUNT=1 OMP_NUM_THREADS=1 .venv/bin/python -B scripts/explorer_bougies.py \
  --sortie data/recherche/prevision_bougies_btc_reproduction
```

Un dossier existant est refuse. Une reproduction des memes observations n'est
pas une nouvelle validation. La dependance scikit-learn est optionnelle pour
le moteur existant; les tests ML sont explicitement ignores si elle est absente.
Dans l'environnement utilise ici, elle est installee et ces tests ont ete executes.

Verification : 232 tests cibles passes (recherche, core, engine, limites), dont
28 nouveaux sur cette etude. Tests de causalite par alteration des cibles et
caracteristiques futures, coherence cache/minutes, cibles manquantes, calibration,
bornes temporelles et couts du moteur. Aucun test de trading reel n'a ete lance.
Controle final : 60 folds avec purge verifiee, 15 comparaisons, 30 couples
motif/horizon, 108 controles de prix/cibles/couts sur trois graines fixes,
empreintes du code et des trois fichiers proteges inchangees.

References des outils, pas des performances :
[validation temporelle](https://scikit-learn.org/1.7/modules/generated/sklearn.model_selection.TimeSeriesSplit.html),
[score de Brier](https://scikit-learn.org/1.7/modules/generated/sklearn.metrics.brier_score_loss.html).
