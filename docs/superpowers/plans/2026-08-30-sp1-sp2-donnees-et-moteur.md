# T-Bot SP1+SP2 — Couche de données et moteur comptable — Plan d'implémentation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Construire l'instrument de mesure de T-Bot — une couche de données qui refuse les séries trouées et un moteur comptable dont l'invariant est vérifié en continu — avant qu'une seule ligne de stratégie soit écrite.

**Architecture:** Trois paquets sans cycle. `tbot.core` définit les types, le coût, la comptabilité et le sizing en fonctions pures. `tbot.data` télécharge les klines Binance, les stocke en Parquet et les découpe en segments continus. `tbot.engine` rejoue un segment en interdisant structurellement l'accès aux données futures. Chaque paquet est testé isolément. Graphe de dépendances strictement acyclique : `core` ne dépend de rien, `data` ne dépend que de `core`, `engine` dépend de `core` et de `data.integrity` (pour le type `Segment`, qui est le contrat d'entrée du rejeu).

**Tech Stack:** Python 3.13 (homebrew), pandas, numpy, pyarrow, requests, certifi, pytest, ruff. Stockage Parquet pour le marché, SQLite pour le ledger.

**Spec:** `docs/specs/2026-08-30-tbot-laboratoire-design.md`

## Global Constraints

Ces contraintes viennent de la spec et s'appliquent à **toutes** les tâches sans être répétées.

- **Interpréteur : Python 3.13 depuis `/opt/homebrew/bin/python3.13`.** Ne jamais utiliser `python3` du système (3.14.4) : son magasin OpenSSL est vide (`cafile = None`), c'est la cause racine exacte du bug SSL du legacy, vérifiée sur cette machine le 2026-08-30.
- **TLS : `ssl.create_default_context(cafile=certifi.where())` explicitement.** Aucun interrupteur de désactivation de vérification TLS n'est autorisé nulle part dans le code. Pas de `verify=False`, pas de variable d'environnement de contournement.
- **Zéro `except: pass`.** Tout `except` relance, journalise avec un compteur nommé, ou bascule un état de dégradation explicite. Vérifié par `tools/check_limits.py` en CI (Tâche 7).
- **Aucun fichier > 400 lignes. Aucune fonction > 60 lignes.** Vérifié par `tools/check_limits.py`.
- **Graphe de dépendances acyclique** entre modules `tbot.*`. Vérifié par `tools/check_limits.py`.
- **Une donnée absente n'est pas additionnable.** Interdiction absolue de `or 0.0`, `or {}`, `_finite(x, 0.0)` ou de toute substitution d'une valeur plausible à une donnée manquante.
- **Fail-closed sans interrupteur configurable.** Donnée absente → taille 0, jamais une valeur de repli.
- **Un seul endroit calcule un coût** : `tbot.core.costs.round_trip_cost`. Un seul endroit calcule un PnL : `tbot.core.ledger.pnl_net`. Un seul endroit calcule une taille : `tbot.core.sizing.position_size`.
- **Jamais d'arrondi à l'écriture.** Stocker en float complet ; arrondir seulement à l'affichage.
- **Frais de référence : 10 bps par côté** (0,10 %, maker = taker chez Binance spot VIP0). Plancher de coût aller-retour retenu : **0,27 %**.
- **TDD strict.** Chaque tâche écrit le test d'abord, le voit échouer, puis implémente. Commit à la fin de chaque tâche.

**Commandes de référence**

```bash
cd /Users/khalled/Desktop/T-Bot
source .venv/bin/activate     # après la Tâche 1
pytest -q                     # toute la suite
ruff check tbot tests tools   # lint
python tools/check_limits.py  # contraintes structurelles
```

---

## File Structure

| Fichier | Responsabilité |
|---|---|
| `pyproject.toml` | Dépendances, config pytest et ruff |
| `tbot/core/types.py` | `Reading`, `MissingData`, `Candle`, `Segment` — les types qui rendent l'absence non-additionnable |
| `tbot/core/costs.py` | `round_trip_cost()` — le seul calcul de coût du système |
| `tbot/core/ledger.py` | `pnl_net()` + classe `Ledger` (SQLite) + `reconcile()` |
| `tbot/core/sizing.py` | `position_size()` — fonction pure, plafond portefeuille |
| `tbot/data/binance_client.py` | HTTP vers Binance, TLS certifi, rate-limit |
| `tbot/data/klines.py` | Parsing des klines, stockage Parquet |
| `tbot/data/integrity.py` | `segment()`, `DataQualityReport` |
| `tbot/engine/clock.py` | `BoundedView` — le look-ahead impossible par construction |
| `tbot/engine/replay.py` | `replay()` — rejeu par segment, état réinitialisé, fermeture forcée |
| `tbot/engine/journal.py` | Journal de décisions : entrées **et** rejets |
| `tools/check_limits.py` | Contraintes structurelles vérifiées en CI |
| `tests/fixtures/klines_btcusdt_1m.json` | Payload Binance authentique capturé |

---

## Task 1 : Squelette du projet et environnement

**Files:**
- Create: `pyproject.toml`, `tbot/__init__.py`, `tbot/core/__init__.py`, `tbot/data/__init__.py`, `tbot/engine/__init__.py`, `tests/__init__.py`, `tests/test_smoke.py`

**Interfaces:**
- Consumes: rien
- Produces: un environnement virtuel `.venv` avec pytest fonctionnel ; le paquet `tbot` importable

- [ ] **Step 1: Créer l'environnement virtuel avec le bon interpréteur**

```bash
cd /Users/khalled/Desktop/T-Bot
/opt/homebrew/bin/python3.13 -m venv .venv
source .venv/bin/activate
python -c "import ssl, os; p=ssl.get_default_verify_paths(); print('cafile', p.cafile, 'existe', bool(p.cafile and os.path.exists(p.cafile)))"
```

Attendu : `cafile /opt/homebrew/etc/openssl@3/cert.pem existe True`.
Si `cafile None`, l'interpréteur est le mauvais — recommencer avec le chemin homebrew explicite.

- [ ] **Step 2: Installer les dépendances**

```bash
pip install --quiet --upgrade pip
pip install --quiet pandas numpy pyarrow requests certifi pytest ruff
pip freeze | sort > requirements-lock.txt
```

- [ ] **Step 3: Écrire `pyproject.toml`**

```toml
[project]
name = "tbot"
version = "0.1.0"
requires-python = ">=3.13"
dependencies = [
    "pandas>=2.2",
    "numpy>=1.26",
    "pyarrow>=16.0",
    "requests>=2.32",
    "certifi>=2025.1",
]

[project.optional-dependencies]
dev = ["pytest>=8.0", "ruff>=0.6"]

[tool.pytest.ini_options]
testpaths = ["tests"]
addopts = "-q --strict-markers"

[tool.ruff]
line-length = 100
target-version = "py313"

[tool.ruff.lint]
select = ["E", "F", "W", "I", "B", "UP", "SIM"]
```

- [ ] **Step 4: Créer les paquets vides**

```bash
mkdir -p tbot/core tbot/data tbot/engine tools tests/fixtures tests/core tests/data tests/engine
for d in tbot tbot/core tbot/data tbot/engine tests tests/core tests/data tests/engine; do touch "$d/__init__.py"; done
```

- [ ] **Step 5: Écrire le test de fumée**

Fichier `tests/test_smoke.py` :

```python
import sys


def test_python_version_est_313_ou_plus():
    assert sys.version_info >= (3, 13), f"interpreteur trop ancien: {sys.version}"


def test_magasin_de_certificats_non_vide():
    import os
    import ssl

    paths = ssl.get_default_verify_paths()
    cafile_ok = bool(paths.cafile) and os.path.exists(paths.cafile)
    capath_ok = bool(paths.capath) and os.path.isdir(paths.capath) and bool(os.listdir(paths.capath))
    assert cafile_ok or capath_ok, (
        "magasin de certificats vide — c'est la cause racine du bug SSL du legacy. "
        "Utiliser /opt/homebrew/bin/python3.13, pas python3 (3.14 framework)."
    )


def test_paquet_tbot_importable():
    import tbot

    assert tbot is not None
```

- [ ] **Step 6: Lancer les tests**

Run: `pytest -q`
Attendu : `3 passed`

- [ ] **Step 7: Commit**

```bash
git add pyproject.toml requirements-lock.txt tbot tests tools
git commit -m "chore: squelette du projet, venv python3.13, magasin de certificats verifie"
```

---

## Task 2 : `Reading` — rendre l'absence non-additionnable

**Files:**
- Create: `tbot/core/types.py`
- Test: `tests/core/test_types.py`

**Interfaces:**
- Consumes: rien
- Produces: `MissingData(Exception)` ; `Reading(value: float | None, source: str, age_ms: float | None = None)` avec `.require() -> float` et `.is_present -> bool` ; `Candle(open_time_ms: int, open: float, high: float, low: float, close: float, volume: float)`

- [ ] **Step 1: Écrire les tests qui échouent**

Fichier `tests/core/test_types.py` :

```python
import pytest

from tbot.core.types import Candle, MissingData, Reading


def test_reading_presente_rend_sa_valeur():
    r = Reading(value=0.42, source="bookTicker")
    assert r.is_present is True
    assert r.require() == 0.42


def test_reading_absente_leve_missing_data():
    r = Reading(value=None, source="depth")
    assert r.is_present is False
    with pytest.raises(MissingData) as exc:
        r.require()
    assert "depth" in str(exc.value)


def test_reading_absente_interdit_float():
    r = Reading(value=None, source="depth")
    with pytest.raises(MissingData):
        float(r)


def test_reading_ne_supporte_aucune_arithmetique():
    """Le bug du legacy: depth_pressure absent traite comme 0.5 et additionne."""
    r = Reading(value=None, source="depth")
    with pytest.raises(TypeError):
        _ = r + 1
    with pytest.raises(TypeError):
        _ = r * 2


def test_reading_presente_ne_supporte_pas_non_plus_l_arithmetique_implicite():
    """Meme presente, une Reading force un .require() explicite."""
    r = Reading(value=0.5, source="depth")
    with pytest.raises(TypeError):
        _ = r + 1


def test_candle_est_immuable():
    c = Candle(open_time_ms=1, open=1.0, high=2.0, low=0.5, close=1.5, volume=10.0)
    with pytest.raises(Exception):
        c.close = 99.0


def test_candle_refuse_un_high_inferieur_au_low():
    with pytest.raises(ValueError):
        Candle(open_time_ms=1, open=1.0, high=0.4, low=0.5, close=1.5, volume=10.0)
```

- [ ] **Step 2: Vérifier que les tests échouent**

Run: `pytest tests/core/test_types.py -q`
Attendu : `ModuleNotFoundError: No module named 'tbot.core.types'`

- [ ] **Step 3: Implémenter**

Fichier `tbot/core/types.py` :

```python
"""Types fondamentaux de T-Bot.

Principe P1 de la spec : une donnee absente n'est pas additionnable.
Le legacy substituait 0.0, 0.5 ou une exclusion selon le module — trois
conventions incompatibles pour la meme donnee manquante.
"""

from dataclasses import dataclass


class MissingData(Exception):
    """Levee quand du code tente de lire une valeur absente."""


@dataclass(frozen=True)
class Reading:
    """Une mesure qui peut etre absente, et qui refuse de se faire oublier.

    Aucune methode arithmetique n'est definie : toute tentative d'additionner
    ou multiplier une Reading leve TypeError. Pour obtenir le nombre, il faut
    appeler .require() explicitement, ce qui leve MissingData si la valeur
    manque.
    """

    value: float | None
    source: str
    age_ms: float | None = None

    @property
    def is_present(self) -> bool:
        return self.value is not None

    def require(self) -> float:
        if self.value is None:
            raise MissingData(
                f"lecture absente (source={self.source!r}) — "
                "fail-closed : aucune valeur de repli n'est autorisee"
            )
        return self.value

    def __float__(self) -> float:
        return self.require()


@dataclass(frozen=True)
class Candle:
    """Une bougie OHLCV. Immuable, validee a la construction."""

    open_time_ms: int
    open: float
    high: float
    low: float
    close: float
    volume: float

    def __post_init__(self) -> None:
        if self.high < self.low:
            raise ValueError(
                f"bougie incoherente a {self.open_time_ms}: high={self.high} < low={self.low}"
            )
        if self.volume < 0:
            raise ValueError(f"volume negatif a {self.open_time_ms}: {self.volume}")
```

- [ ] **Step 4: Vérifier que les tests passent**

Run: `pytest tests/core/test_types.py -q`
Attendu : `7 passed`

- [ ] **Step 5: Commit**

