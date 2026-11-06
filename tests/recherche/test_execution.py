import numpy as np
import pandas as pd
import pytest

from tbot.engine.barrieres import Barrieres
from tbot.recherche.execution import rejouer
from tbot.recherche.resistance import DEBUT_MS, FIN_MS, HEURE, MINUTE
from tbot.recherche.sources_resistance import marques_passees


def minutes(n=1501):
    return pd.DataFrame(
        {
            "open_time_ms": DEBUT_MS + np.arange(n) * MINUTE,
            "open": 100.0,
            "high": 100.0,
            "low": 100.0,
            "close": 100.0,
            "volume": 1.0,
        }
    )


def test_entree_exacte_pas_de_prix_de_repli():
    m = minutes()
    m.loc[0, "volume"] = 0
    s = rejouer(m, DEBUT_MS, Barrieres(16, 8))
    assert s.entree_px is None and s.raison == "entree_indisponible"


def test_stop_prioritaire_et_timestamp_apres_cloture():
    m = minutes()
    m.loc[0, ["low", "high"]] = [70.0, 130.0]
    s = rejouer(m, DEBUT_MS, Barrieres(20, 10))
    assert s.sortie_px == 90 and s.raison == "stop_loss"
    assert s.sortie_ms == DEBUT_MS + MINUTE
    assert s.minutes_sans_cotation == 0


def test_gap_stop_au_prix_disponible():
    m = minutes()
    m.loc[1, ["open", "high", "low", "close"]] = [80.0, 81.0, 79.0, 80.0]
    assert rejouer(m, DEBUT_MS, Barrieres(20, 10)).sortie_px == 80.0


def test_horizon_ne_regarde_pas_le_high_low_de_sa_minute():
    m = minutes()
    m.loc[1440, ["high", "low"]] = [200.0, 1.0]
    s = rejouer(m, DEBUT_MS, Barrieres(16, 8))
    assert s.raison == "horizon" and s.sortie_px == 100.0


def test_sortie_retardee_premiere_minute_vivante():
    m = minutes()
    m.loc[1440:1449, "volume"] = 0
    m.loc[1450, "open"] = 99.0
    s = rejouer(m, DEBUT_MS, Barrieres(16, 8))
    assert s.sortie_px == 99 and s.retard_ms == 10 * MINUTE


def test_pas_de_cloture_retroactive_en_cas_de_disparition():
    m = minutes()
    m.loc[1400:, "volume"] = 0
    s = rejouer(m, DEBUT_MS, Barrieres(16, 8))
    assert s.sortie_px is None and s.raison == "sortie_non_resolue"
    assert s.sortie_ms == DEBUT_MS + 25 * HEURE


def test_prix_apres_sortie_sans_effet():
    m = minutes()
    m.loc[1, "low"] = 90.0
    premier = rejouer(m, DEBUT_MS, Barrieres(16, 8))
    m.loc[2:, "volume"] = 0
    assert rejouer(m, DEBUT_MS, Barrieres(16, 8)) == premier


def test_frontiere_future_refusee_avant_lecture_de_prix():
    with pytest.raises(ValueError, match="borne"):
        rejouer(minutes(), FIN_MS - HEURE, Barrieres(16, 8))


def test_minutes_avant_borne_exploratoire_refusees():
    m = minutes()
    m.loc[0, "open_time_ms"] = DEBUT_MS - MINUTE
    with pytest.raises(ValueError, match="perimetre"):
        rejouer(m, DEBUT_MS, Barrieres(16, 8))


@pytest.mark.parametrize("retard", [0, 10])
@pytest.mark.parametrize("open_px,sortie_px,raison", [
    (120.0, 116.0, "take_profit_gap_a_echeance"),
    (80.0, 80.0, "stop_gap_a_echeance"),
])
def test_gap_a_echeance_conservateur(retard, open_px, sortie_px, raison):
    m = minutes()
    if retard:
        m.loc[1440:1440 + retard - 1, "volume"] = 0
    m.loc[1440 + retard, ["open", "high", "low", "close"]] = open_px
    sortie = rejouer(m, DEBUT_MS, Barrieres(16, 8))
    assert sortie.sortie_px == pytest.approx(sortie_px)
    assert sortie.raison == raison
    assert sortie.sortie_ms == DEBUT_MS + 24 * HEURE + retard * MINUTE
    assert sortie.retard_ms == retard * MINUTE


def test_marques_uniquement_sur_minutes_deja_closes():
    m = minutes(3)
    m.loc[1:, "close"] = [120.0, 140.0]
    axe = np.array([DEBUT_MS, DEBUT_MS + MINUTE, DEBUT_MS + 2 * MINUTE])
    prix, age = marques_passees(m, axe)
    assert np.isnan(prix[0])
    assert list(prix[1:]) == [100.0, 120.0]
    assert list(age[1:]) == [0, 0]
