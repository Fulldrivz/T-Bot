"""Tranche 2 : le compte bot, strategie FIXE, decisions sur bougies closes RECUES (CX-002).

Rythme REEL reproduit : cotations lues toutes les 5 s, bougies closes toutes les 60 s. Un tic
de 60 s ferait perimer une intention (TTL 60 s) avant tout fill — c'est ce qu'un premier jet
de ces tests avait montre.
"""

import pytest

from tbot.core.types import Candle
from tbot.poste.cotation import CotationSpot
from tbot.poste.fills import FiltresSymbole
from tbot.poste.horloge import HorlogeSimulee
from tbot.poste.pilote import Pilote
from tbot.poste.session import ConfigSession, MagasinSession

MINUTE = 60_000
TIC = 5_000
DEBUT = 1_700_000_040_000  # creation, sur une frontiere de minute
FILTRES = FiltresSymbole(0.001, 5.0)
POLITIQUE = {"signal": "fade_de_spike", "params": {"seuil_pct": -1.5}, "version": "v1"}
PAYLOAD = {
    "name": "bot",
    "instrument": "BTCUSDT",
    "initial_capital": 1000.0,
    "account_mode": "bot",
    "feed_mode": "synthetic",
    "fee_bps": 10.0,
    "slippage_bps": 5.0,
    "risk_pct": 0.02,
    "max_position_pct": 0.25,
    "max_portfolio_pct": 0.75,
    "stop_loss_pct": 0.02,
    "take_profit_pct": 0.04,
    "horizon_ms": 3_600_000,
    "seed": 3,
    "delai_ms": 2_000,
    "ttl_ms": 60_000,
    "cadence_cotations_ms": 5_000,
    "signal_policy": POLITIQUE,
}


class FluxScenario:
    """Bougies et cotations SCRIPTEES : une bougie par minute depuis `debut`, close impose ;
    la cotation porte le dernier close connu. `trous` = minutes sans bougie (jamais comblees)."""

    def __init__(self, closes, horloge, debut=DEBUT, trous=()):
        self.closes, self.horloge, self.debut, self.trous = list(closes), horloge, debut, set(trous)
        self._rendues = 0

    def bougies_closes(self, jusqua_ms):
        out = []
        while self._rendues < len(self.closes):
            i = self._rendues
            ouverture = self.debut + i * MINUTE
            if ouverture + MINUTE > jusqua_ms:
                break
            self._rendues += 1
            if i in self.trous:
                continue
            c = self.closes[i]
            out.append(Candle(ouverture, c, c * 1.001, c * 0.999, c, 1.0))
        return out

    def cotation(self, t_requete_ms=None):
        dernier = self.closes[max(0, min(self._rendues, len(self.closes)) - 1)]
        t = self.horloge.utc_ms()
        return CotationSpot(
            "BTCUSDT", dernier, 5.0, dernier + 0.1, 5.0, t, t, self.horloge.mono_ns(), "synthetic"
        )


def fabriquer(tmp_path, closes, id_="b1", trous=(), payload=PAYLOAD):
    h = HorlogeSimulee(DEBUT)
    config = ConfigSession.depuis_payload(payload, id=id_, created_at_ms=DEBUT)
    magasin = MagasinSession(tmp_path, id_)
    if not magasin.existe():
        magasin.ecrire_config(config)
    flux = FluxScenario(closes, h, trous=trous)
    return Pilote(config, magasin, h, flux, flux, FILTRES), h, magasin


def tics(p, h, n):
    for _ in range(n):
        h.avancer(TIC)
        p.tick()


def jusqua_bougie(p, h, k):
    """Avance par tics de 5 s jusqu'a ce que `k` bougies aient ete OBSERVEES (journal)."""
    for _ in range(k * 12 + 24):
        if len(p.journal.bougies("BTCUSDT")) >= k:
            return
        tics(p, h, 1)
    raise AssertionError(f"{k} bougies jamais observees")


CALME = [100.0] * 40
CHUTE = [100.0] * 30 + [98.0] + [98.0] * 9  # -2 % en 30 min a la 31e bougie


def test_preparation_explicite_avant_le_lookback(tmp_path):
    p, h, _ = fabriquer(tmp_path, CALME)
    p.demarrer()
    s = p.strategie()
    assert s["state"] == "preparing" and s["admissible"] is False
    assert s["reason"] == "lookback_insuffisant" and s["required_bars"] == 31
    jusqua_bougie(p, h, 10)
    s = p.strategie()
    assert s["observed_bars"] == 10 and s["contiguous_bars"] == 10 and s["state"] == "preparing"
    assert s["version"] == "v1" and s["signal"] == "fade_de_spike"
    assert p.ordres() == []  # aucune intention pendant la preparation
    p.close()


