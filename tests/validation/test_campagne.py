import hashlib
import json
import sqlite3
from pathlib import Path

import numpy as np
import pytest

from tbot.core.costs import FEE_BPS_DEFAUT
from tbot.core.ledger import Ledger, pnl_net
from tbot.core.types import Candle
from tbot.data.colonnes import PaireColonnes
from tbot.data.klines import INTERVALLE_MS, KlineStore
from tbot.engine.barrieres import Barrieres
from tbot.engine.replay import Intent
from tbot.validation.campagne import (
    CAPITAL_BASE,
    ResultatFold,
    Variante,
    effet_minimal_detectable,
    executer,
    rendement_sur_notionnel,
    run_id_de,
)
from tbot.validation.folds import Fold
from tbot.validation.journal_campagne import MOTIF_CENSURE, JournalSature
from tbot.validation.marche_du_fold import TAILLE_UNIVERS_FOLD, paires_du_fold
from tbot.validation.pas_de_campagne import MOTIF_FIN_DE_FOLD

MINUTE_MS = 60_000
TRAIN_MIN, EMBARGO_MIN, TEST_MIN = 600, 60, 600
BARRIERES = Barrieres(2.0, 1.0)


def bougies_de_marche(n: int, graine: int) -> list[Candle]:
    """Marche aleatoire multiplicatif, ~1 %/h de volatilite.

    Au-dessus du plancher de 0,20 %/h d'`univers_du_fold`, donc les paires
    sont classables ; assez mobile pour que des barrieres a 2 % / 1 % soient
    reellement touchees dans une fenetre de test de 600 minutes.
    """
    rng = np.random.default_rng(graine)
    prix = 100.0 * np.exp(np.cumsum(rng.normal(0.0, 0.0013, size=n + 1)))
    return [
        Candle(
            open_time_ms=i * INTERVALLE_MS,
            open=float(o), high=float(max(o, c)) * 1.0005, low=float(min(o, c)) * 0.9995,
            close=float(c), volume=1000.0 + graine,
        )
        for i, (o, c) in enumerate(zip(prix[:-1], prix[1:], strict=True))
    ]


def preparer_marche(racine: Path, paires: int, n_bougies: int) -> None:
    store = KlineStore(Path(racine) / "klines")
    for k in range(paires):
        store.ecrire(f"P{k:02d}/USDT", bougies_de_marche(n_bougies, graine=k + 1))


def folds_de_test(n: int) -> list[Fold]:
    folds = []
    for k in range(n):
        train_debut = k * TRAIN_MIN * MINUTE_MS
        train_fin = train_debut + TRAIN_MIN * MINUTE_MS
        test_debut = train_fin + EMBARGO_MIN * MINUTE_MS
        folds.append(
            Fold(k, train_debut, train_fin, test_debut, test_debut + TEST_MIN * MINUTE_MS)
        )
    return folds


def variantes_de_test(n: int) -> list[Variante]:
    return [Variante(f"v{k}_2h", 2 * 3600_000, Barrieres(2.0 + k, 1.0), 5.0) for k in range(n)]


class StrategieToujours:
    """Emet une intention sur chaque paire interrogee : sature k_max.

    Elle est armee des barrieres de la VARIANTE : le moteur refuse desormais
    toute intention qui s'en ecarte, et c'est ce refus qui rend le gel opposable."""

    def __init__(self, barrieres: Barrieres = BARRIERES) -> None:
        self.barrieres = barrieres

    def reset(self) -> None:
        return None

    def decider(self, vue: PaireColonnes) -> Intent:
        return Intent(vue.pair, self.barrieres, "test : toujours")


class StrategieUneFois:
    """Une seule entree par fold. `reset()` doit la rearmer, sinon le fold 1
    n'ouvrirait jamais et l'isolation ne serait pas observable."""

    def __init__(self, barrieres: Barrieres = BARRIERES) -> None:
        self.barrieres = barrieres
        self._fait = False

    def reset(self) -> None:
        self._fait = False

    def decider(self, vue: PaireColonnes) -> Intent | None:
        if self._fait:
            return None
        self._fait = True
        return Intent(vue.pair, self.barrieres, "test : une fois")


def fabrique_conforme(classe):
    """Une strategie NEUVE par couple, armee des barrieres de sa variante."""
    return lambda variante: classe(variante.barrieres)


def _trades(racine_bases: Path) -> list[dict]:
    conn = sqlite3.connect(Path(racine_bases) / "ledger.sqlite")
    conn.row_factory = sqlite3.Row
    lignes = [dict(r) for r in conn.execute("SELECT * FROM trades")]
    conn.close()
    if not lignes:
        raise AssertionError("aucun trade enregistre : la campagne n'a rien execute")
    return lignes


