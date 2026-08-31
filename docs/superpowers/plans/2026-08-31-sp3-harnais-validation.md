# SP3 — Le harnais de validation — Plan d'implémentation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Construire l'instrument qui décide si une stratégie a un edge — et qui, contrairement au design initial, ne peut pas délivrer un verdict « passe » sur du bruit.

**Architecture:** Trois briques manquantes sont d'abord ajoutées au moteur existant (sorties sur barrière, isolation par fold, unicité des identifiants), puis un paquet `tbot.validation` porte le walk-forward purgé, le block bootstrap par jour × section transversale, les quatre baselines et le test de Romano-Wolf. Aucune stratégie n'est écrite : SP3 livre l'instrument et les lignes de référence.

**Tech Stack:** Python 3.13 (homebrew), pandas, numpy, pyarrow, pytest, ruff. Parquet pour le marché, SQLite pour les ledgers et journaux.

**Spec:** `docs/specs/2026-08-31-sp3-harnais-validation-design.md`
**Spec parente:** `docs/specs/2026-08-30-tbot-laboratoire-design.md`

## Global Constraints

- **Interpréteur : `/opt/homebrew/bin/python3.13`** via le venv du projet. Jamais `python3` du système (3.14, magasin OpenSSL vide).
- **Zéro `except: pass`** sous toutes ses formes ; `tools/check_limits.py` détecte aussi `...` et les chaînes inertes.
- **Aucun fichier > 400 lignes, aucune fonction > 60 lignes.** Graphe de dépendances acyclique.
- **Une donnée absente n'est pas additionnable** : aucun `or 0.0`, `or 0`, aucune substitution d'une valeur plausible.
- **Fail-closed sans interrupteur configurable.**
- **Jamais d'arrondi à l'écriture** d'une valeur numérique.
- **Un seul endroit calcule un coût** (`costs.round_trip_cost`), **un seul un PnL** (`ledger.pnl_net`), **un seul une taille** (`sizing.position_size`).
- **Frais de référence : 10 bps par côté.** Plancher de coût aller-retour : **0,27 %**.
- **TDD strict** : test d'abord, échec confirmé, implémentation, succès, commit.
- **`git add` avec des chemins explicites, jamais `git add -A`.**
- `ruff check tbot tests tools scripts` vert, `python tools/check_limits.py tbot` et `... scripts` à `0 violation(s)`.

**Commandes de référence**

```bash
source .venv/bin/activate
pytest -q                                  # suite complète (257 tests à l'entrée de SP3)
ruff check tbot tests tools scripts
python tools/check_limits.py tbot && python tools/check_limits.py scripts
```

---

## File Structure

| Fichier | Responsabilité |
|---|---|
| `tbot/core/types.py` | *modifié* — `Candle` gagne `slots=True` |
| `tbot/core/ledger.py` | *modifié* — le notionnel est stocké, sans quoi la normalisation du verdict est incalculable |
| `tbot/data/integrity.py` | *modifié* — une bougie sans transaction est une bougie absente |
| `tbot/data/volume.py` | **nouveau** — volume quote journalier, une requête par paire |
| `tbot/data/universe.py` | *modifié* — sélection par fold sur le volume du train |
| `tbot/engine/barrieres.py` | **nouveau** — `Barrieres`, évaluation intrabarre, priorité au SL |
| `tbot/engine/replay.py` | *modifié* — barrières, fill à `open[i+1]`, identifiants portant la variante |
| `tbot/engine/journal.py` | *modifié* — index unique, commits batchés |
| `tbot/validation/folds.py` | **nouveau** — walk-forward purgé, embargo par variante, tranche de réserve |
| `tbot/validation/bootstrap.py` | **nouveau** — bloc = jour × section transversale, test de couverture |
| `tbot/validation/jackknife.py` | **nouveau** — jackknife de bloc, remplace le test de concentration |
| `tbot/validation/romano_wolf.py` | **nouveau** — Reality Check pas-à-pas |
| `tbot/validation/baselines.py` | **nouveau** — les quatre lignes de référence |
| `tbot/validation/registre.py` | **nouveau** — registre append-only du budget de multiplicité |
| `tbot/validation/campagne.py` | **nouveau** — orchestration, déclaration ex ante |
| `scripts/parametriser_grille.py` | **nouveau** — la passe de mesure qui gèle la grille |
| `scripts/lancer_campagne.py` | **nouveau** — le lanceur |

---

# LOT A — Les trois briques manquantes du moteur

## Task 1 : Le notionnel dans le ledger, et `slots` sur `Candle`

**Files:**
- Modify: `tbot/core/types.py`, `tbot/core/ledger.py`
- Test: `tests/core/test_ledger.py`, `tests/core/test_types.py`

**Interfaces:**
- Consumes: `Candle`, `Ledger.record_entry`
- Produces: `Ledger.notional_deploye() -> float` ; colonne `notional` dans la table `trades`

Le §6.3 de la spec l'établit : le `Ledger` ne stocke **aucun notionnel**, donc la normalisation du verdict — exigée pour comparer une stratégie qui déploie 25 % du capital à un buy-and-hold qui en déploie 100 % — n'est pas calculable. Et `slots=True` sur `Candle` ne rend que 8,8 % de mémoire, mais il est gratuit.

- [ ] **Step 1: Écrire les tests qui échouent**

Ajouter à `tests/core/test_ledger.py` :

```python
def test_le_notionnel_est_stocke_a_l_entree(tmp_path):
    """Sans lui, comparer une strategie a 25 % d'exposition a un B&H a 100 %
    est impossible : le verdict doit etre rendu en % du notionnel deploye."""
    led = make_ledger(tmp_path)
    led.record_entry("d1", "BTC/USDT", qty=2.0, entry_px=50.0, spread_bps=0.0, ts_ms=1)
    assert led.raw_rows()[0]["notional"] == pytest.approx(100.0)


def test_le_notionnel_deploye_cumule_les_entrees(tmp_path):
    led = make_ledger(tmp_path)
    led.record_entry("d1", "BTC/USDT", qty=2.0, entry_px=50.0, spread_bps=0.0, ts_ms=1)
    led.record_entry("d2", "ETH/USDT", qty=1.0, entry_px=30.0, spread_bps=0.0, ts_ms=2)
    assert led.notional_deploye() == pytest.approx(130.0)


def test_notional_deploye_vaut_zero_sur_un_ledger_vide(tmp_path):
    assert make_ledger(tmp_path).notional_deploye() == 0.0
```

Ajouter à `tests/core/test_types.py` :

```python
def test_candle_utilise_des_slots():
    """1,04 M objets par paire : 8,8 % de memoire, et c'est gratuit."""
    c = Candle(open_time_ms=1, open=1.0, high=2.0, low=0.5, close=1.5, volume=10.0)
    assert not hasattr(c, "__dict__")
```

- [ ] **Step 2: Vérifier l'échec**

Run: `pytest tests/core/test_ledger.py::test_le_notionnel_est_stocke_a_l_entree tests/core/test_types.py::test_candle_utilise_des_slots -q`
Attendu : les deux échouent — `KeyError: 'notional'` et `AttributeError` absent.

- [ ] **Step 3: Implémenter**

Dans `tbot/core/types.py`, remplacer le décorateur de `Candle` :

```python
@dataclass(frozen=True, slots=True)
class Candle:
```

Dans `tbot/core/ledger.py`, ajouter la colonne au `SCHEMA` (après `entry_px REAL NOT NULL,`) :

```sql
    notional      REAL    NOT NULL,
```

Renseigner la colonne dans `record_entry` — le notionnel est `qty * entry_px`, prix de référence hors frais et hors spread, pour que la comparaison avec le buy-and-hold porte sur la même base. Puis ajouter :

```python
    def notional_deploye(self) -> float:
        """Somme des notionnels engages. Base de normalisation du verdict.

        Une strategie qui deploie 25 % du capital et un buy-and-hold qui en
        deploie 100 % ne sont comparables qu'en pourcentage de cette base.
        """
        row = self.conn.execute(
            "SELECT COALESCE(SUM(notional), 0.0) AS s FROM trades WHERE run_id=?",
            (self.run_id,),
        ).fetchone()
        return float(row["s"])
```

- [ ] **Step 4: Vérifier que tout passe**

Run: `pytest -q`
Attendu : la suite complète est verte. Si un test existant casse parce qu'il construit un `Ledger` sur une base préexistante sans la colonne, c'est attendu — les bases de test sont créées à la volée dans `tmp_path`.

- [ ] **Step 5: Commit**

```bash
git add tbot/core/types.py tbot/core/ledger.py tests/core/test_ledger.py tests/core/test_types.py
git commit -m "feat(core): stocker le notionnel deploye, slots sur Candle"
```

---

## Task 2 : Une bougie sans transaction est une bougie absente

**Files:**
- Modify: `tbot/data/integrity.py`
- Test: `tests/data/test_integrity.py`

**Interfaces:**
- Consumes: `Candle`, `INTERVALLE_MS`
- Produces: `segmenter` coupe sur les bougies à volume nul ; `DataQualityReport.taux_bougies_mortes: float` ; `raise_if_unusable(..., max_taux_mort: float = 0.05)`

**16,73 %** des 60,9 M de bougies téléchargées ont `volume == 0` — BNT 47,44 %, ARK 39,77 % — par séries allant jusqu'à **79 minutes consécutives**, et `segmenter` en détecte **zéro** : 60 segments pour 60 paires. C'est le mécanisme de la position TUT tenue 21,7 jours sans une cotation, reproduit à l'échelle de l'heure. Une bougie sans transaction n'est pas une observation de marché : c'est l'absence d'observation, avec un prix reporté.

- [ ] **Step 1: Écrire les tests qui échouent**

```python
def test_une_bougie_sans_transaction_coupe_le_segment():
    """16,73 % des bougies reelles ont volume == 0, par series de 79 minutes.
    Les traiter comme des observations, c'est rejouer TUT/USDT a l'heure."""
    vivantes = serie(30)
    morte = Candle(open_time_ms=30 * INTERVALLE_MS, open=1.0, high=1.0,
                   low=1.0, close=1.0, volume=0.0)
    suite = [
        Candle(open_time_ms=(31 + i) * INTERVALLE_MS, open=1.0, high=1.0,
               low=1.0, close=1.0, volume=1.0)
        for i in range(30)
    ]
    segs = segmenter("BTC/USDT", vivantes + [morte] + suite, min_longueur=10)
    assert len(segs) == 2
    assert all(b.volume > 0 for s in segs for b in s.bougies)


def test_une_bougie_morte_isolee_ne_produit_pas_de_segment_d_une_bougie():
    morte = Candle(open_time_ms=0, open=1.0, high=1.0, low=1.0, close=1.0, volume=0.0)
    assert segmenter("BTC/USDT", [morte], min_longueur=1) == []


def test_le_taux_de_bougies_mortes_est_remonte():
    vivantes = serie(90)
    mortes = [
        Candle(open_time_ms=(90 + i) * INTERVALLE_MS, open=1.0, high=1.0,
               low=1.0, close=1.0, volume=0.0)
        for i in range(10)
    ]
    bougies = vivantes + mortes
    r = analyser("BTC/USDT", bougies, segmenter("BTC/USDT", bougies, min_longueur=10))
    assert r.taux_bougies_mortes == pytest.approx(0.10)


def test_un_taux_de_bougies_mortes_excessif_bloque():
    """BNT est a 47,44 % : la paire est inexploitable, pas juste bruitee."""
    r = DataQualityReport(
        pair="BNT/USDT", n_bougies=1000, n_segments=5, heures_continues=20000.0,
        couverture=1.0, jours_distincts=700, n_doublons=0,
        plus_long_segment_minutes=50000.0, taux_bougies_mortes=0.4744,
    )
    with pytest.raises(UnusableData, match="bougies sans transaction"):
        r.raise_if_unusable(min_heures=0.0, min_jours=0, max_taux_mort=0.05)
```

- [ ] **Step 2: Vérifier l'échec**

Run: `pytest tests/data/test_integrity.py -q -k "morte or mortes"`
Attendu : échecs — `segmenter` ne coupe pas, `DataQualityReport` n'a pas le champ.

- [ ] **Step 3: Implémenter**

Dans `segmenter`, écarter les bougies à volume nul **comme des trous** : une bougie morte termine le segment courant et n'entre dans aucun segment. Le seuil de trou continue de s'appliquer aux horodatages des bougies vivantes.

Ajouter le champ au `DataQualityReport` (**obligatoire, sans valeur par défaut** — un défaut silencieux annoncerait un taux jamais mesuré) :

```python
    taux_bougies_mortes: float
    """Part des bougies sans aucune transaction. Une bougie a volume nul n'est
    pas une observation de marche : c'est l'absence d'observation, avec un prix
    reporte. Mesure sur les donnees reelles : 16,73 % en moyenne, 47,44 % sur BNT."""
```

Le calculer dans `analyser` sur l'ensemble des bougies fournies, et l'ajouter à `raise_if_unusable` :

```python
        if self.taux_bougies_mortes > max_taux_mort:
            problemes.append(
                f"{self.taux_bougies_mortes:.2%} de bougies sans transaction "
                f"> {max_taux_mort:.2%} tolere"
            )
```

- [ ] **Step 4: Vérifier**

Run: `pytest -q`
Attendu : vert. Les tests existants qui construisent un `DataQualityReport` en dur doivent recevoir `taux_bougies_mortes=0.0` — c'est un durcissement de contrat légitime, à signaler dans le rapport.

- [ ] **Step 5: Mesurer sur les données réelles**

```bash
python - <<'PY'
from pathlib import Path
import pandas as pd
tot = mort = 0
for f in sorted(Path("data/klines").glob("*.parquet"))[:10]:
    v = pd.read_parquet(f, columns=["volume"])["volume"]
    tot += len(v); mort += int((v == 0).sum())
print(f"{mort/tot:.2%} de bougies mortes sur 10 paires")
PY
```

Attendu : de l'ordre de 16 %. Rapporter le chiffre exact — il détermine combien de paires seront écartées au seuil de 5 %.

- [ ] **Step 6: Commit**

```bash
git add tbot/data/integrity.py tests/data/test_integrity.py
git commit -m "feat(data): une bougie sans transaction est une bougie absente"
```

---

## Task 3 : Les barrières et leur évaluation intrabarre

**Files:**
- Create: `tbot/engine/barrieres.py`
- Test: `tests/engine/test_barrieres.py`

