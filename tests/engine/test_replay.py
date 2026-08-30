import sqlite3

import pytest

from tbot.core.ledger import Ledger
from tbot.core.types import Candle
from tbot.data.integrity import Segment
from tbot.engine.journal import ACTION_REJET, Journal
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
                return Intent(pair="BTC/USDT", stop_px=vue.now.close * 0.98, raison="entree")
            return None

    led, jrn = outils(tmp_path)
    with pytest.raises(RuntimeError):
        replay(segment(30), Explosive(), led, jrn)
    rows = led.raw_rows()
    assert len(rows) == 1
    assert rows[0]["exit_px"] is not None, "position orpheline : jamais fermee"
    assert rows[0]["exit_reason"] == "segment_interrompu"
    led.reconcile(marks={})


def test_un_stop_invalide_est_journalise_avant_de_lever(tmp_path):
    """Garantie n2 : tout candidat evalue produit une ligne, meme fautif."""

    class StopInvalide:
        def reset(self):
            pass

        def on_bar(self, vue):
            if len(vue) >= 3:
                return Intent(
                    pair="BTC/USDT", stop_px=vue.now.close * 1.05, raison="stop trop haut"
                )
            return None

    led, jrn = outils(tmp_path)
    with pytest.raises(ValueError):
        replay(segment(20), StopInvalide(), led, jrn)
    rejets = [r for r in jrn.rows() if r["action"] == ACTION_REJET]
    assert len(rejets) == 1
    assert "contrat" in rejets[0]["raison"]
    assert led.raw_rows() == [], "aucun capital ne doit avoir ete engage"


def test_une_raison_vide_n_engage_aucun_capital(tmp_path):
    class RaisonVide:
        def reset(self):
            pass

        def on_bar(self, vue):
            if len(vue) >= 3:
                return Intent(pair="BTC/USDT", stop_px=vue.now.close * 0.98, raison="   ")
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
                return Intent(pair="BTC/USDT", stop_px=vue.now.close * 0.98, raison="entree")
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
