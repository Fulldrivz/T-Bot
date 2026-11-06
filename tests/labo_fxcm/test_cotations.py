from dataclasses import FrozenInstanceError, replace

import numpy as np
import pytest

from tbot.labo_fxcm.cotations import (
    MINUTE_MS,
    OHLC,
    BougieMinuteBidAsk,
    Cotation,
    disponible_a,
    valider_sequence,
)

ORIGINE = 1_700_000_040_000


def cotation(**changements):
    valeurs = {
        "instrument": "INDICE_SYNTHETIQUE",
        "source": "fixture_synthetique",
        "event_time_ms": ORIGINE,
        "available_at_ms": ORIGINE + 10,
        "bid": 100.0,
        "ask": 101.0,
    }
    return Cotation(**(valeurs | changements))


def bougie(**changements):
    valeurs = {
        "instrument": "INDICE_SYNTHETIQUE",
        "source": "fixture_synthetique",
        "open_time_ms": ORIGINE,
        "available_at_ms": ORIGINE + MINUTE_MS,
        "bid": OHLC(100.0, 103.0, 99.0, 102.0),
        "ask": OHLC(101.0, 104.0, 100.0, 103.0),
    }
    return BougieMinuteBidAsk(**(valeurs | changements))


@pytest.mark.parametrize("prix", [0, -1, float("nan"), float("inf"), -float("inf"),
                                  True, "100", None, 10**1000])
@pytest.mark.parametrize("cote", ["bid", "ask"])
def test_prix_cotation_invalides(prix, cote):
    with pytest.raises(ValueError, match="prix"):
        cotation(**{cote: prix})


@pytest.mark.parametrize("champ", ["open", "high", "low", "close"])
def test_ohlc_refuse_prix_non_fini(champ):
    valeurs = dict.fromkeys(("open", "high", "low", "close"), 100.0)
    valeurs[champ] = float("nan")
    with pytest.raises(ValueError, match="prix"):
        OHLC(**valeurs)


@pytest.mark.parametrize("prix", [(102, 101, 99, 100), (98, 101, 99, 100),
                                  (100, 101, 99, 102), (100, 101, 99, 98),
                                  (100, 99, 101, 100)])
def test_ohlc_incoherent(prix):
    with pytest.raises(ValueError, match="OHLC"):
        OHLC(*prix)


def test_ohlc_plat_et_spread_nul_acceptes():
    prix = OHLC(100, 100, 100, 100)
    assert bougie(bid=prix, ask=prix).bid == prix
    assert cotation(ask=100).bid == 100


@pytest.mark.parametrize("fabrique", [cotation, bougie])
@pytest.mark.parametrize("champ", ["instrument", "source"])
@pytest.mark.parametrize("valeur", ["", " ", " EUR/USD", "EUR/USD ", None])
def test_identite_explicitement_valide(fabrique, champ, valeur):
    with pytest.raises(ValueError, match=champ):
        fabrique(**{champ: valeur})


@pytest.mark.parametrize("valeur", [-1, True, 1.5, "1700000040000", None])
@pytest.mark.parametrize("champ", ["event_time_ms", "available_at_ms"])
def test_horodatages_cotation_invalides(valeur, champ):
    with pytest.raises(ValueError, match="horodatage"):
        cotation(**{champ: valeur})


@pytest.mark.parametrize("champ", ["open_time_ms", "available_at_ms"])
@pytest.mark.parametrize("valeur", [-1, True, 1.5, None])
def test_horodatages_bougie_invalides(champ, valeur):
    with pytest.raises(ValueError, match="horodatage"):
        bougie(**{champ: valeur})


def test_disponibilite_cotation_pas_avant_evenement():
    with pytest.raises(ValueError, match="disponibilite"):
        cotation(available_at_ms=ORIGINE - 1)


def test_bid_ne_peut_depasser_ask():
    with pytest.raises(ValueError, match="spread"):
        cotation(bid=102)


@pytest.mark.parametrize("ask", [OHLC(99, 104, 98, 103), OHLC(101, 104, 99, 101)])
def test_bougie_refuse_spread_croise_aux_bords(ask):
    with pytest.raises(ValueError, match="spread"):
        bougie(ask=ask)


@pytest.mark.parametrize("cote", ["bid", "ask"])
def test_ohlc_absent_ne_devient_pas_un_prix(cote):
    with pytest.raises(ValueError, match="OHLC"):
        bougie(**{cote: None})


