# SP10 — Extension arrière data-only : plan d'implémentation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Le magasin étendu vers le passé sur l'univers point-dans-le-temps (délistées comprises), la borne arrière calculée par une marche à reculons qui s'arrête toute seule, la pré-inscription commitée avant le premier octet — et les deux seules retouches de code (marchés en flux, test délistée-en-plein-fold) qui rendent la campagne 2 exécutable.

**Architecture:** La pré-inscription d'abord (T1 — elle précède tout téléchargement, c'est sa raison d'être). Un module bibliothèque `tbot/data/archives.py` (énumération du bucket, checksums, parsing) testé hermétiquement sans réseau ; un pilote `scripts/etendre_magasin.py` (la marche, le manifeste de reprise, la règle d'arrêt, le rapport). Le lanceur passe ses marchés en flux (cache-de-un, excédents fold-major, bit-identique prouvé). La marche réelle est un geste du contrôleur, détaché, en dernier.

**Tech Stack:** existant (pandas/parquet, urllib/httpx du client SP1, zipfile/hashlib stdlib).

**Spec:** `docs/specs/2026-09-06-sp10-extension-arriere-design.md`.

## Global Constraints

- venv ; fail-closed partout (donnée absente lève, zéro `except: pass`) ; 400/60 lignes (DEUX invocations de `check_limits.py` : tbot PUIS scripts) ; ruff vert à chaque commit ; déterminisme ; **jamais `git add -A`** ; TLS jamais désactivé ; purge bornée : `find tbot scripts tests tools -name __pycache__ -type d -exec rm -rf {} +`.
- **AUCUNE mesure de performance nulle part dans SP10** : comptages de bougies et couvertures seulement. Aucun rendement, aucune passe, aucune visualisation des données nouvelles.
- Réseau : uniquement `https://data.binance.vision/...` (archives) et l'API du client SP1 existant (secours pour trous nommés). Vérification `.CHECKSUM` (SHA-256) obligatoire avant toute écriture.
- Valeurs de la spec, verbatim : filtre d'éligibilité = `STABLES`/`SUFFIXES_LEVIER`/`ANCRES` **importés** de `tbot.data.universe` (jamais recopiés) ; mesurable(paire, M) ⟺ archive existe ET heures de bougies vivantes (volume > 0, comptées /60) ≥ `(MIN_HEURES / MIN_JOURS) × jours(M)` avec MIN_HEURES=8000.0, MIN_JOURS=540 (constantes de `scripts/telecharger_univers.py`) ; arrêt si compte < 60 OU une ancre (BTCUSDT/ETHUSDT) non mesurable ; `debut_ms` = premier ms UTC du mois suivant l'arrêt ; grille `bb85fe3790ef720d`, signal `creux_40`, fee 7,5.
- `data/` jamais commité. Le registre (3 lignes) n'est PAS touché. Grilles v1/v2 intactes au hash près.

## Carte des fichiers

| Fichier | Rôle | Tâche |
|---|---|---|
| `docs/declarations/2026-09-06-preinscription-campagne-2.md` | la pré-inscription, avant tout octet | 1 |
| `tests/test_preinscription.py` | épinglage des phrases-clés | 1 |
| `tbot/data/archives.py` (+ tests) | bucket, checksum, parse — hermétique | 2 |
| `scripts/etendre_magasin.py` (+ tests) | la marche à reculons, manifeste, rapport | 3 |
| `scripts/lancer_campagne.py`, `scripts/excedents_campagne.py` (+ tests) | marchés en flux | 4 |
| `tests/validation/test_campagne.py` (ajout) | délistée en plein fold | 5 |
| — geste contrôleur | exécution de la marche réelle | 6 |

---

### Task 1 : La pré-inscription — commitée avant le premier octet

**Files:** Create `docs/declarations/2026-09-06-preinscription-campagne-2.md` ; Create `tests/test_preinscription.py`.

