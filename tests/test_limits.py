from pathlib import Path

from tools.check_limits import verifier

RACINE = Path(__file__).resolve().parent.parent


def test_le_code_de_production_respecte_toutes_les_contraintes():
    violations = verifier(RACINE / "tbot")
    assert violations == [], "violations structurelles:\n" + "\n".join(violations)


def test_le_verificateur_detecte_un_except_pass(tmp_path):
    f = tmp_path / "mauvais.py"
    f.write_text("def f():\n    try:\n        pass\n    except Exception:\n        pass\n")
    violations = verifier(tmp_path)
    assert any("except: pass" in v for v in violations)


def test_le_verificateur_detecte_une_fonction_trop_longue(tmp_path):
    f = tmp_path / "long.py"
    corps = "\n".join(f"    x{i} = {i}" for i in range(70))
    f.write_text(f"def trop_long():\n{corps}\n")
    violations = verifier(tmp_path)
    assert any("fonction > 60 lignes" in v for v in violations)


def test_le_verificateur_detecte_un_fichier_trop_long(tmp_path):
    f = tmp_path / "gros.py"
    f.write_text("\n".join(f"x{i} = {i}" for i in range(420)))
    violations = verifier(tmp_path)
    assert any("fichier > 400 lignes" in v for v in violations)


def test_le_verificateur_detecte_une_substitution_de_valeur_absente(tmp_path):
    f = tmp_path / "sub.py"
    f.write_text("def f(d):\n    return d.get('x') or 0.0\n")
    violations = verifier(tmp_path)
    assert any("or 0.0" in v for v in violations)


def test_le_verificateur_detecte_un_handler_a_ellipsis(tmp_path):
    """`...` avale l'exception exactement comme `pass`."""
    f = tmp_path / "ellipsis.py"
    f.write_text("def f():\n    try:\n        pass\n    except Exception:\n        ...\n")
    violations = verifier(tmp_path)
    assert any("except: pass" in v for v in violations)


def test_le_verificateur_detecte_un_handler_a_chaine_inerte(tmp_path):
    f = tmp_path / "chaine.py"
    f.write_text(
        "def f():\n    try:\n        pass\n"
        "    except Exception:\n        'on ignore'\n        pass\n"
    )
    violations = verifier(tmp_path)
    assert any("except: pass" in v for v in violations)


def test_un_or_0_dans_un_commentaire_de_fin_de_ligne_n_est_pas_signale(tmp_path):
    f = tmp_path / "commentaire.py"
    f.write_text("def f(x):\n    return x  # le legacy ecrivait or 0 ici\n")
    assert verifier(tmp_path) == []


def test_un_or_0_apres_une_chaine_contenant_un_diese_est_signale(tmp_path):
    """Un split('#') naif tronquerait la ligne et raterait la substitution reelle."""
    f = tmp_path / "diese.py"
    f.write_text("def f():\n    s = 'a#b' or 0.0\n    return s\n")
    violations = verifier(tmp_path)
    assert any("or 0.0" in v for v in violations)
