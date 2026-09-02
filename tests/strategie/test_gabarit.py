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
    assert (avant.pair, avant.barrieres, avant.raison) == (apres.pair, apres.barrieres, apres.raison)  # noqa: E501 — test du brief, verbatim
