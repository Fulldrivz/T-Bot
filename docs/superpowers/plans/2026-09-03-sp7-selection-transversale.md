# SP7 — Sélection transversale : plan d'implémentation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Six signaux de sélection transversale (3 fenêtres × 2 directions, miroirs par construction), mesurés par la passe n°3 sous les mêmes barres — zéro α consommé.

**Architecture:** Un `ClassementTransversal` borné par horodatage (le jumeau du `IndiceDeMarche`), une classe de signal unique à deux directions, le câblage d'armement avec `B = k_max` transmis, et le jeu de passe basculé. Rien d'autre ne bouge.

**Tech Stack:** existant (venv 3.13, numpy, pytest, ruff).

**Spec:** `docs/specs/2026-09-03-sp7-selection-transversale-design.md`.

## Global Constraints

- venv ; zéro `except: pass` ; donnée absente lève ; 400/60 lignes (`check_limits.py tbot` ET `scripts`) ; ruff vert à chaque commit ; pas d'arrondi à l'écriture ; déterminisme (aucun tirage — les égalités de rang se départagent par l'ordre d'univers, §4) ; **jamais `git add -A`** ; purge de bytecode TOUJOURS bornée : `find tbot scripts tests tools -name __pycache__ -type d -exec rm -rf {} +`.
- Critères INCHANGÉS (0.5 / 30 / 0.20, spread 7.0) — épinglages existants intacts.
- Valeurs de la spec, verbatim : fenêtres **{5, 10, 20}** jours ; **B = k_max transmis** (jamais une constante locale dupliquée — la passe transmet `K_MAX_PASSE`, le lanceur son `k_max`) ; effectif classé d'un jour < **2 × B** → lève à la lecture ; paire muette à l'une des deux bornes du rendement glissant → absente du classement du jour (exclusion, jamais remplissage).
- Interfaces existantes (vérifiées) : `fabrique_du_fold(racine_klines, fold, paires, nom_signal, fenetre_record_jours, horizons_ms)` (`scripts/armement_signaux.py:142`) — gagne un paramètre `bornes_selection: int` ; `K_MAX_PASSE = 3` (`scripts/mesurer_signaux.py:75`, épinglé) et `GEOMETRIE["k_max"]` ; `NOMS_SIGNAUX` (8 → 14) ; `SIGNAUX_PASSE` (jeu de la passe courante) ; `IndiceDeMarche` et `_closes_journaliers` (`tbot/strategie/indice.py`) comme modèles de construction journalière ; `MarcheAligne`, `JOUR_MS` ; les aides de test `_marche`/`_paire` de `tests/strategie/test_indice.py`.

## Carte des fichiers

| Fichier | Changement | Tâche |
|---|---|---|
| `tbot/strategie/classement.py` | création : `ClassementTransversal` + `construire_classement` | 1 |
| `tbot/strategie/signaux.py` | + `SelectionTransversale` ; `NOMS_SIGNAUX` → 14 | 2 |
| `scripts/armement_signaux.py` | + `bornes_selection`, câblage des 6 noms | 2 |
| `scripts/mesurer_signaux.py` | `SIGNAUX_PASSE` → le jeu des six | 3 |
| `tests/...` | tests + épinglages | 1-3 |

---

### Task 1 : `ClassementTransversal` — le classement journalier borné

**Files:** Create `tbot/strategie/classement.py` ; Test `tests/strategie/test_classement.py`.

**Interfaces — Produces:** `construire_classement(marche: MarcheAligne, paires: list[str], debut_ms: int, fin_ms: int, lookbacks_jours: frozenset[int]) -> ClassementTransversal` ; `ClassementTransversal.rangs_a(ts_ms, lookback_jours) -> dict[str, tuple[int, int]]` (rang 1 = le plus FAIBLE rendement, effectif = paires classées ce jour) ; `.est_parmi(pair, ts_ms, lookback_jours, bornes, extremite) -> bool` (`extremite ∈ {"faible", "fort"}`) ; `.jours_clos_avant(ts_ms) -> int`.

- [ ] **Step 1: Tests qui échouent**