```bash
git add tbot/core/types.py tests/core/test_types.py
git commit -m "feat(core): Reading rend une donnee absente non-additionnable (P1)"
```

---

## Task 3 : `round_trip_cost` — le seul calcul de coût du système

**Files:**
- Create: `tbot/core/costs.py`
- Test: `tests/core/test_costs.py`

**Interfaces:**
- Consumes: rien
- Produces: `round_trip_cost(notional: float, spread_bps: float, fee_bps: float = 10.0) -> float` ; constante `FEE_BPS_DEFAUT = 10.0` ; constante `PLANCHER_COUT_PCT = 0.27`

- [ ] **Step 1: Écrire les tests qui échouent**

Fichier `tests/core/test_costs.py` :

```python
import pytest

from tbot.core.costs import FEE_BPS_DEFAUT, PLANCHER_COUT_PCT, round_trip_cost


def test_frais_seuls_sur_les_deux_cotes():
    """1000 USDT a 10 bps/cote = 2.00 USDT aller-retour."""
    assert round_trip_cost(1000.0, spread_bps=0.0, fee_bps=10.0) == pytest.approx(2.0)


def test_spread_compte_une_fois_en_aller_retour():
    """On achete a l'ask et on vend au bid : le spread complet est paye une fois."""
    assert round_trip_cost(1000.0, spread_bps=5.0, fee_bps=0.0) == pytest.approx(0.5)


def test_cout_total_reproduit_le_plancher_mesure():
    """Le plancher de la spec : 0.20% de frais + 0.0504% de spread median."""
    cout = round_trip_cost(1000.0, spread_bps=5.04, fee_bps=10.0)
    assert cout / 1000.0 * 100 == pytest.approx(0.2504, abs=1e-4)


def test_le_plancher_de_reference_est_bien_declare():
    assert PLANCHER_COUT_PCT == 0.27
    assert FEE_BPS_DEFAUT == 10.0


def test_notional_nul_ou_negatif_est_refuse():
    with pytest.raises(ValueError):
        round_trip_cost(0.0, spread_bps=5.0)
    with pytest.raises(ValueError):
        round_trip_cost(-100.0, spread_bps=5.0)


def test_spread_negatif_est_refuse():
    with pytest.raises(ValueError):
        round_trip_cost(1000.0, spread_bps=-1.0)


def test_le_cout_est_lineaire_en_notional():
    assert round_trip_cost(2000.0, 5.0) == pytest.approx(2 * round_trip_cost(1000.0, 5.0))
```

- [ ] **Step 2: Vérifier que les tests échouent**

Run: `pytest tests/core/test_costs.py -q`
Attendu : `ModuleNotFoundError: No module named 'tbot.core.costs'`

- [ ] **Step 3: Implémenter**

Fichier `tbot/core/costs.py` :

```python
"""Le seul endroit du systeme qui calcule un cout d'execution.

Le legacy avait un forfait de slippage de 0.05%/cote enfoui dans config.yaml,
adosse a aucune mesure. Son resultat basculait de +11.20 a -7.35 USDT selon
l'hypothese retenue, invisiblement.
"""

FEE_BPS_DEFAUT = 10.0
"""Binance spot VIP0 : 0.10% par cote. Maker = taker, aucun gain maker."""

PLANCHER_COUT_PCT = 0.27
"""Plancher de cout aller-retour mesure : 0.20% de frais + 0.0504% de spread median."""


def round_trip_cost(notional: float, spread_bps: float, fee_bps: float = FEE_BPS_DEFAUT) -> float:
    """Cout total d'un aller-retour, en devise de compte.

    On achete a l'ask (mid + demi-spread) et on vend au bid (mid - demi-spread),
    donc le spread complet est paye exactement une fois sur l'aller-retour.
    Les frais, eux, sont payes sur les deux cotes.
    """
    if notional <= 0:
        raise ValueError(f"notional doit etre strictement positif, recu {notional}")
    if spread_bps < 0:
        raise ValueError(f"spread_bps ne peut pas etre negatif, recu {spread_bps}")
    if fee_bps < 0:
        raise ValueError(f"fee_bps ne peut pas etre negatif, recu {fee_bps}")

    cout_frais = 2.0 * notional * fee_bps / 10_000.0
    cout_spread = notional * spread_bps / 10_000.0
    return cout_frais + cout_spread
```

- [ ] **Step 4: Vérifier que les tests passent**

Run: `pytest tests/core/test_costs.py -q`
Attendu : `7 passed`

- [ ] **Step 5: Commit**

```bash
git add tbot/core/costs.py tests/core/test_costs.py
git commit -m "feat(core): round_trip_cost, seul calcul de cout du systeme"
```

---

## Task 4 : `pnl_net` — le test qui aurait attrapé le bug du legacy

**Files:**
- Create: `tbot/core/ledger.py`
- Test: `tests/core/test_pnl.py`

**Interfaces:**
- Consumes: `tbot.core.costs.round_trip_cost`, `FEE_BPS_DEFAUT`
- Produces: `pnl_net(entry_px: float, exit_px: float, qty: float, fee_bps: float = 10.0, spread_bps: float = 0.0) -> float`

- [ ] **Step 1: Écrire les tests qui échouent**

Fichier `tests/core/test_pnl.py` :

```python
import pytest

from tbot.core.costs import round_trip_cost
from tbot.core.ledger import pnl_net


def test_aller_retour_a_prix_constant_perd_exactement_le_cout():
    """LE test de non-regression du bug legacy.

    broker.py deduisait les frais cote vente uniquement : un aller-retour a prix
    constant y apparaissait a -0.10% au lieu de -0.20%. Sur 158 trades, l'ecart
    accumule valait 15.94 USDT, soit un PnL affiche 5.86x trop eleve.
    """
    qty, px = 10.0, 100.0
    attendu = -round_trip_cost(qty * px, spread_bps=0.0, fee_bps=10.0)
    assert pnl_net(px, px, qty, fee_bps=10.0, spread_bps=0.0) == pytest.approx(attendu, abs=1e-12)


def test_identite_exacte_avec_round_trip_cost_avec_spread():
    """L'identite tient aussi avec le spread : les termes croises s'annulent."""
    qty, px = 7.0, 250.0
    attendu = -round_trip_cost(qty * px, spread_bps=8.0, fee_bps=10.0)
    obtenu = pnl_net(px, px, qty, fee_bps=10.0, spread_bps=8.0)
    assert obtenu == pytest.approx(attendu, abs=1e-9)


def test_un_gain_doit_depasser_le_cout_pour_etre_positif():
    """Un mouvement de 0.12% (la mediane du legacy) est perdant net."""
    qty, px = 10.0, 100.0
    assert pnl_net(px, px * 1.0012, qty, fee_bps=10.0, spread_bps=5.0) < 0


def test_un_mouvement_de_2_pourcent_est_largement_gagnant():
    qty, px = 10.0, 100.0
    pnl = pnl_net(px, px * 1.02, qty, fee_bps=10.0, spread_bps=5.0)
    assert pnl > 0
    assert pnl == pytest.approx(0.02 * qty * px - round_trip_cost(qty * px, 5.0), rel=0.02)


def test_qty_nulle_ou_negative_est_refusee():
    with pytest.raises(ValueError):
        pnl_net(100.0, 101.0, 0.0)
    with pytest.raises(ValueError):
        pnl_net(100.0, 101.0, -1.0)


def test_prix_nul_ou_negatif_est_refuse():
    with pytest.raises(ValueError):
        pnl_net(0.0, 101.0, 1.0)
    with pytest.raises(ValueError):
        pnl_net(100.0, -1.0, 1.0)


def test_aucun_arrondi_a_la_sortie():
    """Le legacy ecrivait f'{pnl:.2f}', faisant disparaitre 23.6% de ses sorties a 0.00."""
    pnl = pnl_net(100.0, 100.0001, 0.05, fee_bps=0.0, spread_bps=0.0)
    assert pnl != 0.0
    assert abs(pnl) < 0.01
```

- [ ] **Step 2: Vérifier que les tests échouent**

Run: `pytest tests/core/test_pnl.py -q`
Attendu : `ImportError: cannot import name 'pnl_net'`

- [ ] **Step 3: Implémenter**

Fichier `tbot/core/ledger.py` :

```python
"""Comptabilite de T-Bot : une seule fonction de PnL, un seul ledger.

Le legacy avait quatre sommes de PnL divergentes (+19.22, +21.38, -11.59, +24.30)
et un bug de frais cote achat qui gonflait le resultat affiche d'un facteur 5.86.
"""

from tbot.core.costs import FEE_BPS_DEFAUT


def pnl_net(
    entry_px: float,
    exit_px: float,
    qty: float,
    fee_bps: float = FEE_BPS_DEFAUT,
    spread_bps: float = 0.0,
) -> float:
    """PnL net des DEUX cotes, en devise de compte. Aucun arrondi.

    On achete au-dessus du mid (ask) et on vend en dessous (bid), et les frais
    frappent l'achat comme la vente.
    """
    if qty <= 0:
        raise ValueError(f"qty doit etre strictement positive, recu {qty}")
    if entry_px <= 0 or exit_px <= 0:
        raise ValueError(f"prix doivent etre strictement positifs, recu {entry_px} / {exit_px}")
    if fee_bps < 0 or spread_bps < 0:
        raise ValueError(f"frais et spread ne peuvent pas etre negatifs: {fee_bps} / {spread_bps}")

    taux_frais = fee_bps / 10_000.0
    demi_spread = spread_bps / 20_000.0

    prix_achat = entry_px * (1.0 + demi_spread)
    prix_vente = exit_px * (1.0 - demi_spread)

    debourse = prix_achat * qty * (1.0 + taux_frais)
    encaisse = prix_vente * qty * (1.0 - taux_frais)
    return encaisse - debourse
```

- [ ] **Step 4: Vérifier que les tests passent**

Run: `pytest tests/core/test_pnl.py -q`
Attendu : `7 passed`

- [ ] **Step 5: Commit**

```bash
git add tbot/core/ledger.py tests/core/test_pnl.py
git commit -m "feat(core): pnl_net deduit les deux cotes, avec le test de non-regression du bug legacy"
```

---

## Task 5 : Le ledger SQLite et l'invariant comptable bloquant

**Files:**
- Modify: `tbot/core/ledger.py` (ajout après `pnl_net`)
- Test: `tests/core/test_ledger.py`

**Interfaces:**
- Consumes: `pnl_net`
- Produits: `ReconciliationError(Exception)` ; classe `Ledger(db_path: str | Path, run_id: str, capital_base: float, fee_bps: float)` avec les méthodes `record_entry(decision_id: str, pair: str, qty: float, entry_px: float, spread_bps: float, ts_ms: int) -> None`, `record_exit(decision_id: str, exit_px: float, spread_bps: float, ts_ms: int, reason: str) -> float`, `closed_pnl() -> float`, `cash() -> float`, `unrealized_pnl(marks: dict[str, float]) -> float`, `equity(marks: dict[str, float]) -> float`, `reconcile(marks: dict[str, float]) -> None`, `raw_rows() -> list[dict]` ; `MissingMark(Exception)`

- [ ] **Step 1: Écrire les tests qui échouent**

Fichier `tests/core/test_ledger.py` :

