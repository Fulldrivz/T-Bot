import pytest

from tbot.poste.fills import FiltresSymbole
from tbot.poste.flux_synthetique import FluxSynthetique
from tbot.poste.horloge import HorlogeSimulee
from tbot.poste.pilote import Pilote
from tbot.poste.session import ConfigSession, MagasinSession

PAYLOAD = {
    "name": "m",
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
    "horizon_ms": 3_600_000,
    "seed": 11,
    "delai_ms": 2_000,
    "ttl_ms": 60_000,
    "cadence_cotations_ms": 5_000,
}
FILTRES = FiltresSymbole(0.001, 5.0)


def fabriquer(tmp_path, id_="s1", seed=11):
    h = HorlogeSimulee(1_000_000)
    config = ConfigSession.depuis_payload(
        PAYLOAD | {"seed": seed}, id=id_, created_at_ms=h.utc_ms()
    )
    magasin = MagasinSession(tmp_path, id_)
    magasin.ecrire_config(config)
    flux = FluxSynthetique("BTCUSDT", 100.0, seed=seed, horloge=h)
    return Pilote(config, magasin, h, flux, flux, FILTRES), h, magasin


@pytest.fixture
def poste(tmp_path):
    p, h, magasin = fabriquer(tmp_path)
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
    p.tick()  # cotation demandee MAINTENANT : requete partie avant t_i + delai -> pas de fill
    assert p.positions() == [] and p.ordres()[0]["status"] == "pending"
    avancer(p, h, 1)  # +5 s : requete partie apres t_i + 2 s -> fill
    assert len(p.positions()) == 1 and p.ordres()[0]["status"] == "filled"
    pos = p.positions()[0]
    assert pos["qty"] * pos["entry_px"] <= 200.0 * 1.0006 and pos["origin"] == "manual"
    assert pos["stop_px"] < pos["entry_px"] < pos["take_profit_px"]
    compte = p.compte()
    assert compte["equity"] is not None and compte["cash"] < 1000.0
    p.fermer("r2", pos["decision_id"])
    avancer(p, h, 1)
    assert p.positions() == []
    compte = p.compte()
    assert compte["equity"] == pytest.approx(compte["cash"])
    assert compte["realized_pnl"] == pytest.approx(compte["cash"] - 1000.0)
    assert [o["kind"] for o in p.ordres()] == ["entry", "exit"]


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
    with pytest.raises(ValueError):
        p.ordre_achat("r4", 100.0, 0.0, 0.04)


def test_suspension_annule_les_entrees_pendantes_mais_garde_les_sorties(poste):
    p, h, _ = poste
    p.demarrer()
    p.ordre_achat("r1", 100.0, 0.02, 0.04)
    avancer(p, h, 1)
    assert len(p.positions()) == 1
    p.ordre_achat("r2", 100.0, 0.02, 0.04)
    p.suspendre()
    assert p.etat.lifecycle == "paused"
    assert [o["status"] for o in p.ordres() if o["request_id"] == "r2"] == ["cancelled"]
    p.fermer("r3", p.positions()[0]["decision_id"])
    avancer(p, h, 1)
    assert p.positions() == []
    p.drainer()
    assert p.etat.lifecycle == "ended"


def test_drainage_demande_la_sortie_de_chaque_position(poste):
    p, h, _ = poste
    p.demarrer()
    p.ordre_achat("r1", 100.0, 0.02, 0.04)
    avancer(p, h, 1)
    p.drainer()
    assert p.etat.lifecycle == "draining" and p.positions()[0]["status"] == "exit_requested"
    avancer(p, h, 1)
    assert p.positions() == [] and p.etat.lifecycle == "ended"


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

    p = Pilote(config, magasin, h, SansCotation(), SansCotation(), FILTRES)
    p.demarrer()
    p.ordre_achat("r1", 100.0, 0.02, 0.04)
    avancer(p, h, 13)  # 65 s > ttl 60 s
    assert p.ordres()[0]["status"] == "expired" and p.etat.feed_health == "disconnected"
    assert p.compte()["valuation_status"] == "unavailable" or p.compte()["equity"] is not None
    assert any(i["type"] == "flux" for i in p.incidents())
    p.close()


def test_reprise_reconstruit_positions_et_barrieres_depuis_le_journal(poste):
    p, h, magasin = poste
    p.demarrer()
    p.ordre_achat("r1", 100.0, 0.03, 0.05)
    avancer(p, h, 1)
    avant = p.positions()[0]
    p.close()
    flux = FluxSynthetique("BTCUSDT", 100.0, seed=11, horloge=h)
    p2 = Pilote(magasin.lire_config(), magasin, h, flux, flux, FILTRES)
    apres = p2.positions()[0]
    assert apres["decision_id"] == avant["decision_id"]
    assert apres["stop_px"] == pytest.approx(avant["stop_px"])
    assert apres["take_profit_px"] == pytest.approx(avant["take_profit_px"])
    assert p2.etat.lifecycle == "ready"
    p2.close()


