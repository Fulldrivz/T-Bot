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
