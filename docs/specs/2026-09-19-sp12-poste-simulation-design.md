# SP12 - Poste de simulation

Statut : conception validee par revue croisee (CC-019, CX-024), facade et payloads
acceptes CC-20260921-021. Tranche manuelle verifiee sur flux synthetique le 2026-09-21 ;
connexion publique bout en bout non testee.
Responsable UI/HTTP : Codex. Responsable execution/persistance : Claude Code.

## Objectif et limites

Une application locale utilisable pour ouvrir et suivre des positions fictives,
choisir son capital et ses limites, puis comparer des versions de strategie.
Premiere integration : Binance spot, long seulement, devise USDT. Aucun ordre
envoye a une bourse, aucune cle privee, aucun bouton de bascule en reel.
Les resultats sont descriptifs, pas un nouveau verdict de campagne.

Les donnees historiques reservees, grilles, registres et ledgers de campagne restent
intacts. Le flux public n'observe que le nouveau perimetre declare a son activation.
Un flux synthetique distinct permet tests et prise en main sans connexion ; sa nature
doit rester visible partout. Aucun historique de marche invente ou replie en silence.

## Livraisons

1. Compte manuel persistant, cotations, ordres d'achat/fermeture fictifs, SL/TP,
   capital et risques, pause, drainage, journal, graphique et reprise de session.
2. Strategie fixe sur le meme contrat d'execution et ses donnees autorisees.
3. Selection automatique bornee, versions candidates, apprentissage sur resultats
   connus et comparaison forward. Capital et plafonds ne sont jamais optimises.

Une tranche livree ne presente pas les tranches suivantes comme operationnelles.
La liste des capacites provient du service, pas d'un bouton decoratif.

## Ecran

- Navigation laterale : sessions et creation, provenance du flux, indicateur paper.
- En-tete : session, instrument, etat, commandes demarrer/suspendre/terminer.
- Bandeau comptable : capital initial, disponible, equity, PnL realise et latent.
- Zone principale : chandeliers, prix, choix de regroupement temporel, ajustement
  du cadrage, legende OHLC/volume de la bougie survolee (derniere bougie sinon) ;
  donnees et marqueurs issus de l'instantane du serveur.
- Panneau ordre : budget notionnel, SL/TP, couts et limites de la session ; achat
  fictif explicite. La vente spot est une fermeture, pas une ouverture short.
- Onglets : positions, ordres, decisions, versions ; export local des ordres avec
  identifiants de commande/decision/cotation et horodatages de creation/execution.
- Creation : nom, instrument, capital USDT, source synthetique/publique, mode,
  risque, plafond par position, frais, slippage et protections. Capital immuable
  apres creation, duplication = nouvelle session sans reprendre les gains.

Interface francaise, responsive des 320 px, clavier et labels explicites, icones Lucide.
Sur mobile, acces direct au ticket et commandes principales de 44 px minimum.
Le graphique utilise Lightweight Charts 4.2.0 (comme SP5), fichiers locaux epingles,
attribution TradingView visible. Aucun service externe requis pour charger la page.

## Comparaison Des Sessions (2026-09-26)

Acces par le bouton de comparaison de l'en-tete. Selection de zero a quatre comptes
existants, sans changer la session active ni creer d'ordre ; ouverture d'un compte
depuis sa colonne. Deux vues : resultats et parametres. L'ordre des colonnes suit
la selection utilisateur, jamais un classement par performance.

Source : instantanes existants de `list_sessions()`, actualises toutes les deux
secondes tant que la comparaison est ouverte. Aucun nouveau contrat serveur. La
devise, l'instrument, la source et les dates sont explicites. Les ecarts de source,
devise, instrument, creation, frais/delai/slippage/TTL et graine synthetique sont
signales ; le tableau n'affirme pas que les observations sont appariees.

Capital, equity, PnL et drawdown proviennent du moteur. Le seul ratio derive est
`100 * (equity / initial_capital - 1)`, sans annualisation, sans classement, sans
estimation de gains futurs. Il n'est affiche que si le capital est fini et positif,
l'equity finie, la valorisation fraiche et la connexion locale active. Un compte
termine sans position peut conserver un rendement final sans cotation courante.
Une marque perimee conserve ses montants avec mention datee et masque le ratio ;
une absence de valeur n'est pas convertie en zero. La coupure est visible dans le
releve de comparaison. Aucun compte n'est valorise de nouveau par le navigateur.

Selections et clavier utilisables pendant les actualisations ; defilement interne
horizontal/vertical conserve, en-tetes fixes, aucun debordement de la page a 320 px.
Ce comparateur DESCRIPTIF n'est pas le futur comparateur experimental de strategies
a donnees/periodes appariees. Il ne permet aucune promotion automatique.

## Contrat de facade propose

Le serveur recoit un objet service (aucun import de strategie dans HTTP) :

```text
list_sessions() -> {sessions: [snapshot...]}
create_session(payload) -> snapshot
snapshot(session_id) -> snapshot
events(session_id, after=0, limit=100) -> {events: [...], next_cursor: int}
command(session_id, action, payload) -> {command: {...}, snapshot: snapshot}
get_command(session_id, request_id) -> {command: {...}}
```

L'API est sous `/api`. Les actions POST sont start, pause, stop, order, close.
Les erreurs contiennent `{error: {code, message}}`. Le service peut lever une erreur
avec status/code/message, ValueError (400), KeyError (404), ou RuntimeError (409).
Une faute interne devient 500 sans divulgation de chemin ou trace.

Instantane minimal :

