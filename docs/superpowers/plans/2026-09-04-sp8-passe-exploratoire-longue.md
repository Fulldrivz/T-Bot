# SP8 — Passe exploratoire longue : plan d'implémentation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Mesurer le gradient des horizons {1 j, 3 j, 7 j} au coût BNB (0,20 %), en mode exploratoire qui n'arme rien — 3 signaux existants × 6 variantes hypothétiques déclarées dans git.

**Architecture:** `fee_bps` traverse moteur et baselines (élargissement d'API sans changement de défaut) ; la passe gagne `--grille-hypothetique` (lecteur dédié qui refuse tout `hash_gel`, bandeau EXPLORATOIRE, jeu de signaux et coût venus du document) ; une colonne de censure `fin_de_fold` par cellule.

**Tech Stack:** existant.

**Spec:** `docs/specs/2026-09-04-sp8-passe-exploratoire-longue-design.md`.

## Global Constraints

- venv ; zéro `except: pass` ; donnée absente lève ; 400/60 lignes (`check_limits.py tbot` ET `scripts`) ; ruff vert à chaque commit ; pas d'arrondi à l'écriture ; déterminisme ; **jamais `git add -A`** ; purge bornée : `find tbot scripts tests tools -name __pycache__ -type d -exec rm -rf {} +`.
- Critères INCHANGÉS (0,5 / 30 / 0,20) — épinglages existants intacts.
- Valeurs de la spec, verbatim : coût BNB = **fee 7,5 bps/côté + spread 5,0 bps** ; variantes hypothétiques : `1j-tp8-1c1`, `1j-tp25-1c1`, `3j-tp8-1c1`, `3j-tp25-1c1`, `7j-tp8-1c1`, `7j-tp25-1c1` (JOUR_MS×{1,3,7}, Barrieres(8,8)/(25,25), spread 5,0) ; signaux : `("creux_de_marche", "creux_40", "sommet_de_marche")` ; le lecteur hypothétique **refuse** tout document portant `hash_gel` ; bandeau `EXPLORATOIRE` + phrase « un franchissement n'arme RIEN — il justifie un re-gel, au coût d'un cran d'α » dans le `.md` ; le nom du livrable porte `exploratoire`.
- **Interdits** : toucher `lancer_campagne.py` (399/400) ou `poste_visuel.py` (398/400) — s'il le fallait, extraire d'abord (dette C6 SP7) ; toucher la grille gelée, le registre, les artefacts antérieurs.
- Interfaces (vérifiées) : `FEE_BPS_DEFAUT` codé en 5 sites — `tbot/validation/campagne.py:117` (Ledger du moteur) et `scripts/excedents_campagne.py:214,267,268,288` (courbe_strategie + 3 baselines) ; `campagne.executer(...)` gagne `fee_bps: float = FEE_BPS_DEFAUT` ; `excedents_de_variante`/`series_journalieres`/`courbe_strategie` gagnent le même paramètre avec le même défaut ; `mesurer_couple` lit déjà les lignes du ledger (ts_max) — la censure = part des `exit_reason == "fin_de_fold"` sur les trades du couple ; `charger_grille` (chemin gelé, hash vérifiés) reste le SEUL chemin vers une campagne ; `NOMS_SIGNAUX` (14) borne les signaux du document hypothétique ; fixture de passe : `tests/scripts/test_mesurer_signaux.py`.

## Carte des fichiers

| Fichier | Changement | Tâche |
|---|---|---|
| `tbot/validation/campagne.py` + `scripts/excedents_campagne.py` | `fee_bps` traversant, défauts inchangés | 1 |
| `scripts/mesurer_signaux.py` (+ compagnons si 400 mord) | `--grille-hypothetique`, bandeau, censure | 2 |
| `scripts/rapport_signaux.py` | rendu du bandeau + colonne censure (zéro décision) | 2 |
| `docs/declarations/2026-09-04-passe-exploratoire-longue.json` | LA déclaration ex-ante, versionnée | 2 |
| `tests/...` | tests + épinglages | 1-2 |

---

### Task 1 : `fee_bps` traverse — les deux côtés paient pareil

**Files:** Modify `tbot/validation/campagne.py`, `scripts/excedents_campagne.py` ; Test `tests/validation/test_campagne.py`, `tests/scripts/` (ajouts).

- [ ] **Step 1: Tests qui échouent**

```python
def test_fee_bps_traverse_le_moteur_jusqu_au_ledger(tmp_path):
    # executer(..., fee_bps=7.5) -> chaque ligne du ledger porte fee_bps == 7.5
    # (colonne fee_bps de la table trades) ; sans l'argument -> 10.0 (defaut intact)
    ...

def test_fee_bps_traverse_les_baselines_du_meme_montant(tmp_path):
    # series_journalieres / excedents_de_variante avec fee_bps=7.5 : le B&H et le
    # long_aleatoire recoivent 7.5 (espionne les appels baselines.* ou compare deux
    # executions 7.5 vs 10.0 — les courbes DOIVENT differer, et differer des DEUX cotes)
    ...

def test_un_fee_bps_negatif_leve():
    ...
```

- [ ] **Step 2: Implémenter** — paramètre `fee_bps: float = FEE_BPS_DEFAUT` sur `executer` (transmis au `Ledger` de campagne.py:117 via le ctx), et sur `courbe_strategie`/`series_journalieres`/`excedents_de_variante` (transmis aux 4 sites d'excedents_campagne). Validation `fee_bps < 0 → ValueError` à l'entrée d'`executer`. Docstrings : « les deux côtés de toute comparaison paient le même coût, ou la comparaison ment ».
- [ ] **Step 3: Suite intégrale** — les 688 tests d'avant passent INCHANGÉS (défauts intacts), plus les nouveaux. ruff, check_limits (tbot ET scripts).
- [ ] **Step 4: Commit** `feat(validation,scripts): fee_bps traverse moteur et baselines — les deux cotes paient pareil`.

---

### Task 2 : Le mode hypothétique, la censure, la déclaration

**Files:** Modify `scripts/mesurer_signaux.py`, `scripts/rapport_signaux.py` ; Create `docs/declarations/2026-09-04-passe-exploratoire-longue.json` ; Test `tests/scripts/test_mesurer_signaux.py` (ajouts) + épinglage.

- [ ] **Step 1: Écrire d'abord LA déclaration** (le fichier versionné — l'engagement précède le code qui le lit) :

```json
{
  "titre": "Passe exploratoire n°4 — le gradient des horizons longs (SP8)",
  "exploratoire": true,
  "fee_bps": 7.5,
  "spread_bps": 5.0,
  "signaux": ["creux_de_marche", "creux_40", "sommet_de_marche"],
  "variantes": [
    {"nom": "1j-tp8-1c1",  "horizon_ms": 86400000,  "tp_pct": 8.0,  "sl_pct": 8.0},
    {"nom": "1j-tp25-1c1", "horizon_ms": 86400000,  "tp_pct": 25.0, "sl_pct": 25.0},
    {"nom": "3j-tp8-1c1",  "horizon_ms": 259200000, "tp_pct": 8.0,  "sl_pct": 8.0},
    {"nom": "3j-tp25-1c1", "horizon_ms": 259200000, "tp_pct": 25.0, "sl_pct": 25.0},
    {"nom": "7j-tp8-1c1",  "horizon_ms": 604800000, "tp_pct": 8.0,  "sl_pct": 8.0},
    {"nom": "7j-tp25-1c1", "horizon_ms": 604800000, "tp_pct": 25.0, "sl_pct": 25.0}
  ]
}
```

- [ ] **Step 2: Tests qui échouent**

```python
def test_le_lecteur_hypothetique_refuse_un_document_avec_hash_gel(tmp_path):
    # un document valide + cle "hash_gel" -> ValueError nommant le chemin normal
    ...

def test_le_mode_hypothetique_mesure_les_signaux_du_document(tmp_path):
    # bout-en-bout synthetique avec un document a 2 variantes / 2 signaux :
    # le tableau porte exactement ces cellules, fee_bps du ledger == celui du document,
    # le bandeau EXPLORATOIRE et la phrase d'armement figurent dans le .md,
    # le nom du livrable contient "exploratoire"
    ...

def test_un_signal_hors_NOMS_SIGNAUX_dans_le_document_leve(tmp_path):
    ...

def test_la_colonne_de_censure_est_exacte(tmp_path):
    # cas construit : un marche ou une entree tardive est forcement coupee en fin de
    # fold -> censure == (fin_de_fold / trades) recalcule depuis le ledger directement
    ...

def test_la_declaration_du_depot_est_valide_et_epinglee():
    # docs/declarations/2026-09-04-passe-exploratoire-longue.json : chargee par le
    # lecteur reel, 6 variantes aux valeurs verbatim, 3 signaux, fee 7.5/spread 5.0 —
    # une mutation du fichier (7.5 -> 10.0) doit faire echouer CE test
    ...
```

- [ ] **Step 3: Implémenter** — `charger_hypothetique(chemin) -> dict` (refuse `hash_gel`, exige `exploratoire: true`, borne les signaux à `NOMS_SIGNAUX`, valide les variantes via `campagne.Variante`/`Barrieres`) ; `main` accepte `--grille-hypothetique` (exclusif de `--grille`) ; en mode hypothétique le jeu de signaux et `fee_bps`/`spread_bps` viennent du document, la garde d'exhaustivité aussi ; `mesurer_couple` remonte `censure = fin_de_fold/n_trades` (0.0 si aucun trade, affiché « — ») ; `rapport_signaux.rendre` reçoit bandeau et censure, ne décide rien. Si `mesurer_signaux.py` (363) mord 400 : compagnon, décision au script, disclose.
- [ ] **Step 4: Suite, ruff, check_limits.** **Step 5: Commit** `feat(scripts): le mode exploratoire — un document versionne, un bandeau, une censure visible`.

---

### Task 3 : La passe exploratoire réelle

- [ ] **Step 1:** Chronométrage 1 fold (`--fin-ms 1751938320000`, sortie en scratch, nettoyée après).
- [ ] **Step 2:** La passe complète DÉTACHÉE (log `data/mesure_signaux_expl.log`, exit `.exit`), fenêtre `--debut-ms 1725931920000 --fin-ms 1788198900000`, `--grille-hypothetique docs/declarations/2026-09-04-passe-exploratoire-longue.json`. Sentinelle contrôleur.
- [ ] **Step 3:** Rapporter le tableau en entier (18 cellules, censure comprise) + le code de sortie. **Rien n'est armé, rien n'est re-gelé** — le tableau revient au propriétaire.

## Critère de fin de lot

- [ ] Suite verte (≥ 700 attendus), ruff, check_limits 0/0 ; les 688 d'avant inchangés après T1.
- [ ] `fee_bps` prouvé traversant des deux côtés ; défauts intacts.
- [ ] Le lecteur refuse `hash_gel` ; le bandeau et la phrase d'armement sont dans le `.md` ; la censure exacte sur cas construit ; la déclaration du dépôt épinglée (mutation mord).
- [ ] Le livrable exploratoire réel existe : 3 signaux × 6 variantes au coût 0,20 %, censure affichée, verdict sous les barres inchangées.
- [ ] `lancer_campagne.py` et `poste_visuel.py` NON touchés ; grille, registre, artefacts antérieurs intacts au hash près.
