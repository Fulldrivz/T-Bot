"""RSI-K40-001 : les regles pures de la strategie du proprietaire (RSI 30/70, stop suiveur, 5 lots,
renforcement si la premiere position gagne au moins 5 euros). Aucune dependance au flux."""

import math

import pytest

from tbot.core.types import Candle
from tbot.poste.rsi_suiveur import (
    ParametresRsiSuiveur,
    PositionSuivie,
    agreger,
    decision_bougie,
    gain_latent,
    ouvrir,
    rsi_wilder,
    suivre,
)

MINUTE = 60_000


def params(**ch):
    base = {"valeur_point_par_lot": 1.0}
    return ParametresRsiSuiveur(**(base | ch))


# --- RSI de Wilder -----------------------------------------------------------------------------

# Serie de l'exemple StockCharts (RSI 14). Valeurs de Wilder EXACTES, verifiees le 2026-10-08
# contre l'implementation independante tbot/recherche/indicateurs.rsi (ecart 1e-14).
# Premiere valeur a la main : gain moyen 3,34/14 = 0,238571, perte moyenne 1,40/14 = 0,1,
# RS 2,385714, RSI 70,4641. La table publiee affiche ~0,07 de plus : elle arrondit ses
# moyennes intermediaires.
CLOSES_REF = [
    44.34,
    44.09,
    44.15,
    43.61,
    44.33,
    44.83,
    45.10,
    45.42,
    45.84,
    46.08,
    45.89,
    46.03,
    45.61,
    46.28,
    46.28,
    46.00,
    46.03,
    46.41,
    46.22,
    45.64,
]
RSI_REF = [70.4641, 66.2496, 66.4809, 69.3469, 66.2947, 57.9150]


def test_rsi_de_wilder_reproduit_l_exemple_publie():
    r = rsi_wilder(CLOSES_REF, 14)
    assert r[:14] == [None] * 14
    assert r[14:] == pytest.approx(RSI_REF, abs=1e-4)


def test_rsi_conventions_serie_plate_et_monotone():
    assert rsi_wilder([100.0] * 16, 14)[-1] == 50.0
    assert rsi_wilder([100.0 + i for i in range(16)], 14)[-1] == 100.0
    assert rsi_wilder([100.0 - i for i in range(16)], 14)[-1] == 0.0


def test_rsi_refuse_une_valeur_non_finie_et_une_periode_invalide():
    with pytest.raises(ValueError):
        rsi_wilder([1.0, math.nan, 2.0], 1)
    with pytest.raises(ValueError):
        rsi_wilder([1.0, 2.0], 0)


# --- agregation des bougies 1 minute -----------------------------------------------------------


def minute(i, c, base=0):
    return Candle(base + i * MINUTE, c, c + 1, c - 1, c, 1.0)


def test_agregation_en_bougies_completes_seulement():
    bougies = [minute(i, 100.0 + i) for i in range(12)]  # 2 bougies de 5 min completes + 2 minutes
    b = agreger(bougies, 5)
    assert [x.open_time_ms for x in b] == [0, 5 * MINUTE]
    assert (b[0].open, b[0].close, b[0].high, b[0].low) == (100.0, 104.0, 105.0, 99.0)
    assert b[1].close == 109.0


def test_agregation_une_minute_manquante_rend_la_bougie_incomplete_donc_absente():
    bougies = [minute(i, 100.0) for i in range(10) if i != 7]
    assert [x.open_time_ms for x in agreger(bougies, 5)] == [0]


def test_agregation_refuse_le_desordre():
    with pytest.raises(ValueError, match="ordre"):
        agreger([minute(1, 10.0), minute(0, 10.0)], 5)


# --- stop suiveur ------------------------------------------------------------------------------


def test_stop_initial_puis_suivi_par_pas_de_8_jamais_redescendu():
    p = params(stop_initial_points=25, pas_suiveur_points=8)
    pos = ouvrir("p1", 8000.0, 0, p)
    assert pos.stop == 7975.0 and pos.lots == 5
    for bid, stop in [
        (8007, 7975),
        (8008, 7983),
        (8015, 7983),
        (8016, 7991),
        (8000, 7991),
        (8040, 8015),
    ]:
        pos = suivre(pos, float(bid), p)
        assert pos.stop == stop, bid
    assert pos.meilleur == 8040.0


def test_gain_latent_en_euros_selon_lots_et_valeur_du_point():
    pos = ouvrir("p1", 8000.0, 0, params(lots=5, valeur_point_par_lot=0.1))
    assert gain_latent(pos, 8010.0, params(lots=5, valeur_point_par_lot=0.1)) == pytest.approx(5.0)
    assert gain_latent(pos, 7990.0, params(lots=5, valeur_point_par_lot=0.1)) == pytest.approx(-5.0)


# --- decision sur une bougie close -------------------------------------------------------------


def test_entree_sur_le_passage_sous_30_seulement():
    p = params()
    assert decision_bougie([], 35.0, 29.0, 8000.0, p) == ("ouvrir", "rsi_achat")
    assert decision_bougie([], 29.0, 25.0, 8000.0, p) == (None, "pas_de_passage_sous_le_seuil")
    assert decision_bougie([], 35.0, 31.0, 8000.0, p) == (None, "pas_de_passage_sous_le_seuil")
    assert decision_bougie([], None, 25.0, 8000.0, p) == (None, "rsi_indisponible")


def test_sortie_de_toutes_les_positions_a_70():
    p = params()
    pos = [ouvrir("p1", 8000.0, 0, p)]
    assert decision_bougie(pos, 65.0, 70.0, 8050.0, p) == ("fermer_tout", "rsi_vente")
    assert decision_bougie([], 65.0, 75.0, 8050.0, p) == (None, "pas_de_passage_sous_le_seuil")


