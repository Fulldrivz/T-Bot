# SP9 — Amendement, re-gel, campagne 1 : plan d'implémentation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** L'amendement pré-enregistré de la barre de fréquence, la grille v2 longue mesurée et re-gelée (cran payé), le lanceur au coût BNB — puis la campagne 1, le premier verdict α-payant du projet.

**Architecture:** Deux extractions de dette d'abord (les fichiers à 400/400 et 399/400) ; l'amendement remplace la barre 30 par `EMD(σ_du_couple, n, α_registre) ≤ edge` avec le diff d'épinglage comme pré-enregistrement visible ; `parametriser_grille` s'étend aux horizons longs pour sceller les mesures du gel v2 ; le gel v2 est un NOUVEAU fichier (l'histoire ne s'écrase pas) ; `lancer_campagne` gagne `--fee-bps`. Le re-gel et la campagne sont des gestes du contrôleur, tracés.

**Tech Stack:** existant.

**Spec:** `docs/specs/2026-09-05-sp9-amendement-regel-campagne-design.md`.

## Global Constraints

- venv ; zéro `except: pass` ; donnée absente lève ; 400/60 lignes (deux invocations de `check_limits.py`) ; ruff vert à chaque commit ; pas d'arrondi à l'écriture ; déterminisme ; **jamais `git add -A`** ; purge bornée : `find tbot scripts tests tools -name __pycache__ -type d -exec rm -rf {} +`.
- Barres INTACTES hors amendement : edge ≥ 0,5 %/trade et concentration ≤ 0,20 aux passes ; TOUTES les barres de la campagne (4 baselines en conjonction, edge ≥ 0,5, borne basse > 0,3, n_eff ≥ 30). L'amendement ne touche QUE la barre de fréquence des passes.
- Valeurs de la spec, verbatim : grille v2 = les 6 variantes de `docs/declarations/2026-09-04-passe-exploratoire-longue.json`, aucune retirée ; signal de campagne : `creux_40` ; coût BNB fee 7,5 / spread 5,0 ; le gel v2 dans un NOUVEAU fichier (`data/grille_gelee_v2.json`), `data/grille_gelee.json` (v1) INTOUCHÉ ; α après re-gel = 0,00625.
- **Ruling du plan (précision du §2, consigné)** : dans la porte amendée, `sigma` = l'écart-type des edges du COUPLE mesurés par la passe elle-même (plus spécifique que le σ de variante du gel, qui mélange toutes les entrées mécaniques), `n` = les trades du couple, `α` = `Registre.alpha_disponible()` lu au moment de la passe (le registre réel par défaut, celui de `--registre` sinon). Autosuffisant dans les deux modes (gelé et hypothétique).
- Interfaces (vérifiées) : `TRADES_MINIMUM_MEDIAN` et ses épinglages (à REMPLACER bruyamment) ; `effet_minimal_detectable(sigma, n, alpha)` ; `mesurer_couple` porte déjà les edges par couple ; `parametriser_grille` : grille de balayage et constantes épinglées, `--geler` écrit gel + déclaration registre, `GRILLE_GELEE` en dur (gagne une sortie versionnée) ; `charger_grille(chemin)` du lanceur accepte déjà un chemin (`--grille`) ; `executer(fee_bps=...)` et `excedents_*(fee_bps=...)` existent (SP8-T1) — le lanceur doit les transmettre ; `lancer_campagne.py` 399/400 et `mesurer_signaux.py` 400/400 : **extraction AVANT toute retouche** (dette C6/SP7 et revue SP8).

## Carte des fichiers

| Fichier | Changement | Tâche |
|---|---|---|
| `scripts/mesurer_signaux.py` → + compagnon | extraction pure (0 comportement), puis amendement | 1, 2 |
| `scripts/lancer_campagne.py` → + compagnon | extraction pure, puis `--fee-bps` traversant | 1, 4 |
| `scripts/parametriser_grille.py` (+ épinglages) | grille de balayage étendue {1j,3j,7j}×{8,25}×1:1, `--sortie-gel` versionné | 3 |
| `tests/...` | tests + épinglages remplacés | 1-4 |

---

### Task 1 : Les deux extractions de dette — mouvement pur, zéro comportement

**Files:** Modify `scripts/mesurer_signaux.py`, `scripts/lancer_campagne.py` ; Create les compagnons nécessaires ; Tests inchangés.

- [ ] **Step 1:** Extraire de `mesurer_signaux.py` et de `lancer_campagne.py` assez de NON-décisionnel (rendu, aides, constantes de géométrie déjà à moitié parties) pour ramener chacun sous ~360 lignes — précédents du dépôt : `jeu_de_passe`, `rapport_*`, `gardes_campagne`. La décision (critères, gagnant, gardes, CLI, codes) RESTE aux scripts. Ré-exports pour que tous les tests existants passent **inchangés**.
- [ ] **Step 2:** `pytest -q` → 710 verts SANS éditer un seul test ; ruff ; check_limits 0/0 ; `git diff --stat` ne montre AUCUN fichier de tests.
- [ ] **Step 3: Commit** `refactor(scripts): dette honoree — extractions pures avant les retouches de SP9`.

---

### Task 2 : L'amendement — la barre de fréquence devient la puissance

**Files:** Modify le module de critère de la passe (post-extraction) ; Modify les épinglages ; Test (ajouts + remplacements EXPLICITES).

- [ ] **Step 1: Tests d'abord** (le diff d'épinglage EST le pré-enregistrement) :