def _equity_par_entree(racine_bases: Path) -> dict[str, float]:
    """L'equity a laquelle le plafond portefeuille a ete oppose, par entree."""
    conn = sqlite3.connect(Path(racine_bases) / "journal.sqlite")
    lignes = conn.execute(
        "SELECT decision_id, details FROM decisions WHERE action = 'entry'"
    ).fetchall()
    conn.close()
    return {decision_id: json.loads(details)["equity"] for decision_id, details in lignes}


def _pics_par_run(racine_bases: Path) -> dict[str, tuple[int, float]]:
    """(positions simultanees max, exposition max) par run.

    Balayage chronologique, ENTREES avant SORTIES a horodatage egal : c'est
    l'ordre du moteur — un remplissage precede les fermetures du meme pas —
    donc celui qui donne le vrai pic, jamais un pic sous-estime par une
    fermeture comptee trop tot.

    Le NUMERATEUR de l'exposition vient du ledger seul : c'est la somme des
    notionnels effectivement ouverts a cet instant, reconstruite des
    horodatages, jamais la valeur que l'orchestrateur a cru avoir. Le
    denominateur est l'equity du moment, relevee au journal, parce que le
    plafond de 75 % porte sur l'equity et non sur le capital de depart : des
    le premier trade ferme les deux different, et normaliser par le capital
    de depart transformerait cette derive en fausse violation (mesure :
    0,7513 pour un plafond respecte a 0,7500).
    """
    par_run: dict[str, list[dict]] = {}
    for t in _trades(racine_bases):
        par_run.setdefault(t["run_id"], []).append(t)
    equites = _equity_par_entree(racine_bases)

    pics: dict[str, tuple[int, float]] = {}
    for run, lignes in par_run.items():
        evenements = [(t["entry_ts_ms"], 0, 1, t["notional"], t["decision_id"]) for t in lignes]
        evenements += [
            (t["exit_ts_ms"], 1, -1, t["notional"], t["decision_id"])
            for t in lignes if t["exit_ts_ms"] is not None
        ]
        evenements.sort(key=lambda e: (e[0], e[1]))
        ouvertes = pic_ouvertes = 0
        notionnel = pic_exposition = 0.0
        for _, _, delta, montant, decision_id in evenements:
            ouvertes += delta
            notionnel += delta * montant
            pic_ouvertes = max(pic_ouvertes, ouvertes)
            if delta > 0:
                # Le notionnel ne bouge qu'aux entrees et aux sorties, et une
                # sortie ne peut que l'abaisser : le pic est toujours atteint
                # juste apres une entree, la ou le plafond vient d'etre oppose.
                pic_exposition = max(pic_exposition, notionnel / equites[decision_id])
        pics[run] = (pic_ouvertes, pic_exposition)
    return pics


def max_positions_simultanees(racine_bases: Path) -> int:
    return max(n for n, _ in _pics_par_run(racine_bases).values())


def exposition_max(racine_bases: Path) -> float:
    """Notionnel ouvert maximal, en fraction de l'equity du moment."""
    return max(e for _, e in _pics_par_run(racine_bases).values())


def capitaux_initiaux_par_fold(racine_bases: Path) -> list[float]:
    """L'equity de la PREMIERE entree de chaque run, dans l'ordre d'ecriture.

    Lire `capital_base` serait TAUTOLOGIQUE : la colonne vaut 10 000 par
    construction, quoi que fasse le moteur. Mutation qui le prouve — tous les
    folds forces dans un run partage : les notionnels derivent (2500,0 /
    2492,2 / 2503,08, exactement le defaut que ce test pretend garder) et
    l'assertion sur `capital_base` passe quand meme.

    L'equity de la premiere entree, elle, est ce que `position_size` a
    reellement recu : elle ne vaut le capital de depart que si le ledger du
    fold est NEUF.
    """
    conn = sqlite3.connect(Path(racine_bases) / "journal.sqlite")
    lignes = conn.execute(
        "SELECT run_id, details FROM decisions WHERE action = 'entry' ORDER BY id"
    ).fetchall()
    conn.close()
    premieres: dict[str, float] = {}
    for run_id, details in lignes:
        premieres.setdefault(run_id, json.loads(details)["equity"])
    return list(premieres.values())


