import pytest

from tbot.poste.cotation import CotationSpot
from tbot.poste.fills import (
    FiltresSymbole,
    Intention,
    ModeleFill,
    cotation_admissible,
    perimee,
    prix_entree,
    prix_sortie,
)

MODELE = ModeleFill(delai_ms=2_000, ttl_ms=60_000, glissement_bps=5.0, cadence_cotations_ms=5_000)


def cot(t_requete, t_recu, bid=100.0, ask=100.1, bid_qty=2.0, ask_qty=3.0):
    return CotationSpot(
        "BTCUSDT", bid, bid_qty, ask, ask_qty, t_requete, t_recu, t_recu * 10**6, "synthetic"
    )


def intention(t=10_000):
    return Intention("i1", "manual", "BTCUSDT", 4.0, 2.0, 86_400_000, t)


def test_cotation_demandee_apres_intention_plus_delai_est_admissible():
    assert cotation_admissible(10_000, cot(12_000, 12_050), MODELE, 12_100)


def test_requete_partie_avant_le_delai_meme_recue_apres_est_refusee():
    # Le contre-exemple CX-021 : reponse recue apres, requete partie avant.
    assert not cotation_admissible(10_000, cot(11_999, 12_050), MODELE, 12_100)


def test_cotation_trop_vieille_est_refusee():
    assert not cotation_admissible(10_000, cot(12_000, 12_050), MODELE, 12_050 + 2 * 5_000 + 1)
    assert cotation_admissible(10_000, cot(12_000, 12_050), MODELE, 12_050 + 2 * 5_000)


def test_prix_executables_portent_le_glissement_dans_le_sens_defavorable():
    c = cot(0, 0)
    assert prix_entree(c, MODELE) == pytest.approx(100.1 * (1 + 0.0005))
    assert prix_sortie(c, MODELE) == pytest.approx(100.0 * (1 - 0.0005))


def test_intention_perime_a_ttl_inclus():
    i = intention(10_000)
    assert not perimee(i, MODELE, 69_999)
    assert perimee(i, MODELE, 70_000)


def test_filtres_arrondissent_vers_le_bas_au_pas():
    f = FiltresSymbole(pas_qty=0.001, min_notional=5.0)
    assert f.arrondir(0.0019) == pytest.approx(0.001)
    assert f.arrondir(0.00099) == 0.0
    with pytest.raises(ValueError):
        FiltresSymbole(pas_qty=0.0, min_notional=5.0)


@pytest.mark.parametrize(
    "changement",
    [
        {"origine": "robot"},
        {"tp_pct": 0.0},
        {"sl_pct": -1.0},
        {"horizon_ms": 0},
        {"t_intention_ms": -1},
        {"id": ""},
    ],
)
def test_intention_invalide_refusee(changement):
    base = {
        "id": "i1",
        "origine": "manual",
        "pair": "BTCUSDT",
        "tp_pct": 4.0,
        "sl_pct": 2.0,
        "horizon_ms": 86_400_000,
        "t_intention_ms": 10_000,
    }
    with pytest.raises(ValueError):
        Intention(**(base | changement))


@pytest.mark.parametrize(
    "champ,valeur",
    [("delai_ms", -1), ("ttl_ms", 0), ("glissement_bps", -0.1), ("cadence_cotations_ms", 0)],
)
def test_modele_fill_invalide_refuse(champ, valeur):
    base = {
        "delai_ms": 2_000,
        "ttl_ms": 60_000,
        "glissement_bps": 5.0,
        "cadence_cotations_ms": 5_000,
    }
    with pytest.raises(ValueError):
        ModeleFill(**(base | {champ: valeur}))


from tbot.poste.fills import (  # noqa: E402
    DemandeSortie,
    Fill,
    Position,
    Refus,
    motif_sortie,
    tenter_fill_entree,
    tenter_fill_sortie,
)

FILTRES = FiltresSymbole(pas_qty=0.001, min_notional=5.0)


