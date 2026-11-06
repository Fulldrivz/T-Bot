import json

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("sklearn", reason="dependance optionnelle : requirements-recherche.txt")

from tbot.recherche.mesures_bougies import (  # noqa: E402
    calibration,
    confiances,
    mesurer,
    observations,
    scores,
)
from tbot.recherche.rapport_bougies import rendre  # noqa: E402


def lignes():
    return pd.DataFrame(
        {
            "cible": [1.0, 0.0, 1.0, 0.0],
            "prob_hausse": 0.9,
            "prob_prior": 0.5,
            "rendement_brut_pct": [1.0, -1.0, 1.0, -1.0],
            "rendement_net_long_pct": [0.78, -1.22, 0.78, -1.22],
            "statut": "mesurable",
        },
        index=pd.date_range("2021-01-01", periods=4, freq="D", tz="UTC"),
    )


def test_probabilite_trop_confiante_penalisee_face_au_prior():
    s = scores(lignes())
    assert s["exactitude_pct"] == s["exactitude_prior_pct"] == 50
    assert s["brier"] == pytest.approx(0.41) and s["brier_prior"] == 0.25
    assert s["gain_brier_pct"] == pytest.approx(-64.0)


def test_calibration_compare_annonce_et_observation():
    bins = calibration(lignes())
    assert bins[-1]["n_mesurables"] == 4
    assert bins[-1]["prob_moyenne_pct"] == 90 and bins[-1]["hausse_pct"] == 50
    assert bins[0]["n_mesurables"] == 0 and bins[0]["hausse_pct"] is None


def test_non_mesurable_reste_dans_les_comptages_de_previsions():
    r = lignes()
    r.loc[r.index[0], "cible"] = np.nan
    r.loc[r.index[0], "statut"] = "sortie_absente"
    s = observations(r)
    assert s["n_previsions"] == 4 and s["n_mesurables"] == 3
    assert s["statuts"]["sortie_absente"] == 1


def test_confiance_absente_ne_se_transforme_pas_en_signal():
    r = lignes()
    r["prob_hausse"] = 0.51
    c = confiances(r)
    assert c[0]["n_previsions"] == 0 and c[0]["net_long_moyen_pct"] is None
    assert c[-1]["couverture_pct"] == 100


def test_motifs_vides_et_resultats_json_sans_nan():
    r = lignes()
    r["modele"], r["horizon_h"] = "prior", 1
    r = r.drop(columns="prob_prior")
    motifs = pd.DataFrame({"jamais": False, "toujours": True}, index=r.index)
    d = mesurer(r, motifs)
    assert d["motifs"][0]["n_previsions"] == 0
    json.dumps(d, allow_nan=False)
    texte = rendre(d, {"n_features": 35, "n_minutes": 100, "n_heures": 4})
    assert "jamais" in texte and "AUCUNE PREVISION ACTUELLE" in texte