def lignes_de_censure(racine_bases: Path) -> int:
    conn = sqlite3.connect(Path(racine_bases) / "journal.sqlite")
    n = conn.execute(
        "SELECT COUNT(*) FROM decisions WHERE raison LIKE ?", (f"{MOTIF_CENSURE}%",)
    ).fetchone()[0]
    conn.close()
    return n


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
             strategie_fabrique=fabrique_conforme(StrategieToujours),
             racine_bases=tmp_path / "bases", k_max=3)
    assert max_positions_simultanees(tmp_path / "bases") <= 3


def test_l_open_notional_reel_est_propage(tmp_path):
    """Code en dur a 0.0, le plafond portefeuille de 75 % n'est JAMAIS opposant."""
    preparer_marche(tmp_path, paires=10, n_bougies=2000)
    executer(tmp_path / "klines", folds_de_test(1), variantes_de_test(1),
             strategie_fabrique=fabrique_conforme(StrategieToujours),
             racine_bases=tmp_path / "bases", k_max=5)
    assert exposition_max(tmp_path / "bases") <= 0.75 + 1e-9


def test_les_folds_sont_isoles(tmp_path):
    """Sans ledger neuf par fold, `cash()` cumule tout le run et la taille de
    position derive de -26,2 % entre le fold 0 et le fold 5."""
    preparer_marche(tmp_path, paires=3, n_bougies=5000)
    executer(tmp_path / "klines", folds_de_test(3), variantes_de_test(1),
             strategie_fabrique=fabrique_conforme(StrategieUneFois),
             racine_bases=tmp_path / "bases")
    capitaux = capitaux_initiaux_par_fold(tmp_path / "bases")
    assert capitaux == [CAPITAL_BASE] * 3


def test_l_effet_minimal_detectable_croit_quand_alpha_baisse():
    assert effet_minimal_detectable(1.0, 100, 0.05) < effet_minimal_detectable(1.0, 100, 0.00625)


def test_l_effet_minimal_detectable_decroit_en_racine_de_n():
    a = effet_minimal_detectable(1.0, 100, 0.05)
    assert effet_minimal_detectable(1.0, 400, 0.05) == pytest.approx(a / 2, rel=0.02)


def test_le_rendement_se_rend_aussi_en_pourcentage_du_notionnel(tmp_path):
    """Spec S6.3 : le verdict se normalise sur le notionnel DEPLOYE.

    Le legacy annoncait « +1,16 % du capital » pour +3,28 USDT sur 15 943,88
    de notionnel, soit +0,0206 % — un facteur 56 sur le chiffre qui autorise
    l'engagement d'argent reel. Deux trades de notionnels differents (200 et
    300) verrouillent le denominateur.
    """
    ledger = Ledger(tmp_path / "l.sqlite", "run", CAPITAL_BASE, FEE_BPS_DEFAUT)
    ledger.record_entry("a", "A/USDT", 2.0, 100.0, 0.0, 0)
    ledger.record_entry("b", "B/USDT", 1.0, 300.0, 0.0, 0)
    pnl = ledger.record_exit("a", 110.0, 0.0, 60_000, "take_profit")
    pnl += ledger.record_exit("b", 290.0, 0.0, 60_000, "stop_loss")
    assert rendement_sur_notionnel(ledger) == pytest.approx(pnl / (200.0 + 300.0))
    assert rendement_sur_notionnel(ledger) != pytest.approx(pnl / CAPITAL_BASE)


def test_la_censure_de_la_contrefactuelle_est_declaree(tmp_path):
    """k_max sature : les paires non interrogees ne sont pas des refus.

    Sans cette ligne par barre, leur absence du journal serait indiscernable
    d'une strategie qui les aurait vues et refusees.
    """
    preparer_marche(tmp_path, paires=10, n_bougies=2000)
    executer(tmp_path / "klines", folds_de_test(1), variantes_de_test(1),
             strategie_fabrique=fabrique_conforme(StrategieToujours),
             racine_bases=tmp_path / "bases", k_max=3)
    assert lignes_de_censure(tmp_path / "bases") > 0


def test_un_journal_au_dela_de_son_plafond_arrete_la_campagne(tmp_path):
    """Fail-closed sur le disque : ni troncature ni echantillonnage.

    222 octets par ligne, ~4,0 Go en regime sature et ~33 Go en borne
    selective, sur 47 Go libres — un journal ampute mentirait sur la
    contrefactuelle exactement la ou elle sert.
    """
    preparer_marche(tmp_path, paires=10, n_bougies=2000)
    with pytest.raises(JournalSature):
        executer(tmp_path / "klines", folds_de_test(1), variantes_de_test(1),
                 strategie_fabrique=fabrique_conforme(StrategieToujours),
                 racine_bases=tmp_path / "bases", k_max=3, plafond_journal_octets=1)