```python
import pytest

from tbot.core.ledger import Ledger, ReconciliationError


def make_ledger(tmp_path, capital=1000.0):
    return Ledger(
        db_path=tmp_path / "ledger.sqlite3",
        run_id="run-test-001",
        capital_base=capital,
        fee_bps=10.0,
    )


def test_un_aller_retour_a_prix_constant_reduit_l_equity_du_cout(tmp_path):
    led = make_ledger(tmp_path)
    led.record_entry("d1", "BTC/USDT", qty=1.0, entry_px=100.0, spread_bps=0.0, ts_ms=1000)
    pnl = led.record_exit("d1", exit_px=100.0, spread_bps=0.0, ts_ms=2000, reason="time_stop")
    assert pnl == pytest.approx(-0.2, abs=1e-9)
    assert led.equity(marks={}) == pytest.approx(1000.0 - 0.2, abs=1e-9)


def test_invariant_comptable_vert_apres_un_cycle_complet(tmp_path):
    led = make_ledger(tmp_path)
    led.record_entry("d1", "ETH/USDT", qty=2.0, entry_px=50.0, spread_bps=4.0, ts_ms=1)
    led.record_exit("d1", exit_px=52.0, spread_bps=4.0, ts_ms=2, reason="take_profit")
    led.reconcile(marks={})


def test_invariant_vert_avec_une_position_encore_ouverte(tmp_path):
    led = make_ledger(tmp_path)
    led.record_entry("d1", "SOL/USDT", qty=3.0, entry_px=20.0, spread_bps=0.0, ts_ms=1)
    led.reconcile(marks={"SOL/USDT": 21.0})


def test_invariant_rouge_si_le_ledger_est_corrompu(tmp_path):
    """Le test qui aurait attrape les 15.94 USDT de frais manquants en 5 secondes."""
    led = make_ledger(tmp_path)
    led.record_entry("d1", "BTC/USDT", qty=1.0, entry_px=100.0, spread_bps=0.0, ts_ms=1)
    led.record_exit("d1", exit_px=110.0, spread_bps=0.0, ts_ms=2, reason="take_profit")
    led._corrompre_pour_test(delta=5.0)
    with pytest.raises(ReconciliationError):
        led.reconcile(marks={})


def test_position_ouverte_sans_mark_leve_une_erreur(tmp_path):
    """Fail-closed : pas de prix, pas de valorisation inventee."""
    led = make_ledger(tmp_path)
    led.record_entry("d1", "PEPE/USDT", qty=10.0, entry_px=1.0, spread_bps=0.0, ts_ms=1)
    with pytest.raises(Exception):
        led.equity(marks={})


def test_chaque_ligne_porte_les_cinq_colonnes_de_tracabilite(tmp_path):
    led = make_ledger(tmp_path)
    led.record_entry("d1", "BTC/USDT", qty=1.0, entry_px=100.0, spread_bps=3.0, ts_ms=1)
    rows = led.raw_rows()
    assert len(rows) == 1
    r = rows[0]
    for col in ("run_id", "capital_base", "fee_bps", "spread_bps", "decision_id"):
        assert r[col] is not None, f"colonne de tracabilite manquante: {col}"
    assert r["run_id"] == "run-test-001"
    assert r["capital_base"] == 1000.0


def test_deux_sorties_sur_la_meme_decision_sont_refusees(tmp_path):
    led = make_ledger(tmp_path)
    led.record_entry("d1", "BTC/USDT", qty=1.0, entry_px=100.0, spread_bps=0.0, ts_ms=1)
    led.record_exit("d1", exit_px=101.0, spread_bps=0.0, ts_ms=2, reason="tp")
    with pytest.raises(ValueError):
        led.record_exit("d1", exit_px=102.0, spread_bps=0.0, ts_ms=3, reason="tp")


def test_sortie_sans_entree_est_refusee(tmp_path):
    led = make_ledger(tmp_path)
    with pytest.raises(KeyError):
        led.record_exit("inconnu", exit_px=100.0, spread_bps=0.0, ts_ms=1, reason="tp")
```

- [ ] **Step 2: Vérifier que les tests échouent**

Run: `pytest tests/core/test_ledger.py -q`
Attendu : `ImportError: cannot import name 'Ledger'`

- [ ] **Step 3: Implémenter — ajouter à la fin de `tbot/core/ledger.py`**

```python
import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS trades (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id        TEXT    NOT NULL,
    decision_id   TEXT    NOT NULL,
    pair          TEXT    NOT NULL,
    capital_base  REAL    NOT NULL,
    fee_bps       REAL    NOT NULL,
    spread_bps    REAL    NOT NULL,
    qty           REAL    NOT NULL,
    entry_px      REAL    NOT NULL,
    entry_ts_ms   INTEGER NOT NULL,
    exit_px       REAL,
    exit_ts_ms    INTEGER,
    exit_reason   TEXT,
    pnl           REAL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_run_decision ON trades(run_id, decision_id);
"""


class ReconciliationError(Exception):
    """L'invariant comptable est viole. Le moteur doit s'arreter."""


class Ledger:
    """Source de verite unique. Les vues derivees se calculent a la lecture."""

    TOLERANCE = 1e-9

    def __init__(self, db_path: str | Path, run_id: str, capital_base: float, fee_bps: float):
        self.run_id = run_id
        self.capital_base = capital_base
        self.fee_bps = fee_bps
        self.conn = sqlite3.connect(str(db_path))
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def record_entry(
        self, decision_id: str, pair: str, qty: float, entry_px: float,
        spread_bps: float, ts_ms: int,
    ) -> None:
        self.conn.execute(
            "INSERT INTO trades (run_id, decision_id, pair, capital_base, fee_bps, spread_bps,"
            " qty, entry_px, entry_ts_ms) VALUES (?,?,?,?,?,?,?,?,?)",
            (self.run_id, decision_id, pair, self.capital_base, self.fee_bps,
             spread_bps, qty, entry_px, ts_ms),
        )
        self.conn.commit()

    def record_exit(
        self, decision_id: str, exit_px: float, spread_bps: float, ts_ms: int, reason: str
    ) -> float:
        row = self.conn.execute(
            "SELECT * FROM trades WHERE run_id=? AND decision_id=?", (self.run_id, decision_id)
        ).fetchone()
        if row is None:
            raise KeyError(f"aucune entree pour decision_id={decision_id!r}")
        if row["exit_px"] is not None:
            raise ValueError(f"decision {decision_id!r} deja sortie a {row['exit_ts_ms']}")

        pnl = pnl_net(row["entry_px"], exit_px, row["qty"], self.fee_bps, spread_bps)
        self.conn.execute(
            "UPDATE trades SET exit_px=?, exit_ts_ms=?, exit_reason=?, pnl=?"
            " WHERE run_id=? AND decision_id=?",
            (exit_px, ts_ms, reason, pnl, self.run_id, decision_id),
        )
        self.conn.commit()
        return pnl

    def closed_pnl(self) -> float:
        row = self.conn.execute(
            "SELECT COALESCE(SUM(pnl), 0.0) AS s FROM trades"
            " WHERE run_id=? AND exit_px IS NOT NULL", (self.run_id,)
        ).fetchone()
        return float(row["s"])

    def unrealized_pnl(self, marks: dict[str, float]) -> float:
        """PnL latent des positions ouvertes. PAS un notionnel : voir Ruling C2."""
        total = 0.0
        for row in self.conn.execute(
            "SELECT pair, qty, entry_px, spread_bps FROM trades"
            " WHERE run_id=? AND exit_px IS NULL", (self.run_id,)
        ):
            pair = row["pair"]
            if pair not in marks:
                raise MissingMark(
                    f"aucun prix de marche pour la position ouverte {pair!r} — "
                    "fail-closed : la valorisation n'est jamais inventee"
                )
            total += pnl_net(
                row["entry_px"], marks[pair], row["qty"], self.fee_bps, row["spread_bps"]
            )
        return total

    def equity(self, marks: dict[str, float]) -> float:
        return self.capital_base + self.closed_pnl() + self.unrealized_pnl(marks)

    def reconcile(self, marks: dict[str, float]) -> None:
        """L'invariant de la spec §6.2. Violation => le moteur s'arrete."""
        gauche = self.closed_pnl() + self.unrealized_pnl(marks)
        droite = self.equity(marks) - self.capital_base
        ecart = abs(gauche - droite)
        if ecart > self.TOLERANCE:
            raise ReconciliationError(
                f"invariant comptable viole de {ecart:.12f} "
                f"(somme_pnl={gauche:.12f}, equity-capital={droite:.12f})"
            )

    def raw_rows(self) -> list[dict]:
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM trades WHERE run_id=?", (self.run_id,)
        )]

    def _corrompre_pour_test(self, delta: float) -> None:
        """Uniquement pour les tests : desynchronise le ledger de l'equity."""
        self.conn.execute(
            "UPDATE trades SET pnl = pnl + ? WHERE run_id=? AND exit_px IS NOT NULL",
            (delta, self.run_id),
        )
        self.conn.commit()
        self._ecart_injecte = delta


class MissingMark(Exception):
    """Une position ouverte n'a pas de prix de marche disponible."""
```

**Note d'implémentation importante :** avec ce code, `reconcile()` compare deux expressions algébriquement identiques et ne peut jamais échouer. C'est un faux invariant. Il faut que `equity()` soit calculée par un **chemin indépendant** — le cash réel — pour que la comparaison ait un sens. Corriger ainsi avant de lancer les tests :

```python
    def cash(self) -> float:
        """Chemin INDEPENDANT : le cash reellement debite et credite.

        C'est ce chemin qui, dans le legacy, etait juste (equity_snapshots
        reconciliait a 1e-9) alors que la colonne pnl mentait de 15.94 USDT.
        """
        cash = self.capital_base
        for row in self.conn.execute(
            "SELECT qty, entry_px, exit_px, spread_bps FROM trades WHERE run_id=?",
            (self.run_id,),
        ):
            taux = self.fee_bps / 10_000.0
            demi = row["spread_bps"] / 20_000.0
            cash -= row["entry_px"] * (1 + demi) * row["qty"] * (1 + taux)
            if row["exit_px"] is not None:
                cash += row["exit_px"] * (1 - demi) * row["qty"] * (1 - taux)
        return cash

    def reconcile(self, marks: dict[str, float]) -> None:
        gauche = self.closed_pnl() + self.unrealized_pnl(marks)
        droite = self.cash() + self._valeur_positions_ouvertes(marks) - self.capital_base
        ecart = abs(gauche - droite)
        if ecart > self.TOLERANCE:
            raise ReconciliationError(
                f"invariant comptable viole de {ecart:.12f} "
                f"(somme_pnl={gauche:.12f}, cash-derive={droite:.12f})"
            )

    def _valeur_positions_ouvertes(self, marks: dict[str, float]) -> float:
        total = 0.0
        for row in self.conn.execute(
            "SELECT pair, qty, spread_bps FROM trades WHERE run_id=? AND exit_px IS NULL",
            (self.run_id,),
        ):
            if row["pair"] not in marks:
                raise MissingMark(f"aucun prix de marche pour {row['pair']!r}")
            demi = row["spread_bps"] / 20_000.0
            taux = self.fee_bps / 10_000.0
            total += marks[row["pair"]] * (1 - demi) * row["qty"] * (1 - taux)
        return total
```

Et `equity()` devient `return self.cash() + self._valeur_positions_ouvertes(marks)`.

- [ ] **Step 4: Vérifier que les tests passent**

Run: `pytest tests/core/test_ledger.py -q`
Attendu : `8 passed`

Si `test_invariant_rouge_si_le_ledger_est_corrompu` échoue en passant silencieusement, c'est que `reconcile()` compare encore deux expressions identiques — relire la note d'implémentation ci-dessus.

- [ ] **Step 5: Vérifier la taille du fichier**

Run: `wc -l tbot/core/ledger.py`
Attendu : ≤ 400. Si dépassé, extraire le schéma SQL dans `tbot/core/schema.py`.

- [ ] **Step 6: Commit**

```bash
git add tbot/core/ledger.py tests/core/test_ledger.py
git commit -m "feat(core): ledger SQLite avec invariant comptable bloquant et 5 colonnes de tracabilite"
```

---

## Task 6 : `position_size` — plafond portefeuille, jamais de `max()`

**Files:**
- Create: `tbot/core/sizing.py`
- Test: `tests/core/test_sizing.py`

**Interfaces:**
- Consumes: rien
- Produces: `position_size(equity: float, entry_px: float, stop_px: float, open_notional: float, risk_pct: float = 0.02, max_position_pct: float = 0.25, max_portfolio_pct: float = 0.75, min_notional: float = 5.0) -> float`

- [ ] **Step 1: Écrire les tests qui échouent**

Fichier `tests/core/test_sizing.py` :

