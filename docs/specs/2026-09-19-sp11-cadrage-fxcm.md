# SP11 : cadrage du laboratoire Forex / indices

Statut : PROPOSITION A RELIRE, pas une strategie validee ni une declaration
confirmatoire gelee. Auteur : Codex ; revue prise par Claude Code dans
`BRAINSTORM.md` (REV-SP11-001). Aucun contrat historique modifie.

## 1. Objectif et situation

Le proprietaire souhaite un deuxieme laboratoire DAX/CAC 40 et eventuellement
Forex chez FXCM. Le 2026-09-19 il a confirme ne pas encore avoir de compte demo.
Aucun compte, secret, depot ou connexion ne sera cree par ce lot.
Les campagnes crypto restent terminees a 0/6, budget statistique epuise.

Objectif initial : preparer une experience reproductible sur des prix bid/ask
identifies, avec couts et horaires explicites. Ne pas confondre indice cash,
future et CFD ; aucune performance BTC n'est transferee aux indices. Ne pas
substituer EURUSD au DAX sans arbitrage du proprietaire.

## 2. Faits verifies et inconnues

Documentation consultee le 2026-09-19, sans telecharger de prix de marche.
Une capacite annoncee n'est pas une connexion testee ni une couverture prouvee.

| Sujet | Constat | Consequence |
| --- | --- | --- |
| Machine | CPython 3.13.5, Darwin arm64 dans `.venv` | Conserver cet environnement |
| Compte | Aucun compte demo, reponse utilisateur | Collecte authentifiee non testable actuellement |
| APIs | FXCM presente FIX, Java et ForexConnect | Ne pas choisir un ancien wrapper sur son nom |
| SDK Python | Wheel Mac ARM publie en cp310 ; pas de cp313 trouve dans les distributions consultees | Installation directe non etablie |
| Archives publiques | CandleData documente des paires Forex, annees 2017-2020 | Couverture indices/recentes non garantie |
| Export HDD | Bid/ask et CFD ; jusqu'a 10 ans annonces ; compte et .NET 4.0 requis | Alternative a verifier, pas un acces Mac garanti |