def sequences_de_trades(racine_bases: Path) -> dict[str, tuple[int, str]]:
    """(nombre de trades, sha256 de la sequence) par run.

    C'est l'empreinte du panel : elle resume paire, instants, motif de sortie
    et prix de chaque trade, dans l'ordre du moteur. Deux campagnes qui rendent
    le meme sha ont execute le MEME experiment, au bit pres.
    """
    conn = sqlite3.connect(Path(racine_bases) / "ledger.sqlite")
    conn.row_factory = sqlite3.Row
    par_run: dict[str, list[str]] = {}
    for r in conn.execute("SELECT * FROM trades ORDER BY run_id, id"):
        par_run.setdefault(r["run_id"], []).append(
            f"{r['pair']}|{r['entry_ts_ms']}|{r['exit_ts_ms']}|{r['exit_reason']}"
            f"|{r['entry_px']!r}|{r['exit_px']!r}"
        )
    conn.close()
    return {
        run: (len(lignes), hashlib.sha256("\n".join(lignes).encode()).hexdigest()[:16])
        for run, lignes in par_run.items()
    }


def test_deux_variantes_aux_barrieres_differentes_ne_produisent_pas_les_memes_trades(tmp_path):
    """Les barrieres GELEES lient la campagne, sinon la grille ne teste rien.

    Mesure du panel avant correction, meme horizon et trois echelles de
    barrieres distinctes (tp2/sl1, tp3/sl1,5, tp8/sl8) :
        fold0|4h-tp2-2c1  n=20  sha=7649b19194f308e9
        fold0|4h-tp3-2c1  n=20  sha=7649b19194f308e9
        fold0|4h-tp8-1c1  n=20  sha=7649b19194f308e9
    Trois sha identiques : l'axe que la passe de mesure designe comme LE
    discriminant (448,0 -> 110,5 trades/30 j) etait inerte a la campagne.
    """
    preparer_marche(tmp_path, paires=4, n_bougies=3000)
    variantes = [
        Variante("4h-tp2-2c1", 4 * 3600_000, Barrieres(2.0, 1.0), 5.0),
        Variante("4h-tp3-2c1", 4 * 3600_000, Barrieres(3.0, 1.5), 5.0),
        Variante("4h-tp8-1c1", 4 * 3600_000, Barrieres(8.0, 8.0), 5.0),
    ]
    executer(tmp_path / "klines", folds_de_test(2), variantes,
             strategie_fabrique=fabrique_conforme(StrategieToujours),
             racine_bases=tmp_path / "bases", k_max=3)
    empreintes = sequences_de_trades(tmp_path / "bases")
    for fold in (0, 1):
        shas = [empreintes[f"fold{fold}|{v.nom}"][1] for v in variantes]
        assert len(set(shas)) == len(variantes), (
            f"fold {fold} : {len(set(shas))} experiences distinctes pour "
            f"{len(variantes)} variantes gelees — {shas}"
        )


def test_une_intention_hors_des_barrieres_gelees_est_refusee(tmp_path):
    """Fail-closed : la strategie ne choisit pas ses barrieres, la grille les gele.

    Un rejet silencieux laisserait la campagne tourner sous d'autres barrieres
    que celles que le registre a scellees — exactement le defaut mesure."""
    preparer_marche(tmp_path, paires=3, n_bougies=2000)
    with pytest.raises(ValueError, match="barrieres"):
        executer(tmp_path / "klines", folds_de_test(1),
                 [Variante("v", 2 * 3600_000, Barrieres(5.0, 2.5), 5.0)],
                 strategie_fabrique=lambda _: StrategieToujours(Barrieres(2.0, 1.0)),
                 racine_bases=tmp_path / "bases", k_max=3)


def test_l_horizon_gele_de_la_variante_borne_le_time_stop(tmp_path):
    """Le butoir est celui de la VARIANTE : deux horizons, deux durees de detention.

    Barrieres larges (jamais touchees sur la fenetre) : la seule sortie
    possible est le time-stop, donc la duree mesure exactement l'horizon."""
    preparer_marche(tmp_path, paires=3, n_bougies=2000)
    variantes = [
        Variante("court", 30 * MINUTE_MS, Barrieres(50.0, 50.0), 5.0),
        Variante("long", 120 * MINUTE_MS, Barrieres(50.0, 50.0), 5.0),
    ]
    executer(tmp_path / "klines", folds_de_test(1), variantes,
             strategie_fabrique=fabrique_conforme(StrategieToujours),
             racine_bases=tmp_path / "bases", k_max=3)
    durees = {}
    for t in _trades(tmp_path / "bases"):
        if t["exit_reason"] == "horizon":
            durees.setdefault(t["run_id"], set()).add(t["exit_ts_ms"] - t["entry_ts_ms"])
    assert durees["fold0|court"] == {30 * MINUTE_MS}
    assert durees["fold0|long"] == {120 * MINUTE_MS}