```python
import pytest

from tbot.core.sizing import position_size


def test_taille_derivee_du_risque_par_unite():
    """equity 1000, risque 2% = 20 USDT ; stop a 5% sous l'entree = 5 USDT/unite -> 4 unites."""
    qty = position_size(equity=1000.0, entry_px=100.0, stop_px=95.0, open_notional=0.0,
                        risk_pct=0.02, max_position_pct=1.0, max_portfolio_pct=1.0)
    assert qty == pytest.approx(4.0)


def test_le_plafond_par_position_borne_la_taille():
    qty = position_size(equity=1000.0, entry_px=100.0, stop_px=99.9, open_notional=0.0,
                        risk_pct=0.02, max_position_pct=0.25, max_portfolio_pct=1.0)
    assert qty * 100.0 == pytest.approx(250.0)


def test_le_plafond_portefeuille_borne_la_taille():
    """LE test de non-regression : le legacy a ouvert 3 positions = 99.99% d'exposition en 4s."""
    qty = position_size(equity=1000.0, entry_px=100.0, stop_px=99.9, open_notional=700.0,
                        risk_pct=0.50, max_position_pct=1.0, max_portfolio_pct=0.75)
    assert qty * 100.0 == pytest.approx(50.0)


def test_trois_entrees_consecutives_ne_depassent_jamais_le_plafond():
    equity, ouvert = 1000.0, 0.0
    for _ in range(3):
        qty = position_size(equity=equity, entry_px=100.0, stop_px=99.0, open_notional=ouvert,
                            risk_pct=0.50, max_position_pct=0.34, max_portfolio_pct=0.75)
        ouvert += qty * 100.0
    assert ouvert <= 750.0 + 1e-9, f"exposition {ouvert} depasse le plafond de 750"


def test_sous_le_min_notional_la_taille_est_zero():
    """Fail-closed : on refuse plutot que d'envoyer un ordre non executable."""
    qty = position_size(equity=100.0, entry_px=100.0, stop_px=99.0, open_notional=74.0,
                        risk_pct=0.02, max_portfolio_pct=0.75, min_notional=5.0)
    assert qty == 0.0


def test_portefeuille_deja_plein_donne_zero():
    qty = position_size(equity=1000.0, entry_px=100.0, stop_px=99.0, open_notional=750.0,
                        max_portfolio_pct=0.75)
    assert qty == 0.0


def test_stop_au_dessus_de_l_entree_est_refuse():
    with pytest.raises(ValueError):
        position_size(equity=1000.0, entry_px=100.0, stop_px=101.0, open_notional=0.0)


def test_equity_nulle_donne_zero():
    assert position_size(equity=0.0, entry_px=100.0, stop_px=99.0, open_notional=0.0) == 0.0


def test_la_fonction_est_pure():
    """Aucun size_multiplier externe, aucun etat : deux appels identiques donnent le meme resultat."""
    args = dict(equity=1000.0, entry_px=100.0, stop_px=98.0, open_notional=100.0)
    assert position_size(**args) == position_size(**args)
```

- [ ] **Step 2: Vérifier que les tests échouent**

Run: `pytest tests/core/test_sizing.py -q`
Attendu : `ModuleNotFoundError: No module named 'tbot.core.sizing'`

- [ ] **Step 3: Implémenter**

Fichier `tbot/core/sizing.py` :

```python
"""Le seul endroit du systeme qui calcule une taille de position.

Le legacy avait 27 modules definissant size_multiplier(), dont 18 chaines
multiplicativement sur qty, et un garde-fou ecrit `max(quote_to_deploy,
cash * sweep_pct)` — un plafond qui ecrasait VERS LE HAUT.
"""

MIN_NOTIONAL_BINANCE = 5.0
"""MIN_NOTIONAL spot Binance, en USDT."""


def position_size(
    equity: float,
    entry_px: float,
    stop_px: float,
    open_notional: float,
    risk_pct: float = 0.02,
    max_position_pct: float = 0.25,
    max_portfolio_pct: float = 0.75,
    min_notional: float = MIN_NOTIONAL_BINANCE,
) -> float:
    """Quantite a acheter. Fonction pure, sans etat, sans multiplicateur externe.

    Tous les plafonds sont des min(). Aucun max() n'est autorise ici : un
    garde-fou qui peut augmenter une taille n'est pas un garde-fou.
    """
    if entry_px <= 0:
        raise ValueError(f"entry_px doit etre strictement positif, recu {entry_px}")
    if stop_px >= entry_px:
        raise ValueError(f"stop_px ({stop_px}) doit etre sous entry_px ({entry_px}) pour un long")
    if equity <= 0:
        return 0.0

    risque_par_unite = entry_px - stop_px
    notional_par_risque = (equity * risk_pct / risque_par_unite) * entry_px

    plafond_position = equity * max_position_pct
    plafond_portefeuille = equity * max_portfolio_pct - open_notional

    notional = min(notional_par_risque, plafond_position, plafond_portefeuille)

    if notional < min_notional:
        return 0.0
    return notional / entry_px
```

- [ ] **Step 4: Vérifier que les tests passent**

Run: `pytest tests/core/test_sizing.py -q`
Attendu : `9 passed`

- [ ] **Step 5: Commit**

```bash
git add tbot/core/sizing.py tests/core/test_sizing.py
git commit -m "feat(core): position_size pure avec plafond portefeuille, uniquement des min()"
```

---

## Task 7 : Les contraintes structurelles vérifiées automatiquement

**Files:**
- Create: `tools/check_limits.py`
- Test: `tests/test_limits.py`

**Interfaces:**
- Consumes: rien (utilise `ast` et `pathlib` de la stdlib)
- Produces: `verifier(racine: Path) -> list[str]` renvoyant la liste des violations ; script exécutable qui sort en code 1 si violations

- [ ] **Step 1: Écrire les tests qui échouent**

Fichier `tests/test_limits.py` :

```python
from pathlib import Path

from tools.check_limits import verifier

RACINE = Path(__file__).resolve().parent.parent


def test_le_code_de_production_respecte_toutes_les_contraintes():
    violations = verifier(RACINE / "tbot")
    assert violations == [], "violations structurelles:\n" + "\n".join(violations)


def test_le_verificateur_detecte_un_except_pass(tmp_path):
    f = tmp_path / "mauvais.py"
    f.write_text("def f():\n    try:\n        pass\n    except Exception:\n        pass\n")
    violations = verifier(tmp_path)
    assert any("except: pass" in v for v in violations)


def test_le_verificateur_detecte_une_fonction_trop_longue(tmp_path):
    f = tmp_path / "long.py"
    corps = "\n".join(f"    x{i} = {i}" for i in range(70))
    f.write_text(f"def trop_long():\n{corps}\n")
    violations = verifier(tmp_path)
    assert any("fonction > 60 lignes" in v for v in violations)


def test_le_verificateur_detecte_un_fichier_trop_long(tmp_path):
    f = tmp_path / "gros.py"
    f.write_text("\n".join(f"x{i} = {i}" for i in range(420)))
    violations = verifier(tmp_path)
    assert any("fichier > 400 lignes" in v for v in violations)


def test_le_verificateur_detecte_une_substitution_de_valeur_absente(tmp_path):
    f = tmp_path / "sub.py"
    f.write_text("def f(d):\n    return d.get('x') or 0.0\n")
    violations = verifier(tmp_path)
    assert any("or 0.0" in v for v in violations)
```

- [ ] **Step 2: Vérifier que les tests échouent**

Run: `pytest tests/test_limits.py -q`
Attendu : `ModuleNotFoundError: No module named 'tools.check_limits'`

- [ ] **Step 3: Implémenter**

Fichier `tools/check_limits.py` :

```python
#!/usr/bin/env python3
"""Contraintes structurelles de T-Bot, verifiees automatiquement.

Chaque regle repond a un fait mesure du legacy :
  - 403 `except: pass` sur 967 handlers, 93.7% sans aucun log
  - classe Bot de 4234 lignes, _open_position de 749 lignes
  - 247 `or 0.0` substituant une valeur plausible a une donnee absente
"""

import ast
import re
import sys
from pathlib import Path

MAX_LIGNES_FICHIER = 400
MAX_LIGNES_FONCTION = 60
MOTIFS_SUBSTITUTION = [
    (re.compile(r"\bor\s+0\.0\b"), "or 0.0"),
    (re.compile(r"\bor\s+0\b(?!\.)"), "or 0"),
    (re.compile(r"_finite\([^,]+,\s*0\.0\)"), "_finite(x, 0.0)"),
]


def _except_pass(arbre: ast.AST, chemin: Path) -> list[str]:
    out = []
    for noeud in ast.walk(arbre):
        if isinstance(noeud, ast.ExceptHandler):
            corps_utile = [n for n in noeud.body if not isinstance(n, ast.Pass)]
            if not corps_utile:
                out.append(f"{chemin}:{noeud.lineno}: except: pass interdit")
    return out


def _fonctions_trop_longues(arbre: ast.AST, chemin: Path) -> list[str]:
    out = []
    for noeud in ast.walk(arbre):
        if isinstance(noeud, ast.FunctionDef | ast.AsyncFunctionDef):
            longueur = (noeud.end_lineno or noeud.lineno) - noeud.lineno + 1
            if longueur > MAX_LIGNES_FONCTION:
                out.append(
                    f"{chemin}:{noeud.lineno}: fonction > 60 lignes "
                    f"({noeud.name} fait {longueur})"
                )
    return out


def _substitutions(texte: str, chemin: Path) -> list[str]:
    out = []
    for numero, ligne in enumerate(texte.splitlines(), start=1):
        if ligne.lstrip().startswith("#"):
            continue
        for motif, nom in MOTIFS_SUBSTITUTION:
            if motif.search(ligne):
                out.append(f"{chemin}:{numero}: substitution interdite ({nom})")
    return out


def verifier(racine: Path) -> list[str]:
    violations: list[str] = []
    for chemin in sorted(Path(racine).rglob("*.py")):
        texte = chemin.read_text(encoding="utf-8")
        lignes = texte.count("\n") + 1
        if lignes > MAX_LIGNES_FICHIER:
            violations.append(f"{chemin}: fichier > 400 lignes ({lignes})")
        try:
            arbre = ast.parse(texte, filename=str(chemin))
        except SyntaxError as e:
            violations.append(f"{chemin}: syntaxe invalide ligne {e.lineno}")
            continue
        violations += _except_pass(arbre, chemin)
        violations += _fonctions_trop_longues(arbre, chemin)
        violations += _substitutions(texte, chemin)
    return violations


if __name__ == "__main__":
    racine = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("tbot")
    problemes = verifier(racine)
    for p in problemes:
        print(p)
    print(f"\n{len(problemes)} violation(s)")
    sys.exit(1 if problemes else 0)
```

- [ ] **Step 4: Créer `tools/__init__.py` et vérifier que les tests passent**

```bash
touch tools/__init__.py
pytest tests/test_limits.py -q
python tools/check_limits.py tbot
```
Attendu : `5 passed`, puis `0 violation(s)`.

- [ ] **Step 5: Commit**

```bash
git add tools/check_limits.py tools/__init__.py tests/test_limits.py
git commit -m "feat(tools): contraintes structurelles verifiees (except:pass, tailles, substitutions)"
```

---

## Task 8 : Client Binance — TLS explicite et fixture authentique

**Files:**
- Create: `tbot/data/binance_client.py`, `tests/fixtures/klines_btcusdt_1m.json`
- Test: `tests/data/test_binance_client.py`

**Interfaces:**
- Consumes: rien
- Produces: `BinanceClient(base_url: str = "https://api.binance.com")` avec `get_klines(symbol: str, interval: str, start_ms: int, limit: int = 1000) -> list[list]` et `get_exchange_symbols() -> list[str]` ; `ParseRejected(Exception)` ; compteur `client.rejets` (dict nom → int)

- [ ] **Step 1: Capturer un payload Binance authentique**

C'est la mesure qui aurait tué le bug du legacy en une seconde : son parseur de carnet lisait un champ `s` qu'aucun message du flux choisi ne contenait.

```bash
source .venv/bin/activate
python - <<'PY'
import json, ssl, urllib.request, certifi, pathlib
ctx = ssl.create_default_context(cafile=certifi.where())
url = "https://api.binance.com/api/v3/klines?symbol=BTCUSDT&interval=1m&limit=5"
with urllib.request.urlopen(url, context=ctx, timeout=15) as r:
    data = json.load(r)
p = pathlib.Path("tests/fixtures/klines_btcusdt_1m.json")
p.write_text(json.dumps(data, indent=2))
print("capture:", p, len(data), "bougies,", len(data[0]), "colonnes")
PY
```

Attendu : `5 bougies, 12 colonnes`.

- [ ] **Step 2: Écrire les tests qui échouent**

Fichier `tests/data/test_binance_client.py` :