**Interfaces:**
- Consumes: `Candle`
- Produces: `Barrieres(tp_pct: float, sl_pct: float)` frozen ; `Barrieres.prix(entry_px) -> tuple[float, float]` ; `evaluer(barrieres, entry_px, bougie) -> tuple[str, float] | None` renvoyant `("take_profit"|"stop_loss", prix_de_fill)` ; `SORTIE_TP = "take_profit"`, `SORTIE_SL = "stop_loss"`

`record_exit` n'est aujourd'hui atteignable que par `time_stop` et par la fermeture de fin de segment. `grep tp_pct|sl_pct|barriere` dans `tbot/` renvoie **0 occurrence hors docstrings** : les variantes de la grille et la baseline « long aléatoire » sont non produisibles.

- [ ] **Step 1: Écrire les tests qui échouent**

Fichier `tests/engine/test_barrieres.py` :

```python
import pytest

from tbot.core.types import Candle
from tbot.engine.barrieres import SORTIE_SL, SORTIE_TP, Barrieres, evaluer


def bougie(high: float, low: float) -> Candle:
    return Candle(open_time_ms=0, open=100.0, high=high, low=low, close=100.0, volume=1.0)


def test_les_prix_de_barriere_sont_derives_du_prix_d_entree():
    b = Barrieres(tp_pct=2.0, sl_pct=1.0)
    tp, sl = b.prix(100.0)
    assert tp == pytest.approx(102.0)
    assert sl == pytest.approx(99.0)


def test_le_take_profit_est_touche_et_remplit_a_son_prix():
    b = Barrieres(tp_pct=2.0, sl_pct=1.0)
    assert evaluer(b, 100.0, bougie(high=102.5, low=99.5)) == (SORTIE_TP, pytest.approx(102.0))


def test_le_stop_loss_est_touche_et_remplit_a_son_prix():
    b = Barrieres(tp_pct=2.0, sl_pct=1.0)
    assert evaluer(b, 100.0, bougie(high=101.0, low=98.5)) == (SORTIE_SL, pytest.approx(99.0))


def test_aucune_barriere_touchee_rend_none():
    b = Barrieres(tp_pct=2.0, sl_pct=1.0)
    assert evaluer(b, 100.0, bougie(high=101.0, low=99.5)) is None


def test_les_deux_barrieres_dans_la_meme_bougie_donnent_le_stop():
    """Convention gelee. L'ecart mesure entre les deux conventions est de
    0,001 point de pourcentage sur le PnL moyen : le choix est gratuit, mais
    il doit etre ecrit pour ne pas etre renegocie apres coup."""
    b = Barrieres(tp_pct=2.0, sl_pct=1.0)
    assert evaluer(b, 100.0, bougie(high=103.0, low=98.0))[0] == SORTIE_SL


def test_un_take_profit_sous_2_pourcent_est_refuse():
    """Spec parente S7.6 : le winrate d'equilibre y devient indefendable."""
    with pytest.raises(ValueError, match="2"):
        Barrieres(tp_pct=1.0, sl_pct=0.5)


def test_un_stop_nul_ou_negatif_est_refuse():
    with pytest.raises(ValueError):
        Barrieres(tp_pct=2.0, sl_pct=0.0)
    with pytest.raises(ValueError):
        Barrieres(tp_pct=2.0, sl_pct=-1.0)
```

- [ ] **Step 2: Vérifier l'échec**

Run: `pytest tests/engine/test_barrieres.py -q`
Attendu : `ModuleNotFoundError: No module named 'tbot.engine.barrieres'`

- [ ] **Step 3: Implémenter**

```python
"""Barrieres de sortie, evaluees par le moteur et jamais par la strategie.

Le systeme precedent laissait chaque module decider de ses sorties : 7 modules
d'exit concurrents, et un regret de sortie median de 0,0143 % — sous le plancher
de cout. Ici la regle est unique, declaree a l'ouverture, et le moteur l'applique.
"""

from dataclasses import dataclass

from tbot.core.types import Candle

SORTIE_TP = "take_profit"
SORTIE_SL = "stop_loss"

TP_MINIMUM_PCT = 2.0
"""Spec parente S7.6 : sous 2 %, le winrate d'equilibre passe de 56,8 % a
63,5 % puis 77 %, ce qu'aucun modele ne tient."""


@dataclass(frozen=True, slots=True)
class Barrieres:
    """Take-profit et stop-loss, en pourcentage du prix d'entree."""

    tp_pct: float
    sl_pct: float

    def __post_init__(self) -> None:
        if self.tp_pct < TP_MINIMUM_PCT:
            raise ValueError(
                f"tp_pct={self.tp_pct} sous le minimum de {TP_MINIMUM_PCT} % "
                "(spec S7.6 : winrate d'equilibre indefendable en dessous)"
            )
        if self.sl_pct <= 0:
            raise ValueError(f"sl_pct doit etre strictement positif, recu {self.sl_pct}")

    def prix(self, entry_px: float) -> tuple[float, float]:
        """Prix absolus (take_profit, stop_loss) pour une entree donnee."""
        if entry_px <= 0:
            raise ValueError(f"entry_px doit etre strictement positif, recu {entry_px}")
        return entry_px * (1 + self.tp_pct / 100.0), entry_px * (1 - self.sl_pct / 100.0)


def evaluer(barrieres: Barrieres, entry_px: float, bougie: Candle) -> tuple[str, float] | None:
    """Une barriere a-t-elle ete touchee dans cette bougie ?

    Evaluation INTRABARRE sur (low, high) : une bougie dont le close revient
    entre les deux barrieres a pu les traverser. Le fill se fait AU PRIX DE LA
    BARRIERE, pas au close.

    Convention gelee : si les deux barrieres sont dans la meme bougie, le stop
    l'emporte. On ne sait pas dans quel ordre le prix les a touchees, et retenir
    la plus favorable serait s'offrir un resultat.
    """
    tp, sl = barrieres.prix(entry_px)
    if bougie.low <= sl:
        return SORTIE_SL, sl
    if bougie.high >= tp:
        return SORTIE_TP, tp
    return None
```

- [ ] **Step 4: Vérifier**

Run: `pytest tests/engine/test_barrieres.py -q`
Attendu : `7 passed`

- [ ] **Step 5: Commit**

```bash
git add tbot/engine/barrieres.py tests/engine/test_barrieres.py
git commit -m "feat(engine): barrieres evaluees intrabarre, priorite au stop"
```

---

## Task 4 : Fill à l'ouverture suivante, et barrières dans le rejeu

**Files:**
- Modify: `tbot/engine/replay.py`
- Test: `tests/engine/test_replay.py`

**Interfaces:**
- Consumes: `Barrieres`, `evaluer`, `SORTIE_TP`, `SORTIE_SL` (Task 3)
- Produces: `Intent(pair: str, barrieres: Barrieres, raison: str)` — **le champ `stop_px` disparaît**, le stop est désormais porté par les barrières ; `replay(segment, strategie, ledger, journal, spread_bps=5.0, max_hold_bars=720) -> int` inchangée en signature

Deux corrections en une, parce qu'elles touchent la même boucle.

**Le fill au `close` est un look-ahead d'une barre.** Part directionnelle mesurée : −0,01376 %/barre en moyenne, soit **0,0275 % par aller-retour = 10,2 % du plancher de coût**, offert gratuitement à la stratégie. Une décision prise en voyant le `close` de la barre `i` ne peut pas être exécutée à ce `close` : elle s'exécute à l'ouverture de `i+1`.

**Les barrières sont évaluées par le moteur**, intrabarre, jamais par la stratégie.

- [ ] **Step 1: Écrire les tests qui échouent**

```python
def test_l_entree_est_remplie_a_l_ouverture_de_la_barre_suivante(tmp_path):
    """Decider en voyant le close de la barre i et remplir a ce close, c'est
    lire une barre en avance : 10,2 % du plancher de cout offert."""
    bougies = [
        Candle(open_time_ms=i * 60_000, open=100.0 + i, high=110.0 + i,
               low=90.0 + i, close=105.0 + i, volume=1.0)
        for i in range(20)
    ]
    seg = Segment(pair="BTC/USDT", bougies=bougies)
    led, jrn = outils(tmp_path)

    class EntreeUnique:
        def reset(self):
            self.arme = True

        def on_bar(self, vue):
            if self.arme and len(vue) == 3:
                self.arme = False
                return Intent(pair="BTC/USDT", barrieres=Barrieres(2.0, 1.0), raison="test")
            return None

    replay(seg, EntreeUnique(), led, jrn)
    ligne = led.raw_rows()[0]
    # decision prise sur la barre d'indice 2 (len(vue) == 3) -> fill a open[3]
    assert ligne["entry_px"] == pytest.approx(103.0), (
        f"fill a {ligne['entry_px']}, attendu open[3]=103.0 et non close[2]=107.0"
    )


def test_le_take_profit_ferme_a_son_prix(tmp_path):
    bougies = [Candle(open_time_ms=i * 60_000, open=100.0, high=100.0,
                      low=100.0, close=100.0, volume=1.0) for i in range(5)]
    bougies.append(Candle(open_time_ms=5 * 60_000, open=100.0, high=105.0,
                          low=99.9, close=100.0, volume=1.0))
    bougies += [Candle(open_time_ms=i * 60_000, open=100.0, high=100.0,
                       low=100.0, close=100.0, volume=1.0) for i in range(6, 12)]
    seg = Segment(pair="BTC/USDT", bougies=bougies)
    led, jrn = outils(tmp_path)

    class EntreeUnique:
        def reset(self):
            self.arme = True

        def on_bar(self, vue):
            if self.arme and len(vue) == 2:
                self.arme = False
                return Intent(pair="BTC/USDT", barrieres=Barrieres(2.0, 1.0), raison="test")
            return None

    replay(seg, EntreeUnique(), led, jrn)
    ligne = led.raw_rows()[0]
    assert ligne["exit_reason"] == "take_profit"
    assert ligne["exit_px"] == pytest.approx(102.0)


def test_le_stop_loss_prime_dans_la_meme_bougie(tmp_path):
    bougies = [Candle(open_time_ms=i * 60_000, open=100.0, high=100.0,
                      low=100.0, close=100.0, volume=1.0) for i in range(3)]
    bougies.append(Candle(open_time_ms=3 * 60_000, open=100.0, high=110.0,
                          low=95.0, close=100.0, volume=1.0))
    bougies += [Candle(open_time_ms=i * 60_000, open=100.0, high=100.0,
                       low=100.0, close=100.0, volume=1.0) for i in range(4, 10)]
    seg = Segment(pair="BTC/USDT", bougies=bougies)
    led, jrn = outils(tmp_path)

    class EntreeUnique:
        def reset(self):
            self.arme = True

        def on_bar(self, vue):
            if self.arme and len(vue) == 2:
                self.arme = False
                return Intent(pair="BTC/USDT", barrieres=Barrieres(2.0, 1.0), raison="test")
            return None

    replay(seg, EntreeUnique(), led, jrn)
    assert led.raw_rows()[0]["exit_reason"] == "stop_loss"


def test_une_intention_emise_sur_la_derniere_barre_n_ouvre_rien(tmp_path):
    """Il n'y a pas d'ouverture suivante : l'intention est journalisee en rejet,
    jamais executee au close de la barre courante."""
    seg = segment(10)
    led, jrn = outils(tmp_path)

    class EntreeTardive:
        def reset(self):
            pass

        def on_bar(self, vue):
            if len(vue) == 10:
                return Intent(pair="BTC/USDT", barrieres=Barrieres(2.0, 1.0), raison="tard")
            return None

    replay(seg, EntreeTardive(), led, jrn)
    assert led.raw_rows() == []
    rejets = [r for r in jrn.rows() if r["action"] == ACTION_REJET]
    assert len(rejets) == 1
    assert "ouverture suivante" in rejets[0]["raison"]
```

- [ ] **Step 2: Vérifier l'échec**

Run: `pytest tests/engine/test_replay.py -q -k "ouverture or take_profit or stop_loss or tardive"`
Attendu : échecs — `Intent` n'accepte pas `barrieres`.

- [ ] **Step 3: Implémenter**

`Intent` devient :

```python
@dataclass(frozen=True, slots=True)
class Intent:
    """Intention d'entree emise par une strategie.

    Le stop n'est plus un prix mais une barriere en pourcentage : c'est le
    moteur qui les evalue, intrabarre, et jamais la strategie.
    """

    pair: str
    barrieres: Barrieres
    raison: str
```

La boucle de `replay` devient, dans l'ordre exact :

```python
    for i in range(len(bougies)):
        ctx["barre_courante"] = i
        vue = BoundedView(bougies, i)

        # 1. Une intention de la barre precedente se remplit a CETTE ouverture.
        if ctx["en_attente"] is not None:
            intent = ctx["en_attente"]
            ctx["en_attente"] = None
            _ouvrir(ctx, segment, vue, intent, prix_fill=vue.now.open)

        # 2. Barrieres evaluees sur la bougie courante, intrabarre.
        if ctx["ouverte"] is not None:
            touche = evaluer(ctx["ouverte"]["barrieres"], ctx["ouverte"]["entry_px"], vue.now)
            if touche is not None:
                raison, prix = touche
                _fermer(ctx, vue, raison, prix_fill=prix)
                continue
            if i - ctx["ouverte"]["barre_entree"] >= max_hold_bars:
                _fermer(ctx, vue, "time_stop", prix_fill=vue.now.open)
                continue

        # 3. La strategie decide, en ne voyant que le passe.
        intent = strategie.on_bar(vue)
        if intent is None:
            continue
        if ctx["ouverte"] is not None or ctx["en_attente"] is not None:
            ctx["journal"].enregistrer(
                _decision_id(segment, intent.pair, vue.now.open_time_ms),
                intent.pair, vue.now.open_time_ms, ACTION_REJET,
                "position deja ouverte ou entree deja en attente",
            )
            continue
        if i + 1 >= len(bougies):
            ctx["journal"].enregistrer(
                _decision_id(segment, intent.pair, vue.now.open_time_ms),
                intent.pair, vue.now.open_time_ms, ACTION_REJET,
                "aucune ouverture suivante disponible : intention non executable",
            )
            continue
        ctx["en_attente"] = intent
```

`_ouvrir` et `_fermer` prennent désormais `prix_fill` en paramètre et ne lisent plus `vue.now.close`. `_ouvrir` mémorise `barrieres` et `entry_px` dans `ctx["ouverte"]`. La fermeture forcée de fin de segment garde `vue.now.close` **faute d'ouverture suivante** — le commenter explicitement, c'est le seul fill au close qui subsiste et il concerne une barre par segment.

Initialiser `ctx["en_attente"] = None` avec le reste du contexte.

