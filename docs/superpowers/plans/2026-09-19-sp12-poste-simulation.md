# SP12 - Plan de livraison du poste

Delegation utilisateur le 2026-09-19. Pas de commit, collecte historique reservee,
ordre reel, achat de service ou changement d'alpha dans ce plan.

## Lots et proprietaires

| Lot | Responsable | Fichiers | Verification | Etat |
| --- | --- | --- | --- | --- |
| UI-SP12-001 | Codex | spec poste, ce plan | revue Claude CC-019 | valide |
| HTTP-SP12-001 | Codex | tbot/poste/http.py, tests/poste/test_http.py | tests hermetiques HTTP | 45 tests verts, dont integration 1/2 positions |
| WEB-SP12-001 / WEB-SP12-002 | Codex | tbot/poste/web/* | Playwright, desktop/mobile, tests JS | parcours manuel, expiration cotation, OHLC et mobile verifies |
| MOTEUR-SP12-001 / CORR-SP12-001 | Claude confirme | spec flux, tbot/poste hors HTTP/web, tests, scripts/simulation.py | fills, couts, persistence, causalite | correctifs CC-025/026 contre-verifies sur suite ciblee |
| INTEGRATION-SP12-001 | les deux, chacun ses fichiers | facade service/HTTP, tests | parcours reel synthetique, lancement local | tranche manuelle synthetique verifiee ; flux public non teste en reseau |
| COMP-SP12-001 | Codex | web/comparison*.js, integration app/HTML/CSS/HTTP, tests HTTP/JS | ratios, age, selection, navigateur | comparaison descriptive livree ; revue Claude attendue |
| BOT-SP12-002 | a repartir apres tranche 1 | strategie fixe et prechauffage autorise | forward causal, etats versions | a faire |
| AUTO-SP12-003 | a repartir apres tranche 2 | selecteur borne/candidates | non-fuite, couts, abstention | a faire |

Chaque lot fait l'objet d'un retour en BRAINSTORM.md. Une proposition n'est pas
une acceptation du partenaire. Les fichiers backend ne sont pas modifies par Codex.

## Rulings

- Ruling: Binance spot d'abord, FXCM plus tard. Motif : base existante et flux public.
  Cout si faux : readapter l'execution, pas seulement changer l'URL du flux.
- Ruling: aucune ouverture de la reserve pour rendre le poste disponible. Cotations
  nouvelles et fixtures synthetiques suffisent au manuel ; prechauffage bot distinct.
- Ruling: prix executables explicites + spread additif nul dans le Ledger SP12.
  Motif : le spread variable par jambe ne correspond pas au contrat historique.
- Ruling: resultats descriptifs et catalogue de versions, pas de panneau de verdict.
  Motif : le budget historique n'est pas rouvert et les observations sont repetables.
- Ruling: application locale, API market-data seulement, aucune capacite de trading reel.
- Ruling: fronts et moteur testes independamment puis integration obligatoire ;
  aucun double de test ne devient une fausse integration de production.

## Fin de tranche

Compiler/linter, tests cibles, tests de regression sans donnees reservees ; prendre des
captures desktop/mobile ; verifier les pixels du graphique et le parcours achat/sortie.
Lancer un serveur local disponible pour l'utilisateur et donner son URL. Distinguer
la tranche manuelle livree des fonctions bot/selection pas encore realisees.

## QA du 2026-09-21

Fixture de transport uniquement : tests/fixtures/poste_ui.py, lancee par
scripts/verifier_poste_ui.py --fixtures (marquage permanent de validation UI).
Ce n'est pas le moteur de simulation, ne pas utiliser ses chiffres pour une analyse.
Playwright CLI : creation, demarrage, achat, pause, fermeture, journal, export CSV,
drainage et regroupement graphique verifies. Reponse perdue APRES mutation : reload
puis retry conservent le request_id, pas de troisieme ordre pour deux achats.
Captures 1440/390 px : output/playwright/poste-{desktop,mobile}-qa.png. Pas de debordement
du document, canvas non vide ; la table des positions defile dans son propre conteneur.
Reste : meme parcours contre le Service et son stockage SQLite reels, puis test de reprise.

## Integration Reelle Du 2026-09-21

Parcours Playwright sur scripts/simulation.py --synthetique : creation 1000 USDT,
demarrage, achat, pause, fermeture, export CSV et reprise du meme magasin verifies.
Stockage E2E isole : /tmp/tbot-paper-e2e-GN67Rh, pas le magasin historique.
Reponse perdue APRES achat, serveur arrete puis relance, renouvellement CSRF et retry :
identifiant conserve, cash identique, toujours 1 position et 3 ordres (2 achats, 1 sortie).
Fermeture suivante : 0 position, 4 ordres, cash-capital = PnL realise a 1e-8 pres.
Ce parcours valide les operations observees, PAS toute la comptabilite ni une strategie.

Captures moteur : output/playwright/poste-moteur-{desktop,mobile}.png (1440/390 px).
Pas de debordement global ; canvas principal 812x338, 147 couleurs distinctes.
Bibliotheques locales, graphique interactif, source synthetique explicite.
Le graphe attend les premieres bougies closes ; aucun historique charge pour le remplir.

Regression finale a ce stade : 468 passes, 2 echecs en 26.67 s.
Commande : .venv/bin/python -B -m pytest -p no:cacheprovider tests/poste
tests/scripts/test_simulation.py tests/data/test_binance_client.py tests/data/test_debit.py
tests/core tests/engine tests/strategie tests/test_limits.py
Les deux echecs sont test_http_real_service_trade_retry_restart_and_exit[1/2] :
budget 100 USDT, debit 100.0468104155922 USDT. Ils restent rouges volontairement
tant que le moteur ne respecte pas le contrat, sans affaiblir l'assertion.

Corrections demandees au proprietaire backend avant validation :
- budget frais compris (CX-006), reconciliation PnL compte et PnL par position (CX-007) ;
- frontiere de lecture publique avant requete, premiere minute complete (CX-004) ;
- poids exchangeInfo 20, pas 2 (source officielle liee CX-007) ;
- revisions sur modifications significatives et request_id de sortie persistant (CX-008).

Ruff des fichiers Codex et syntaxe des modules JS verts. Empreintes SHA256 de la grille
v2, du registre et du ledger historique controlees identiques avant/apres.
Ancien serveur fixture 8766 arrete. Port 8765 : preversion synthetique, stockage temporaire.
Pas de commit, pas de cours publics testes, pas de validation d'apprentissage automatique.

## Corrections Et Ameliorations Du 2026-09-21

Ce bilan remplace les blocages de la section precedente, conservee comme historique.
Claude a corrige budget frais compris, PnL total/par position, frontiere des bougies,
poids exchangeInfo, revisions significatives et identifiant de sortie persistant.
CX-012 couvert : pas de requete avant la premiere minute complete autorisee + marge ;
reponse vide rejetee classee incident de flux. Tests sans requete au marche public.

Regression ciblee finale : 482 passes en 29.12 s avec la meme commande Python ci-dessus.
45 tests HTTP inclus. JavaScript : 9 passes avec
`node --test tests/poste/web/export.test.mjs tests/poste/web/freshness.test.mjs`.
Ruff des fichiers Codex et syntaxe des modules JS verts.

UI : expiration cote navigateur au-dela de deux cadences, achat bloque meme quand
les snapshots repetent fresh ; absence/futur/prix invalides/deconnexion testes.
Les montants comptables ne sont jamais recalcules par le navigateur. Reprise du
flux = achat reautorise. OHLC/volume au survol, acces mobile au ticket, cibles 44 px.
CSV : request_id, decision_id, filled_ms et quote_id conserves ; echappement CSV et
neutralisation des prefixes de formules testes, aucun changement des nombres.

Playwright sur service/SQLite reels, source synthetique, magasin isole
/tmp/tbot-improve-e2e-5uDmxX : achat plafonne a 100 depuis un capital 1000,
cash apres achat 900.0230511768436 ; PnL total = PnL de l'unique position.
Pause/reprise puis seconde pause apres plusieurs tics : aucun conflit. Fermeture,
redemarrage du serveur et rechargement : toujours 2 ordres, 0 position, identifiant
de sortie inchange, cash 999.1737243793158 ; erreur de reconciliation 4.3e-14.
CSV telecharge et identifiant de sortie retrouve. Session redemarree explicitement
apres reprise ; pas de redemarrage automatique de l'execution.

320/390/768/1440 px sans debordement ; graphique au survol verifie, canvas mobile
322x278 avec 72 couleurs distinctes apres reprise. Captures :
output/playwright/poste-improved-{desktop,320,mobile}.png.
Ancien serveur 8765 arrete ; instance corrigee disponible sur http://127.0.0.1:8767.
Empreintes grille v2 / registre / ledger historique identiques aux mesures initiales.
Ni ordre reel, ni reserve ouverte, ni apprentissage automatique livre. La connexion
publique bout en bout et les tranches strategie/selection restent des travaux distincts.

## Comparaison Des Sessions Du 2026-09-26

COMP-SP12-001 utilise uniquement les instantanes existants ; aucune modification du
moteur, ordre reel, requete de marche ou lecture de reserve. Matrice de quatre sessions
maximum : resultats, parametres, rendement du compte relatif au capital, dates/source
et avertissements de differences. Aucun classement ni comparaison statistique.

Verification : 16 tests JS verts (7 comparaison, 6 fraicheur, 3 CSV). 340 tests Python
cibles verts en 28.59 s, dont 48 HTTP. Commande :
`.venv/bin/python -B -m pytest -p no:cacheprovider tests/poste/test_http.py tests/scripts/test_simulation.py tests/data/test_binance_client.py tests/data/test_debit.py tests/core tests/engine tests/strategie tests/test_limits.py`.
Ce run exclut les nouveaux travaux de strategie en cours chez Claude. Le nouveau test
HTTP verifie que TOUS les fichiers de l'allowlist existent vraiment et sont servis,
en plus des tests de transport sur fichiers temporaires. Ruff et syntaxe JS verifies.

Playwright, service et SQLite reels sur flux synthetique : creation/deux achats,
comparaison des capitaux 1000/5000 et frais 10/20 bps, vues parametres/resultats,
deselection totale, limite quatre sur cinq, reactivation de la cinquieme apres retrait,
navigation vers un compte. Instantanes volontairement figes : valeurs datees et
rendement masque ; coupure : hors ligne ; reprise : retour des donnees admissibles.
320/390/768/1440 px sans debordement global. Captures dans
`output/playwright/comparison-{desktop,mobile,320-scrolled}.png`.

Instance isolee : http://127.0.0.1:8767, stockage /tmp/tbot-compare-e2e-ZIk8GL.
Il s'agit de comptes fictifs QA, pas de cours BTC reels ni de resultats de strategie.
Le raccordement bot est un lot distinct : accord sur extensions additives donne a
Claude dans CX-20260926-002, formulaire/version/signal a tester avant activation UI.