def test_entree_remplie_a_l_ask_glisse_sur_cotation_admissible():
    i = intention(10_000)
    r = tenter_fill_entree(i, cot(12_000, 12_050), MODELE, 12_100, qty=0.5, filtres=FILTRES)
    assert isinstance(r, Fill)
    assert r.prix == pytest.approx(100.1 * 1.0005) and r.qty == 0.5 and r.t_fill_ms == 12_100


def test_entree_attend_sans_cotation_admissible_puis_perime():
    i = intention(10_000)
    assert tenter_fill_entree(i, None, MODELE, 12_100, 0.5, FILTRES) is None
    assert tenter_fill_entree(i, cot(11_000, 11_050), MODELE, 12_100, 0.5, FILTRES) is None
    r = tenter_fill_entree(i, None, MODELE, 70_000, 0.5, FILTRES)
    assert isinstance(r, Refus) and r.motif == "perimee"


def test_entree_refusee_si_liquidite_du_meilleur_niveau_insuffisante():
    c = cot(12_000, 12_050, ask_qty=0.4)
    r = tenter_fill_entree(intention(10_000), c, MODELE, 12_100, 0.5, FILTRES)
    assert isinstance(r, Refus) and r.motif == "liquidite_meilleur_niveau"


def test_entree_refusee_sous_le_minimum_notionnel_ou_arrondie_a_zero():
    c = cot(12_000, 12_050)
    r = tenter_fill_entree(intention(10_000), c, MODELE, 12_100, 0.0004, FILTRES)
    assert isinstance(r, Refus) and r.motif == "taille_nulle"
    r = tenter_fill_entree(intention(10_000), c, MODELE, 12_100, 0.01, FILTRES)
    assert isinstance(r, Refus) and r.motif == "notionnel_minimum"


def position(**ch):
    base = {
        "decision_id": "d1",
        "pair": "BTCUSDT",
        "qty": 0.5,
        "entry_px": 100.0,
        "entree_ms": 10_000,
        "tp_px": 104.0,
        "sl_px": 98.0,
        "horizon_fin_ms": 10_000 + 86_400_000,
        "origine": "manual",
    }
    return Position(**(base | ch))


def test_motif_sortie_sur_le_bid_et_l_horizon():
    p = position()
    assert motif_sortie(p, cot(0, 0, bid=98.0, ask=98.1), 20_000) == "stop_loss"
    assert motif_sortie(p, cot(0, 0, bid=104.0, ask=104.1), 20_000) == "take_profit"
    assert motif_sortie(p, cot(0, 0, bid=100.0, ask=100.1), 20_000) is None
    assert motif_sortie(p, cot(0, 0, bid=100.0, ask=100.1), p.horizon_fin_ms) == "horizon"


def test_position_incoherente_refusee():
    with pytest.raises(ValueError, match="barrieres"):
        position(sl_px=101.0)
    with pytest.raises(ValueError, match="etrangere"):
        motif_sortie(position(pair="ETHUSDT"), cot(0, 0), 0)


def test_sortie_remplie_au_bid_glisse_meme_tres_sous_le_stop():
    d = DemandeSortie("d1", "stop_loss", 20_000)
    c = cot(22_000, 22_050, bid=90.0, ask=90.1)
    f = tenter_fill_sortie(d, position(), c, MODELE, 22_100)
    assert isinstance(f, Fill) and f.prix == pytest.approx(90.0 * 0.9995) and f.qty == 0.5


def test_sortie_attend_une_cotation_admissible_et_assez_liquide():
    d = DemandeSortie("d1", "take_profit", 20_000)
    assert tenter_fill_sortie(d, position(), cot(21_000, 21_050), MODELE, 22_100) is None
    c = cot(22_000, 22_050, bid_qty=0.1)
    assert tenter_fill_sortie(d, position(), c, MODELE, 22_100) is None
    assert tenter_fill_sortie(d, position(), None, MODELE, 22_100) is None
