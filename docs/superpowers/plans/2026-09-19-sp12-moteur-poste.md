# SP12 — Moteur du Poste de simulation (flux, exécution, sessions) — plan d'implémentation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Livrer la tranche 1 côté moteur : un compte manuel de simulation, exécuté sur des cotations reçues (publiques ou synthétiques), comptabilisé par le `Ledger` existant, journalisé, persistant, rejouable à l'identique, exposé par la façade `service` que le serveur de Codex consomme.

**Architecture:** Nouveau paquet `tbot/poste/` sans import depuis le moteur historique. Modules purs d'abord (`cotation`, `horloge`, `fills`), puis persistance (`journal_live`, `session`), puis flux à réseau injecté (`flux_synthetique`, `flux_cotations`, `flux_bougies`, plus `get_book_tickers` dans le client partagé), enfin le pilote du compte manuel, la façade et le rejeu.

**Tech Stack:** Python 3.13 (`.venv` uniquement), bibliothèque standard + numpy (déjà présent), sqlite3, `tbot.core.ledger`, `tbot.core.sizing`, `tbot.data.binance_client`. Aucune dépendance nouvelle.

**Spec:** `docs/specs/2026-09-19-sp12-flux-execution-sessions-design.md` (jumelle : `docs/specs/2026-09-19-sp12-poste-simulation-design.md`, Codex).

## Global Constraints

- Interpréteur : `.venv/bin/python` (3.13). Jamais le `python3` système.
- Plafonds : 400 lignes/fichier, 60 lignes/fonction (`tools/check_limits.py tbot` et `scripts`) ; `ruff check tbot tests tools scripts` vert.
- Fail-closed partout : une donnée absente LÈVE ; zéro `except: pass` ; jamais `or 0.0`.
- Jamais de désactivation TLS ; jamais `git add -A` ; `data/` ignoré.
- Prix exécutables explicites, `spread_bps = 0` au ledger, frais par `pnl_net` seulement (I5).
- Les huit invariants I1-I8 de la spec §3 sont des exigences de chaque tâche.
- Réservations : `tbot/poste/http.py`, `tbot/poste/web/*`, `tests/poste/test_http.py` appartiennent à Codex — ne jamais les toucher.
- **Commits différés (décision D4, BRAINSTORM CX-023)** : à la place de « Commit », chaque tâche se termine par un retour dans `BRAINSTORM.md`. Quand D4 sera levée, les `git add` sont ceux listés dans chaque tâche (chemins explicites).
- Aucun cours réel lu par les tests ; réseau injecté ; frontière d'observation D2 respectée (aucune bougie du magasin historique).

---

### Task 1: `CotationSpot` — la cotation bid/ask reçue

**Files:**
- Create: `tbot/poste/__init__.py`, `tbot/poste/cotation.py`
- Test: `tests/poste/__init__.py`, `tests/poste/test_cotation.py`

**Interfaces:**
- Produces: `CotationSpot(pair: str, bid: float, bid_qty: float, ask: float, ask_qty: float, t_requete_ms: int, t_recu_ms: int, t_mono_ns: int, source: str, t_marche_ms: int | None = None)` frozen ; `SOURCES = frozenset({"binance_public", "synthetic", "rejeu"})`.

- [x] **Step 1: Write the failing tests**

```python
# tests/poste/test_cotation.py
from dataclasses import FrozenInstanceError

import pytest

from tbot.poste.cotation import SOURCES, CotationSpot


def cotation(**changements):
    valeurs = {
        "pair": "BTCUSDT", "bid": 100.0, "bid_qty": 2.0, "ask": 100.1, "ask_qty": 3.0,
        "t_requete_ms": 1_000, "t_recu_ms": 1_050, "t_mono_ns": 10_000, "source": "synthetic",
    }
    return CotationSpot(**(valeurs | changements))


def test_cotation_valide_et_immuable():
    c = cotation()
    assert c.t_marche_ms is None and c.source in SOURCES
    with pytest.raises(FrozenInstanceError):
        c.bid = 99.0


@pytest.mark.parametrize("champ", ["bid", "ask", "bid_qty", "ask_qty"])
@pytest.mark.parametrize("valeur", [0, -1.0, float("nan"), float("inf"), True, None, "1"])
def test_prix_et_quantites_invalides_refuses(champ, valeur):
    with pytest.raises(ValueError):
        cotation(**{champ: valeur})


def test_spread_croise_refuse():
    with pytest.raises(ValueError, match="croise"):
        cotation(bid=100.2, ask=100.1)


def test_reception_avant_requete_refusee():
    with pytest.raises(ValueError, match="requete"):
        cotation(t_requete_ms=2_000, t_recu_ms=1_999)


@pytest.mark.parametrize("champ", ["t_requete_ms", "t_recu_ms", "t_mono_ns"])
@pytest.mark.parametrize("valeur", [-1, 1.5, True, None])
def test_horodatages_invalides_refuses(champ, valeur):
    with pytest.raises(ValueError, match="horodatage"):
        cotation(**{champ: valeur})


def test_t_marche_absent_reste_absent_et_jamais_copie():
    c = cotation()
    assert c.t_marche_ms is None
    assert cotation(t_marche_ms=1_040).t_marche_ms == 1_040
    with pytest.raises(ValueError, match="horodatage"):
        cotation(t_marche_ms=-5)


@pytest.mark.parametrize("source", ["", " synthetic", "bourse_inconnue", None])
def test_source_hors_liste_refusee(source):
    with pytest.raises(ValueError, match="source"):
        cotation(source=source)


def test_pair_vide_refusee():
    with pytest.raises(ValueError, match="pair"):
        cotation(pair=" ")
```

- [x] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/python -B -m pytest -q -p no:cacheprovider tests/poste/test_cotation.py`
Expected: `ModuleNotFoundError: No module named 'tbot.poste.cotation'`

- [x] **Step 3: Write the minimal implementation**

```python
# tbot/poste/__init__.py
"""Poste de simulation temps reel : flux, execution simulee, sessions. Aucun ordre reel."""
```

```python
# tbot/poste/cotation.py
"""Cotation bid/ask RECUE : deux horodatages locaux, un horodatage de marche optionnel.

`t_marche_ms` est absent quand la source ne le fournit pas (bookTicker REST) ; il n'est
JAMAIS fabrique depuis `t_recu_ms`. La visibilite se juge par `t_recu_ms` (I1) ; le fill
exige une requete PARTIE apres l'intention (I2), d'ou `t_requete_ms`.
"""

from dataclasses import dataclass
from math import isfinite
from numbers import Integral, Real

SOURCES = frozenset({"binance_public", "synthetic", "rejeu"})


def _prix(nom: str, valeur: float) -> None:
    if isinstance(valeur, bool) or not isinstance(valeur, Real) or not isfinite(valeur) or valeur <= 0:
        raise ValueError(f"{nom} : nombre fini strictement positif attendu, recu {valeur!r}")


def _horodatage(nom: str, valeur: int) -> None:
    if isinstance(valeur, bool) or not isinstance(valeur, Integral) or valeur < 0:
        raise ValueError(f"{nom} : horodatage entier non negatif attendu, recu {valeur!r}")


@dataclass(frozen=True, slots=True)
class CotationSpot:
    pair: str
    bid: float
    bid_qty: float
    ask: float
    ask_qty: float
    t_requete_ms: int
    t_recu_ms: int
    t_mono_ns: int
    source: str
    t_marche_ms: int | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.pair, str) or not self.pair.strip() or self.pair != self.pair.strip():
            raise ValueError(f"pair : texte non vide sans espaces attendu, recu {self.pair!r}")
        if self.source not in SOURCES:
            raise ValueError(f"source inconnue {self.source!r}, attendu {sorted(SOURCES)}")
        for nom in ("bid", "bid_qty", "ask", "ask_qty"):
            _prix(nom, getattr(self, nom))
        if self.bid > self.ask:
            raise ValueError(f"spread croise : bid {self.bid} > ask {self.ask}")
        for nom in ("t_requete_ms", "t_recu_ms", "t_mono_ns"):
            _horodatage(nom, getattr(self, nom))
        if self.t_marche_ms is not None:
            _horodatage("t_marche_ms", self.t_marche_ms)
        if self.t_recu_ms < self.t_requete_ms:
            raise ValueError("reception anterieure a la requete")
```

- [x] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/python -B -m pytest -q -p no:cacheprovider tests/poste/test_cotation.py` — Expected: all PASS. Then `.venv/bin/ruff check --no-cache tbot/poste tests/poste` and `.venv/bin/python -B tools/check_limits.py tbot` — Expected: clean.

- [x] **Step 5: Retour dans la salle** (commit différé D4 ; futur `git add tbot/poste/__init__.py tbot/poste/cotation.py tests/poste/__init__.py tests/poste/test_cotation.py`).

---

### Task 2: `horloge` — temps monotone, UTC, décalage serveur

**Files:**
- Create: `tbot/poste/horloge.py`
- Test: `tests/poste/test_horloge.py`

**Interfaces:**
- Produces: `class Horloge(Protocol): utc_ms() -> int ; mono_ns() -> int` ; `HorlogeSysteme()` ; `HorlogeSimulee(utc_ms: int, mono_ns: int = 0)` avec `avancer(ms: int)` ; `Decalage(offset_ms: int, aller_retour_ms: int, mesure_a_ms: int)` ; `mesurer_decalage(horloge, lire_temps_serveur: Callable[[], int]) -> Decalage` ; `SEUIL_DECALAGE_MS = 5_000` ; `decalage_admissible(d: Decalage) -> bool`.

- [x] **Step 1: Write the failing tests**

```python
# tests/poste/test_horloge.py
import pytest

from tbot.poste.horloge import (
    SEUIL_DECALAGE_MS,
    Decalage,
    HorlogeSimulee,
    HorlogeSysteme,
    decalage_admissible,
    mesurer_decalage,
)


def test_horloge_simulee_avance_les_deux_temps_ensemble():
    h = HorlogeSimulee(utc_ms=1_000)
    h.avancer(250)
    assert h.utc_ms() == 1_250 and h.mono_ns() == 250_000_000
    with pytest.raises(ValueError):
        h.avancer(-1)


def test_horloge_systeme_est_monotone():
    h = HorlogeSysteme()
    a, b = h.mono_ns(), h.mono_ns()
    assert b >= a and h.utc_ms() > 1_700_000_000_000


def test_decalage_mesure_au_milieu_de_l_aller_retour():
    h = HorlogeSimulee(utc_ms=10_000)

    def serveur():
        h.avancer(200)  # la requete met 200 ms ; le serveur repond 10_600 = local + 500 au milieu
        return 10_600

    d = mesurer_decalage(h, serveur)
    assert d == Decalage(offset_ms=500, aller_retour_ms=200, mesure_a_ms=10_200)


def test_decalage_admissible_sous_le_seuil_seulement():
    assert decalage_admissible(Decalage(SEUIL_DECALAGE_MS, 10, 0))
    assert not decalage_admissible(Decalage(SEUIL_DECALAGE_MS + 1, 10, 0))
    assert not decalage_admissible(Decalage(-(SEUIL_DECALAGE_MS + 1), 10, 0))


def test_temps_serveur_invalide_refuse():
    h = HorlogeSimulee(utc_ms=10_000)
    with pytest.raises(ValueError, match="serveur"):
        mesurer_decalage(h, lambda: -1)
```

- [x] **Step 2: Run tests to verify they fail** — Run: `.venv/bin/python -B -m pytest -q -p no:cacheprovider tests/poste/test_horloge.py` — Expected: `ModuleNotFoundError`.

- [x] **Step 3: Write the minimal implementation**

