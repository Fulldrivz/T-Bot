# SP5 — Le Poste visuel : plan d'implémentation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Voir ses trades sur des chandeliers façon Binance : un rejeu-garde train-only qui persiste un ledger, et une page HTML locale générée depuis lui — sans qu'aucun chiffre soit inventé.

**Architecture:** `scripts/poste_visuel.py` porte la décision (CLI, rejeu via `campagne.executer` sur un pseudo-fold, gardes) ; `scripts/rendu_poste.py` porte le rendu pur (HTML + TradingView Lightweight Charts épinglé, données embarquées en JSON). Tout affichage vient du ledger.

**Tech Stack:** Python 3.13 (venv), sqlite (lecture ledger), lightweight-charts@4.2.0 (CDN jsdelivr, épinglé), pytest, ruff.

**Spec:** `docs/specs/2026-09-02-sp5-poste-visuel-design.md`.

## Global Constraints

- venv du projet ; zéro `except: pass` ; donnée absente lève ; 400 lignes/fichier, 60/fonction (`check_limits.py tbot` ET `scripts` à 0) ; `ruff` vert à chaque commit ; jamais `git add -A`.
- **Lecture seule absolue hors `data/visuel/`** : grille, registre, klines, artefacts de passe intacts (les tests le vérifient au hash).
- **La réserve ne s'affiche jamais** : frontière = dernier horodatage global des klines − 180 j ; toute bougie au-delà est refusée (garde + test).
- **Aucun chiffre inventé** : PnL/edge/agrégats lus du ledger (`raw_rows`, `courbe_strategie`) — la page ne recalcule rien.
- **Déterminisme** : même ledger → page sha-identique ; aucune horloge murale dans la page.
- Librairie épinglée : `https://cdn.jsdelivr.net/npm/lightweight-charts@4.2.0/dist/lightweight-charts.standalone.production.js` ; échec de chargement → bandeau visible, jamais une page blanche.
- Interfaces consommées (signatures réelles, vérifiées) : `pseudo_fold(fold)` (`scripts/mesurer_signaux.py:102`), `univers_mesurable(...)` / `fabrique_du_fold(racine, fold, paires, nom_signal, fenetre_record_jours, horizons_ms)` (`scripts/armement_signaux.py:58/96`), `FENETRE_RECORD_PASSE_JOURS = 60`, `charger_grille`/`variantes_de_grille` (`scripts/lancer_campagne.py`), `campagne.executer(..., univers_par_fold=..., prefixe_run=...)` + `run_id_de`, `courbe_strategie(chemin_ledger, run_id, fold) -> Rejeu`, colonnes du ledger : `pair, qty, entry_px, notional, entry_ts_ms, exit_px, exit_ts_ms, exit_reason, pnl` (+ `raw_rows` trié par `decision_id`), `decouper`, `JOUR_MS`, `NOMS_SIGNAUX`, fixture de marché synthétique de `tests/validation/test_campagne.py` (les `...` des tests ci-dessous désignent SA réutilisation — jamais une fixture parallèle).

## Carte des fichiers

| Fichier | Rôle | Tâche |
|---|---|---|
| `scripts/poste_visuel.py` | décision : CLI, rejeu-garde, gardes, assemblage des données | 1 |
| `scripts/rendu_poste.py` | rendu pur : page HTML, zéro décision, zéro recalcul | 2 |
| `tests/scripts/test_poste_visuel.py` | tests des deux + intégrité | 1-3 |

---

### Task 1 : Le rejeu-garde et l'assemblage des données

**Files:** Create `scripts/poste_visuel.py`, `tests/scripts/test_poste_visuel.py`.

**Interfaces:**
- Produces: `rejouer_et_garder(racine_klines, fold_reel, nom_signal, nom_variante, grille, racine_visuel) -> dict` — rejoue le couple sur `pseudo_fold(fold_reel)`, bases gardées dans `racine_visuel/fold<k>-<signal>-<variante>/`, et rend `{"identite": {...}, "par_paire": {pair: {"candles": [...], "trades": [...]}}, "equity": [...], "agregats": {...}}` ; `frontiere_reserve(racine_klines) -> int` ; `main() -> int`.

