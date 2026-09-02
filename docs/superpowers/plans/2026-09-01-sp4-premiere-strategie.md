# SP4 — Première stratégie candidate : plan d'implémentation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Quatre signaux d'entrée falsifiables, la passe de mesure train-only qui les départage, et le gabarit qui arme le lanceur — sans jamais lancer la campagne (feu du propriétaire).

**Architecture:** Un protocole `SignalEntree` pur et déterministe ; un `IndiceDeMarche` journalier borné par horodatage pour les deux signaux d'indice ; des seuils gelés par percentile du train du fold ; une passe qui **réutilise `campagne.executer`** sur des pseudo-folds taillés dans le train (fenêtre de seuils 60 j → purge 1 j → fenêtre de jeu 29 j), pour que la mesure et la campagne partagent le même moteur au bit près.

**Tech Stack:** Python 3.13 (venv du projet), numpy, sqlite (lecture des ledgers via `courbe_strategie`), pytest, ruff.

**Spec:** `docs/specs/2026-09-01-sp4-premiere-strategie-design.md` (spec parente : `docs/specs/2026-08-30-tbot-laboratoire-design.md`).

## Global Constraints

- Interpréteur : `source .venv/bin/activate` (Python 3.13 homebrew) — jamais le python système.
- Zéro `except: pass` sous toutes ses formes ; une donnée absente LÈVE (jamais `or 0.0`, jamais de valeur plausible).
- Aucun fichier > 400 lignes, aucune fonction > 60 lignes (`python tools/check_limits.py tbot` ET `python tools/check_limits.py scripts` à `0 violation(s)`).
- `ruff check tbot tests tools scripts` vert à chaque commit.
- Jamais d'arrondi à l'écriture ; signaux et gabarit **déterministes, sans aucun tirage**.
- `round_trip_cost` et `pnl_net` restent les seuls calculs de coût/PnL du système ; la passe lit les edges via `courbe_strategie` (ledger), n'en recalcule aucun.
- **Jamais `git add -A`** — chemins explicites (la passe écrit dans `data/`).
- Jamais de désactivation TLS (un test balaye tous les .py).
- La passe ne lit **jamais** une barre de test ni de réserve — par construction ET par test.
- La grille gelée (`data/grille_gelee.json`, hash `c184ee9ac8ac792e`) n'est **jamais** modifiée ; la campagne n'est **jamais** lancée par ce lot.
- Seuils de la spec, copiés verbatim : edge net train ≥ **0,5 %/trade** ; médiane ≥ **30 trades/fold** ; concentration ≤ **20 %** ; coût de la passe **0,27 %** l'aller-retour (spread 7,0 bps + fees 10,0 bps) ; lookback paire ≤ **7 jours de minutes** ; record d'indice = longueur de la fenêtre d'historique disponible (60 j en passe, 90 j en campagne) ; percentiles : **p01** des rendements 30 min (spike), **top-3 heures** (saisonnalité).

## Carte des fichiers

| Fichier | Rôle | Tâche |
|---|---|---|
| `tbot/strategie/__init__.py` | paquet (vide) | 1 |
| `tbot/strategie/indice.py` | `IndiceDeMarche` journalier, accès borné par horodatage | 1 |
| `tbot/strategie/seuils.py` | percentiles du train : `seuil_spike`, `heures_favorables` | 2 |
| `tbot/strategie/signaux.py` | protocole `SignalEntree` + les 4 signaux | 3, 4, 5 |
| `tbot/strategie/gabarit.py` | `StrategieSignal` (implémente `StrategiePortefeuille`) | 6 |
| `scripts/lancer_campagne.py` | exécution fold-par-fold + `--signal` (armement) | 7 |
| `scripts/armement_signaux.py` | fabrique par fold : indice + seuils + gabarit | 7 |
| `scripts/mesurer_signaux.py` | la passe : pseudo-folds, agrégation, gagnant §6 | 8 |
| `tests/strategie/…`, `tests/scripts/test_mesurer_signaux.py` | tests | 1-9 |

Interfaces du harnais consommées (vérifiées, ne pas réinventer) :
`Intent(pair, barrieres, raison)` (`tbot.engine.replay`) ; `StrategiePortefeuille` = `reset()` + `decider(vue: PaireColonnes) -> Intent | None` ; `Variante(nom, horizon_ms, barrieres, spread_bps)` ; `campagne.executer(racine_klines, folds, variantes, strategie_fabrique, racine_bases, k_max=3, plafond_journal_octets=…, univers_par_fold=None, prefixe_run="")` ; `folds.decouper(debut_ms, fin_ms, horizon_ms, train_jours=90, test_jours=30, glissement_jours=30, reserve_jours=180)` et `folds.JOUR_MS` ; `marche_du_fold.paires_du_fold(racine, fold, taille=60)` / `marche_du_fold.marche_du_fold(racine, paires, fold) -> MarcheAligne` ; `PaireColonnes(pair, open_time_ms, open, high, low, close, volume)` ; `scripts.excedents_campagne.courbe_strategie(chemin_ledger, run_id, fold) -> Rejeu(courbe, n_trades, paires, edges_par_jour)` ; `scripts.lancer_campagne.charger_grille` / `variantes_de_grille(grille, spread_bps)` ; `campagne.run_id_de(fold_index, variante, prefixe)`.

---

### Task 1 : `IndiceDeMarche` — l'indice équipondéré du fold, borné par horodatage

**Files:**
- Create: `tbot/strategie/__init__.py` (vide), `tbot/strategie/indice.py`
- Test: `tests/strategie/__init__.py` (vide), `tests/strategie/test_indice.py`

**Interfaces:**
- Consumes: `MarcheAligne` (`.paires()`, `.vue_a(pair, indice)`, `.horodatages`), `JOUR_MS`.
- Produces: `construire_indice(marche: MarcheAligne, paires: list[str], debut_ms: int, fin_ms: int) -> IndiceDeMarche` ; `IndiceDeMarche.valeur_a(ts_ms) -> float`, `.record_bas_a(ts_ms, fenetre_jours) -> bool`, `.record_haut_a(ts_ms, fenetre_jours) -> bool`, `.jours_clos_avant(ts_ms) -> int`.

- [ ] **Step 1: Écrire les tests qui échouent**