- [ ] **Step 4: Vérifier**

Run: `pytest tests/engine/ -q`
Attendu : vert. Les tests existants de `test_replay.py` construisent `Intent(pair=..., stop_px=..., raison=...)` : ils doivent passer à `barrieres=Barrieres(2.0, 1.0)`. C'est un changement de contrat assumé — le signaler dans le rapport.

- [ ] **Step 5: Vérifier l'absence de fill au close**

```bash
grep -n "vue.now.close\|\.close" tbot/engine/replay.py
```
Attendu : une seule occurrence, dans la fermeture de fin de segment, avec son commentaire.

- [ ] **Step 6: Commit**

```bash
git add tbot/engine/replay.py tests/engine/test_replay.py
git commit -m "feat(engine): fill a l'ouverture suivante, barrieres evaluees par le moteur"
```

---

## Task 5 : Isolation par fold, unicité par variante, journal batché

**Files:**
- Modify: `tbot/engine/replay.py`, `tbot/engine/journal.py`
- Test: `tests/engine/test_replay.py`, `tests/engine/test_journal.py`

**Interfaces:**
- Consumes: `Journal`, `Ledger`
- Produces: `Journal(db_path, run_id, batch: bool = False)` avec `flush()` ; index unique `(run_id, decision_id, action)` ; `_decision_id(segment, pair, ts_ms, run_id)` porte le `run_id`

Trois défauts mesurés dans la même zone.

**La fuite d'état entre folds.** `_ouvrir` passe `equity=ledger.cash()`, et `cash()` somme **tous** les trades du `run_id` sans borne de fold. Sur six folds disjoints perdants : 1000 → 941,07 → 885,62 → 833,43 → 784,32 → 738,10 → **694,61**, soit **−26,2 % de taille de position** entre le fold 0 et le fold 5. Ce n'est plus du walk-forward. La correction est structurelle : un `Ledger` et un `Journal` **neufs par triplet (paire, fold, variante)** — c'est l'orchestrateur (Task 14) qui les crée, et le `run_id` les distingue.

**La collision d'identifiants.** `_decision_id` ne porte pas la variante : deux variantes du même fold produisent le même identifiant, donc `IntegrityError`. Et la ligne `entry` du journal est écrite **avant** `record_entry`, donc l'échec laisse **2 lignes de journal pour 1 trade de ledger** — le mode de divergence exact du système précédent. Le `Journal` n'a par ailleurs **aucun index unique**.

**Le coût du `commit()` par ligne** : **300,0 µs contre 1,4 µs en batch, facteur 214**. C'est le goulot qui rend le budget de la campagne indéterminé entre 18 minutes et 38,9 heures.

- [ ] **Step 1: Écrire les tests qui échouent**

```python
def test_deux_variantes_du_meme_fold_ne_collisionnent_pas(tmp_path):
    """Sans le run_id dans l'identifiant, la 2e variante leve IntegrityError."""
    seg = segment(20)
    for variante in ("v_2_1", "v_3_3"):
        led = Ledger(tmp_path / "l.sqlite3", run_id=f"BTC:0:12h:{variante}:5",
                     capital_base=1000.0, fee_bps=10.0)
        jrn = Journal(tmp_path / "j.sqlite3", run_id=f"BTC:0:12h:{variante}:5")
        replay(seg, StrategieUneFois(), led, jrn)
    total = sum(
        len(Ledger(tmp_path / "l.sqlite3", run_id=f"BTC:0:12h:{v}:5",
                   capital_base=1000.0, fee_bps=10.0).raw_rows())
        for v in ("v_2_1", "v_3_3")
    )
    assert total == 2


def test_le_journal_refuse_une_ligne_dupliquee(tmp_path):
    """Sans index unique, une reprise apres incident double les lignes."""
    import sqlite3

    j = Journal(tmp_path / "j.sqlite3", run_id="r1")
    j.enregistrer("d1", "BTC/USDT", 1, ACTION_ENTREE, "ok")
    with pytest.raises(sqlite3.IntegrityError):
        j.enregistrer("d1", "BTC/USDT", 1, ACTION_ENTREE, "ok")


def test_le_mode_batch_ne_commite_qu_au_flush(tmp_path):
    """300 us par ligne contre 1,4 us en batch : facteur 214 sur le goulot."""
    chemin = tmp_path / "j.sqlite3"
    j = Journal(chemin, run_id="r1", batch=True)
    for i in range(5):
        j.enregistrer(f"d{i}", "BTC/USDT", i, ACTION_REJET, "raison")
    autre = Journal(chemin, run_id="r1")
    assert autre.rows() == [], "les lignes ne doivent pas etre visibles avant flush"
    j.flush()
    assert len(Journal(chemin, run_id="r1").rows()) == 5
```

- [ ] **Step 2: Vérifier l'échec**

Run: `pytest tests/engine/ -q -k "collisionnent or dupliquee or batch"`
Attendu : trois échecs.

- [ ] **Step 3: Implémenter**

Dans `journal.py`, ajouter au `SCHEMA` :

```sql
CREATE UNIQUE INDEX IF NOT EXISTS idx_unicite ON decisions(run_id, decision_id, action);
```

`__init__` prend `batch: bool = False` et le mémorise. `enregistrer` ne commite que si `not self.batch`. Ajouter :

```python
    def flush(self) -> None:
        """Commite les ecritures accumulees. Obligatoire en mode batch.

        Le commit par ligne coute 300,0 us contre 1,4 us en batch — facteur 214,
        et c'est le goulot de la campagne. Une transaction par fold suffit.
        """
        self.conn.commit()
```

Dans `replay.py`, `_decision_id` gagne le `run_id` du ledger, qui porte déjà paire, fold, horizon, schéma et spread :

```python
def _decision_id(segment: Segment, pair: str, ts_ms: int, run_id: str) -> str:
    """Identifiant unique d'une decision, portant la variante par le run_id.

    Sans le run_id, deux variantes du meme fold produisent le meme identifiant
    et la seconde leve IntegrityError sur l'index unique du ledger.
    """
    return f"{run_id}|{segment.id}:{pair}:{ts_ms}"
```

Tous les appels passent `ctx["ledger"].run_id`.

Dans `_ouvrir`, **inverser l'ordre** : `record_entry` d'abord, `journal.enregistrer` ensuite. Le raisonnement de SP2 — « une ligne de journal est de l'observabilité, une ligne de ledger est du capital » — reste vrai pour les **rejets**, qui n'engagent rien et sont journalisés avant toute écriture. Mais pour une **entrée acceptée**, un échec du journal après écriture du ledger laisse un trade sans trace, tandis que l'ordre actuel laisse une trace sans trade **et** fait diverger les deux sources. Le contrat du §3.3 impose la cohérence : entre deux incohérences, on garde celle qui ne fabrique pas de ligne fantôme. **Documenter ce renversement en commentaire**, il contredit une décision antérieure.

- [ ] **Step 4: Vérifier**

Run: `pytest -q && ruff check tbot tests && python tools/check_limits.py tbot`
Attendu : vert, 0 violation.

- [ ] **Step 5: Mesurer le gain du batch**

```bash
python - <<'PY'
import tempfile, time, pathlib, sys
sys.path.insert(0, ".")
from tbot.engine.journal import ACTION_REJET, Journal
for batch in (False, True):
    with tempfile.TemporaryDirectory() as d:
        j = Journal(pathlib.Path(d) / "j.sqlite3", run_id="r", batch=batch)
        t0 = time.perf_counter()
        for i in range(2000):
            j.enregistrer(f"d{i}", "BTC/USDT", i, ACTION_REJET, "x")
        if batch:
            j.flush()
        print(f"batch={batch}: {(time.perf_counter()-t0)/2000*1e6:.1f} us/ligne")
PY
```

Attendu : un facteur de l'ordre de 100 à 200. Rapporter les deux chiffres.

- [ ] **Step 6: Commit**

```bash
git add tbot/engine/replay.py tbot/engine/journal.py tests/engine/test_replay.py tests/engine/test_journal.py
git commit -m "feat(engine): identifiants portant la variante, index unique, journal batche"
```

---

# LOT B — Le walk-forward et l'univers par fold

## Task 6 : Le découpage en folds purgés, avec tranche de réserve

**Files:**
- Create: `tbot/validation/__init__.py`, `tbot/validation/folds.py`
- Test: `tests/validation/__init__.py`, `tests/validation/test_folds.py`

**Interfaces:**
- Consumes: rien
- Produces: `Fold(index, train_debut_ms, train_fin_ms, test_debut_ms, test_fin_ms)` frozen ; `decouper(debut_ms, fin_ms, horizon_ms, train_jours=90, test_jours=30, glissement_jours=30, reserve_jours=180) -> list[Fold]` ; `JOUR_MS = 86_400_000`

L'embargo n'est pas fixe : sa valeur minimale correcte est **horizon + 1 barre**. À 3 jours d'horizon, un embargo de 3 jours est court d'une barre — un label calculé en fin de train chevauche alors le début du test. Et la **tranche de réserve** de 180 jours est retirée dès le découpage : c'est le prix payé pour qu'une seconde classe d'hypothèses reste évaluable un jour sur des données jamais vues.

- [ ] **Step 1: Écrire les tests qui échouent**

```python
import pytest

from tbot.validation.folds import JOUR_MS, Fold, decouper

MINUTE_MS = 60_000


def test_le_nombre_de_folds_suit_la_spec():
    """720,2 j d'etendue, 180 j scelles en reserve -> 540,2 j -> 14 folds."""
    folds = decouper(0, int(720.2 * JOUR_MS), horizon_ms=12 * 3600_000)
    assert len(folds) == 14


def test_la_tranche_de_reserve_n_est_jamais_touchee():
    fin = int(720.2 * JOUR_MS)
    folds = decouper(0, fin, horizon_ms=12 * 3600_000, reserve_jours=180)
    debut_reserve = fin - 180 * JOUR_MS
    assert max(f.test_fin_ms for f in folds) <= debut_reserve


def test_l_embargo_vaut_l_horizon_plus_une_barre():
    horizon = 3 * JOUR_MS
    folds = decouper(0, int(720.2 * JOUR_MS), horizon_ms=horizon)
    ecart = folds[0].test_debut_ms - folds[0].train_fin_ms
    assert ecart == horizon + MINUTE_MS


def test_un_horizon_plus_court_rend_du_temps():
    court = decouper(0, int(720.2 * JOUR_MS), horizon_ms=3600_000)
    long_ = decouper(0, int(720.2 * JOUR_MS), horizon_ms=3 * JOUR_MS)
    assert court[0].test_debut_ms < long_[0].test_debut_ms


def test_les_tests_ne_se_chevauchent_pas():
    folds = decouper(0, int(720.2 * JOUR_MS), horizon_ms=12 * 3600_000)
    for a, b in zip(folds, folds[1:], strict=True):
        assert a.test_fin_ms <= b.test_debut_ms


def test_le_train_precede_toujours_le_test():
    for f in decouper(0, int(720.2 * JOUR_MS), horizon_ms=12 * 3600_000):
        assert f.train_debut_ms < f.train_fin_ms < f.test_debut_ms < f.test_fin_ms


def test_une_fenetre_trop_courte_ne_produit_aucun_fold():
    assert decouper(0, 100 * JOUR_MS, horizon_ms=3600_000) == []


def test_une_reserve_plus_grande_que_la_fenetre_est_refusee():
    with pytest.raises(ValueError, match="reserve"):
        decouper(0, 100 * JOUR_MS, horizon_ms=3600_000, reserve_jours=200)
```

- [ ] **Step 2: Vérifier l'échec**

Run: `pytest tests/validation/test_folds.py -q`
Attendu : `ModuleNotFoundError: No module named 'tbot.validation'`

- [ ] **Step 3: Implémenter**

```bash
mkdir -p tbot/validation tests/validation && touch tbot/validation/__init__.py tests/validation/__init__.py
```

Fichier `tbot/validation/folds.py` :

```python
"""Decoupage en folds purges, avec embargo par variante et tranche de reserve.

Le systeme precedent melangeait ses echantillons avec random.shuffle() avant un
split 80/20 sur des ticks separes de secondes. Ici, aucun parametre n'est choisi
sur des donnees servant ensuite a l'evaluer, et l'embargo empeche qu'un label
calcule en fin de train chevauche le debut du test.
"""

from dataclasses import dataclass

JOUR_MS = 86_400_000
INTERVALLE_MS = 60_000


@dataclass(frozen=True, slots=True)
class Fold:
    """Une fenetre d'apprentissage et sa fenetre de test, separees par l'embargo."""

    index: int
    train_debut_ms: int
    train_fin_ms: int
    test_debut_ms: int
    test_fin_ms: int


def decouper(
    debut_ms: int,
    fin_ms: int,
    horizon_ms: int,
    train_jours: int = 90,
    test_jours: int = 30,
    glissement_jours: int = 30,
    reserve_jours: int = 180,
) -> list[Fold]:
    """Folds glissants, embargo = horizon + 1 barre, reserve retiree d'emblee.

    La reserve n'est pas une precaution decorative : sans elle, une seconde
    classe d'hypotheses ne pourrait jamais etre evaluee sur des donnees jamais
    vues, et « 0 sur N » deviendrait une invitation a essayer une variante de plus.
    """
    if horizon_ms <= 0:
        raise ValueError(f"horizon_ms doit etre strictement positif, recu {horizon_ms}")
    fin_utile = fin_ms - reserve_jours * JOUR_MS
    if fin_utile <= debut_ms:
        raise ValueError(
            f"la reserve de {reserve_jours} j depasse la fenetre disponible "
            f"({(fin_ms - debut_ms) / JOUR_MS:.1f} j)"
        )

    embargo_ms = horizon_ms + INTERVALLE_MS
    train_ms = train_jours * JOUR_MS
    test_ms = test_jours * JOUR_MS
    pas_ms = glissement_jours * JOUR_MS

    folds: list[Fold] = []
    train_debut = debut_ms
    while True:
        train_fin = train_debut + train_ms
        test_debut = train_fin + embargo_ms
        test_fin = test_debut + test_ms
        if test_fin > fin_utile:
            break
        folds.append(Fold(len(folds), train_debut, train_fin, test_debut, test_fin))
        train_debut += pas_ms
    return folds
```

- [ ] **Step 4: Vérifier**

Run: `pytest tests/validation/test_folds.py -q`
Attendu : `8 passed`. Si le compte de folds n'est pas 14, **ne pas ajuster la valeur attendue** : recalculer `floor((540,2 − 90 − 3,0007 − 30)/30) + 1` à la main et rapporter l'écart.

