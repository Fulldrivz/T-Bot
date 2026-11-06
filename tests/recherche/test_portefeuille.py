from dataclasses import replace

import numpy as np
import pytest

from tbot.recherche.execution import Sortie
from tbot.recherche.portefeuille import simuler
from tbot.recherche.resistance import (
    DEBUT_MS,
    HEURE,
    MINUTE,
    VARIANTES,
    Observation,
    barrieres,
    motif_refus,
)
from tbot.recherche.sources_resistance import Echantillon


def observation(pair="X", resistance=1.0):
    return Observation(
        pair, DEBUT_MS + 720 * HEURE, 100.0, resistance, 100_000.0, 60, True, 2.0, 50.0, True, 0.5
    )


def echantillon(observations, annuler=(), non_resolue=False):
    entree = observations[0].decision_ms + MINUTE
    axe = np.array([entree, entree + MINUTE, entree + 26 * HEURE])
    sorties, marques = {}, {}
    for o in observations:
        prix = None if o.pair in annuler else 100.0
        issue = Sortie(entree, prix, entree + 25 * HEURE, None if non_resolue else 105.0, "test")
        for mode in ("fixe", "atr"):
            sorties[o.pair, o.decision_ms, mode] = issue
        marques[o.pair] = (np.full(3, 100.0), np.zeros(3))
    return Echantillon(observations, sorties, axe, marques, [])


def test_filtres_separes_et_fibonacci_compare_a_un_temoin():
    o = observation()
    assert motif_refus(o, VARIANTES[4]) is None
    assert motif_refus(o, VARIANTES[5]) == "retracement"
    assert motif_refus(replace(o, rsi=70.0), VARIANTES[2]) == "rsi"
    assert motif_refus(replace(o, rsi=float("nan")), VARIANTES[1]) is None
    assert motif_refus(replace(o, minutes_vivantes=56), VARIANTES[0]) == "liquidite"
    assert barrieres(o, VARIANTES[1]).sl_pct == 4


def test_pas_de_remplacement_par_un_candidat_dont_on_connait_le_fill():
    obs = [observation(pair=str(i), resistance=10 - i) for i in range(4)]
    e = echantillon(obs, annuler=("0", "1", "2"))
    r = simuler(e, VARIANTES[0])
    assert not r["trades"] and r["capital_final"] == 500.0
    assert r["refus"]["entree_indisponible"] == 3 and r["refus"]["capacite"] == 1


def test_capacite_comptabilite_et_couts():
    e = echantillon([observation(str(i)) for i in range(5)])
    r = simuler(e, VARIANTES[0])
    assert len(r["trades"]) == r["max_positions"] == 3
    assert r["capital_final"] == pytest.approx(500 + sum(t["pnl"] for t in r["trades"]))
    assert simuler(e, VARIANTES[0], spread_bps=32)["capital_final"] < r["capital_final"]


def test_sortie_non_resolue_invalide_sans_fausse_execution_zero():
    r = simuler(echantillon([observation()], non_resolue=True), VARIANTES[0])
    assert not r["valide_execution"] and len(r["non_resolues"]) == 1
    assert not r["trades"] and r["capital_final"] < 500


def test_modifier_les_gains_futurs_ne_change_pas_l_allocation_passee():
    e = echantillon([observation("A"), observation("B")])
    avant = simuler(e, VARIANTES[0])
    e.sorties = {k: replace(v, sortie_px=20.0) for k, v in e.sorties.items()}
    apres = simuler(e, VARIANTES[0])
    assert avant["courbe"][:2] == apres["courbe"][:2]
    assert [t["qty"] for t in avant["trades"]] == [t["qty"] for t in apres["trades"]]


def test_atr_absent_ne_devient_pas_un_stop_par_defaut():
    with pytest.raises(ValueError, match="ATR"):
        barrieres(replace(observation(), atr_pct=float("nan")), VARIANTES[1])