- [ ] **Step 1: Tests qui échouent** (écris-les d'abord, vérifie l'échec `ModuleNotFoundError`)

```python
# tests/scripts/test_poste_visuel.py
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from scripts.poste_visuel import frontiere_reserve, rejouer_et_garder  # noqa: E402


def test_le_rejeu_garde_le_ledger_et_rend_les_trades(tmp_path):
    racine, fold, paires, grille = ...  # fixture réelle de test_campagne + grille factice
    d = rejouer_et_garder(racine, fold, "fade_de_spike", <nom variante>, grille, tmp_path / "v")
    bases = tmp_path / "v" / f"fold{fold.index}-fade_de_spike-<nom variante>"
    assert (bases / "ledger.sqlite").exists()          # GARDÉ, pas éphémère
    n_trades_ledger = ...                               # COUNT(*) sqlite direct sur le ledger
    n_trades_rendus = sum(len(p["trades"]) for p in d["par_paire"].values())
    assert n_trades_rendus == n_trades_ledger and n_trades_ledger > 0
    assert d["agregats"]["n_trades"] == n_trades_ledger


def test_chaque_trade_rendu_vient_du_ledger_champ_a_champ(tmp_path):
    # un trade tiré au hasard du dict rendu == la ligne sqlite (pair, entry_ts_ms,
    # entry_px, exit_ts_ms, exit_px, exit_reason, pnl, notional) — AUCUN champ recalculé
    ...


def test_un_repertoire_existant_est_refuse(tmp_path):
    # créer bases/ à l'avance -> le rejeu lève en nommant le répertoire à supprimer
    ...


def test_les_bougies_rendues_s_arretent_a_la_fenetre_de_jeu(tmp_path):
    # max(candle["time"]) < pseudo.test_fin_ms ; min >= un lookback borné avant test_debut
    ...


def test_la_frontiere_de_reserve_refuse_au_dela(tmp_path):
    # frontiere_reserve = dernier ts global - 180 j (construis un magasin synthétique,
    # vérifie la valeur exacte) ; une demande de fenêtre qui la mord lève
    ...


def test_un_signal_ou_une_variante_inconnus_sont_refuses(tmp_path):
    # signal hors NOMS_SIGNAUX -> ValueError ; variante absente de la grille -> ValueError
    ...
```

Chaque `...` = corps à écrire selon le commentaire (le contrat) ; la fixture vient de
`tests/validation/test_campagne.py`, la grille factice des fonctions de gel réelles en
tmp_path (jamais la vraie).

- [ ] **Step 2: Implémenter** — structure imposée :