- [ ] **Step 5: Commit**

```bash
git add tbot/validation tests/validation
git commit -m "feat(validation): folds purges, embargo par variante, tranche de reserve"
```

---

## Task 7 : Le volume quote journalier

**Files:**
- Modify: `tbot/data/binance_client.py`
- Create: `tbot/data/volume.py`
- Test: `tests/data/test_volume.py`

**Interfaces:**
- Consumes: `BinanceClient._get`, `POIDS_KLINES`
- Produces: `BinanceClient.get_volume_quote_journalier(symbol, start_ms, limit=1000) -> list[tuple[int, float]]` ; `VolumeStore(racine: Path)` avec `ecrire(pair, series)`, `lire(pair) -> dict[int, float]`, `moyenne_sur(pair, debut_ms, fin_ms) -> float`

L'univers doit être reconstruit à chaque fold sur le volume des 30 derniers jours du train. Le récupérer en klines **journalières** coûte une requête par paire pour 24 mois, au lieu d'ajouter une colonne aux 60,9 M de bougies déjà téléchargées. `Candle` ne porte pas le volume quote — il est à l'indice 7 du payload, que `parse_klines` écarte.

- [ ] **Step 1: Écrire les tests qui échouent**

```python
import pytest

from tbot.data.binance_client import BinanceClient
from tbot.data.volume import VolumeStore


def test_le_volume_quote_est_lu_a_l_indice_7(monkeypatch):
    """parse_klines ecarte le volume quote : il faut un chemin dedie."""
    client = BinanceClient(pause_s=0.0)
    payload = [
        [1_000, "1.0", "2.0", "0.5", "1.5", "10", 2_000, "1234.5", 7, "0", "0", "0"],
        [2_000, "1.0", "2.0", "0.5", "1.5", "10", 3_000, "6789.0", 7, "0", "0", "0"],
    ]
    monkeypatch.setattr(client, "_get", lambda chemin, params, poids: payload)
    assert client.get_volume_quote_journalier("BTCUSDT", 0) == [
        (1_000, 1234.5),
        (2_000, 6789.0),
    ]


def test_un_payload_mal_forme_est_rejete(monkeypatch):
    from tbot.data.binance_client import ParseRejected

    client = BinanceClient(pause_s=0.0)
    monkeypatch.setattr(client, "_get", lambda chemin, params, poids: [[1, "2"]])
    with pytest.raises(ParseRejected):
        client.get_volume_quote_journalier("BTCUSDT", 0)


def test_le_store_ecrit_et_relit(tmp_path):
    s = VolumeStore(tmp_path)
    s.ecrire("BTC/USDT", [(0, 100.0), (86_400_000, 200.0)])
    assert s.lire("BTC/USDT") == {0: 100.0, 86_400_000: 200.0}


def test_la_moyenne_est_bornee_a_la_fenetre(tmp_path):
    s = VolumeStore(tmp_path)
    s.ecrire("BTC/USDT", [(0, 100.0), (86_400_000, 200.0), (2 * 86_400_000, 900.0)])
    assert s.moyenne_sur("BTC/USDT", 0, 86_400_001) == pytest.approx(150.0)


def test_une_fenetre_sans_donnee_leve(tmp_path):
    """Fail-closed : pas de volume, pas de selection — jamais un zero invente."""
    s = VolumeStore(tmp_path)
    s.ecrire("BTC/USDT", [(0, 100.0)])
    with pytest.raises(ValueError, match="aucun volume"):
        s.moyenne_sur("BTC/USDT", 10 * 86_400_000, 20 * 86_400_000)
```

- [ ] **Step 2: Vérifier l'échec**

Run: `pytest tests/data/test_volume.py -q`
Attendu : `ImportError` sur `get_volume_quote_journalier` et `ModuleNotFoundError` sur `tbot.data.volume`.

- [ ] **Step 3: Implémenter**

Dans `binance_client.py`, après `get_klines` :

```python
    def get_volume_quote_journalier(
        self, symbol: str, start_ms: int, limit: int = 1000
    ) -> list[tuple[int, float]]:
        """Volume quote par jour, lu a l'indice 7 du payload klines.

        `parse_klines` construit des Candle et ecarte le volume quote. La
        selection d'univers par fold en a besoin, et une requete journaliere
        couvre 24 mois la ou la minute en demanderait mille.
        """
        payload = self._get(
            "/api/v3/klines",
            {"symbol": symbol, "interval": "1d", "startTime": start_ms, "limit": limit},
            POIDS_KLINES,
        )
        if not isinstance(payload, list) or not payload:
            self._rejeter("payload_vide", f"aucune bougie journaliere pour {symbol}")
        series = []
        for ligne in payload:
            if not isinstance(ligne, list) or len(ligne) != COLONNES_KLINE:
                self._rejeter(
                    "colonnes_inattendues",
                    f"attendu {COLONNES_KLINE} colonnes, recu "
                    f"{len(ligne) if isinstance(ligne, list) else type(ligne).__name__}",
                )
            try:
                series.append((int(ligne[0]), float(ligne[7])))
            except (ValueError, TypeError) as erreur:
                self._rejeter("valeur_invalide", f"volume quote illisible : {erreur}")
        return series
```

Fichier `tbot/data/volume.py` :

```python
"""Volume quote journalier, stocke par paire.

Sert exclusivement a reconstruire l'univers a chaque fold sur le volume du
TRAIN. Trier par la liquidite d'aujourd'hui vaut +15,3 %/an d'information du
futur, mesure : univers ex-ante -8,086 %/mois contre post-hoc -6,893 %/mois.
"""

import json
from pathlib import Path


class VolumeStore:
    def __init__(self, racine: Path):
        self.racine = Path(racine)
        self.racine.mkdir(parents=True, exist_ok=True)

    def _chemin(self, pair: str) -> Path:
        return self.racine / f"{pair.replace('/', '_')}.json"

    def ecrire(self, pair: str, series: list[tuple[int, float]]) -> Path:
        if not series:
            raise ValueError(f"refus d'ecrire une serie vide pour {pair!r}")
        chemin = self._chemin(pair)
        chemin.write_text(json.dumps({str(t): v for t, v in series}))
        return chemin

    def lire(self, pair: str) -> dict[int, float]:
        chemin = self._chemin(pair)
        if not chemin.exists():
            raise FileNotFoundError(f"aucun volume stocke pour {pair!r} ({chemin})")
        return {int(t): float(v) for t, v in json.loads(chemin.read_text()).items()}

    def moyenne_sur(self, pair: str, debut_ms: int, fin_ms: int) -> float:
        """Volume quote moyen sur une fenetre. Leve si la fenetre est vide.

        Fail-closed : une paire sans volume sur la fenetre du train n'est pas
        une paire a volume nul, c'est une paire dont on ne sait rien.
        """
        valeurs = [v for t, v in self.lire(pair).items() if debut_ms <= t < fin_ms]
        if not valeurs:
            raise ValueError(
                f"aucun volume pour {pair!r} entre {debut_ms} et {fin_ms} — "
                "impossible de la classer, et inventer un zero la ferait "
                "silencieusement disparaitre du classement"
            )
        return sum(valeurs) / len(valeurs)
```

- [ ] **Step 4: Vérifier**

Run: `pytest tests/data/test_volume.py -q`
Attendu : `5 passed`

- [ ] **Step 5: Commit**

```bash
git add tbot/data/binance_client.py tbot/data/volume.py tests/data/test_volume.py
git commit -m "feat(data): volume quote journalier pour la selection par fold"
```

---

## Task 8 : L'univers reconstruit à chaque fold

**Files:**
- Modify: `tbot/data/universe.py`
- Test: `tests/data/test_universe.py`

**Interfaces:**
- Consumes: `VolumeStore.moyenne_sur`, `Fold`
- Produces: `univers_du_fold(volume_store, volatilites, fold, candidats, taille=60, plancher_vol_pct_h=0.20) -> list[str]` ; `PLANCHER_VOL_PCT_H = 0.20`

Le tri par liquidité **d'aujourd'hui** appliqué à 24 mois est un look-ahead de sélection, mesuré à **+1,192 %/mois = +15,3 %/an**, t = 1,99, positif sur 16 folds sur 20 (test des signes p = 0,0118). Et le plancher de volatilité initial à 0,15 %/h était **inerte** : le minimum mesuré est 0,481 %/h sur l'ensemble, 0,331 %/h sur la pire fenêtre de train — il est porté à **0,20 %/h** et calculé **dans le train**.

- [ ] **Step 1: Écrire les tests qui échouent**

```python
def test_l_univers_est_trie_par_volume_du_train(tmp_path):
    from tbot.data.volume import VolumeStore
    from tbot.validation.folds import JOUR_MS, Fold

    vs = VolumeStore(tmp_path)
    for pair, vol in (("A/USDT", 10.0), ("B/USDT", 300.0), ("C/USDT", 50.0)):
        vs.ecrire(pair, [(j * JOUR_MS, vol) for j in range(120)])
    fold = Fold(0, 0, 90 * JOUR_MS, 91 * JOUR_MS, 120 * JOUR_MS)
    vols = {"A/USDT": 1.0, "B/USDT": 1.0, "C/USDT": 1.0}
    assert univers_du_fold(vs, vols, fold, ["A/USDT", "B/USDT", "C/USDT"], taille=2) == [
        "B/USDT",
        "C/USDT",
    ]


def test_une_paire_sous_le_plancher_de_volatilite_est_ecartee(tmp_path):
    """USD1USDT est 6e par volume et dans aucune liste ecrite a la main."""
    from tbot.data.volume import VolumeStore
    from tbot.validation.folds import JOUR_MS, Fold

    vs = VolumeStore(tmp_path)
    for pair in ("STABLE/USDT", "VRAI/USDT"):
        vs.ecrire(pair, [(j * JOUR_MS, 1000.0) for j in range(120)])
    fold = Fold(0, 0, 90 * JOUR_MS, 91 * JOUR_MS, 120 * JOUR_MS)
    vols = {"STABLE/USDT": 0.01, "VRAI/USDT": 0.9}
    assert univers_du_fold(vs, vols, fold, ["STABLE/USDT", "VRAI/USDT"], taille=2) == [
        "VRAI/USDT"
    ]


def test_une_paire_sans_volume_sur_le_train_est_ecartee_sans_planter(tmp_path):
    from tbot.data.volume import VolumeStore
    from tbot.validation.folds import JOUR_MS, Fold

    vs = VolumeStore(tmp_path)
    vs.ecrire("VIEUX/USDT", [(0, 1000.0)])
    vs.ecrire("BON/USDT", [(j * JOUR_MS, 500.0) for j in range(120)])
    fold = Fold(0, 60 * JOUR_MS, 90 * JOUR_MS, 91 * JOUR_MS, 120 * JOUR_MS)
    vols = {"VIEUX/USDT": 1.0, "BON/USDT": 1.0}
    assert univers_du_fold(vs, vols, fold, ["VIEUX/USDT", "BON/USDT"], taille=2) == [
        "BON/USDT"
    ]


def test_un_univers_de_fold_vide_est_refuse(tmp_path):
    from tbot.data.volume import VolumeStore
    from tbot.validation.folds import JOUR_MS, Fold

    vs = VolumeStore(tmp_path)
    vs.ecrire("STABLE/USDT", [(j * JOUR_MS, 1000.0) for j in range(120)])
    fold = Fold(0, 0, 90 * JOUR_MS, 91 * JOUR_MS, 120 * JOUR_MS)
    with pytest.raises(ValueError, match="aucune paire"):
        univers_du_fold(vs, {"STABLE/USDT": 0.01}, fold, ["STABLE/USDT"], taille=2)
```

- [ ] **Step 2: Vérifier l'échec**

Run: `pytest tests/data/test_universe.py -q -k "fold"`
Attendu : `ImportError: cannot import name 'univers_du_fold'`

- [ ] **Step 3: Implémenter — ajouter à `tbot/data/universe.py`**

```python
PLANCHER_VOL_PCT_H = 0.20
"""Volatilite horaire minimale, calculee DANS LE TRAIN du fold.

Le seuil initial de 0,15 %/h etait inerte : le minimum mesure sur un actif reel
est 0,481 %/h (BTC) sur l'ensemble, et 0,331 %/h sur la pire fenetre de train.
A 0,20 %/h il ecarte les stablecoins sans effleurer un actif reel, et il ne
depend d'aucune liste ecrite a la main — USD1USDT est 6e par volume et n'y figure pas.
"""

FENETRE_VOLUME_JOURS = 30
"""Le classement porte sur les 30 derniers jours du train, jamais au-dela."""


def univers_du_fold(
    volume_store,
    volatilites: dict[str, float],
    fold,
    candidats: list[str],
    taille: int = 60,
    plancher_vol_pct_h: float = PLANCHER_VOL_PCT_H,
) -> list[str]:
    """Univers du fold : les `taille` plus liquides du TRAIN, au-dessus du plancher.

    Aucune information posterieure a `fold.train_fin_ms` n'entre ici. Trier par
    la liquidite d'aujourd'hui vaut +15,3 %/an d'information du futur (mesure :
    ex-ante -8,086 %/mois contre post-hoc -6,893 %/mois, t = 1,99).
    """
    debut = fold.train_fin_ms - FENETRE_VOLUME_JOURS * 86_400_000
    classables: list[tuple[float, str]] = []
    for pair in candidats:
        if volatilites.get(pair, 0.0) < plancher_vol_pct_h:
            continue
        try:
            classables.append((volume_store.moyenne_sur(pair, debut, fold.train_fin_ms), pair))
        except (ValueError, FileNotFoundError):
            # Pas de volume sur la fenetre du train : la paire n'est pas
            # classable a cet instant. Ce n'est pas un zero, c'est une absence.
            continue
    if not classables:
        raise ValueError(
            f"aucune paire classable au fold {fold.index} parmi {len(candidats)} candidats"
        )
    classables.sort(key=lambda x: -x[0])
    return [pair for _, pair in classables[:taille]]
```

- [ ] **Step 4: Vérifier**

Run: `pytest -q`
Attendu : vert.

- [ ] **Step 5: Commit**

```bash
git add tbot/data/universe.py tests/data/test_universe.py
git commit -m "feat(data): univers reconstruit par fold sur le volume du train"
```

---

# LOT C — La statistique de décision

## Task 9 : Le block bootstrap, bloc = jour × section transversale

**Files:**
- Create: `tbot/validation/bootstrap.py`
- Test: `tests/validation/test_bootstrap.py`

