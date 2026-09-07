from pathlib import Path

DECLARATION = Path("docs/declarations/2026-09-06-preinscription-campagne-2.md")

def test_la_preinscription_existe_et_porte_ses_engagements():
    texte = DECLARATION.read_text(encoding="utf-8")
    for phrase in [
        "borne mécanique", "au plus récent disponible au moment du tir",
        "bb85fe3790ef720d", "creux_40", "fee 7,5",
        "zéro mesure", "UN SEUL tir", "0,003125",
        "(MIN_HEURES / MIN_JOURS)",  # la règle, pas une paraphrase
        "premier milliseconde UTC du mois SUIVANT",  # la formule de debut_ms
    ]:
        assert phrase in texte, f"phrase-clé absente de la pré-inscription : {phrase!r}"

def test_la_preinscription_n_engage_pas_le_registre():
    texte = DECLARATION.read_text(encoding="utf-8")
    assert "le registre n'est pas touché" in texte.lower().replace("'", "'")