def test_renforcement_seulement_si_la_premiere_gagne_au_moins_5_euros():
    p = params(lots=5, valeur_point_par_lot=1.0, gain_min_ajout=5.0)  # 5 euros = 1 point
    pos = [ouvrir("p1", 8000.0, 0, p)]
    assert decision_bougie(pos, 35.0, 29.0, 8000.5, p) == (
        None,
        "premiere_position_pas_assez_gagnante",
    )
    assert decision_bougie(pos, 35.0, 29.0, 8001.0, p) == ("ouvrir", "rsi_achat_renforcement")


def test_jamais_plus_que_le_maximum_de_positions():
    p = params(max_positions=2)
    pos = [ouvrir("p1", 8000.0, 0, p), ouvrir("p2", 8001.0, 1, p)]
    assert decision_bougie(pos, 35.0, 29.0, 8100.0, p) == (None, "maximum_de_positions")


@pytest.mark.parametrize(
    "champ,valeur",
    [
        ("valeur_point_par_lot", 0.0),
        ("lots", 0),
        ("stop_initial_points", 0),
        ("pas_suiveur_points", -1),
        ("seuil_achat", 70),
        ("seuil_vente", 101),
        ("periode_rsi", 1),
        ("minutes_par_bougie", 0),
        ("max_positions", 0),
        ("gain_min_ajout", -1.0),
        ("valeur_point_par_lot", math.inf),
    ],
)
def test_parametres_invalides_refuses(champ, valeur):
    with pytest.raises(ValueError):
        params(**{champ: valeur})


def test_la_valeur_du_point_est_obligatoire():
    with pytest.raises(TypeError):
        ParametresRsiSuiveur()


def test_position_suivie_est_immuable():
    pos = ouvrir("p1", 8000.0, 0, params())
    assert isinstance(pos, PositionSuivie)
    with pytest.raises(AttributeError):
        pos.stop = 1.0


# --- revue de securite du 2026-10-08 : validations fail-closed, cible du controle, grille ------


@pytest.mark.parametrize("bid", [math.nan, math.inf, -1.0, 0.0])
def test_un_prix_invalide_ne_peut_jamais_autoriser_un_renforcement(bid):
    p = params()
    pos = [ouvrir("p1", 8000.0, 0, p)]
    with pytest.raises(ValueError, match="bid"):
        decision_bougie(pos, 35.0, 29.0, bid, p)
    with pytest.raises(ValueError, match="bid"):
        gain_latent(pos[0], bid, p)


@pytest.mark.parametrize(
    "rsi_prec,rsi",
    [
        (35.0, math.nan),
        (math.nan, 29.0),
        (35.0, -5.0),
        (35.0, 101.0),
        (-0.1, 29.0),
        (35.0, math.inf),
    ],
)
def test_un_rsi_non_fini_ou_hors_0_100_leve_au_lieu_de_decider(rsi_prec, rsi):
    p = params()
    with pytest.raises(ValueError, match="rsi"):
        decision_bougie([ouvrir("p1", 8000.0, 0, p)], rsi_prec, rsi, 8000.0, p)


def test_le_renforcement_juge_la_plus_ancienne_position_quel_que_soit_l_ordre_recu():
    p = params(max_positions=3, lots=5, valeur_point_par_lot=1.0, gain_min_ajout=5.0)
    ancienne = ouvrir("ancienne", 8000.0, 0, p)  # gagne 250 euros au bid 8050
    recente = ouvrir("recente", 8100.0, 60_000, p)  # perd 250 euros au bid 8050
    attendu = ("ouvrir", "rsi_achat_renforcement")
    assert decision_bougie([ancienne, recente], 35.0, 29.0, 8050.0, p) == attendu
    assert decision_bougie([recente, ancienne], 35.0, 29.0, 8050.0, p) == attendu
    perdante = ouvrir("perdante", 8100.0, 0, p)
    gagnante = ouvrir("gagnante", 8000.0, 60_000, p)
    refus = (None, "premiere_position_pas_assez_gagnante")
    assert decision_bougie([gagnante, perdante], 35.0, 29.0, 8050.0, p) == refus


def test_deux_positions_du_meme_instant_sont_departagees_sans_ambiguite():
    p = params(max_positions=3)
    a, b = ouvrir("a", 8000.0, 0, p), ouvrir("b", 8000.0, 0, p)
    assert decision_bougie([a, b], 35.0, 29.0, 8010.0, p) == decision_bougie(
        [b, a], 35.0, 29.0, 8010.0, p
    )


def test_agregation_refuse_un_horodatage_hors_de_la_grille_minute():
    hors_grille = [Candle(i * 10_000, 10.0, 11.0, 9.0, 10.0, 1.0) for i in range(5)]
    with pytest.raises(ValueError, match="grille"):
        agreger(hors_grille, 5)


@pytest.mark.parametrize(
    "changement",
    [
        {"id": ""},
        {"entree": math.nan},
        {"entree": -1.0},
        {"entree_ms": -1},
        {"lots": 0.0},
        {"meilleur": 7999.0},
        {"stop": 8050.0},
        {"stop": math.nan},
    ],
)
def test_une_position_incoherente_ne_se_construit_pas(changement):
    base = {
        "id": "p1",
        "entree": 8000.0,
        "entree_ms": 0,
        "lots": 5.0,
        "meilleur": 8010.0,
        "stop": 7975.0,
    }
    with pytest.raises(ValueError):
        PositionSuivie(**(base | changement))