**Interfaces:**
- Consumes: `numpy`
- Produces: `intervalle(d_par_jour: dict[int, float], alpha: float = 0.05, n_tirages: int = 20_000, graine: int = 0) -> tuple[float, float]` ; `borne_basse(d_par_jour, alpha=0.05, n_tirages=20_000, graine=0) -> float` ; `couverture_empirique(...) -> float`

C'est le calcul qui autorise, ou non, l'engagement d'argent réel. Le bloc était sous-spécifié sur la dimension qui décide : la corrélation croisée **journalière** entre paires est de **0,526** — et non le 0,189 de l'audit, qui était un rho **1 minute**. Si un bloc valait un couple (paire, jour), le nombre effectif de séries serait `60 / (1 + 59 × 0,526) = 1,87 sur 60`, et l'intervalle serait **5,7× trop étroit**.

**Un bloc est un jour calendaire, toutes paires ouvertes ce jour-là, tiré comme une unité indivisible.** L'entrée de la fonction est donc déjà agrégée par jour : `d_par_jour[jour_ms] = excédent journalier du portefeuille`.

- [ ] **Step 1: Écrire les tests qui échouent**

```python
import numpy as np
import pytest

from tbot.validation.bootstrap import borne_basse, couverture_empirique, intervalle


def test_l_intervalle_encadre_la_moyenne():
    d = {j: 1.0 for j in range(100)}
    bas, haut = intervalle(d, n_tirages=2000)
    assert bas == pytest.approx(1.0)
    assert haut == pytest.approx(1.0)


def test_une_serie_bruitee_donne_un_intervalle_non_degenere():
    rng = np.random.default_rng(1)
    d = {j: float(v) for j, v in enumerate(rng.normal(0.5, 1.0, 400))}
    bas, haut = intervalle(d, n_tirages=4000)
    assert bas < 0.5 < haut
    assert haut - bas > 0.05


def test_la_borne_basse_est_le_quantile_unilateral():
    rng = np.random.default_rng(2)
    d = {j: float(v) for j, v in enumerate(rng.normal(1.0, 1.0, 300))}
    bas_bi, _ = intervalle(d, alpha=0.10, n_tirages=4000, graine=7)
    assert borne_basse(d, alpha=0.05, n_tirages=4000, graine=7) == pytest.approx(bas_bi, abs=1e-9)


def test_le_tirage_est_reproductible():
    rng = np.random.default_rng(3)
    d = {j: float(v) for j, v in enumerate(rng.normal(0.0, 1.0, 200))}
    assert intervalle(d, graine=42, n_tirages=2000) == intervalle(d, graine=42, n_tirages=2000)


def test_une_serie_vide_est_refusee():
    with pytest.raises(ValueError, match="vide"):
        intervalle({}, n_tirages=100)


def test_la_couverture_est_correcte_sur_donnees_synthetiques():
    """Le test bloquant de la spec S7.3 : 95 % +/- 2 points.

    Sans lui, rien ne garantit que l'intervalle qui autorise l'argent reel
    couvre ce qu'il pretend couvrir.
    """
    taux = couverture_empirique(
        moyenne_vraie=0.5, ecart_type=1.0, n_jours=250,
        n_repetitions=400, n_tirages=1500, graine=11,
    )
    assert 0.93 <= taux <= 0.97, f"couverture {taux:.3f} hors de 95 % +/- 2 points"
```

- [ ] **Step 2: Vérifier l'échec**

Run: `pytest tests/validation/test_bootstrap.py -q`
Attendu : `ModuleNotFoundError: No module named 'tbot.validation.bootstrap'`

- [ ] **Step 3: Implémenter**

```python
"""Block bootstrap sur l'excedent journalier.

Un bloc est UN JOUR CALENDAIRE, toutes paires ouvertes ce jour-la, tire comme
une unite indivisible. La correlation croisee journaliere mesuree entre paires
est de 0,526 — et non le 0,189 de l'audit, qui etait un rho 1 minute. Si un bloc
valait un couple (paire, jour), le nombre effectif de series serait 1,87 sur 60
et l'intervalle serait 5,7x trop etroit, sur le chiffre exact qui autorise
l'engagement d'argent reel.
"""

import numpy as np

TAILLE_LOT = 2000
"""Tirages traites par lot, pour borner la memoire : 20 000 x 600 jours en une
seule matrice ferait 96 Mo, et rien n'y oblige."""


def _echantillon(d_par_jour: dict[int, float]) -> np.ndarray:
    if not d_par_jour:
        raise ValueError("serie vide : aucun jour a reechantillonner")
    return np.asarray([d_par_jour[j] for j in sorted(d_par_jour)], dtype=np.float64)


def _moyennes_bootstrap(
    valeurs: np.ndarray, n_tirages: int, graine: int
) -> np.ndarray:
    rng = np.random.default_rng(graine)
    n = valeurs.size
    moyennes = np.empty(n_tirages, dtype=np.float64)
    fait = 0
    while fait < n_tirages:
        lot = min(TAILLE_LOT, n_tirages - fait)
        indices = rng.integers(0, n, size=(lot, n))
        moyennes[fait : fait + lot] = valeurs[indices].mean(axis=1)
        fait += lot
    return moyennes


def intervalle(
    d_par_jour: dict[int, float],
    alpha: float = 0.05,
    n_tirages: int = 20_000,
    graine: int = 0,
) -> tuple[float, float]:
    """Intervalle de confiance bilateral a (1 - alpha) de la moyenne journaliere."""
    if not 0 < alpha < 1:
        raise ValueError(f"alpha doit etre dans ]0,1[, recu {alpha}")
    moyennes = _moyennes_bootstrap(_echantillon(d_par_jour), n_tirages, graine)
    return (
        float(np.quantile(moyennes, alpha / 2)),
        float(np.quantile(moyennes, 1 - alpha / 2)),
    )


def borne_basse(
    d_par_jour: dict[int, float],
    alpha: float = 0.05,
    n_tirages: int = 20_000,
    graine: int = 0,
) -> float:
    """Borne basse UNILATERALE au niveau alpha. C'est elle qui ouvre la porte."""
    if not 0 < alpha < 1:
        raise ValueError(f"alpha doit etre dans ]0,1[, recu {alpha}")
    moyennes = _moyennes_bootstrap(_echantillon(d_par_jour), n_tirages, graine)
    return float(np.quantile(moyennes, alpha))


def couverture_empirique(
    moyenne_vraie: float,
    ecart_type: float,
    n_jours: int,
    n_repetitions: int,
    n_tirages: int = 2000,
    alpha: float = 0.05,
    graine: int = 0,
) -> float:
    """Part des intervalles qui contiennent la moyenne vraie.

    Test bloquant de la spec S7.3 : un intervalle qui n'atteint pas sa
    couverture nominale ment sur exactement le chiffre qui autorise l'argent reel.
    """
    rng = np.random.default_rng(graine)
    couverts = 0
    for r in range(n_repetitions):
        serie = rng.normal(moyenne_vraie, ecart_type, n_jours)
        bas, haut = intervalle(
            dict(enumerate(serie.tolist())), alpha=alpha, n_tirages=n_tirages, graine=r
        )
        couverts += int(bas <= moyenne_vraie <= haut)
    return couverts / n_repetitions
```

- [ ] **Step 4: Vérifier**

Run: `pytest tests/validation/test_bootstrap.py -q`
Attendu : `6 passed`. Si la couverture sort de [0,93 ; 0,97], **ne pas élargir l'intervalle du test** : c'est le bootstrap qui est en cause, rapporter le taux obtenu.

- [ ] **Step 5: Commit**

```bash
git add tbot/validation/bootstrap.py tests/validation/test_bootstrap.py
git commit -m "feat(validation): block bootstrap jour x section transversale, avec test de couverture"
```

---

## Task 10 : Le jackknife de bloc, qui remplace le test de concentration

**Files:**
- Create: `tbot/validation/jackknife.py`
- Test: `tests/validation/test_jackknife.py`

**Interfaces:**
- Consumes: `bootstrap.borne_basse`
- Produces: `Robustesse(complet: float, sans_meilleur: float, sans_queue: float, tient: bool)` frozen ; `jackknife_de_bloc(d_par_jour, alpha=0.05, part_queue=0.05, n_tirages=20_000, graine=0) -> Robustesse`

Le seuil de concentration à 25 % est **inerte là où il devrait mordre et bruyant ailleurs** : sous barrières le gain est plafonné, la part attendue du meilleur trade à n = 80 est de 5,3 à 15,0 %, donc le seuil ne mord que sous n ≈ 10 ; mais à edge réel exactement au seuil il rejette à tort **15,1 à 20,3 %** des runs, et **à n = 80 il rejette 57 à 73 % des stratégies réellement rentables**. Appliqué par jour — le vrai mode de panne du système précédent, 106 entrées le même jour — il rejette 61 à 100 %.

Le remplacement coûte **5 à 11 points de puissance** et répond à la vraie question : le résultat tient-il sans ses meilleurs jours ?

- [ ] **Step 1: Écrire les tests qui échouent**

```python
import numpy as np
import pytest

from tbot.validation.jackknife import jackknife_de_bloc


def test_un_edge_regulier_tient_sans_ses_meilleurs_jours():
    rng = np.random.default_rng(5)
    d = {j: float(v) for j, v in enumerate(rng.normal(0.8, 0.5, 300))}
    r = jackknife_de_bloc(d, n_tirages=3000)
    assert r.tient
    assert r.sans_queue > 0


def test_un_resultat_porte_par_un_seul_jour_ne_tient_pas():
    """Le mode de panne du systeme precedent : 99,2 % du resultat sur un trade."""
    d = {j: -0.01 for j in range(200)}
    d[42] = 50.0
    r = jackknife_de_bloc(d, n_tirages=3000)
    assert r.complet > 0
    assert not r.tient
    assert r.sans_meilleur < 0


def test_les_trois_bornes_sont_ordonnees():
    rng = np.random.default_rng(6)
    d = {j: float(v) for j, v in enumerate(rng.normal(0.5, 1.0, 250))}
    r = jackknife_de_bloc(d, n_tirages=3000)
    assert r.complet >= r.sans_meilleur >= r.sans_queue


def test_une_serie_trop_courte_pour_retirer_une_queue_est_refusee():
    with pytest.raises(ValueError, match="trop courte"):
        jackknife_de_bloc({0: 1.0, 1: 2.0}, n_tirages=100)
```

- [ ] **Step 2: Vérifier l'échec**

Run: `pytest tests/validation/test_jackknife.py -q`
Attendu : `ModuleNotFoundError`

- [ ] **Step 3: Implémenter**

```python
"""Jackknife de bloc : le resultat tient-il sans ses meilleurs jours ?

Remplace le test de concentration a 25 %, mesure comme inerte la ou il devrait
mordre (la part attendue du meilleur trade a n=80 est de 5,3 a 15,0 %, le seuil
ne mord que sous n≈10) et destructeur ailleurs (57 a 73 % des strategies
reellement rentables rejetees a n=80).
"""

import math
from dataclasses import dataclass

from tbot.validation.bootstrap import borne_basse


@dataclass(frozen=True, slots=True)
class Robustesse:
    """Trois bornes basses. `tient` exige que les trois restent positives."""

    complet: float
    sans_meilleur: float
    sans_queue: float
    tient: bool


def jackknife_de_bloc(
    d_par_jour: dict[int, float],
    alpha: float = 0.05,
    part_queue: float = 0.05,
    n_tirages: int = 20_000,
    graine: int = 0,
) -> Robustesse:
    """Borne basse sur l'echantillon complet, sans le meilleur bloc, sans la queue.

    Un edge reel est porte par la masse des jours, pas par quelques-uns. Retirer
    les meilleurs blocs et exiger que la borne reste positive teste exactement ca.
    """
    n_queue = math.ceil(part_queue * len(d_par_jour))
    if len(d_par_jour) <= n_queue + 1:
        raise ValueError(
            f"serie trop courte : {len(d_par_jour)} blocs pour en retirer {n_queue}"
        )
    tries = sorted(d_par_jour.items(), key=lambda kv: kv[1])
    complet = borne_basse(d_par_jour, alpha, n_tirages, graine)
    sans_meilleur = borne_basse(dict(tries[:-1]), alpha, n_tirages, graine)
    sans_queue = borne_basse(dict(tries[:-n_queue]), alpha, n_tirages, graine)
    return Robustesse(
        complet=complet,
        sans_meilleur=sans_meilleur,
        sans_queue=sans_queue,
        tient=complet > 0 and sans_meilleur > 0 and sans_queue > 0,
    )
```

- [ ] **Step 4: Vérifier**

Run: `pytest tests/validation/test_jackknife.py -q`
Attendu : `4 passed`

- [ ] **Step 5: Commit**

```bash
git add tbot/validation/jackknife.py tests/validation/test_jackknife.py
git commit -m "feat(validation): jackknife de bloc en remplacement du test de concentration"
```

---

## Task 11 : Romano-Wolf, le Reality Check pas-à-pas

**Files:**
- Create: `tbot/validation/romano_wolf.py`
- Test: `tests/validation/test_romano_wolf.py`

**Interfaces:**
- Consumes: `numpy`
- Produces: `romano_wolf(d_par_variante: dict[str, dict[int, float]], alpha: float = 0.05, n_tirages: int = 20_000, graine: int = 0) -> dict[str, bool]` ; `bonferroni(d_par_variante, alpha=0.05, n_tirages=20_000, graine=0) -> dict[str, bool]`

Bonferroni suppose des tests indépendants. Les variantes partagent les mêmes données, paires et folds : le **rho inter-variantes mesuré est de 0,695**, soit 1,77 à 4,49 tests effectifs, et le FWER réel tombe à **2,89 % au lieu de 5 %**. Romano-Wolf **réutilise exactement le block bootstrap du §7.3** — on rééchantillonne les **mêmes jours** pour toutes les variantes simultanément — absorbe la corrélation sans l'estimer, et teste l'hypothèse correcte `max_v E[d_t,v] ≤ 0`.

Bonferroni est **conservé comme repli documenté** : conservateur, jamais trompeur.

- [ ] **Step 1: Écrire les tests qui échouent**

