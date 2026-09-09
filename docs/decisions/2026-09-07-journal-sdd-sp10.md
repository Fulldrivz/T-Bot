# Journal SDD — SP10 : l'extension arrière data-only, l'univers point-dans-le-temps

Plan : `docs/superpowers/plans/2026-09-06-sp10-extension-arriere.md` —
spec : `docs/specs/2026-09-06-sp10-extension-arriere-design.md` — pré-inscription :
`docs/declarations/2026-09-06-preinscription-campagne-2.md` (avec son erratum daté).
Branche `sp10-extension-arriere` depuis master `a869bee`.

## Ce qui a été livré

- **T1** (`d21696b`, `82b1afb`) : la pré-inscription de la campagne 2, commitée AVANT le
  premier octet téléchargé (l'ordre des commits fait foi), épinglée par test — ronde 1 :
  la formule `debut_ms` était implicite (« dérive mécaniquement ») ; énoncée et épinglée.
- **T2** (`20a6bb3`) : `tbot/data/archives.py` — énumération du bucket, checksums SHA-256,
  parsing, gardes de format — hermétique, zéro réseau.
- **T3** (`3dd18dd`, `c3328d0`) : la marche à reculons (`scripts/etendre_magasin.py` +
  `marche_archives.py`) — réseau injecté en entier, manifeste de reprise, la règle d'arrêt ;
  ronde 1 : l'invariant « `--limite-mois` ne fabrique jamais une borne » épinglé par
  mutation, le bord d'année en valeur littérale.
- **T4** (`63755c1`, `9841006`) : les marchés en flux — cache-de-un, excédents fold-major,
  **bit-identique prouvé** (la mutation de graine le casse) ; ronde 1 : la garde
  `hors_univers` épinglée sur la voie de production (retirée → 0 échec avant), message
  verbatim.
- **T5** (`84d02fa`) : le test « délistée en plein fold » — vert du premier coup, moteur
  intouché ; assertion différentielle non tautologique (−0,00110 avec B vs −0,00155 sans).
- **T6, les vagues du réel** : `4fa772a` (URL du listing S3 ; noms non-ASCII — `币安人生TRY`),
  `c168675` (retry borné réutilisant le client SP1), `025a779` (remplissage uniforme C15,
  erratum daté, test du poste à fenêtre explicite), puis la vague finale (voir plus bas).

## Ce que le réel a appris aux tests hermétiques

Cinq défauts hors de portée du TDD hermétique, tous trouvés par exécution réelle :
la racine du site rend du HTML (pas le listing S3) ; le bucket contient des symboles
non-ASCII ; une coupure réseau tuait 8 h de marche ; **163 symboles-îlots** (le bassin de
candidats n'aurait pas été uniforme — le biais du survivant subsistait sur 2024-09→2026-08) ;
les archives 2025+ sont en **microsecondes**. Et la revue finale en a reproduit un sixième :
une borne « mécanique » dans le futur si le premier mois marché n'a pas d'archive.

Faits empiriques établis : archive == magasin API, bougie par bougie (BTC 2024-10 : 44 640,
BTC 2026-06 : 43 200 — zéro différence) ; 4 pages de bucket, 3 710 symboles, **675
éligibles USDT** (délistées comprises : MIRUSDT, ANCUSDT) ; cadence ~1 couple/s ;
compression 10,8× (SP9) ; le poste visuel sur la fenêtre déclarée d'origine rend
fold14 / 17 trades / −970,29 — **le magasin étendu ne change rien sur la fenêtre déclarée**.

## Rulings du lot

- **C11** : ElementTree stdlib conservé (source XML unique en TLS vérifié).
- **C12** : le mois d'arrêt est écrit au magasin (données inertes avant `debut_ms`).
- **C13** : la garde de format vise la structure, pas l'alphabet ; URL percent-encodée.
- **C14** : retry borné = le motif du client SP1, constantes importées, plafond qui lève.
- **C15** : la marche couvre chaque (symbole, mois) depuis le dernier mois du magasin —
  le magasin SP1 n'est ni spécial ni protégé ; erratum additif et daté.
- **C16** : le test réel du poste épingle la fenêtre déclarée.
- **C17** : µs normalisées par ligne avec l'invariant `% 1000 == 0` — jamais divisé en silence.
- **C18** : un arrêt mécanique exige au moins un mois franchi ; sinon la marche lève.
- **C19** : manifeste atomique (`.tmp` + `os.replace`), trié.
- **C20** : les bougies divergentes archive/API sont COMPTÉES au manifeste et au rapport.
- **C21** : les trous d'archives sont des absences réelles de marché (vérifié API) — rien à combler.

## La borne obtenue — 2020-06, 47 < 60

La marche complète (tentative 2, `606ea6b`) a tourné 5 h 31 depuis 2026-08 (dérivé du
magasin) : **arrêt mécanique au mois 2020-06 (47 paires mesurables < 60)**, le mois
précédent franchi, 2020-07, en comptait 64. **`debut_ms` de la campagne 2 =
1593561600000** (2020-07-01T00:00:00Z). Couverture : 75 mois, 24 971 couples, 669
symboles (délistées comprises), 12 Go, 3 checksums rejoués conformes. La fenêtre de la
campagne 2 passe de ~2 ans à **~6,2 ans** (≈ 66 folds au lieu de 14).

Ce que la marche a rendu visible, et consigné dans la pré-inscription :
- **109 bougies divergentes** archive/magasin sur 78 couples — toutes en 2026-08, 1 à 3
  par paire : les dernières bougies du téléchargement API initial, encore en cours à leur
  récupération ; l'API d'aujourd'hui confirme l'archive (8/8 sur BTC). C20 a servi.
- **82 trous d'archives** sur 3 symboles (CVC 2023, FTT à la chute de FTX, USDS) — vérifiés
  contre l'API : des absences RÉELLES de marché (relistings 2023-05-12, 2023-09-22,
  2026-04-09). Ruling C21 : rien à combler.
- Table des mesurables : plateau ~370-395 en 2024-2025, creux à 150 en 2022-12 (FTX) et
  163 en 2023-08, décroissance régulière vers 2020 — la borne tombe où la règle le dit.
- Le retry borné (C14) a repris plusieurs 503, resets et timeouts à la première tentative.
- Grilles v1/v2 et registre (3 lignes) intacts au hash près ; 3 tests réels verts sur le
  magasin final (9/9), suite hermétique 803.

Observation sans action : USDSUSDT 2026-04+ est un stablecoin absent de la liste `STABLES`
de SP1 (antérieure) — l'ajouter maintenant serait une retouche post-hoc du filtre d'univers
gelé. On ne touche pas, on le dit.

**Aucun tir n'est engagé.** La campagne 2 (dernier cran lisible, α = 0,003125, ~66 folds,
~8-10 h) se lancera sur décision du propriétaire :
`python scripts/lancer_campagne.py --grille data/grille_gelee_v2.json --signal creux_40
--fee-bps 7.5 --debut-ms 1593561600000 --fin-ms <plus récent disponible au moment du tir>`.