- [ ] **Step 1:** Écrire le document, reprenant la spec §5 : la règle de borne du §3 verbatim (formule de mesurabilité incluse) ; la fenêtre « de la borne mécanique au plus récent disponible au moment du tir » ; MÊME grille v2 (`bb85fe3790ef720d`), même signal `creux_40`, même coût (fee 7,5) ; l'engagement zéro mesure / zéro passe / zéro visualisation sur les données nouvelles avant le tir, UN SEUL tir ; l'impureté résiduelle du §1 de la spec reproduite ; la mention que le registre n'est pas touché (le cran 0,003125 se paie au tir). Terminer par « ## La borne obtenue (factuel, ajouté après la marche) » suivi de « _À compléter par le contrôleur à l'issue de T6 — ajout strictement factuel, l'historique git fait foi de l'antériorité de la règle._ »
- [ ] **Step 2: Le test d'épinglage** :

```python
from pathlib import Path

DECLARATION = Path("docs/declarations/2026-09-06-preinscription-campagne-2.md")

def test_la_preinscription_existe_et_porte_ses_engagements():
    texte = DECLARATION.read_text(encoding="utf-8")
    for phrase in [
        "borne mécanique", "au plus récent disponible au moment du tir",
        "bb85fe3790ef720d", "creux_40", "fee 7,5",
        "zéro mesure", "UN SEUL tir", "0,003125",
        "(MIN_HEURES / MIN_JOURS)",  # la règle, pas une paraphrase
    ]:
        assert phrase in texte, f"phrase-clé absente de la pré-inscription : {phrase!r}"

def test_la_preinscription_n_engage_pas_le_registre():
    texte = DECLARATION.read_text(encoding="utf-8")
    assert "le registre n'est pas touché" in texte.lower().replace("’", "'")
```

- [ ] **Step 3:** `pytest tests/test_preinscription.py -v` → 2 verts. Ruff.
- [ ] **Step 4: Commit** `docs(declarations): la pre-inscription de la campagne 2 — avant le premier octet` (chemins explicites : le .md ET le test).

---

### Task 2 : `tbot/data/archives.py` — le bucket, les checksums, le parsing (hermétique)

**Files:** Create `tbot/data/archives.py` ; Create `tests/data/test_archives.py`.

**Interfaces — Produces:**
- `symboles_du_bucket(pages: Iterable[str]) -> list[str]` — parse les pages XML S3 (éléments `<Prefix>data/spot/monthly/klines/XXXUSDT/</Prefix>`), rend les symboles triés ; la pagination (NextMarker) est gérée par l'appelant qui fournit les pages.
- `symboles_eligibles(symboles: list[str]) -> list[str]` — applique le filtre SP1 par IMPORT : quote USDT, hors `STABLES`, hors suffixes `SUFFIXES_LEVIER` (de `tbot.data.universe`).
- `url_mensuelle(symbole: str, annee: int, mois: int) -> tuple[str, str]` — (url zip, url checksum) : `https://data.binance.vision/data/spot/monthly/klines/{S}/1m/{S}-1m-{AAAA}-{MM}.zip`.
- `verifier_checksum(zip_octets: bytes, checksum_texte: str, nom_attendu: str) -> None` — SHA-256 hex comparé au premier champ ; nom de fichier du second champ comparé ; écart → ValueError.
- `bougies_du_zip(zip_octets: bytes) -> list[Candle]` — un seul CSV par zip, 12 colonnes sans entête ; colonnes 0-5 → `Candle(open_time_ms, open, high, low, close, volume)`.

- [ ] **Step 1: Tests d'abord** (fixtures locales, AUCUN réseau) :

