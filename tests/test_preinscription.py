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
    # U+2019 -> U+0027 : la version d'origine remplacait l'apostrophe ASCII par
    # elle-meme (un no-op), donc un document ecrit avec l'apostrophe typographique
    # aurait echappe au garde.
    assert "le registre n'est pas touché" in texte.lower().replace("\u2019", "'")

def test_l_erratum_du_remplissage_uniforme_est_date_additif_et_ne_relache_rien():
    """Le premier run réel a montré 163 symboles-îlots n'ayant QUE 2024-08 : une
    marche partant d'une CONSTANTE 2024-08 ne remplit jamais leur segment récent,
    et le bassin de candidats ne serait pas uniforme sur la fenêtre. L'erratum est
    ADDITIF et DATÉ, écrit avant toute mesure ; le paragraphe d'origine reste en
    place (l'historique git fait foi de l'antériorité de la règle)."""
    texte = DECLARATION.read_text(encoding="utf-8")
    for phrase in [
        "## Erratum du 2026-09-07",
        "remplissage uniforme",
        "le magasin SP1 n'est ni spécial ni protégé",
        "à reculons depuis 2024-09",  # le paragraphe d'origine n'est PAS réécrit
        "il ne la relâche pas",
    ]:
        assert phrase in texte, f"phrase-clé absente de l'erratum : {phrase!r}"