```python
#!/usr/bin/env python3
"""Le Poste : rejouer UN couple (signal x variante) et garder de quoi le VOIR.

Meme moteur, meme geometrie train-only que la passe (pseudo_fold, univers_mesurable,
R = 60) : ce que le poste montre est ce que la passe a mesure. Deux differences, et
deux seulement : les bases SONT gardees (data/visuel/ est fait pour ca), et la sortie
est une page HTML au lieu d'un tableau. L'ecran regarde, il ne touche pas :
lecture seule absolue hors data/visuel/, et la reserve ne s'affiche JAMAIS —
un humain qui la regarde puis dessine un signal la contamine autant qu'un script.
"""

LOOKBACK_AFFICHAGE_MINUTES = 1440   # 1 jour de contexte avant la fenetre de jeu

def frontiere_reserve(racine_klines) -> int: ...
    # dernier open_time_ms global (metadonnees parquet, comme test_integration_signaux) - 180*JOUR_MS

def rejouer_et_garder(racine_klines, fold_reel, nom_signal, nom_variante, grille, racine_visuel) -> dict: ...
    # 1. valider signal (NOMS_SIGNAUX) et variante (presente dans grille["variantes"]) ;
    #    pseudo = pseudo_fold(fold_reel) ; lever si pseudo.test_fin_ms > frontiere_reserve
    # 2. univers = univers_mesurable(...) ; fabrique = fabrique_du_fold(..., FENETRE_RECORD_PASSE_JOURS,
    #    horizons_ms=frozenset({variante.horizon_ms})) ; variante construite avec spread_bps=7.0
    # 3. bases = racine_visuel / f"fold{k}-{signal}-{variante}" ; lever si existe (nommer le chemin) ;
    #    campagne.executer(racine, [pseudo], [variante], fabrique, bases,
    #    univers_par_fold={pseudo.index: univers}, prefixe_run=f"poste-{signal}")
    # 4. croisement ResultatFold vs ledger (meme assertion que mesurer_couple) ; PAS de rmtree
    # 5. lire raw_rows tries par decision_id ; par paire tradee : slice minute des colonnes
    #    (charger + fenetre) de [test_debut - LOOKBACK_AFFICHAGE_MINUTES*60_000 ; test_fin) ;
    #    candles = [{"time": s, "open": .., "high": .., "low": .., "close": .., "volume": ..}]
    #    (time en SECONDES epoch — exigence lightweight-charts) ; trades champ a champ du ledger
    # 6. equity = [{"time": exit_ts_s, "value": pnl_cumule}] dans l'ordre decision_id ;
    #    agregats = {"n_trades", "pnl_net_total", "edge_moyen_pct"} lus du ledger/courbe_strategie
    # 7. identite = {"signal", "variante", "fold", "fenetre": (debut, fin), "hash_gel",
    #    "sha_git": sha_git_courant(), "arbre_propre": bool} — aucune horloge murale

def main() -> int: ...
    # CLI : --signal/--variante/--fold/--debut-ms/--fin-ms/--klines/--sortie (defaut data/visuel),
    # defauts : creux_de_marche, 12h-tp8-1c1, fold le plus recent de decouper sur la fenetre
    # reelle, grille = charger_grille() (hash verifies). Ecrit la page via rendu_poste.ecrire_page.
    # Codes : 0 page ecrite ; 2 garde (reserve, repertoire existant, signal/variante inconnus) ;
    # 3 panne. Imprime le chemin de la page et les agregats.
```

- [ ] **Step 3: `pytest tests/scripts/test_poste_visuel.py -q` vert, puis suite intégrale.**
- [ ] **Step 4: Commit** — `git add scripts/poste_visuel.py tests/scripts/test_poste_visuel.py && git commit -m "feat(scripts): le rejeu-garde du poste visuel — meme moteur, ledger conserve"`

---

### Task 2 : Le rendu — la page façon Binance

**Files:** Create `scripts/rendu_poste.py` ; Modify `scripts/poste_visuel.py` (câbler `ecrire_page`) ; Test (ajouts).

**Interfaces:**
- Produces: `rendre_page(donnees: dict) -> str` (HTML complet) ; `ecrire_page(donnees: dict, chemin: Path) -> None`. Zéro décision, zéro recalcul : `donnees` est le dict de la tâche 1, rendu tel quel.

- [ ] **Step 1: Tests (ajouts)**

```python
def test_la_page_porte_autant_de_marqueurs_que_de_trades(tmp_path):
    # rendre_page(d) ; extraire le bloc <script type="application/json" id="donnees">,
    # json.loads, compter les trades embarques == ledger (reutilise d de la tache 1)
    ...

def test_l_en_tete_reprend_les_agregats_du_ledger_sans_recalcul():
    # les agregats du JSON embarque sont ceux de d["agregats"], a l'identique (==)
    ...

def test_deux_rendus_du_meme_ledger_sont_sha_identiques():
    ...

def test_la_librairie_est_epinglee_et_le_repli_est_visible():
    # l'URL exacte lightweight-charts@4.2.0 figure une fois ; le HTML contient le bandeau
    # de repli ("librairie non chargee") derriere un onerror/typeof check
    ...
```