def test_bougie_non_alignee_refusee():
    with pytest.raises(ValueError, match="alignee"):
        bougie(open_time_ms=ORIGINE + 1)


def test_bougie_disponible_seulement_complete():
    with pytest.raises(ValueError, match="incomplete"):
        bougie(available_at_ms=ORIGINE + MINUTE_MS - 1)


@pytest.mark.parametrize("fabrique", [cotation, bougie])
def test_publication_tardive_respectee(fabrique):
    mesure = fabrique(available_at_ms=ORIGINE + 2 * MINUTE_MS)
    assert not disponible_a(mesure, ORIGINE + 2 * MINUTE_MS - 1)
    assert disponible_a(mesure, ORIGINE + 2 * MINUTE_MS)


def test_cloture_juste_a_la_frontiere():
    assert not disponible_a(bougie(), ORIGINE + MINUTE_MS - 1)
    assert disponible_a(bougie(), ORIGINE + MINUTE_MS)


def test_decision_invalide_refusee():
    with pytest.raises(ValueError, match="horodatage"):
        disponible_a(cotation(), True)
    with pytest.raises(ValueError, match="mesure"):
        disponible_a(None, ORIGINE)


@pytest.mark.parametrize("fabrique", [cotation, bougie])
def test_mesures_immuables(fabrique):
    mesure = fabrique()
    with pytest.raises(FrozenInstanceError):
        mesure.source = "modifiee"


def test_trous_conserves_et_publications_desordonnees_permises():
    debut = bougie(available_at_ms=ORIGINE + 10 * MINUTE_MS)
    suite = bougie(open_time_ms=ORIGINE + 4 * MINUTE_MS,
                   available_at_ms=ORIGINE + 5 * MINUTE_MS)
    mesures = [debut, suite]
    avant = tuple(mesures)
    valider_sequence(mesures)
    assert tuple(mesures) == avant and len(mesures) == 2
    assert not disponible_a(debut, suite.available_at_ms)
    assert disponible_a(suite, suite.available_at_ms)


def test_sequence_cotations_valide():
    mesures = [cotation(), cotation(event_time_ms=ORIGINE + 1)]
    valider_sequence(mesures)


@pytest.mark.parametrize("mesures", [[], [None], [cotation(), bougie()],
                                     [bougie(), cotation()]])
def test_sequence_absente_ou_types_mixtes_refuses(mesures):
    with pytest.raises(ValueError):
        valider_sequence(mesures)


@pytest.mark.parametrize("fabrique", [cotation, bougie])
@pytest.mark.parametrize("champ", ["instrument", "source"])
def test_sequence_heterogene_refusee(fabrique, champ):
    premiere = fabrique()
    with pytest.raises(ValueError, match="heterogene"):
        valider_sequence([premiere, replace(premiere, **{champ: "autre"})])


@pytest.mark.parametrize("fabrique", [cotation, bougie])
def test_doublon_refuse_sans_remplacement(fabrique):
    mesure = fabrique()
    with pytest.raises(ValueError, match="doublon"):
        valider_sequence([mesure, mesure])


def test_desordre_refuse_sans_tri():
    premiere = cotation(event_time_ms=ORIGINE - 1)
    mesures = [cotation(), premiere]
    avant = tuple(mesures)
    with pytest.raises(ValueError, match="desordre"):
        valider_sequence(mesures)
    assert tuple(mesures) == avant


def test_arithmetique_duree_sans_debordement_int64():
    ouverture = np.int64(np.iinfo(np.int64).max // MINUTE_MS * MINUTE_MS)
    with pytest.raises(ValueError, match="incomplete"):
        bougie(open_time_ms=ouverture, available_at_ms=ouverture)


def test_chronologie_grands_entiers_sans_arrondi():
    with pytest.raises(ValueError, match="disponibilite"):
        cotation(event_time_ms=2**63 + 1, available_at_ms=np.uint64(2**63))


def test_decision_grands_entiers_sans_arrondi():
    mesure = cotation(event_time_ms=2**63, available_at_ms=np.uint64(2**63 + 1))
    assert not disponible_a(mesure, 2**63)
    assert disponible_a(mesure, 2**63 + 1)


def test_sequence_grands_entiers_sans_arrondi():
    premiere = cotation(event_time_ms=np.uint64(2**63), available_at_ms=2**63 + 2)
    suivante = cotation(event_time_ms=2**63 + 1, available_at_ms=2**63 + 2)
    valider_sequence([premiere, suivante])