def test_entree_du_bot_sur_bougie_close_puis_fill_a_une_cotation_demandee_apres(tmp_path):
    p, h, _ = fabriquer(tmp_path, CHUTE)
    p.demarrer()
    jusqua_bougie(p, h, 31)  # la 31e bougie (close 98) est recue a ce tic : decision + intention
    ordres = p.ordres()
    assert len(ordres) == 1 and ordres[0]["origin"] == "strategy"
    assert ordres[0]["status"] == "pending"
    assert p.positions() == []  # la cotation de CE tic a ete demandee avant t_intention + delai
    assert p.strategie()["state"] == "ready" and p.strategie()["last_decision_ms"] == h.utc_ms()
    tics(p, h, 1)  # 5 s plus tard : cotation demandee apres t_intention + 2 s -> fill
    pos = p.positions()
    assert len(pos) == 1 and pos[0]["origin"] == "strategy"
    assert pos[0]["stop_px"] == pytest.approx(pos[0]["entry_px"] * 0.98)
    assert pos[0]["take_profit_px"] == pytest.approx(pos[0]["entry_px"] * 1.04)
    entrees = [d for d in p.decisions() if d["action"] == "entry"]
    assert len(entrees) == 1
    assert entrees[0]["details"]["rendement_30min_pct"] == pytest.approx(-2.0)
    assert entrees[0]["details"]["version"] == "v1"
    p.close()


def test_abstention_journalisee_avec_ses_details(tmp_path):
    p, h, _ = fabriquer(tmp_path, CALME)
    p.demarrer()
    jusqua_bougie(p, h, 33)
    rejets = [d for d in p.decisions() if d["action"] == "reject"]
    assert len(rejets) == 33 and p.ordres() == []
    assert rejets[0]["raison"].startswith("lookback_insuffisant")
    assert rejets[-1]["raison"] == "aucun signal" and rejets[-1]["details"]["tire"] is False
    evenements, _ = p.journal.evenements(0, 2000)
    decisions = [e for e in evenements if e["type"] == "decision"]
    assert len(decisions) == 33 and decisions[-1]["details"]["action"] == "reject"
    p.close()


def test_une_position_ou_une_intention_en_attente_compte_dans_k_max(tmp_path):
    closes = [100.0] * 30 + [98.0, 96.0, 94.0] + [94.0] * 10  # chutes successives
    p, h, _ = fabriquer(tmp_path, closes)
    p.demarrer()
    jusqua_bougie(p, h, 31)
    tics(p, h, 1)  # fill de la premiere
    assert len(p.positions()) == 1
    jusqua_bougie(p, h, 32)  # la 32e bougie tire aussi, mais la place est prise
    assert len([o for o in p.ordres() if o["kind"] == "entry"]) == 1
    rejets = [d for d in p.decisions() if d["action"] == "reject"]
    assert rejets[-1]["raison"] == "position deja ouverte ou entree en attente"
    p.close()


def test_ordre_manuel_refuse_sur_un_compte_bot_mais_cloture_autorisee(tmp_path):
    p, h, _ = fabriquer(tmp_path, CHUTE)
    p.demarrer()
    with pytest.raises(RuntimeError, match="compte bot"):
        p.ordre_achat("r1", 100.0, 0.02, 0.04)
    jusqua_bougie(p, h, 31)
    tics(p, h, 1)
    assert len(p.positions()) == 1
    p.fermer("r2", p.positions()[0]["decision_id"])
    tics(p, h, 1)
    assert p.positions() == [] and p.etat.manual_interventions == 1
    p.close()


def test_redemarrage_ne_redecide_pas_la_meme_bougie_et_garde_l_intention(tmp_path):
    p, h, _ = fabriquer(tmp_path, CHUTE)
    p.demarrer()
    jusqua_bougie(p, h, 31)
    avant = len(p.decisions())
    assert len(p.ordres()) == 1
    p.close()
    p2, _, _ = fabriquer(tmp_path, CHUTE)  # meme horloge de depart : rien de neuf n'est recu
    p2.demarrer()
    p2.tick()  # aucune nouvelle bougie close
    assert len(p2.decisions()) == avant and len(p2.ordres()) == 1
    assert p2.strategie()["last_decision_ms"] is not None
    p2.close()


def test_un_trou_dans_le_lookback_bloque_la_decision(tmp_path):
    p, h, _ = fabriquer(tmp_path, CHUTE, trous={20})
    p.demarrer()
    jusqua_bougie(p, h, 32)  # 33 minutes ecoulees, la 21e n'a jamais ete recue
    s = p.strategie()
    assert s["admissible"] is False and s["reason"] == "fenetre_trouee" and p.ordres() == []
    assert s["observed_bars"] == 32 and s["contiguous_bars"] == 12
    p.close()


def test_config_bot_exige_une_politique_valide():
    with pytest.raises(ValueError, match="signal_policy"):
        ConfigSession.depuis_payload(
            {k: v for k, v in PAYLOAD.items() if k != "signal_policy"}, id="x", created_at_ms=DEBUT
        )
    with pytest.raises(ValueError, match="seuil_pct"):
        ConfigSession.depuis_payload(
            PAYLOAD | {"signal_policy": POLITIQUE | {"params": {}}}, id="x", created_at_ms=DEBUT
        )
    manuel = ConfigSession.depuis_payload(
        {**PAYLOAD, "account_mode": "manual"}, id="x", created_at_ms=DEBUT
    )
    assert manuel.signal_policy is None  # une politique sur un compte manuel est ignoree