def test_stop_declenche_sur_le_bid_puis_rempli_a_la_cotation_suivante(tmp_path):
    h = HorlogeSimulee(1_000_000)
    config = ConfigSession.depuis_payload(PAYLOAD, id="s3", created_at_ms=h.utc_ms())
    magasin = MagasinSession(tmp_path, "s3")
    magasin.ecrire_config(config)

    class FluxPilote:
        """Cotations imposees : d'abord 100, puis une chute sous le stop."""

        def __init__(self):
            self.bids = [100.0, 97.0, 96.5, 96.5]

        def cotation(self, t_requete_ms=None):
            from tbot.poste.cotation import CotationSpot

            bid = self.bids.pop(0) if len(self.bids) > 1 else self.bids[0]
            return CotationSpot(
                "BTCUSDT",
                bid,
                5.0,
                bid + 0.1,
                5.0,
                h.utc_ms(),
                h.utc_ms(),
                h.mono_ns(),
                "synthetic",
            )

        def bougies_closes(self, jusqua_ms):
            return []

    p = Pilote(config, magasin, h, FluxPilote(), FluxPilote(), FILTRES)
    p.demarrer()
    p.ordre_achat("r1", 100.0, 0.02, 0.04)
    avancer(p, h, 1)  # fill a 100.1
    assert len(p.positions()) == 1
    avancer(p, h, 1)  # bid 97 <= stop 98.1 -> sortie demandee
    assert p.positions()[0]["status"] == "exit_requested"
    avancer(p, h, 1)  # cotation suivante (96.5) -> fermee au bid glisse
    assert p.positions() == []
    sortie = [o for o in p.ordres() if o["kind"] == "exit"][0]
    assert sortie["reason"] == "stop_loss" and sortie["fill_px"] == pytest.approx(96.5 * 0.9995)
    p.close()


def test_drainer_depuis_ready_termine_une_session_sans_position(poste):
    p, h, _ = poste
    p.drainer()
    assert p.etat.lifecycle == "ended"


def test_budget_saisi_jamais_depasse_frais_compris(poste):
    """CX-006 : capital 1000 / notional 100 / fee 10 bps -> cash apres fill >= 900."""
    p, h, _ = poste
    p.demarrer()
    p.ordre_achat("r1", notionnel=100.0, stop_loss_pct=0.02, take_profit_pct=0.04)
    avancer(p, h, 1)
    pos = p.positions()[0]
    debit = pos["qty"] * pos["entry_px"] * (1 + p.config.fee_bps / 10_000)
    assert debit <= 100.0 + 1e-9
    assert p.compte()["cash"] >= 1000.0 - 100.0 - 1e-9


def test_latent_par_position_et_identite_comptable_avec_deux_positions(poste):
    """CX-007 : chaque position porte SON latent (frais d'entree compris), le total est
    celui du ledger, et equity - capital = realise + latent."""
    from tbot.core.ledger import pnl_net

    p, h, _ = poste
    p.demarrer()
    p.ordre_achat("r1", 100.0, 0.02, 0.04)
    avancer(p, h, 1)
    p.ordre_achat("r2", 50.0, 0.02, 0.04)
    avancer(p, h, 1)
    positions = p.positions()
    assert len(positions) == 2
    bid = p.derniere_cotation().bid
    latents = []
    for pos in positions:
        attendu = pnl_net(pos["entry_px"], bid, pos["qty"], p.config.fee_bps, 0.0)
        assert pos["unrealized_pnl"] == pytest.approx(attendu)
        latents.append(attendu)
    assert positions[0]["unrealized_pnl"] != pytest.approx(positions[1]["unrealized_pnl"])
    compte = p.compte()
    assert compte["unrealized_pnl"] == pytest.approx(sum(latents))
    assert compte["equity"] - 1000.0 == pytest.approx(
        compte["realized_pnl"] + compte["unrealized_pnl"]
    )


def test_des_tics_calmes_ne_changent_pas_la_revision(poste):
    """CX-008 : la revision ne bouge que sur mutation significative, pas sur une cotation."""
    p, h, _ = poste
    p.demarrer()
    revision = p.etat.revision
    avancer(p, h, 10)
    assert p.etat.revision == revision
    assert p.etat.last_quote_received_ms is not None
    p.ordre_achat("r1", 50.0, 0.02, 0.04)
    assert p.etat.revision == revision + 1
    avancer(p, h, 1)  # le fill est une mutation significative
    assert p.etat.revision == revision + 2


def test_request_id_de_sortie_conserve_apres_fill(poste):
    """CX-008 : la sortie manuelle garde son request_id une fois remplie."""
    p, h, _ = poste
    p.demarrer()
    p.ordre_achat("r1", 50.0, 0.02, 0.04)
    avancer(p, h, 1)
    p.fermer("r9", p.positions()[0]["decision_id"])
    avancer(p, h, 1)
    sorties = [o for o in p.ordres() if o["kind"] == "exit"]
    assert sorties[0]["status"] == "filled" and sorties[0]["request_id"] == "r9"


def test_l_ordre_rempli_porte_la_raison_du_plafond_de_taille(poste):
    """Transparence : 1000 de capital, max_position_pct 0.25 -> un budget de 600 est plafonne
    a 250 par la position ; l'ordre rempli le dit. Un budget sous tous les plafonds dit `budget`."""
    p, h, _ = poste
    p.demarrer()
    p.ordre_achat("r1", notionnel=600.0, stop_loss_pct=0.02, take_profit_pct=0.04)
    p.ordre_achat("r2", notionnel=20.0, stop_loss_pct=0.02, take_profit_pct=0.04)
    avancer(p, h, 1)
    raisons = {o["request_id"]: o["reason"] for o in p.ordres() if o["kind"] == "entry"}
    assert raisons["r1"] == "plafond_position" and raisons["r2"] == "budget"