- [ ] **Step 2: Implémenter `rendu_poste.py`** — structure :

```python
"""Le rendu du poste : une page, zero decision, zero recalcul.

Toutes les donnees arrivent deja lues du ledger ; ce module les met en forme.
Un ecran qui invente est pire que pas d'ecran : le JSON embarque EST la source
unique du JS, et les tests comptent les marqueurs contre le ledger.
"""

URL_LIB = "https://cdn.jsdelivr.net/npm/lightweight-charts@4.2.0/dist/lightweight-charts.standalone.production.js"

def rendre_page(donnees: dict) -> str: ...
    # HTML autonome : <script src=URL_LIB onerror=...> ; bandeau de repli si
    # window.LightweightCharts absent ; <script type="application/json" id="donnees">
    # json.dumps(donnees, sort_keys=True) (determinisme) ; JS inline :
    #  - onglets par paire (ordre du dict = ordre de volume, conserve)
    #  - chart chandeliers + histogramme volume (createChart, addCandlestickSeries,
    #    addHistogramSeries) sur les candles de l'onglet
    #  - setMarkers : entree = arrowUp belowBar (texte "achat"), sortie = arrowDown
    #    aboveBar colore par signe du pnl, texte = "motif pnl%" (pnl% = pnl/notional*100,
    #    SEUL calcul cote page, d'affichage, depuis deux champs du ledger)
    #  - panneau equity : addLineSeries sur donnees["equity"]
    #  - en-tete : identite + agregats, valeurs brutes (pas d'arrondi a l'ecriture ;
    #    le formatage d'AFFICHAGE JS a 4 decimales est permis, le JSON reste brut)
    # AUCUNE date generee cote Python ; page en francais, theme sombre sobre.

def ecrire_page(donnees: dict, chemin: Path) -> None: ...
    # refuse d'ecraser un chemin existant (meme doctrine que la passe) ; ecrit en UTF-8
```

- [ ] **Step 3: Suite intégrale verte + ruff + check_limits (les deux).**
- [ ] **Step 4: Commit** — `git commit -m "feat(scripts): la page du poste — chandeliers TradingView, marqueurs du ledger seul"` (chemins explicites).

---

### Task 3 : Intégrité sur données réelles + livraison

- [ ] **Step 1: Test d'intégration réel** (ajout, skip propre si `data/klines` absent) : `rejouer_et_garder` + `ecrire_page` sur le couple par défaut, fold le plus récent, en `tmp_path` — page produite, marqueurs == ledger, aucun fichier modifié hors tmp (grille/registre/signaux_candidats au hash près, avant/après).
- [ ] **Step 2: La livraison réelle** : `python scripts/poste_visuel.py` (défauts, sortie `data/visuel/`). Rapporter : le chemin de la page, les agrégats imprimés, et `ls data/visuel/`. **Ne pas ouvrir de navigateur, ne rien committer de `data/`.**
- [ ] **Step 3: Commit du test** — `git add tests/scripts/test_poste_visuel.py && git commit -m "test(scripts): integrite du poste sur donnees reelles"`

## Critère de fin de lot

- [ ] `pytest -q` vert ; ruff vert ; `check_limits.py tbot` ET `scripts` à 0.
- [ ] `data/visuel/poste_creux_de_marche_12h-tp8-1c1_fold14.html` (ou fold le plus récent) existe, générée depuis un ledger gardé, agrégats rapportés.
- [ ] Marqueurs == trades (testé), en-tête == ledger (testé), réserve refusée (testé), sha-déterminisme (testé), écrasement refusé (testé).
- [ ] Grille, registre, klines, artefacts de passe intacts au hash près (testé sur le chemin réel).