```python
# tests/strategie/test_classement.py
import numpy as np
import pytest

from tbot.strategie.classement import ClassementTransversal, construire_classement
from tbot.validation.folds import JOUR_MS
from tests.strategie.test_indice import _marche, _paire

MINUTE_MS = 60_000


def _trois_paires_10j():
    # A monte fort, B plate, C chute — rendements glissants 5 j strictement ordonnés C < B < A
    a = _paire("A/USDT", [100 * 1.02 ** i for i in range(10)])
    b = _paire("B/USDT", [100.0] * 10)
    c = _paire("C/USDT", [100 * 0.98 ** i for i in range(10)])
    return _marche([a, b, c]), ["A/USDT", "B/USDT", "C/USDT"]


def test_le_rang_1_est_le_plus_faible_et_l_effectif_est_complet():
    marche, paires = _trois_paires_10j()
    cl = construire_classement(marche, paires, 0, 10 * JOUR_MS, frozenset({5}))
    rangs = cl.rangs_a(8 * JOUR_MS + MINUTE_MS, 5)
    assert rangs["C/USDT"] == (1, 3) and rangs["A/USDT"] == (3, 3)


def test_est_parmi_faible_et_fort_sont_des_miroirs_exacts():
    marche, paires = _trois_paires_10j()
    cl = construire_classement(marche, paires, 0, 10 * JOUR_MS, frozenset({5}))
    ts = 8 * JOUR_MS + MINUTE_MS
    assert cl.est_parmi("C/USDT", ts, 5, 1, "faible") is True
    assert cl.est_parmi("C/USDT", ts, 5, 1, "fort") is False
    assert cl.est_parmi("A/USDT", ts, 5, 1, "fort") is True
    with pytest.raises(ValueError, match="extremite"):
        cl.est_parmi("A/USDT", ts, 5, 1, "milieu")


def test_l_acces_est_borne_au_jour_strictement_clos():
    # au milieu du jour J, le classement lu est celui du soir de J-1 : rejoue le verrou
    # tronque/entier sur 3 troncatures (technique de test_decisions_identiques_...)
    ...


def test_une_paire_muette_a_une_borne_est_absente_du_classement_du_jour():
    # B sans cotation vivante au jour J-5 (volume 0) -> absente des rangs du jour J,
    # effectif reduit a 2, les autres rangs se resserrent — jamais un rendement fabrique
    ...


def test_un_effectif_sous_2B_leve_a_la_lecture():
    # 3 paires classables, bornes=2 -> effectif 3 < 4 -> ValueError nommant le jour
    ...


def test_les_egalites_se_departagent_par_l_ordre_de_l_univers():
    # deux paires au meme rendement glissant : celle qui vient PLUS TOT dans `paires`
    # recoit le rang le plus faible ; le test le prouve dans les deux sens en inversant
    # l'ordre de `paires`
    ...


def test_un_jour_sans_aucun_classement_leve_a_la_construction():
    ...
```

- [ ] **Step 2: Implémenter** — construction sur le modèle de `construire_indice` : closes journaliers vivants par paire (réutilise `_closes_journaliers` de `indice.py` en l'important — le calcul vit à UN endroit ; s'il est privé, promeus-le en le renommant sans underscore dans `indice.py` et garde un alias privé), puis pour chaque jour clos et chaque lookback demandé : rendement `close[j]/close[j-L] − 1` pour les paires vivantes aux DEUX bornes, tri croissant avec départage par l'index dans `paires`, rangs stockés. `est_parmi` lève sur extremite inconnue, sur effectif < 2×bornes, sur lookback jamais construit. Accès via `searchsorted` sur les fins de jour (le modèle de l'indice).
- [ ] **Step 3: Suite verte, ruff, limits.** **Step 4: Commit** `feat(strategie): le classement transversal journalier, borne, departage deterministe`.

---

### Task 2 : `SelectionTransversale` et le câblage des six noms

**Files:** Modify `tbot/strategie/signaux.py`, `scripts/armement_signaux.py` ; Test `tests/strategie/test_signaux.py`, `tests/scripts/test_armement_signaux.py`, fichier d'épinglage (ajouts).