```python
# tests/strategie/test_indice.py
import numpy as np
import pytest

from tbot.data.colonnes import MarcheAligne, PaireColonnes
from tbot.strategie.indice import IndiceDeMarche, construire_indice
from tbot.validation.folds import JOUR_MS

MINUTE_MS = 60_000


def _paire(nom: str, closes_jour: list[float], debut_ms: int = 0) -> PaireColonnes:
    """Une bougie VIVANTE par jour, au dernier pas du jour : suffisant pour un
    indice journalier, et minuscule."""
    n = len(closes_jour)
    ts = debut_ms + np.arange(n, dtype=np.int64) * JOUR_MS + (JOUR_MS - MINUTE_MS)
    c = np.asarray(closes_jour, dtype=np.float64)
    return PaireColonnes(nom, ts, c, c, c, c, np.full(n, 10.0))


def _marche(paires: list[PaireColonnes]) -> MarcheAligne:
    horodatages = np.unique(np.concatenate([p.open_time_ms for p in paires]))
    return MarcheAligne.assembler({p.pair: p for p in paires}, horodatages)


def test_l_indice_est_la_moyenne_equiponderee_des_rendements_journaliers():
    a = _paire("A/USDT", [100.0, 110.0, 121.0])   # +10 %, +10 %
    b = _paire("B/USDT", [200.0, 180.0, 162.0])   # -10 %, -10 %
    indice = construire_indice(_marche([a, b]), ["A/USDT", "B/USDT"], 0, 3 * JOUR_MS)
    # jour 1 : moyenne(+10 %, -10 %) = 0 % ; jour 2 : idem. Base 1.0 au soir du jour 0.
    assert indice.valeurs[0] == 1.0
    assert indice.valeurs[1] == pytest.approx(1.0)
    assert indice.valeurs[2] == pytest.approx(1.0)


def test_l_acces_est_borne_au_jour_strictement_clos_avant_ts():
    a = _paire("A/USDT", [100.0, 110.0, 121.0])
    indice = construire_indice(_marche([a]), ["A/USDT"], 0, 3 * JOUR_MS)
    # Au milieu du jour 1, seul le jour 0 est clos : valeur = base 1.0.
    assert indice.valeur_a(JOUR_MS + 5 * MINUTE_MS) == 1.0
    # Juste apres la cloture du jour 1, sa valeur (1.10) devient visible.
    assert indice.valeur_a(2 * JOUR_MS) == pytest.approx(1.10)
    assert indice.jours_clos_avant(2 * JOUR_MS) == 2


def test_le_record_bas_est_vrai_au_creux_et_faux_ailleurs():
    # 10 jours : descente puis remontee. Records bas aux jours 0..4, plus apres.
    closes = [100.0, 98.0, 96.0, 94.0, 92.0, 95.0, 97.0, 99.0, 101.0, 103.0]
    a = _paire("A/USDT", closes)
    indice = construire_indice(_marche([a]), ["A/USDT"], 0, 10 * JOUR_MS)
    ts_apres = lambda j: (j + 1) * JOUR_MS  # noqa: E731 — premier instant ou le jour j est clos
    assert indice.record_bas_a(ts_apres(4), fenetre_jours=5) is True
    assert indice.record_bas_a(ts_apres(8), fenetre_jours=5) is False
    assert indice.record_haut_a(ts_apres(8), fenetre_jours=5) is True


def test_une_fenetre_plus_longue_que_l_historique_clos_leve():
    a = _paire("A/USDT", [100.0, 101.0, 102.0])
    indice = construire_indice(_marche([a]), ["A/USDT"], 0, 3 * JOUR_MS)
    with pytest.raises(ValueError, match="fenetre"):
        indice.record_bas_a(2 * JOUR_MS, fenetre_jours=10)


def test_un_jour_sans_aucune_paire_cotee_leve():
    # A ne cote pas le jour 1 (bougie absente) et il est la seule paire.
    ts = np.array([JOUR_MS - MINUTE_MS, 2 * JOUR_MS + 1], dtype=np.int64)
    c = np.array([100.0, 101.0])
    a = PaireColonnes("A/USDT", ts, c, c, c, c, np.full(2, 10.0))
    with pytest.raises(ValueError, match="aucune paire"):
        construire_indice(_marche([a]), ["A/USDT"], 0, 3 * JOUR_MS)


def test_une_bougie_morte_n_est_pas_une_cotation_pour_l_indice():
    """S6.2 : volume 0 = pas de cote. Le close reporte d'une bougie morte ne
    doit pas entrer dans l'indice."""
    n = 3
    ts = np.arange(n, dtype=np.int64) * JOUR_MS + (JOUR_MS - MINUTE_MS)
    c = np.array([100.0, 100.0, 90.0])
    vol = np.array([10.0, 0.0, 10.0])          # jour 1 : mort
    a = PaireColonnes("A/USDT", ts, c, c, c, c, vol)
    b = _paire("B/USDT", [50.0, 55.0, 60.0])
    indice = construire_indice(_marche([a, b]), ["A/USDT", "B/USDT"], 0, 3 * JOUR_MS)
    # Jour 1 : seule B cote (+10 %) -> indice 1.10. Jour 2 : A revient
    # (90/100 = -10 % sur DEUX jours de silence, mesure contre sa DERNIERE
    # cotation vivante), B +9.09 % -> moyenne des deux.
    assert indice.valeurs[1] == pytest.approx(1.10)
```

- [ ] **Step 2: Vérifier l'échec** — `pytest tests/strategie/test_indice.py -q` → `ModuleNotFoundError: tbot.strategie`.

- [ ] **Step 3: Implémenter `tbot/strategie/indice.py`**

```python
"""L'indice equipondere de l'univers du fold, en journalier, borne par horodatage.

La regle des records du trader (« record de bas -> acheter ») ne vaut que pour un
indice reconstitue — c'est sa justification meme (« si une societe se casse la
gueule, il la change »). Le seul objet de notre marche qui EST un indice
reconstitue, c'est l'univers top-60 par volume, recompose a chaque fold. Cet
indice-la se calcule ici, de nos propres bougies.

Garantie d'acces (meme grade que `vue_a`, precedent BoundedView) : `valeur_a`,
`record_bas_a` et `record_haut_a` ne lisent que les jours STRICTEMENT clos avant
`ts_ms`. L'acces accidentel au futur est impossible ; le contournement delibere
(lire `.valeurs` directement) reste un mensonge au harnais, pas un accident — et
le test « decisions identiques a serie tronquee et entiere » le verrouille.
"""

from dataclasses import dataclass

import numpy as np

from tbot.data.colonnes import MarcheAligne
from tbot.validation.folds import JOUR_MS


def _closes_journaliers(marche: MarcheAligne, pair: str, debut_ms: int, fin_ms: int) -> dict[int, float]:
    """Le dernier close VIVANT de chaque jour (S6.2 : volume 0 = pas de cote)."""
    n = len(marche.horodatages)
    vue = marche.vue_a(pair, n - 1)
    dans_fenetre = (vue.open_time_ms >= debut_ms) & (vue.open_time_ms < fin_ms)
    vivant = vue.volume > 0.0
    ts = vue.open_time_ms[dans_fenetre & vivant]
    closes = vue.close[dans_fenetre & vivant]
    par_jour: dict[int, float] = {}
    for t, c in zip(ts.tolist(), closes.tolist(), strict=True):
        par_jour[(int(t) - debut_ms) // JOUR_MS] = float(c)   # le dernier ecrase : close du soir
    return par_jour


@dataclass(frozen=True, slots=True)
class IndiceDeMarche:
    """Serie journaliere de l'indice, base 1.0 au soir du premier jour."""

    debut_ms: int
    jours_fin_ms: np.ndarray   # instant de cloture de chaque jour, croissant
    valeurs: np.ndarray        # valeur de l'indice au soir de ce jour

    def jours_clos_avant(self, ts_ms: int) -> int:
        return int(np.searchsorted(self.jours_fin_ms, ts_ms, side="right"))

    def valeur_a(self, ts_ms: int) -> float:
        n = self.jours_clos_avant(ts_ms)
        if n == 0:
            raise ValueError(f"aucun jour d'indice clos avant {ts_ms} : rien a lire")
        return float(self.valeurs[n - 1])

    def _fenetre(self, ts_ms: int, fenetre_jours: int) -> np.ndarray:
        if fenetre_jours <= 0:
            raise ValueError(f"fenetre_jours doit etre strictement positif, recu {fenetre_jours}")
        n = self.jours_clos_avant(ts_ms)
        if n < fenetre_jours:
            raise ValueError(
                f"fenetre de {fenetre_jours} j demandee, {n} jour(s) clos avant {ts_ms} : "
                "un record ne se mesure pas sur un historique plus court que sa fenetre"
            )
        return self.valeurs[n - fenetre_jours:n]

    def record_bas_a(self, ts_ms: int, fenetre_jours: int) -> bool:
        f = self._fenetre(ts_ms, fenetre_jours)
        return bool(f[-1] <= f.min())

    def record_haut_a(self, ts_ms: int, fenetre_jours: int) -> bool:
        f = self._fenetre(ts_ms, fenetre_jours)
        return bool(f[-1] >= f.max())


def construire_indice(
    marche: MarcheAligne, paires: list[str], debut_ms: int, fin_ms: int
) -> IndiceDeMarche:
    """Moyenne equiponderee des rendements journaliers des paires cotees.

    Une paire sans cotation vivante un jour donne est ABSENTE de la moyenne de
    ce jour (l'indice des survivants-du-jour — c'est une entree de signal, pas
    un benchmark) ; son retour est mesure contre sa DERNIERE cotation vivante.
    Un jour ou AUCUNE paire ne cote leve : un indice sans constituant n'existe
    pas, et le taire fabriquerait un plateau silencieux.
    """
    if not paires:
        raise ValueError("aucune paire : un indice sans constituant n'existe pas")
    n_jours = (fin_ms - debut_ms) // JOUR_MS
    if n_jours < 2:
        raise ValueError(f"fenetre de {n_jours} jour(s) : un indice journalier exige au moins 2 jours")
    par_paire = {p: _closes_journaliers(marche, p, debut_ms, fin_ms) for p in paires}
    valeurs = [1.0]
    derniers = {p: cj.get(0) for p, cj in par_paire.items()}
    for jour in range(1, n_jours):
        rendements = []
        for p, cj in par_paire.items():
            close = cj.get(jour)
            ancre = derniers[p]
            if close is None or ancre is None:
                if close is not None:
                    derniers[p] = close
                continue
            rendements.append(close / ancre - 1.0)
            derniers[p] = close
        if not rendements:
            raise ValueError(f"aucune paire cotee au jour {jour} : l'indice n'a pas de valeur")
        valeurs.append(valeurs[-1] * (1.0 + sum(rendements) / len(rendements)))
    jours_fin = debut_ms + (np.arange(n_jours, dtype=np.int64) + 1) * JOUR_MS
    return IndiceDeMarche(debut_ms, jours_fin, np.asarray(valeurs, dtype=np.float64))
```