```python
import json
from pathlib import Path

import pytest

from tbot.data.binance_client import BinanceClient, ParseRejected

FIXTURE = Path(__file__).resolve().parent.parent / "fixtures" / "klines_btcusdt_1m.json"


def test_la_fixture_authentique_existe_et_a_12_colonnes():
    """Sans payload reel capture, un parseur peut etre mort-ne pendant 41 jours."""
    data = json.loads(FIXTURE.read_text())
    assert len(data) >= 1
    assert len(data[0]) == 12, f"schema Binance change: {len(data[0])} colonnes au lieu de 12"


def test_le_client_parse_la_fixture_sans_rejet():
    client = BinanceClient()
    data = json.loads(FIXTURE.read_text())
    bougies = client.parse_klines(data)
    assert len(bougies) == len(data)
    assert client.rejets == {}, f"rejets inattendus: {client.rejets}"


def test_un_payload_vide_est_un_rejet_compte_pas_un_silence():
    """Le legacy jetait 100% de ses messages a un `return` silencieux."""
    client = BinanceClient()
    with pytest.raises(ParseRejected):
        client.parse_klines([])
    assert client.rejets.get("payload_vide") == 1


def test_une_bougie_au_mauvais_schema_est_rejetee_et_comptee():
    client = BinanceClient()
    with pytest.raises(ParseRejected):
        client.parse_klines([[1, "1.0", "2.0"]])
    assert client.rejets.get("colonnes_inattendues") == 1


def test_le_motif_de_rejet_est_nomme_dans_le_message():
    """Un rejet doit etre identifiable et greppable, jamais un silence anonyme."""
    client = BinanceClient()
    with pytest.raises(ParseRejected) as exc:
        client.parse_klines([[1, "1.0"], [2, "2.0"]])
    assert "colonnes_inattendues" in str(exc.value)
    assert client.rejets["colonnes_inattendues"] == 1


def test_le_contexte_ssl_utilise_certifi_et_verifie():
    import ssl

    client = BinanceClient()
    ctx = client.ssl_context
    assert ctx.verify_mode == ssl.CERT_REQUIRED
    assert ctx.check_hostname is True


def test_aucun_interrupteur_de_desactivation_tls_dans_le_code():
    src = Path("tbot/data/binance_client.py").read_text()
    for interdit in ("CERT_NONE", "check_hostname = False", "verify=False", "SSL_VERIFY"):
        assert interdit not in src, f"interrupteur TLS interdit trouve: {interdit}"
```

- [ ] **Step 3: Vérifier que les tests échouent**

Run: `pytest tests/data/test_binance_client.py -q`
Attendu : `ModuleNotFoundError: No module named 'tbot.data.binance_client'`

- [ ] **Step 4: Implémenter**

Fichier `tbot/data/binance_client.py` :

```python
"""Client HTTP Binance. TLS explicite, rejets comptes, jamais de silence.

Le legacy avait `orderbook_depth.py:192` lisant un champ `s` absent du flux
choisi : 100% des messages jetes a un `return` sans exception, donc
`connected = True` pendant 41 jours.
"""

import json
import ssl
import time
import urllib.request

import certifi

from tbot.core.types import Candle

COLONNES_KLINE = 12
"""Schema /api/v3/klines : open_time, o, h, l, c, volume, close_time,
quote_volume, n_trades, taker_buy_base, taker_buy_quote, ignore."""


class ParseRejected(Exception):
    """Un payload n'a pas pu etre parse. Jamais avale silencieusement."""


class BinanceClient:
    def __init__(self, base_url: str = "https://api.binance.com", pause_s: float = 0.12):
        self.base_url = base_url.rstrip("/")
        self.pause_s = pause_s
        self.ssl_context = ssl.create_default_context(cafile=certifi.where())
        self.rejets: dict[str, int] = {}

    def _rejeter(self, motif: str, message: str) -> None:
        self.rejets[motif] = self.rejets.get(motif, 0) + 1
        raise ParseRejected(f"[{motif}] {message}")

    def parse_klines(self, payload: list) -> list[Candle]:
        if not payload:
            self._rejeter("payload_vide", "toutes les lignes rejetees : payload vide")
        bougies: list[Candle] = []
        for ligne in payload:
            if not isinstance(ligne, list) or len(ligne) != COLONNES_KLINE:
                self._rejeter(
                    "colonnes_inattendues",
                    f"attendu {COLONNES_KLINE} colonnes, recu "
                    f"{len(ligne) if isinstance(ligne, list) else type(ligne).__name__}",
                )
            bougies.append(
                Candle(
                    open_time_ms=int(ligne[0]),
                    open=float(ligne[1]),
                    high=float(ligne[2]),
                    low=float(ligne[3]),
                    close=float(ligne[4]),
                    volume=float(ligne[5]),
                )
            )
        return bougies

    def _get(self, chemin: str, params: dict) -> list | dict:
        query = "&".join(f"{k}={v}" for k, v in params.items())
        url = f"{self.base_url}{chemin}?{query}"
        requete = urllib.request.Request(url, headers={"User-Agent": "tbot/0.1"})
        with urllib.request.urlopen(requete, context=self.ssl_context, timeout=20) as reponse:
            return json.load(reponse)

    def get_klines(
        self, symbol: str, interval: str, start_ms: int, limit: int = 1000
    ) -> list[Candle]:
        payload = self._get(
            "/api/v3/klines",
            {"symbol": symbol, "interval": interval, "startTime": start_ms, "limit": limit},
        )
        time.sleep(self.pause_s)
        return self.parse_klines(payload)

    def get_exchange_symbols(self, quote: str = "USDT") -> list[str]:
        info = self._get("/api/v3/exchangeInfo", {})
        return sorted(
            s["symbol"]
            for s in info["symbols"]
            if s["quoteAsset"] == quote and s["status"] == "TRADING"
        )
```

- [ ] **Step 5: Vérifier que les tests passent**

Run: `pytest tests/data/test_binance_client.py -q`
Attendu : `7 passed`

- [ ] **Step 6: Commit**

```bash
git add tbot/data/binance_client.py tests/data/test_binance_client.py tests/fixtures/klines_btcusdt_1m.json
git commit -m "feat(data): client Binance, TLS certifi explicite, rejets comptes, fixture authentique"
```

---

## Task 9 : Stockage Parquet des klines

**Files:**
- Create: `tbot/data/klines.py`
- Test: `tests/data/test_klines.py`

**Interfaces:**
- Consumes: `tbot.core.types.Candle`
- Produces: `KlineStore(racine: Path)` avec `ecrire(pair: str, bougies: list[Candle]) -> Path`, `lire(pair: str) -> list[Candle]`, `paires_disponibles() -> list[str]` ; `INTERVALLE_MS = 60_000`

- [ ] **Step 1: Écrire les tests qui échouent**

Fichier `tests/data/test_klines.py` :

```python
import pytest

from tbot.core.types import Candle
from tbot.data.klines import INTERVALLE_MS, KlineStore


def bougies(n: int, depart: int = 0) -> list[Candle]:
    return [
        Candle(
            open_time_ms=depart + i * INTERVALLE_MS,
            open=100.0 + i, high=101.0 + i, low=99.0 + i, close=100.5 + i, volume=10.0,
        )
        for i in range(n)
    ]


def test_ecrire_puis_lire_rend_les_memes_bougies(tmp_path):
    store = KlineStore(tmp_path)
    origine = bougies(50)
    store.ecrire("BTC/USDT", origine)
    relu = store.lire("BTC/USDT")
    assert len(relu) == 50
    assert relu[0] == origine[0]
    assert relu[-1] == origine[-1]


def test_les_bougies_sont_triees_par_temps_a_la_lecture(tmp_path):
    store = KlineStore(tmp_path)
    store.ecrire("BTC/USDT", list(reversed(bougies(20))))
    relu = store.lire("BTC/USDT")
    temps = [c.open_time_ms for c in relu]
    assert temps == sorted(temps)


def test_les_doublons_de_temps_sont_supprimes(tmp_path):
    store = KlineStore(tmp_path)
    store.ecrire("BTC/USDT", bougies(10) + bougies(10))
    assert len(store.lire("BTC/USDT")) == 10


def test_une_seconde_ecriture_fusionne_sans_perdre_la_premiere(tmp_path):
    store = KlineStore(tmp_path)
    store.ecrire("BTC/USDT", bougies(10, depart=0))
    store.ecrire("BTC/USDT", bougies(10, depart=10 * INTERVALLE_MS))
    assert len(store.lire("BTC/USDT")) == 20


def test_paire_absente_leve_une_erreur_explicite(tmp_path):
    store = KlineStore(tmp_path)
    with pytest.raises(FileNotFoundError):
        store.lire("INCONNU/USDT")


def test_paires_disponibles_liste_ce_qui_est_ecrit(tmp_path):
    store = KlineStore(tmp_path)
    store.ecrire("BTC/USDT", bougies(5))
    store.ecrire("ETH/USDT", bougies(5))
    assert store.paires_disponibles() == ["BTC/USDT", "ETH/USDT"]


def test_ecrire_une_liste_vide_est_refuse(tmp_path):
    store = KlineStore(tmp_path)
    with pytest.raises(ValueError):
        store.ecrire("BTC/USDT", [])
```

- [ ] **Step 2: Vérifier que les tests échouent**

Run: `pytest tests/data/test_klines.py -q`
Attendu : `ModuleNotFoundError: No module named 'tbot.data.klines'`

- [ ] **Step 3: Implémenter**

Fichier `tbot/data/klines.py` :

```python
"""Stockage Parquet des bougies. Un fichier par paire.

63 M de bougies (60 paires x 24 mois) tiennent en ~800 Mo en Parquet
compresse, contre 5 a 6 Go en SQLite, avec des lectures colonnaires
10 a 50x plus rapides.
"""

from pathlib import Path

import pandas as pd

from tbot.core.types import Candle

INTERVALLE_MS = 60_000
"""Bougies 1 minute."""

COLONNES = ["open_time_ms", "open", "high", "low", "close", "volume"]


class KlineStore:
    def __init__(self, racine: Path):
        self.racine = Path(racine)
        self.racine.mkdir(parents=True, exist_ok=True)

    def _chemin(self, pair: str) -> Path:
        return self.racine / f"{pair.replace('/', '_')}.parquet"

    def ecrire(self, pair: str, bougies: list[Candle]) -> Path:
        if not bougies:
            raise ValueError(f"refus d'ecrire une liste vide pour {pair!r}")
        nouveau = pd.DataFrame(
            [[c.open_time_ms, c.open, c.high, c.low, c.close, c.volume] for c in bougies],
            columns=COLONNES,
        )
        chemin = self._chemin(pair)
        if chemin.exists():
            nouveau = pd.concat([pd.read_parquet(chemin), nouveau], ignore_index=True)
        nouveau = (
            nouveau.drop_duplicates(subset="open_time_ms", keep="last")
            .sort_values("open_time_ms")
            .reset_index(drop=True)
        )
        nouveau.to_parquet(chemin, index=False, compression="zstd")
        return chemin

    def lire(self, pair: str) -> list[Candle]:
        chemin = self._chemin(pair)
        if not chemin.exists():
            raise FileNotFoundError(f"aucune donnee stockee pour {pair!r} ({chemin})")
        df = pd.read_parquet(chemin).sort_values("open_time_ms")
        return [
            Candle(
                open_time_ms=int(r.open_time_ms), open=float(r.open), high=float(r.high),
                low=float(r.low), close=float(r.close), volume=float(r.volume),
            )
            for r in df.itertuples(index=False)
        ]

    def paires_disponibles(self) -> list[str]:
        return sorted(p.stem.replace("_", "/") for p in self.racine.glob("*.parquet"))
```

- [ ] **Step 4: Vérifier que les tests passent**

Run: `pytest tests/data/test_klines.py -q`
Attendu : `7 passed`

- [ ] **Step 5: Commit**

```bash
git add tbot/data/klines.py tests/data/test_klines.py
git commit -m "feat(data): stockage Parquet des klines, deduplique et trie"
```

---

## Task 10 : Segmentation et rapport de qualité bloquant

**Files:**
- Create: `tbot/data/integrity.py`
- Test: `tests/data/test_integrity.py`

**Interfaces:**
- Consumes: `tbot.core.types.Candle`, `tbot.data.klines.INTERVALLE_MS`
- Produces: `Segment(pair: str, bougies: list[Candle])` avec `.duree_minutes -> float` ; `segmenter(pair: str, bougies: list[Candle], max_trou_intervalles: int = 2, min_longueur: int = 30) -> list[Segment]` ; `DataQualityReport` avec `.raise_if_unusable(min_heures: float, min_jours: int) -> None` ; `analyser(pair: str, bougies: list[Candle], segments: list[Segment]) -> DataQualityReport` ; `UnusableData(Exception)`

- [ ] **Step 1: Écrire les tests qui échouent**

Fichier `tests/data/test_integrity.py` :