```python
# tbot/poste/horloge.py
"""Deux temps : monotone (delais, TTL) et UTC (audit). Decalage mesure, jamais suppose."""

import time
from collections.abc import Callable
from dataclasses import dataclass
from numbers import Integral
from typing import Protocol

SEUIL_DECALAGE_MS = 5_000
"""Au-dela, I2 devient indecidable : les fills sont suspendus (spec §10)."""


class Horloge(Protocol):
    def utc_ms(self) -> int: ...

    def mono_ns(self) -> int: ...


class HorlogeSysteme:
    def utc_ms(self) -> int:
        return time.time_ns() // 1_000_000

    def mono_ns(self) -> int:
        return time.monotonic_ns()


class HorlogeSimulee:
    def __init__(self, utc_ms: int, mono_ns: int = 0) -> None:
        self._utc_ms, self._mono_ns = int(utc_ms), int(mono_ns)

    def utc_ms(self) -> int:
        return self._utc_ms

    def mono_ns(self) -> int:
        return self._mono_ns

    def avancer(self, ms: int) -> None:
        if isinstance(ms, bool) or not isinstance(ms, Integral) or ms < 0:
            raise ValueError(f"avancer attend des millisecondes entieres non negatives, recu {ms!r}")
        self._utc_ms += int(ms)
        self._mono_ns += int(ms) * 1_000_000


@dataclass(frozen=True, slots=True)
class Decalage:
    offset_ms: int
    aller_retour_ms: int
    mesure_a_ms: int


def mesurer_decalage(horloge: Horloge, lire_temps_serveur: Callable[[], int]) -> Decalage:
    """offset = serveur - milieu de l'aller-retour local (estimation symetrique classique)."""
    depart_utc, depart_mono = horloge.utc_ms(), horloge.mono_ns()
    serveur = lire_temps_serveur()
    if isinstance(serveur, bool) or not isinstance(serveur, Integral) or serveur < 0:
        raise ValueError(f"temps serveur invalide : {serveur!r}")
    aller_retour = (horloge.mono_ns() - depart_mono) // 1_000_000
    milieu = depart_utc + aller_retour // 2
    return Decalage(int(serveur) - milieu, int(aller_retour), horloge.utc_ms())


def decalage_admissible(d: Decalage) -> bool:
    return abs(d.offset_ms) <= SEUIL_DECALAGE_MS
```

- [x] **Step 4: Run tests, ruff, limits** — Expected: PASS, clean.
- [x] **Step 5: Retour dans la salle** (futur `git add tbot/poste/horloge.py tests/poste/test_horloge.py`).

---

### Task 3: `fills` — admissibilité d'une cotation, prix exécutables, filtres de taille

**Files:**
- Create: `tbot/poste/fills.py`
- Test: `tests/poste/test_fills.py`

**Interfaces:**
- Consumes: `CotationSpot` (Task 1).
- Produces: `ModeleFill(delai_ms: int, ttl_ms: int, glissement_bps: float, cadence_cotations_ms: int)` ; `Intention(id: str, origine: str, pair: str, tp_pct: float, sl_pct: float, horizon_ms: int, t_intention_ms: int, request_id: str | None = None)` ; `FiltresSymbole(pas_qty: float, min_notional: float)` avec `arrondir(qty) -> float` ; `ORIGINES = frozenset({"manual", "strategy", "candidate"})` ; `cotation_admissible(intention_ms: int, c: CotationSpot, m: ModeleFill, maintenant_ms: int) -> bool` ; `prix_entree(c, m) -> float` ; `prix_sortie(c, m) -> float` ; `perimee(intention, m, maintenant_ms) -> bool`.

- [x] **Step 1: Write the failing tests**

```python
# tests/poste/test_fills.py
import pytest

from tbot.poste.cotation import CotationSpot
from tbot.poste.fills import (
    FiltresSymbole,
    Intention,
    ModeleFill,
    cotation_admissible,
    perimee,
    prix_entree,
    prix_sortie,
)

MODELE = ModeleFill(delai_ms=2_000, ttl_ms=60_000, glissement_bps=5.0, cadence_cotations_ms=5_000)


def cot(t_requete, t_recu, bid=100.0, ask=100.1, bid_qty=2.0, ask_qty=3.0):
    return CotationSpot("BTCUSDT", bid, bid_qty, ask, ask_qty, t_requete, t_recu, t_recu * 10**6, "synthetic")


def intention(t=10_000):
    return Intention("i1", "manual", "BTCUSDT", 4.0, 2.0, 86_400_000, t)


def test_cotation_demandee_apres_intention_plus_delai_est_admissible():
    assert cotation_admissible(10_000, cot(12_000, 12_050), MODELE, 12_100)


def test_requete_partie_avant_le_delai_meme_recue_apres_est_refusee():
    # Le contre-exemple CX-021 : reponse recue apres, requete partie avant.
    assert not cotation_admissible(10_000, cot(11_999, 12_050), MODELE, 12_100)


def test_cotation_trop_vieille_est_refusee():
    assert not cotation_admissible(10_000, cot(12_000, 12_050), MODELE, 12_050 + 2 * 5_000 + 1)
    assert cotation_admissible(10_000, cot(12_000, 12_050), MODELE, 12_050 + 2 * 5_000)


def test_prix_executables_portent_le_glissement_dans_le_sens_defavorable():
    c = cot(0, 0)
    assert prix_entree(c, MODELE) == pytest.approx(100.1 * (1 + 0.0005))
    assert prix_sortie(c, MODELE) == pytest.approx(100.0 * (1 - 0.0005))


def test_intention_perime_a_ttl_inclus():
    i = intention(10_000)
    assert not perimee(i, MODELE, 69_999)
    assert perimee(i, MODELE, 70_000)


def test_filtres_arrondissent_vers_le_bas_au_pas():
    f = FiltresSymbole(pas_qty=0.001, min_notional=5.0)
    assert f.arrondir(0.0019) == pytest.approx(0.001)
    assert f.arrondir(0.00099) == 0.0
    with pytest.raises(ValueError):
        FiltresSymbole(pas_qty=0.0, min_notional=5.0)


@pytest.mark.parametrize("changement", [{"origine": "robot"}, {"tp_pct": 0.0}, {"sl_pct": -1.0},
                                        {"horizon_ms": 0}, {"t_intention_ms": -1}, {"id": ""}])
def test_intention_invalide_refusee(changement):
    base = {"id": "i1", "origine": "manual", "pair": "BTCUSDT", "tp_pct": 4.0, "sl_pct": 2.0,
            "horizon_ms": 86_400_000, "t_intention_ms": 10_000}
    with pytest.raises(ValueError):
        Intention(**(base | changement))


@pytest.mark.parametrize("champ,valeur", [("delai_ms", -1), ("ttl_ms", 0), ("glissement_bps", -0.1),
                                          ("cadence_cotations_ms", 0)])
def test_modele_fill_invalide_refuse(champ, valeur):
    base = {"delai_ms": 2_000, "ttl_ms": 60_000, "glissement_bps": 5.0, "cadence_cotations_ms": 5_000}
    with pytest.raises(ValueError):
        ModeleFill(**(base | {champ: valeur}))
```

- [x] **Step 2: Run tests to verify they fail** — Expected: `ModuleNotFoundError: tbot.poste.fills`.

- [x] **Step 3: Write the minimal implementation**

```python
# tbot/poste/fills.py
"""Execution simulee, pilotee par les COTATIONS (spec §3-§4). Module pur : aucun etat.

I2 : une intention emise a t_i ne se remplit qu'a une cotation dont la requete est
PARTIE a t_requete >= t_i + delai, recente (age <= 2 x cadence). I5 : prix executables
explicites, glissement dans le sens defavorable. I6 : toute sortie au bid moins glissement.
"""

from dataclasses import dataclass
from math import floor, isfinite
from numbers import Integral, Real

from tbot.poste.cotation import CotationSpot

ORIGINES = frozenset({"manual", "strategy", "candidate"})


def _entier_non_negatif(nom: str, v: int, strict: bool = False) -> None:
    if isinstance(v, bool) or not isinstance(v, Integral) or v < 0 or (strict and v == 0):
        raise ValueError(f"{nom} : entier {'strictement positif' if strict else 'non negatif'} attendu, recu {v!r}")


def _reel(nom: str, v: float, minimum_exclu: float | None = None, minimum_inclus: float | None = None) -> None:
    if isinstance(v, bool) or not isinstance(v, Real) or not isfinite(v):
        raise ValueError(f"{nom} : nombre fini attendu, recu {v!r}")
    if minimum_exclu is not None and v <= minimum_exclu:
        raise ValueError(f"{nom} doit etre > {minimum_exclu}, recu {v}")
    if minimum_inclus is not None and v < minimum_inclus:
        raise ValueError(f"{nom} doit etre >= {minimum_inclus}, recu {v}")


@dataclass(frozen=True, slots=True)
class ModeleFill:
    delai_ms: int
    ttl_ms: int
    glissement_bps: float
    cadence_cotations_ms: int

    def __post_init__(self) -> None:
        _entier_non_negatif("delai_ms", self.delai_ms)
        _entier_non_negatif("ttl_ms", self.ttl_ms, strict=True)
        _entier_non_negatif("cadence_cotations_ms", self.cadence_cotations_ms, strict=True)
        _reel("glissement_bps", self.glissement_bps, minimum_inclus=0.0)


@dataclass(frozen=True, slots=True)
class Intention:
    id: str
    origine: str
    pair: str
    tp_pct: float
    sl_pct: float
    horizon_ms: int
    t_intention_ms: int
    request_id: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.id, str) or not self.id.strip():
            raise ValueError("id d'intention vide")
        if self.origine not in ORIGINES:
            raise ValueError(f"origine inconnue {self.origine!r}")
        if not isinstance(self.pair, str) or not self.pair.strip():
            raise ValueError("pair vide")
        _reel("tp_pct", self.tp_pct, minimum_exclu=0.0)
        _reel("sl_pct", self.sl_pct, minimum_exclu=0.0)
        _entier_non_negatif("horizon_ms", self.horizon_ms, strict=True)
        _entier_non_negatif("t_intention_ms", self.t_intention_ms)


@dataclass(frozen=True, slots=True)
class FiltresSymbole:
    pas_qty: float
    min_notional: float

    def __post_init__(self) -> None:
        _reel("pas_qty", self.pas_qty, minimum_exclu=0.0)
        _reel("min_notional", self.min_notional, minimum_inclus=0.0)

    def arrondir(self, qty: float) -> float:
        _reel("qty", qty, minimum_inclus=0.0)
        return floor(qty / self.pas_qty + 1e-12) * self.pas_qty


def cotation_admissible(intention_ms: int, c: CotationSpot, m: ModeleFill, maintenant_ms: int) -> bool:
    return c.t_requete_ms >= intention_ms + m.delai_ms and maintenant_ms - c.t_recu_ms <= 2 * m.cadence_cotations_ms


def prix_entree(c: CotationSpot, m: ModeleFill) -> float:
    return c.ask * (1.0 + m.glissement_bps / 10_000.0)


def prix_sortie(c: CotationSpot, m: ModeleFill) -> float:
    return c.bid * (1.0 - m.glissement_bps / 10_000.0)


def perimee(i: Intention, m: ModeleFill, maintenant_ms: int) -> bool:
    return maintenant_ms >= i.t_intention_ms + m.ttl_ms
```

- [x] **Step 4: Run tests, ruff, limits** — Expected: PASS, clean.
- [x] **Step 5: Retour dans la salle** (futur `git add tbot/poste/fills.py tests/poste/test_fills.py`).

---

### Task 4: `fills` — tentative de fill d'entrée, motifs de sortie, fill de sortie

**Files:**
- Modify: `tbot/poste/fills.py` (ajouts en fin de fichier)
- Test: `tests/poste/test_fills.py` (ajouts)

**Interfaces:**
- Produces: `Position(decision_id: str, pair: str, qty: float, entry_px: float, entree_ms: int, tp_px: float, sl_px: float, horizon_fin_ms: int, origine: str)` ; `Fill(intention_id: str, cotation: CotationSpot, prix: float, qty: float, t_fill_ms: int)` ; `Refus(intention_id: str, motif: str, t_ms: int)` ; `tenter_fill_entree(i: Intention, c: CotationSpot | None, m: ModeleFill, maintenant_ms: int, qty: float, filtres: FiltresSymbole) -> Fill | Refus | None` (None = pas encore) ; `motif_sortie(p: Position, c: CotationSpot, maintenant_ms: int) -> str | None` avec motifs `"stop_loss"`, `"take_profit"`, `"horizon"` ; `DemandeSortie(decision_id: str, motif: str, t_declench_ms: int)` ; `tenter_fill_sortie(d: DemandeSortie, p: Position, c: CotationSpot | None, m: ModeleFill, maintenant_ms: int) -> Fill | None`.

- [x] **Step 1: Write the failing tests** (ajouter à `tests/poste/test_fills.py`)

