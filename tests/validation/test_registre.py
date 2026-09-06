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


# --------------------------------------------------------------------------
# SP9 — le champ `note` : le registre porte ce que le code declare.
# --------------------------------------------------------------------------


NOTE_DU_RE_GEL = (
    "Amendement pre-enregistre (SP9 §2) : la barre de frequence des passes "
    "(« mediane >= 30 trades/fold ») est remplacee par sa raison d'etre, la puissance "
    "— EMD(sigma du couple, n, alpha) <= edge. Premiere retouche d'un critere gele du "
    "projet, decidee APRES avoir vu des donnees qui echouaient a l'ancienne barre. La "
    "campagne garde TOUTES ses barres intactes."
)
"""Le paragraphe que le re-gel v2 consignera. Long, avec guillemets et accents :
un champ qui ne le porterait pas entier ne porterait pas la declaration."""


def test_la_note_ecrite_se_relit_VERBATIM(tmp_path):
    """Le §2 de SP9 exige le paragraphe « dans le code ET dans le registre au
    moment du re-gel ». Le registre etant append-only, un champ qui tronquerait,
    normaliserait ou re-encoderait le texte rendrait la declaration inexacte pour
    toujours : aucune longueur maximale, aucune retouche."""
    chemin = tmp_path / "registre.jsonl"
    Registre(chemin).enregistrer("h1", 0.0125, "gel", "sha", "d", note=NOTE_DU_RE_GEL)
    ligne = Registre(chemin).campagnes()[-1]
    assert ligne["note"] == NOTE_DU_RE_GEL
    assert len(ligne["note"]) > 300, "la note complete, pas un resume"


def test_sans_note_la_ligne_N_A_PAS_la_cle(tmp_path):
    """Omise, jamais `null` : les lignes deja consignees n'ont pas la cle, et un
    lecteur qui les relit ne doit voir aucun changement de schema."""
    chemin = tmp_path / "registre.jsonl"
    Registre(chemin).enregistrer("h1", 0.025, "gel", "sha", "d")
    ligne = Registre(chemin).campagnes()[-1]
    assert "note" not in ligne
    assert set(ligne) == {"campagne", "hash_grille", "alpha_consomme", "verdict",
                          "sha_git", "hash_donnees", "debut_ms", "fin_ms"}


def test_une_note_blanche_est_refusee(tmp_path):
    """Une chaine vide annoncerait une declaration la ou il n'y en a aucune."""
    r = Registre(tmp_path / "registre.jsonl")
    for blanche in ("", "   ", "\n\t"):
        with pytest.raises(ValueError, match="note blanche"):
            r.enregistrer("h1", 0.025, "gel", "sha", "d", note=blanche)
    assert r.campagnes() == [], "une ligne refusee ne doit pas avoir ete ecrite"


LIGNE_V1 = (
    '{"alpha_consomme": 0.025, "campagne": 0, "debut_ms": null, "fin_ms": null, '
    '"hash_donnees": "3fa7d23c6de1b060", "hash_grille": "c184ee9ac8ac792e", '
    '"sha_git": "7a1b390aaf366ec5cfc6b370068e35c1bb7ee539", "verdict": "gel"}'
)
"""La ligne REELLE du gel v1, recopiee du registre du depot. Le champ `note`
n'existait pas quand elle a ete ecrite, et elle ne sera jamais reecrite."""


def test_les_lignes_DEJA_consignees_se_relisent_inchangees(tmp_path):
    """Retro-compatibilite, mesuree sur la vraie ligne : le registre du depot porte
    la declaration du gel v1, ecrite avant que le champ existe. Un schema qui
    exigerait la cle rendrait le journal du projet illisible par son propre code."""
    chemin = tmp_path / "registre.jsonl"
    chemin.write_text(LIGNE_V1 + "\n")
    registre = Registre(chemin)
    lignes = registre.campagnes()
    assert len(lignes) == 1 and "note" not in lignes[0]
    assert lignes[0]["hash_grille"] == "c184ee9ac8ac792e"
    # Et le budget comme la garde de grille ignorent la note, presente ou non.
    assert registre.alpha_disponible() == pytest.approx(ALPHA_TOTAL / 4)
    registre.verifier_grille("c184ee9ac8ac792e")


def test_la_note_ne_change_ni_le_budget_ni_la_garde_de_grille(tmp_path):
    """Une note est du TEXTE : elle ne consomme pas d'alpha, ne renomme pas une
    grille, et deux lignes identiques a la note pres tiennent le meme budget."""
    avec, sans = Registre(tmp_path / "a.jsonl"), Registre(tmp_path / "s.jsonl")
    avec.enregistrer("h1", 0.025, "gel", "sha", "d", note=NOTE_DU_RE_GEL)
    sans.enregistrer("h1", 0.025, "gel", "sha", "d")
    assert avec.alpha_disponible() == sans.alpha_disponible() == pytest.approx(ALPHA_TOTAL / 4)
    avec.verifier_grille("h1")
    sans.verifier_grille("h1")
    with pytest.raises(ValueError, match="grille"):
        avec.verifier_grille("autre")