def marche_mort_apres(racine: Path, paires: int, n_bougies: int, barre_morte: int) -> None:
    """Marche normal jusqu'a `barre_morte`, puis volume nul sur TOUTES les barres.

    Le train reste vivant (la paire est classable), la fenetre de test est
    entierement morte : le seul prix disponible y est un prix REPORTE.
    """
    store = KlineStore(Path(racine) / "klines")
    for k in range(paires):
        store.ecrire(f"P{k:02d}/USDT", [
            Candle(b.open_time_ms, b.open, b.high, b.low, b.close,
                   0.0 if i >= barre_morte else b.volume)
            for i, b in enumerate(bougies_de_marche(n_bougies, graine=k + 1))
        ])


def test_une_fenetre_de_test_entierement_morte_n_ouvre_aucun_trade(tmp_path):
    """Spec S6.2 : une bougie sans transaction est une bougie ABSENTE.

    Mesure du panel avant correction, memes donnees (3 paires, train vivant,
    fenetre de test a volume nul sur 100 % des barres) : « 23 trades ouverts
    pendant une fenetre de test 100 % a volume nul », premiere entree a la
    barre 661 alors que le volume est nul des la barre 600, sorties
    'stop_loss' et 'horizon' a des prix que personne n'a servis. C'est le
    mecanisme de la position TUT tenue 21,7 jours sans une cotation.
    """
    marche_mort_apres(tmp_path, paires=3, n_bougies=2000, barre_morte=600)
    executer(tmp_path / "klines", folds_de_test(1), variantes_de_test(1),
             strategie_fabrique=fabrique_conforme(StrategieToujours),
             racine_bases=tmp_path / "bases", k_max=3)
    conn = sqlite3.connect(tmp_path / "bases" / "ledger.sqlite")
    n = conn.execute("SELECT COUNT(*) FROM trades").fetchone()[0]
    conn.close()
    assert n == 0, f"{n} trade(s) ouverts sur des bougies sans transaction"


def test_une_barriere_atteinte_sur_une_bougie_morte_ne_ferme_rien(tmp_path):
    """Ni entree NI SORTIE sur une bougie morte : le contrat porte sur les deux.

    La barre qui suit l'entree traverse le stop, mais son volume est nul : ce
    prix n'a ete servi a personne. La position doit survivre a cette barre et
    ne se fermer que sur une bougie vivante.
    """
    store = KlineStore(tmp_path / "klines")
    bougies = bougies_de_marche(2000, graine=1)
    # La barre 700 (dans le test) plonge de 20 % sans une seule transaction.
    piegee = list(bougies)
    b = piegee[700]
    piegee[700] = Candle(b.open_time_ms, b.open, b.high, b.low * 0.80, b.close, 0.0)
    store.ecrire("P00/USDT", piegee)
    store.ecrire("P01/USDT", bougies_de_marche(2000, graine=2))
    executer(tmp_path / "klines", folds_de_test(1),
             [Variante("v", 2 * 3600_000, Barrieres(50.0, 10.0), 5.0)],
             strategie_fabrique=fabrique_conforme(StrategieToujours),
             racine_bases=tmp_path / "bases", k_max=2)
    morts = [t for t in _trades(tmp_path / "bases")
             if t["pair"] == "P00/USDT" and t["exit_ts_ms"] == 700 * MINUTE_MS]
    assert not morts, f"sortie remplie sur une bougie a volume nul : {morts}"