```python
from tbot.poste.fills import (  # noqa: E402  (a fusionner avec l'import existant)
    DemandeSortie, Fill, Position, Refus, motif_sortie, tenter_fill_entree, tenter_fill_sortie,
)

FILTRES = FiltresSymbole(pas_qty=0.001, min_notional=5.0)


def test_entree_remplie_a_l_ask_glisse_sur_cotation_admissible():
    i = intention(10_000)
    r = tenter_fill_entree(i, cot(12_000, 12_050), MODELE, 12_100, qty=0.5, filtres=FILTRES)
    assert isinstance(r, Fill)
    assert r.prix == pytest.approx(100.1 * 1.0005) and r.qty == 0.5 and r.t_fill_ms == 12_100


def test_entree_attend_sans_cotation_admissible_puis_perime():
    i = intention(10_000)
    assert tenter_fill_entree(i, None, MODELE, 12_100, 0.5, FILTRES) is None
    assert tenter_fill_entree(i, cot(11_000, 11_050), MODELE, 12_100, 0.5, FILTRES) is None
    r = tenter_fill_entree(i, None, MODELE, 70_000, 0.5, FILTRES)
    assert isinstance(r, Refus) and r.motif == "perimee"


def test_entree_refusee_si_liquidite_du_meilleur_niveau_insuffisante():
    r = tenter_fill_entree(intention(10_000), cot(12_000, 12_050, ask_qty=0.4), MODELE, 12_100, 0.5, FILTRES)
    assert isinstance(r, Refus) and r.motif == "liquidite_meilleur_niveau"


def test_entree_refusee_sous_le_minimum_notionnel_ou_arrondie_a_zero():
    r = tenter_fill_entree(intention(10_000), cot(12_000, 12_050), MODELE, 12_100, 0.0004, FILTRES)
    assert isinstance(r, Refus) and r.motif == "taille_nulle"
    r = tenter_fill_entree(intention(10_000), cot(12_000, 12_050), MODELE, 12_100, 0.01, FILTRES)
    assert isinstance(r, Refus) and r.motif == "notionnel_minimum"


def position(**ch):
    base = {"decision_id": "d1", "pair": "BTCUSDT", "qty": 0.5, "entry_px": 100.0, "entree_ms": 10_000,
            "tp_px": 104.0, "sl_px": 98.0, "horizon_fin_ms": 10_000 + 86_400_000, "origine": "manual"}
    return Position(**(base | ch))


def test_motif_sortie_sur_le_bid_et_l_horizon():
    p = position()
    assert motif_sortie(p, cot(0, 0, bid=98.0, ask=98.1), 20_000) == "stop_loss"
    assert motif_sortie(p, cot(0, 0, bid=104.0, ask=104.1), 20_000) == "take_profit"
    assert motif_sortie(p, cot(0, 0, bid=100.0, ask=100.1), 20_000) is None
    assert motif_sortie(p, cot(0, 0, bid=100.0, ask=100.1), p.horizon_fin_ms) == "horizon"


def test_stop_et_take_profit_exclusifs_sur_une_cotation():
    p = position(tp_px=104.0, sl_px=98.0)
    assert motif_sortie(p, cot(0, 0, bid=98.0, ask=98.1), 0) == "stop_loss"  # jamais deux motifs


def test_sortie_remplie_au_bid_glisse_meme_tres_sous_le_stop():
    d = DemandeSortie("d1", "stop_loss", 20_000)
    f = tenter_fill_sortie(d, position(), cot(22_000, 22_050, bid=90.0, ask=90.1), MODELE, 22_100)
    assert isinstance(f, Fill) and f.prix == pytest.approx(90.0 * 0.9995) and f.qty == 0.5


def test_sortie_attend_une_cotation_admissible_et_assez_liquide():
    d = DemandeSortie("d1", "take_profit", 20_000)
    assert tenter_fill_sortie(d, position(), cot(21_000, 21_050), MODELE, 22_100) is None
    assert tenter_fill_sortie(d, position(), cot(22_000, 22_050, bid_qty=0.1), MODELE, 22_100) is None
    assert tenter_fill_sortie(d, position(), None, MODELE, 22_100) is None
```

- [x] **Step 2: Run tests to verify they fail** — Expected: `ImportError: cannot import name 'Position'`.

- [x] **Step 3: Write the minimal implementation** (ajouter à `tbot/poste/fills.py`)

```python
@dataclass(frozen=True, slots=True)
class Position:
    decision_id: str
    pair: str
    qty: float
    entry_px: float
    entree_ms: int
    tp_px: float
    sl_px: float
    horizon_fin_ms: int
    origine: str

    def __post_init__(self) -> None:
        _reel("qty", self.qty, minimum_exclu=0.0)
        _reel("entry_px", self.entry_px, minimum_exclu=0.0)
        _reel("tp_px", self.tp_px, minimum_exclu=0.0)
        _reel("sl_px", self.sl_px, minimum_exclu=0.0)
        if not self.sl_px < self.entry_px < self.tp_px:
            raise ValueError("barrieres incoherentes : sl < entree < tp attendu")
        _entier_non_negatif("entree_ms", self.entree_ms)
        _entier_non_negatif("horizon_fin_ms", self.horizon_fin_ms)
        if self.origine not in ORIGINES:
            raise ValueError(f"origine inconnue {self.origine!r}")


@dataclass(frozen=True, slots=True)
class Fill:
    intention_id: str
    cotation: CotationSpot
    prix: float
    qty: float
    t_fill_ms: int


@dataclass(frozen=True, slots=True)
class Refus:
    intention_id: str
    motif: str
    t_ms: int


@dataclass(frozen=True, slots=True)
class DemandeSortie:
    decision_id: str
    motif: str
    t_declench_ms: int


def tenter_fill_entree(
    i: Intention, c: CotationSpot | None, m: ModeleFill, maintenant_ms: int, qty: float,
    filtres: FiltresSymbole,
) -> Fill | Refus | None:
    """Fill | Refus | None (pas encore). L'ordre des refus est celui de la spec §4."""
    if perimee(i, m, maintenant_ms):
        return Refus(i.id, "perimee", maintenant_ms)
    if c is None or c.pair != i.pair or not cotation_admissible(i.t_intention_ms, c, m, maintenant_ms):
        return None
    prix = prix_entree(c, m)
    quantite = filtres.arrondir(qty)
    if quantite <= 0.0:
        return Refus(i.id, "taille_nulle", maintenant_ms)
    if quantite * prix < filtres.min_notional:
        return Refus(i.id, "notionnel_minimum", maintenant_ms)
    if quantite > c.ask_qty:
        return Refus(i.id, "liquidite_meilleur_niveau", maintenant_ms)
    return Fill(i.id, c, prix, quantite, maintenant_ms)


def motif_sortie(p: Position, c: CotationSpot, maintenant_ms: int) -> str | None:
    """Sur UNE cotation, stop et take-profit sont exclusifs : sl < tp et un seul bid."""
    if c.pair != p.pair:
        raise ValueError(f"cotation {c.pair!r} etrangere a la position {p.pair!r}")
    if c.bid <= p.sl_px:
        return "stop_loss"
    if c.bid >= p.tp_px:
        return "take_profit"
    if maintenant_ms >= p.horizon_fin_ms:
        return "horizon"
    return None


def tenter_fill_sortie(
    d: DemandeSortie, p: Position, c: CotationSpot | None, m: ModeleFill, maintenant_ms: int
) -> Fill | None:
    """Toute sortie = ordre au marche simule au bid glisse (I6) ; None tant que rien n'est admissible.

    Une sortie insuffisamment liquide reste demandee : jamais supprimee (I7)."""
    if c is None or c.pair != p.pair or not cotation_admissible(d.t_declench_ms, c, m, maintenant_ms):
        return None
    if p.qty > c.bid_qty:
        return None
    return Fill(d.decision_id, c, prix_sortie(c, m), p.qty, maintenant_ms)
```

- [x] **Step 4: Run tests, ruff, limits** — Expected: PASS ; `fills.py` < 400 lignes.
- [x] **Step 5: Retour dans la salle** (futur `git add tbot/poste/fills.py tests/poste/test_fills.py`).

---

### Task 5: `journal_live` — le journal append-only du poste

**Files:**
- Create: `tbot/poste/journal_live.py`
- Test: `tests/poste/test_journal_live.py`

**Interfaces:**
- Consumes: `CotationSpot`, `Intention`, `Fill`, `Refus`, `DemandeSortie`.
- Produces: `JournalLive(chemin: str | Path)` avec `enregistrer_cotation(c: CotationSpot, utilisee_pour: str) -> int`, `enregistrer_bougie(pair, open_time_ms, open, high, low, close, volume, t_recu_ms, source) -> None`, `enregistrer_commande(request_id, action, contenu: dict, t_recu_ms) -> None` (refuse un contenu différent sous le même id : `ConflitCommande`), `maj_commande(request_id, statut, resultat: dict | None)`, `commande(request_id) -> dict | None`, `enregistrer_intention(i: Intention) -> None`, `maj_intention(id, statut, cotation_id=None, prix=None, qty=None, t_fill_ms=None, motif=None)`, `intentions(statut: str | None = None) -> list[dict]`, `enregistrer_sortie(d: DemandeSortie) -> int`, `maj_sortie(id, statut, cotation_id=None, prix=None, t_fill_ms=None)`, `sorties(statut=None) -> list[dict]`, `enregistrer_incident(type, debut_ms, details: dict) -> int`, `clore_incident(id, fin_ms)`, `evenements(after: int = 0, limit: int = 100) -> tuple[list[dict], int]`, `close()`. Chaque écriture ajoute UNE ligne dans `evenements(id, t_ms, type, contenu)`.

- [x] **Step 1: Write the failing tests**

```python
# tests/poste/test_journal_live.py
import pytest

from tbot.poste.cotation import CotationSpot
from tbot.poste.fills import DemandeSortie, Intention
from tbot.poste.journal_live import ConflitCommande, JournalLive


def cot(t=1_000):
    return CotationSpot("BTCUSDT", 100.0, 2.0, 100.1, 3.0, t, t + 50, (t + 50) * 10**6, "synthetic")


@pytest.fixture
def journal(tmp_path):
    j = JournalLive(tmp_path / "live.sqlite")
    yield j
    j.close()


def test_cotation_enregistree_puis_relue_dans_les_evenements(journal):
    cid = journal.enregistrer_cotation(cot(), "fill_entree")
    evenements, curseur = journal.evenements(after=0, limit=10)
    assert cid == 1 and curseur == 1
    assert evenements[0]["type"] == "cotation" and evenements[0]["contenu"]["bid"] == 100.0
    assert evenements[0]["contenu"]["t_marche_ms"] is None


def test_commande_idempotente_et_conflit_de_contenu(journal):
    journal.enregistrer_commande("r1", "order", {"pair": "BTCUSDT", "qty": 1}, 1_000)
    journal.enregistrer_commande("r1", "order", {"pair": "BTCUSDT", "qty": 1}, 1_001)  # meme contenu : ok
    with pytest.raises(ConflitCommande):
        journal.enregistrer_commande("r1", "order", {"pair": "BTCUSDT", "qty": 2}, 1_002)
    journal.maj_commande("r1", "executee", {"fill": 100.1})
    assert journal.commande("r1")["statut"] == "executee" and journal.commande("zz") is None


def test_intention_suit_ses_statuts_sans_reecrire_le_reste(journal):
    i = Intention("i1", "manual", "BTCUSDT", 4.0, 2.0, 86_400_000, 10_000, request_id="r1")
    journal.enregistrer_intention(i)
    assert journal.intentions("en_attente")[0]["id"] == "i1"
    journal.maj_intention("i1", "remplie", cotation_id=1, prix=100.15, qty=0.5, t_fill_ms=12_100)
    ligne = journal.intentions("remplie")[0]
    assert ligne["t_intention_ms"] == 10_000 and ligne["prix"] == 100.15 and journal.intentions("en_attente") == []
    with pytest.raises(KeyError):
        journal.maj_intention("inconnue", "remplie")


def test_sortie_et_incident(journal):
    sid = journal.enregistrer_sortie(DemandeSortie("d1", "stop_loss", 20_000))
    journal.maj_sortie(sid, "fermee", cotation_id=None, prix=97.9, t_fill_ms=22_100)
    assert journal.sorties("fermee")[0]["motif"] == "stop_loss"
    iid = journal.enregistrer_incident("veille", 30_000, {"duree_ms": None})
    journal.clore_incident(iid, 35_000)
    types = [e["type"] for e, in [(e,) for e in journal.evenements(0, 100)[0]]]
    assert types == ["sortie", "sortie", "incident", "incident"]


def test_bougie_dupliquee_refusee(journal):
    journal.enregistrer_bougie("BTCUSDT", 60_000, 1, 2, 0.5, 1.5, 10.0, 130_000, "synthetic")
    with pytest.raises(ValueError, match="dupliquee"):
        journal.enregistrer_bougie("BTCUSDT", 60_000, 1, 2, 0.5, 1.5, 10.0, 130_000, "synthetic")


def test_evenements_pagines_par_curseur(journal):
    for t in range(5):
        journal.enregistrer_cotation(cot(1_000 + t), "marque")
    page, curseur = journal.evenements(after=2, limit=2)
    assert [e["id"] for e in page] == [3, 4] and curseur == 4
```