## Incidents honnêtes

- Quatre pauses mortes de sous-agents (fin de tour sur attente), deux coupures réseau et
  un redémarrage de session en pleine vague 3 — tout repris par message, rien perdu.
- Un implémenteur a divulgué que son motif `pytest | tail` masquait le code de sortie de
  pytest pendant toute T3 ; atténué par les suites indépendantes des relecteurs ; le motif
  est banni des briefs suivants.
- Dette : `excedents_campagne.py` à 399/400 ; `excedents_de_variante` morte en production
  (gardée comme référence du test bit-identique) ; `_nom_paire` privé importé par deux sites.

## La vague finale (`606ea6b`)

Réponse unique aux trois Important de la revue de branche entière (opus) et au défaut µs
du run réel : `_horodatage_ms` par ligne et par magnitude ; un arrêt mécanique exige un
mois franchi, sinon la marche lève ; manifeste `.tmp` + `os.replace`, trié ;
`KlineStore.divergences` compte ce que l'archive changerait ; `scripts/rapport_marche.py`
extrait (marche_archives 391 → 340). Relecture scopée : ADDRESSED ×4 + 5 minors, mutations
C17/C18/C20 mordantes, 803 hermétiques ×2. La revue finale avait confirmé la chaîne
pré-inscription → règle → code → erratum mot pour mot, l'étanchéité, `tbot/validation`
vide au diff, l'ordre des commits (pré-inscription 23:08 avant tout code d'acquisition 23:41).

## Addendum du 2026-09-09 — la campagne 2 rendue : 0/6

Tir décidé par le propriétaire le 2026-09-08. Tentative 1 : panne au fold 40 (56 parquets
évincés par iCloud — `TimeoutError` dans pyarrow ; correctif d'environnement `data` →
`data.nosync` + lien, choix du propriétaire, `.gitignore` étendu `6a68818`). Tentative 2 :
~11 h, 65 folds, univers commun de 57 à 60 paires (les délistées écartées fold par fold :
LUNA/UST aux folds 19-20, FTT au 26, MIR au 28…). **Verdict 0/6, registre 4 lignes**
(campagne 3 au sens du registre, α consommé 0,003125, sha `6a68818`, données `a770c766`).
Excédents cumulés vs BTC de −2,15 à −2,54 ; 23 folds sur 65 sans trade ; rendement agrégé
sur notionnel −0,13 % à +0,63 %. α suivant : 0,0015625 — sous le plancher lisible. Résultat
final du protocole. Conduite : arrêt sans argent réel.
