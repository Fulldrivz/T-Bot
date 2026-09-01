import pytest

from tbot.validation.registre import ALPHA_TOTAL, Registre, hash_gel, hash_grille


def test_le_hash_de_grille_est_stable_et_discriminant():
    g1 = [{"horizon": "12h", "tp": 2.0, "sl": 1.0}]
    g2 = [{"horizon": "12h", "tp": 2.0, "sl": 1.5}]
    assert hash_grille(g1) == hash_grille(g1)
    assert hash_grille(g1) != hash_grille(g2)


def test_le_hash_ne_depend_pas_de_l_ordre_des_variantes():
    a = {"horizon": "12h", "tp": 2.0, "sl": 1.0}
    b = {"horizon": "4h", "tp": 3.0, "sl": 3.0}
    assert hash_grille([a, b]) == hash_grille([b, a])


DOCUMENT = {
    "variantes": [{"nom": "12h", "horizon_ms": 1, "tp_pct": 2.0, "sl_pct": 1.0}],
    "mesures": [{"nom": "12h", "sigma": 1.375, "n": 5000}],
    "hash_grille": "peu importe",
}


def test_le_hash_de_gel_couvre_les_mesures_que_hash_grille_ignore():
    """Les sigma et n decident du marquage sous-puissante : hors empreinte, ils
    seraient la seule entree du lanceur qu'on puisse truquer sans divergence."""
    truque = {**DOCUMENT, "mesures": [{"nom": "12h", "sigma": 1.375, "n": 50}]}
    assert hash_grille(DOCUMENT["variantes"]) == hash_grille(truque["variantes"])
    assert hash_gel(DOCUMENT) != hash_gel(truque)


def test_le_hash_de_gel_est_stable_et_ne_se_scelle_pas_lui_meme():
    """Inclure `hash_gel` dans sa propre charge le rendrait invérifiable."""
    assert hash_gel(DOCUMENT) == hash_gel(dict(DOCUMENT))
    assert hash_gel({**DOCUMENT, "hash_gel": "autre"}) == hash_gel(DOCUMENT)


def test_le_hash_de_gel_refuse_un_document_incomplet():
    """Un document sans mesures n'est pas un document gele : il n'a rien a sceller."""
    for cle in ("variantes", "mesures"):
        with pytest.raises(ValueError, match=cle):
            hash_gel({k: v for k, v in DOCUMENT.items() if k != cle})


def test_le_budget_alpha_se_divise_par_deux_a_chaque_campagne(tmp_path):
    r = Registre(tmp_path / "registre.jsonl")
    assert r.alpha_disponible() == pytest.approx(ALPHA_TOTAL / 2)
    r.enregistrer("h1", r.alpha_disponible(), "0/8", "abc123", "d1")
    assert r.alpha_disponible() == pytest.approx(ALPHA_TOTAL / 4)


def test_la_somme_des_alphas_reste_sous_le_total(tmp_path):
    r = Registre(tmp_path / "registre.jsonl")
    total = 0.0
    for i in range(10):
        a = r.alpha_disponible()
        total += a
        r.enregistrer(f"h{i}", a, "0/8", "sha", "d")
    assert total < ALPHA_TOTAL


def test_le_registre_est_append_only(tmp_path):
    chemin = tmp_path / "registre.jsonl"
    r = Registre(chemin)
    r.enregistrer("h1", 0.025, "0/8", "sha1", "d1")
    r.enregistrer("h2", 0.0125, "1/8", "sha2", "d2")
    assert len(Registre(chemin).campagnes()) == 2


def test_une_grille_non_conforme_est_refusee(tmp_path):
    """Le lanceur doit REFUSER de produire un verdict si la grille executee
    ne correspond pas a celle qui a ete gelee."""
    r = Registre(tmp_path / "registre.jsonl")
    r.enregistrer("hash_gele", 0.025, "en cours", "sha", "d")
    r.verifier_grille("hash_gele")
    with pytest.raises(ValueError, match="grille"):
        r.verifier_grille("hash_different")


def test_verifier_une_grille_sur_un_registre_vide_est_refuse(tmp_path):
    with pytest.raises(ValueError, match="aucune campagne"):
        Registre(tmp_path / "registre.jsonl").verifier_grille("h")