- [x] **Step 2: Run tests to verify they fail** — Expected: `ModuleNotFoundError: tbot.poste.journal_live`.

- [x] **Step 3: Write the minimal implementation**

```python
# tbot/poste/journal_live.py
"""Journal live du poste : tables explicites, append-only (seul `statut` change), evenements pagines."""

import json
import sqlite3
from dataclasses import asdict
from pathlib import Path

from tbot.poste.cotation import CotationSpot
from tbot.poste.fills import DemandeSortie, Intention

SCHEMA = """
CREATE TABLE IF NOT EXISTS evenements (id INTEGER PRIMARY KEY AUTOINCREMENT, t_ms INTEGER NOT NULL,
    type TEXT NOT NULL, contenu TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS cotations (id INTEGER PRIMARY KEY AUTOINCREMENT, pair TEXT NOT NULL,
    bid REAL NOT NULL, bid_qty REAL NOT NULL, ask REAL NOT NULL, ask_qty REAL NOT NULL,
    t_requete_ms INTEGER NOT NULL, t_recu_ms INTEGER NOT NULL, t_mono_ns INTEGER NOT NULL,
    t_marche_ms INTEGER, source TEXT NOT NULL, utilisee_pour TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS bougies (pair TEXT NOT NULL, open_time_ms INTEGER NOT NULL, open REAL NOT NULL,
    high REAL NOT NULL, low REAL NOT NULL, close REAL NOT NULL, volume REAL NOT NULL,
    t_recu_ms INTEGER NOT NULL, source TEXT NOT NULL, PRIMARY KEY (pair, open_time_ms));
CREATE TABLE IF NOT EXISTS commandes (request_id TEXT PRIMARY KEY, action TEXT NOT NULL, contenu TEXT NOT NULL,
    statut TEXT NOT NULL, t_recu_ms INTEGER NOT NULL, resultat TEXT);
CREATE TABLE IF NOT EXISTS intentions (id TEXT PRIMARY KEY, origine TEXT NOT NULL, pair TEXT NOT NULL,
    tp_pct REAL NOT NULL, sl_pct REAL NOT NULL, horizon_ms INTEGER NOT NULL, t_intention_ms INTEGER NOT NULL,
    request_id TEXT, statut TEXT NOT NULL, cotation_id INTEGER, prix REAL, qty REAL, t_fill_ms INTEGER, motif TEXT);
CREATE TABLE IF NOT EXISTS sorties (id INTEGER PRIMARY KEY AUTOINCREMENT, decision_id TEXT NOT NULL,
    motif TEXT NOT NULL, t_declench_ms INTEGER NOT NULL, statut TEXT NOT NULL, cotation_id INTEGER,
    prix REAL, t_fill_ms INTEGER);
CREATE TABLE IF NOT EXISTS incidents (id INTEGER PRIMARY KEY AUTOINCREMENT, type TEXT NOT NULL,
    debut_ms INTEGER NOT NULL, fin_ms INTEGER, details TEXT NOT NULL);
"""


class ConflitCommande(Exception):
    """Meme request_id, contenu different : jamais deux ordres sous un identifiant."""


def _lignes(curseur) -> list[dict]:
    return [dict(r) for r in curseur]


class JournalLive:
    def __init__(self, chemin: str | Path) -> None:
        self.conn = sqlite3.connect(str(chemin))
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def _evenement(self, t_ms: int, type_: str, contenu: dict) -> None:
        self.conn.execute("INSERT INTO evenements (t_ms, type, contenu) VALUES (?,?,?)",
                          (t_ms, type_, json.dumps(contenu, ensure_ascii=False)))

    def enregistrer_cotation(self, c: CotationSpot, utilisee_pour: str) -> int:
        cur = self.conn.execute(
            "INSERT INTO cotations (pair, bid, bid_qty, ask, ask_qty, t_requete_ms, t_recu_ms, t_mono_ns,"
            " t_marche_ms, source, utilisee_pour) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (c.pair, c.bid, c.bid_qty, c.ask, c.ask_qty, c.t_requete_ms, c.t_recu_ms, c.t_mono_ns,
             c.t_marche_ms, c.source, utilisee_pour))
        self._evenement(c.t_recu_ms, "cotation", asdict(c) | {"id": cur.lastrowid, "utilisee_pour": utilisee_pour})
        self.conn.commit()
        return int(cur.lastrowid)

    def enregistrer_bougie(self, pair, open_time_ms, open, high, low, close, volume, t_recu_ms, source) -> None:
        try:
            self.conn.execute(
                "INSERT INTO bougies VALUES (?,?,?,?,?,?,?,?,?)",
                (pair, open_time_ms, open, high, low, close, volume, t_recu_ms, source))
        except sqlite3.IntegrityError as exc:
            raise ValueError(f"bougie dupliquee : {pair} {open_time_ms}") from exc
        self._evenement(t_recu_ms, "bougie", {"pair": pair, "open_time_ms": open_time_ms, "close": close})
        self.conn.commit()

    def enregistrer_commande(self, request_id: str, action: str, contenu: dict, t_recu_ms: int) -> None:
        texte = json.dumps(contenu, sort_keys=True, ensure_ascii=False)
        existante = self.commande(request_id)
        if existante is not None:
            if existante["action"] != action or existante["contenu"] != contenu:
                raise ConflitCommande(f"request_id {request_id!r} deja utilise avec un autre contenu")
            return
        self.conn.execute("INSERT INTO commandes (request_id, action, contenu, statut, t_recu_ms) VALUES (?,?,?,?,?)",
                          (request_id, action, texte, "recue", t_recu_ms))
        self._evenement(t_recu_ms, "commande", {"request_id": request_id, "action": action, "statut": "recue"})
        self.conn.commit()

    def maj_commande(self, request_id: str, statut: str, resultat: dict | None) -> None:
        if self.commande(request_id) is None:
            raise KeyError(request_id)
        self.conn.execute("UPDATE commandes SET statut=?, resultat=? WHERE request_id=?",
                          (statut, json.dumps(resultat) if resultat is not None else None, request_id))
        self._evenement(0, "commande", {"request_id": request_id, "statut": statut})
        self.conn.commit()

    def commande(self, request_id: str) -> dict | None:
        row = self.conn.execute("SELECT * FROM commandes WHERE request_id=?", (request_id,)).fetchone()
        if row is None:
            return None
        d = dict(row)
        d["contenu"] = json.loads(d["contenu"])
        d["resultat"] = json.loads(d["resultat"]) if d["resultat"] else None
        return d

    def enregistrer_intention(self, i: Intention) -> None:
        self.conn.execute(
            "INSERT INTO intentions (id, origine, pair, tp_pct, sl_pct, horizon_ms, t_intention_ms, request_id, statut)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (i.id, i.origine, i.pair, i.tp_pct, i.sl_pct, i.horizon_ms, i.t_intention_ms, i.request_id, "en_attente"))
        self._evenement(i.t_intention_ms, "intention", asdict(i) | {"statut": "en_attente"})
        self.conn.commit()

    def maj_intention(self, id_: str, statut: str, cotation_id=None, prix=None, qty=None, t_fill_ms=None, motif=None) -> None:
        if self.conn.execute("SELECT 1 FROM intentions WHERE id=?", (id_,)).fetchone() is None:
            raise KeyError(id_)
        self.conn.execute(
            "UPDATE intentions SET statut=?, cotation_id=?, prix=?, qty=?, t_fill_ms=?, motif=? WHERE id=?",
            (statut, cotation_id, prix, qty, t_fill_ms, motif, id_))
        self._evenement(t_fill_ms or 0, "intention", {"id": id_, "statut": statut, "prix": prix, "qty": qty, "motif": motif})
        self.conn.commit()

    def intentions(self, statut: str | None = None) -> list[dict]:
        if statut is None:
            return _lignes(self.conn.execute("SELECT * FROM intentions ORDER BY t_intention_ms, id"))
        return _lignes(self.conn.execute("SELECT * FROM intentions WHERE statut=? ORDER BY t_intention_ms, id", (statut,)))

    def enregistrer_sortie(self, d: DemandeSortie) -> int:
        cur = self.conn.execute("INSERT INTO sorties (decision_id, motif, t_declench_ms, statut) VALUES (?,?,?,?)",
                                (d.decision_id, d.motif, d.t_declench_ms, "demandee"))
        self._evenement(d.t_declench_ms, "sortie", asdict(d) | {"id": cur.lastrowid, "statut": "demandee"})
        self.conn.commit()
        return int(cur.lastrowid)

    def maj_sortie(self, id_: int, statut: str, cotation_id=None, prix=None, t_fill_ms=None) -> None:
        if self.conn.execute("SELECT 1 FROM sorties WHERE id=?", (id_,)).fetchone() is None:
            raise KeyError(id_)
        self.conn.execute("UPDATE sorties SET statut=?, cotation_id=?, prix=?, t_fill_ms=? WHERE id=?",
                          (statut, cotation_id, prix, t_fill_ms, id_))
        self._evenement(t_fill_ms or 0, "sortie", {"id": id_, "statut": statut, "prix": prix})
        self.conn.commit()

    def sorties(self, statut: str | None = None) -> list[dict]:
        if statut is None:
            return _lignes(self.conn.execute("SELECT * FROM sorties ORDER BY id"))
        return _lignes(self.conn.execute("SELECT * FROM sorties WHERE statut=? ORDER BY id", (statut,)))

    def enregistrer_incident(self, type_: str, debut_ms: int, details: dict) -> int:
        cur = self.conn.execute("INSERT INTO incidents (type, debut_ms, details) VALUES (?,?,?)",
                                (type_, debut_ms, json.dumps(details)))
        self._evenement(debut_ms, "incident", {"id": cur.lastrowid, "type": type_, "details": details})
        self.conn.commit()
        return int(cur.lastrowid)

    def clore_incident(self, id_: int, fin_ms: int) -> None:
        if self.conn.execute("SELECT 1 FROM incidents WHERE id=?", (id_,)).fetchone() is None:
            raise KeyError(id_)
        self.conn.execute("UPDATE incidents SET fin_ms=? WHERE id=?", (fin_ms, id_))
        self._evenement(fin_ms, "incident", {"id": id_, "fin_ms": fin_ms})
        self.conn.commit()

    def evenements(self, after: int = 0, limit: int = 100) -> tuple[list[dict], int]:
        if limit <= 0 or after < 0:
            raise ValueError("after >= 0 et limit > 0 attendus")
        lignes = _lignes(self.conn.execute(
            "SELECT * FROM evenements WHERE id > ? ORDER BY id LIMIT ?", (after, limit)))
        for ligne in lignes:
            ligne["contenu"] = json.loads(ligne["contenu"])
        return lignes, (lignes[-1]["id"] if lignes else after)

    def close(self) -> None:
        self.conn.close()
```

- [x] **Step 4: Run tests, ruff, limits** — Expected: PASS ; si `journal_live.py` dépasse 400 lignes ou une méthode 60, extraire les `maj_*` dans un helper `_maj(table, cle, id_, champs)`.
- [x] **Step 5: Retour dans la salle** (futur `git add tbot/poste/journal_live.py tests/poste/test_journal_live.py`).

---

### Task 6: `session` — configuration immuable, état mutable, magasin `data/paper/<id>/`

**Files:**
- Create: `tbot/poste/session.py`
- Test: `tests/poste/test_session.py`

**Interfaces:**
- Consumes: `ModeleFill` (Task 3).
- Produces: `ConfigSession` frozen : `id, name, created_at_ms, market="binance_spot", instrument, account_currency="USDT", initial_capital, account_mode ("manual"|"bot"), feed_mode ("synthetic"|"public"), fee_bps, slippage_bps, risk_pct, max_position_pct, max_portfolio_pct, stop_loss_pct, take_profit_pct, horizon_ms, delai_ms, ttl_ms, cadence_cotations_ms, cadence_bougies_ms, seed (int | None)` avec `ConfigSession.depuis_payload(payload: dict, id: str, created_at_ms: int) -> ConfigSession` (fractions pour les %, fail-closed sur tout champ absent ou non fini), `modele_fill() -> ModeleFill`, `vers_dict()` ; `EtatSession` mutable : `revision, lifecycle, feed_health, last_closed_bar_ms, last_quote_received_ms, decalage_horloge_ms, segments_degrades: list, manual_interventions: int` avec `vers_dict()` / `depuis_dict()` ; `LIFECYCLES`, `FEED_HEALTHS` ; `MagasinSession(racine: Path, id: str)` avec `dossier`, `chemin_journal_live`, `chemin_ledger`, `chemin_journal_moteur`, `ecrire_config(c)`, `lire_config()`, `ecrire_etat(e)`, `lire_etat()`, `existe()`, `lister(racine) -> list[str]` (statique).