```python
import numpy as np
import pytest

from tbot.validation.romano_wolf import bonferroni, romano_wolf


def _variantes(moyennes, n_jours=300, graine=0):
    """Variantes fortement correlees : elles partagent un facteur commun."""
    rng = np.random.default_rng(graine)
    commun = rng.normal(0.0, 1.0, n_jours)
    out = {}
    for nom, mu in moyennes.items():
        propre = rng.normal(0.0, 0.5, n_jours)
        serie = mu + 0.9 * commun + propre
        out[nom] = {j: float(v) for j, v in enumerate(serie)}
    return out


def test_aucune_variante_sans_edge_n_est_retenue():
    d = _variantes({"a": 0.0, "b": 0.0, "c": 0.0}, graine=1)
    assert romano_wolf(d, n_tirages=2000) == {"a": False, "b": False, "c": False}


def test_une_variante_a_fort_edge_est_retenue():
    d = _variantes({"a": 1.5, "b": 0.0, "c": 0.0}, graine=2)
    r = romano_wolf(d, n_tirages=2000)
    assert r["a"] is True
    assert r["b"] is False and r["c"] is False


def test_romano_wolf_est_au_moins_aussi_permissif_que_bonferroni():
    """Il absorbe la correlation au lieu de la subir : rho mesure 0,695."""
    d = _variantes({"a": 0.9, "b": 0.8, "c": 0.0, "d": 0.0}, graine=3)
    rw = romano_wolf(d, n_tirages=3000)
    bf = bonferroni(d, n_tirages=3000)
    assert sum(rw.values()) >= sum(bf.values())


def test_les_variantes_sont_reechantillonnees_sur_les_MEMES_jours():
    """Tirer des jours differents par variante detruirait la correlation
    qu'on cherche justement a absorber."""
    d = _variantes({"a": 0.5, "b": 0.5}, graine=4)
    assert romano_wolf(d, graine=9, n_tirages=2000) == romano_wolf(d, graine=9, n_tirages=2000)


def test_des_variantes_aux_jours_differents_sont_refusees():
    with pytest.raises(ValueError, match="memes jours"):
        romano_wolf({"a": {0: 1.0, 1: 1.0}, "b": {0: 1.0, 2: 1.0}}, n_tirages=100)


def test_un_dictionnaire_vide_est_refuse():
    with pytest.raises(ValueError, match="aucune variante"):
        romano_wolf({}, n_tirages=100)
```

- [ ] **Step 2: Vérifier l'échec**

Run: `pytest tests/validation/test_romano_wolf.py -q`
Attendu : `ModuleNotFoundError`

- [ ] **Step 3: Implémenter**

```python
"""Reality Check de White, version pas-a-pas de Romano-Wolf.

Bonferroni suppose des tests independants. Les variantes partagent les memes
donnees, paires et folds : rho inter-variantes mesure 0,695, soit 1,77 a 4,49
tests effectifs, et un FWER reel de 2,89 % au lieu de 5 %. Romano-Wolf
reechantillonne LES MEMES JOURS pour toutes les variantes simultanement, ce qui
absorbe la correlation sans l'estimer, et teste l'hypothese correcte
max_v E[d_t,v] <= 0.
"""

import numpy as np

from tbot.validation.bootstrap import TAILLE_LOT


def _matrice(d_par_variante: dict[str, dict[int, float]]) -> tuple[list[str], np.ndarray]:
    if not d_par_variante:
        raise ValueError("aucune variante a tester")
    noms = sorted(d_par_variante)
    jours = sorted(d_par_variante[noms[0]])
    for nom in noms:
        if sorted(d_par_variante[nom]) != jours:
            raise ValueError(
                f"la variante {nom!r} ne porte pas les memes jours que {noms[0]!r} : "
                "le reechantillonnage commun est ce qui absorbe la correlation"
            )
    return noms, np.asarray(
        [[d_par_variante[nom][j] for j in jours] for nom in noms], dtype=np.float64
    )


def _stats_bootstrap(donnees: np.ndarray, n_tirages: int, graine: int) -> np.ndarray:
    """Moyennes bootstrap centrees, MEMES jours tires pour toutes les variantes."""
    rng = np.random.default_rng(graine)
    n_var, n_jours = donnees.shape
    observees = donnees.mean(axis=1)
    out = np.empty((n_tirages, n_var), dtype=np.float64)
    fait = 0
    while fait < n_tirages:
        lot = min(TAILLE_LOT, n_tirages - fait)
        indices = rng.integers(0, n_jours, size=(lot, n_jours))
        out[fait : fait + lot] = donnees[:, indices].mean(axis=2).T - observees
        fait += lot
    return out


def romano_wolf(
    d_par_variante: dict[str, dict[int, float]],
    alpha: float = 0.05,
    n_tirages: int = 20_000,
    graine: int = 0,
) -> dict[str, bool]:
    """Quelles variantes battent le benchmark, FWER controle a alpha."""
    noms, donnees = _matrice(d_par_variante)
    observees = donnees.mean(axis=1)
    centrees = _stats_bootstrap(donnees, n_tirages, graine)

    retenues = {nom: False for nom in noms}
    restants = list(range(len(noms)))
    while restants:
        ordre = sorted(restants, key=lambda i: -observees[i])
        candidat = ordre[0]
        seuil = float(np.quantile(centrees[:, restants].max(axis=1), 1 - alpha))
        if observees[candidat] <= seuil:
            break
        retenues[noms[candidat]] = True
        restants.remove(candidat)
    return retenues


def bonferroni(
    d_par_variante: dict[str, dict[int, float]],
    alpha: float = 0.05,
    n_tirages: int = 20_000,
    graine: int = 0,
) -> dict[str, bool]:
    """Repli conservateur, jamais trompeur. Conserve pour comparaison."""
    from tbot.validation.bootstrap import borne_basse

    noms, _ = _matrice(d_par_variante)
    seuil = alpha / len(noms)
    return {
        nom: borne_basse(d_par_variante[nom], seuil, n_tirages, graine) > 0 for nom in noms
    }
```

- [ ] **Step 4: Vérifier**

Run: `pytest tests/validation/test_romano_wolf.py -q`
Attendu : `6 passed`

- [ ] **Step 5: Commit**

```bash
git add tbot/validation/romano_wolf.py tests/validation/test_romano_wolf.py
git commit -m "feat(validation): Reality Check pas-a-pas de Romano-Wolf, repli Bonferroni"
```

---

# LOT D — Les baselines, le registre, l'orchestration

## Task 12 : Les quatre lignes de référence

**Files:**
- Create: `tbot/validation/baselines.py`
- Test: `tests/validation/test_baselines.py`

**Interfaces:**
- Consumes: `Candle`, `pnl_net`, `Barrieres`, `evaluer`, `Fold`
- Produces: `Courbe(nom: str, equity_par_jour: dict[int, float])` avec `.rendements() -> dict[int, float]` ; `buy_and_hold(prix_par_paire, fold, fee_bps, spread_bps, rebalance_jours=30) -> Courbe` ; `buy_and_hold_btc(prix_btc, fold, fee_bps, spread_bps) -> Courbe` ; `long_aleatoire(prix_par_paire, fold, barrieres, n_trades, fee_bps, spread_bps, graine) -> Courbe` ; `cash(fold) -> Courbe` ; `excedent(a: Courbe, b: Courbe) -> dict[int, float]`

Quatre décisions que le design initial ne tranchait pas, et qui changent les chiffres :

- **Le buy-and-hold équipondéré est rebalancé mensuellement**, coûts facturés. Sans rebalancement il dérive vers une concentration sur les gagnants et cesse d'être équipondéré.
- **Il paie les mêmes coûts que la stratégie.** Un B&H sans coûts truquerait la comparaison en sa faveur.
- **Les baselines ne passent pas par `position_size`.** Le plafond de 25 % ferait déployer 25 % du capital à la stratégie contre 100 % au B&H : la comparaison serait faussée d'un facteur 4.
- **Le cash vaut exactement 0 %**, sans coût, par construction — c'est le zéro de référence, et c'est la contrainte qui mord.

- [ ] **Step 1: Écrire les tests qui échouent**

```python
import pytest

from tbot.validation.baselines import Courbe, buy_and_hold, cash, excedent
from tbot.validation.folds import JOUR_MS, Fold

FOLD = Fold(0, 0, 10 * JOUR_MS, 11 * JOUR_MS, 20 * JOUR_MS)


def prix_plats(n_jours: int, valeur: float = 100.0) -> dict[int, float]:
    return {j * JOUR_MS: valeur for j in range(n_jours)}


def test_le_cash_vaut_exactement_zero():
    """Le zero de reference, et la contrainte qui mord : un B&H a -78 % se bat
    en ne passant aucun ordre."""
    c = cash(FOLD)
    assert all(v == pytest.approx(1.0) for v in c.equity_par_jour.values())
    assert all(r == 0.0 for r in c.rendements().values())


def test_un_marche_plat_laisse_le_buy_and_hold_sous_zero():
    """Il paie l'aller-retour : un B&H sans couts truquerait la comparaison."""
    prix = {"A/USDT": prix_plats(20), "B/USDT": prix_plats(20)}
    c = buy_and_hold(prix, FOLD, fee_bps=10.0, spread_bps=5.0)
    final = c.equity_par_jour[max(c.equity_par_jour)]
    assert final < 1.0, f"equity finale {final} : les couts ne sont pas factures"


def test_le_buy_and_hold_suit_le_marche():
    prix = {"A/USDT": {j * JOUR_MS: 100.0 * (1.01**j) for j in range(20)}}
    c = buy_and_hold(prix, FOLD, fee_bps=0.0, spread_bps=0.0)
    assert c.equity_par_jour[max(c.equity_par_jour)] > 1.05


def test_le_rebalancement_ramene_les_poids_a_l_equiponderation():
    """Sans rebalancement, un B&H equipondere derive vers les gagnants et
    cesse d'etre equipondere."""
    prix = {
        "FUSEE/USDT": {j * JOUR_MS: 100.0 * (1.2**j) for j in range(20)},
        "PLAT/USDT": prix_plats(20),
    }
    avec = buy_and_hold(prix, FOLD, fee_bps=0.0, spread_bps=0.0, rebalance_jours=1)
    sans = buy_and_hold(prix, FOLD, fee_bps=0.0, spread_bps=0.0, rebalance_jours=10_000)
    dernier = max(avec.equity_par_jour)
    assert avec.equity_par_jour[dernier] < sans.equity_par_jour[dernier]


def test_l_excedent_est_la_difference_des_rendements_journaliers():
    a = Courbe("a", {0: 1.0, JOUR_MS: 1.10, 2 * JOUR_MS: 1.21})
    b = Courbe("b", {0: 1.0, JOUR_MS: 1.05, 2 * JOUR_MS: 1.05})
    d = excedent(a, b)
    assert d[JOUR_MS] == pytest.approx(0.05)
    assert d[2 * JOUR_MS] == pytest.approx(0.10)


def test_deux_courbes_aux_jours_differents_sont_refusees():
    a = Courbe("a", {0: 1.0, JOUR_MS: 1.1})
    b = Courbe("b", {0: 1.0, 2 * JOUR_MS: 1.1})
    with pytest.raises(ValueError, match="memes jours"):
        excedent(a, b)
```

- [ ] **Step 2: Vérifier l'échec**

Run: `pytest tests/validation/test_baselines.py -q`
Attendu : `ModuleNotFoundError`

- [ ] **Step 3: Implémenter**

Écrire `tbot/validation/baselines.py` avec :

- `Courbe`, dataclass gelée portant `nom` et `equity_par_jour`, dont `rendements()` renvoie les variations relatives d'un jour au suivant (le premier jour n'a pas de rendement).
- `cash(fold)` : équity constante à 1,0 sur chaque jour du test. Aucun coût — c'est la définition du zéro.
- `buy_and_hold(prix_par_paire, fold, fee_bps, spread_bps, rebalance_jours=30)` : équipondération à l'entrée, coût d'aller-retour facturé une fois à l'entrée et une fois à la sortie via `round_trip_cost`, rebalancement tous les `rebalance_jours` avec facturation du volume échangé.
- `buy_and_hold_btc(prix_btc, fold, fee_bps, spread_bps)` : cas particulier à une paire.
- `long_aleatoire(prix_par_paire, fold, barrieres, n_trades, fee_bps, spread_bps, graine)` : `n_trades` instants d'entrée tirés **uniformément** sur la fenêtre de test, sorties évaluées par `evaluer` de la Task 3, PnL par `pnl_net`. Le nombre de trades vient de la stratégie et n'est connu qu'après coup : le passer en paramètre explicite, et **documenter** que la baseline est donc calculée *après* la stratégie du même fold.
- `excedent(a, b)` : `d_t = r_a,t − r_b,t`, refuse deux courbes aux jours différents.

Contraintes : aucune fonction ne dépasse 60 lignes — extraire le rebalancement dans une aide. **Aucun appel à `position_size`** : les baselines déploient 100 % du capital, la normalisation du verdict se fait en pourcentage du notionnel des deux côtés.

- [ ] **Step 4: Vérifier**

Run: `pytest tests/validation/test_baselines.py -q && python tools/check_limits.py tbot`
Attendu : `6 passed`, `0 violation(s)`

- [ ] **Step 5: Commit**

```bash
git add tbot/validation/baselines.py tests/validation/test_baselines.py
git commit -m "feat(validation): les quatre lignes de reference, couts factures des deux cotes"
```

---

## Task 13 : Le registre append-only du budget de multiplicité

**Files:**
- Create: `tbot/validation/registre.py`
- Test: `tests/validation/test_registre.py`

**Interfaces:**
- Consumes: `hashlib`, `json`
- Produces: `hash_grille(variantes: list[dict]) -> str` ; `Registre(chemin: Path)` avec `.enregistrer(hash_grille, alpha_consomme, verdict, sha_git, hash_donnees) -> None`, `.alpha_disponible() -> float`, `.campagnes() -> list[dict]`, `.verifier_grille(hash_attendu) -> None` ; `ALPHA_TOTAL = 0.05`

Trois campagnes à FWER 5 % font **14,3 %** global : une chance sur sept d'engager de l'argent sur du bruit. Le budget est `α_c = 5 % × 2^(−c)`, dont la somme reste sous 5 % quel que soit le nombre de campagnes. **Une règle en markdown n'est pas contraignante ; un registre lu par le code l'est.**

- [ ] **Step 1: Écrire les tests qui échouent**