Sources : [APIs FXCM](https://www.fxcm.com/eu/algorithmic-trading/api-trading/),
[SDK officiel](https://github.com/fxcm/ForexConnectAPI),
[PyPI 1.6.43](https://pypi.org/project/forexconnect/),
[PyPI 1.6.5](https://pypi.org/project/forexconnect/1.6.5/),
[MarketData](https://github.com/fxcm/MarketData),
[HDD](https://www.fxcmapps.com/en/apps/basic-historical-data-downloader/).

Controle local : les tags de
`forexconnect-1.6.43-cp310-cp310-macosx_11_0_arm64.whl` n'intersectent pas
`packaging.tags.sys_tags()` de `.venv`. Aucun paquet installe. Cela ne signifie
pas que toutes les interfaces FXCM sont impossibles. Ne pas retrograder Python
ou les dependances pour contourner cette incompatibilite.

Le README public distingue prix, sentiment et volume : voir FRA40/GER30 dans
les deux derniers ne prouve pas un historique de PRIX. Les bougies publiques
sont presentees comme indicatives et liees aux spreads Active Trader ; elles
ne prouvent pas les conditions du futur compte. Les sondes 404 de Claude
(CC-004) concernent les URL essayees, pas toutes les sources possibles.

FXCM documente **GER30** pour le DAX et **FRA40** pour le CAC 40, avec des
futures comme sous-jacents. Ne pas renommer GER30 automatiquement en GER40.
**VOLX** est documente avec un sous-jacent Mini VIX Future, pas le VIX spot.
Disponibilite effective sur le futur compte : a confirmer.
[GER30](https://www.fxcm.com/eu/help/indices-ger30/),
[FRA40](https://www.fxcm.com/eu/help/indices-fra40/),
[VOLX](https://www.fxcm.com/eu/help/c/product-guide/indices/).

## 3. Chemin recommande sans compte

Commencer par un **contrat hors ligne et des fixtures synthetiques**, puis
un import de fichiers identifies. Avantage : avancer sans SDK, credentials
ou ouverture de reserve. Limite : aucun resultat economique avant vraies
donnees et modele d'execution valide.

Options ulterieures, non decidees :
- Export autorise depuis un compte demo : profondeur et outil a verifier.
- Collecteur API dans un environnement compatible explicitement approuve :
  automatisable, mais integration distincte, sans degrader T-Bot.
- Fournisseur tiers : provenance et conditions non interchangeables avec FXCM.
- Forex public : experience distincte apres accord, pas remplacement des indices.

Ne pas promettre quatre ou dix ans de couverture avant inventaire effectif.
Ne pas accepter de conditions contractuelles ou acheter de donnees au nom du
proprietaire. Metadonnees et droits doivent preceder leur ingestion.

## 4. Separation du code et des preuves

Premier emplacement propose : `tbot/labo_fxcm/`, tests sous
`tests/labo_fxcm/`. Aucun import SDK ni dependance du moteur vers ce paquet.
Les noms sont experimentaux ; aucune interface partagee n'est gelee.

Sorties futures sous `data/labo_fxcm/`, pas `data/klines/`. Aucun dossier de
donnees reelles cree par le premier lot. Registre alpha, ledger, reserve et
lanceur de campagne crypto inchanges.

Interfaces historiques lues :
- `tbot/core/types.py::Candle` : OHLCV unique, sans bid/ask ni disponibilite.
- `tbot/data/klines.py::KlineStore` : dernier doublon conserve ; SP11 devra
  refuser une divergence non expliquee plutot que la remplacer silencieusement.
- `tbot/core/ledger.py::pnl_net` : achat spot, pas un contrat complet de
  position courte, point, marge, financement ou conversion.
- `tbot/engine/barrieres.py` : long uniquement, TP minimal 2 % issu de la
  spec crypto ; ne pas appliquer ce seuil aux indices par heritage.

Le futur calcul CFD devra avoir UNE autorite comptable convenue. Ni duplication
improvisee de `pnl_net`, ni changement du contrat existant sans accord et tests.
Le lot initial ne calcule aucun PnL.

## 5. Contrat de donnees propose

### Cotations et bougies

Distinguer cotation bid/ask ponctuelle et bougie minute bid/ask.

| Champ | Regle |
| --- | --- |
| `instrument` | Identifiant explicite non vide ; pas de conversion implicite d'alias |
| `source` | Provenance non vide ; fixtures marquees synthetiques |
| `event_time_ms` / `open_time_ms` | Entier UTC en millisecondes, non negatif |
| `available_at_ms` | Moment de disponibilite de la mesure complete |
| `bid`, `ask` ponctuels | Prix positifs finis, bid <= ask |
| `OHLC` de chaque cote | low <= open, close <= high ; tous les prix positifs finis |
| Bougie M1 | Ouverture alignee sur 60 000 ms ; disponible apres ouverture + 60 000 |

Pas de volume obligatoire. L'absence de volume n'invalide pas une cotation ;
son sens CFD/Forex peut differer de Binance. Plus tard : preciser transactions,
ticks, source et unite. Inconnu ne devient pas zero.

Les OHLC bid et ask ne fournissent pas une sequence de ticks synchrones :
ne pas fabriquer un spread intrabarre par `ask_high - bid_low`, ni des
extremes mid exacts en moyennant les extremes. Les controles croises
open/close sont necessaires, pas une preuve d'execution ou de liquidite.

### Disponibilite et qualite

L'heure d'import d'un fichier ancien n'est pas la latence historique.
Distinguer temps de marche, disponibilite modelisee pour rejeu, date de collecte
et hypothese de latence. `fin de bougie + delai` n'est pas une mesure courtier.

- Prix NaN, infini, non positif, OHLC incoherent : erreur explicite.
- Doublon, desordre ou changement de source/instrument dans une serie homogene :
  erreur, sans tri ni remplacement silencieux.
- Trou conserve sans interpolation ; son statut ouvert/ferme exige un calendrier.
- Mesure disponible apres une decision : invisible a cette decision.
- Validite numerique ne prouve ni authenticite, couverture, liquidite ni edge.

### Manifeste et contrat instrument ulterieurs

Avant cours reels : version, fournisseur, symbole natif/type de produit,
entite, droits, bornes UTC, empreintes, disponibilite, conventions de temps,
date d'import et anomalies. Contrat horodate : devise, unite, valeur du point,
lot minimal/pas, tick, horaires/feries, marge, commissions, financement et
ajustements. Une condition actuelle n'est pas un historique de conditions.

## 6. Premiere experience soumise a revue

Conseil CC-004 adopte dans le cadrage : **derive de session a regles fixes**
avant cassure/fausse cassure. Horaires, duree, actif et sens sont des choix,
meme sans optimisation : ne pas appeler cela "zero parametre".

Gabarit propose, non executable avant declaration complete :
- GER30 et FRA40 souhaites, resultats separes, dependance commune conservee.
- Entree 09:15, sortie 10:15, fuseau `Europe/Paris`, une observation par
  jour admissible. Choix de recherche declare, pas optimum ou horaire garanti.
- Long, short et cash. Deux instruments fois deux sens = quatre cellules
  publiees, jamais seulement la gagnante.
- Admissibilite fondee sur ce qui est connu a l'entree ; sortie manquante
  conservee comme echec d'execution, pas jour supprime apres coup.
- Aucune nuit volontaire. Sortie impossible : nouvelles entrees bloquees,
  exposition non resolue, financement non efface ; pas de liquidation fictive.

La derive est d'abord un diagnostic/baseline. Une observation par jour ne
garantit ni independance ni puissance. Un temoin aleatoire eventuel devra
figer graine, calendrier et exposition avant mesure.

Ensuite : protocole distinct de cassure/reintegration d'un range connu.
Reintegration constatee AVANT l'entree, jamais selectionnee par l'issue future.
Decision apres cloture, execution ulterieure. Comparaison a duree/exposition
comparables ; publier aussi les jours sans trade.

RSI, ATR, Fibonacci, calendrier, sessions asiatiques, switching et VOLX :
hors premier test ; chaque ajout demande une contribution declaree. Calendrier
historique : consensus et premiere publication connus a l'instant, revisions
distinguees. Un calendrier retrospectif ne prouve pas ces proprietes.

## 7. Execution a specifier avant tout rendement

- Long : ask d'entree, bid de sortie ; short : bid d'entree, ask de sortie.
  Spreads aux DEUX instants, pas seulement a l'ouverture. Pas de seconde
  deduction du spread deja contenu dans ces prix ; autres couts explicites.
- Quote n'est pas fill garanti : retard, taille et fraicheur declares ;
  jamais execution retroactive ni prix de repli silencieux.
- Lot minimal, pas, valeur du point, marge et exposition jointe controles
  avant entree. Pas de fraction de lot inexecutable pour un petit capital.
- Conversion en devise de compte horodatee avec cote appropriee. Commission
  ou financement inconnu ne vaut pas zero ; aucun forfait Binance recopie.
- Futures barrieres : cote correcte, gap defavorable, stop prioritaire si
  ordre intrabarre inconnu, absence de liquidite explicite.
- Prix/spread douteux : bloquer nouvelles entrees, sans effacer pertes ou
  supposer fermeture automatique d'une position sans prix disponible.

## 8. Etancheite statistique

Avant historique : registre des acces et usage prevu. Inventaire qualite
distinct des rendements, perimetre trace. Figer dates developpement/validation,
hypotheses, couts, metriques, purge/embargo, multiplicite et arret AVANT
exploration des prix. Reserve inaccessible aux lecteurs d'exploration.

La puissance depend de l'effet minimal utile et de la dependance mesuree
sur developpement, pas d'une duree arbitraire reputee suffisante.
Un nouveau dossier ne rend pas un passe deja vu independant. Aucun nouveau
registre alpha cree ici. Pas de rendement tant que ces decisions sont ouvertes.

## 9. Lots et acceptation

| Lot | Livrable | Critere | Statut |
| --- | --- | --- | --- |
| CAD-SP11-001 | Cette spec | Faits, inconnues et frontieres explicites | A relire |
| SOCLE-SP11-001 | Validation hors ligne + tests synthetiques | Erreurs refusees, disponibilite causale, aucune I/O reseau | Livre, revue attendue |
| ACCES-SP11-001 | Source et instrument verifies | Droits, couverture, compatibilite confirmes | Arbitrage attendu |
| IMPORT-SP11-001 | Import/manifeste/qualite | Idempotence, divergences et frontieres testees | Pas commence |
| MESURE-SP11-001 | Rejeu declare | Execution, comptabilite, puissance et reserve specifies | Pas commence |

Tests du socle : prix invalides, spread croise, OHLC incoherent, timestamp
invalide/booleen, barre incomplete/non alignee, publication tardive, doublon,
desordre, heterogeneite, trou conserve. Donnees entierement synthetiques.
Ces tests ne certifient ni API, importeur, execution ni strategie.

## 10. Decisions ouvertes

- Indices d'abord ou autorisation d'une experience Forex distincte.
- Source/compte/entite, plateforme et historique effectivement accessibles.
- Faisabilite selon capital, lot minimal et conditions du compte.
- Protocole de session, metriques, dates et budget statistique.
- Autorite comptable CFD et partage eventuel avec le moteur spot.

Sauvegarde traitee separement par Claude (DATA-001). Aucun deplacement,
effacement de doublon, changement de branche, commit ou push inclus ici.

## 11. Etat livre le 2026-09-19

Socle implemente dans `tbot/labo_fxcm/cotations.py`, sans branchement au
moteur : OHLC, Cotation, BougieMinuteBidAsk, disponibilite et sequences.
97 cas synthetiques, dont quatre sur les calculs/comparaisons d'entiers NumPy
aux valeurs extremes. Aucune dependance nouvelle : module en bibliotheque
standard, NumPy deja present utilise par les tests.

Verification effectuee : 334 tests cibles (labo_fxcm, recherche, core, engine,
limites) reussis en 5.94 s ; Ruff global et controles de taille sans violation.
Ce n'est pas une suite complete relancee par Codex. Les empreintes grille v2,
registre et ledger proteges restent identiques. Pas de cours telecharges ni
reserve analysee. Ni importeur, ni connexion, ni execution CFD implementes.

Le cadrage et le socle sont remis a Claude pour revue independante ; aucune
acceptation scientifique ou autorisation de trading ne decoule de ces tests.