```python
def test_symboles_du_bucket_parse_les_pages_xml():
    page = ('<?xml version="1.0"?><ListBucketResult>'
            "<CommonPrefixes><Prefix>data/spot/monthly/klines/BTCUSDT/</Prefix></CommonPrefixes>"
            "<CommonPrefixes><Prefix>data/spot/monthly/klines/MIRUSDT/</Prefix></CommonPrefixes>"
            "<CommonPrefixes><Prefix>data/spot/monthly/klines/ETHBTC/</Prefix></CommonPrefixes>"
            "</ListBucketResult>")
    assert symboles_du_bucket([page]) == ["BTCUSDT", "ETHBTC", "MIRUSDT"]

def test_symboles_eligibles_replique_le_filtre_sp1():
    bruts = ["BTCUSDT", "ETHBTC", "USDCUSDT", "BTCUPUSDT", "MIRUSDT", "ETHUSDT"]
    assert symboles_eligibles(bruts) == ["BTCUSDT", "ETHUSDT", "MIRUSDT"]
    # ETHBTC : quote non-USDT ; USDCUSDT : STABLES ; BTCUPUSDT : SUFFIXES_LEVIER

def test_verifier_checksum_refuse_l_ecart():
    octets = b"contenu"
    bon = hashlib.sha256(octets).hexdigest()
    verifier_checksum(octets, f"{bon}  X-1m-2020-01.zip", "X-1m-2020-01.zip")  # passe
    with pytest.raises(ValueError, match="checksum"):
        verifier_checksum(octets, f"{'0'*64}  X-1m-2020-01.zip", "X-1m-2020-01.zip")
    with pytest.raises(ValueError, match="nom"):
        verifier_checksum(octets, f"{bon}  AUTRE.zip", "X-1m-2020-01.zip")

def test_bougies_du_zip_lit_les_six_premieres_colonnes(tmp_path):
    # zip fabriqué : 2 lignes CSV 12 colonnes, horodatages ms (13 chiffres)
    ligne = ("1577836800000,7195.24,7196.25,7178.64,7179.78,555.98,"
             "1577836859999,3997900.9,890,278.1,1999845.0,0")
    ...  # fabriquer le zip en mémoire, vérifier open_time_ms/open/volume exacts

def test_un_horodatage_en_microsecondes_leve():
    # Binance a changé le format des archives en 2025 (µs, 16 chiffres) ; SP10 ne
    # télécharge que ≤ 2024 — un fichier µs est une anomalie qui LÈVE, jamais
    # une division silencieuse. match="microsecondes"
    ...

def test_une_entete_ou_une_cellule_non_numerique_leve():
    # première cellule non entière (entête « open_time » des fichiers récents) → ValueError
    ...
```

- [ ] **Step 2:** Vérifier l'échec (module absent). **Step 3:** Implémenter — parsing XML par `xml.etree.ElementTree` ; garde d'horodatage : `10**12 <= open_time < 10**13` sinon ValueError nommant le format ; `int()` strict sur la première cellule. **Step 4:** Suite ciblée verte, ruff, limits ×2. **Step 5: Commit** `feat(data): les archives publiques — enumeration, checksums, parsing, gardes de format`.

---

### Task 3 : `scripts/etendre_magasin.py` — la marche à reculons

**Files:** Create `scripts/etendre_magasin.py` ; Create `tests/scripts/test_etendre_magasin.py`.

**Interfaces — Consumes:** T2 (`symboles_eligibles`, `url_mensuelle`, `verifier_checksum`, `bougies_du_zip`) ; `KlineStore.ecrire` (idempotent par `drop_duplicates`) ; `MIN_HEURES`/`MIN_JOURS` importés de `scripts.telecharger_univers`.
**Produces:** CLI `python scripts/etendre_magasin.py [--racine data/klines] [--jusqua 2024-08] [--limite-mois N]` ; manifeste `data/klines_archives_manifest.json` ; rapport `data/rapport_extension.md`.

- [ ] **Step 1: Tests d'abord** — le réseau est INJECTÉ en entier : `telecharger: Callable[[str], bytes | None]` (None = 404) pour les zips/checksums ET `lister_pages: Callable[[], Iterable[str]]` pour l'énumération du bucket ; tout en tmp_path :