```python
import pytest

from tbot.validation.registre import ALPHA_TOTAL, Registre, hash_grille


def test_le_hash_de_grille_est_stable_et_discriminant():
    g1 = [{"horizon": "12h", "tp": 2.0, "sl": 1.0}]
    g2 = [{"horizon": "12h", "tp": 2.0, "sl": 1.5}]
    assert hash_grille(g1) == hash_grille(g1)
    assert hash_grille(g1) != hash_grille(g2)


def test_le_hash_ne_depend_pas_de_l_ordre_des_variantes():
    a = {"horizon": "12h", "tp": 2.0, "sl": 1.0}
    b = {"horizon": "4h", "tp": 3.0, "sl": 3.0}
    assert hash_grille([a, b]) == hash_grille([b, a])


def test_le_budget_alpha_se_divise_par_deux_a_chaque_campagne(tmp_path):
    r = Registre(tmp_path / "registre.jsonl")
    assert r.alpha_disponible() == pytest.approx(ALPHA_TOTAL / 2)
    r.enregistrer("h1", r.alpha_disponible(), "0/8", "abc123", "d1")
    assert r.alpha_disponible() == pytest.approx(ALPHA_TOTAL / 4)


def test_la_somme_des_alphas_reste_sous_le_total(tmp_path):
    r = Registre(tmp_path / "registre.jsonl")
    total = 0.0
    for i in range(10):
        a = r.alpha_disponible()
        total += a
        r.enregistrer(f"h{i}", a, "0/8", "sha", "d")
    assert total < ALPHA_TOTAL


def test_le_registre_est_append_only(tmp_path):
    chemin = tmp_path / "registre.jsonl"
    r = Registre(chemin)
    r.enregistrer("h1", 0.025, "0/8", "sha1", "d1")
    r.enregistrer("h2", 0.0125, "1/8", "sha2", "d2")
    assert len(Registre(chemin).campagnes()) == 2


def test_une_grille_non_conforme_est_refusee(tmp_path):
    """Le lanceur doit REFUSER de produire un verdict si la grille executee
    ne correspond pas a celle qui a ete gelee."""
    r = Registre(tmp_path / "registre.jsonl")
    r.enregistrer("hash_gele", 0.025, "en cours", "sha", "d")
    r.verifier_grille("hash_gele")
    with pytest.raises(ValueError, match="grille"):
        r.verifier_grille("hash_different")


def test_verifier_une_grille_sur_un_registre_vide_est_refuse(tmp_path):
    with pytest.raises(ValueError, match="aucune campagne"):
        Registre(tmp_path / "registre.jsonl").verifier_grille("h")
```

- [ ] **Step 2: Vérifier l'échec**

Run: `pytest tests/validation/test_registre.py -q`
Attendu : `ModuleNotFoundError`

- [ ] **Step 3: Implémenter**

```python
"""Registre append-only du budget de multiplicite inter-campagnes.

Trois campagnes a FWER 5 % font 14,3 % global : une chance sur sept d'engager
de l'argent sur du bruit. Le budget alpha_c = 5 % x 2^(-c) garde la somme sous
5 % quel que soit le nombre de campagnes.

Une regle ecrite en markdown n'est pas contraignante. Ce registre l'est parce
que le lanceur le LIT et REFUSE de produire un verdict hors grille.
"""

import hashlib
import json
from pathlib import Path

ALPHA_TOTAL = 0.05


def hash_grille(variantes: list[dict]) -> str:
    """Empreinte stable d'une grille, independante de l'ordre des variantes."""
    if not variantes:
        raise ValueError("une grille vide n'a pas d'empreinte")
    canonique = sorted(json.dumps(v, sort_keys=True) for v in variantes)
    return hashlib.sha256("\n".join(canonique).encode()).hexdigest()[:16]


class Registre:
    """Journal append-only des campagnes et du budget alpha consomme."""

    def __init__(self, chemin: str | Path):
        self.chemin = Path(chemin)
        self.chemin.parent.mkdir(parents=True, exist_ok=True)

    def campagnes(self) -> list[dict]:
        if not self.chemin.exists():
            return []
        return [
            json.loads(l) for l in self.chemin.read_text().splitlines() if l.strip()
        ]

    def alpha_disponible(self) -> float:
        """alpha_c = ALPHA_TOTAL x 2^-(c+1), somme geometrique < ALPHA_TOTAL."""
        return ALPHA_TOTAL * 0.5 ** (len(self.campagnes()) + 1)

    def enregistrer(
        self,
        hash_de_grille: str,
        alpha_consomme: float,
        verdict: str,
        sha_git: str,
        hash_donnees: str,
    ) -> None:
        ligne = {
            "campagne": len(self.campagnes()),
            "hash_grille": hash_de_grille,
            "alpha_consomme": alpha_consomme,
            "verdict": verdict,
            "sha_git": sha_git,
            "hash_donnees": hash_donnees,
        }
        with self.chemin.open("a") as f:
            f.write(json.dumps(ligne, sort_keys=True) + "\n")

    def verifier_grille(self, hash_attendu: str) -> None:
        """Leve si la grille executee n'est pas celle qui a ete gelee.

        C'est ce qui rend la regle contraignante : sans cette verification,
        « la grille est gelee » n'est qu'une intention.
        """
        campagnes = self.campagnes()
        if not campagnes:
            raise ValueError("aucune campagne enregistree : rien a verifier")
        gele = campagnes[-1]["hash_grille"]
        if gele != hash_attendu:
            raise ValueError(
                f"grille executee ({hash_attendu}) differente de la grille gelee "
                f"({gele}) — aucun verdict ne peut etre produit"
            )
```

- [ ] **Step 4: Vérifier**

Run: `pytest tests/validation/test_registre.py -q`
Attendu : `7 passed`

- [ ] **Step 5: Commit**

```bash
git add tbot/validation/registre.py tests/validation/test_registre.py
git commit -m "feat(validation): registre append-only du budget de multiplicite"
```

---

## Task 14 : Le magasin en colonnes, préalable au portefeuille

**Files:**
- Create: `tbot/data/colonnes.py`
- Test: `tests/data/test_colonnes.py`

**Interfaces:**
- Consumes: `pandas`, `numpy`
- Produces: `PaireColonnes(pair, open_time_ms, open, high, low, close, volume)` — six `np.ndarray` alignés ; `charger(racine, pair) -> PaireColonnes` ; `fenetre(paire_colonnes, debut_ms, fin_ms) -> PaireColonnes` ; `MarcheAligne(paires: dict[str, PaireColonnes])` avec `.horodatages() -> np.ndarray` et `.prix_a(indice) -> dict[str, tuple[float, float, float, float]]`

**Pourquoi cette tâche existe :** la spec §2.2 retient le régime **portefeuille** (K = 3 à 5 positions simultanées). Simuler un portefeuille exige toutes les paires en **pas de temps synchronisé** — on ne peut pas décider d'ouvrir sur ETH sans savoir combien de positions sont déjà ouvertes ailleurs. Or 60 paires en objets `Candle` font **60 × 543 Mo = 32 Go**, infaisable.

En colonnes numpy, le gain mesuré est de **×10,9** : ~3 Go pour l'univers entier, et la matérialisation des `Candle` — qui représente **95 % du coût de chargement** (1,211 s sur 1,28 s) — disparaît du chemin chaud. Ce n'est pas une optimisation, c'est ce qui rend le régime retenu réalisable.

- [ ] **Step 1: Écrire les tests qui échouent**

```python
import numpy as np
import pytest

from tbot.data.colonnes import MarcheAligne, charger, fenetre
from tbot.data.klines import KlineStore


def test_le_chargement_rend_six_colonnes_alignees(tmp_path):
    KlineStore(tmp_path).ecrire("BTC/USDT", bougies_de_test(100))
    c = charger(tmp_path, "BTC/USDT")
    tailles = {a.size for a in (c.open_time_ms, c.open, c.high, c.low, c.close, c.volume)}
    assert tailles == {100}
    assert c.open_time_ms.dtype == np.int64


def test_l_empreinte_memoire_est_bien_moindre_qu_en_objets(tmp_path):
    """x10,9 mesure : c'est ce qui fait tenir 60 paires en memoire."""
    store = KlineStore(tmp_path)
    store.ecrire("BTC/USDT", bougies_de_test(50_000))
    colonnes = charger(tmp_path, "BTC/USDT")
    octets_colonnes = sum(
        a.nbytes for a in (colonnes.open_time_ms, colonnes.open, colonnes.high,
                           colonnes.low, colonnes.close, colonnes.volume)
    )
    import sys
    objets = store.lire("BTC/USDT")
    octets_objets = len(objets) * sys.getsizeof(objets[0])
    assert octets_colonnes < octets_objets / 5


def test_la_fenetre_borne_sans_recopier_tout(tmp_path):
    KlineStore(tmp_path).ecrire("BTC/USDT", bougies_de_test(100))
    c = charger(tmp_path, "BTC/USDT")
    f = fenetre(c, 10 * 60_000, 20 * 60_000)
    assert f.open_time_ms[0] == 10 * 60_000
    assert f.open_time_ms[-1] < 20 * 60_000


def test_le_marche_aligne_expose_un_axe_temporel_commun(tmp_path):
    store = KlineStore(tmp_path)
    store.ecrire("A/USDT", bougies_de_test(100))
    store.ecrire("B/USDT", bougies_de_test(100))
    m = MarcheAligne({p: charger(tmp_path, p) for p in ("A/USDT", "B/USDT")})
    assert m.horodatages().size == 100
    prix = m.prix_a(0)
    assert set(prix) == {"A/USDT", "B/USDT"}


def test_une_paire_absente_a_un_horodatage_est_signalee_absente(tmp_path):
    """Fail-closed : une paire qui ne cote pas a cet instant n'est pas a zero,
    elle est absente — et on ne peut pas y ouvrir de position."""
    store = KlineStore(tmp_path)
    store.ecrire("A/USDT", bougies_de_test(100))
    store.ecrire("B/USDT", bougies_de_test(50))
    m = MarcheAligne({p: charger(tmp_path, p) for p in ("A/USDT", "B/USDT")})
    assert "B/USDT" not in m.prix_a(m.horodatages().size - 1)
```

- [ ] **Step 2: Vérifier l'échec**

Run: `pytest tests/data/test_colonnes.py -q`
Attendu : `ModuleNotFoundError: No module named 'tbot.data.colonnes'`

- [ ] **Step 3: Implémenter**

`charger` lit le Parquet **directement en colonnes numpy**, sans jamais construire de `Candle` :

```python
def charger(racine: Path, pair: str) -> PaireColonnes:
    """Lit une paire en colonnes numpy, sans materialiser un seul Candle.

    La materialisation represente 95 % du cout de chargement (1,211 s sur 1,28 s)
    et un facteur 10,9 en memoire. Le regime portefeuille exige 60 paires
    simultanement : en objets ce serait 32 Go, en colonnes ~3 Go.
    """
    chemin = Path(racine) / f"{pair.replace('/', '_')}.parquet"
    if not chemin.exists():
        raise FileNotFoundError(f"aucune donnee stockee pour {pair!r} ({chemin})")
    df = pd.read_parquet(chemin).sort_values("open_time_ms")
    return PaireColonnes(
        pair=pair,
        open_time_ms=df["open_time_ms"].to_numpy(dtype=np.int64),
        open=df["open"].to_numpy(dtype=np.float64),
        high=df["high"].to_numpy(dtype=np.float64),
        low=df["low"].to_numpy(dtype=np.float64),
        close=df["close"].to_numpy(dtype=np.float64),
        volume=df["volume"].to_numpy(dtype=np.float64),
    )
```

`MarcheAligne` construit l'union triée des horodatages et, pour chaque paire, un tableau d'indices vers ses propres colonnes — `-1` là où la paire ne cote pas. `prix_a(indice)` **omet** les paires absentes de son dictionnaire : une paire qui ne cote pas n'est pas à zéro, elle est absente, et on ne peut pas y ouvrir de position.

- [ ] **Step 4: Mesurer sur une paire réelle**

```bash
python - <<'PY'
import sys, time, tracemalloc; sys.path.insert(0, ".")
from pathlib import Path
from tbot.data.colonnes import charger
from tbot.data.klines import KlineStore
pair = KlineStore(Path("data/klines")).paires_disponibles()[0]
tracemalloc.start(); t0 = time.perf_counter()
c = charger(Path("data/klines"), pair)
col_s, col_m = time.perf_counter() - t0, tracemalloc.get_traced_memory()[1]
tracemalloc.reset_peak(); t0 = time.perf_counter()
KlineStore(Path("data/klines")).lire(pair)
obj_s, obj_m = time.perf_counter() - t0, tracemalloc.get_traced_memory()[1]
print(f"colonnes : {col_s:.2f} s, {col_m/1e6:.0f} Mo")
print(f"objets   : {obj_s:.2f} s, {obj_m/1e6:.0f} Mo  -> x{obj_m/col_m:.1f} memoire, x{obj_s/col_s:.1f} temps")
PY
```

Attendu : un facteur mémoire de l'ordre de 10. **Rapporter les chiffres bruts** — ils décident si les 60 paires tiennent.

- [ ] **Step 5: Commit**

```bash
git add tbot/data/colonnes.py tests/data/test_colonnes.py
git commit -m "feat(data): magasin en colonnes numpy, prealable au regime portefeuille"
```

---

## Task 14bis : L'orchestrateur de campagne, au niveau portefeuille

**Files:**
- Create: `tbot/validation/campagne.py`
- Test: `tests/validation/test_campagne.py`

**Interfaces:**
- Consumes: `MarcheAligne`, `charger`, `Fold`, `decouper`, `Barrieres`, `evaluer`, `Ledger`, `Journal`, `univers_du_fold`, `baselines`
- Produces: `Variante(nom, horizon_ms, barrieres, spread_bps)` frozen ; `run_id_de(fold_index, variante) -> str` ; `executer(racine_klines, folds, variantes, strategie_fabrique, racine_bases, k_max=3) -> dict[str, dict[int, float]]` ; `effet_minimal_detectable(sigma, n, alpha) -> float`

**Le régime est celui du portefeuille**, décidé au §2.2 de la spec : `k_max` positions simultanées **toutes paires confondues**, avancées en pas de temps synchronisé. Un rejeu mono-paire indépendant mesurerait un système ~1 000× plus rapide que celui qu'on déploie.

**Le `run_id` ne porte plus la paire** — un portefeuille est un seul ledger par (fold, variante), sinon la contrainte de `k_max` ne peut pas être appliquée. C'est aussi ce qui rend `open_notional` calculable : le §6.3 de la spec exige qu'il soit propagé, et le plafond portefeuille de 75 % n'est opposant qu'à cette condition.

**L'isolation reste par fold** : un `Ledger` et un `Journal` neufs par couple (fold, variante). Sans cela, `cash()` cumule tout le run et la taille de position dérive de **−26,2 %** entre le fold 0 et le fold 5.

- [ ] **Step 1: Écrire les tests qui échouent**