```python
import pytest

from tbot.core.types import Candle
from tbot.data.integrity import (
    DataQualityReport,
    UnusableData,
    segmenter,
)
from tbot.data.klines import INTERVALLE_MS


def serie(n: int, depart: int = 0) -> list[Candle]:
    return [
        Candle(open_time_ms=depart + i * INTERVALLE_MS, open=1.0, high=1.0, low=1.0,
               close=1.0, volume=1.0)
        for i in range(n)
    ]


def test_une_serie_continue_donne_un_seul_segment():
    segs = segmenter("BTC/USDT", serie(100), min_longueur=30)
    assert len(segs) == 1
    assert len(segs[0].bougies) == 100


def test_un_trou_coupe_la_serie_en_deux_segments():
    """LE test central : une serie trouee n'est jamais reparee, elle est coupee."""
    gauche = serie(50, depart=0)
    droite = serie(50, depart=50 * INTERVALLE_MS + 10 * INTERVALLE_MS)
    segs = segmenter("BTC/USDT", gauche + droite, max_trou_intervalles=2, min_longueur=30)
    assert len(segs) == 2
    assert len(segs[0].bougies) == 50
    assert len(segs[1].bougies) == 50


def test_un_trou_d_une_bougie_ne_coupe_pas_avec_la_tolerance_par_defaut():
    s = serie(30) + serie(30, depart=31 * INTERVALLE_MS)
    segs = segmenter("BTC/USDT", s, max_trou_intervalles=2, min_longueur=10)
    assert len(segs) == 1


def test_les_segments_trop_courts_sont_ecartes():
    s = serie(50) + serie(5, depart=100 * INTERVALLE_MS)
    segs = segmenter("BTC/USDT", s, min_longueur=30)
    assert len(segs) == 1
    assert len(segs[0].bougies) == 50


def test_le_blackout_de_21_jours_du_legacy_ne_produit_aucun_segment_traversant():
    """Le legacy a detenu TUT 21.7 jours sans une observation de prix."""
    jour_ms = 24 * 60 * 60 * 1000
    s = serie(60, depart=0) + serie(60, depart=21 * jour_ms)
    segs = segmenter("TUT/USDT", s, min_longueur=30)
    assert len(segs) == 2
    for seg in segs:
        assert seg.duree_minutes < 120


def test_duree_minutes_est_correcte():
    segs = segmenter("BTC/USDT", serie(60), min_longueur=10)
    assert segs[0].duree_minutes == pytest.approx(59.0)


def test_le_rapport_refuse_un_dataset_trop_maigre():
    """Le dataset du legacy : 11 jours calendaires, plus long segment 5.06 h."""
    rapport = DataQualityReport(
        pair="BTC/USDT", n_bougies=100, n_segments=2, heures_continues=1.5,
        jours_distincts=1, n_doublons=0, plus_long_segment_minutes=45.0,
    )
    with pytest.raises(UnusableData) as exc:
        rapport.raise_if_unusable(min_heures=100.0, min_jours=30)
    assert "heures" in str(exc.value) or "jours" in str(exc.value)


def test_le_rapport_accepte_un_dataset_suffisant():
    rapport = DataQualityReport(
        pair="BTC/USDT", n_bougies=1_000_000, n_segments=40, heures_continues=16_000.0,
        jours_distincts=700, n_doublons=0, plus_long_segment_minutes=44_000.0,
    )
    rapport.raise_if_unusable(min_heures=100.0, min_jours=30)
```

- [ ] **Step 2: Vérifier que les tests échouent**

Run: `pytest tests/data/test_integrity.py -q`
Attendu : `ModuleNotFoundError: No module named 'tbot.data.integrity'`

- [ ] **Step 3: Implémenter**

Fichier `tbot/data/integrity.py` :

```python
"""Integrite des series : une serie trouee n'est jamais reparee, elle est coupee.

Le legacy avait 11 jours calendaires sur 42, avec des trous de 5, 5 et 21 jours,
et son plus long segment continu faisait 5.06 h. Ses labels traversaient les
blackouts, produisant des `label_120s` allant de -2192% a +2271%.
"""

from dataclasses import dataclass
from datetime import UTC, datetime

from tbot.core.types import Candle
from tbot.data.klines import INTERVALLE_MS


class UnusableData(Exception):
    """Le dataset ne permet pas de produire un chiffre de performance."""


@dataclass(frozen=True)
class Segment:
    """Plage continue de bougies, sans trou superieur a la tolerance."""

    pair: str
    bougies: list[Candle]

    @property
    def duree_minutes(self) -> float:
        if len(self.bougies) < 2:
            return 0.0
        span = self.bougies[-1].open_time_ms - self.bougies[0].open_time_ms
        return span / 60_000.0


def segmenter(
    pair: str,
    bougies: list[Candle],
    max_trou_intervalles: int = 2,
    min_longueur: int = 30,
) -> list[Segment]:
    """Decoupe une serie en segments continus. Aucune interpolation, jamais."""
    if not bougies:
        return []
    ordonnees = sorted(bougies, key=lambda c: c.open_time_ms)
    seuil_ms = (max_trou_intervalles + 1) * INTERVALLE_MS

    segments: list[Segment] = []
    courant: list[Candle] = [ordonnees[0]]
    for precedente, suivante in zip(ordonnees, ordonnees[1:], strict=False):
        if suivante.open_time_ms - precedente.open_time_ms > seuil_ms:
            if len(courant) >= min_longueur:
                segments.append(Segment(pair=pair, bougies=courant))
            courant = []
        courant.append(suivante)
    if len(courant) >= min_longueur:
        segments.append(Segment(pair=pair, bougies=courant))
    return segments


@dataclass(frozen=True)
class DataQualityReport:
    """Emis a chaque run. Hors plage => refus de produire un chiffre."""

    pair: str
    n_bougies: int
    n_segments: int
    heures_continues: float
    jours_distincts: int
    n_doublons: int
    plus_long_segment_minutes: float

    def raise_if_unusable(self, min_heures: float = 100.0, min_jours: int = 30) -> None:
        problemes = []
        if self.heures_continues < min_heures:
            problemes.append(
                f"{self.heures_continues:.1f} heures continues < {min_heures} requises"
            )
        if self.jours_distincts < min_jours:
            problemes.append(f"{self.jours_distincts} jours distincts < {min_jours} requis")
        if self.n_doublons > 0:
            problemes.append(f"{self.n_doublons} doublons de temps non deduplique")
        if problemes:
            raise UnusableData(
                f"{self.pair}: dataset inexploitable — " + " ; ".join(problemes)
            )


def analyser(pair: str, bougies: list[Candle], segments: list[Segment]) -> DataQualityReport:
    temps = [c.open_time_ms for c in bougies]
    jours = {
        datetime.fromtimestamp(t / 1000, tz=UTC).date() for t in temps
    }
    return DataQualityReport(
        pair=pair,
        n_bougies=len(bougies),
        n_segments=len(segments),
        heures_continues=sum(s.duree_minutes for s in segments) / 60.0,
        jours_distincts=len(jours),
        n_doublons=len(temps) - len(set(temps)),
        plus_long_segment_minutes=max((s.duree_minutes for s in segments), default=0.0),
    )
```

- [ ] **Step 4: Vérifier que les tests passent**

Run: `pytest tests/data/test_integrity.py -q`
Attendu : `8 passed`

- [ ] **Step 5: Commit**

```bash
git add tbot/data/integrity.py tests/data/test_integrity.py
git commit -m "feat(data): segmentation stricte et DataQualityReport bloquant"
```

---

## Task 11 : `BoundedView` — le look-ahead impossible par construction

**Files:**
- Create: `tbot/engine/clock.py`
- Test: `tests/engine/test_clock.py`

**Interfaces:**
- Consumes: `tbot.core.types.Candle`
- Produces: `LookaheadError(Exception)` ; `BoundedView(bougies: list[Candle], index: int)` avec `.now -> Candle`, `.passe(n: int) -> list[Candle]`, `.__len__()`, `.__getitem__(i: int)`

- [ ] **Step 1: Écrire les tests qui échouent**

Fichier `tests/engine/test_clock.py` :

```python
import pytest

from tbot.core.types import Candle
from tbot.engine.clock import BoundedView, LookaheadError


def serie(n: int) -> list[Candle]:
    return [
        Candle(open_time_ms=i * 60_000, open=float(i), high=float(i) + 1,
               low=float(i) - 1, close=float(i) + 0.5, volume=1.0)
        for i in range(n)
    ]


def test_now_rend_la_bougie_courante():
    vue = BoundedView(serie(100), index=42)
    assert vue.now.open_time_ms == 42 * 60_000


def test_le_passe_est_accessible():
    vue = BoundedView(serie(100), index=42)
    passe = vue.passe(5)
    assert len(passe) == 5
    assert passe[-1].open_time_ms == 42 * 60_000
    assert passe[0].open_time_ms == 38 * 60_000


def test_lire_le_futur_par_index_positif_leve_lookahead():
    """LE test central de la section 2 : le moteur ne DONNE pas le futur."""
    vue = BoundedView(serie(100), index=42)
    with pytest.raises(LookaheadError):
        _ = vue[43]


def test_la_longueur_vue_s_arrete_a_l_index_courant():
    vue = BoundedView(serie(100), index=42)
    assert len(vue) == 43


def test_index_negatif_lit_le_passe_normalement():
    vue = BoundedView(serie(100), index=42)
    assert vue[-1].open_time_ms == 42 * 60_000
    assert vue[-2].open_time_ms == 41 * 60_000


def test_index_negatif_hors_borne_leve_index_error():
    vue = BoundedView(serie(100), index=2)
    with pytest.raises(IndexError):
        _ = vue[-10]


def test_demander_plus_de_passe_que_disponible_rend_ce_qui_existe():
    vue = BoundedView(serie(100), index=3)
    assert len(vue.passe(50)) == 4


def test_la_vue_ne_peut_pas_etre_mutee():
    vue = BoundedView(serie(100), index=42)
    with pytest.raises(TypeError):
        vue[0] = None
```

- [ ] **Step 2: Vérifier que les tests échouent**

Run: `pytest tests/engine/test_clock.py -q`
Attendu : `ModuleNotFoundError: No module named 'tbot.engine.clock'`

- [ ] **Step 3: Implémenter**

Fichier `tbot/engine/clock.py` :

```python
"""Vue bornee sur l'historique : le look-ahead n'est pas interdit, il est impossible.

Le legacy faisait `random.shuffle(samples)` avant un split 80/20 sur des ticks
separes de secondes. Sur 235 modules, la discipline avait deja echoue.
"""

from tbot.core.types import Candle


class LookaheadError(Exception):
    """Une strategie a tente de lire une donnee posterieure a l'instant courant."""


class BoundedView:
    """Fenetre en lecture seule sur les bougies jusqu'a `index` inclus."""

    __slots__ = ("_bougies", "_index")

    def __init__(self, bougies: list[Candle], index: int):
        if not 0 <= index < len(bougies):
            raise IndexError(f"index {index} hors de la serie de {len(bougies)} bougies")
        self._bougies = bougies
        self._index = index

    @property
    def now(self) -> Candle:
        return self._bougies[self._index]

    def passe(self, n: int) -> list[Candle]:
        """Les n dernieres bougies, la courante incluse."""
        if n <= 0:
            raise ValueError(f"n doit etre strictement positif, recu {n}")
        debut = max(0, self._index - n + 1)
        return self._bougies[debut : self._index + 1]

    def __len__(self) -> int:
        return self._index + 1

    def __getitem__(self, i: int) -> Candle:
        if i > self._index:
            raise LookaheadError(
                f"lecture de l'index {i} alors que l'instant courant est {self._index} — "
                "le moteur ne donne pas acces aux donnees futures"
            )
        if i < 0:
            reel = self._index + 1 + i
            if reel < 0:
                raise IndexError(f"index {i} hors des {self._index + 1} bougies disponibles")
            return self._bougies[reel]
        return self._bougies[i]

    def __setitem__(self, i: int, valeur: object) -> None:
        raise TypeError("BoundedView est en lecture seule")
```

- [ ] **Step 4: Vérifier que les tests passent**

Run: `pytest tests/engine/test_clock.py -q`
Attendu : `8 passed`

- [ ] **Step 5: Commit**

```bash
git add tbot/engine/clock.py tests/engine/test_clock.py
git commit -m "feat(engine): BoundedView rend le look-ahead impossible par construction"
```

---

## Task 12 : Journal de décisions — entrées ET rejets

**Files:**
- Create: `tbot/engine/journal.py`
- Test: `tests/engine/test_journal.py`

**Interfaces:**
- Consumes: rien
- Produces: `Journal(db_path, run_id)` avec `enregistrer(decision_id: str, pair: str, ts_ms: int, action: str, raison: str, details: dict | None = None) -> None`, `taux_de_rejet() -> float`, `rows() -> list[dict]` ; constantes `ACTION_ENTREE = "entry"`, `ACTION_REJET = "reject"`

- [ ] **Step 1: Écrire les tests qui échouent**

Fichier `tests/engine/test_journal.py` :

