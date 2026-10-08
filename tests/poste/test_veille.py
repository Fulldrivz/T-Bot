"""VEILLE-SP12-001 : le processus reste vivant mais l'horloge saute (veille du Mac).

Spec §7 et invariant I3 : incident `veille`, segment `degrade`, franchissements de barriere
NOTES au retour, aucun fill retroactif ; une position n'est degradee que si elle a traverse
le segment.
"""

import pytest

from tbot.core.types import Candle
from tbot.poste.cotation import CotationSpot
from tbot.poste.fills import FiltresSymbole
from tbot.poste.horloge import HorlogeSimulee
from tbot.poste.pilote import Pilote
from tbot.poste.session import ConfigSession, MagasinSession

MINUTE = 60_000
DEBUT = 1_700_000_040_000  # creation, pile sur une frontiere de minute
PAYLOAD = {
    "name": "veille",
    "instrument": "BTCUSDT",
    "initial_capital": 1000.0,
    "account_mode": "manual",
    "feed_mode": "synthetic",
    "fee_bps": 10.0,
    "slippage_bps": 5.0,
    "risk_pct": 0.02,
    "max_position_pct": 0.25,
    "max_portfolio_pct": 0.75,
    "stop_loss_pct": 0.02,
    "take_profit_pct": 0.04,
    "horizon_ms": 86_400_000,
    "seed": 1,
}


class FluxPrix:
    """Prix impose par minute : `prix(m)`. Cotation = prix de la minute courante ; bougies
    closes rendues une seule fois, low/high = prix de la minute (un creux est visible)."""

    def __init__(self, horloge, prix):
        self.horloge, self.prix, self._rendues = horloge, prix, 0

    def _minute(self, t_ms):
        return (t_ms - DEBUT) // MINUTE

    def cotation(self, t_requete_ms=None):
        t = self.horloge.utc_ms()
        bid = self.prix(self._minute(t))
        return CotationSpot(
            "BTCUSDT", bid, 5.0, bid + 0.1, 5.0, t, t, self.horloge.mono_ns(), "synthetic"
        )

    def bougies_closes(self, jusqua_ms):
        out = []
        while DEBUT + (self._rendues + 1) * MINUTE <= jusqua_ms:
            m, c = self._rendues, self.prix(self._rendues)
            out.append(Candle(DEBUT + m * MINUTE, c, c, c, c, 1.0))
            self._rendues += 1
        return out


def creux(m):
    return 96.0 if 5 <= m < 8 else 100.0


def fabriquer(tmp_path, prix=lambda m: 100.0):
    h = HorlogeSimulee(DEBUT)
    config = ConfigSession.depuis_payload(PAYLOAD, id="v1", created_at_ms=DEBUT)
    magasin = MagasinSession(tmp_path, "v1")
    magasin.ecrire_config(config)
    flux = FluxPrix(h, prix)
    return Pilote(config, magasin, h, flux, flux, FiltresSymbole(0.001, 5.0)), h


def tics(p, h, n, pas_ms=5_000):
    for _ in range(n):
        h.avancer(pas_ms)
        p.tick()


def veilles(p):
    return [i for i in p.incidents() if i["type"] == "veille"]


def test_sans_saut_d_horloge_aucun_incident_veille(tmp_path):
    p, h = fabriquer(tmp_path)
    p.demarrer()
    tics(p, h, 30)
    assert veilles(p) == [] and p.etat.segments_degrades == []
    p.close()


def test_un_saut_d_horloge_ouvre_un_incident_veille_et_un_segment_degrade(tmp_path):
    p, h = fabriquer(tmp_path)
    p.demarrer()
    tics(p, h, 2)
    avant, revision = h.utc_ms(), p.etat.revision
    h.avancer(10 * MINUTE)
    p.tick()
    v = veilles(p)
    assert len(v) == 1
    assert v[0]["debut_ms"] == avant and v[0]["fin_ms"] == h.utc_ms()
    assert v[0]["details"]["duree_ms"] == 10 * MINUTE
    assert p.etat.segments_degrades == [[avant, h.utc_ms()]]
    assert p.etat.revision > revision  # mutation significative
    tics(p, h, 3)  # le retour a la normale n'ouvre pas de nouvel incident
    assert len(veilles(p)) == 1
    p.close()


def test_un_saut_juste_sous_le_ttl_n_est_pas_une_veille(tmp_path):
    p, h = fabriquer(tmp_path)
    p.demarrer()
    tics(p, h, 1)
    h.avancer(p.config.ttl_ms)
    p.tick()
    assert veilles(p) == []
    p.close()


def test_franchissement_pendant_l_absence_note_sans_fill_retroactif(tmp_path):
    p, h = fabriquer(tmp_path, prix=creux)
    p.demarrer()
    p.ordre_achat("r1", 100.0, 0.02, 0.04)
    tics(p, h, 2)  # fill a la cotation demandee apres le delai
    assert len(p.positions()) == 1
    decision = p.positions()[0]["decision_id"]
    h.avancer(9 * MINUTE - 10_000)  # le Mac dort pendant le creux (minutes 5 a 7)
    p.tick()  # reveil a la minute 9 : bid 100, le stop n'est pas touche MAINTENANT
    v = veilles(p)
    assert len(v) == 1
    franchis = v[0]["details"]["franchissements"]
    assert franchis == [
        {"decision_id": decision, "barriere": "stop_loss", "open_time_ms": DEBUT + 5 * MINUTE}
    ]
    assert len(p.positions()) == 1  # aucun fill retroactif au prix du creux
    assert [o for o in p.ordres() if o["kind"] == "exit"] == []
    assert p.positions()[0]["degraded"] is True
    p.close()


def test_seule_une_position_qui_a_traverse_le_segment_est_degradee(tmp_path):
    p, h = fabriquer(tmp_path)
    p.demarrer()
    p.ordre_achat("r1", 100.0, 0.02, 0.04)
    tics(p, h, 2)
    h.avancer(10 * MINUTE)
    p.tick()
    p.ordre_achat("r2", 100.0, 0.02, 0.04)
    tics(p, h, 2)
    degrade = {pos["decision_id"].split("|")[-1]: pos["degraded"] for pos in p.positions()}
    assert degrade == {"r1": True, "r2": False}
    p.close()


@pytest.mark.parametrize("pause", [True, False])
def test_redemarrer_apres_une_pause_ne_fabrique_pas_de_veille(tmp_path, pause):
    """Un demarrage remet la reference a zero : seule la veille d'un processus EN SERVICE compte."""
    p, h = fabriquer(tmp_path)
    p.demarrer()
    tics(p, h, 1)
    if pause:
        p.suspendre()
    h.avancer(10 * MINUTE)  # aucun tic : personne ne pilotait la session
    if pause:
        p.demarrer()
        p.tick()
        assert veilles(p) == []
    else:
        p.tick()
        assert len(veilles(p)) == 1
    p.close()