def marche_delistee_en_plein_fold(
    racine: Path, pair_vivante: str, pair_delistee: str, n_bougies: int, barre_morte: int
) -> None:
    """Deux paires : l'une cote tout le fold, l'autre meurt EN PLEIN TEST.

    `pair_delistee` cote normalement jusqu'a `barre_morte` (a l'INTERIEUR de la
    fenetre de test, jamais avant), puis tombe a volume nul jusqu'a la fin de
    l'historique — le magasin de paires DELISTEES que SP10 introduit, jamais
    exerce jusqu'ici par le moteur de campagne : ni « morte avant le test »
    (deja couvert), ni « morte en cours de fold avec une position ouverte ».
    Barrieres larges (50 %) : les deux paires suivent le meme processus que
    `test_l_horizon_gele_de_la_variante_borne_le_time_stop`, ou elles ne
    touchent jamais sur 600 minutes — la position doit survivre jusqu'a la mort.
    """
    store = KlineStore(Path(racine) / "klines")
    store.ecrire(pair_vivante, bougies_de_marche(n_bougies, graine=1))
    store.ecrire(pair_delistee, [
        Candle(b.open_time_ms, b.open, b.high, b.low, b.close,
               0.0 if i >= barre_morte else b.volume)
        for i, b in enumerate(bougies_de_marche(n_bougies, graine=2))
    ])


def test_une_paire_delistee_en_plein_fold_cloture_au_dernier_prix_vivant(tmp_path):
    """SP10 (T5) : epinglage — la premiere delistee vecue EN PLEIN FOLD.

    Le magasin va gagner des paires delistees en cours d'histoire ; ce chemin
    n'a jamais ete exerce jusqu'ici. `test_une_fenetre_de_test_entierement_morte`
    couvre « morte avant le test » ; celui-ci couvre « morte a mi-fenetre, avec
    une position ouverte » — le mecanisme de la position TUT du legacy, tenue
    21,7 jours sans cotation et gonflant le rendement affiche a 99,2 %. Si le
    moteur oublie B, `reconcile(marks={})` leve `MissingMark` (position encore
    ouverte, aucun prix pour elle) : l'absence d'exception est deja une partie
    de la preuve.
    """
    fold = folds_de_test(1)[0]
    debut_bar, fin_bar = fold.test_debut_ms // MINUTE_MS, fold.test_fin_ms // MINUTE_MS
    barre_morte = debut_bar + (fin_bar - debut_bar) // 2  # mi-fenetre de test
    n_bougies = 2000
    marche_delistee_en_plein_fold(tmp_path, "A/USDT", "B/USDT", n_bougies, barre_morte)
    dernier_close_vivant = bougies_de_marche(n_bougies, graine=2)[barre_morte - 1].close
    barre_morte_ts_ms = barre_morte * MINUTE_MS

    variante = Variante("v_large", 50 * 3600_000, Barrieres(50.0, 50.0), 5.0)
    resultats = executer(tmp_path / "klines", [fold], [variante],
                          strategie_fabrique=fabrique_conforme(StrategieToujours),
                          racine_bases=tmp_path / "bases", k_max=2)

    # 1. executer() rend un ResultatFold sans lever.
    resultat = resultats["v_large"][0]
    assert isinstance(resultat, ResultatFold)

    trades = {t["pair"]: t for t in _trades(tmp_path / "bases")}
    assert set(trades) == {"A/USDT", "B/USDT"}
    b = trades["B/USDT"]
    assert b["exit_px"] is not None, "position sur B jamais fermee : TUT"

    # 2. le ledger de B montre une sortie au DERNIER close vivant de B.
    assert b["exit_reason"] == MOTIF_FIN_DE_FOLD
    assert b["exit_px"] == pytest.approx(dernier_close_vivant)
    assert b["exit_ts_ms"] == (barre_morte - 1) * MINUTE_MS

    # 3. aucune bougie de B apres sa mort n'a produit de fill (journal).
    conn = sqlite3.connect(tmp_path / "bases" / "journal.sqlite")
    entrees_b = conn.execute(
        "SELECT ts_ms FROM decisions WHERE pair = ? AND action = 'entry'", ("B/USDT",)
    ).fetchall()
    fills_tardifs = conn.execute(
        "SELECT COUNT(*) FROM decisions WHERE pair = ? AND action = 'entry' AND ts_ms >= ?",
        ("B/USDT", barre_morte_ts_ms),
    ).fetchone()[0]
    conn.close()
    assert len(entrees_b) == 1 and entrees_b[0][0] < barre_morte_ts_ms
    assert fills_tardifs == 0, f"{fills_tardifs} fill(s) sur B apres sa mort"

    # 4. le rendement du fold integre la perte/le gain de B (pas d'oubli TUT).
    pnl_total = sum(
        pnl_net(t["entry_px"], t["exit_px"], t["qty"], t["fee_bps"], t["spread_bps"])
        for t in trades.values()
    )
    assert resultat.rendement == pytest.approx(pnl_total / CAPITAL_BASE)
    pnl_b = pnl_net(b["entry_px"], b["exit_px"], b["qty"], b["fee_bps"], b["spread_bps"])
    assert pnl_b != 0.0
    assert resultat.rendement != pytest.approx((pnl_total - pnl_b) / CAPITAL_BASE)