Note d'implémentation : si `MarcheAligne.assembler` n'existe pas sous ce nom, lis
`tbot/data/colonnes.py` et utilise le constructeur réel du dépôt dans les tests —
le test s'adapte au harnais, jamais l'inverse.

- [ ] **Step 4: Vérifier** — `pytest tests/strategie/test_indice.py -q` → 6 passed.
- [ ] **Step 5: Commit**

```bash
git add tbot/strategie/__init__.py tbot/strategie/indice.py tests/strategie/__init__.py tests/strategie/test_indice.py
git commit -m "feat(strategie): l'indice equipondere du fold, journalier, borne par horodatage"
```

---

### Task 2 : Les seuils du train — percentiles, jamais des nombres

**Files:**
- Create: `tbot/strategie/seuils.py`
- Test: `tests/strategie/test_seuils.py`

**Interfaces:**
- Consumes: `PaireColonnes`.
- Produces: `seuil_spike(colonnes: PaireColonnes, debut_ms: int, fin_ms: int, percentile: float = 1.0, minimum_obs: int = 1000) -> float` ; `heures_favorables(par_paire: dict[str, PaireColonnes], debut_ms: int, fin_ms: int, horizon_ms: int, k: int = 3, cout_pct: float = 0.27, minimum_obs_par_heure: int = 100) -> frozenset[int]`.

- [ ] **Step 1: Écrire les tests qui échouent**

```python
# tests/strategie/test_seuils.py
import numpy as np
import pytest

from tbot.data.colonnes import PaireColonnes
from tbot.strategie.seuils import heures_favorables, seuil_spike

MINUTE_MS = 60_000
HEURE_MS = 3_600_000


def _minutes(closes: np.ndarray, debut_ms: int = 0, volume: float = 10.0) -> PaireColonnes:
    n = len(closes)
    ts = debut_ms + np.arange(n, dtype=np.int64) * MINUTE_MS
    c = np.asarray(closes, dtype=np.float64)
    return PaireColonnes("T/USDT", ts, c, c, c, c, np.full(n, volume))


def test_le_seuil_spike_est_le_percentile_des_rendements_30_minutes():
    rng = np.random.default_rng(1)
    closes = 100.0 * np.exp(np.cumsum(rng.normal(0.0, 0.001, 5000)))
    p = _minutes(closes)
    seuil = seuil_spike(p, 0, 5000 * MINUTE_MS)
    r30 = closes[30:] / closes[:-30] - 1.0
    assert seuil == pytest.approx(float(np.percentile(r30, 1.0)))
    assert seuil < 0.0


def test_le_seuil_spike_ignore_les_bougies_mortes():
    closes = np.full(2000, 100.0)
    closes[1000:] = 50.0                      # un « rendement » de -50 %...
    p = _minutes(closes)
    p.volume[900:1100] = 0.0                  # ...entierement porte par des bougies mortes
    seuil_vivant = seuil_spike(_minutes(np.full(2000, 100.0)), 0, 2000 * MINUTE_MS)
    assert seuil_spike(p, 0, 2000 * MINUTE_MS) == pytest.approx(seuil_vivant)


def test_moins_de_mille_rendements_leve():
    p = _minutes(np.full(500, 100.0))
    with pytest.raises(ValueError, match="1000"):
        seuil_spike(p, 0, 500 * MINUTE_MS)


def test_les_heures_favorables_sont_les_k_meilleures_en_rendement_forward_net():
    # 30 jours de minutes : l'heure 3 UTC monte de 0.6 %/h, les autres sont plates.
    n = 30 * 24 * 60
    closes = np.full(n, 100.0)
    for i in range(1, n):
        heure = ((i * MINUTE_MS) // HEURE_MS) % 24
        closes[i] = closes[i - 1] * (1.0 + (0.0001 if heure == 3 else 0.0))
    p = _minutes(closes)
    heures = heures_favorables({"T/USDT": p}, 0, n * MINUTE_MS, horizon_ms=HEURE_MS, k=1)
    assert heures == frozenset({3})


def test_une_heure_sous_echantillonnee_leve():
    p = _minutes(np.full(3 * 60, 100.0))      # 3 heures de donnees : 21 heures vides
    with pytest.raises(ValueError, match="heure"):
        heures_favorables({"T/USDT": p}, 0, 3 * 60 * MINUTE_MS, horizon_ms=HEURE_MS)
```

- [ ] **Step 2: Vérifier l'échec** — `ModuleNotFoundError`.
- [ ] **Step 3: Implémenter `tbot/strategie/seuils.py`**

```python
"""Les seuils des signaux : des percentiles mesures sur le train du fold.

Aucun seuil n'est un nombre choisi. Le percentile est la seule liberte, il est
fixe par la spec (p01 pour le spike, top-3 pour les heures), et il se recalcule
a CHAQUE fold sur son train — le geste de l'univers reconstruit. Une fenetre
trop pauvre pour etre mesuree LEVE : un seuil par defaut serait un mensonge.
"""

import numpy as np

from tbot.data.colonnes import PaireColonnes

FENETRE_SPIKE_MINUTES = 30
HEURE_MS = 3_600_000
MINUTE_MS = 60_000


def _closes_vivants(colonnes: PaireColonnes, debut_ms: int, fin_ms: int) -> tuple[np.ndarray, np.ndarray]:
    masque = (colonnes.open_time_ms >= debut_ms) & (colonnes.open_time_ms < fin_ms) \
        & (colonnes.volume > 0.0)
    return colonnes.open_time_ms[masque], colonnes.close[masque]


def seuil_spike(
    colonnes: PaireColonnes, debut_ms: int, fin_ms: int,
    percentile: float = 1.0, minimum_obs: int = 1000,
) -> float:
    """p01 des rendements sur 30 bougies VIVANTES consecutives (S6.2)."""
    _, closes = _closes_vivants(colonnes, debut_ms, fin_ms)
    if len(closes) < FENETRE_SPIKE_MINUTES + minimum_obs:
        raise ValueError(
            f"{len(closes)} close(s) vivant(s) sur la fenetre pour {colonnes.pair!r} : "
            f"il en faut au moins {minimum_obs} + {FENETRE_SPIKE_MINUTES} pour un percentile honnete"
        )
    r30 = closes[FENETRE_SPIKE_MINUTES:] / closes[:-FENETRE_SPIKE_MINUTES] - 1.0
    return float(np.percentile(r30, percentile))


def _rendements_par_heure(
    ts: np.ndarray, closes: np.ndarray, horizon_ms: int, cout_pct: float,
) -> dict[int, list[float]]:
    sorties = np.searchsorted(ts, ts + horizon_ms, side="left")
    par_heure: dict[int, list[float]] = {h: [] for h in range(24)}
    for i, j in enumerate(sorties.tolist()):
        if j >= len(ts):
            continue                       # pas de sortie observable : pas une observation
        heure = int(((int(ts[i]) + MINUTE_MS) // HEURE_MS) % 24)   # heure de la DECISION (close)
        par_heure[heure].append((closes[j] / closes[i] - 1.0) * 100.0 - cout_pct)
    return par_heure


def heures_favorables(
    par_paire: dict[str, PaireColonnes], debut_ms: int, fin_ms: int, horizon_ms: int,
    k: int = 3, cout_pct: float = 0.27, minimum_obs_par_heure: int = 100,
) -> frozenset[int]:
    """Les k heures UTC au meilleur rendement forward NET a l'horizon donne."""
    if not par_paire:
        raise ValueError("aucune paire : des heures favorables ne se mesurent pas dans le vide")
    cumul: dict[int, list[float]] = {h: [] for h in range(24)}
    for colonnes in par_paire.values():
        ts, closes = _closes_vivants(colonnes, debut_ms, fin_ms)
        for h, obs in _rendements_par_heure(ts, closes, horizon_ms, cout_pct).items():
            cumul[h].extend(obs)
    trop_pauvres = [h for h, obs in cumul.items() if len(obs) < minimum_obs_par_heure]
    if trop_pauvres:
        raise ValueError(
            f"heure(s) {sorted(trop_pauvres)} sous-echantillonnee(s) "
            f"(< {minimum_obs_par_heure} obs) : le classement serait du bruit"
        )
    moyennes = {h: sum(obs) / len(obs) for h, obs in cumul.items()}
    return frozenset(sorted(moyennes, key=moyennes.get, reverse=True)[:k])
```