- [x] **Step 1: Write the failing tests**

```python
# tests/poste/test_session.py
import pytest

from tbot.poste.session import ConfigSession, EtatSession, MagasinSession

PAYLOAD = {
    "name": "Session manuelle", "instrument": "BTCUSDT", "initial_capital": 1000.0,
    "account_mode": "manual", "feed_mode": "synthetic", "fee_bps": 10.0, "slippage_bps": 5.0,
    "risk_pct": 0.01, "max_position_pct": 0.25, "max_portfolio_pct": 0.75,
    "stop_loss_pct": 0.02, "take_profit_pct": 0.04, "horizon_ms": 86_400_000, "seed": 7,
}


def test_config_depuis_payload_et_defauts_de_fill():
    c = ConfigSession.depuis_payload(PAYLOAD, id="s1", created_at_ms=1_000)
    assert c.market == "binance_spot" and c.account_currency == "USDT" and c.seed == 7
    m = c.modele_fill()
    assert (m.delai_ms, m.ttl_ms, m.glissement_bps, m.cadence_cotations_ms) == (2_000, 60_000, 5.0, 5_000)
    assert c.vers_dict()["initial_capital"] == 1000.0


@pytest.mark.parametrize("champ", ["name", "instrument", "initial_capital", "account_mode", "feed_mode",
                                   "fee_bps", "risk_pct", "stop_loss_pct", "take_profit_pct"])
def test_champ_absent_refuse(champ):
    payload = dict(PAYLOAD)
    del payload[champ]
    with pytest.raises(ValueError, match=champ):
        ConfigSession.depuis_payload(payload, id="s1", created_at_ms=1_000)


@pytest.mark.parametrize("changement", [{"initial_capital": 0}, {"initial_capital": float("nan")},
                                        {"account_mode": "robot"}, {"feed_mode": "live"}, {"risk_pct": 1.5},
                                        {"stop_loss_pct": 0.0}, {"take_profit_pct": -0.1}, {"fee_bps": -1},
                                        {"max_position_pct": 0.0}, {"instrument": "btc usdt"}])
def test_valeur_invalide_refusee(changement):
    with pytest.raises(ValueError):
        ConfigSession.depuis_payload(PAYLOAD | changement, id="s1", created_at_ms=1_000)


def test_magasin_ecrit_et_relit_config_et_etat(tmp_path):
    c = ConfigSession.depuis_payload(PAYLOAD, id="s1", created_at_ms=1_000)
    m = MagasinSession(tmp_path, "s1")
    assert not m.existe()
    m.ecrire_config(c)
    e = EtatSession()
    e.lifecycle, e.revision = "ready", 3
    m.ecrire_etat(e)
    assert m.existe() and m.lire_config() == c
    assert m.lire_etat().revision == 3 and m.lire_etat().lifecycle == "ready"
    assert MagasinSession.lister(tmp_path) == ["s1"]
    with pytest.raises(FileExistsError):
        m.ecrire_config(c)


def test_etat_refuse_un_cycle_de_vie_inconnu():
    e = EtatSession()
    e.lifecycle = "en_vol"
    with pytest.raises(ValueError, match="lifecycle"):
        e.vers_dict()
```

- [x] **Step 2: Run tests to verify they fail** — Expected: `ModuleNotFoundError: tbot.poste.session`.

- [x] **Step 3: Write the minimal implementation**

```python
# tbot/poste/session.py
"""Session de simulation : configuration IMMUABLE, etat mutable, magasin data/paper/<id>/."""

import json
from dataclasses import asdict, dataclass, field, fields
from math import isfinite
from numbers import Real
from pathlib import Path

from tbot.poste.fills import ModeleFill

LIFECYCLES = ("preparing", "ready", "running", "paused", "draining", "ended", "error")
FEED_HEALTHS = ("fresh", "stale", "disconnected")
MODES_COMPTE = ("manual", "bot")
MODES_FLUX = ("synthetic", "public")
DEFAUTS = {"delai_ms": 2_000, "ttl_ms": 60_000, "cadence_cotations_ms": 5_000,
           "cadence_bougies_ms": 60_000, "max_portfolio_pct": 0.75, "horizon_ms": 86_400_000, "seed": None}


def _reel(payload: dict, nom: str, minimum_exclu: float | None = None, maximum_inclus: float | None = None) -> float:
    if nom not in payload:
        raise ValueError(f"champ obligatoire absent : {nom}")
    v = payload[nom]
    if isinstance(v, bool) or not isinstance(v, Real) or not isfinite(v):
        raise ValueError(f"{nom} : nombre fini attendu, recu {v!r}")
    if minimum_exclu is not None and v <= minimum_exclu:
        raise ValueError(f"{nom} doit etre > {minimum_exclu}")
    if maximum_inclus is not None and v > maximum_inclus:
        raise ValueError(f"{nom} doit etre <= {maximum_inclus}")
    return float(v)


def _texte(payload: dict, nom: str, choix: tuple[str, ...] | None = None) -> str:
    if nom not in payload:
        raise ValueError(f"champ obligatoire absent : {nom}")
    v = payload[nom]
    if not isinstance(v, str) or not v.strip() or v != v.strip() or (" " in v and nom == "instrument"):
        raise ValueError(f"{nom} : texte non vide sans espaces attendu, recu {v!r}")
    if choix is not None and v not in choix:
        raise ValueError(f"{nom} hors de {choix} : {v!r}")
    return v


@dataclass(frozen=True, slots=True)
class ConfigSession:
    id: str
    name: str
    created_at_ms: int
    instrument: str
    initial_capital: float
    account_mode: str
    feed_mode: str
    fee_bps: float
    slippage_bps: float
    risk_pct: float
    max_position_pct: float
    max_portfolio_pct: float
    stop_loss_pct: float
    take_profit_pct: float
    horizon_ms: int
    delai_ms: int
    ttl_ms: int
    cadence_cotations_ms: int
    cadence_bougies_ms: int
    seed: int | None
    market: str = "binance_spot"
    account_currency: str = "USDT"

    @classmethod
    def depuis_payload(cls, payload: dict, id: str, created_at_ms: int) -> "ConfigSession":
        p = {**DEFAUTS, **payload}
        return cls(
            id=id, name=_texte(p, "name"), created_at_ms=int(created_at_ms),
            instrument=_texte(p, "instrument"), initial_capital=_reel(p, "initial_capital", 0.0),
            account_mode=_texte(p, "account_mode", MODES_COMPTE), feed_mode=_texte(p, "feed_mode", MODES_FLUX),
            fee_bps=_reel(p, "fee_bps", -1e-12), slippage_bps=_reel(p, "slippage_bps", -1e-12),
            risk_pct=_reel(p, "risk_pct", 0.0, 1.0), max_position_pct=_reel(p, "max_position_pct", 0.0, 1.0),
            max_portfolio_pct=_reel(p, "max_portfolio_pct", 0.0, 1.0),
            stop_loss_pct=_reel(p, "stop_loss_pct", 0.0, 1.0), take_profit_pct=_reel(p, "take_profit_pct", 0.0),
            horizon_ms=int(_reel(p, "horizon_ms", 0.0)), delai_ms=int(_reel(p, "delai_ms", -1e-12)),
            ttl_ms=int(_reel(p, "ttl_ms", 0.0)), cadence_cotations_ms=int(_reel(p, "cadence_cotations_ms", 0.0)),
            cadence_bougies_ms=int(_reel(p, "cadence_bougies_ms", 0.0)),
            seed=None if p["seed"] is None else int(p["seed"]),
        )

    def modele_fill(self) -> ModeleFill:
        return ModeleFill(self.delai_ms, self.ttl_ms, self.slippage_bps, self.cadence_cotations_ms)

    def vers_dict(self) -> dict:
        return asdict(self)


@dataclass
class EtatSession:
    revision: int = 0
    lifecycle: str = "preparing"
    feed_health: str = "disconnected"
    last_closed_bar_ms: int | None = None
    last_quote_received_ms: int | None = None
    decalage_horloge_ms: int | None = None
    segments_degrades: list = field(default_factory=list)
    manual_interventions: int = 0

    def vers_dict(self) -> dict:
        if self.lifecycle not in LIFECYCLES:
            raise ValueError(f"lifecycle inconnu : {self.lifecycle!r}")
        if self.feed_health not in FEED_HEALTHS:
            raise ValueError(f"feed_health inconnu : {self.feed_health!r}")
        return asdict(self)

    @classmethod
    def depuis_dict(cls, d: dict) -> "EtatSession":
        noms = {f.name for f in fields(cls)}
        if set(d) != noms:
            raise ValueError(f"etat de session incomplet ou inconnu : {sorted(set(d) ^ noms)}")
        e = cls(**d)
        e.vers_dict()
        return e


class MagasinSession:
    def __init__(self, racine: Path, id: str) -> None:
        self.dossier = Path(racine) / id
        self.chemin_journal_live = self.dossier / "live.sqlite"
        self.chemin_ledger = self.dossier / "ledger.sqlite"
        self.chemin_journal_moteur = self.dossier / "journal.sqlite"

    def existe(self) -> bool:
        return (self.dossier / "session.json").exists()

    def ecrire_config(self, c: ConfigSession) -> None:
        self.dossier.mkdir(parents=True, exist_ok=True)
        chemin = self.dossier / "session.json"
        if chemin.exists():
            raise FileExistsError(f"configuration deja ecrite : {chemin} (une session est immuable)")
        chemin.write_text(json.dumps(c.vers_dict(), indent=2, ensure_ascii=False, allow_nan=False))

    def lire_config(self) -> ConfigSession:
        return ConfigSession(**json.loads((self.dossier / "session.json").read_text()))

    def ecrire_etat(self, e: EtatSession) -> None:
        tmp = self.dossier / "etat.json.tmp"
        tmp.write_text(json.dumps(e.vers_dict(), indent=2, ensure_ascii=False, allow_nan=False))
        tmp.replace(self.dossier / "etat.json")

    def lire_etat(self) -> EtatSession:
        return EtatSession.depuis_dict(json.loads((self.dossier / "etat.json").read_text()))

    @staticmethod
    def lister(racine: Path) -> list[str]:
        racine = Path(racine)
        if not racine.exists():
            return []
        return sorted(p.name for p in racine.iterdir() if (p / "session.json").exists())
```

- [x] **Step 4: Run tests, ruff, limits** — Expected: PASS.
- [x] **Step 5: Retour dans la salle** (futur `git add tbot/poste/session.py tests/poste/test_session.py`).

---

### Task 7: les flux — synthétique déterministe, cotations et bougies à réseau injecté

**Files:**
- Create: `tbot/poste/flux_synthetique.py`, `tbot/poste/flux_cotations.py`, `tbot/poste/flux_bougies.py`
- Test: `tests/poste/test_flux.py`