```python
import pytest

from tbot.engine.journal import ACTION_ENTREE, ACTION_REJET, Journal


def test_une_entree_et_un_rejet_sont_tous_deux_enregistres(tmp_path):
    """Le legacy a journalise 158 decisions et 158 entrees : ZERO rejet.
    Sans contrefactuelle, la selectivite du filtre est immesurable."""
    j = Journal(tmp_path / "j.sqlite3", run_id="r1")
    j.enregistrer("d1", "BTC/USDT", 1000, ACTION_ENTREE, "momentum_ok")
    j.enregistrer("d2", "ETH/USDT", 1001, ACTION_REJET, "spread_trop_large")
    rows = j.rows()
    assert len(rows) == 2
    assert {r["action"] for r in rows} == {ACTION_ENTREE, ACTION_REJET}


def test_le_taux_de_rejet_est_calculable(tmp_path):
    j = Journal(tmp_path / "j.sqlite3", run_id="r1")
    j.enregistrer("d1", "BTC/USDT", 1, ACTION_ENTREE, "ok")
    for i in range(3):
        j.enregistrer(f"r{i}", "ETH/USDT", 2 + i, ACTION_REJET, "spread")
    assert j.taux_de_rejet() == pytest.approx(0.75)


def test_un_taux_de_rejet_de_100_pourcent_est_detectable(tmp_path):
    """Un filtre qui rejette tout est le symptome d'un capteur mort, pas de selectivite."""
    j = Journal(tmp_path / "j.sqlite3", run_id="r1")
    for i in range(10):
        j.enregistrer(f"r{i}", "BTC/USDT", i, ACTION_REJET, "donnee_absente")
    assert j.taux_de_rejet() == 1.0


def test_une_action_inconnue_est_refusee(tmp_path):
    j = Journal(tmp_path / "j.sqlite3", run_id="r1")
    with pytest.raises(ValueError):
        j.enregistrer("d1", "BTC/USDT", 1, "peut-etre", "hmm")


def test_une_raison_vide_est_refusee(tmp_path):
    """Un rejet sans raison ne vaut pas mieux qu'un silence."""
    j = Journal(tmp_path / "j.sqlite3", run_id="r1")
    with pytest.raises(ValueError):
        j.enregistrer("d1", "BTC/USDT", 1, ACTION_REJET, "")


def test_les_details_sont_stockes_en_json(tmp_path):
    j = Journal(tmp_path / "j.sqlite3", run_id="r1")
    j.enregistrer("d1", "BTC/USDT", 1, ACTION_REJET, "spread", {"spread_bps": 42.0})
    import json

    assert json.loads(j.rows()[0]["details"])["spread_bps"] == 42.0


def test_journal_vide_a_un_taux_de_rejet_nul(tmp_path):
    j = Journal(tmp_path / "j.sqlite3", run_id="r1")
    assert j.taux_de_rejet() == 0.0
```

- [ ] **Step 2: Vérifier que les tests échouent**

Run: `pytest tests/engine/test_journal.py -q`
Attendu : `ModuleNotFoundError: No module named 'tbot.engine.journal'`

- [ ] **Step 3: Implémenter**

Fichier `tbot/engine/journal.py` :

```python
"""Journal de decisions : chaque candidat evalue produit une ligne, entre ou rejete.

Le legacy n'a journalise que des entrees (158/158). Sans contrefactuelle,
la selectivite de son filtre etait definitivement immesurable — la synthese
de l'audit qualifie ce manque de "le plus actionnable et le moins contestable".
"""

import json
import sqlite3
from pathlib import Path

ACTION_ENTREE = "entry"
ACTION_REJET = "reject"
ACTIONS_VALIDES = frozenset({ACTION_ENTREE, ACTION_REJET})

SCHEMA = """
CREATE TABLE IF NOT EXISTS decisions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id      TEXT    NOT NULL,
    decision_id TEXT    NOT NULL,
    pair        TEXT    NOT NULL,
    ts_ms       INTEGER NOT NULL,
    action      TEXT    NOT NULL,
    raison      TEXT    NOT NULL,
    details     TEXT
);
CREATE INDEX IF NOT EXISTS idx_run_action ON decisions(run_id, action);
"""


class Journal:
    def __init__(self, db_path: str | Path, run_id: str):
        self.run_id = run_id
        self.conn = sqlite3.connect(str(db_path))
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def enregistrer(
        self, decision_id: str, pair: str, ts_ms: int, action: str,
        raison: str, details: dict | None = None,
    ) -> None:
        if action not in ACTIONS_VALIDES:
            raise ValueError(f"action inconnue {action!r}, attendu {sorted(ACTIONS_VALIDES)}")
        if not raison.strip():
            raise ValueError("une raison non vide est obligatoire, meme pour un rejet")
        self.conn.execute(
            "INSERT INTO decisions (run_id, decision_id, pair, ts_ms, action, raison, details)"
            " VALUES (?,?,?,?,?,?,?)",
            (self.run_id, decision_id, pair, ts_ms, action, raison,
             json.dumps(details) if details is not None else None),
        )
        self.conn.commit()

    def taux_de_rejet(self) -> float:
        row = self.conn.execute(
            "SELECT COUNT(*) AS total,"
            " SUM(CASE WHEN action=? THEN 1 ELSE 0 END) AS rejets"
            " FROM decisions WHERE run_id=?", (ACTION_REJET, self.run_id),
        ).fetchone()
        total = row["total"] if row["total"] is not None else 0
        if total == 0:
            return 0.0
        rejets = row["rejets"] if row["rejets"] is not None else 0
        return rejets / total

    def rows(self) -> list[dict]:
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM decisions WHERE run_id=? ORDER BY id", (self.run_id,)
        )]
```

- [ ] **Step 4: Vérifier que les tests passent**

Run: `pytest tests/engine/test_journal.py -q`
Attendu : `7 passed`

- [ ] **Step 5: Commit**

```bash
git add tbot/engine/journal.py tests/engine/test_journal.py
git commit -m "feat(engine): journal de decisions enregistrant entrees ET rejets"
```

---

## Task 13 : `replay` — rejeu par segment avec fermeture forcée

**Files:**
- Create: `tbot/engine/replay.py`
- Test: `tests/engine/test_replay.py`

**Interfaces:**
- Consumes: `BoundedView`, `Segment`, `Ledger`, `Journal`, `position_size`
- Produces: `Intent(pair: str, stop_px: float, raison: str)` ; `Strategy` (protocole avec `on_bar(vue: BoundedView) -> Intent | None` et `reset() -> None`) ; `replay(segment: Segment, strategie, ledger: Ledger, journal: Journal, spread_bps: float = 5.0, max_hold_bars: int = 720) -> int` renvoyant le nombre de trades fermés

- [ ] **Step 1: Écrire les tests qui échouent**

Fichier `tests/engine/test_replay.py` :

```python
import pytest

from tbot.core.ledger import Ledger
from tbot.core.types import Candle
from tbot.data.integrity import Segment
from tbot.engine.journal import ACTION_REJET, Journal
from tbot.engine.replay import Intent, replay


class StrategieJamais:
    def reset(self):
        self.resets = getattr(self, "resets", 0) + 1

    def on_bar(self, vue):
        return None


class StrategieUneFois:
    def __init__(self):
        self.arme = True

    def reset(self):
        self.arme = True

    def on_bar(self, vue):
        if self.arme and len(vue) >= 3:
            self.arme = False
            return Intent(pair="BTC/USDT", stop_px=vue.now.close * 0.98, raison="test_entree")
        return None


def segment(n: int, prix_depart: float = 100.0, pas: float = 0.0) -> Segment:
    bougies = [
        Candle(open_time_ms=i * 60_000, open=prix_depart + i * pas,
               high=prix_depart + i * pas + 0.5, low=prix_depart + i * pas - 0.5,
               close=prix_depart + i * pas, volume=1.0)
        for i in range(n)
    ]
    return Segment(pair="BTC/USDT", bougies=bougies)


def outils(tmp_path, capital=1000.0):
    led = Ledger(tmp_path / "l.sqlite3", run_id="r1", capital_base=capital, fee_bps=10.0)
    jrn = Journal(tmp_path / "j.sqlite3", run_id="r1")
    return led, jrn


def test_une_strategie_qui_n_entre_jamais_ne_ferme_aucun_trade(tmp_path):
    led, jrn = outils(tmp_path)
    assert replay(segment(100), StrategieJamais(), led, jrn) == 0
    assert led.closed_pnl() == 0.0


def test_la_strategie_est_reinitialisee_au_debut_du_segment(tmp_path):
    led, jrn = outils(tmp_path)
    strat = StrategieJamais()
    replay(segment(50), strat, led, jrn)
    assert strat.resets == 1


def test_une_position_ouverte_est_fermee_de_force_en_fin_de_segment(tmp_path):
    """Aucune position ne survit a la fin d'un segment : le legacy a garde TUT 21.7 jours."""
    led, jrn = outils(tmp_path)
    n = replay(segment(20), StrategieUneFois(), led, jrn)
    assert n == 1
    rows = led.raw_rows()
    assert rows[0]["exit_px"] is not None
    assert rows[0]["exit_reason"] == "fin_de_segment"


def test_l_invariant_comptable_est_vert_apres_le_replay(tmp_path):
    led, jrn = outils(tmp_path)
    replay(segment(30, pas=0.1), StrategieUneFois(), led, jrn)
    led.reconcile(marks={})


def test_un_capital_insuffisant_produit_un_rejet_journalise(tmp_path):
    """Fail-closed : taille 0 => rejet explicite, jamais un ordre fantome."""
    led, jrn = outils(tmp_path, capital=1.0)
    n = replay(segment(20), StrategieUneFois(), led, jrn)
    assert n == 0
    rejets = [r for r in jrn.rows() if r["action"] == ACTION_REJET]
    assert len(rejets) >= 1
    assert "notional" in rejets[0]["raison"] or "taille" in rejets[0]["raison"]


def test_le_time_stop_ferme_la_position(tmp_path):
    led, jrn = outils(tmp_path)
    replay(segment(100), StrategieUneFois(), led, jrn, max_hold_bars=5)
    assert led.raw_rows()[0]["exit_reason"] == "time_stop"


def test_la_strategie_ne_peut_pas_lire_le_futur(tmp_path):
    from tbot.engine.clock import LookaheadError

    class Tricheuse:
        def reset(self):
            pass

        def on_bar(self, vue):
            _ = vue[len(vue) + 5]
            return None

    led, jrn = outils(tmp_path)
    with pytest.raises(LookaheadError):
        replay(segment(20), Tricheuse(), led, jrn)
```

- [ ] **Step 2: Vérifier que les tests échouent**

Run: `pytest tests/engine/test_replay.py -q`
Attendu : `ModuleNotFoundError: No module named 'tbot.engine.replay'`

- [ ] **Step 3: Implémenter**

Fichier `tbot/engine/replay.py` :

```python
"""Rejeu event-driven d'un segment continu.

Etat reinitialise au debut de chaque segment, position fermee de force a la fin.
C'est ce qui empeche de fabriquer un trade traversant un blackout.
"""

from dataclasses import dataclass

from tbot.core.ledger import Ledger
from tbot.core.sizing import position_size
from tbot.data.integrity import Segment
from tbot.engine.clock import BoundedView
from tbot.engine.journal import ACTION_ENTREE, ACTION_REJET, Journal


@dataclass(frozen=True)
class Intent:
    """Intention d'entree emise par une strategie."""

    pair: str
    stop_px: float
    raison: str


def _ouvrir(ctx: dict, vue: BoundedView, intent: Intent) -> bool:
    """Tente d'ouvrir une position. Renvoie True si ouverte."""
    prix = vue.now.close
    qty = position_size(
        equity=ctx["ledger"].cash(),
        entry_px=prix,
        stop_px=intent.stop_px,
        open_notional=0.0,
    )
    decision_id = f"{intent.pair}-{vue.now.open_time_ms}"
    if qty <= 0.0:
        ctx["journal"].enregistrer(
            decision_id, intent.pair, vue.now.open_time_ms, ACTION_REJET,
            "taille nulle : notional sous le minimum ou plafond atteint",
            {"prix": prix, "stop": intent.stop_px},
        )
        return False
    ctx["ledger"].record_entry(
        decision_id, intent.pair, qty, prix, ctx["spread_bps"], vue.now.open_time_ms
    )
    ctx["journal"].enregistrer(
        decision_id, intent.pair, vue.now.open_time_ms, ACTION_ENTREE, intent.raison,
        {"qty": qty, "prix": prix},
    )
    ctx["ouverte"] = {"decision_id": decision_id, "barre_entree": len(vue) - 1}
    return True


def _fermer(ctx: dict, vue: BoundedView, raison: str) -> None:
    ctx["ledger"].record_exit(
        ctx["ouverte"]["decision_id"], vue.now.close, ctx["spread_bps"],
        vue.now.open_time_ms, raison,
    )
    ctx["ouverte"] = None
    ctx["fermes"] += 1


def replay(
    segment: Segment,
    strategie,
    ledger: Ledger,
    journal: Journal,
    spread_bps: float = 5.0,
    max_hold_bars: int = 720,
) -> int:
    """Rejoue un segment. Renvoie le nombre de trades fermes."""
    strategie.reset()
    ctx = {
        "ledger": ledger, "journal": journal, "spread_bps": spread_bps,
        "ouverte": None, "fermes": 0,
    }
    bougies = segment.bougies
    for i in range(len(bougies)):
        vue = BoundedView(bougies, i)
        if ctx["ouverte"] is not None:
            age = i - ctx["ouverte"]["barre_entree"]
            if age >= max_hold_bars:
                _fermer(ctx, vue, "time_stop")
                continue
        intent = strategie.on_bar(vue)
        if intent is not None and ctx["ouverte"] is None:
            _ouvrir(ctx, vue, intent)

    if ctx["ouverte"] is not None:
        _fermer(ctx, BoundedView(bougies, len(bougies) - 1), "fin_de_segment")
    return ctx["fermes"]
```

