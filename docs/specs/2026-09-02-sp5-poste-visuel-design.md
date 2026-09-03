# SP5 — Le Poste : visualiser ses trades comme sur Binance

## 1. Pourquoi ce document existe

Le laboratoire est complet (SP1-SP4, 584 tests) mais aveugle à l'œil humain : des scripts,
des tableaux `.md`, des ledgers SQLite. Le propriétaire veut voir ses trades posés sur des
chandeliers, façon Binance. La demande date de SP3 (« je veux bien une interface visuelle
quand même ») et a été volontairement différée : l'instrument avant l'écran. C'est le
moment — et l'écran hérite de la doctrine, il ne la contourne pas.

Décisions du propriétaire : **visualisation d'abord** (les commandes restent en CLI —
pas de bouton devant le gel ni le feu de campagne) ; véhicule = **page HTML locale**
générée par script, ouverte dans le navigateur.

## 2. Le problème du carburant, et sa solution

Il n'existe aucun trade persisté : les bases de la passe sont éphémères par conception,
aucune campagne n'a tourné. SP5 ajoute donc un **rejeu visualisable** : rejouer UN couple
(signal × variante) sur UN pseudo-fold — la géométrie exacte de la passe, train-only —
en **gardant** le ledger, dans `data/visuel/`. Le moteur est le même (`campagne.executer`
via `fabrique_du_fold`), le périmètre est le même (`univers_mesurable`, seuils du
pseudo-train, R = 60) : ce que le poste montre est bit-à-bit ce que la passe a mesuré.

## 3. La commande

`python scripts/poste_visuel.py --signal <nom> --variante <nom> --fold <k>
[--debut-ms --fin-ms]` :

1. Reconstruit les folds réels (`decouper`, mêmes défauts que la passe) et le pseudo-fold k.
2. Rejoue le couple, bases gardées dans `data/visuel/fold<k>-<signal>-<variante>/`
   (répertoire NEUF exigé — la garde de rejeu de la passe s'applique ; un existant est
   refusé avec un message qui dit quoi supprimer).
3. Croise `ResultatFold` et ledger (l'assertion de cohérence de W7) puis génère
   `data/visuel/poste_<signal>_<variante>_fold<k>.html`.

Défauts sans arguments : `creux_de_marche`, `12h-tp8-1c1`, le fold le plus récent, la
fenêtre réelle complète des données. `--variante` doit exister dans la grille gelée
(lue par `charger_grille`, hash vérifiés) ; `--signal` est clos sur `NOMS_SIGNAUX`.

## 4. La page

- **Librairie** : TradingView Lightweight Charts — celle des chandeliers de Binance —
  épinglée : `https://cdn.jsdelivr.net/npm/lightweight-charts@4.2.0/dist/
  lightweight-charts.standalone.production.js`. Si le CDN ne répond pas, la page
  affiche un bandeau « librairie non chargée — connexion requise », jamais une page
  blanche silencieuse.
- **Par paire tradée, un onglet** : chandeliers minute + volume de la fenêtre de jeu
  (données embarquées dans la page en JSON — paires tradées uniquement).
- **Les trades posés dessus** : marqueur d'entrée (flèche haute), marqueur de sortie
  coloré par le signe du PnL, info-bulle : motif de sortie (TP / SL / time-stop /
  fin de fold), PnL net en % du notionnel, notionnel, horodatages.
- **Sous le graphique** : la courbe d'equity de la stratégie (PnL cumulé aux instants
  de sortie, lu du ledger).
- **En-tête d'identité** : couple, fold, fenêtre exacte, hash de gel, SHA git + propreté
  d'arbre, agrégats du ledger (n_trades, PnL net total, edge moyen/trade). Aucune
  horloge murale dans la page : deux générations sur le même ledger sont sha-identiques.

## 5. Les garde-fous — l'écran hérite de la doctrine

1. **La réserve ne s'affiche JAMAIS.** Elle est scellée pour que les hypothèses ne s'y
   forment pas — un humain qui regarde la réserve puis dessine un signal la contamine
   autant qu'un script. Le poste calcule la frontière (dernier horodatage global des
   données − 180 j) et REFUSE de tracer une bougie au-delà, même si on la lui demande.
   La géométrie pseudo-fold la respecte déjà par construction ; la garde est la ceinture,
   et elle est testée.
2. **Lecture seule absolue** hors `data/visuel/` : jamais d'écriture dans la grille, le
   registre, `data/klines`, ni les artefacts de passe.
3. **Aucun chiffre inventé** : tout PnL/edge affiché vient du ledger (`courbe_strategie`
   et les lignes brutes) — la page ne recalcule rien. Un test compte les marqueurs du
   HTML et exige l'égalité avec les trades du ledger ; un autre compare l'agrégat de
   l'en-tête au ledger. Un écran qui invente est pire que pas d'écran.
4. **Déterminisme** : même ledger → même page, au sha près.
5. Le rendu (`scripts/rendu_poste.py`) ne décide de rien : il reçoit des données déjà
   lues et les met en forme — le partage `lancer_campagne`/`rapport_campagne` du dépôt.

## 6. Ce que SP5 ne fait pas

Pas de baselines superposées (v2), pas de temps réel, pas de flux Binance, pas de
boutons de commande, pas de serveur, pas de publication en ligne (la page reste
compatible avec une publication d'artifact ultérieure — scripts CDN autorisés — si le
propriétaire la demande un jour), pas de nouvel indicateur, aucune écriture hors
`data/visuel/`. Aucune modification de `tbot/` : SP5 vit dans `scripts/` et consomme.

## 7. Critère de fin de lot

- [ ] `pytest -q` vert, `ruff check tbot tests tools scripts` vert,
      `check_limits.py tbot` ET `scripts` à 0.
- [ ] Le rejeu visualisable produit un ledger gardé et la page, sur données réelles,
      pour le couple par défaut — la page s'ouvre et porte les trades (rapporté avec
      les agrégats).
- [ ] Marqueurs == trades du ledger (testé) ; en-tête == agrégats du ledger (testé) ;
      réserve refusée (testé) ; deux générations sha-identiques (testé).
- [ ] La garde de répertoire existant refuse ; `--signal`/`--variante` invalides refusés.
- [ ] Grille, registre, klines, artefacts de passe : intacts au hash près.