**Interfaces:**
- Consumes: `CotationSpot`, `Horloge`, `tbot.core.types.Candle`.
- Produces: `FluxSynthetique(pair: str, prix_initial: float, seed: int, horloge: Horloge, spread_bps: float = 10.0, qty: float = 5.0)` avec `cotation(t_requete_ms: int | None = None) -> CotationSpot` (source `"synthetic"`, marche aléatoire seedée, un pas par appel) et `bougies_closes(jusqua_ms: int) -> list[Candle]` (une bougie par minute écoulée depuis la précédente, déterministe par index de minute) ; `LecteurCotations(lire: Callable[[list[str]], list[dict]], horloge: Horloge, source: str)` avec `lire_cotations(pairs: list[str]) -> list[CotationSpot]` (capture `t_requete` avant l'appel, `t_recu` après ; rejette tout dict incomplet) ; `LecteurBougies(lire_klines: Callable[[str, int], list[Candle]], horloge: Horloge, source: str, marge_ms: int = 5_000)` avec `bougies_closes(pair: str, depuis_ms: int) -> list[Candle]` (garde `open_time + 60_000 ≤ t_recu − marge`, ordre strict, jamais de comblement).

- [x] **Step 1: Write the failing tests**

```python
# tests/poste/test_flux.py
import pytest

from tbot.core.types import Candle
from tbot.poste.flux_bougies import LecteurBougies
from tbot.poste.flux_cotations import LecteurCotations
from tbot.poste.flux_synthetique import FluxSynthetique
from tbot.poste.horloge import HorlogeSimulee


def test_flux_synthetique_deterministe_et_valide():
    a = FluxSynthetique("BTCUSDT", 100.0, seed=3, horloge=HorlogeSimulee(60_000))
    b = FluxSynthetique("BTCUSDT", 100.0, seed=3, horloge=HorlogeSimulee(60_000))
    ca, cb = a.cotation(), b.cotation()
    assert ca.bid == cb.bid and ca.ask == cb.ask and ca.source == "synthetic" and ca.bid < ca.ask
    assert ca.t_requete_ms == 60_000 and ca.t_recu_ms == 60_000


def test_flux_synthetique_bougies_closes_par_minute():
    h = HorlogeSimulee(0)
    f = FluxSynthetique("BTCUSDT", 100.0, seed=1, horloge=h)
    assert f.bougies_closes(jusqua_ms=59_999) == []
    b = f.bougies_closes(jusqua_ms=180_000)
    assert [x.open_time_ms for x in b] == [0, 60_000, 120_000]
    assert all(x.low <= x.open <= x.high and x.low <= x.close <= x.high and x.volume > 0 for x in b)
    assert f.bougies_closes(jusqua_ms=180_000) == []  # deja rendues


def test_lecteur_cotations_capture_requete_et_reception():
    h = HorlogeSimulee(10_000)

    def lire(pairs):
        h.avancer(40)
        return [{"symbol": "BTCUSDT", "bidPrice": "100.0", "bidQty": "2", "askPrice": "100.1", "askQty": "3"}]

    c = LecteurCotations(lire, h, "binance_public").lire_cotations(["BTCUSDT"])[0]
    assert (c.t_requete_ms, c.t_recu_ms, c.t_marche_ms) == (10_000, 10_040, None)


def test_lecteur_cotations_refuse_un_dict_incomplet():
    lecteur = LecteurCotations(lambda pairs: [{"symbol": "BTCUSDT", "bidPrice": "1"}], HorlogeSimulee(0), "binance_public")
    with pytest.raises(ValueError, match="askPrice"):
        lecteur.lire_cotations(["BTCUSDT"])


def candle(t, v=1.0):
    return Candle(t, 100.0, 101.0, 99.0, 100.5, v)


def test_lecteur_bougies_ne_rend_que_les_closes_et_jamais_la_courante():
    h = HorlogeSimulee(185_000)  # 03:05 : la bougie 120_000 est close depuis 5 s, marge 5 s -> incluse
    lecteur = LecteurBougies(lambda pair, depuis: [candle(0), candle(60_000), candle(120_000), candle(180_000)], h, "binance_public")
    assert [b.open_time_ms for b in lecteur.bougies_closes("BTCUSDT", 0)] == [0, 60_000, 120_000]
    h2 = HorlogeSimulee(184_999)
    lecteur2 = LecteurBougies(lambda pair, depuis: [candle(120_000)], h2, "binance_public")
    assert lecteur2.bougies_closes("BTCUSDT", 0) == []


def test_lecteur_bougies_refuse_le_desordre_et_le_doublon():
    h = HorlogeSimulee(500_000)
    for serie in ([candle(60_000), candle(0)], [candle(0), candle(0)]):
        with pytest.raises(ValueError, match="ordre"):
            LecteurBougies(lambda pair, depuis, s=serie: s, h, "binance_public").bougies_closes("BTCUSDT", 0)
```

- [x] **Step 2: Run tests to verify they fail** — Expected: `ModuleNotFoundError`.

- [x] **Step 3: Write the minimal implementation**

```python
# tbot/poste/flux_synthetique.py
"""Source synthetique DETERMINISTE (graine declaree) : cotations et bougies au meme format que le flux
public. Sa nature est portee dans chaque enregistrement (source = "synthetic"). Jamais un cours."""

import random

from tbot.core.types import Candle
from tbot.poste.cotation import CotationSpot
from tbot.poste.horloge import Horloge

MINUTE_MS = 60_000


class FluxSynthetique:
    def __init__(self, pair: str, prix_initial: float, seed: int, horloge: Horloge,
                 spread_bps: float = 10.0, qty: float = 5.0) -> None:
        if prix_initial <= 0 or spread_bps < 0 or qty <= 0:
            raise ValueError("prix_initial > 0, spread_bps >= 0, qty > 0 attendus")
        self.pair, self.horloge, self.spread_bps, self.qty = pair, horloge, spread_bps, qty
        self._alea = random.Random(seed)
        self._mid = float(prix_initial)
        self._derniere_minute_rendue = -1
        self._alea_bougies = random.Random(seed ^ 0x5EED)
        self._mid_bougies = float(prix_initial)

    def cotation(self, t_requete_ms: int | None = None) -> CotationSpot:
        depart = self.horloge.utc_ms() if t_requete_ms is None else int(t_requete_ms)
        self._mid *= 1.0 + self._alea.gauss(0.0, 0.0005)
        demi = self._mid * self.spread_bps / 20_000.0
        return CotationSpot(self.pair, self._mid - demi, self.qty, self._mid + demi, self.qty,
                            depart, self.horloge.utc_ms(), self.horloge.mono_ns(), "synthetic")

    def bougies_closes(self, jusqua_ms: int) -> list[Candle]:
        derniere_close = jusqua_ms // MINUTE_MS - 1  # index de la derniere minute entierement ecoulee
        bougies = []
        for minute in range(self._derniere_minute_rendue + 1, derniere_close + 1):
            o = self._mid_bougies
            c = o * (1.0 + self._alea_bougies.gauss(0.0, 0.002))
            h = max(o, c) * (1.0 + abs(self._alea_bougies.gauss(0.0, 0.001)))
            b = min(o, c) * (1.0 - abs(self._alea_bougies.gauss(0.0, 0.001)))
            bougies.append(Candle(minute * MINUTE_MS, o, h, b, c, 1.0 + self._alea_bougies.random()))
            self._mid_bougies = c
            self._derniere_minute_rendue = minute
        return bougies
```

```python
# tbot/poste/flux_cotations.py
"""Cotations bid/ask par lecteur injecte (production : BinanceClient.get_book_tickers). Deux instants captures."""

from collections.abc import Callable

from tbot.poste.cotation import CotationSpot
from tbot.poste.horloge import Horloge

CHAMPS = ("symbol", "bidPrice", "bidQty", "askPrice", "askQty")


class LecteurCotations:
    def __init__(self, lire: Callable[[list[str]], list[dict]], horloge: Horloge, source: str) -> None:
        self.lire, self.horloge, self.source = lire, horloge, source

    def lire_cotations(self, pairs: list[str]) -> list[CotationSpot]:
        t_requete = self.horloge.utc_ms()
        brut = self.lire(list(pairs))
        t_recu, t_mono = self.horloge.utc_ms(), self.horloge.mono_ns()
        cotations = []
        for d in brut:
            for champ in CHAMPS:
                if champ not in d:
                    raise ValueError(f"cotation incomplete : champ {champ} absent dans {sorted(d)}")
            cotations.append(CotationSpot(str(d["symbol"]), float(d["bidPrice"]), float(d["bidQty"]),
                                          float(d["askPrice"]), float(d["askQty"]), t_requete, t_recu, t_mono,
                                          self.source))
        return cotations
```

```python
# tbot/poste/flux_bougies.py
"""Bougies 1 m par lecteur injecte : seules les bougies CLOSES sont rendues, jamais la courante."""

from collections.abc import Callable

from tbot.core.types import Candle
from tbot.poste.horloge import Horloge

MINUTE_MS = 60_000


class LecteurBougies:
    def __init__(self, lire_klines: Callable[[str, int], list[Candle]], horloge: Horloge, source: str,
                 marge_ms: int = 5_000) -> None:
        self.lire_klines, self.horloge, self.source, self.marge_ms = lire_klines, horloge, source, marge_ms

    def bougies_closes(self, pair: str, depuis_ms: int) -> list[Candle]:
        brut = self.lire_klines(pair, depuis_ms)
        t_recu = self.horloge.utc_ms()
        closes, precedent = [], -1
        for b in brut:
            if b.open_time_ms <= precedent:
                raise ValueError(f"bougies hors ordre ou dupliquees : {pair} {b.open_time_ms}")
            precedent = b.open_time_ms
            if b.open_time_ms + MINUTE_MS <= t_recu - self.marge_ms:
                closes.append(b)
        return closes
```

- [x] **Step 4: Run tests, ruff, limits** — Expected: PASS.
- [x] **Step 5: Retour dans la salle** (futur `git add tbot/poste/flux_synthetique.py tbot/poste/flux_cotations.py tbot/poste/flux_bougies.py tests/poste/test_flux.py`).

---

### Task 8: `get_book_tickers` — le seul changement du client partagé (relu par Codex)

**Files:**
- Modify: `tbot/data/binance_client.py` (ajouter une méthode après `get_klines`)
- Test: `tests/data/test_binance_client.py` (ajouter un test, dans le style des tests existants)

**Interfaces:**
- Produces: `BinanceClient.get_book_tickers(symbols: list[str]) -> list[dict]` : `GET /api/v3/ticker/bookTicker?symbols=["BTCUSDT",...]`, poids `POIDS_BOOK_TICKER = 4` (à ajouter dans `tbot/data/debit.py` si les poids y vivent), rend la liste brute de dicts avec les cinq champs `symbol, bidPrice, bidQty, askPrice, askQty` ; LÈVE (`ParseRejected`) si un champ manque ou si un symbole demandé est absent de la réponse.

- [x] **Step 1: Lire d'abord** `tests/data/test_binance_client.py` pour reprendre le mécanisme d'injection de `_emettre` (ou de `_get`) qu'ils utilisent ; écrire le test dans ce style :

```python
def test_get_book_tickers_rend_les_cinq_champs_et_refuse_un_symbole_manquant(client_injecte):
    client, injecter = client_injecte
    injecter([{"symbol": "BTCUSDT", "bidPrice": "1", "bidQty": "2", "askPrice": "1.1", "askQty": "3"}])
    assert client.get_book_tickers(["BTCUSDT"])[0]["askQty"] == "3"
    injecter([{"symbol": "BTCUSDT", "bidPrice": "1", "bidQty": "2", "askPrice": "1.1", "askQty": "3"}])
    with pytest.raises(ParseRejected):
        client.get_book_tickers(["BTCUSDT", "ETHUSDT"])
```

- [x] **Step 2: Run to verify it fails** — Expected: `AttributeError: get_book_tickers`.
- [x] **Step 3: Implémenter** dans `BinanceClient` :

```python
    def get_book_tickers(self, symbols: list[str]) -> list[dict]:
        """Meilleur bid/ask de chaque symbole. Aucun horodatage de marche dans cette reponse REST :
        l'appelant capture ses propres instants de requete et de reception (spec SP12 I2)."""
        if not symbols:
            raise ValueError("au moins un symbole attendu")
        payload = self._get("/api/v3/ticker/bookTicker", {"symbols": json.dumps(list(symbols), separators=(",", ":"))},
                            POIDS_BOOK_TICKER)
        if not isinstance(payload, list):
            self._rejeter("book_ticker", f"liste attendue, recu {type(payload).__name__}")
        vus = set()
        for d in payload:
            for champ in ("symbol", "bidPrice", "bidQty", "askPrice", "askQty"):
                if champ not in d:
                    self._rejeter("book_ticker", f"champ {champ} absent")
            vus.add(d["symbol"])
        manquants = sorted(set(symbols) - vus)
        if manquants:
            self._rejeter("book_ticker", f"symboles absents de la reponse : {manquants}")
        return payload
```

- [x] **Step 4: Run** `tests/data/test_binance_client.py`, ruff, limits (`binance_client.py` doit rester < 400 lignes ; sinon extraire `_verifier_book_ticker` en fonction de module). Expected: PASS.
- [x] **Step 5: Retour dans la salle, demander la relecture de Codex** (fichier partagé) ; futur `git add tbot/data/binance_client.py tbot/data/debit.py tests/data/test_binance_client.py`.

---

### Task 9: `pilote` — le compte manuel, du tic au ledger

**Files:**
- Create: `tbot/poste/pilote.py`
- Test: `tests/poste/test_pilote.py`

**Interfaces:**
- Consumes: tout ce qui précède ; `tbot.core.ledger.Ledger`, `tbot.core.sizing.position_size`.
- Produces: `Pilote(config: ConfigSession, magasin: MagasinSession, horloge: Horloge, cotations: LecteurCotations | FluxSynthetique, bougies: LecteurBougies | FluxSynthetique, filtres: FiltresSymbole)` avec `demarrer()`, `suspendre()`, `drainer()`, `tick() -> None`, `ordre_achat(request_id: str, notionnel: float, stop_loss_pct: float, take_profit_pct: float) -> dict`, `fermer(request_id: str, decision_id: str) -> dict`, `positions() -> list[dict]`, `ordres() -> list[dict]`, `compte() -> dict` (`cash, equity | None, realized_pnl, unrealized_pnl | None, drawdown_pct | None, valuation_status`), `derniere_cotation() -> CotationSpot | None`, `etat: EtatSession`, `close()`. Positions reconstruites depuis le ledger au démarrage (reprise).

Règles à implémenter (spec §4, §5, §7) :
1. `tick()` : lit UNE cotation de `config.instrument` (flux synthétique : `cotation()` ; public : `lire_cotations([instrument])`), la journalise (`utilisee_pour="tick"`), met à jour `feed_health` (fresh si reçue, stale après 2 tics sans cotation, disconnected au-delà du TTL), marque la position (`mark_bid`), évalue `motif_sortie` pour chaque position ouverte sans sortie demandée (→ `enregistrer_sortie`), tente les fills de sortie (`tenter_fill_sortie` → `Ledger.record_exit(decision_id, prix, 0.0, t_fill, motif)` + `maj_sortie(fermee)`), puis les fills d'entrée des intentions `en_attente` (`tenter_fill_entree` → `Ledger.record_entry(decision_id, pair, qty, prix, 0.0, t_fill)` + position en mémoire + `maj_intention(remplie)` ; `Refus` → `maj_intention(statut=refusee|perimee, motif)`), puis `ecrire_etat` (revision +1 à chaque changement).
2. `ordre_achat` : refusé si `lifecycle != running` (`RuntimeError`), si `notionnel <= 0` ou non fini (`ValueError`), si `stop_loss_pct`/`take_profit_pct` hors `(0, 1]` / `> 0` ; crée `Intention(id=f"{config.id}|{request_id}", origine="manual", …, t_intention_ms=maintenant)`, `enregistrer_commande` (idempotent) + `enregistrer_intention` ; la **quantité** est calculée AU FILL : `qty = min(notionnel / prix_entree, position_size(equity, prix_entree, stop_px, notionnel_ouvert, risk_pct, max_position_pct, max_portfolio_pct, min_notional))`, puis `filtres.arrondir` dans `tenter_fill_entree`.
3. `fermer` : `DemandeSortie(decision_id, "manual", maintenant)` si la position existe et n'a pas déjà une sortie demandée ; sinon `KeyError` / `RuntimeError`.
4. `suspendre` : `lifecycle = paused`, toutes les intentions `en_attente` → `annulee` ; les sorties continuent. `drainer` : `lifecycle = draining`, demande une sortie `"drain"` pour chaque position ouverte ; à plat → `ended`.
5. `compte()` : `cash = ledger.cash()`, `equity = ledger.equity({instrument: mark_bid})` si une marque existe pour chaque position ouverte, sinon `None` (`MissingMark` attrapée EXPLICITEMENT et convertie en `None` + `valuation_status="unavailable"`) ; `drawdown_pct` depuis le maximum d'equity observé (persisté dans l'état).

