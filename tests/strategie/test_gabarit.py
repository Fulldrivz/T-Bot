import numpy as np

from tbot.data.colonnes import PaireColonnes
from tbot.engine.barrieres import Barrieres
from tbot.strategie.gabarit import LOOKBACK_MAX_MINUTES, StrategieSignal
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
    assert (avant.pair, avant.barrieres, avant.raison) == (apres.pair, apres.barrieres, apres.raison)  # noqa: E501 — test du brief, verbatim


class _SignalCurieux:
    """Un cinquieme signal de paire qui voudrait lire TOUTE la vue."""

    nom = "curieux"

    def tire(self, vue, ts_ms):
        self.barres_vues = len(vue)
        self.dernier_ts_de_la_vue = int(vue.open_time_ms[-1])
        return False


def test_le_gabarit_borne_le_lookback_servi_au_signal():
    """§3 : le lookback des signaux de paire est borne a 10 080 barres — sept
    jours. Le nombre n'existait ni en constante, ni en garde, ni en test : le
    contrat tenait de fait (FadeDeSpike lit 31 barres) mais rien n'empechait un
    cinquieme signal de lire tout le train du fold. La garde est structurelle :
    le gabarit ne PEUT pas servir davantage."""
    assert LOOKBACK_MAX_MINUTES == 10_080
    signal = _SignalCurieux()
    StrategieSignal(signal, _variante()).decider(_vue(n=LOOKBACK_MAX_MINUTES + 5_000))
    assert signal.barres_vues == LOOKBACK_MAX_MINUTES


def test_borner_le_lookback_ne_deplace_pas_l_instant_de_decision():
    """La derniere barre est la meme des deux cotes : la garde change ce que le
    signal peut REGARDER, jamais QUAND il decide."""
    signal, n = _SignalCurieux(), LOOKBACK_MAX_MINUTES + 5_000
    StrategieSignal(signal, _variante()).decider(_vue(n=n))
    assert signal.dernier_ts_de_la_vue == (n - 1) * MINUTE_MS


def test_une_vue_plus_courte_que_le_plafond_est_servie_telle_quelle():
    """Borner ne complete jamais : une serie plus courte passe intacte."""
    signal = _SignalCurieux()
    StrategieSignal(signal, _variante()).decider(_vue(n=40))
    assert signal.barres_vues == 40
