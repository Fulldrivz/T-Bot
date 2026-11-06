import numpy as np
import pandas as pd
import pytest

from tbot.core.ledger import pnl_net
from tbot.recherche.cibles_bougies import fabriquer_cibles
from tbot.recherche.resistance import DEBUT_MS, FIN_MS, HEURE, MINUTE
from tbot.recherche.sources_bougies import verifier_cache


def minutes(n=180):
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


def decision(ts=DEBUT_MS):
    return pd.to_datetime([ts], unit="ms", utc=True)


def test_cible_a_la_minute_suivante_et_cout_du_moteur():
    m = minutes()
    m.loc[0, "open"] = 10.0
    m.loc[61, "open"] = 110.0
    c = fabriquer_cibles(m, decision(), 1).iloc[0]
    assert c.entree_ms == DEBUT_MS + MINUTE and c.entree_px == 100
    assert c.sortie_ms == DEBUT_MS + HEURE + MINUTE and c.sortie_px == 110
    assert c.cible == 1 and c.rendement_brut_pct == pytest.approx(10.0)
    assert c.rendement_net_long_pct == pytest.approx(pnl_net(100.0, 110.0, 1.0, 7.5, 7.0))


@pytest.mark.parametrize("manque,statut", [(1, "entree_absente"), (61, "sortie_absente")])
def test_volume_nul_ne_donne_pas_de_prix_de_repli(manque, statut):
    m = minutes()
    m.loc[manque, "volume"] = 0
    c = fabriquer_cibles(m, decision(), 1).iloc[0]
    assert c.statut == statut and np.isnan(c.cible)
    assert np.isnan(c.rendement_net_long_pct)


def test_minute_absente_n_est_pas_remplacee_par_la_suivante():
    m = minutes().drop(1)
    assert fabriquer_cibles(m, decision(), 1).iloc[0].statut == "entree_absente"


def test_egalite_est_non_hausse_et_perd_les_frais():
    c = fabriquer_cibles(minutes(), decision(), 1).iloc[0]
    assert c.cible == 0 and c.rendement_brut_pct == 0
    assert c.rendement_net_long_pct == pytest.approx(-0.22)


def test_high_low_et_close_futurs_n_interviennent_pas_dans_le_label():
    m = minutes()
    avant = fabriquer_cibles(m, decision(), 1)
    m.loc[61:, ["high", "low", "close"]] = [1000.0, 1.0, 900.0]
    pd.testing.assert_frame_equal(avant, fabriquer_cibles(m, decision(), 1))


def test_cible_au_dela_du_perimetre_reste_inconnue():
    c = fabriquer_cibles(minutes(), decision(FIN_MS - HEURE), 1).iloc[0]
    assert c.statut == "hors_perimetre" and np.isnan(c.cible)


def test_source_non_bornee_refusee():
    m = minutes()
    m.loc[len(m) - 1, "open_time_ms"] = FIN_MS
    with pytest.raises(ValueError, match="hors perimetre"):
        fabriquer_cibles(m, decision(), 1)


def test_cache_horaire_verifie_sur_les_minutes():
    m = minutes(120)
    index = pd.date_range("2020-07-01", periods=2, freq="h", tz="UTC")
    h = pd.DataFrame(
        {"open": 100.0, "high": 100.0, "low": 100.0, "close": 100.0, "volume": 60.0}, index=index
    )
    verifier_cache(h, m)
    h.loc[index[-1], "high"] = 101.0
    with pytest.raises(ValueError, match="divergents"):
        verifier_cache(h, m)