**Interfaces — Produces:** `SelectionTransversale(classement, lookback_jours, bornes, extremite, nom)` (dataclass frozen, `tire` = `est_parmi(vue.pair, ts_ms, lookback, bornes, extremite)`) ; `NOMS_SIGNAUX` → 14 (+ `faible_5`, `faible_10`, `faible_20`, `fort_5`, `fort_10`, `fort_20`) ; `fabrique_du_fold(..., bornes_selection: int)` — nouveau paramètre OBLIGATOIRE quand le nom est transversal (les appels existants pour les autres familles peuvent le passer aussi ; choisis la signature la plus propre et disclose), construit UN `ClassementTransversal` par fold (lookbacks {5,10,20}) partagé par les six.

- [ ] **Step 1: Tests** — les six noms servis avec les bons paramètres (lookback, extremite, `bornes == la valeur transmise`) ; le classement construit UNE fois par fold pour les six (espion) ; verrou tronqué/entier sur `SelectionTransversale` ; épinglage : fenêtres {5,10,20}, les 6 noms dans `NOMS_SIGNAUX`, « `bornes_selection` reçu = `K_MAX_PASSE` côté passe » — mutations mordantes (5→7, un miroir retiré du tuple, bornes codées en dur à 3 au lieu de transmises).
- [ ] **Step 2: Implémenter.** Attention aux 400 lignes d'`armement_signaux.py` (163 aujourd'hui — de la marge) et de `signaux.py`. La passe transmettra `K_MAX_PASSE`, le lanceur son `k_max` — vérifie le point d'appel du lanceur (`_fabrique_par_fold`) et mets-le à jour.
- [ ] **Step 3: Mutations avec purge bornée.** **Step 4: Suite, ruff, limits.** **Step 5: Commit** `feat(strategie,scripts): selection transversale — six signaux miroirs, B = k_max transmis`.

---

### Task 3 : Le jeu de la passe n°3

**Files:** Modify `scripts/mesurer_signaux.py` ; Test `tests/scripts/test_mesurer_signaux.py` (ajustements).

- [ ] **Step 1: Tests** — `SIGNAUX_PASSE == ("faible_5", "faible_10", "faible_20", "fort_5", "fort_10", "fort_20")` (épinglé, mutation « retirer un miroir » mord) ; la passe synthétique rend exactement ces six ; le préambule de biais (30 cellules) inchangé ; la fixture de passe doit faire tirer les signaux transversaux (un marché où les rendements divergent — ajuste si la fixture actuelle est trop plate, disclose l'ajustement).
- [ ] **Step 2: Implémenter** (le tuple + la transmission de `bornes_selection=K_MAX_PASSE` au point d'appel de `fabrique_du_fold`).
- [ ] **Step 3: Suite, ruff, limits.** **Step 4: Commit** `feat(scripts): la passe n°3 — le jeu transversal, miroirs epingles`.

---

### Task 4 : La passe n°3 réelle

- [ ] **Step 1:** Chronométrage 1 fold (`--fin-ms 1751938320000`, sortie en scratch, à nettoyer après).
- [ ] **Step 2:** La passe complète DÉTACHÉE (`Popen(start_new_session=True)`, log `data/mesure_signaux_p03.log`, exit `data/mesure_signaux_p03.exit`), fenêtre `--debut-ms 1725931920000 --fin-ms 1788198900000`. Sentinelle contrôleur.
- [ ] **Step 3:** Rapporter le tableau versionné en entier + le code de sortie. **Aucune campagne lancée.**

## Critère de fin de lot

- [ ] Suite verte (≥ 660 attendus), ruff, check_limits 0/0.
- [ ] Classement : formules recalculées à la main, bornage prouvé, muettes exclues, effectif < 2B lève, égalités départagées dans les deux sens.
- [ ] Les six signaux servis, B transmis (mutation « en dur » mordante), miroirs épinglés.
- [ ] Le livrable `_p02` (schéma versionné) existe : six signaux × 5 variantes, verdict sous les critères INCHANGÉS.
- [ ] Grille, registre, artefacts antérieurs : intacts au hash près.
