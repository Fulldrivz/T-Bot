import sqlite3

import pytest

from tbot.core.ledger import Ledger, ReconciliationError
from tbot.core.types import Candle
from tbot.data.integrity import Segment
from tbot.engine.barrieres import Barrieres
from tbot.engine.journal import ACTION_ENTREE, ACTION_REJET, Journal
from tbot.engine.replay import FermetureImpossible, Intent, replay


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
            return Intent(pair="BTC/USDT", barrieres=Barrieres(2.0, 1.0), raison="test_entree")
        return None


def segment(n: int, prix_depart: float = 100.0, pas: float = 0.0) -> Segment:
    bougies = [
        Candle(open_time_ms=i * 60_000, open=prix_depart + i * pas,
               high=prix_depart + i * pas + 0.5, low=prix_depart + i * pas - 0.5,
               close=prix_depart + i * pas, volume=1.0)
        for i in range(n)
    ]
    return Segment(pair="BTC/USDT", bougies=bougies)


def corrompre(led, delta: float) -> None:
    """Desynchronise le ledger pour armer l'invariant. Outil de test, pas de prod."""
    led.conn.execute(
        "UPDATE trades SET pnl = pnl + ? WHERE run_id=? AND exit_px IS NOT NULL",
        (delta, led.run_id),
    )
    led.conn.commit()


def outils(tmp_path, capital=1000.0):
    led = Ledger(tmp_path / "l.sqlite3", run_id="r1", capital_base=capital, fee_bps=10.0)
    jrn = Journal(tmp_path / "j.sqlite3", run_id="r1")
    return led, jrn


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


def test_une_exception_de_strategie_ne_laisse_pas_de_position_orpheline(tmp_path):
    """Garantie n1 : aucune position ne survit a un segment, meme interrompu."""

    class Explosive:
        def __init__(self):
            self.arme = True

        def reset(self):
            self.arme = True

        def on_bar(self, vue):
            if len(vue) >= 6:
                raise RuntimeError("bug dans la strategie")
            if self.arme and len(vue) >= 3:
                self.arme = False
                return Intent(pair="BTC/USDT", barrieres=Barrieres(2.0, 1.0), raison="entree")
            return None

    led, jrn = outils(tmp_path)
    with pytest.raises(RuntimeError):
        replay(segment(30), Explosive(), led, jrn)
    rows = led.raw_rows()
    assert len(rows) == 1
    assert rows[0]["exit_px"] is not None, "position orpheline : jamais fermee"
    assert rows[0]["exit_reason"] == "segment_interrompu"
    led.reconcile(marks={})


# test_un_stop_invalide_est_journalise_avant_de_lever a disparu avec stop_px : Barrieres
# se valide elle-meme dans son __post_init__ (tp_pct < 2.0 ou sl_pct <= 0), avant meme la
# construction d'un Intent, donc avant tout appel a _faute_de_contrat. Cette couverture
# vit desormais dans tests/engine/test_barrieres.py (test_un_take_profit_sous_2_pourcent_est_refuse,
# test_un_stop_nul_ou_negatif_est_refuse). La garantie n2 ("tout candidat evalue produit une
# ligne, meme fautif") reste couverte par test_une_raison_vide_n_engage_aucun_capital et
# test_une_intention_sur_une_autre_paire_que_le_segment_est_refusee, les deux fautes que
# _faute_de_contrat verifie encore.


def test_une_raison_vide_n_engage_aucun_capital(tmp_path):
    class RaisonVide:
        def reset(self):
            pass

        def on_bar(self, vue):
            if len(vue) >= 3:
                return Intent(pair="BTC/USDT", barrieres=Barrieres(2.0, 1.0), raison="   ")
            return None

    led, jrn = outils(tmp_path)
    with pytest.raises(ValueError):
        replay(segment(20), RaisonVide(), led, jrn)
    assert led.raw_rows() == [], "capital engage sans ligne de journal"
    rejets = [r for r in jrn.rows() if r["action"] == ACTION_REJET]
    assert len(rejets) == 1


def test_un_echec_de_fermeture_forcee_ne_masque_pas_l_incident(tmp_path, monkeypatch):
    """Defense en profondeur : les deux incidents restent visibles dans la chaine."""

    class Explosive:
        def __init__(self):
            self.arme = True

        def reset(self):
            self.arme = True

        def on_bar(self, vue):
            if len(vue) >= 6:
                raise RuntimeError("boom-original")
            if self.arme and len(vue) >= 3:
                self.arme = False
                return Intent(pair="BTC/USDT", barrieres=Barrieres(2.0, 1.0), raison="entree")
            return None

    led, jrn = outils(tmp_path)

    def record_exit_casse(*args, **kwargs):
        raise sqlite3.OperationalError("disque plein")

    monkeypatch.setattr(led, "record_exit", record_exit_casse)
    with pytest.raises(FermetureImpossible) as exc:
        replay(segment(30), Explosive(), led, jrn)
    assert "BTC/USDT" in str(exc.value)
    assert isinstance(exc.value.__cause__, sqlite3.OperationalError)
    assert isinstance(exc.value.__cause__.__context__, RuntimeError)


