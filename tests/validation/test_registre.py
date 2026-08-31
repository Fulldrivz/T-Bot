import pytest

from tbot.validation.registre import ALPHA_TOTAL, Registre, hash_grille


def test_le_hash_de_grille_est_stable_et_discriminant():
    g1 = [{"horizon": "12h", "tp": 2.0, "sl": 1.0}]
    g2 = [{"horizon": "12h", "tp": 2.0, "sl": 1.5}]
    assert hash_grille(g1) == hash_grille(g1)
    assert hash_grille(g1) != hash_grille(g2)


def test_le_hash_ne_depend_pas_de_l_ordre_des_variantes():
    a = {"horizon": "12h", "tp": 2.0, "sl": 1.0}
    b = {"horizon": "4h", "tp": 3.0, "sl": 3.0}
    assert hash_grille([a, b]) == hash_grille([b, a])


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