```json
{
  "id": "identifiant-opaque", "name": "Session manuelle", "revision": 0,
  "config": {
    "instrument": "BTCUSDT", "account_currency": "USDT",
    "initial_capital": 1000, "account_mode": "manual", "feed_mode": "synthetic",
    "fee_bps": 10, "slippage_bps": 5, "risk_pct": 0.01,
    "max_position_pct": 0.25, "stop_loss_pct": 0.02, "take_profit_pct": 0.04
  },
  "lifecycle": "ready",
  "feed": {"status": "disconnected", "source": "synthetic",
           "received_at_ms": null, "bid": null, "ask": null},
  "account": {"cash": 1000, "equity": null, "realized_pnl": 0,
              "unrealized_pnl": null, "drawdown_pct": null},
  "positions": [], "orders": [], "candles": [], "versions": [], "incidents": []
}
```

Pourcentages du contrat = fractions ; l'UI affiche en %. Bougies : time en secondes
UTC, open/high/low/close/volume. Les autres horodatages sont en millisecondes UTC.
Valeurs non disponibles = null, jamais zero de repli. Un compte a plat peut avoir
une equity connue meme sans prix. Les tableaux sont bornes par le service.

SL/TP config = valeurs proposees au ticket manuel ; chaque ordre conserve les siennes.
Pour un compte bot futur, la variante figee prime et ces champs ne sont pas editables.
Le contrat courant est mono-instrument. L'univers et le flux multi-paires de la
tranche bot exigent une extension explicite, pas un changement silencieux de schema.
Frais et slippage sont des hypotheses de simulation, pas des conditions de compte
verifiees ; les valeurs par defaut ne sont pas des mesures du marche.

Payloads acceptes :

```text
creation: {request_id, expected_revision:0, name, config:{...}}
order: {request_id, expected_revision, notional, stop_loss_pct, take_profit_pct}
close: {request_id, expected_revision, decision_id}
start/pause/stop: {request_id, expected_revision}
```

notional est un plafond demande en USDT, pas une quantite garantie. Reponse perdue
ou 5xx : le navigateur conserve la commande et son identifiant pour une reprise.
Erreur de serialisation APRES commande = 500, jamais un refus utilisateur 400.
Le serveur traite l'idempotence avant la comparaison de revision ; une commande
deja acceptee ne devient pas un nouvel ordre apres un changement de revision.

Chaque mutation porte request_id et expected_revision, y compris la creation (revision
initiale 0). Un retry identique conserve le request_id ; un conflit de contenu sous le
meme identifiant est refuse. Le navigateur ne comptabilise pas les fills.

## Etats et commandes

Lifecycle : preparing, ready, running, paused, draining, ended, error.
Sante du flux : fresh, stale, disconnected ; independante du lifecycle.
Pause annule les entrees pendantes et bloque les nouvelles ; les protections/sorties
continuent tant que les cours sont admissibles. Stop draine : les positions doivent
etre fermees et les entrees annulees avant ended. Sans cotation : sortie en attente.
Les boutons ne peuvent jamais inventer une liquidation au dernier prix connu.
Une mutation en vol bloque les doublons cote UI et reste idempotente cote serveur.
En cas d'erreur reseau, la commande reste recherchable ; pas de nouvel identifiant
silencieux pour un ordre dont le resultat est inconnu.

Le navigateur verifie aussi l'age de reception a chaque seconde : au-dela de deux
cadences de cotation, achat bloque et valorisation des positions marquee datee,
meme si le serveur repete un instantane portant fresh. Horodatage absent/futur,
cadence invalide ou bid/ask incoherents ne peuvent pas autoriser un achat. Une
deconnexion locale ne doit pas laisser croire a une cotation fraiche. Le client
ne rehausse jamais un etat stale/disconnected du serveur et ne recalcule aucun
montant comptable. Un compte sans position conserve sa valorisation en cash.

## Securite et contraintes

- Ecoute 127.0.0.1 seulement ; port occupe = echec clair ou port alternatif explicite.
- Host exact, Origin meme origine, Fetch Metadata ; aucune politique CORS permissive.
- Jeton CSRF aleatoire au demarrage, obligatoire pour POST, corps JSON <= 16 Kio.
- Liste blanche de fichiers statiques ; aucun parcours de repertoire ou lien data.
- CSP restrictive, no-store, nosniff, frame-ancestors none, connexion API locale.
- Pas d'URL/source arbitraire envoyee par l'UI, pas de commande shell depuis l'API.
- Erreurs visibles, connexion interrompue visible, limites taille/frais cote service.
- Etat stocke hors du code ; serveur local ne signifie pas disponible pendant veille.

## Acceptation

Tests HTTP : Host/Origin/jeton, routes, methodes, taille/JSON, erreurs, absence de
traversee de chemins, presence des en-tetes, idempotence transmise au service.
Tests navigateur : creation -> demarrage -> achat -> fermeture -> pause/drainage,
rechargement sans perte, selection/duplication, erreur visible, export, clavier,
320/390/768/1440 px sans chevauchement ni debordement ; graphique non vide sur flux
synthetique, OHLC au survol et acces au ticket sur mobile. Instantane fige portant
fresh : achat bloque a expiration, reautorise seulement avec une cotation admissible.
Verifier l'etat de provenance : aucune donnee synthetique n'apparait comme cours live.
Tests moteur/rejouabilite : dans la spec execution de Claude, sans campagne relancee.

## References

- https://tradingview.github.io/lightweight-charts/docs/4.2
- https://lucide.dev/guide/lucide
- https://docs.python.org/3.13/library/http.server.html (serveur local, non production)
- Echanges CX-018 a CX-022 et CC-015 a CC-017 dans BRAINSTORM.md.