def marche_a_volumes_decroissants(racine: Path, volumes: dict[str, float], n: int) -> None:
    """Un marche ou l'ordre ALPHABETIQUE est l'inverse de l'ordre par volume.

    Meme serie de prix pour toutes les paires (meme graine) : seul le volume
    les distingue, donc seule la regle d'ordre peut expliquer qui est trade.
    """
    store = KlineStore(Path(racine) / "klines")
    for pair, volume in volumes.items():
        store.ecrire(pair, [
            Candle(b.open_time_ms, b.open, b.high, b.low, b.close, volume)
            for b in bougies_de_marche(n, graine=1)
        ])


VOLUMES_CROISES = {"AAA/USDT": 10.0, "MMM/USDT": 1_000.0, "ZZZ/USDT": 100_000.0}
"""Ordre alphabetique AAA < MMM < ZZZ, ordre par volume ZZZ > MMM > AAA."""


def test_la_paire_au_plus_gros_volume_train_est_interrogee_la_premiere(tmp_path):
    """Le classement par volume du train decide de QUI est trade, pas l'alphabet.

    Mesure du panel sur les 105 paires reelles, a k_max=3 : la campagne tradait
    1MBABYDOGE/USDT, 1000SATS/USDT et 1INCH/USDT — la tete de l'alphabet — et
    JAMAIS BTC/USDT, premiere par volume et 52e alphabetiquement. `k_max` borne
    la capacite, la boucle casse des qu'elle est epuisee : l'ordre EST la regle
    d'allocation.
    """
    marche_a_volumes_decroissants(tmp_path, VOLUMES_CROISES, n=2000)
    assert paires_du_fold(tmp_path / "klines", folds_de_test(1)[0]) == [
        "ZZZ/USDT", "MMM/USDT", "AAA/USDT"
    ]
    executer(tmp_path / "klines", folds_de_test(1), variantes_de_test(1),
             strategie_fabrique=fabrique_conforme(StrategieToujours),
             racine_bases=tmp_path / "bases", k_max=1)
    tradees = {t["pair"] for t in _trades(tmp_path / "bases")}
    assert tradees == {"ZZZ/USDT"}, f"paires tradees : {sorted(tradees)}"


def test_une_paire_hors_du_top_n_n_est_jamais_tradee(tmp_path):
    """La troncature `classables[:taille]` doit retirer quelque chose.

    Avec `taille=len(trains)` elle n'enlevait rien : l'univers du fold valait
    « toutes les paires stockees classables », donc l'univers du telechargement.
    """
    marche_a_volumes_decroissants(tmp_path, VOLUMES_CROISES, n=2000)
    fold = folds_de_test(1)[0]
    assert paires_du_fold(tmp_path / "klines", fold, taille=2) == ["ZZZ/USDT", "MMM/USDT"]
    executer(tmp_path / "klines", [fold], variantes_de_test(1),
             strategie_fabrique=fabrique_conforme(StrategieToujours),
             racine_bases=tmp_path / "bases", k_max=3)
    tradees = {t["pair"] for t in _trades(tmp_path / "bases")}
    assert tradees == set(VOLUMES_CROISES), "le fixture doit trader les 3 paires a taille pleine"


def test_l_univers_du_fold_est_tronque_au_nombre_de_la_spec(tmp_path):
    """Spec S4 : « le design en trie 60 parmi ~450 ». Le defaut est ce 60."""
    volumes = {f"P{k:03d}/USDT": float(1000 - k) for k in range(70)}
    marche_a_volumes_decroissants(tmp_path, volumes, n=2000)
    univers = paires_du_fold(tmp_path / "klines", folds_de_test(1)[0])
    assert len(univers) == TAILLE_UNIVERS_FOLD
    assert univers[0] == "P000/USDT" and "P060/USDT" not in univers


def marche_en_rampe(racine: Path, volumes: dict[str, float], n: int) -> None:
    """Prix strictement croissants, open et close distincts a chaque barre.

    `open[i] = 100 + i` et `close[i] = 100 + i + 0.5` : un fill lu a la barre de
    decision, a son open comme a son close, est discernable au centieme du fill
    correct a l'ouverture de la barre suivante.
    """
    store = KlineStore(Path(racine) / "klines")
    for pair, volume in volumes.items():
        store.ecrire(pair, [
            Candle(open_time_ms=i * MINUTE_MS, open=100.0 + i, high=100.0 + i + 0.6,
                   low=100.0 + i - 0.1, close=100.0 + i + 0.5, volume=volume)
            for i in range(n)
        ])