- [ ] **Step 4: Vérifier** — 5 passed. Attention : `PaireColonnes` est frozen — si
  `p.volume[900:1100] = 0.0` échoue sur des vues en lecture seule, construis la
  paire avec le volume voulu dès le départ (le test s'adapte au harnais).
- [ ] **Step 5: Commit** — `git add tbot/strategie/seuils.py tests/strategie/test_seuils.py && git commit -m "feat(strategie): seuils par percentile du train — p01 du spike, top-k des heures"`

---

### Task 3 : Le protocole `SignalEntree` et le couple d'indice `creux`/`sommet`

**Files:**
- Create: `tbot/strategie/signaux.py`
- Test: `tests/strategie/test_signaux.py`

**Interfaces:**
- Consumes: `IndiceDeMarche` (Task 1), `PaireColonnes`.
- Produces: `SignalEntree` (Protocol : attribut `nom: str`, méthode `tire(vue: PaireColonnes, ts_ms: int) -> bool`) ; `CreuxDeMarche(indice, fenetre_jours)` ; `SommetDeMarche(indice, fenetre_jours)` ; constante `NOMS_SIGNAUX = ("creux_de_marche", "sommet_de_marche", "fade_de_spike", "saisonnalite")`.

- [ ] **Step 1: Écrire les tests qui échouent**

```python
# tests/strategie/test_signaux.py
import numpy as np
import pytest

from tbot.data.colonnes import PaireColonnes
from tbot.strategie.signaux import CreuxDeMarche, SommetDeMarche
from tbot.validation.folds import JOUR_MS
from tests.strategie.test_indice import _marche, _paire

MINUTE_MS = 60_000


def _vue_neutre() -> PaireColonnes:
    ts = np.arange(40, dtype=np.int64) * MINUTE_MS
    c = np.full(40, 100.0)
    return PaireColonnes("X/USDT", ts, c, c, c, c, np.full(40, 10.0))


def _indice_en_v():
    from tbot.strategie.indice import construire_indice
    closes = [100.0, 98.0, 96.0, 94.0, 92.0, 95.0, 97.0, 99.0, 101.0, 103.0]
    a = _paire("A/USDT", closes)
    return construire_indice(_marche([a]), ["A/USDT"], 0, 10 * JOUR_MS)


def test_creux_tire_au_record_bas_et_pas_ailleurs():
    signal = CreuxDeMarche(_indice_en_v(), fenetre_jours=5)
    assert signal.nom == "creux_de_marche"
    assert signal.tire(_vue_neutre(), 5 * JOUR_MS + MINUTE_MS) is True     # jour 4 clos : creux
    assert signal.tire(_vue_neutre(), 9 * JOUR_MS + MINUTE_MS) is False    # remontee


def test_sommet_est_le_miroir_exact():
    signal = SommetDeMarche(_indice_en_v(), fenetre_jours=5)
    assert signal.nom == "sommet_de_marche"
    assert signal.tire(_vue_neutre(), 5 * JOUR_MS + MINUTE_MS) is False
    assert signal.tire(_vue_neutre(), 9 * JOUR_MS + MINUTE_MS) is True


def test_les_signaux_d_indice_ignorent_la_paire_interrogee():
    """Le signal est de niveau MARCHE : la meme reponse quelle que soit la vue."""
    signal = CreuxDeMarche(_indice_en_v(), fenetre_jours=5)
    autre = _vue_neutre()
    ts = 5 * JOUR_MS + MINUTE_MS
    assert signal.tire(_vue_neutre(), ts) == signal.tire(autre, ts)


def test_le_signal_est_deterministe_et_pur():
    signal = CreuxDeMarche(_indice_en_v(), fenetre_jours=5)
    ts = 5 * JOUR_MS + MINUTE_MS
    assert [signal.tire(_vue_neutre(), ts) for _ in range(3)] == [True, True, True]


def test_decisions_identiques_a_serie_tronquee_et_entiere():
    """LE verrou d'etancheite : tronquer l'indice au present ne change AUCUNE
    decision passee — donc aucune decision ne lisait le futur."""
    from tbot.strategie.indice import IndiceDeMarche
    entier = _indice_en_v()
    for n_jours in range(5, 10):
        tronque = IndiceDeMarche(
            entier.debut_ms, entier.jours_fin_ms[:n_jours], entier.valeurs[:n_jours]
        )
        ts = n_jours * JOUR_MS + MINUTE_MS
        for cls in (CreuxDeMarche, SommetDeMarche):
            assert cls(entier, 5).tire(_vue_neutre(), ts) == \
                cls(tronque, 5).tire(_vue_neutre(), ts)
```

- [ ] **Step 2: Vérifier l'échec** — `ImportError`.
- [ ] **Step 3: Implémenter (début de `tbot/strategie/signaux.py`)**

```python
"""Les quatre signaux d'entree — chacun UNE hypothese du trader, falsifiable.

`creux_de_marche` teste « record de bas -> acheter » au seul etage ou sa
justification existe (l'indice reconstitue) ; `sommet_de_marche` est son
controle miroir : si le miroir gagne, le momentum regne et la mesure l'aura
dit. Un instrument qui ne peut pas contredire le conseil ne mesure rien.

Tous purs, deterministes, sans etat mutable, sans tirage.
"""

from dataclasses import dataclass
from typing import Protocol

from tbot.data.colonnes import PaireColonnes
from tbot.strategie.indice import IndiceDeMarche

NOMS_SIGNAUX = ("creux_de_marche", "sommet_de_marche", "fade_de_spike", "saisonnalite")


class SignalEntree(Protocol):
    nom: str

    def tire(self, vue: PaireColonnes, ts_ms: int) -> bool: ...


@dataclass(frozen=True, slots=True)
class CreuxDeMarche:
    """L'indice cloture au plus-bas de la fenetre -> la porte d'entree s'ouvre."""

    indice: IndiceDeMarche
    fenetre_jours: int
    nom: str = "creux_de_marche"

    def tire(self, vue: PaireColonnes, ts_ms: int) -> bool:
        return self.indice.record_bas_a(ts_ms, self.fenetre_jours)


@dataclass(frozen=True, slots=True)
class SommetDeMarche:
    """Controle miroir : l'indice cloture au plus-haut -> entrer."""

    indice: IndiceDeMarche
    fenetre_jours: int
    nom: str = "sommet_de_marche"

    def tire(self, vue: PaireColonnes, ts_ms: int) -> bool:
        return self.indice.record_haut_a(ts_ms, self.fenetre_jours)
```

- [ ] **Step 4: Vérifier** — 5 passed.
- [ ] **Step 5: Commit** — `git add tbot/strategie/signaux.py tests/strategie/test_signaux.py && git commit -m "feat(strategie): le couple d'indice creux/sommet — la regle des records et son miroir"`

---

### Task 4 : `fade_de_spike` — la réversion violente courte

**Files:**
- Modify: `tbot/strategie/signaux.py` (ajout en fin de fichier)
- Test: `tests/strategie/test_signaux.py` (ajout)

**Interfaces:**
- Consumes: `seuil_spike` (Task 2) pour produire le dict de seuils.
- Produces: `FadeDeSpike(seuils_par_paire: dict[str, float])` avec `nom = "fade_de_spike"`.

- [ ] **Step 1: Tests (ajout à `tests/strategie/test_signaux.py`)**

```python
def _vue_avec_chute(pct: float, n: int = 60) -> PaireColonnes:
    """n minutes plates puis une chute de `pct` sur les 30 dernieres."""
    closes = np.full(n, 100.0)
    closes[-30:] = np.linspace(100.0, 100.0 * (1.0 + pct), 30)
    ts = np.arange(n, dtype=np.int64) * MINUTE_MS
    return PaireColonnes("X/USDT", ts, closes, closes, closes, closes, np.full(n, 10.0))


def test_fade_tire_sous_le_seuil_et_pas_au_dessus():
    from tbot.strategie.signaux import FadeDeSpike
    signal = FadeDeSpike({"X/USDT": -0.03})
    assert signal.tire(_vue_avec_chute(-0.05), 60 * MINUTE_MS) is True
    assert signal.tire(_vue_avec_chute(-0.01), 60 * MINUTE_MS) is False


def test_fade_ignore_les_bougies_mortes_dans_son_lookback():
    from tbot.strategie.signaux import FadeDeSpike
    vue = _vue_avec_chute(-0.05)
    vue.volume[-15:] = 0.0        # la moitie de la chute est portee par des mortes
    # Les 30 derniers closes VIVANTS ne chutent que de ~ -2.4 % : sous -3 % ? Non.
    signal = FadeDeSpike({"X/USDT": -0.03})
    assert signal.tire(vue, 60 * MINUTE_MS) is False


def test_fade_sans_seuil_pour_la_paire_leve():
    from tbot.strategie.signaux import FadeDeSpike
    with pytest.raises(KeyError):
        FadeDeSpike({}).tire(_vue_avec_chute(-0.05), 60 * MINUTE_MS)


def test_fade_avec_moins_de_31_vivantes_leve():
    from tbot.strategie.signaux import FadeDeSpike
    vue = _vue_avec_chute(-0.05, n=20)
    with pytest.raises(ValueError, match="31"):
        FadeDeSpike({"X/USDT": -0.03}).tire(vue, 20 * MINUTE_MS)
```

(Même remarque que Task 2 si les colonnes sont en lecture seule : construis le
volume voulu dès le départ.)

- [ ] **Step 2: Échec** — `ImportError: FadeDeSpike`.
- [ ] **Step 3: Implémenter (ajout à `signaux.py`)**

```python
FENETRE_SPIKE = 30


@dataclass(frozen=True, slots=True)
class FadeDeSpike:
    """« ±6 % en 2 min » du trader, inverse pour du long : une chute violente
    et courte se rachete. Le seuil est le p01 des rendements 30 min du train de
    la paire — jamais un nombre choisi. Les bougies mortes ne sont pas des
    cotes (S6.2) : le rendement se mesure sur les 31 derniers closes VIVANTS.
    """

    seuils_par_paire: dict[str, float]
    nom: str = "fade_de_spike"

    def tire(self, vue: PaireColonnes, ts_ms: int) -> bool:
        seuil = self.seuils_par_paire[vue.pair]     # KeyError = fail-closed voulu
        closes = vue.close[vue.volume > 0.0]
        if len(closes) < FENETRE_SPIKE + 1:
            raise ValueError(
                f"{len(closes)} close(s) vivant(s) pour {vue.pair!r} : il en faut 31 "
                "pour un rendement 30 minutes"
            )
        rendement = float(closes[-1] / closes[-(FENETRE_SPIKE + 1)] - 1.0)
        return rendement < seuil
```

- [ ] **Step 4: Vérifier** — tout `test_signaux.py` vert.
- [ ] **Step 5: Commit** — `git add tbot/strategie/signaux.py tests/strategie/test_signaux.py && git commit -m "feat(strategie): fade_de_spike — la reversion violente courte, seuil p01 du train"`

---

### Task 5 : `saisonnalite` — les séances mesurées

**Files:**
- Modify: `tbot/strategie/signaux.py` (ajout)
- Test: `tests/strategie/test_signaux.py` (ajout)

**Interfaces:**
- Consumes: `heures_favorables` (Task 2) pour produire le frozenset.
- Produces: `Saisonnalite(heures: frozenset[int])` avec `nom = "saisonnalite"`.

- [ ] **Step 1: Tests (ajout)**

```python
def test_saisonnalite_tire_aux_heures_favorables_seulement():
    from tbot.strategie.signaux import Saisonnalite
    signal = Saisonnalite(frozenset({3, 7, 21}))
    vue = _vue_neutre()
    ts_h3 = 3 * 3_600_000 + 5 * MINUTE_MS
    ts_h4 = 4 * 3_600_000 + 5 * MINUTE_MS
    assert signal.tire(vue, ts_h3) is True
    assert signal.tire(vue, ts_h4) is False


def test_saisonnalite_sans_heure_leve():
    from tbot.strategie.signaux import Saisonnalite
    with pytest.raises(ValueError, match="heure"):
        Saisonnalite(frozenset())
```

- [ ] **Step 2: Échec.** **Step 3: Implémenter (ajout)**

```python
HEURE_MS = 3_600_000


@dataclass(frozen=True, slots=True)
class Saisonnalite:
    """Les seances du trader (« 7h-9h », « 10h30 », « 12h30 ») : la crypto cote
    24/7 mais a des seances. Entrer seulement aux heures UTC dont le rendement
    forward net mesure au train est le meilleur (top-3)."""

    heures: frozenset[int]
    nom: str = "saisonnalite"

    def __post_init__(self) -> None:
        if not self.heures:
            raise ValueError("aucune heure favorable : un signal qui ne tire jamais ne mesure rien")
        hors_cadran = self.heures - set(range(24))
        if hors_cadran:
            raise ValueError(f"heure(s) hors cadran : {sorted(hors_cadran)}")

    def tire(self, vue: PaireColonnes, ts_ms: int) -> bool:
        return int((ts_ms // HEURE_MS) % 24) in self.heures
```

- [ ] **Step 4: Vérifier.** **Step 5: Commit** — `git commit -m "feat(strategie): saisonnalite — les seances mesurees au train"` (chemins explicites).

---

### Task 6 : Le gabarit `StrategieSignal`

**Files:**
- Create: `tbot/strategie/gabarit.py`
- Test: `tests/strategie/test_gabarit.py`

**Interfaces:**
- Consumes: `SignalEntree`, `Variante`, `Intent`, `PaireColonnes`.
- Produces: `StrategieSignal(signal: SignalEntree, variante: Variante)` implémentant `StrategiePortefeuille` (`reset()`, `decider(vue) -> Intent | None`). Raison des intentions : `f"signal:{signal.nom}"`.

- [ ] **Step 1: Tests**

```python
# tests/strategie/test_gabarit.py
import numpy as np

from tbot.data.colonnes import PaireColonnes
from tbot.engine.barrieres import Barrieres
from tbot.strategie.gabarit import StrategieSignal
from tbot.validation.campagne import Variante

MINUTE_MS = 60_000


class _SignalFixe:
    nom = "fixe"

    def __init__(self, reponse: bool):
        self._reponse = reponse

    def tire(self, vue, ts_ms):
        self.dernier_ts = ts_ms
        return self._reponse


def _vue(n: int = 40) -> PaireColonnes:
    ts = np.arange(n, dtype=np.int64) * MINUTE_MS
    c = np.full(n, 100.0)
    return PaireColonnes("P/USDT", ts, c, c, c, c, np.full(n, 10.0))


def _variante() -> Variante:
    return Variante("4h-tp3-1c1", 4 * 3_600_000, Barrieres(3.0, 3.0), 7.0)


def test_le_gabarit_emet_une_intention_aux_barrieres_de_la_variante():
    strategie = StrategieSignal(_SignalFixe(True), _variante())
    intent = strategie.decider(_vue())
    assert intent is not None
    assert intent.pair == "P/USDT"
    assert intent.barrieres == _variante().barrieres      # LE contrat que la campagne verifie
    assert intent.raison == "signal:fixe"


def test_le_gabarit_ne_dit_rien_quand_le_signal_ne_tire_pas():
    assert StrategieSignal(_SignalFixe(False), _variante()).decider(_vue()) is None


def test_le_ts_de_decision_est_la_cloture_de_la_barre_courante():
    signal = _SignalFixe(True)
    StrategieSignal(signal, _variante()).decider(_vue(n=40))
    assert signal.dernier_ts == 39 * MINUTE_MS + MINUTE_MS   # open de la derniere barre + 1 min


def test_reset_ne_change_rien_le_gabarit_est_sans_etat():
    strategie = StrategieSignal(_SignalFixe(True), _variante())
    avant = strategie.decider(_vue())
    strategie.reset()
    apres = strategie.decider(_vue())
    assert (avant.pair, avant.barrieres, avant.raison) == (apres.pair, apres.barrieres, apres.raison)
```

- [ ] **Step 2: Échec.** **Step 3: Implémenter `tbot/strategie/gabarit.py`**

```python
"""L'unique enveloppe qui porte un signal en campagne.

La selectivite vient du signal ; la discipline (k_max, plafond 75 %, ordre de
volume, bougies mortes, contrat des barrieres) vient du harnais, inchange. Le
gabarit est SANS ETAT : `reset()` n'a rien a remettre a zero, et c'est teste —
un etat qui survivrait au fold serait une fuite.
"""

from dataclasses import dataclass

from tbot.data.colonnes import PaireColonnes
from tbot.engine.replay import Intent
from tbot.strategie.signaux import SignalEntree
from tbot.validation.campagne import Variante

MINUTE_MS = 60_000


@dataclass(frozen=True, slots=True)
class StrategieSignal:
    signal: SignalEntree
    variante: Variante

    def reset(self) -> None:
        """Rien a effacer : le gabarit est pur. La methode existe parce que le
        protocole l'exige, et le test verifie qu'elle ne change rien."""

    def decider(self, vue: PaireColonnes) -> Intent | None:
        ts_decision = int(vue.open_time_ms[-1]) + MINUTE_MS   # la cloture de la barre courante
        if not self.signal.tire(vue, ts_decision):
            return None
        return Intent(vue.pair, self.variante.barrieres, f"signal:{self.signal.nom}")
```

- [ ] **Step 4: Vérifier** — 4 passed, puis `pytest -q` intégral (aucune régression).
- [ ] **Step 5: Commit** — `git add tbot/strategie/gabarit.py tests/strategie/test_gabarit.py && git commit -m "feat(strategie): le gabarit StrategieSignal — pur, sans etat, barrieres de la variante"`

---

### Task 7 : L'armement — fabrique par fold, lanceur fold-par-fold, `--signal`

**Files:**
- Create: `scripts/armement_signaux.py`
- Modify: `scripts/lancer_campagne.py` (l'appel à `campagne.executer` de l'étape 3 devient une boucle fold-par-fold ; ajout du flag CLI `--signal`)
- Test: `tests/scripts/test_armement_signaux.py`

**Interfaces:**
- Consumes: tout SP4 amont ; `campagne.executer` (appelé avec `folds=[fold]`) ; `marche_du_fold`, `paires_du_fold`, `construire_indice`, `seuil_spike`, `heures_favorables`.
- Produces: `fabrique_du_fold(racine_klines: Path, fold: Fold, paires: list[str], nom_signal: str, fenetre_record_jours: int, horizons_ms: frozenset[int]) -> Callable[[Variante], StrategiePortefeuille]` ; `executer_fold_par_fold(...)` dans `lancer_campagne` avec la MÊME signature de résultat qu'`executer`.

**Pourquoi fold-par-fold** : `strategie_fabrique(variante)` ne connaît pas le fold, or
les signaux d'indice et les seuils sont PAR FOLD. Appeler `executer` une fois par fold
avec une fabrique fermée sur ce fold résout le câblage **sans toucher au harnais** —
`executer([fold], …)` est sémantiquement identique (run_id porte déjà le fold), et un
test le prouve. Coût mémoire : la fabrique charge le marché du fold pour construire
indice + seuils puis le libère avant qu'`executer` recharge le sien — pic transitoire
d'un fold (~100 Mo), dans le budget documenté d'`excedents_campagne`.

- [ ] **Step 1: Tests**

```python
# tests/scripts/test_armement_signaux.py
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from scripts.armement_signaux import fabrique_du_fold  # noqa: E402
from tests.validation.test_campagne import (  # noqa: E402 — reutilise le marche synthetique existant
    ecrire_klines_synthetiques,   # si le nom differe, lis tests/validation/test_campagne.py
)                                  # et prends l'aide de fixture REELLE du depot


def test_la_fabrique_arme_chaque_variante_avec_ses_barrieres(tmp_path):
    racine, fold, paires = ecrire_klines_synthetiques(tmp_path)   # adapte a la fixture reelle
    fabrique = fabrique_du_fold(racine, fold, paires, "saisonnalite", fenetre_record_jours=30,
                                horizons_ms=frozenset({3_600_000}))
    from tbot.validation.campagne import Variante
    from tbot.engine.barrieres import Barrieres
    v = Variante("t", 3_600_000, Barrieres(3.0, 3.0), 7.0)
    strategie = fabrique(v)
    assert strategie.variante is v


def test_un_nom_de_signal_inconnu_leve(tmp_path):
    racine, fold, paires = ecrire_klines_synthetiques(tmp_path)
    with pytest.raises(ValueError, match="signal"):
        fabrique_du_fold(racine, fold, paires, "martingale", fenetre_record_jours=30,
                         horizons_ms=frozenset({3_600_000}))


def test_executer_fold_par_fold_rend_le_meme_resultat_que_l_appel_groupe(tmp_path):
    """Le refactor du lanceur ne change RIEN au resultat : meme fabrique
    fold-agnostique, un appel groupe contre une boucle, resultats identiques."""
    from scripts.lancer_campagne import executer_fold_par_fold
    from tbot.validation import campagne
    racine, folds, paires, variantes, fabrique = ...  # construis via la fixture de test_campagne
    groupe = campagne.executer(racine, folds, variantes, fabrique, tmp_path / "a",
                               univers_par_fold={f.index: paires for f in folds})
    boucle = executer_fold_par_fold(racine, folds, variantes, lambda fold: fabrique,
                                    tmp_path / "b", {f.index: paires for f in folds})
    assert {v: {i: r.rendement_sur_notionnel for i, r in par.items()} for v, par in groupe.items()} \
        == {v: {i: r.rendement_sur_notionnel for i, r in par.items()} for v, par in boucle.items()}
```

Le `...` du troisième test n'est pas un placeholder d'implémentation : c'est
l'instruction de **réutiliser la fixture réelle** de `tests/validation/test_campagne.py`
(marché synthétique multi-paires + folds + variantes + stratégie factice). Lis-la et
appelle-la ; ne réécris pas une fixture parallèle.

- [ ] **Step 2: Échec.** **Step 3: Implémenter**

`scripts/armement_signaux.py` :

```python
#!/usr/bin/env python3
"""La fabrique par fold : indice + seuils du train + gabarit, pour un signal nomme.

Les signaux d'indice et les seuils sont PAR FOLD ; `strategie_fabrique(variante)`
ne connait pas le fold. Ce module ferme la fabrique sur le fold : le lanceur
appelle `campagne.executer` fold par fold avec la fabrique de chacun.
"""

import sys
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tbot.data.colonnes import MarcheAligne  # noqa: E402
from tbot.strategie.gabarit import StrategieSignal  # noqa: E402
from tbot.strategie.indice import construire_indice  # noqa: E402
from tbot.strategie.seuils import heures_favorables, seuil_spike  # noqa: E402
from tbot.strategie.signaux import (  # noqa: E402
    NOMS_SIGNAUX, CreuxDeMarche, FadeDeSpike, Saisonnalite, SommetDeMarche,
)
from tbot.validation.campagne import StrategiePortefeuille, Variante  # noqa: E402
from tbot.validation.folds import Fold  # noqa: E402
from tbot.validation.marche_du_fold import marche_du_fold  # noqa: E402


def _vues_completes(marche: MarcheAligne, paires: list[str]) -> dict:
    n = len(marche.horodatages)
    return {p: marche.vue_a(p, n - 1) for p in paires}


def fabrique_du_fold(
    racine_klines: Path, fold: Fold, paires: list[str], nom_signal: str,
    fenetre_record_jours: int, horizons_ms: frozenset[int],
) -> Callable[[Variante], StrategiePortefeuille]:
    """Construit indice et seuils du TRAIN du fold, puis rend la fabrique.

    TOUT ce qui depend du marche (indice, seuils, heures) est precalcule ICI,
    avant le retour : le marche sort de portee et `executer` rechargera le
    sien. Pic transitoire d'un fold (~100 Mo), documente. Une fermeture qui
    capturerait `vues` retiendrait le marche entier pendant toute la campagne —
    c'est la fuite que cette structure interdit.

    `horizons_ms` : les horizons DISTINCTS des variantes a servir — la
    saisonnalite mesure ses heures par horizon, et doit le faire avant de
    lacher le marche."""
    if nom_signal not in NOMS_SIGNAUX:
        raise ValueError(f"signal inconnu : {nom_signal!r} (attendus : {NOMS_SIGNAUX})")
    if not horizons_ms:
        raise ValueError("aucun horizon : une fabrique sans variante a servir n'existe pas")
    marche = marche_du_fold(racine_klines, paires, fold)
    if nom_signal in ("creux_de_marche", "sommet_de_marche"):
        indice = construire_indice(marche, paires, fold.train_debut_ms, fold.test_fin_ms)
        cls = CreuxDeMarche if nom_signal == "creux_de_marche" else SommetDeMarche
        signal_fixe = cls(indice, fenetre_record_jours)
        return lambda variante: StrategieSignal(signal_fixe, variante)
    vues = _vues_completes(marche, paires)
    if nom_signal == "fade_de_spike":
        seuils = {p: seuil_spike(v, fold.train_debut_ms, fold.train_fin_ms)
                  for p, v in vues.items()}
        signal_fixe = FadeDeSpike(seuils)
        return lambda variante: StrategieSignal(signal_fixe, variante)
    # saisonnalite : les heures se mesurent PAR HORIZON, toutes maintenant.
    heures_par_horizon = {h: heures_favorables(vues, fold.train_debut_ms, fold.train_fin_ms, h)
                          for h in sorted(horizons_ms)}
    del vues, marche                                     # rien du marche ne survit
    def fabrique(variante: Variante) -> StrategiePortefeuille:
        return StrategieSignal(Saisonnalite(heures_par_horizon[variante.horizon_ms]), variante)
    return fabrique
```

Dans `scripts/lancer_campagne.py` :

```python
def executer_fold_par_fold(
    racine_klines, folds, variantes, fabrique_de_fold, racine_bases, univers_par_fold,
    prefixe_run="", **kwargs,
):
    """`campagne.executer`, un fold a la fois : c'est ainsi qu'une fabrique
    fermee sur le fold (indice, seuils du train) devient possible sans toucher
    au harnais. Resultat identique a l'appel groupe — teste."""
    resultats = {v.nom: {} for v in variantes}
    for fold in folds:
        partiel = campagne.executer(
            racine_klines, [fold], variantes, fabrique_de_fold(fold), racine_bases,
            univers_par_fold={fold.index: univers_par_fold[fold.index]},
            prefixe_run=prefixe_run, **kwargs,
        )
        for nom, par_fold in partiel.items():
            resultats[nom].update(par_fold)
    return resultats
```

L'étape 3 de `lancer()` appelle désormais `executer_fold_par_fold` ; le flag CLI
`--signal <nom>` (choix restreint à `NOMS_SIGNAUX`) construit
`fabrique_de_fold = lambda fold: fabrique_du_fold(KLINES, fold, univers[fold.index], nom, 90, horizons_ms=frozenset(v.horizon_ms for v in variantes))`
— **90 jours de record en campagne** (la longueur du train, §4 de la spec). Sans
`--signal`, le défaut reste `_strategie_absente` (lève) : le lanceur n'invente pas de
stratégie. Attention aux 400 lignes de `lancer_campagne.py` (394 aujourd'hui) : si les
ajouts débordent, déplace `executer_fold_par_fold` dans `armement_signaux.py` en gardant
la décision (le choix du signal, la CLI) dans le lanceur.

- [ ] **Step 4: Vérifier** — les 3 tests + `pytest -q` intégral + `ruff` + `check_limits` (tbot ET scripts).
- [ ] **Step 5: Commit** — chemins explicites, `git commit -m "feat(scripts): armement des signaux — fabrique par fold, lanceur fold-par-fold, --signal"`

---

### Task 8 : La passe de mesure (`scripts/mesurer_signaux.py`)

**Files:**
- Create: `scripts/mesurer_signaux.py`
- Test: `tests/scripts/test_mesurer_signaux.py`

**Interfaces:**
- Consumes: `decouper`, `paires_du_fold`, `campagne.executer`, `run_id_de`, `fabrique_du_fold` (Task 7), `courbe_strategie`, `charger_grille`/`variantes_de_grille` (imports depuis `scripts.lancer_campagne`), `sha_git_courant` (depuis `scripts.excedents_campagne`).
- Produces: `pseudo_fold(fold: Fold) -> Fold` ; `mesurer_couple(...) -> dict` ; `agreger(...) -> list[dict]` ; `gagnant(lignes: list[dict]) -> dict | None` ; CLI produisant `data/signaux_candidats.md` + `.json`. Codes de sortie : 0 gagnant, 1 abstention, 2 garde.

**Géométrie (gelée par la spec §5-§6, précisée ici)** : pour chaque fold réel
`F(train 90 j, test 30 j)`, la passe taille un pseudo-fold **entièrement dans le
train** : fenêtre de seuils = `train[0 ; 60 j)`, purge = 1 jour (> l'horizon max 12 h),
fenêtre de jeu = `train[61 j ; 90 j)`. Les seuils viennent du passé du jeu, comme en
campagne (seuils du train → jeu sur test). Univers du pseudo-fold : `paires_du_fold`
sur le pseudo-train (volume des jours 30-60 — strictement avant le jeu). Record
d'indice en passe : **60 jours** (l'historique clos disponible au début du jeu).
Coût : variantes de la grille gelée avec `spread_bps = 7.0` (0,27 % l'aller-retour).

- [ ] **Step 1: Tests**

```python
# tests/scripts/test_mesurer_signaux.py
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from scripts.mesurer_signaux import agreger, gagnant, pseudo_fold  # noqa: E402
from tbot.validation.folds import JOUR_MS, Fold  # noqa: E402


def test_le_pseudo_fold_vit_entierement_dans_le_train():
    f = Fold(3, 0, 90 * JOUR_MS, 91 * JOUR_MS, 121 * JOUR_MS)
    p = pseudo_fold(f)
    assert p.index == f.index
    assert p.train_debut_ms == f.train_debut_ms
    assert p.train_fin_ms == f.train_debut_ms + 60 * JOUR_MS
    assert p.test_debut_ms == f.train_debut_ms + 61 * JOUR_MS       # purge d'1 jour
    assert p.test_fin_ms == f.train_fin_ms
    assert p.test_fin_ms <= f.train_fin_ms                           # JAMAIS le test reel


def test_un_train_trop_court_pour_la_geometrie_leve():
    f = Fold(0, 0, 45 * JOUR_MS, 46 * JOUR_MS, 76 * JOUR_MS)
    with pytest.raises(ValueError, match="train"):
        pseudo_fold(f)


def test_l_agregation_pondere_par_le_nombre_de_trades():
    lignes = agreger({
        ("s", "v", 0): {"edges": [1.0, 1.0], "pnl_par_jour": {0: 0.02}, "n_trades": 2},
        ("s", "v", 1): {"edges": [4.0], "pnl_par_jour": {1: 0.04}, "n_trades": 1},
    })
    ligne = next(x for x in lignes if x["signal"] == "s" and x["variante"] == "v")
    assert ligne["edge_net_par_trade"] == pytest.approx(2.0)      # (1+1+4)/3
    assert ligne["mediane_trades_par_fold"] == pytest.approx(1.5)
    assert ligne["concentration"] == pytest.approx(0.04 / 0.06)


def test_le_gagnant_respecte_les_trois_criteres_ou_n_existe_pas():
    base = {"mediane_trades_par_fold": 40.0, "concentration": 0.10}
    lignes = [
        {"signal": "a", "variante": "v1", "edge_net_par_trade": 0.9, **base},
        {"signal": "b", "variante": "v1", "edge_net_par_trade": 1.5,
         "mediane_trades_par_fold": 10.0, "concentration": 0.10},   # trop peu de trades
        {"signal": "c", "variante": "v1", "edge_net_par_trade": 1.2,
         "mediane_trades_par_fold": 40.0, "concentration": 0.35},   # trop concentre
    ]
    g = gagnant(lignes)
    assert g["signal"] == "a"                    # le seul dont le meilleur couple passe TOUT
    assert gagnant([{"signal": "a", "variante": "v", "edge_net_par_trade": 0.3, **base}]) is None


def test_la_passe_de_bout_en_bout_sur_marche_synthetique(tmp_path):
    """Mini bout-en-bout : klines synthetiques via la fixture de test_campagne,
    1 fold, 2 variantes factices, les 4 signaux — le tableau sort, le JSON
    porte le sha, et AUCUN horodatage consomme n'atteint le test reel."""
    from scripts.mesurer_signaux import executer_la_passe
    racine, fold, paires = ...   # fixture reelle de tests/validation/test_campagne.py
    sortie = tmp_path / "out"
    resultat = executer_la_passe(racine, [fold], variantes=..., racine_sortie=sortie)
    assert (sortie / "signaux_candidats.md").exists()
    assert (sortie / "signaux_candidats.json").exists()
    # etancheite : le max des ts de sortie de TOUS les ledgers < train_fin du fold reel
    assert resultat["ts_max_consomme"] < fold.train_fin_ms
```

(Les `...` désignent la réutilisation de la fixture réelle de
`tests/validation/test_campagne.py` — même consigne qu'en Task 7.)

- [ ] **Step 2: Échec.** **Step 3: Implémenter `scripts/mesurer_signaux.py`**

Structure imposée (le corps suit les signatures ; aucune fonction > 60 lignes) :

```python
#!/usr/bin/env python3
"""La passe qui departage les quatre signaux — train-only, meme moteur que la campagne.

Geometrie : seuils sur train[0;60j), purge 1 j, jeu sur train[61j;90j). Les
seuils viennent du passe du jeu, comme en campagne. La passe REUTILISE
`campagne.executer` : mesure et campagne partagent le moteur au bit pres (S7.1).

Critere de lancement, gele par la spec AVANT toute mesure : le gagnant est le
SIGNAL dont le meilleur couple (signal x variante) a le plus haut edge net par
trade agrege, ET ce couple satisfait : edge >= 0,5 %/trade, mediane >= 30
trades/fold, concentration <= 20 %. Sinon : ABSTENTION, consignee, code 1 —
le cran d'alpha reste au registre. La campagne, elle, passera le signal gagnant
sur LES 5 VARIANTES de la grille gelee entiere.
"""

SEUILS_JOURS = 60
PURGE_JOURS = 1
FENETRE_RECORD_PASSE_JOURS = 60
SPREAD_BPS_PASSE = 7.0        # 2 x 10 bps de frais + 7 bps de spread = 0,27 % (S1.3)
EDGE_MINIMAL_PCT = 0.5
TRADES_MINIMUM_MEDIAN = 30
CONCENTRATION_MAX = 0.20


def pseudo_fold(fold: Fold) -> Fold: ...
    # leve si (train_fin - train_debut) < (SEUILS_JOURS + PURGE_JOURS + 1) * JOUR_MS

def mesurer_couple(racine_bases, prefixe, pseudo, variante) -> dict: ...
    # courbe_strategie(chemin_ledger, run_id_de(pseudo.index, variante, prefixe), pseudo)
    # -> {"edges": [tous les edges de tous les jours], "pnl_par_jour": deltas d'equity
    #     journaliere de rejeu.courbe, "n_trades": rejeu.n_trades,
    #     "ts_max": max exit_ts_ms des lignes du ledger}

def agreger(par_couple: dict[tuple, dict]) -> list[dict]: ...
    # une ligne par (signal, variante) : edge_net_par_trade = moyenne de TOUS les
    # edges concatenes (ponderation par trade, par construction) ; mediane des
    # n_trades par fold ; concentration = max_j |pnl_j| / somme_j |pnl_j| sur les
    # jours de TOUS les folds (0.0 si aucun pnl — et dans ce cas edge n'existe pas :
    # une ligne sans trade porte n_trades=0 et est ecartee du choix, jamais du tableau)

def gagnant(lignes: list[dict]) -> dict | None: ...
    # pour chaque signal : son meilleur couple par edge ; le gagnant est le signal
    # au meilleur "meilleur couple" parmi ceux qui passent LES TROIS criteres.

def executer_la_passe(racine_klines, folds, variantes, racine_sortie) -> dict: ...
    # pour chaque fold reel -> pseudo ; univers = paires_du_fold(racine, pseudo) ;
    # pour chaque nom de NOMS_SIGNAUX : fabrique_du_fold(racine, pseudo, univers, nom,
    #   FENETRE_RECORD_PASSE_JOURS, horizons_ms=frozenset(v.horizon_ms for v in variantes)) ; executer(racine, [pseudo], variantes, fabrique,
    #   racine_sortie / "bases", univers_par_fold={pseudo.index: univers},
    #   prefixe_run=f"passe-{nom}") ; mesurer_couple pour chaque variante.
    # Ecrit signaux_candidats.md (tableau brut + geometrie + sha_git_courant() +
    # gagnant ou ABSTENTION avec ses chiffres) et signaux_candidats.json
    # (memes donnees, brutes, sans arrondi). Rend {"lignes", "gagnant", "ts_max_consomme"}.

def main() -> int: ...
    # CLI : --klines (defaut data/klines), --sortie (defaut data/), --debut-ms/--fin-ms,
    # --grille (defaut data/grille_gelee.json — charger_grille verifie les hash).
    # decouper(debut, fin, horizon_ms=max des horizons de la grille) -> folds reels.
    # Garde finale AVANT ecriture : ts_max_consomme < min(train_fin des folds) sinon
    # leve (la passe s'interdit elle-meme). Codes : 0 gagnant, 1 abstention, 2 garde.
```

Chaque `...` ci-dessus est un corps à écrire par l'implémenteur **selon le commentaire
qui le suit** — les commentaires sont le contrat, les tests du Step 1 le verrouillent,
et les briques nommées existent toutes (aucune n'est à inventer). Le tableau `.md`
reprend le format de `grille_candidate.md` (en-tête, géométrie, preuve d'étanchéité :
`ts_max_consomme` vs `train_fin`, SHA).

- [ ] **Step 4: Vérifier** — tests verts, `pytest -q` intégral, ruff, check_limits (tbot ET scripts).
- [ ] **Step 5: Commit** — `git commit -m "feat(scripts): la passe de mesure des signaux — train-only, meme moteur, critere gele"` (chemins explicites).

---

### Task 9 : Intégration réelle courte + exécution de la passe

**Files:**
- Test: `tests/scripts/test_integration_signaux.py`
- Produit (hors dépôt, `data/` git-ignoré) : `data/signaux_candidats.md`, `data/signaux_candidats.json`

- [ ] **Step 1: Test d'intégration sur données réelles (skip propre si `data/klines` absent)**

```python
# tests/scripts/test_integration_signaux.py
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

RACINE_KLINES = Path(__file__).resolve().parent.parent.parent / "data" / "klines"

pytestmark = pytest.mark.skipif(
    not RACINE_KLINES.exists(),
    reason="data/klines absent : test d'integration sur donnees reelles uniquement",
)


def test_fade_de_spike_traverse_la_campagne_sur_un_fold_court_reel(tmp_path):
    """Le gabarit passe le contrat des barrieres du moteur reel, et deux
    executions sont bit-a-bit identiques (determinisme)."""
    from scripts.armement_signaux import fabrique_du_fold
    from scripts.lancer_campagne import executer_fold_par_fold
    from tbot.engine.barrieres import Barrieres
    from tbot.validation.campagne import Variante
    from tbot.validation.folds import JOUR_MS, decouper
    from tbot.validation.marche_du_fold import paires_du_fold

    # Fenetre reelle HORS reserve : ancre bien avant (dernier ts - 250 j).
    import glob, pyarrow.parquet as pq  # noqa: E401 — lecture du dernier ts reel
    dernier = max(int(pq.read_table(f, columns=["open_time_ms"])["open_time_ms"][-1].as_py())
                  for f in glob.glob(str(RACINE_KLINES / "*.parquet"))[:3])
    fin = dernier - 250 * JOUR_MS
    folds = decouper(fin - 40 * JOUR_MS, fin, horizon_ms=3_600_000,
                     train_jours=30, test_jours=2, glissement_jours=30, reserve_jours=0)
    fold = folds[0]
    paires = paires_du_fold(RACINE_KLINES, fold, taille=6)
    v = [Variante("1h-tp3-1c1", 3_600_000, Barrieres(3.0, 3.0), 7.0)]
    fabrique = lambda f: fabrique_du_fold(RACINE_KLINES, f, paires, "fade_de_spike", 20,
                                              horizons_ms=frozenset({3_600_000}))  # noqa: E731

    a = executer_fold_par_fold(RACINE_KLINES, [fold], v, fabrique, tmp_path / "a",
                               {fold.index: paires})
    b = executer_fold_par_fold(RACINE_KLINES, [fold], v, fabrique, tmp_path / "b",
                               {fold.index: paires})
    ra, rb = a["1h-tp3-1c1"][fold.index], b["1h-tp3-1c1"][fold.index]
    assert ra.rendement_sur_notionnel == rb.rendement_sur_notionnel   # determinisme strict
```

`reserve_jours=0` est légitime ICI seulement : la fenêtre est ancrée 250 jours avant le
dernier horodatage, donc entièrement hors de la vraie réserve — l'assertion d'ancrage
est dans le test. Adapte les noms exacts (`decouper` refuse peut-être `reserve_jours=0` :
dans ce cas ancre la fenêtre pour que la réserve par défaut soit respectée, c'est le
harnais qui commande).

- [ ] **Step 2-4 : Vérifier, puis exécuter LA passe réelle**

```bash
pytest tests/scripts/test_integration_signaux.py -q
python scripts/mesurer_signaux.py            # produit data/signaux_candidats.{md,json}
head -40 data/signaux_candidats.md
```

Rapporter le tableau brut — c'est lui le livrable. **Ne pas lancer la campagne** :
le gagnant (ou l'abstention) est rapporté au propriétaire, qui a le feu.

- [ ] **Step 5: Commit** — `git add tests/scripts/test_integration_signaux.py && git commit -m "test(scripts): integration reelle courte du gabarit — contrat des barrieres, determinisme"`

---

## Critère de fin de lot

- [ ] `pytest -q` vert ; `ruff check tbot tests tools scripts` vert ; `check_limits.py tbot` ET `scripts` à 0.
- [ ] Les 4 signaux existent, purs, déterministes, seuils par percentile du train — testés un par un.
- [ ] Le verrou d'étanchéité de l'indice passe (décisions identiques, série tronquée vs entière).
- [ ] La passe a tourné sur les données réelles : `data/signaux_candidats.md` existe, avec les 4 signaux × 5 variantes de la grille gelée, le SHA, la preuve d'étanchéité (`ts_max_consomme` < `train_fin`).
- [ ] Un gagnant est désigné selon le critère gelé, OU l'abstention est consignée avec ses chiffres.
- [ ] `--signal` arme le lanceur ; la campagne n'a PAS été lancée.
- [ ] La grille gelée et le registre n'ont pas bougé (`hash c184ee9ac8ac792e`, 1 ligne).