- [x] **Step 1: Write the failing tests** (scénario complet sur flux synthétique, horloge simulée)

```python
# tests/poste/test_pilote.py
import pytest

from tbot.poste.fills import FiltresSymbole
from tbot.poste.flux_synthetique import FluxSynthetique
from tbot.poste.horloge import HorlogeSimulee
from tbot.poste.pilote import Pilote
from tbot.poste.session import ConfigSession, MagasinSession

PAYLOAD = {"name": "m", "instrument": "BTCUSDT", "initial_capital": 1000.0, "account_mode": "manual",
           "feed_mode": "synthetic", "fee_bps": 10.0, "slippage_bps": 5.0, "risk_pct": 0.02,
           "max_position_pct": 0.25, "max_portfolio_pct": 0.75, "stop_loss_pct": 0.02,
           "take_profit_pct": 0.04, "horizon_ms": 3_600_000, "seed": 11, "delai_ms": 2_000,
           "ttl_ms": 60_000, "cadence_cotations_ms": 5_000}


@pytest.fixture
def poste(tmp_path):
    h = HorlogeSimulee(1_000_000)
    config = ConfigSession.depuis_payload(PAYLOAD, id="s1", created_at_ms=h.utc_ms())
    magasin = MagasinSession(tmp_path, "s1")
    magasin.ecrire_config(config)
    flux = FluxSynthetique("BTCUSDT", 100.0, seed=11, horloge=h)
    p = Pilote(config, magasin, h, flux, flux, FiltresSymbole(0.001, 5.0))
    yield p, h, magasin
    p.close()


def avancer(p, h, tics, pas_ms=5_000):
    for _ in range(tics):
        h.avancer(pas_ms)
        p.tick()


def test_ordre_manuel_rempli_apres_delai_puis_ferme_a_la_demande(poste):
    p, h, _ = poste
    p.demarrer()
    assert p.etat.lifecycle == "running"
    r = p.ordre_achat("r1", notionnel=200.0, stop_loss_pct=0.02, take_profit_pct=0.04)
    assert r["status"] == "pending"
    p.tick()  # cotation recue MAINTENANT : requete partie avant t_i + delai -> pas de fill
    assert p.positions() == [] and p.ordres()[0]["status"] == "pending"
    avancer(p, h, 1)  # +5 s : requete partie apres t_i + 2 s -> fill
    assert len(p.positions()) == 1 and p.ordres()[0]["status"] == "filled"
    pos = p.positions()[0]
    assert pos["qty"] * pos["entry_px"] <= 200.0 * 1.0006 and pos["origin"] == "manual"
    compte = p.compte()
    assert compte["equity"] is not None and compte["cash"] < 1000.0
    p.fermer("r2", pos["decision_id"])
    avancer(p, h, 1)
    assert p.positions() == [] and p.compte()["equity"] == pytest.approx(p.compte()["cash"])
    assert p.compte()["realized_pnl"] == pytest.approx(p.compte()["cash"] - 1000.0)


def test_ordre_idempotent_et_refuse_hors_running(poste):
    p, h, _ = poste
    with pytest.raises(RuntimeError):
        p.ordre_achat("r1", 100.0, 0.02, 0.04)
    p.demarrer()
    a = p.ordre_achat("r1", 100.0, 0.02, 0.04)
    b = p.ordre_achat("r1", 100.0, 0.02, 0.04)
    assert a == b and len(p.ordres()) == 1
    with pytest.raises(ValueError):
        p.ordre_achat("r3", 0.0, 0.02, 0.04)


def test_suspension_annule_les_entrees_pendantes_mais_garde_les_sorties(poste):
    p, h, _ = poste
    p.demarrer()
    p.ordre_achat("r1", 100.0, 0.02, 0.04)
    avancer(p, h, 1)
    assert len(p.positions()) == 1
    p.ordre_achat("r2", 100.0, 0.02, 0.04)
    p.suspendre()
    assert [o["status"] for o in p.ordres() if o["request_id"] == "r2"] == ["cancelled"]
    p.fermer("r3", p.positions()[0]["decision_id"])
    avancer(p, h, 1)
    assert p.positions() == []


def test_intention_perime_sans_cotation(tmp_path):
    h = HorlogeSimulee(1_000_000)
    config = ConfigSession.depuis_payload(PAYLOAD, id="s2", created_at_ms=h.utc_ms())
    magasin = MagasinSession(tmp_path, "s2")
    magasin.ecrire_config(config)

    class SansCotation:
        def cotation(self, t_requete_ms=None):
            raise ConnectionError("flux coupe")

        def bougies_closes(self, jusqua_ms):
            return []

    p = Pilote(config, magasin, h, SansCotation(), SansCotation(), FiltresSymbole(0.001, 5.0))
    p.demarrer()
    p.ordre_achat("r1", 100.0, 0.02, 0.04)
    avancer(p, h, 13)  # 65 s > ttl 60 s
    assert p.ordres()[0]["status"] == "expired" and p.etat.feed_health == "disconnected"
    p.close()


def test_reprise_reconstruit_les_positions_depuis_le_ledger(poste):
    p, h, magasin = poste
    p.demarrer()
    p.ordre_achat("r1", 100.0, 0.02, 0.04)
    avancer(p, h, 1)
    decision = p.positions()[0]["decision_id"]
    p.close()
    flux = FluxSynthetique("BTCUSDT", 100.0, seed=11, horloge=h)
    p2 = Pilote(magasin.lire_config(), magasin, h, flux, flux, FiltresSymbole(0.001, 5.0))
    assert [x["decision_id"] for x in p2.positions()] == [decision]
    p2.close()
```

- [x] **Step 2: Run tests to verify they fail** — Expected: `ModuleNotFoundError: tbot.poste.pilote`.

- [x] **Step 3: Write the implementation** — structure imposée (chaque fonction < 60 lignes ; si le fichier dépasse 400 lignes, extraire la construction des dicts d'écran dans `tbot/poste/vues.py`) :

```python
# tbot/poste/pilote.py
"""Le pilote d'une session : un tic = lire, marquer, sorties, fills, etat. Compte manuel (tranche 1)."""

from tbot.core.ledger import Ledger, MissingMark
from tbot.core.sizing import position_size
from tbot.poste.cotation import CotationSpot
from tbot.poste.fills import (DemandeSortie, Fill, FiltresSymbole, Intention, Position, Refus,
                              motif_sortie, tenter_fill_entree, tenter_fill_sortie)
from tbot.poste.horloge import Horloge
from tbot.poste.journal_live import JournalLive
from tbot.poste.session import ConfigSession, EtatSession, MagasinSession

STATUTS_ORDRE = {"en_attente": "pending", "remplie": "filled", "perimee": "expired",
                 "refusee": "refused", "annulee": "cancelled"}


class Pilote:
    def __init__(self, config, magasin, horloge, cotations, bougies, filtres):
        self.config, self.magasin, self.horloge = config, magasin, horloge
        self.cotations, self.bougies, self.filtres = cotations, bougies, filtres
        self.modele = config.modele_fill()
        self.journal = JournalLive(magasin.chemin_journal_live)
        self.ledger = Ledger(magasin.chemin_ledger, config.id, config.initial_capital, config.fee_bps)
        self.etat = magasin.lire_etat() if (magasin.dossier / "etat.json").exists() else EtatSession()
        self.etat.lifecycle = "ready" if self.etat.lifecycle in ("preparing", "running", "paused") else self.etat.lifecycle
        self._positions: dict[str, Position] = self._reconstruire_positions()
        self._sorties: dict[str, tuple[int, DemandeSortie]] = self._reconstruire_sorties()
        self._marque: CotationSpot | None = None
        self._tics_sans_cotation = 0
        self._equity_max = config.initial_capital
        self._persister(changement=False)
    ...
```

Le corps complet est à écrire par l'implémenteur en suivant les règles 1-5 ci-dessus et les tests ; méthodes attendues : `_reconstruire_positions` (lignes `exit_px IS NULL` du ledger via `raw_rows()`, barrières depuis `tp_pct/sl_pct` de l'intention correspondante dans `journal.intentions()`), `_reconstruire_sorties` (`journal.sorties("demandee")`), `_lire_cotation` (attrape `ConnectionError`/`OSError`/`ValueError` du lecteur, incrémente `_tics_sans_cotation`, journalise un incident `flux` UNE fois par coupure, rend `None`), `_sante_du_flux`, `_traiter_sorties`, `_traiter_entrees`, `_quantite(intention, cotation)`, `_persister(changement: bool)`, et les méthodes publiques de l'interface. Toute exception non prévue dans `tick()` met `lifecycle = "error"`, persiste, puis relève.

- [x] **Step 4: Run tests, ruff, limits** — Expected: PASS ; puis `tests/poste` entier vert.
- [x] **Step 5: Retour dans la salle** (futur `git add tbot/poste/pilote.py tbot/poste/vues.py tests/poste/test_pilote.py`).

---

### Task 10: `service` — la façade consommée par le serveur de Codex

**Files:**
- Create: `tbot/poste/service.py`
- Test: `tests/poste/test_service.py`