- [ ] **Step 4: Vérifier que les tests passent**

Run: `pytest tests/engine/test_replay.py -q`
Attendu : `7 passed`

- [ ] **Step 5: Lancer toute la suite et les contraintes**

```bash
pytest -q
ruff check tbot tests tools
python tools/check_limits.py tbot
```
Attendu : tous verts, `0 violation(s)`.

- [ ] **Step 6: Commit**

```bash
git add tbot/engine/replay.py tests/engine/test_replay.py
git commit -m "feat(engine): replay par segment, reset d'etat et fermeture forcee"
```

---

## Task 14 : Téléchargement réel de l'univers — le livrable de SP1

**Files:**
- Create: `tbot/data/universe.py`, `scripts/telecharger_univers.py`
- Test: `tests/data/test_universe.py`

**Interfaces:**
- Consumes: `BinanceClient`, `KlineStore`, `segmenter`, `analyser`
- Produces: `selectionner_univers(client: BinanceClient, taille: int = 60) -> list[str]` ; script exécutable produisant `data/klines/*.parquet` et `data/rapport_qualite.md`

- [ ] **Step 1: Écrire les tests qui échouent**

Fichier `tests/data/test_universe.py` :

```python
import pytest

from tbot.data.universe import selectionner_univers


class ClientFactice:
    def __init__(self, symboles):
        self._symboles = symboles

    def get_exchange_symbols(self, quote="USDT"):
        return self._symboles


def test_l_univers_est_borne_a_la_taille_demandee():
    client = ClientFactice([f"AAA{i}USDT" for i in range(200)])
    assert len(selectionner_univers(client, taille=60)) == 60


def test_les_paires_a_effet_de_levier_sont_exclues():
    """UP/DOWN/BULL/BEAR sont des tokens a levier, pas du spot comparable."""
    client = ClientFactice(["BTCUSDT", "BTCUPUSDT", "BTCDOWNUSDT", "ETHBULLUSDT", "ETHUSDT"])
    univers = selectionner_univers(client, taille=10)
    assert "BTCUSDT" in univers and "ETHUSDT" in univers
    for exclu in ("BTCUPUSDT", "BTCDOWNUSDT", "ETHBULLUSDT"):
        assert exclu not in univers


def test_les_stablecoins_sont_exclus():
    client = ClientFactice(["BTCUSDT", "USDCUSDT", "FDUSDUSDT", "TUSDUSDT", "ETHUSDT"])
    univers = selectionner_univers(client, taille=10)
    assert univers == ["BTCUSDT", "ETHUSDT"]


def test_btc_et_eth_sont_toujours_presents_comme_ancres():
    """BTC sert de benchmark obligatoire (spec §7.3)."""
    client = ClientFactice([f"AAA{i}USDT" for i in range(100)] + ["BTCUSDT", "ETHUSDT"])
    univers = selectionner_univers(client, taille=5)
    assert "BTCUSDT" in univers
    assert "ETHUSDT" in univers


def test_un_univers_vide_est_refuse():
    with pytest.raises(ValueError):
        selectionner_univers(ClientFactice([]), taille=10)
```

- [ ] **Step 2: Vérifier que les tests échouent**

Run: `pytest tests/data/test_universe.py -q`
Attendu : `ModuleNotFoundError: No module named 'tbot.data.universe'`

- [ ] **Step 3: Implémenter `tbot/data/universe.py`**

```python
"""Selection de l'univers de recherche.

Biais de survie assume et declare (spec §5.6) : l'univers est constitue de
paires actuellement cotees. Il est neutralise par construction du critere,
puisque le benchmark buy-and-hold est calcule sur le MEME univers.
"""

SUFFIXES_LEVIER = ("UPUSDT", "DOWNUSDT", "BULLUSDT", "BEARUSDT")
STABLES = frozenset({
    "USDCUSDT", "FDUSDUSDT", "TUSDUSDT", "BUSDUSDT", "DAIUSDT",
    "USDPUSDT", "EURUSDT", "AEURUSDT",
})
ANCRES = ("BTCUSDT", "ETHUSDT")


def selectionner_univers(client, taille: int = 60) -> list[str]:
    """Renvoie la liste des symboles retenus, ancres BTC/ETH incluses."""
    bruts = client.get_exchange_symbols(quote="USDT")
    if not bruts:
        raise ValueError("aucun symbole USDT renvoye par l'exchange")

    eligibles = [
        s for s in bruts
        if s not in STABLES and not s.endswith(SUFFIXES_LEVIER)
    ]
    retenus = [a for a in ANCRES if a in eligibles]
    for s in eligibles:
        if len(retenus) >= taille:
            break
        if s not in retenus:
            retenus.append(s)
    return retenus[:taille]
```

- [ ] **Step 4: Vérifier que les tests passent**

Run: `pytest tests/data/test_universe.py -q`
Attendu : `5 passed`

- [ ] **Step 5: Écrire le script de téléchargement**

Fichier `scripts/telecharger_univers.py` :

```python
#!/usr/bin/env python3
"""Telecharge 24 mois de bougies 1 minute et produit le rapport de qualite."""

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tbot.data.binance_client import BinanceClient  # noqa: E402
from tbot.data.integrity import analyser, segmenter  # noqa: E402
from tbot.data.klines import KlineStore  # noqa: E402
from tbot.data.universe import selectionner_univers  # noqa: E402

MOIS = 24
TAILLE_UNIVERS = 60
LOT_ECRITURE = 50_000
"""Nombre de bougies accumulees avant une ecriture Parquet.

`KlineStore.ecrire` relit et reecrit tout le fichier de la paire a chaque appel.
Appele une fois par page de 1000 bougies, le cout cumule serait quadratique :
~500 M de lignes reecrites par paire sur 24 mois. En vidant par lots de 50 000,
on tombe a ~20 reecritures par paire, pour ~10 Mo de tampon memoire.
"""
RACINE = Path(__file__).resolve().parent.parent / "data" / "klines"


def telecharger_paire(client: BinanceClient, store: KlineStore, symbole: str, debut_ms: int):
    pair = symbole[:-4] + "/USDT"
    curseur, total = debut_ms, 0
    tampon: list = []
    maintenant_ms = int(datetime.now(tz=UTC).timestamp() * 1000)
    while curseur < maintenant_ms:
        bougies = client.get_klines(symbole, "1m", curseur, limit=1000)
        if not bougies:
            break
        tampon.extend(bougies)
        total += len(bougies)
        curseur = bougies[-1].open_time_ms + 60_000
        if len(tampon) >= LOT_ECRITURE:
            store.ecrire(pair, tampon)
            tampon = []
        print(f"  {pair}: {total} bougies", end="\r", flush=True)
    if tampon:
        store.ecrire(pair, tampon)
    print(f"  {pair}: {total} bougies          ")
    return pair


def main() -> int:
    client = BinanceClient()
    store = KlineStore(RACINE)
    univers = selectionner_univers(client, taille=TAILLE_UNIVERS)
    debut_ms = int((datetime.now(tz=UTC) - timedelta(days=MOIS * 30)).timestamp() * 1000)
    print(f"Univers: {len(univers)} paires, {MOIS} mois d'historique\n")

    lignes = ["# Rapport de qualite des donnees\n", "| Paire | Bougies | Segments | Heures | Jours | Plus long segment (min) |", "|---|---|---|---|---|---|"]
    for symbole in univers:
        pair = telecharger_paire(client, store, symbole, debut_ms)
        bougies = store.lire(pair)
        segments = segmenter(pair, bougies)
        r = analyser(pair, bougies, segments)
        r.raise_if_unusable(min_heures=100.0, min_jours=30)
        lignes.append(
            f"| {r.pair} | {r.n_bougies} | {r.n_segments} | {r.heures_continues:.0f} "
            f"| {r.jours_distincts} | {r.plus_long_segment_minutes:.0f} |"
        )

    rapport = RACINE.parent / "rapport_qualite.md"
    rapport.write_text("\n".join(lignes) + "\n")
    print(f"\nRapport ecrit: {rapport}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 6: Lancer le téléchargement**

```bash
mkdir -p scripts && source .venv/bin/activate
python scripts/telecharger_univers.py
```

Attendu : ~60 paires téléchargées, `data/rapport_qualite.md` produit. Le téléchargement prend plusieurs heures (60 paires × ~1 M bougies × 1 000 par requête ≈ 60 000 requêtes à 0,12 s). Le lancer en tâche de fond.

**Pourquoi le tampon de 50 000 bougies est obligatoire** : `KlineStore.ecrire` relit et réécrit intégralement le fichier Parquet de la paire à chaque appel. Sans tampon, un appel par page de 1 000 bougies produirait ~1 000 réécritures par paire, dont la taille croît linéairement — soit ~500 M de lignes réécrites par paire et ~30 G sur l'univers. Le téléchargement serait infaisable. Avec le tampon, on retombe à ~20 réécritures par paire.

Si `raise_if_unusable` lève sur une paire, c'est le comportement **correct** : cette paire n'a pas assez d'historique et doit être exclue de l'univers, pas rafistolée.

- [ ] **Step 7: Vérifier le résultat**

```bash
head -20 data/rapport_qualite.md
du -sh data/klines
python - <<'PY'
from tbot.data.klines import KlineStore
from pathlib import Path
s = KlineStore(Path("data/klines"))
print(len(s.paires_disponibles()), "paires stockees")
PY
```

Attendu : ≥ 50 paires, ~800 Mo, chaque paire avec ≥ 100 heures continues et ≥ 30 jours distincts.

- [ ] **Step 8: Commit**

```bash
git add tbot/data/universe.py scripts/telecharger_univers.py tests/data/test_universe.py data/rapport_qualite.md
git commit -m "feat(data): selection d'univers et telechargement de 24 mois de klines"
```

---

## Critère de fin de lot

SP1+SP2 sont terminés quand **toutes** ces conditions sont vraies :

- [ ] `pytest -q` : 100 % vert, **95 tests** (3+7+7+7+8+9+5+7+7+8+8+7+7+5)
- [ ] `ruff check tbot tests tools` : aucune erreur
- [ ] `python tools/check_limits.py tbot` : `0 violation(s)`
- [ ] `data/rapport_qualite.md` existe et liste ≥ 50 paires, chacune avec ≥ 100 heures continues et ≥ 30 jours distincts
- [ ] L'invariant comptable est vert sur un replay complet
- [ ] Le journal contient des lignes `entry` **et** des lignes `reject`

**Ce que ce lot ne fait volontairement pas** : aucune stratégie, aucun backtest, aucun walk-forward, aucun benchmark. Ce sont SP3 et SP4, et ils ne commencent qu'une fois l'instrument de mesure vert.

### Exigences de la spec explicitement renvoyées à plus tard

| Exigence spec | Renvoyée à | Pourquoi |
|---|---|---|
| §5.5 grille de spread 0/5/10/15 bps | SP3 | Le mécanisme existe déjà : `replay(..., spread_bps=...)` est paramétré (Tâche 13). La grille n'a de sens qu'avec un backtest à comparer. |
| §6.4 test d'invariance (variance nulle sur 1 000 échantillons) | SP4 | Il porte sur des *features* de stratégie, qui n'existent pas dans ce lot. |
| P12 position sans flux de prix frais depuis 3 intervalles | SP5 | Concerne le live. En replay, l'absence de bougie est déjà traitée par la segmentation (Tâche 10), qui est strictement plus forte. |
| §7 harnais de validation complet | SP3 | Dépend de l'invariant comptable vert, livré ici. |