def test_une_panne_du_journal_a_l_entree_ne_laisse_pas_de_position_orpheline(tmp_path,
                                                                              monkeypatch):
    """Le capital est engage par record_entry ; si le journal tombe ensuite, la
    position doit rester suivie par le moteur, donc fermee par le finally."""
    led, jrn = outils(tmp_path)
    vrai_enregistrer = jrn.enregistrer

    def journal_casse(decision_id, pair, ts_ms, action, raison, details=None):
        if action == ACTION_ENTREE:
            raise RuntimeError("panne disque simulee a l'entree")
        return vrai_enregistrer(decision_id, pair, ts_ms, action, raison, details)

    monkeypatch.setattr(jrn, "enregistrer", journal_casse)
    with pytest.raises((RuntimeError, FermetureImpossible)):
        replay(segment(20), StrategieUneFois(), led, jrn)

    rows = led.raw_rows()
    assert len(rows) == 1
    assert rows[0]["exit_px"] is not None, (
        "position orpheline : engagee en base et jamais suivie par le moteur"
    )


def test_le_moteur_verifie_l_invariant_comptable_a_chaque_replay(tmp_path):
    """Spec S6.2 : l'invariant est verifie PAR LE MOTEUR, pas par l'appelant.

    Un invariant dont le declenchement depend de la bonne volonte de l'appelant
    est un interrupteur, ce que le principe P2 interdit.
    """
    led, jrn = outils(tmp_path)
    replay(segment(30, pas=0.1), StrategieUneFois(), led, jrn)
    corrompre(led, delta=5.0)
    with pytest.raises(ReconciliationError):
        replay(segment(10), StrategieJamais(), led, jrn)


class StrategieAChaqueBarre:
    """Emet un candidat a chaque barre : 50 candidats, 1 seule entree possible."""

    def reset(self):
        pass

    def on_bar(self, vue):
        return Intent(pair="BTC/USDT", barrieres=Barrieres(2.0, 1.0), raison="candidat")


def test_chaque_candidat_evalue_produit_une_ligne_meme_quand_une_position_est_ouverte(tmp_path):
    """Spec S6.3. Le legacy : 158 entrees, 0 rejet, selectivite immesurable.

    Sans cette ligne, 49 candidats sur 50 disparaissent en silence et
    taux_de_rejet() vaut 0.0 — le chiffre exact du systeme precedent.
    """
    led, jrn = outils(tmp_path)
    n = 50
    replay(segment(n), StrategieAChaqueBarre(), led, jrn, max_hold_bars=10_000)
    lignes = jrn.rows()
    entrees = [r for r in lignes if r["action"] == "entry"]
    rejets = [r for r in lignes if r["action"] == ACTION_REJET]
    assert len(entrees) == 1
    assert len(rejets) == n - 1
    assert jrn.taux_de_rejet() > 0.0
    assert "deja ouverte" in rejets[0]["raison"]


class StrategieAUnInstantPrecis:
    """Entre a un horodatage ABSOLU : c'est ainsi que deux folds collisionnent."""

    def __init__(self, ts_ms: int):
        self.ts_ms = ts_ms

    def reset(self):
        pass

    def on_bar(self, vue):
        if vue.now.open_time_ms == self.ts_ms:
            return Intent(pair="BTC/USDT", barrieres=Barrieres(2.0, 1.0), raison="entree")
        return None


def _fenetre(debut_barre: int, n: int) -> Segment:
    return Segment(
        pair="BTC/USDT",
        bougies=[
            Candle(open_time_ms=(debut_barre + i) * 60_000, open=100.0, high=100.5,
                   low=99.5, close=100.0, volume=1.0)
            for i in range(n)
        ],
    )