```python
def test_le_run_id_distingue_fold_et_variante_mais_pas_la_paire():
    """Un portefeuille est UN ledger : sinon k_max ne peut pas etre applique."""
    v = Variante("12h_2:1", 12 * 3600_000, Barrieres(2.0, 1.0), 5.0)
    assert run_id_de(0, v) != run_id_de(1, v)
    assert "USDT" not in run_id_de(0, v)


def test_le_nombre_de_positions_simultanees_est_borne(tmp_path):
    """K = 3 a 5 : c'est le regime retenu au S2.2, et il n'est applicable
    que si toutes les paires avancent en pas de temps synchronise."""
    preparer_marche(tmp_path, paires=10, n_bougies=2000)
    executer(tmp_path / "klines", folds_de_test(1), variantes_de_test(1),
             strategie_fabrique=lambda: StrategieToujours(),
             racine_bases=tmp_path / "bases", k_max=3)
    assert max_positions_simultanees(tmp_path / "bases") <= 3


def test_l_open_notional_reel_est_propage(tmp_path):
    """Code en dur a 0.0, le plafond portefeuille de 75 % n'est JAMAIS opposant."""
    preparer_marche(tmp_path, paires=10, n_bougies=2000)
    executer(tmp_path / "klines", folds_de_test(1), variantes_de_test(1),
             strategie_fabrique=lambda: StrategieToujours(),
             racine_bases=tmp_path / "bases", k_max=5)
    assert exposition_max(tmp_path / "bases") <= 0.75 + 1e-9


def test_les_folds_sont_isoles(tmp_path):
    preparer_marche(tmp_path, paires=3, n_bougies=5000)
    executer(tmp_path / "klines", folds_de_test(3), variantes_de_test(1),
             strategie_fabrique=lambda: StrategieUneFois(),
             racine_bases=tmp_path / "bases")
    assert len(set(capitaux_initiaux_par_fold(tmp_path / "bases"))) == 1


def test_l_effet_minimal_detectable_croit_quand_alpha_baisse():
    assert effet_minimal_detectable(1.0, 100, 0.05) < effet_minimal_detectable(1.0, 100, 0.00625)


def test_l_effet_minimal_detectable_decroit_en_racine_de_n():
    a = effet_minimal_detectable(1.0, 100, 0.05)
    assert effet_minimal_detectable(1.0, 400, 0.05) == pytest.approx(a / 2, rel=0.02)
```

- [ ] **Step 2: Vérifier l'échec**

Run: `pytest tests/validation/test_campagne.py -q`
Attendu : `ModuleNotFoundError`

- [ ] **Step 3: Implémenter**

`executer` procède ainsi, pour chaque couple (fold, variante) :

1. `univers_du_fold` donne les paires du fold, sur le volume du train.
2. Ces paires seulement sont chargées en colonnes et assemblées en `MarcheAligne` — l'univers du fold, pas les 60.
3. Un `Ledger` et un `Journal` neufs, le journal en **mode batch**, un `flush()` en fin de fold.
4. Boucle sur l'axe temporel commun. À chaque pas : évaluer les barrières de **toutes** les positions ouvertes, fermer celles qui sont touchées, puis — si moins de `k_max` positions sont ouvertes — interroger la stratégie sur chaque paire disponible. Les entrées se remplissent à l'ouverture du pas **suivant**, comme en Task 4.
5. `position_size` reçoit le **vrai** `open_notional`, somme des notionnels ouverts.
6. En fin de fold, toute position encore ouverte est fermée d'office à la dernière barre du test — **aucun débordement**, 10,00 % des entrées à 3 jours en produiraient sinon.

Découper en `_avancer_un_pas`, `_ouvrir_si_possible` et `_cloturer_fold` : aucune fonction au-dessus de 60 lignes.

- [ ] **Step 4: Vérifier**

Run: `pytest tests/validation/test_campagne.py -q && python tools/check_limits.py tbot`
Attendu : `6 passed`, `0 violation(s)`

- [ ] **Step 5: Commit**

```bash
git add tbot/validation/campagne.py tests/validation/test_campagne.py
git commit -m "feat(validation): orchestrateur portefeuille, k_max borne, open_notional propage"
```

---

## Task 15 : La passe de paramétrisation qui gèle la grille

**Files:**
- Create: `scripts/parametriser_grille.py`
- Test: `tests/scripts/test_parametriser_grille.py`

**Interfaces:**
- Consumes: `KlineStore`, `Barrieres`, `evaluer`, `effet_minimal_detectable`, `hash_grille`
- Produces: `mesurer_combinaison(bougies, horizon_ms, barrieres, cout_pct) -> dict` ; script produisant `data/grille_candidate.md` et `data/grille_gelee.json`

**La grille n'est pas gelée par raisonnement, elle est gelée par mesure.** Le design initial l'avait figée sur l'axe qui ne discrimine pas : entre 12 h et 3 j, seuls **5 % des trades** diffèrent (455,7 contre 448,0 par 30 jours), tandis que l'échelle de barrière — retirée au motif qu'elle serait « déjà couverte » — fait passer de **448,0 à 110,5 trades**. Et deux contraintes de la spec parente se contredisent : `TP ≥ 2 %` et `SL ≥ 2 × p75` donnent, à 12 h, un TP de 18,9 % sous un rapport 2:1.

- [ ] **Step 1: Écrire les tests qui échouent**

```python
def test_la_mesure_rend_les_quatre_grandeurs_qui_decident():
    bougies = bougies_synthetiques(n=5000, derive=0.0, bruit=0.005, graine=1)
    m = mesurer_combinaison(bougies, horizon_ms=4 * 3600_000,
                            barrieres=Barrieres(3.0, 1.5), cout_pct=0.27)
    for cle in ("n_trades", "part_time_stop", "part_tp", "edge_minimal_detectable"):
        assert cle in m


def test_une_barriere_plus_large_produit_moins_de_trades():
    """C'est l'axe qui discrimine : 448 -> 110 trades par 30 jours."""
    bougies = bougies_synthetiques(n=20000, derive=0.0, bruit=0.005, graine=2)
    serre = mesurer_combinaison(bougies, 4 * 3600_000, Barrieres(2.0, 1.0), 0.27)
    large = mesurer_combinaison(bougies, 4 * 3600_000, Barrieres(8.0, 4.0), 0.27)
    assert large["n_trades"] < serre["n_trades"]


def test_un_horizon_plus_long_reduit_la_part_de_time_stop():
    """61,7 % a 1 h, 0,1 % a 3 j : au-dela de 12 h l'horizon ne discrimine plus."""
    bougies = bougies_synthetiques(n=20000, derive=0.0, bruit=0.005, graine=3)
    court = mesurer_combinaison(bougies, 3600_000, Barrieres(3.0, 1.5), 0.27)
    long_ = mesurer_combinaison(bougies, 72 * 3600_000, Barrieres(3.0, 1.5), 0.27)
    assert long_["part_time_stop"] < court["part_time_stop"]


def test_la_contrainte_de_stop_est_signalee_et_non_contournee():
    """TP >= 2 % et SL >= 2 x p75 sont incompatibles a 12 h : la mesure doit
    le DIRE, pas choisir en silence laquelle relacher."""
    bougies = bougies_synthetiques(n=20000, derive=0.0, bruit=0.02, graine=4)
    m = mesurer_combinaison(bougies, 12 * 3600_000, Barrieres(2.0, 1.0), 0.27)
    assert "stop_sous_le_bruit" in m
    assert isinstance(m["stop_sous_le_bruit"], bool)
```

- [ ] **Step 2: Vérifier l'échec**

Run: `pytest tests/scripts/test_parametriser_grille.py -q`
Attendu : `ModuleNotFoundError`

- [ ] **Step 3: Implémenter**

`mesurer_combinaison` ouvre une position à chaque barre éligible d'un échantillon, la suit jusqu'à la première barrière touchée ou l'expiration de l'horizon, et renvoie :

- `n_trades` : nombre de trades non chevauchants sur la fenêtre
- `part_time_stop`, `part_tp`, `part_sl` : répartition des motifs de sortie
- `edge_minimal_detectable` : via `effet_minimal_detectable(sigma_mesure, n_trades, alpha)`
- `stop_sous_le_bruit` : vrai si `sl_pct < 2 × p75(|r|)` sur l'horizon — **signalé, jamais corrigé en silence**
- `p75_bruit_pct` : la valeur mesurée, pour que l'arbitrage soit lisible

Le script balaie une grille de candidats — horizons `{1 h, 4 h, 12 h, 3 j}` × échelles TP `{2 %, 3 %, 5 %, 8 %}` × rapports `{2:1, 1:1}` — sur un échantillon de paires, écrit le tableau dans `data/grille_candidate.md`, et **s'arrête là**. Le gel est un geste humain : c'est l'opérateur qui choisit les 4 à 6 variantes et lance `--geler`, qui écrit `data/grille_gelee.json` avec son hash.

- [ ] **Step 4: Vérifier et exécuter**

```bash
pytest tests/scripts/test_parametriser_grille.py -q
python scripts/parametriser_grille.py --paires 10
head -30 data/grille_candidate.md
```

Attendu : le tableau montre où l'horizon cesse de discriminer et où la contrainte de stop devient incompatible. **Rapporter le tableau brut** — c'est lui qui décide de la grille, pas un raisonnement.

- [ ] **Step 5: Commit**

```bash
git add scripts/parametriser_grille.py tests/scripts/test_parametriser_grille.py
git commit -m "feat(scripts): passe de mesure qui gele la grille sur l'axe qui discrimine"
```

---

## Task 16 : Le lanceur de campagne

**Files:**
- Create: `scripts/lancer_campagne.py`
- Test: `tests/scripts/test_lancer_campagne.py`

**Interfaces:**
- Consumes: tout ce qui précède
- Produces: script produisant `data/campagne_<hash>.md` et une ligne de registre ; code de sortie non nul si une garde échoue

Le lanceur porte les garde-fous qui rendent les règles contraignantes.

- [ ] **Step 1: Écrire les tests qui échouent**

```python
def test_le_lanceur_refuse_une_grille_hors_registre(tmp_path):
    """Sans cette verification, « la grille est gelee » n'est qu'une intention."""
    registre = Registre(tmp_path / "registre.jsonl")
    registre.enregistrer("hash_gele", 0.025, "en cours", "sha", "d")
    with pytest.raises(ValueError, match="grille"):
        verifier_avant_run(registre, hash_execute="autre_hash")


def test_la_declaration_ex_ante_marque_les_variantes_sous_puissantes():
    """Une variante dont la porte statistique depasse la porte economique
    ne doit jamais voir son echec lu comme une absence d'edge."""
    lignes = declaration_ex_ante(
        variantes=[{"nom": "12h_2:1", "sigma": 1.375, "n": 100},
                   {"nom": "1h_2:1", "sigma": 0.914, "n": 5000}],
        alpha=0.00833, edge_economique=0.412,
    )
    par_nom = {l["nom"]: l for l in lignes}
    assert par_nom["12h_2:1"]["sous_puissante"] is True
    assert par_nom["1h_2:1"]["sous_puissante"] is False


def test_le_verdict_zero_sur_n_est_final(tmp_path):
    """Trois continuations legitimes, et trois seulement. Aucune 9e variante."""
    registre = Registre(tmp_path / "registre.jsonl")
    consigner_verdict(registre, hash_grille="h", alpha=0.025, retenues={},
                      sha_git="sha", hash_donnees="d")
    derniere = registre.campagnes()[-1]
    assert derniere["verdict"].startswith("0/")


def test_le_budget_alpha_decroit_apres_une_campagne(tmp_path):
    registre = Registre(tmp_path / "registre.jsonl")
    avant = registre.alpha_disponible()
    consigner_verdict(registre, "h", avant, {}, "sha", "d")
    assert registre.alpha_disponible() < avant
```

- [ ] **Step 2: Vérifier l'échec**

Run: `pytest tests/scripts/test_lancer_campagne.py -q`
Attendu : `ModuleNotFoundError`

- [ ] **Step 3: Implémenter**

Le lanceur enchaîne, dans cet ordre :

1. **Lit la grille gelée** et son hash ; `registre.verifier_grille(hash)` — refus si divergence.
2. **Imprime la déclaration ex ante** : pour chaque variante, l'effet minimal détectable au niveau α retenu et à la taille d'échantillon attendue, **en regard de l'edge économique requis**. Une variante dont la porte statistique dépasse la porte économique est marquée **sous-puissante** — pas retirée, ce serait modifier la grille.
3. **Exécute la campagne** via `campagne.executer`.
4. **Produit les quatre baselines** et les excédents journaliers.
5. **Applique Romano-Wolf** au niveau `registre.alpha_disponible()`, avec Bonferroni en repli affiché à côté.
6. **Applique le jackknife de bloc** aux variantes retenues.
7. **Vérifie la porte** : les quatre baselines battues en conjonction, rendement absolu net > 0, seuil économique BTC en point-estimé déclaré non testé.
8. **Consigne le verdict** au registre avec `sha_git` et `hash_donnees`, et **imprime la conduite écrite** si aucune variante ne passe.
9. **Code de sortie non nul** si une garde échoue ou si le verdict est `0/N`.

- [ ] **Step 4: Vérifier**

```bash
pytest -q && ruff check tbot tests tools scripts && python tools/check_limits.py tbot && python tools/check_limits.py scripts
```

- [ ] **Step 5: Commit**

```bash
git add scripts/lancer_campagne.py tests/scripts/test_lancer_campagne.py
git commit -m "feat(scripts): lanceur de campagne, gardes de grille et declaration ex ante"
```

---

## Critère de fin de lot

- [ ] `pytest -q` vert, avec au moins **70 tests ajoutés** par rapport aux 257 de l'entrée
- [ ] `ruff check tbot tests tools scripts` propre
- [ ] `python tools/check_limits.py tbot` et `... scripts` à `0 violation(s)`
- [ ] Le test de couverture du bootstrap passe à **95 % ± 2 points**
- [ ] `grep -n "\.close" tbot/engine/replay.py` ne renvoie que la fermeture de fin de segment
- [ ] `data/grille_candidate.md` existe, et la grille est gelée dans `data/grille_gelee.json` avec son hash
- [ ] Le lanceur **refuse** de produire un verdict sur une grille non conforme au registre
- [ ] La déclaration ex ante s'imprime avant tout run et marque les variantes sous-puissantes

**Ce que ce lot ne fait volontairement pas :** aucune stratégie apprise, aucun ML, aucun dashboard, aucun ordre réel. La stratégie S1 reste SP4. SP3 livre l'instrument, les quatre lignes de référence et la grille gelée par mesure — sans quoi une stratégie n'a rien contre quoi être jugée.