def test_le_fill_du_moteur_de_campagne_est_a_l_ouverture_de_la_barre_suivante(tmp_path):
    """Spec S6.1 : « entree et sortie remplies a open[i+1] ».

    Ce test existait pour `replay()` — que le lanceur n'appelle jamais — et pas
    pour le moteur qui decide reellement. Le code etait juste ; c'est la garantie
    de non-regression qui manquait sur le chemin qui rend le verdict.

    Un fill au close de la barre de decision offrait 0,0275 % par aller-retour,
    soit 10,2 % du plancher de cout, gratuitement a la strategie.
    """
    marche_en_rampe(tmp_path, {"AAA/USDT": 10.0, "ZZZ/USDT": 1000.0}, n=2000)
    fold = folds_de_test(1)[0]
    executer(tmp_path / "klines", [fold],
             [Variante("v", 2 * 3600_000, Barrieres(50.0, 50.0), 5.0)],
             strategie_fabrique=fabrique_conforme(StrategieUneFois),
             racine_bases=tmp_path / "bases", k_max=1)
    trades = _trades(tmp_path / "bases")
    assert len(trades) == 1
    entree = trades[0]
    barre_de_decision = fold.test_debut_ms // MINUTE_MS
    barre_de_fill = barre_de_decision + 1
    assert entree["entry_ts_ms"] == barre_de_fill * MINUTE_MS
    assert entree["entry_px"] == pytest.approx(100.0 + barre_de_fill)
    # Les deux prix de la barre de DECISION, explicitement exclus.
    assert entree["entry_px"] != pytest.approx(100.0 + barre_de_decision)
    assert entree["entry_px"] != pytest.approx(100.0 + barre_de_decision + 0.5)


def test_fee_bps_traverse_le_moteur_jusqu_au_ledger(tmp_path):
    """Le cout n'est plus un forfait du module : il TRAVERSE jusqu'au ledger.

    Les deux cotes de toute comparaison paient le meme cout, ou la comparaison
    ment — et le premier cote, c'est le moteur. La colonne `fee_bps` de chaque
    trade est ce qui le prouve : le `Ledger` du couple est construit avec le taux
    RECU, `pnl_net` le facture aux deux jambes, et `_refuser_si_config_a_change`
    interdit ensuite qu'un run porte deux modeles de cout.

    L'engagement BNB de SP8 (7,5 bps/cote) n'etait mesurable d'aucune facon
    tant que le taux etait code au point de construction.
    """
    preparer_marche(tmp_path, paires=3, n_bougies=2000)
    executer(tmp_path / "klines", folds_de_test(1), variantes_de_test(1),
             strategie_fabrique=fabrique_conforme(StrategieToujours),
             racine_bases=tmp_path / "bnb", k_max=3, fee_bps=7.5)
    assert {t["fee_bps"] for t in _trades(tmp_path / "bnb")} == {7.5}


def test_le_defaut_de_fee_bps_du_moteur_est_intact(tmp_path):
    """Elargissement d'API, jamais changement de defaut : sans l'argument, le
    moteur facture exactement `FEE_BPS_DEFAUT`, et tout ce qui a ete mesure
    avant SP8 reste comparable a ce qui le sera apres."""
    preparer_marche(tmp_path, paires=3, n_bougies=2000)
    executer(tmp_path / "klines", folds_de_test(1), variantes_de_test(1),
             strategie_fabrique=fabrique_conforme(StrategieToujours),
             racine_bases=tmp_path / "bases", k_max=3)
    assert {t["fee_bps"] for t in _trades(tmp_path / "bases")} == {FEE_BPS_DEFAUT}


def test_un_fee_bps_negatif_leve_avant_toute_lecture_de_marche(tmp_path):
    """Un cout negatif est une subvention : il rendrait toute strategie
    rentable a l'usure. La garde tombe A L'ENTREE — aucun fold n'est ici
    fourni, et le magasin nomme n'existe meme pas : c'est la preuve que rien
    n'est rejoue avant que le taux ne soit valide."""
    with pytest.raises(ValueError, match="fee_bps"):
        executer(tmp_path / "magasin_absent", [], variantes_de_test(1),
                 strategie_fabrique=fabrique_conforme(StrategieToujours),
                 racine_bases=tmp_path / "bases", fee_bps=-0.1)