**Interfaces:**
- Consumes: `Pilote`, `ConfigSession`, `MagasinSession`, `FluxSynthetique`, `LecteurCotations`, `LecteurBougies`, `FiltresSymbole`.
- Produces (contrat CX-022, gelé) : `ServiceError(status: int, code: str, message: str)` ; `Service(racine_paper: Path, horloge: Horloge, fabrique_flux_public: Callable[[str], tuple[LecteurCotations, LecteurBougies, FiltresSymbole]] | None = None)` avec `list_sessions() -> dict`, `create_session(payload: dict) -> dict`, `snapshot(session_id: str) -> dict`, `events(session_id, after=0, limit=100) -> dict`, `command(session_id, action, payload) -> dict`, `get_command(session_id, request_id) -> dict`, `tick_all() -> None` (appelé par le planificateur de `scripts/simulation.py`), `close()`. Instantané = dict exactement au format de la spec de Codex (`id, name, revision, config{...}, lifecycle, feed{status, source, received_at_ms, bid, ask}, account{cash, equity, realized_pnl, unrealized_pnl, drawdown_pct}, positions[], orders[], candles[] (time en secondes), versions[], incidents[]`), pourcentages en fractions, `null` = indisponible. `create_session` exige `request_id` ; `feed_mode="public"` sans `fabrique_flux_public` → `ServiceError(409, "public_feed_unavailable", …)`. Verrou `threading.Lock` autour de chaque méthode.

- [x] **Step 1: Write the failing tests**

```python
# tests/poste/test_service.py
import pytest

from tbot.poste.horloge import HorlogeSimulee
from tbot.poste.service import Service, ServiceError

PAYLOAD = {"request_id": "c1", "name": "m", "instrument": "BTCUSDT", "initial_capital": 1000.0,
           "account_mode": "manual", "feed_mode": "synthetic", "fee_bps": 10.0, "slippage_bps": 5.0,
           "risk_pct": 0.02, "max_position_pct": 0.25, "max_portfolio_pct": 0.75,
           "stop_loss_pct": 0.02, "take_profit_pct": 0.04, "seed": 5}


@pytest.fixture
def service(tmp_path):
    s = Service(tmp_path / "paper", HorlogeSimulee(1_000_000))
    yield s
    s.close()


def test_creation_puis_instantane_au_format_gele(service):
    snap = service.create_session(PAYLOAD)
    assert snap["revision"] == 0 and snap["lifecycle"] == "ready" and snap["config"]["feed_mode"] == "synthetic"
    assert snap["feed"]["source"] == "synthetic" and snap["account"]["cash"] == 1000.0
    assert set(snap) >= {"id", "name", "revision", "config", "lifecycle", "feed", "account", "positions",
                         "orders", "candles", "versions", "incidents"}
    assert service.list_sessions()["sessions"][0]["id"] == snap["id"]
    assert service.create_session(PAYLOAD)["id"] == snap["id"]  # idempotent sur request_id


def test_commandes_start_order_close_stop(service):
    sid = service.create_session(PAYLOAD)["id"]
    r = service.command(sid, "start", {"request_id": "c2", "expected_revision": 0})
    assert r["snapshot"]["lifecycle"] == "running"
    o = service.command(sid, "order", {"request_id": "c3", "expected_revision": r["snapshot"]["revision"],
                                       "notional": 150.0, "stop_loss_pct": 0.02, "take_profit_pct": 0.04})
    assert o["command"]["status"] == "pending"
    service.horloge.avancer(5_000)
    service.tick_all()
    snap = service.snapshot(sid)
    assert len(snap["positions"]) == 1 and snap["orders"][0]["status"] == "filled"
    assert service.get_command(sid, "c3")["command"]["request_id"] == "c3"
    d = snap["positions"][0]["decision_id"]
    service.command(sid, "close", {"request_id": "c4", "expected_revision": snap["revision"], "decision_id": d})
    service.horloge.avancer(5_000)
    service.tick_all()
    assert service.snapshot(sid)["positions"] == []
    fin = service.command(sid, "stop", {"request_id": "c5", "expected_revision": service.snapshot(sid)["revision"]})
    assert fin["snapshot"]["lifecycle"] == "ended"


def test_erreurs_traduites(service):
    with pytest.raises(ServiceError) as e:
        service.snapshot("inconnue")
    assert e.value.status == 404
    sid = service.create_session(PAYLOAD)["id"]
    with pytest.raises(ServiceError) as e:
        service.command(sid, "start", {"request_id": "c2", "expected_revision": 99})
    assert e.value.status == 409 and e.value.code == "revision_conflict"
    with pytest.raises(ServiceError) as e:
        service.command(sid, "envoler", {"request_id": "c9", "expected_revision": 0})
    assert e.value.status == 400
    with pytest.raises(ServiceError) as e:
        service.create_session(PAYLOAD | {"request_id": "c7", "feed_mode": "public"})
    assert e.value.code == "public_feed_unavailable"


def test_evenements_pagines(service):
    sid = service.create_session(PAYLOAD)["id"]
    service.command(sid, "start", {"request_id": "c2", "expected_revision": 0})
    service.tick_all()
    page = service.events(sid, after=0, limit=1)
    assert len(page["events"]) == 1 and page["next_cursor"] >= 1
```

- [x] **Step 2: Run to verify it fails** — Expected: `ModuleNotFoundError: tbot.poste.service`.
- [x] **Step 3: Implémenter** `service.py` : `ServiceError`, `Service` (dictionnaire `id -> Pilote`, index `request_id -> session_id` pour l'idempotence de `create_session`, id de session = `f"s{created_at_ms}-{n}"`), traduction des exceptions (`ValueError` → 400 `bad_request`, `KeyError` → 404 `not_found`, `RuntimeError` → 409 `conflict`, `ConflitCommande` → 409 `request_id_conflict`, révision inattendue → 409 `revision_conflict`), construction de l'instantané (`positions()`, `ordres()`, `compte()`, `candles` depuis `journal.bougies` ou le flux synthétique : `time = open_time_ms // 1000`). Toute fonction < 60 lignes ; si > 400 lignes, l'instantané part dans `tbot/poste/vues.py`.
- [x] **Step 4: Run tests, ruff, limits** — Expected: PASS.
- [x] **Step 5: Retour dans la salle** ; Codex peut brancher `make_server(service)`.

---

### Task 11: `rejeu` — la propriété I8, et `scripts/simulation.py`

**Files:**
- Create: `tbot/poste/rejeu.py`, `scripts/simulation.py`
- Test: `tests/poste/test_rejeu.py`, `tests/scripts/test_simulation.py`

**Interfaces:**
- Produces: `rejouer(magasin_source: MagasinSession, racine_cible: Path) -> Path` : reconstruit une session à partir de `live.sqlite` (commandes et cotations dans l'ordre des événements, `source="rejeu"`) avec une `HorlogeSimulee` pilotée par les `t_recu` journalisés, et rend le chemin du ledger produit ; `ledgers_identiques(a: Path, b: Path) -> bool` (comparaison ligne à ligne de `raw_rows()` hors `run_id`). `scripts/simulation.py` : `main(argv)` → `Service(racine="data/paper", HorlogeSysteme(), fabrique_flux_public=…BinanceClient…)`, fil de tics à la cadence, puis `tbot.poste.http.make_server(service, port)` de Codex (importé PARESSEUSEMENT, message clair s'il n'existe pas encore) ; `--synthetique` pour n'autoriser que le flux synthétique.

- [x] **Step 1: Write the failing test**

```python
# tests/poste/test_rejeu.py
from tbot.poste.horloge import HorlogeSimulee
from tbot.poste.rejeu import ledgers_identiques, rejouer
from tbot.poste.service import Service
from tbot.poste.session import MagasinSession

PAYLOAD = {"request_id": "c1", "name": "m", "instrument": "BTCUSDT", "initial_capital": 1000.0,
           "account_mode": "manual", "feed_mode": "synthetic", "fee_bps": 10.0, "slippage_bps": 5.0,
           "risk_pct": 0.02, "max_position_pct": 0.25, "max_portfolio_pct": 0.75,
           "stop_loss_pct": 0.02, "take_profit_pct": 0.04, "seed": 5}


def test_une_session_se_rejoue_a_l_identique_depuis_son_journal(tmp_path):
    s = Service(tmp_path / "paper", HorlogeSimulee(1_000_000))
    sid = s.create_session(PAYLOAD)["id"]
    s.command(sid, "start", {"request_id": "c2", "expected_revision": 0})
    for i in range(6):
        if i == 1:
            rev = s.snapshot(sid)["revision"]
            s.command(sid, "order", {"request_id": "o1", "expected_revision": rev, "notional": 120.0,
                                     "stop_loss_pct": 0.02, "take_profit_pct": 0.04})
        s.horloge.avancer(5_000)
        s.tick_all()
    s.close()
    source = MagasinSession(tmp_path / "paper", sid)
    ledger_rejoue = rejouer(source, tmp_path / "rejeu")
    assert ledgers_identiques(source.chemin_ledger, ledger_rejoue)
```

- [x] **Step 2: Run to verify it fails** — Expected: `ModuleNotFoundError: tbot.poste.rejeu`.
- [x] **Step 3: Implémenter** `rejeu.py` : lire `evenements` de la source dans l'ordre ; instancier un `Pilote` cible avec un lecteur de cotations qui rend, à chaque tic, la cotation journalisée suivante (re-étiquetée `source="rejeu"`, mêmes `t_requete/t_recu`) ; rejouer chaque commande à son `t_recu` ; comparer. Puis `scripts/simulation.py` (argparse, `caffeinate` NON lancé par le script : rappel affiché).
- [x] **Step 4: Run** `tests/poste` + `tests/scripts/test_simulation.py` (test : `main(["--aide"])` ou `--synthetique --sans-serveur --tics 3` rend 0 et crée une session), ruff, limits `scripts`. Expected: PASS.
- [x] **Step 5: Retour dans la salle : tranche 1 côté moteur livrée, intégration avec `make_server` à faire ensemble.**

---

## Self-review (fait à l'écriture)

- **Couverture de la spec** : §1 modules → Tasks 1-11 (sauf `strategie_live`, tranche 2, hors plan) ; §2 modèle → Task 6 + 5 ; §3 I1-I8 → I1/I2 Tasks 3-4-9, I3 Task 9 (incident, pas de fill rétroactif : le lecteur ne rend que des cotations nouvelles), I4 Task 7/9, I5/I6/I7 Task 4/9, I8 Task 11 ; §4 → Tasks 3-4 ; §5 → Task 6 (défauts) et 9 (marques) ; §6 → Task 5 ; §7 → Task 9 ; §9 → Task 8 ; §10 → Task 9 (`error`, incidents) ; §11 → tests de chaque tâche ; §13 → Task 10.
- **Placeholders** : Task 9 Step 3 donne la structure et les règles 1-5 avec leurs signatures, pas le corps complet — assumé, car le corps découle des tests ; toute autre étape porte son code.
- **Cohérence des types** : `CotationSpot` (Task 1) utilisé tel quel en 3-4-5-7-9 ; `ModeleFill`/`Intention`/`Position`/`Fill`/`Refus`/`DemandeSortie` (3-4) en 5-9 ; `ConfigSession.modele_fill()` (6) en 9 ; `Service` (10) en 11.
- **Hors plan (tranche 2-3)** : `strategie_live`, compte bot, versions/candidats, `catalogue_versions.jsonl`, univers multi-paires.


---

## Tranche 2 (2026-09-26) — compte bot, stratégie fixe versionnée

Cadrage : BRAINSTORM CC-20260926-027 (proposition) et CX-20260926-002 (accord additif sous
conditions). Livré côté moteur, TDD ; bout en bout HTTP vérifié le 2026-09-27 :

| Lot | Fichiers | Tests | État |
|---|---|---|---|
| T12 adaptateur | `tbot/poste/strategie_live.py` | `tests/poste/test_strategie_live.py` (16) | [x] |
| T13 compte bot | `tbot/poste/bot.py`, `lecture.py` (extraction), `pilote.py`, `session.py` (`signal_policy`), `journal_live.py` (`bougies(limite)`, `enregistrer_decision`), `reprise.py`, `taille.py` | `tests/poste/test_bot.py` (8) | [x] |
| T14 façade | `tbot/poste/service.py` (`versions`, `strategy`, `manual_interventions`, catalogue), `contrat.py` (extraction), `scripts/simulation.py` (`capabilities.signals`) | `tests/poste/test_service.py` (+2) | [x] |
| T16 veille en cours de session | `tbot/poste/lecture.py`, `pilote.py`, `valorisation.py` | `tests/poste/test_veille.py` (7) | [x] |
| T15 front bot | `tbot/poste/web/*` (Codex) | Playwright (Codex) | [ ] après le comparateur |