```python
def test_la_marche_s_arrete_au_premier_mois_sous_60_et_consigne_la_borne(tmp_path):
    # faux bucket : 61 symboles éligibles en 2024-08 et 2024-07, mais 59 en 2024-06
    # → la marche écrit 2024-08 et 2024-07, télécharge 2024-06, s'arrête ;
    # borne consignée = 2024-07 (premier ms UTC), rapport nomme « 59 < 60 »
    ...

def test_une_ancre_non_mesurable_arrete_meme_a_60_paires(tmp_path):
    # 60 paires mesurables mais BTCUSDT sous la densité → arrêt, motif « ancre »
    ...

def test_la_densite_de_mesurabilite_est_celle_de_sp1_au_prorata(tmp_path):
    # mois de 30 jours : plancher = 8000/540*30 = 444.44 h = 26 666 bougies vivantes ;
    # une paire à 26 600 bougies vivantes (volume>0) est NON mesurable ; à 26 700, mesurable ;
    # les bougies à volume nul ne comptent PAS (en injecter 200 ne change rien)
    ...

def test_la_reprise_saute_les_mois_du_manifeste(tmp_path):
    # manifeste pré-rempli pour (BTCUSDT, 2024-08) → le faux téléchargeur n'est PAS
    # rappelé pour ce couple (compteur d'appels), et le parquet reste identique
    ...

def test_un_checksum_faux_leve_et_n_ecrit_rien(tmp_path):
    # zip servi avec CHECKSUM altéré → ValueError, parquet absent, manifeste sans la ligne
    ...

def test_un_trou_d_archives_est_nomme_au_rapport(tmp_path):
    # un symbole présent en 2024-08 et 2024-06 mais 404 en 2024-07 → le rapport
    # porte une section « Trous d'archives » nommant (symbole, mois) ; la marche
    # NE le comble PAS elle-même (le secours API est un geste du contrôleur, T6)
    ...

def test_le_rapport_ne_contient_aucun_rendement(tmp_path):
    # le rapport liste comptes/couvertures/mois ; asserts négatifs : aucun des mots
    # « edge », « rendement », « pnl », « excedent » n'apparaît (doctrine zéro mesure)
    ...
```