```python
def test_l_amendement_remplace_la_barre_de_frequence_par_la_puissance():
    # l'ancienne constante TRADES_MINIMUM_MEDIAN n'existe plus (AttributeError) ;
    # la porte accepte un couple si effet_minimal_detectable(stdev(edges), n, alpha) <= edge
    # cas construit : edge 3.0, sigma 9, n 63, alpha 0.00625 -> EMD ~2.9 -> PASSE ;
    # edge 0.6, sigma 9, n 63 -> EMD ~2.9 -> RECALE (nomme « puissance », avec l'EMD chiffre)
    ...

def test_l_amendement_porte_son_pre_enregistrement():
    # le docstring de la porte contient le paragraphe du §2 de la spec (verbatim,
    # les phrases-clés : « première retouche d'un critère gelé », « pré-enregistré »,
    # « la campagne garde TOUTES ses barres ») — mutation du docstring -> échec
    ...

def test_alpha_vient_du_registre_au_moment_de_la_passe(tmp_path):
    # registre a 1 ligne -> alpha 0.0125 utilise ; 2 lignes -> 0.00625 ; espionne ou
    # construis deux cas ou l'EMD bascule le verdict entre les deux alphas
    ...

def test_moins_de_deux_edges_rend_la_puissance_incalculable_et_recale():
    # stdev exige n >= 2 ; n < 2 -> le couple est recale « puissance incalculable »,
    # jamais un sigma fabrique
    ...
```

- [ ] **Step 2:** Implémenter (sigma = stdev des edges du couple ; α lu du registre ; le verdict impute « puissance : EMD x > edge y » comme les autres barres) ; épinglages : retirer la barre 30, épingler la formule (mutation alpha codé en dur → mord ; mutation stdev→variance → mord).
- [ ] **Step 3:** Suite, ruff, limits. **Step 4: Commit** `feat(scripts): l'amendement pre-enregistre — la barre de frequence devient la puissance qu'elle approximait`.

---

### Task 3 : `parametriser_grille` étendu — les mesures du gel v2

**Files:** Modify `scripts/parametriser_grille.py` + ses épinglages ; Test (ajouts).

- [ ] **Step 1:** La grille de balayage gagne les horizons {1 j, 3 j, 7 j} × échelles TP {8, 25} × ratio {1:1} (les combinaisons longues UNIQUEMENT — le balayage historique reste intact pour la comparabilité des artefacts v1). Épinglages mis à jour EXPLICITEMENT. `--geler` gagne `--sortie-gel <chemin>` (défaut : l'historique `data/grille_gelee.json` pour compat) ; la déclaration au registre reste écrite par `--geler` (comportement v1 inchangé).
- [ ] **Step 2:** Tests : les 6 combinaisons longues mesurées sur le marché synthétique ; `--sortie-gel` écrit ailleurs SANS toucher v1 (hash v1 avant/après) ; mutation d'épinglage mord.
- [ ] **Step 3:** Suite, ruff, limits. **Step 4: Commit** `feat(scripts): la grille de balayage s'etend aux horizons longs, le gel se versionne`.

---

### Task 4 : Le lanceur au coût BNB

**Files:** Modify `scripts/lancer_campagne.py` (post-extraction) ; Test (ajouts).

- [ ] **Step 1:** `--fee-bps` (défaut `FEE_BPS_DEFAUT`) transmis à `campagne.executer` ET aux appels d'excédents/baselines (les paramètres existent depuis SP8-T1) ; l'en-tête du rapport de campagne imprime le coût aller-retour effectif. Test : fee 7,5 → chaque ligne de ledger ET les baselines à 7,5 ; défaut intact.
- [ ] **Step 2:** Suite, ruff, limits. **Step 3: Commit** `feat(scripts): le lanceur au cout reel — fee_bps traversant jusqu'au verdict`.

---

### Task 5 : Le re-gel v2 (geste du contrôleur, tracé)

- [ ] **Step 1:** `python scripts/parametriser_grille.py --paires 10` (régénère la mesure avec les combinaisons longues, hors réserve).
- [ ] **Step 2:** `--geler 1j-tp8-1c1 1j-tp25-1c1 3j-tp8-1c1 3j-tp25-1c1 7j-tp8-1c1 7j-tp25-1c1 --sortie-gel data/grille_gelee_v2.json` → vérifier : v2 écrite avec mesures + hash ; **v1 intacte au hash près** ; registre à **2 lignes**, `alpha_disponible = 0,00625`. Consigner le hash v2 au journal.

---

### Task 6 : La campagne 1 (geste du contrôleur, détaché, sentinelle)

- [ ] **Step 1:** Chronométrage sur fenêtre à 1 fold si praticable, sinon estimation depuis l'exploratoire (~7-9 min/fold × 14).
- [ ] **Step 2:** `python scripts/lancer_campagne.py --grille data/grille_gelee_v2.json --signal creux_40 --fee-bps 7.5 --debut-ms 1725931920000 --fin-ms 1788198900000` — DÉTACHÉ, log + exit, sentinelle.
- [ ] **Step 3:** Rapporter INTÉGRALEMENT : la déclaration ex-ante imprimée, le verdict k/6 avec chaque condition imputée, le registre à 3 lignes, le rendement en % du notionnel déployé. **Aucun palier suivant n'est engagé** — le verdict revient au propriétaire.

## Critère de fin de lot

- [ ] Suite verte (≥ 725 attendus), ruff, check_limits 0/0 ; les 710 d'avant inchangés après T1.
- [ ] L'amendement en code avec son pré-enregistrement testé ; l'ancienne barre ABSENTE ; α lu du registre.
- [ ] Gel v2 : 6 variantes + mesures + hash, v1 intacte, registre 2 lignes, α 0,00625.
- [ ] Campagne 1 exécutée : verdict consigné (registre 3 lignes), rapport produit, conditions imputées.
- [ ] Artefacts antérieurs tous intacts au hash près.