def test_deux_segments_de_la_meme_paire_ne_collisionnent_pas_dans_un_meme_ledger(tmp_path):
    """Le walk-forward de SP3 rejoue par construction des segments qui se recouvrent.

    La collision est certaine, pas hypothetique, et elle survient APRES l'ecriture
    de la ligne `entry` du journal : journal et ledger divergent.
    """
    led, jrn = outils(tmp_path)
    fold_a = _fenetre(0, 20)
    fold_b = _fenetre(10, 20)
    assert fold_a.id != fold_b.id
    replay(fold_a, StrategieAUnInstantPrecis(600_000), led, jrn)
    replay(fold_b, StrategieAUnInstantPrecis(600_000), led, jrn)
    ids = [r["decision_id"] for r in led.raw_rows()]
    assert len(ids) == 2
    assert len(set(ids)) == 2, f"collision de decision_id : {ids}"
    # decision_id est desormais prefixe par le run_id ("{run_id}|{segment.id}:...") :
    # le segment.id n'est donc plus en tete de chaine, mais reste present.
    assert fold_a.id in ids[0] and fold_b.id in ids[1]


def test_deux_variantes_du_meme_fold_ne_collisionnent_pas(tmp_path):
    """Garde de non-regression : deux variantes du meme fold coexistent dans
    le meme fichier sqlite sans se marcher dessus.

    Ce n'est pas un test de protection anti-collision : l'index unique du
    ledger porte deja (run_id, decision_id) en colonnes separees, donc deux
    run_id distincts ne collisionnent jamais, quel que soit le contenu de
    decision_id. Ce que ce test verifie reellement, c'est le format retenu
    apres correction de spec : le run_id ne porte PAS la paire. Le S2.2
    impose un regime portefeuille (K positions simultanees toutes paires
    confondues) : un portefeuille est un seul ledger par (fold, variante),
    sinon la contrainte de K n'est pas applicable et open_notional reste
    incalculable. Format retenu : {fold}:{variante}:{spread} ; la paire vit
    dans la colonne `pair` de chaque ligne du ledger, ou elle suffit.
    """
    seg = segment(20)
    for variante in ("12h_v_2_1", "12h_v_3_3"):
        led = Ledger(tmp_path / "l.sqlite3", run_id=f"0:{variante}:5",
                     capital_base=1000.0, fee_bps=10.0)
        jrn = Journal(tmp_path / "j.sqlite3", run_id=f"0:{variante}:5")
        replay(seg, StrategieUneFois(), led, jrn)
    total = sum(
        len(Ledger(tmp_path / "l.sqlite3", run_id=f"0:{v}:5",
                   capital_base=1000.0, fee_bps=10.0).raw_rows())
        for v in ("12h_v_2_1", "12h_v_3_3")
    )
    assert total == 2


def test_une_intention_sur_une_autre_paire_que_le_segment_est_refusee(tmp_path):
    """P8. Sans ce controle : un trade DOGE/USDT comptabilise avec les prix de
    BTC/USDT, invariant vert. Inoffensif tant qu'aucune strategie n'existe,
    garanti nuisible des SP4."""

    class PaireEtrangere:
        def reset(self):
            pass

        def on_bar(self, vue):
            if len(vue) >= 3:
                return Intent(
                    pair="DOGE/USDT", barrieres=Barrieres(2.0, 1.0), raison="mauvaise paire"
                )
            return None

    led, jrn = outils(tmp_path)
    with pytest.raises(ValueError, match="DOGE/USDT"):
        replay(segment(20), PaireEtrangere(), led, jrn)
    rejets = [r for r in jrn.rows() if r["action"] == ACTION_REJET]
    assert len(rejets) == 1
    assert "contrat" in rejets[0]["raison"]
    assert led.raw_rows() == [], "aucun capital ne doit avoir ete engage"


def test_une_interruption_pendant_la_fermeture_forcee_ne_laisse_pas_de_position(tmp_path,
                                                                                monkeypatch):
    """`except Exception` laissait passer BaseException : un KeyboardInterrupt
    pendant la fermeture forcee laissait une position orpheline SANS lever
    FermetureImpossible. Le `raise ... from` conserve la chaine : rien n'est avale."""

    class Explosive:
        def __init__(self):
            self.arme = True

        def reset(self):
            self.arme = True

        def on_bar(self, vue):
            if len(vue) >= 6:
                raise RuntimeError("boom-original")
            if self.arme and len(vue) >= 3:
                self.arme = False
                return Intent(pair="BTC/USDT", barrieres=Barrieres(2.0, 1.0), raison="entree")
            return None

    led, jrn = outils(tmp_path)

    def record_exit_interrompu(*args, **kwargs):
        raise KeyboardInterrupt("ctrl-c pendant la fermeture")

    monkeypatch.setattr(led, "record_exit", record_exit_interrompu)
    with pytest.raises(FermetureImpossible) as exc:
        replay(segment(30), Explosive(), led, jrn)
    assert "BTC/USDT" in str(exc.value)
    assert isinstance(exc.value.__cause__, KeyboardInterrupt)
    assert isinstance(exc.value.__cause__.__context__, RuntimeError)