- [ ] **Step 2:** Échec vérifié. **Step 3:** Implémenter : énumération une fois (pages listées par l'appelant réseau, T2 parse) ; boucle mois décroissants depuis `--jusqua` ; par mois : télécharger zip+checksum de chaque éligible absent du manifeste (404 = absent du mois, licite), vérifier, parser, `KlineStore.ecrire`, manifeste `{symbole, mois, sha256, bougies, bougies_vivantes}` écrit incrémentalement ; compter les mesurables ; règle d'arrêt (compte < 60 OU ancre) ; à l'arrêt : rapport + borne (`debut_ms` dérivé, consigné dans le rapport). `--limite-mois` pour les tests et le chronométrage. Concurrence bornée (5, motif SP1). **Step 4:** Suite, ruff, limits ×2. **Step 5: Commit** `feat(scripts): la marche a reculons — l'univers point-dans-le-temps entre au magasin, la borne s'arrete toute seule`.

---

### Task 4 : Les marchés en flux — le lanceur tient ~80 folds

**Files:** Modify `scripts/lancer_campagne.py` (bloc ligne ~236 : `marches = {f.index: univers_commun(...) for f in folds}`) ; Modify `scripts/excedents_campagne.py` ; Test `tests/scripts/test_lancer_campagne.py` (ajouts).

**Interfaces — Produces:** `MarchesParesseux(racine_klines, folds)` — mapping `__getitem__(index) -> (univers, prix, minutes)` qui charge à la demande et ne garde que LE DERNIER fold (cache-de-un) ; `excedents_toutes_variantes(marches, racine_bases, folds, variantes, resultats, graine, prefixe, fee_bps)` — fold-MAJOR (un chargement par fold), même tuple de retour que `_excedents_par_variante`, garde `hors_univers` préservée par (fold, variante).

- [ ] **Step 1: Tests d'abord** :

```python
def test_le_cache_de_un_ne_garde_qu_un_fold(monkeypatch):
    # espionner univers_commun (compteur) ; accéder fold 0, 1, 0 → 3 chargements
    # (le retour au fold 0 RECHARGE : c'est le prix du flux, pas un défaut)
    ...

def test_les_marches_en_flux_rendent_un_etat_bit_identique(tmp_path):
    # sur le marché synthétique court existant (motif des tests d'intégration) :
    # l'ancien chemin (dict précalculé) et le nouveau (MarchesParesseux +
    # excedents_toutes_variantes) rendent des exports JSON identiques à l'octet
    # (verdicts, excédents, rendements, edges) — trié par clés
    ...

def test_l_univers_est_calcule_une_fois_puis_les_tableaux_relaches():
    # la passe univers ne retient que les listes de paires (pas prix/minutes) :
    # après construction, aucun tableau numpy des folds 0..n-1 n'est référencé
    # (weakref sur les prix du fold 0 → mort après la passe)
    ...
```

- [ ] **Step 2:** Échec vérifié. **Step 3:** Implémenter : passe univers légère (`univers[i] = univers_commun(racine, fold)[0]`, tableaux relâchés aussitôt) ; `MarchesParesseux` pour la campagne ET les excédents ; `excedents_toutes_variantes` fold-major réutilisant `courbe_strategie`/`excedents_du_fold`/`_singe_du_fold` existants ; `_excedents_par_variante` supprimé ou réduit à un adaptateur. Attention aux 331/400 lignes du lanceur : si la marge manque, `MarchesParesseux` va dans `scripts/grille_de_campagne.py` (compagnon existant). **Step 4:** Suite COMPLÈTE (les tests de campagne existants prouvent la non-régression), ruff, limits ×2. **Step 5: Commit** `feat(scripts): les marches en flux — la campagne tient quatre-vingts folds en memoire bornee`.

---

### Task 5 : Le test « délistée en plein fold »

**Files:** Modify `tests/validation/test_campagne.py` (ajout, fixtures synthétiques existantes).

- [ ] **Step 1: Le test** :

```python
def test_une_paire_delistee_en_plein_fold_cloture_au_dernier_prix_vivant(tmp_path):
    # marché synthétique : la paire B n'a des bougies que sur la première moitié
    # de la fenêtre de test ; la stratégie (toujours-acheteuse du motif existant)
    # ouvre B avant la mort ; assertions :
    #   1. executer() rend un ResultatFold sans lever ;
    #   2. le ledger de B montre une sortie au DERNIER close vivant de B ;
    #   3. aucune bougie de B après sa mort n'a produit de fill (journal) ;
    #   4. le rendement du fold intègre la perte/le gain de B (pas d'oubli façon
    #      « mécanisme TUT » du legacy)
    ...
```

- [ ] **Step 2:** Le vérifier VERT si le moteur fait déjà le bon geste — c'est un épinglage de comportement, pas une correction. S'il échoue : STOP, consigner au ledger, le constat remonte au contrôleur (un moteur qui oublie une délistée est un bug de SP3, hors périmètre d'un test — ruling requis).
- [ ] **Step 3:** Suite, ruff. **Step 4: Commit** `test(validation): la delistee en plein fold — le chemin que le magasin de survivantes n'exercait jamais`.

---

### Task 6 : La marche réelle (geste du contrôleur, détaché, sentinelle)

- [ ] **Step 1:** Chronométrage : `--limite-mois 2` d'abord (~2 mois × ~300 symboles), extrapoler.
- [ ] **Step 2:** `python scripts/etendre_magasin.py` — DÉTACHÉ (log + fichier .exit + sentinelle, motif SP9). Estimation : ~30 Go de transfert, quelques heures.
- [ ] **Step 3:** Vérifications : manifeste cohérent (échantillon de checksums recontrôlé), `rapport_extension.md` complet, comptes par mois monotones lisibles, borne consignée ; grilles v1/v2 et registre intacts au hash près ; magasin : `paires_disponibles()` élargi, les 105 d'origine étendues. Si le rapport nomme des trous d'archives : ruling du contrôleur sur le comblement par l'API existante (un trou DANS la fenêtre retenue se comble avant de déclarer la marche finie ; un trou avant la borne est sans objet).
- [ ] **Step 4:** Compléter la section factuelle de la pré-inscription (mois d'arrêt, compte au mois d'arrêt, `debut_ms` dérivé), commit du seul .md — l'historique git prouve l'antériorité de la règle. Consigner au journal du lot. **Aucun tir n'est engagé** — le moment de la campagne 2 reste une décision du propriétaire.

## Critère de fin de lot

- [ ] Suite verte (≥ 742 + ajouts), ruff, check_limits 0/0 ×2 ; aucun test existant modifié.
- [ ] Pré-inscription commitée AVANT tout code de téléchargement (l'ordre des commits fait foi) et épinglée.
- [ ] Magasin étendu, manifeste + rapport sans un seul rendement, borne mécanique consignée.
- [ ] Marchés en flux bit-identiques ; test délistée vert ; artefacts antérieurs intacts au hash près.
