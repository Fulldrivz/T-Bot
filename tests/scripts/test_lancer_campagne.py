"""Tests du lanceur : les gardes qui rendent les regles contraignantes.

Aucune campagne reelle ici. Les marches sont synthetiques et seedes, les
bougies sont JOURNALIERES (le lanceur ne suppose aucun pas de temps : il
agrege ce que le magasin porte), et les grilles sont factices, dans `tmp_path`.
La vraie `data/grille_gelee.json` n'existe pas encore — le gel est un geste
humain — et aucun test ne doit dependre de son existence.
"""

import json
import sqlite3
from pathlib import Path

import numpy as np
import pytest

from scripts import lancer_campagne, rapport_campagne, rapport_signaux
from scripts.excedents_campagne import (
    courbe_strategie,
    excedents_de_variante,
    excedents_du_fold,
    series_journalieres,
    univers_commun,
)
from scripts.lancer_campagne import (
    ALPHA_PLANCHER,
    BASELINES,
    CONDUITE_ECRITE,
    EDGE_BORNE_BASSE_PCT,
    SPREAD_BPS_DEFAUT,
    bases_de_la_campagne,
    charger_grille,
    code_de_sortie,
    consigner_verdict,
    declaration_ex_ante,
    empreinte_donnees,
    lancer,
    longueur_bloc_jours,
    mesures_de_grille,
    porte_complete,
    sha_git_courant,
    verifier_avant_run,
)
from scripts.parametriser_grille import geler, grille_a_balayer
from tbot.core.costs import FEE_BPS_DEFAUT, PLANCHER_COUT_PCT, round_trip_cost
from tbot.core.types import Candle
from tbot.data.klines import KlineStore
from tbot.engine.barrieres import Barrieres
from tbot.engine.replay import Intent
from tbot.validation import baselines as baselines_module
from tbot.validation import campagne as campagne_mod
from tbot.validation.baselines import Courbe
from tbot.validation.bootstrap import PuissanceInsuffisante
from tbot.validation.folds import JOUR_MS, Fold
from tbot.validation.registre import Registre, hash_gel, hash_grille

BARRIERES = Barrieres(2.0, 1.0)
TRAIN_J, EMBARGO_J, TEST_J = 130, 2, 60
"""130 jours de train : `_volatilite_horaire_pct` echantillonne une bougie sur
60 et en exige trois, sinon la paire n'est pas classable et l'univers du fold
est vide."""


def bougies_journalieres(n: int, graine: int, prix_initial: float = 100.0) -> list[Candle]:
    """Marche geometrique seede, une bougie par jour, prix strictement positifs."""
    rng = np.random.default_rng(graine)
    cloture = prix_initial * np.exp(np.cumsum(rng.normal(0.0, 0.012, n)))
    ouverture = np.concatenate(([prix_initial], cloture[:-1]))
    haut = np.maximum(ouverture, cloture) * 1.008
    bas = np.minimum(ouverture, cloture) * 0.992
    return [
        Candle(i * JOUR_MS, float(ouverture[i]), float(haut[i]),
               float(bas[i]), float(cloture[i]), 1000.0 + graine)
        for i in range(n)
    ]


def preparer_marche(racine: Path, paires: int, n_jours: int) -> Path:
    """BTC/USDT toujours presente : c'est le seuil economique de la porte."""
    magasin = Path(racine) / "klines"
    store = KlineStore(magasin)
    store.ecrire("BTC/USDT", bougies_journalieres(n_jours, 1))
    for k in range(paires - 1):
        store.ecrire(f"P{k:02d}/USDT", bougies_journalieres(n_jours, k + 2))
    return magasin


def folds_de_test(n: int = 2) -> list[Fold]:
    folds = []
    for k in range(n):
        train_debut = k * 20 * JOUR_MS
        train_fin = train_debut + TRAIN_J * JOUR_MS
        test_debut = train_fin + EMBARGO_J * JOUR_MS
        folds.append(Fold(k, train_debut, train_fin, test_debut, test_debut + TEST_J * JOUR_MS))
    return folds


PROVENANCE = {
    "paires": ["BTC/USDT"], "jours_reserve": 180,
    "fenetre_mesure_debut_ms": 0, "fenetre_mesure_fin_ms": 0,
    "frontiere_reserve_ms": 0, "hash_donnees": "d0", "sha_git": "sha0",
}
"""Gel arrete a l'origine : il n'a vu aucune tranche de reserve, quelle que soit
la fenetre du lanceur. Les tests qui veulent mordre la frontiere la deplacent."""

FIN_MS = 400 * JOUR_MS
"""Borne declaree de la fenetre du lanceur, au-dela de tous les folds de test."""


def grille_factice(n: int = 2, sigma: float = 1.375, n_trades: int = 5000,
                   provenance: dict | None = None) -> dict:
    """Un document gele complet : variantes, mesures scellees, provenance, empreintes."""
    variantes = [
        {"nom": f"12h-tp{2 + i}-2c1", "horizon_ms": 12 * 3600_000,
         "tp_pct": 2.0 + i, "sl_pct": 1.0 + i / 2.0}
        for i in range(n)
    ]
    contenu = {
        "variantes": variantes, "hash_grille": hash_grille(variantes),
        "mesures": [{"nom": v["nom"], "sigma": sigma, "n": n_trades} for v in variantes],
        "provenance": provenance or PROVENANCE,
    }
    contenu["hash_gel"] = hash_gel(contenu)
    return contenu


def mesures_factices(grille: dict) -> list[dict]:
    return [{"nom": v["nom"], "sigma": 1.375, "n": 5000} for v in grille["variantes"]]


def gel_reel(tmp_path, combien: int = 4) -> Path:
    """Un document gele ecrit par `geler()` LUI-MEME, jamais assemble a la main :
    c'est la seule facon de tester la chaine que l'operateur empruntera."""
    tableau = tmp_path / "candidate.md"
    tableau.write_text("mesure")
    mesures = tmp_path / "mesures.json"
    mesures.write_text(json.dumps({
        "agregats": {c.nom: {"sigma_pct": 1.375, "n_trades": 5000} for c in grille_a_balayer()},
        "provenance": PROVENANCE,
    }))
    chemin = tmp_path / "grille_gelee.json"
    geler([c.nom for c in grille_a_balayer()[:combien]], chemin=chemin, tableau=tableau,
          mesures=mesures, registre=tmp_path / "registre.jsonl")
    return chemin


class StrategieRythmee:
    """Emet une intention une interrogation sur trois. Assez de trades pour que
    `long_aleatoire` ait un `n_trades`, pas assez pour saturer chaque pas.

    Elle est fabriquee AVEC sa variante et n'emet que les barrieres gelees :
    le moteur refuse desormais toute intention qui s'en ecarte."""

    def __init__(self, variante, periode: int = 3) -> None:
        self.barrieres = variante.barrieres
        self.periode = periode
        self._pas = 0

    def reset(self) -> None:
        self._pas = 0

    def decider(self, vue) -> Intent | None:
        self._pas += 1
        if self._pas % self.periode:
            return None
        return Intent(vue.pair, self.barrieres, "test : rythmee")


def serie(valeurs: list[float], depart: int = 0) -> dict[int, float]:
    return {(depart + i) * JOUR_MS: v for i, v in enumerate(valeurs)}


def excedents_gagnants(n: int = 60) -> dict[str, dict[int, float]]:
    """Quatre excedents journaliers constants et positifs : la porte s'ouvre."""
    return {nom: serie([0.001] * n) for nom in BASELINES}


def edges_gagnants(n: int = 60, edge_pct: float = 0.8) -> dict[int, list[float]]:
    """Trois trades par jour a edge constant : moyenne et borne basse valent
    `edge_pct`, donc les deux seuils du S7.5 (0,5 % et 0,3 %) sont franchis."""
    return {i * JOUR_MS: [edge_pct] * 3 for i in range(n)}


# --------------------------------------------------------------------------
# Les quatre tests du brief, verbatim.
# --------------------------------------------------------------------------


def test_le_lanceur_refuse_une_grille_hors_registre(tmp_path):
    """Sans cette verification, « la grille est gelee » n'est qu'une intention."""
    registre = Registre(tmp_path / "registre.jsonl")
    registre.enregistrer("hash_gele", 0.025, "en cours", "sha", "d")
    with pytest.raises(ValueError, match="grille"):
        verifier_avant_run(registre, hash_execute="autre_hash")


def test_la_declaration_ex_ante_marque_les_variantes_sous_puissantes():
    """Une variante dont la porte statistique depasse la porte economique
    ne doit jamais voir son echec lu comme une absence d'edge."""
    lignes = declaration_ex_ante(
        variantes=[{"nom": "12h_2:1", "sigma": 1.375, "n": 100},
                   {"nom": "1h_2:1", "sigma": 0.914, "n": 5000}],
        alpha=0.00833, edge_economique=0.412,
    )
    par_nom = {l["nom"]: l for l in lignes}  # noqa: E741 — test du brief, verbatim
    assert par_nom["12h_2:1"]["sous_puissante"] is True
    assert par_nom["1h_2:1"]["sous_puissante"] is False


def test_le_verdict_zero_sur_n_est_final(tmp_path):
    """Trois continuations legitimes, et trois seulement. Aucune 9e variante."""
    registre = Registre(tmp_path / "registre.jsonl")
    consigner_verdict(registre, hash_grille="h", alpha=0.025, retenues={},
                      sha_git="sha", hash_donnees="d")
    derniere = registre.campagnes()[-1]
    assert derniere["verdict"].startswith("0/")


def test_le_budget_alpha_decroit_apres_une_campagne(tmp_path):
    registre = Registre(tmp_path / "registre.jsonl")
    avant = registre.alpha_disponible()
    consigner_verdict(registre, "h", avant, {}, "sha", "d")
    assert registre.alpha_disponible() < avant


# --------------------------------------------------------------------------
# Les gardes : grille absente, grille retouchee, registre vide, budget epuise.
# --------------------------------------------------------------------------


def test_une_grille_absente_refuse_le_run(tmp_path):
    """Le gel est un geste humain : tant qu'il n'a pas eu lieu, rien ne tourne."""
    with pytest.raises(FileNotFoundError, match="gelee"):
        charger_grille(tmp_path / "grille_gelee.json")


def test_une_grille_retouchee_ne_passe_pas_son_propre_hash(tmp_path):
    """Editer le JSON a la main sans recalculer le hash est le contournement
    le plus simple : il doit etre le premier refuse."""
    grille = grille_factice()
    grille["variantes"][0]["tp_pct"] = 99.0
    chemin = tmp_path / "grille_gelee.json"
    chemin.write_text(json.dumps(grille))
    with pytest.raises(ValueError, match="hash_grille"):
        charger_grille(chemin)


def test_une_grille_gelee_intacte_se_charge(tmp_path):
    grille = grille_factice()
    chemin = tmp_path / "grille_gelee.json"
    chemin.write_text(json.dumps(grille))
    charge = charger_grille(chemin)
    assert (charge["hash_grille"], charge["hash_gel"]) == (
        grille["hash_grille"], grille["hash_gel"])


def test_un_registre_vide_refuse_le_run(tmp_path):
    """Aucune declaration de grille : il n'y a rien contre quoi verifier."""
    registre = Registre(tmp_path / "registre.jsonl")
    with pytest.raises(ValueError):
        verifier_avant_run(registre, "un_hash")


def test_le_budget_epuise_refuse_le_run(tmp_path):
    """Trois campagnes, et trois seulement : la quatrieme n'est pas une campagne
    moins puissante, c'est une variante de plus sur les memes donnees."""
    registre = Registre(tmp_path / "registre.jsonl")
    registre.enregistrer("h", 0.0, "grille gelee", "sha", "d")
    for _ in range(3):
        alpha = verifier_avant_run(registre, "h")
        assert alpha >= ALPHA_PLANCHER
        consigner_verdict(registre, "h", alpha, {"v": False}, "sha", "d")
    with pytest.raises(ValueError, match="budget"):
        verifier_avant_run(registre, "h")


def test_le_budget_disponible_est_celui_du_registre(tmp_path):
    registre = Registre(tmp_path / "registre.jsonl")
    registre.enregistrer("h", 0.0, "grille gelee", "sha", "d")
    assert verifier_avant_run(registre, "h") == registre.alpha_disponible()


# --------------------------------------------------------------------------
# La declaration ex ante.
# --------------------------------------------------------------------------


def test_la_declaration_rend_l_effet_detectable_en_regard_de_l_edge_requis():
    ligne = declaration_ex_ante(
        [{"nom": "v", "sigma": 1.0, "n": 400}], alpha=0.00625, edge_economique=0.5
    )[0]
    assert ligne["edge_economique"] == 0.5
    assert 0.0 < ligne["edge_minimal_detectable"] < 0.5
    assert ligne["sous_puissante"] is False


def test_la_declaration_refuse_une_grille_vide():
    with pytest.raises(ValueError, match="aucune variante"):
        declaration_ex_ante([], alpha=0.00625, edge_economique=0.5)


def test_une_variante_sans_mesure_leve_plutot_que_de_supposer_un_sigma():
    with pytest.raises(KeyError):
        declaration_ex_ante([{"nom": "v", "n": 400}], alpha=0.00625, edge_economique=0.5)


def test_les_mesures_absentes_de_la_grille_levent():
    """Sans sigma ni n, la declaration ex ante ne s'imprime pas — et c'est elle
    qui dit AVANT le run laquelle des variantes est sous-puissante."""
    with pytest.raises(ValueError, match="mesure"):
        mesures_de_grille({"variantes": grille_factice()["variantes"]})


def test_les_mesures_doivent_couvrir_toutes_les_variantes():
    grille = grille_factice(2)
    grille["mesures"] = [{"nom": grille["variantes"][0]["nom"], "sigma": 1.0, "n": 10}]
    with pytest.raises(ValueError, match="mesures"):
        mesures_de_grille(grille)


def test_les_mesures_completes_sont_rendues():
    assert len(mesures_de_grille(grille_factice(2))) == 2


# --------------------------------------------------------------------------
# La porte complete (etape 7).
# --------------------------------------------------------------------------


def test_la_porte_s_ouvre_quand_les_quatre_baselines_sont_battues():
    resultat = porte_complete(
        excedents_gagnants(), rendement_net=0.01, alpha=0.00625,
        longueur_bloc=2, edges_par_jour=edges_gagnants(), n_tirages=200,
    )
    assert resultat["passe"] is True
    assert resultat["echecs"] == []


def test_une_seule_baseline_non_battue_ferme_la_porte():
    """Conjonction : le test intersection-union n'accorde aucune moyenne."""
    excedents = excedents_gagnants()
    excedents["cash"] = serie([-0.001] * 60)
    resultat = porte_complete(excedents, 0.01, 0.00625, 2, edges_gagnants(),
                              n_tirages=200)
    assert resultat["passe"] is False
    assert resultat["echecs"] == ["excedent_cash"]


def test_chaque_condition_qui_echoue_est_nommee():
    """Jamais un booleen agrege muet : on doit savoir CE QUI a echoue."""
    excedents = excedents_gagnants()
    excedents["cash"] = serie([-0.001] * 60)
    excedents["buy_and_hold"] = serie([-0.001] * 60)
    resultat = porte_complete(excedents, -0.02, 0.00625, 2, edges_gagnants(),
                              n_tirages=200)
    assert resultat["echecs"] == [
        "excedent_buy_and_hold", "excedent_cash", "rendement_absolu_net"
    ]


def test_un_rendement_absolu_negatif_ferme_la_porte():
    """Un bot a -10 % bat un buy-and-hold a -78 % : la porte exige aussi le zero."""
    resultat = porte_complete(excedents_gagnants(), -0.10, 0.00625, 2,
                              edges_gagnants(), n_tirages=200)
    assert resultat["passe"] is False
    assert "rendement_absolu_net" in resultat["echecs"]


def test_le_seuil_economique_btc_est_affiche_et_declare_non_teste():
    resultat = porte_complete(excedents_gagnants(), 0.01, 0.00625, 2,
                              edges_gagnants(), n_tirages=200)
    assert resultat["seuil_economique_btc"] == pytest.approx(0.001 * 60)
    assert resultat["seuil_economique_btc_teste"] is False


def test_le_seuil_economique_btc_ne_bloque_jamais():
    """Point-estime declare non teste : il s'affiche, il ne ferme pas la porte.
    Seule la borne basse contre BTC est opposable."""
    excedents = excedents_gagnants()
    excedents["buy_and_hold_btc"] = serie([-0.001] * 60)
    resultat = porte_complete(excedents, 0.01, 0.00625, 2, edges_gagnants(),
                              n_tirages=200)
    assert resultat["seuil_economique_btc"] < 0
    assert "seuil_economique_btc" not in resultat["echecs"]
    assert resultat["echecs"] == ["excedent_buy_and_hold_btc"]


def test_la_porte_refuse_une_baseline_manquante():
    """Une baseline absente affaiblirait la conjonction en silence."""
    excedents = excedents_gagnants()
    del excedents["long_aleatoire"]
    with pytest.raises(ValueError, match="long_aleatoire"):
        porte_complete(excedents, 0.01, 0.00625, 2, edges_gagnants(), n_tirages=200)


def test_la_porte_leve_plutot_que_de_conclure_sur_une_serie_sous_puissante():
    """L'echec statistique d'une serie trop dependante n'est PAS une absence
    d'edge : il doit remonter comme tel, jamais comme un refus ordinaire."""
    excedents = excedents_gagnants(40)
    excedents["cash"] = serie([i * 0.001 for i in range(40)])
    with pytest.raises(PuissanceInsuffisante):
        porte_complete(excedents, 0.01, 0.00625, 2, edges_gagnants(), n_tirages=200)


# --------------------------------------------------------------------------
# Le verdict consigne, et le code de sortie.
# --------------------------------------------------------------------------


def test_le_verdict_compte_les_retenues_sur_le_total(tmp_path):
    registre = Registre(tmp_path / "registre.jsonl")
    consigner_verdict(registre, "h", 0.025, {"a": True, "b": False, "c": False}, "sha", "d")
    assert registre.campagnes()[-1]["verdict"].startswith("1/3")


def test_le_verdict_nomme_les_variantes_sous_puissantes(tmp_path):
    """Marquee, jamais retiree : retirer reviendrait a modifier la grille gelee."""
    registre = Registre(tmp_path / "registre.jsonl")
    consigner_verdict(registre, "h", 0.025, {"a": False, "b": False}, "sha", "d",
                      sous_puissantes=["b"])
    verdict = registre.campagnes()[-1]["verdict"]
    assert verdict.startswith("0/2")
    assert "sous-puissante" in verdict
    assert "b" in verdict


def test_le_verdict_consigne_porte_le_sha_git_et_le_hash_de_donnees(tmp_path):
    registre = Registre(tmp_path / "registre.jsonl")
    consigner_verdict(registre, "hg", 0.0125, {"a": False}, "abc123", "def456")
    ligne = registre.campagnes()[-1]
    assert (ligne["sha_git"], ligne["hash_donnees"], ligne["hash_grille"]) == (
        "abc123", "def456", "hg"
    )
    assert ligne["alpha_consomme"] == 0.0125


def test_le_verdict_est_append_only(tmp_path):
    """Immuable : une seconde campagne ajoute une ligne, elle n'en corrige aucune."""
    registre = Registre(tmp_path / "registre.jsonl")
    consigner_verdict(registre, "h", 0.025, {"a": False}, "sha", "d")
    consigner_verdict(registre, "h", 0.0125, {"a": True}, "sha", "d")
    verdicts = [c["verdict"] for c in registre.campagnes()]
    assert [v[:3] for v in verdicts] == ["0/1", "1/1"]


def test_le_code_de_sortie_est_nul_quand_une_variante_est_retenue():
    assert code_de_sortie({"a": True, "b": False}) == 0


def test_le_code_de_sortie_est_non_nul_sur_un_verdict_zero_sur_n():
    """« 0 sur N » est un resultat honnete — et un echec pour l'appelant."""
    assert code_de_sortie({"a": False, "b": False}) != 0


def test_le_code_de_sortie_est_non_nul_sans_aucune_variante():
    assert code_de_sortie({}) != 0


# --------------------------------------------------------------------------
# Les series journalieres et l'empreinte des donnees.
# --------------------------------------------------------------------------


def test_les_series_journalieres_rendent_les_clotures_et_le_pas_natif(tmp_path):
    """Deux granularites, et c'est voulu : les baselines de DETENTION raisonnent
    au jour (clotures), `long_aleatoire` evalue des BARRIERES et recoit donc la
    serie au pas natif du magasin — S7.1, « le meme moteur »."""
    racine = preparer_marche(tmp_path, paires=2, n_jours=20)
    fold = Fold(0, 0, 5 * JOUR_MS, 6 * JOUR_MS, 16 * JOUR_MS)
    prix, minutes = series_journalieres(racine, ["BTC/USDT", "P00/USDT"], fold)
    assert sorted(prix) == sorted(minutes) == ["BTC/USDT", "P00/USDT"]
    assert len(prix["BTC/USDT"]) == 10
    # Le magasin de ce test porte une bougie par jour : le pas natif y coincide
    # avec le jour, et la serie couvre exactement la fenetre de test.
    assert list(minutes["BTC/USDT"].open_time_ms) == sorted(prix["BTC/USDT"])


def test_une_paire_incomplete_est_ecartee_plutot_que_completee(tmp_path):
    """Un jour sans bougie n'est pas un prix a inventer : la paire sort du
    benchmark, et l'ecart est declare."""
    magasin = tmp_path / "klines"
    store = KlineStore(magasin)
    store.ecrire("BTC/USDT", bougies_journalieres(20, 1))
    trouees = [b for b in bougies_journalieres(20, 2) if b.open_time_ms != 8 * JOUR_MS]
    store.ecrire("P00/USDT", trouees)
    fold = Fold(0, 0, 5 * JOUR_MS, 6 * JOUR_MS, 16 * JOUR_MS)
    prix, _ = series_journalieres(magasin, ["BTC/USDT", "P00/USDT"], fold)
    assert sorted(prix) == ["BTC/USDT"]


def test_aucune_paire_survivante_leve(tmp_path):
    racine = preparer_marche(tmp_path, paires=2, n_jours=20)
    fold = Fold(0, 0, 5 * JOUR_MS, 40 * JOUR_MS, 50 * JOUR_MS)
    with pytest.raises(ValueError, match="aucune paire"):
        series_journalieres(racine, ["BTC/USDT", "P00/USDT"], fold)


def test_l_empreinte_des_donnees_change_avec_les_donnees(tmp_path):
    racine = preparer_marche(tmp_path, paires=2, n_jours=20)
    avant = empreinte_donnees(racine)
    KlineStore(racine).ecrire("P01/USDT", bougies_journalieres(20, 9))
    assert empreinte_donnees(racine) != avant


def test_l_empreinte_refuse_un_magasin_vide(tmp_path):
    (tmp_path / "vide").mkdir()
    with pytest.raises(FileNotFoundError):
        empreinte_donnees(tmp_path / "vide")


def test_le_sha_git_est_mesure_au_moment_du_run():
    sha = sha_git_courant()
    assert len(sha) == 40 and all(c in "0123456789abcdef" for c in sha)


def test_la_longueur_de_bloc_couvre_l_horizon_et_l_embargo():
    """Spec S7.3 : max(1 jour, horizon + embargo), l'embargo valant lui-meme
    l'horizon plus une barre."""
    assert longueur_bloc_jours(3600_000) == 1
    assert longueur_bloc_jours(12 * 3600_000) == 2
    assert longueur_bloc_jours(72 * 3600_000) == 7


# --------------------------------------------------------------------------
# L'enchainement complet.
# --------------------------------------------------------------------------


def test_le_lanceur_enchaine_les_neuf_etapes(tmp_path, capsys):
    """Le verdict est consigne au registre, avec le rapport humain a cote."""
    racine = preparer_marche(tmp_path, paires=4, n_jours=220)
    grille = grille_factice()
    registre = Registre(tmp_path / "registre.jsonl")
    registre.enregistrer(grille["hash_gel"], 0.0, "grille gelee", "sha0", "d0")
    code = lancer(
        racine_klines=racine, racine_bases=tmp_path / "bases", registre=registre,
        grille=grille, strategie_fabrique=StrategieRythmee, folds=folds_de_test(2),
        sortie=tmp_path, debut_ms=0, fin_ms=FIN_MS, n_tirages=200,
    )
    texte = capsys.readouterr().out
    assert texte.index("[2/9]") < texte.index("[3/9]") < texte.index("[8/9]")
    assert "sous-puissante" in texte
    derniere = registre.campagnes()[-1]
    assert derniere["hash_grille"] == grille["hash_gel"]
    # Scenario deterministe (marche seede, strategie rythmee) : la porte se ferme
    # sur les deux variantes. Asserter le code EXACT, pas « 1 ou 0 ».
    assert derniere["verdict"] == "0/2"
    assert code == 1
    rapport = tmp_path / f"campagne_{grille['hash_gel']}_c01.md"
    assert "Romano-Wolf" in rapport.read_text()


def test_la_declaration_precede_reellement_le_run(tmp_path, monkeypatch):
    """L'ordre des `print` ne prouve rien a lui seul : un run qui precederait la
    declaration laisserait les memes lignes dans le meme ordre. C'est la POSITION
    de l'appel a `campagne.executer` dans la sequence qu'il faut contraindre."""
    sequence: list[tuple[str, str]] = []
    vrai_executer = campagne_mod.executer

    def espion_executer(*args, **kwargs):
        sequence.append(("executer", ""))
        return vrai_executer(*args, **kwargs)

    def espion_print(*args, **kwargs):
        sequence.append(("print", " ".join(str(a) for a in args)))

    monkeypatch.setattr(campagne_mod, "executer", espion_executer)
    monkeypatch.setattr(lancer_campagne, "print", espion_print, raising=False)

    racine = preparer_marche(tmp_path, paires=4, n_jours=220)
    grille = grille_factice()
    registre = Registre(tmp_path / "registre.jsonl")
    registre.enregistrer(grille["hash_gel"], 0.0, "grille gelee", "sha0", "d0")
    lancer(
        racine_klines=racine, racine_bases=tmp_path / "bases", registre=registre,
        grille=grille, strategie_fabrique=StrategieRythmee, folds=folds_de_test(2),
        sortie=tmp_path, debut_ms=0, fin_ms=FIN_MS, n_tirages=200,
    )
    i_run = [e for e, _ in sequence].index("executer")
    i_declaration = next(i for i, (_, m) in enumerate(sequence) if "DECLARATION EX ANTE" in m)
    i_verdict = next(i for i, (_, m) in enumerate(sequence) if "[8/9]" in m)
    assert i_declaration < i_run < i_verdict


def test_le_lanceur_imprime_la_conduite_ecrite_sur_zero_sur_n(tmp_path, capsys):
    """Ecrite AVANT de connaitre le resultat, sinon la neuvieme variante devient
    irresistible. Assertions INCONDITIONNELLES : le scenario est seede, et s'il
    cessait de rendre 0/N le test doit tomber, pas passer a vide."""
    racine = preparer_marche(tmp_path, paires=4, n_jours=220)
    grille = grille_factice(1)
    registre = Registre(tmp_path / "registre.jsonl")
    registre.enregistrer(grille["hash_gel"], 0.0, "grille gelee", "sha0", "d0")
    code = lancer(
        racine_klines=racine, racine_bases=tmp_path / "bases", registre=registre,
        grille=grille, strategie_fabrique=StrategieRythmee, folds=folds_de_test(2),
        sortie=tmp_path, debut_ms=0, fin_ms=FIN_MS, n_tirages=200,
    )
    texte = capsys.readouterr().out
    assert registre.campagnes()[-1]["verdict"] == "0/1"
    assert code == 1
    assert "CONDUITE ECRITE" in texte
    assert "tranche de reserve" in texte
    assert CONDUITE_ECRITE in (tmp_path / f"campagne_{grille['hash_gel']}_c01.md").read_text()


def test_le_lanceur_refuse_avant_de_calculer_quoi_que_ce_soit(tmp_path):
    """La garde de grille passe AVANT `executer` : rien ne doit avoir tourne."""
    racine = preparer_marche(tmp_path, paires=2, n_jours=220)
    grille = grille_factice()
    registre = Registre(tmp_path / "registre.jsonl")
    registre.enregistrer("un_autre_hash", 0.0, "grille gelee", "sha0", "d0")
    with pytest.raises(ValueError, match="grille"):
        lancer(
            racine_klines=racine, racine_bases=tmp_path / "bases", registre=registre,
            grille=grille, strategie_fabrique=StrategieRythmee, folds=folds_de_test(1),
            sortie=tmp_path, debut_ms=0, fin_ms=FIN_MS, n_tirages=200,
        )
    assert not (tmp_path / "bases").exists()
    assert len(registre.campagnes()) == 1


# --------------------------------------------------------------------------
# La chaine gel -> lancement (Q2) : le point d'entree sur sa PROPRE chaine.
# --------------------------------------------------------------------------


def test_la_chaine_du_gel_au_lancement_ne_bute_sur_aucune_garde(tmp_path):
    """Une grille ecrite exactement comme `geler()` l'ecrit rendait code 2 : le
    lanceur ne fonctionnait pas sur la chaine que l'operateur va emprunter."""
    document = charger_grille(gel_reel(tmp_path))
    assert len(mesures_de_grille(document)) == 4
    registre = Registre(tmp_path / "registre.jsonl")
    registre.enregistrer(document["hash_gel"], 0.0, "grille gelee", "sha", "d")
    alpha = verifier_avant_run(registre, document["hash_gel"])
    lignes = declaration_ex_ante(mesures_de_grille(document), alpha, 0.5)
    assert [l["nom"] for l in lignes] == [v["nom"] for v in document["variantes"]]  # noqa: E741


def test_le_lanceur_lit_les_mesures_du_document_gele(tmp_path, capsys):
    """Aucun `mesures=` : les sigma et n viennent du gel, sous la garde de hash_gel."""
    racine = preparer_marche(tmp_path, paires=4, n_jours=220)
    document = charger_grille(gel_reel(tmp_path))
    registre = Registre(tmp_path / "registre.jsonl")
    registre.enregistrer(document["hash_gel"], 0.0, "grille gelee", "sha", "d")
    code = lancer(
        racine_klines=racine, racine_bases=tmp_path / "bases", registre=registre,
        grille=document, strategie_fabrique=StrategieRythmee, folds=folds_de_test(2),
        sortie=tmp_path, debut_ms=0, fin_ms=FIN_MS, n_tirages=200,
    )
    assert "1.375" in capsys.readouterr().out
    assert registre.campagnes()[-1]["verdict"].startswith("0/4")
    assert code == 1


def test_une_mesure_truquee_dans_le_document_gele_est_refusee(tmp_path):
    """`hash_grille` est aveugle aux mesures : c'est `hash_gel` qui mord. Sans lui,
    truquer un `n` renverserait le marquage sous-puissante sans rien faire diverger."""
    chemin = gel_reel(tmp_path)
    document = json.loads(chemin.read_text())
    document["mesures"][0]["n"] = 50
    chemin.write_text(json.dumps(document))
    assert hash_grille(document["variantes"]) == document["hash_grille"]
    with pytest.raises(ValueError, match="hash_gel"):
        charger_grille(chemin)


def test_le_marquage_sous_puissante_depend_bien_des_mesures_scellees():
    """La raison pour laquelle `hash_gel` doit les couvrir, mesuree."""
    honnete = grille_factice(1, sigma=1.375, n_trades=5000)
    truquee = grille_factice(1, sigma=1.375, n_trades=50)
    lire = lambda g: declaration_ex_ante(g["mesures"], 0.0125, 0.5)[0]["sous_puissante"]  # noqa: E731
    assert lire(honnete) is False
    assert lire(truquee) is True


# --------------------------------------------------------------------------
# Un seul univers par fold, servi aux DEUX cotes de la barre (S4 / S5.6).
# --------------------------------------------------------------------------


def marche_avec_une_paire_trouee(tmp_path, jour_manquant: int = 150) -> Path:
    """BTC et AAA completes, BBB amputee d'un jour calendaire DANS le test."""
    magasin = tmp_path / "klines"
    store = KlineStore(magasin)
    store.ecrire("BTC/USDT", bougies_journalieres(220, 1))
    store.ecrire("AAA/USDT", bougies_journalieres(220, 2))
    store.ecrire("BBB/USDT", [
        b for b in bougies_journalieres(220, 3) if b.open_time_ms != jour_manquant * JOUR_MS
    ])
    return magasin


FOLD_TROUE = Fold(0, 0, 130 * JOUR_MS, 132 * JOUR_MS, 192 * JOUR_MS)


def test_l_univers_commun_ecarte_la_paire_trouee_avant_la_campagne(tmp_path):
    """Les paires que `series_journalieres` ecarte sortent de l'univers AVANT
    le rejeu, pas apres : sinon la strategie les trade et le benchmark non.

    Mesure du panel avant correction, meme fixture : « univers de la STRATEGIE
    ['AAA/USDT', 'BBB/USDT', 'BTC/USDT'] » contre « univers du BENCHMARK
    ['AAA/USDT', 'BTC/USDT'] », et 13 trades sur BBB/USDT, hors de l'univers
    sur lequel les quatre baselines etaient calculees.
    """
    magasin = marche_avec_une_paire_trouee(tmp_path)
    univers, prix, bougies = univers_commun(magasin, FOLD_TROUE)
    assert "BBB/USDT" not in univers
    assert set(univers) == set(prix) == set(bougies)


def test_aucun_trade_hors_de_l_univers_des_baselines(tmp_path):
    """Fail-closed si l'ecart persiste : la campagne complete ne doit trader
    aucune paire absente du benchmark, et le pilote refuse si elle le fait."""
    magasin = marche_avec_une_paire_trouee(tmp_path)
    grille = grille_factice(1)
    registre = Registre(tmp_path / "registre.jsonl")
    registre.enregistrer(grille["hash_gel"], 0.0, "grille gelee", "sha0", "d0")
    lancer(
        racine_klines=magasin, racine_bases=tmp_path / "bases", registre=registre,
        grille=grille, strategie_fabrique=StrategieRythmee, folds=[FOLD_TROUE],
        sortie=tmp_path, debut_ms=0, fin_ms=FIN_MS, n_tirages=200,
    )
    bases = bases_de_la_campagne(tmp_path / "bases", grille["hash_gel"],
                                 empreinte_donnees(magasin))
    conn = sqlite3.connect(bases / "ledger.sqlite")
    tradees = {r[0] for r in conn.execute("SELECT DISTINCT pair FROM trades")}
    conn.close()
    assert tradees and "BBB/USDT" not in tradees, f"paires tradees : {sorted(tradees)}"


def test_un_trade_hors_univers_refuse_le_verdict(tmp_path):
    """La garde est opposee la ou les deux cotes se rencontrent, pas en amont :
    un univers force plus large que celui des baselines doit LEVER."""
    magasin = marche_avec_une_paire_trouee(tmp_path)
    variante = campagne_mod.Variante("v", 12 * 3600_000, BARRIERES, 5.0)
    campagne_mod.executer(
        magasin, [FOLD_TROUE], [variante], strategie_fabrique=StrategieRythmee,
        racine_bases=tmp_path / "bases", k_max=3,
        univers_par_fold={0: ["BTC/USDT", "AAA/USDT", "BBB/USDT"]},
    )
    marches = {0: univers_commun(magasin, FOLD_TROUE)}
    with pytest.raises(ValueError, match="hors de l'univers"):
        excedents_de_variante(marches, tmp_path / "bases", [FOLD_TROUE], variante,
                              {0: None}, graine=0)


def test_un_trade_hors_univers_refuse_le_verdict_par_la_voie_fold_majeure(tmp_path):
    """Meme montage que `test_un_trade_hors_univers_refuse_le_verdict`, mais A
    TRAVERS LA VOIE QUE `lancer()` APPELLE REELLEMENT : `excedents_toutes_variantes`.

    L'ancien test n'exerce que `excedents_de_variante` (la reference, gardee
    intacte) : rien dans la suite ne prouvait que la garde `hors_univers` vit
    aussi dans la NOUVELLE voie fold-majeure. Mesure par mutation (rapport de
    ronde) : retirer le bloc `hors_univers` de `excedents_toutes_variantes` ne
    faisait tomber AUCUN test de la suite avant l'ajout de celui-ci.
    """
    magasin = marche_avec_une_paire_trouee(tmp_path)
    variante = campagne_mod.Variante("v", 12 * 3600_000, BARRIERES, 5.0)
    campagne_mod.executer(
        magasin, [FOLD_TROUE], [variante], strategie_fabrique=StrategieRythmee,
        racine_bases=tmp_path / "bases", k_max=3,
        univers_par_fold={0: ["BTC/USDT", "AAA/USDT", "BBB/USDT"]},
    )
    marches = lancer_campagne.MarchesParesseux(magasin, [FOLD_TROUE])
    with pytest.raises(ValueError, match="hors de l'univers"):
        lancer_campagne.excedents_toutes_variantes(
            marches, tmp_path / "bases", [FOLD_TROUE], [variante], {"v": {0: None}}, graine=0)


# --------------------------------------------------------------------------
# Les deux seuils economiques du S7.5, opposes par la porte.
# --------------------------------------------------------------------------


def test_un_edge_moyen_sous_le_demi_pourcent_ferme_la_porte():
    """S7.5 : « edge moyen net >= 0,5 %/trade ». Le seuil n'etait oppose nulle part.

    `EDGE_ECONOMIQUE_PCT` ne servait qu'a la declaration ex ante, et la porte ne
    testait que quatre bornes basses d'excedent JOURNALIER contre zero : une
    variante a edge positif mais derisoire — bien sous le plancher de cout de
    0,27 % l'aller-retour du S1.3 — la franchissait.
    """
    resultat = porte_complete(excedents_gagnants(), 0.01, 0.00625, 2,
                              edges_gagnants(edge_pct=0.4), n_tirages=200)
    assert resultat["passe"] is False
    assert "edge_moyen_net_par_trade" in resultat["echecs"]
    assert resultat["edge_moyen_net_par_trade"] == pytest.approx(0.4)


def test_une_borne_basse_d_edge_sous_trois_dixiemes_ferme_la_porte():
    """S7.5 : « borne basse unilaterale > 0,3 % ». Une moyenne au-dessus de 0,5 %
    ne suffit pas si l'intervalle descend sous 0,3 % — c'est le second seuil, et
    il est exige EN MEME TEMPS que le premier."""
    rng = np.random.default_rng(4)
    bruyants = {i * JOUR_MS: [float(v) for v in rng.normal(0.6, 4.0, 3)] for i in range(60)}
    resultat = porte_complete(excedents_gagnants(), 0.01, 0.00625, 2, bruyants, n_tirages=400)
    assert resultat["borne_basse_edge_par_trade"] <= EDGE_BORNE_BASSE_PCT
    assert "borne_basse_edge_par_trade" in resultat["echecs"]
    assert resultat["passe"] is False


def test_les_deux_seuils_du_S7_5_sont_nommes_dans_les_echecs():
    """Jamais un booleen agrege : on doit savoir LAQUELLE des deux a manque."""
    resultat = porte_complete(excedents_gagnants(), 0.01, 0.00625, 2,
                              edges_gagnants(edge_pct=0.05), n_tirages=200)
    assert set(resultat["echecs"]) == {"edge_moyen_net_par_trade", "borne_basse_edge_par_trade"}


def test_zero_trade_n_est_pas_un_edge_nul():
    """Aucune operation ne demontre aucun edge : les deux conditions echouent,
    nommees, sans qu'un bootstrap soit tente sur une serie vide."""
    resultat = porte_complete(excedents_gagnants(), 0.01, 0.00625, 2,
                              {i * JOUR_MS: [] for i in range(60)}, n_tirages=200)
    assert resultat["passe"] is False
    assert "edge_moyen_net_par_trade" in resultat["echecs"]
    assert "borne_basse_edge_par_trade" in resultat["echecs"]


def test_la_borne_basse_par_trade_pondere_par_le_NOMBRE_de_trades():
    """Le bloc reste le JOUR, mais la statistique est par TRADE.

    Moyenner des moyennes journalieres donnerait le meme poids a un jour d'un
    trade et a un jour de vingt. Ici un seul jour porte 100 trades a -1 % et
    les autres un trade a +1 % : la moyenne par trade est negative, la moyenne
    des moyennes journalieres serait positive.
    """
    edges = {i * JOUR_MS: [1.0] for i in range(60)}
    edges[0] = [-1.0] * 100
    resultat = porte_complete(excedents_gagnants(), 0.01, 0.00625, 2, edges, n_tirages=400)
    assert resultat["edge_moyen_net_par_trade"] < 0.0
    assert "edge_moyen_net_par_trade" in resultat["echecs"]


def test_le_cout_du_verdict_atteint_le_plancher_de_la_spec():
    """S1.3 : l'edge brut par trade doit depasser 0,27 % l'aller-retour.

    Mesure du panel avant correction : la passe de gel facturait
    PLANCHER_COUT_PCT = 0,27 %, la campagne qui juge la grille gelee 0,2500 %
    — 0,02 point de % d'ecart par aller-retour, 8,0 % du cout facture, soit
    toute la marge de slippage que la spec avait ajoutee pour proteger la barre.
    """
    aller_retour_pct = round_trip_cost(1.0, SPREAD_BPS_DEFAUT, FEE_BPS_DEFAUT) * 100.0
    assert aller_retour_pct == pytest.approx(PLANCHER_COUT_PCT)
    assert aller_retour_pct >= PLANCHER_COUT_PCT


def test_le_spread_facture_est_celui_des_variantes_de_grille():
    """Un unique point d'injection : le spread entre par la `Variante` et
    alimente la strategie ET les baselines, jamais deux modeles cote a cote."""
    grille = grille_factice(2)
    variantes = lancer_campagne.variantes_de_grille(grille)
    assert {v.spread_bps for v in variantes} == {SPREAD_BPS_DEFAUT}


def test_le_lanceur_refuse_une_fenetre_qui_mord_la_frontiere_du_gel(tmp_path):
    """Deux ancres de reserve coexistaient sans se parler.

    `tronquer_hors_reserve` coupe a `dernier_ts_de_la_paire - 180 j`,
    `folds.decouper` a `--fin-ms - 180 j` : la condition d'incoherence est
    exactement « une paire cote au-dela de --fin-ms ». Mesure du panel sur les
    105 paires reelles : a `--fin-ms = max(ts)` aucune paire ne mord la reserve,
    a `--fin-ms = max(ts) - 30 j` les 105 la mordent, de 30,000 jours.
    """
    frontiere = 300 * JOUR_MS
    grille = grille_factice(1, provenance=PROVENANCE | {"frontiere_reserve_ms": frontiere})
    # Le gel s'est arrete a 300 j, les folds tiennent pour scelle tout ce qui
    # suit 400 - 180 = 220 j : 80 jours de reserve deja vus par la grille.
    with pytest.raises(ValueError, match="mord la frontiere"):
        lancer_campagne.verifier_la_reserve(grille, fin_ms=FIN_MS)
    # La meme grille passe des que la fenetre du lanceur est assez large.
    assert lancer_campagne.verifier_la_reserve(grille, fin_ms=frontiere + 180 * JOUR_MS)


def test_une_grille_sans_provenance_ne_peut_pas_etre_verifiee():
    """Fail-closed : sans frontiere consignee, rien ne dit ce que le gel a vu."""
    grille = grille_factice(1)
    del grille["provenance"]
    with pytest.raises(ValueError, match="provenance"):
        lancer_campagne.verifier_la_reserve(grille, fin_ms=FIN_MS)


def test_la_chaine_geler_puis_lancer_aboutit_sans_ligne_ecrite_a_la_main(tmp_path):
    """Le chemin LEGITIME de l'operateur : `--geler` puis le lanceur.

    Mesure du panel avant correction, sur cette meme sequence :
      registre apres --geler : ABSENT
      lancer_campagne.py -> EXIT=2
      GARDE : aucune campagne enregistree : rien a verifier
    """
    racine = preparer_marche(tmp_path, paires=4, n_jours=220)
    registre_chemin = tmp_path / "registre.jsonl"
    tableau = tmp_path / "candidate.md"
    tableau.write_text("mesure")
    mesures = tmp_path / "mesures.json"
    mesures.write_text(json.dumps({
        "agregats": {c.nom: {"sigma_pct": 1.375, "n_trades": 5000} for c in grille_a_balayer()},
        "provenance": PROVENANCE,
    }))
    geler([c.nom for c in grille_a_balayer()[:4]], chemin=tmp_path / "grille_gelee.json",
          tableau=tableau, mesures=mesures, registre=registre_chemin)

    document = charger_grille(tmp_path / "grille_gelee.json")
    registre = Registre(registre_chemin)
    code = lancer(
        racine_klines=racine, racine_bases=tmp_path / "bases", registre=registre,
        grille=document, strategie_fabrique=StrategieRythmee, folds=folds_de_test(2),
        sortie=tmp_path, debut_ms=0, fin_ms=FIN_MS, n_tirages=200,
    )
    assert code in (0, 1), "aucune garde ne doit tomber sur le chemin legitime"
    verdicts = [c["verdict"] for c in registre.campagnes()]
    assert verdicts[0] == "gel" and len(verdicts) == 2


# --------------------------------------------------------------------------
# T9 : l'identite du run porte la campagne.
# --------------------------------------------------------------------------


def _lignes_par_run(racine_bases: Path) -> dict[str, int]:
    """Nombre de trades par (repertoire de bases, run_id), toutes bases confondues."""
    compte: dict[str, int] = {}
    for chemin in sorted(Path(racine_bases).rglob("ledger.sqlite")):
        conn = sqlite3.connect(chemin)
        for run, n in conn.execute("SELECT run_id, COUNT(*) FROM trades GROUP BY run_id"):
            compte[f"{chemin.parent.name}/{run}"] = n
        conn.close()
    return compte


def test_deux_campagnes_dans_la_meme_racine_ont_des_ledgers_disjoints(tmp_path):
    """Continuation 1 du S9 : « plus de donnees, avec la MEME grille ».

    Mesure du panel avant correction, meme scenario : la campagne 1 laisse 68
    lignes sous `fold0|12h-tp2-2c1` ; la campagne 2, folds decales, ecrit sous
    le MEME run_id et le porte a 135. `courbe_strategie` relit alors les trades
    de la campagne precedente — or c'est `n_trades` qui dimensionne
    `long_aleatoire` « a nombre d'operations egal », et les sorties hors fenetre
    sont rabattues sur le premier ou le dernier jour par le clamp.
    """
    magasin = tmp_path / "klines"
    store = KlineStore(magasin)
    store.ecrire("BTC/USDT", bougies_journalieres(220, 1))
    for k in range(3):
        store.ecrire(f"P{k:02d}/USDT", bougies_journalieres(220, k + 2))
    grille = grille_factice(1)
    registre = Registre(tmp_path / "registre.jsonl")
    registre.enregistrer(grille["hash_gel"], 0.025, "gel", "sha", "d")
    bases = tmp_path / "bases"

    def campagne_sur(folds, sortie):
        lancer(racine_klines=magasin, racine_bases=bases, registre=registre, grille=grille,
               strategie_fabrique=StrategieRythmee, folds=folds, sortie=sortie,
               debut_ms=0, fin_ms=FIN_MS, n_tirages=200)

    campagne_sur(folds_de_test(1), tmp_path / "out1")
    apres_1 = _lignes_par_run(bases)
    assert len(apres_1) == 1 and next(iter(apres_1.values())) > 0

    # Plus de donnees, MEME grille : les folds glissent, le magasin change.
    store.ecrire("BTC/USDT", bougies_journalieres(320, 1))
    for k in range(3):
        store.ecrire(f"P{k:02d}/USDT", bougies_journalieres(320, k + 2))
    decale = [Fold(0, 100 * JOUR_MS, 230 * JOUR_MS, 232 * JOUR_MS, 292 * JOUR_MS)]
    campagne_sur(decale, tmp_path / "out2")
    apres_2 = _lignes_par_run(bases)

    assert len(apres_2) == 2, f"les deux campagnes partagent un ledger : {sorted(apres_2)}"
    for cle, n in apres_1.items():
        assert apres_2[cle] == n, f"{cle} : {n} lignes, puis {apres_2[cle]} — compte altere"


def test_le_run_id_porte_le_hash_de_gel_court():
    """Sans prefixe, deux campagnes de grilles differentes se confondent des que
    leurs folds et leurs noms de variante coincident."""
    v = campagne_mod.Variante("12h_2:1", 12 * 3600_000, BARRIERES, 5.0)
    assert campagne_mod.run_id_de(0, v, "abcd1234").startswith("abcd1234|")
    assert campagne_mod.run_id_de(0, v, "abcd1234") != campagne_mod.run_id_de(0, v, "ffff0000")


def test_les_bases_portent_la_grille_ET_les_donnees(tmp_path):
    """Une meme grille rejouee sur plus de donnees est une AUTRE campagne."""
    a = bases_de_la_campagne(tmp_path, "0123456789abcdef", "fedcba9876543210")
    b = bases_de_la_campagne(tmp_path, "0123456789abcdef", "0000000000000000")
    assert a.name == "01234567-fedcba98"
    assert a != b and a.parent == b.parent == tmp_path


# --------------------------------------------------------------------------
# T10 : un fold sans trade est un resultat, pas un crash.
# --------------------------------------------------------------------------


class StrategieJamais:
    """Ne trade jamais. Condition de marche ordinaire : filtre selectif, ou
    horizon long sature par k_max."""

    def __init__(self, variante) -> None:
        self.variante = variante

    def reset(self) -> None:
        return None

    def decider(self, vue) -> None:
        return None


def test_une_variante_sans_trade_ne_detruit_pas_la_campagne(tmp_path, capsys):
    """Mesure du panel avant correction, meme scenario (strategie qui ne trade
    jamais, 4 paires, 2 folds, 2 variantes) :
        EXCEPTION ValueError: '12h-tp2-2c1' n'a ouvert aucun trade au fold 0
        registre : 1 ligne (la declaration de gel) — aucun verdict consigne
        rapports ecrits : AUCUN
    L'exception tombait a l'etape 4/9, APRES l'integralite du calcul de campagne,
    et emportait les autres folds ET les autres variantes.
    """
    racine = preparer_marche(tmp_path, paires=4, n_jours=220)
    grille = grille_factice(2)
    registre = Registre(tmp_path / "registre.jsonl")
    registre.enregistrer(grille["hash_gel"], 0.025, "gel", "sha0", "d0")
    code = lancer(
        racine_klines=racine, racine_bases=tmp_path / "bases", registre=registre,
        grille=grille, strategie_fabrique=StrategieJamais, folds=folds_de_test(2),
        sortie=tmp_path, debut_ms=0, fin_ms=FIN_MS, n_tirages=200,
    )
    assert code == 1
    assert [c["verdict"] for c in registre.campagnes()] == ["gel", "0/2"]
    assert (tmp_path / f"campagne_{grille['hash_gel']}_c01.md").exists()
    assert "n'a ouvert aucun trade" in capsys.readouterr().out


def test_zero_operation_se_compare_a_zero_operation(tmp_path):
    """La baseline aleatoire se compare A NOMBRE D'OPERATIONS EGAL : zero
    operation rend exactement le cash — rendement nul, aucun cout. Ce n'est pas
    un repli, c'est la baseline que la regle de comparaison designe."""
    racine = preparer_marche(tmp_path, paires=2, n_jours=220)
    fold = folds_de_test(1)[0]
    _, prix, minutes = univers_commun(racine, fold)
    variante = campagne_mod.Variante("v", 12 * 3600_000, BARRIERES, 7.0)
    plate = campagne_mod.Variante("v", 12 * 3600_000, BARRIERES, 7.0)
    courbe = Courbe("strategie", dict.fromkeys(sorted(prix["BTC/USDT"]), 1.0))
    sans = excedents_du_fold(courbe, prix, minutes, fold, variante, 0, graine=0)
    assert set(sans) == set(BASELINES)
    assert all(d == 0.0 for d in sans["long_aleatoire"].values())
    assert sans["long_aleatoire"] == sans["cash"]
    avec = excedents_du_fold(courbe, prix, minutes, fold, plate, 5, graine=0)
    assert any(d != 0.0 for d in avec["long_aleatoire"].values())


def test_les_quatre_codes_de_sortie_sont_distincts(tmp_path, monkeypatch, capsys):
    """0 = retenue, 1 = 0/N, 2 = garde, 3 = panne technique.

    1 et 3 etaient confondus : toute exception non prevue par la clause de garde
    — NotImplementedError, sqlite3.IntegrityError, MemoryError — sortait en 1 par
    la voie par defaut de l'interpreteur, donc exactement comme un « 0 sur N »
    honnete. Or c'est sur ce signal que se branche la CONDUITE ECRITE du S9.
    """
    assert (lancer_campagne.CODE_RETENUE, lancer_campagne.CODE_ZERO_SUR_N,
            lancer_campagne.CODE_GARDE, lancer_campagne.CODE_PANNE) == (0, 1, 2, 3)
    assert code_de_sortie({"a": True}) == 0
    assert code_de_sortie({"a": False}) == 1

    racine = preparer_marche(tmp_path, paires=2, n_jours=220)
    grille = grille_factice(1)
    chemin = tmp_path / "grille_gelee.json"
    chemin.write_text(json.dumps(grille))
    commun = ["--grille", str(chemin), "--registre", str(tmp_path / "vide.jsonl"),
              "--klines", str(racine), "--bases", str(tmp_path / "bases"),
              "--sortie", str(tmp_path / "out"), "--debut-ms", "0",
              "--fin-ms", str(400 * JOUR_MS)]

    # Registre vide : une GARDE nommee, code 2.
    assert lancer_campagne.main(commun) == 2
    assert "GARDE" in capsys.readouterr().err

    # Panne technique : une exception que la clause de garde n'attrape pas.
    Registre(tmp_path / "vide.jsonl").enregistrer(grille["hash_gel"], 0.025, "gel", "s", "d")

    def explose(*_args, **_kwargs):
        raise RuntimeError("panne simulee : ni ValueError ni KeyError")

    monkeypatch.setattr(lancer_campagne, "lancer", explose)
    assert lancer_campagne.main(commun) == 3
    sortie = capsys.readouterr().err
    assert "PANNE TECHNIQUE" in sortie and "panne simulee" in sortie


def test_la_ligne_de_verdict_porte_la_fenetre_executee(tmp_path):
    """Les « jours calendaires » du S7.3 n'en sont pas : les seaux de 24 h partent
    de `debut_ms + 90 j + horizon + 1 barre`. Sans la fenetre au registre, deux
    operateurs partant du meme sha_git et du meme hash_donnees ne peuvent pas
    savoir lequel a rendu le verdict consigne."""
    registre = Registre(tmp_path / "registre.jsonl")
    verdict, numero = consigner_verdict(registre, "h", 0.0125, {"a": False}, "sha", "d",
                                        fenetre=(1_733_967_180_000, 1_788_193_080_000))
    ligne = registre.campagnes()[-1]
    assert (verdict, numero) == ("0/1", 0)
    assert (ligne["debut_ms"], ligne["fin_ms"]) == (1_733_967_180_000, 1_788_193_080_000)


def test_une_ligne_de_gel_n_a_pas_de_fenetre_executee(tmp_path):
    """Schema stable : les deux cles sont toujours ecrites, `null` comprises."""
    registre = Registre(tmp_path / "registre.jsonl")
    registre.enregistrer("h", 0.025, "gel", "sha", "d")
    ligne = registre.campagnes()[-1]
    assert ligne["debut_ms"] is None and ligne["fin_ms"] is None


def test_le_rapport_d_une_campagne_n_ecrase_pas_celui_de_la_precedente(tmp_path):
    """Continuation 1 du S9 : « plus de donnees, avec la MEME grille » conserve le
    meme `hash_gel`, et detruisait donc le rapport du « 0 sur N » qu'elle prolonge —
    alors que le S9 pose que ce verdict est un RESULTAT FINAL, consigne."""
    racine = preparer_marche(tmp_path, paires=4, n_jours=220)
    grille = grille_factice(1)
    registre = Registre(tmp_path / "registre.jsonl")
    registre.enregistrer(grille["hash_gel"], 0.025, "gel", "sha0", "d0")
    sortie = tmp_path / "out"

    def campagne():
        lancer(racine_klines=racine, racine_bases=tmp_path / "bases", registre=registre,
               grille=grille, strategie_fabrique=StrategieRythmee, folds=folds_de_test(1),
               sortie=sortie, debut_ms=0, fin_ms=FIN_MS, n_tirages=200)

    campagne()
    # « Plus de donnees, avec la MEME grille » : le hash de gel ne bouge pas.
    KlineStore(racine).ecrire("P02/USDT", bougies_journalieres(220, 42))
    campagne()

    rapports = sorted(chemin.name for chemin in sortie.glob("*.md"))
    assert rapports == [f"campagne_{grille['hash_gel']}_c01.md",
                        f"campagne_{grille['hash_gel']}_c02.md"]


def _cotes_du_fold(tmp_path):
    """Le decor commun des tests de cout : un marche, un fold, une courbe plate.

    La courbe de strategie est CONSTANTE : tout ecart mesure ensuite entre deux
    excedents vient donc des baselines seules, jamais du cote strategie."""
    racine = preparer_marche(tmp_path, paires=3, n_jours=220)
    fold = folds_de_test(1)[0]
    _, prix, minutes = univers_commun(racine, fold)
    courbe = Courbe("strategie", dict.fromkeys(sorted(prix["BTC/USDT"]), 1.0))
    return racine, fold, prix, minutes, courbe


def test_fee_bps_traverse_les_baselines_du_meme_montant(tmp_path, monkeypatch):
    """Les DEUX cotes de la barre paient le meme cout, ou la comparaison ment.

    Le moteur facture desormais le taux qu'on lui donne (SP8, engagement BNB a
    7,5 bps/cote). Si les baselines restaient a 10,0 pendant que la strategie
    paie 7,5, l'excedent porterait 2,5 bps par jambe offerts a la strategie —
    un edge fabrique par le cablage, exactement le defaut que le S7.1 interdit
    en exigeant « le meme moteur » des deux cotes.

    Les trois baselines QUI PAIENT sont espionnees a la valeur exacte ; `cash`
    n'est pas dans la liste parce qu'elle ne paie rien : le verifier reviendrait
    a exiger un cout d'une ligne qui ne trade pas.
    """
    _racine, fold, prix, minutes, courbe = _cotes_du_fold(tmp_path)
    variante = campagne_mod.Variante("v", 12 * 3600_000, BARRIERES, 5.0)
    recus: dict[str, list[float]] = {}

    def espion(nom: str, vrai, position: int):
        def enveloppe(*args, **kwargs):
            recus.setdefault(nom, []).append(args[position])
            return vrai(*args, **kwargs)
        return enveloppe

    for nom, position in (("buy_and_hold", 2), ("buy_and_hold_btc", 2), ("long_aleatoire", 5)):
        monkeypatch.setattr(baselines_module, nom,
                            espion(nom, getattr(baselines_module, nom), position))

    excedents_du_fold(courbe, prix, minutes, fold, variante, 5, graine=0, fee_bps=7.5)
    # `buy_and_hold` est vue DEUX fois : `buy_and_hold_btc` la rappelle sur la
    # seule ancre. Les deux passages doivent porter le meme taux, comme les autres.
    assert recus == {"buy_and_hold": [7.5, 7.5], "buy_and_hold_btc": [7.5],
                     "long_aleatoire": [7.5]}


def test_le_cout_des_baselines_change_reellement_avec_le_fee_bps(tmp_path):
    """L'espion dit ou le nombre va ; ceci dit qu'il COMPTE.

    Le meme fold, la meme graine, la meme courbe de strategie : seul le taux
    change. Les trois baselines qui paient DOIVENT rendre d'autres excedents, et
    `cash` — qui ne trade pas — doit rendre exactement les memes. Un parametre
    qui traverse sans rien changer serait un cablage decoratif.
    """
    _racine, fold, prix, minutes, courbe = _cotes_du_fold(tmp_path)
    variante = campagne_mod.Variante("v", 12 * 3600_000, BARRIERES, 5.0)
    bnb = excedents_du_fold(courbe, prix, minutes, fold, variante, 5, graine=0, fee_bps=7.5)
    vip0 = excedents_du_fold(courbe, prix, minutes, fold, variante, 5, graine=0,
                             fee_bps=FEE_BPS_DEFAUT)
    assert bnb["cash"] == vip0["cash"]
    for nom in ("buy_and_hold", "buy_and_hold_btc", "long_aleatoire"):
        assert bnb[nom] != vip0[nom], f"{nom} ne paie pas le cout qu'on lui donne"
    # Le defaut est intact : ne rien passer, c'est payer VIP0.
    assert excedents_du_fold(courbe, prix, minutes, fold, variante, 5, graine=0) == vip0


def test_courbe_strategie_refuse_un_ledger_ecrit_a_un_autre_cout(tmp_path):
    """La lecture annonce le cout qu'elle croit lire : il doit etre CELUI ecrit.

    Le ledger porte `fee_bps` par ligne, et un run n'en porte qu'un (P7). Relire
    a 10,0 des trades factures a 7,5, c'est prendre le cote strategie d'une
    comparaison dont l'autre cote paierait autre chose — et le seul symptome
    serait un excedent faux. La garde tombe a la lecture, en nommant les deux
    taux.
    """
    racine = preparer_marche(tmp_path, paires=3, n_jours=220)
    fold = folds_de_test(1)[0]
    variante = campagne_mod.Variante("v", 12 * 3600_000, BARRIERES, 5.0)
    campagne_mod.executer(racine, [fold], [variante], strategie_fabrique=StrategieRythmee,
                          racine_bases=tmp_path / "bases", k_max=3, fee_bps=7.5)
    ledger = tmp_path / "bases" / "ledger.sqlite"
    run_id = campagne_mod.run_id_de(fold.index, variante)
    rejeu = courbe_strategie(ledger, run_id, fold, fee_bps=7.5)
    assert rejeu.n_trades > 0, "sans trade, la garde porterait sur du vide"
    with pytest.raises(ValueError, match="7.5"):
        courbe_strategie(ledger, run_id, fold)


# --------------------------------------------------------------------------
# SP9 — `--fee-bps` traversant : le lanceur au cout reel (engagement BNB).
# --------------------------------------------------------------------------


FEE_BNB_BPS = 7.5
"""L'engagement BNB de la spec SP9 : 7,5 bps par jambe au lieu des 10 du VIP0.
Avec le spread de la grille v2 (5,0), l'aller-retour tombe a 0,20 % — c'est sous
CE cout que la passe exploratoire a mesure le gradient des horizons longs, donc
c'est sous celui-la que la campagne doit le juger."""


def _lignes_de_ledger(bases: Path) -> list[dict]:
    """Toutes les lignes de trades ecrites par la campagne, tous folds confondus."""
    conn = sqlite3.connect(bases / "ledger.sqlite")
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM trades")]
    finally:
        conn.close()


def _campagne_au_cout(tmp_path, **kwargs) -> tuple[int, Path, list[float]]:
    """Une campagne complete, et les taux qu'ont VU les baselines qui paient.

    Rend (code de sortie, repertoire de bases, taux recus par les baselines). Le
    ledger est relu a part : lui porte le taux facture a la STRATEGIE.
    """
    racine = preparer_marche(tmp_path, paires=4, n_jours=220)
    grille = grille_factice()
    registre = Registre(tmp_path / "registre.jsonl")
    registre.enregistrer(grille["hash_gel"], 0.0, "grille gelee", "sha0", "d0")
    code = lancer(
        racine_klines=racine, racine_bases=tmp_path / "bases", registre=registre,
        grille=grille, strategie_fabrique=StrategieRythmee, folds=folds_de_test(2),
        sortie=tmp_path, debut_ms=0, fin_ms=FIN_MS, n_tirages=200, **kwargs,
    )
    bases = next((tmp_path / "bases").glob("*/"))
    return code, bases, grille


def test_le_fee_bps_du_lanceur_traverse_le_ledger_ET_les_baselines(tmp_path, monkeypatch):
    """Les DEUX cotes de la barre paient 7,5, ou la comparaison ment.

    `campagne.executer` et `excedents_*` portent le parametre depuis SP8-T1, mais le
    lanceur ne le transmettait pas : la campagne facturait 10,0 quoi qu'il arrive,
    c'est-a-dire jugeait la grille v2 sous un cout que la mesure qui l'a produite
    n'avait pas paye. Ici on verifie le nombre LA OU IL ATTERRIT : chaque ligne de
    ledger ecrite par le moteur, et chaque appel aux trois baselines qui paient.
    """
    recus: dict[str, list[float]] = {}

    def espion(nom: str, vrai, position: int):
        def enveloppe(*args, **kwargs):
            recus.setdefault(nom, []).append(args[position])
            return vrai(*args, **kwargs)
        return enveloppe

    for nom, position in (("buy_and_hold", 2), ("buy_and_hold_btc", 2), ("long_aleatoire", 5)):
        monkeypatch.setattr(baselines_module, nom,
                            espion(nom, getattr(baselines_module, nom), position))

    _code, bases, _grille = _campagne_au_cout(tmp_path, fee_bps=FEE_BNB_BPS)

    lignes = _lignes_de_ledger(bases)
    assert lignes, "sans un seul trade, le cout facture porterait sur du vide"
    assert {float(ligne["fee_bps"]) for ligne in lignes} == {FEE_BNB_BPS}
    assert recus, "les baselines n'ont pas ete appelees : le test ne mesure rien"
    assert set(recus) == {"buy_and_hold", "buy_and_hold_btc", "long_aleatoire"}
    for nom, taux in recus.items():
        assert set(taux) == {FEE_BNB_BPS}, f"{nom} paie {sorted(set(taux))} et non {FEE_BNB_BPS}"


def test_le_defaut_du_lanceur_reste_le_VIP0_de_la_spec(tmp_path):
    """Ne rien demander, c'est payer 10,0 : l'engagement BNB se DECLARE.

    Un defaut a 7,5 abaisserait la barre de toutes les campagnes a venir sans que
    personne l'ait decide — exactement le mode d'echec que le sous-facturage du
    spread avait deja produit entre la passe de gel et la campagne."""
    _code, bases, _grille = _campagne_au_cout(tmp_path)
    lignes = _lignes_de_ledger(bases)
    assert lignes, "sans un seul trade, le defaut porterait sur du vide"
    assert {float(ligne["fee_bps"]) for ligne in lignes} == {FEE_BPS_DEFAUT}
    assert lancer_campagne.FEE_BPS_DEFAUT == 10.0


def test_l_en_tete_du_rapport_imprime_le_cout_reellement_facture(tmp_path):
    """Un verdict qu'on relit sans savoir a quel cout il a ete rendu n'est pas
    relisible — et le cout n'est pas RE-DERIVE : il vient de `round_trip_cost`,
    le seul endroit du systeme qui calcule un cout (constat parque de SP8).
    """
    _code, _bases, grille = _campagne_au_cout(tmp_path, fee_bps=FEE_BNB_BPS)
    rapport = (tmp_path / f"campagne_{grille['hash_gel']}_c01.md").read_text()
    attendu = round_trip_cost(100.0, SPREAD_BPS_DEFAUT, FEE_BNB_BPS)
    assert f"- cout aller-retour facture : {attendu} % (fee_bps = 7.5, spread_bps = 7.0)" \
        in rapport
    # Le chiffre est CALCULE, pas recopie : a 7,5 / 7,0 l'aller-retour vaut 0,22 %,
    # et non les 0,27 % du VIP0 que l'en-tete aurait imprimes en dur.
    assert attendu == pytest.approx(0.22)
    assert attendu != PLANCHER_COUT_PCT


def test_les_deux_livrables_annoncent_le_cout_par_LA_MEME_fonction():
    """Tableau de passe et rapport de campagne appellent la meme fonction, qui
    appelle `round_trip_cost`. Deux calculs cote a cote finiraient par diverger,
    et c'est le constat n°1 parque a la revue SP8."""
    assert rapport_campagne.cout_aller_retour_pct is rapport_signaux.cout_aller_retour_pct
    assert rapport_signaux.cout_aller_retour_pct(10.0, 7.0) == round_trip_cost(100.0, 7.0, 10.0)
    assert rapport_signaux.cout_aller_retour_pct(7.5, 5.0) == 0.2


def test_le_cout_en_pourcent_n_est_pas_UNE_SECONDE_implementation_du_modele():
    """Le constat n°1 de SP8, mordu la ou il se voit : aux valeurs EXOTIQUES.

    « (2 x fee + spread) / 100 » et `round_trip_cost` s'accordent a toutes les
    valeurs que le depot emploie — 0,27 au VIP0, 0,22 a 7,5/7,0, 0,20 en BNB — et
    c'est ce qui rendait la violation douce et intestable par sa valeur. Elles
    DIVERGENT au dernier bit ailleurs : 60 943 couples divergents sur les 159 201
    dixiemes de bps balayes. Deux de ces couples sont epingles ici, un dans chaque
    sens, pour qu'une reimplementation a la main ne puisse plus passer.
    """
    for fee, spread in ((0.1, 0.1), (0.1, 0.5)):
        a_la_main = (2.0 * fee + spread) / 100.0
        assert rapport_signaux.cout_aller_retour_pct(fee, spread) != a_la_main
        assert rapport_signaux.cout_aller_retour_pct(fee, spread) == round_trip_cost(
            100.0, spread, fee)


def _etat_de_rapport(**retouches) -> dict:
    """L'etat minimal qu'`_rendre_rapport` met en forme : une variante, un verdict."""
    etat = {
        "hash_grille": "abcd1234", "alpha": 0.00625, "sha_git": "0" * 40,
        "hash_donnees": "d0", "verdict": "0/1", "fee_bps": 7.5, "spread_bps": 7.0,
        "declaration": [{"nom": "v", "sigma": 1.375, "n": 5000,
                         "edge_minimal_detectable": 0.1, "edge_economique": 0.5,
                         "sous_puissante": False}],
        "rw": {"v": False}, "bonferroni": {"v": False}, "robustesse": {},
        "portes": {"v": {"passe": False, "echecs": ["edge_moyen_net_par_trade"],
                         "seuil_economique_btc": 0.0}},
        "retenues": {"v": False}, "sous_puissantes": [],
    }
    etat.update(retouches)
    return etat


def test_l_en_tete_ne_RE_DERIVE_pas_le_cout_a_la_main(monkeypatch):
    """La mutation que rien d'autre ne mord.

    « 2 x fee + spread » rend le MEME float que `round_trip_cost` a toutes les
    valeurs reellement employees (0,27 au VIP0, 0,22 a 7,5/7,0) : c'est ce qui
    rendait le constat n°1 de SP8 « doux », et c'est aussi ce qui le rend
    invisible a un test de valeur. On contraint donc la SOURCE — remplacer la
    fonction de cout DOIT changer l'en-tete — plutot que le resultat.
    """
    monkeypatch.setattr(rapport_campagne, "cout_aller_retour_pct", lambda _f, _s: -1.0)
    texte = rapport_campagne._rendre_rapport(_etat_de_rapport())
    assert "- cout aller-retour facture : -1.0 % (fee_bps = 7.5, spread_bps = 7.0)" in texte


# --------------------------------------------------------------------------
# SP10-T4 : les marches en flux — le lanceur tient ~80 folds en memoire bornee.
# --------------------------------------------------------------------------


def test_le_cache_de_un_ne_garde_qu_un_fold(tmp_path, monkeypatch):
    """`MarchesParesseux` ne retient que LE DERNIER fold servi : un retour a un
    fold deja vu RECHARGE, ce n'est pas un defaut mais le prix du flux.

    Le module qui heberge la classe importe `univers_commun` sous son propre
    nom : c'est CE nom-la qu'il faut espionner, quel que soit le fichier ou la
    classe a fini par vivre (`lancer_campagne.py` ou l'un de ses compagnons).
    """
    import importlib

    racine = preparer_marche(tmp_path, paires=2, n_jours=220)
    folds = folds_de_test(2)
    module_hote = importlib.import_module(lancer_campagne.MarchesParesseux.__module__)
    compte = {"n": 0}
    vrai = module_hote.univers_commun

    def espion(racine_klines, fold):
        compte["n"] += 1
        return vrai(racine_klines, fold)

    monkeypatch.setattr(module_hote, "univers_commun", espion)
    marches = lancer_campagne.MarchesParesseux(racine, folds)
    marches[0]
    marches[1]
    marches[0]
    assert compte["n"] == 3


def test_l_univers_est_calcule_une_fois_puis_les_tableaux_relaches(tmp_path, monkeypatch):
    """La passe univers ne retient que les listes de paires, jamais les tableaux
    prix/minutes : `_univers_par_fold` ne garde `mesure[0]` que d'un appel a
    `univers_commun`, et les deux autres sortent de portee a chaque iteration.

    Une weakref sur le tableau numpy des bougies minute du fold 0 (`close`, la
    piece qui porte les ~100,9 Mo/fold de la dette memoire) doit etre morte des
    la fin de la passe : rien ne la retient plus, meme apres avoir traite le
    fold 1.
    """
    import gc
    import weakref

    racine = preparer_marche(tmp_path, paires=2, n_jours=220)
    folds = folds_de_test(2)
    vrai = lancer_campagne.univers_commun
    refs: list = []

    def espion(racine_klines, fold):
        univers, prix, minutes = vrai(racine_klines, fold)
        if fold.index == 0:
            refs.append(weakref.ref(minutes["BTC/USDT"].close))
        return univers, prix, minutes

    monkeypatch.setattr(lancer_campagne, "univers_commun", espion)
    resultat = lancer_campagne._univers_par_fold(racine, folds)
    assert set(resultat) == {0, 1}
    assert all(isinstance(paires, list) for paires in resultat.values())
    gc.collect()
    assert refs, "l'espion n'a jamais ete appele au fold 0 : le test ne mesure rien"
    assert refs[0]() is None, (
        "le fold 0 garde encore ses tableaux prix/minutes en memoire apres la passe univers"
    )


def test_les_marches_en_flux_rendent_un_etat_bit_identique(tmp_path):
    """L'ancien chemin (dict precalcule pour tous les folds, variante-majeur,
    via `excedents_de_variante` CONSERVEE telle quelle) et le nouveau
    (`MarchesParesseux` + `excedents_toutes_variantes`, fold-majeur) rendent
    des exports JSON identiques a l'octet — verdicts, excedents, rendements,
    edges — sur le meme marche synthetique et le meme ledger, tries par cles.

    Meme graine de base des deux cotes : `excedents_du_fold` recoit
    `graine + fold.index`, une formule INDEPENDANTE de la variante et de
    l'ordre d'appel — c'est elle, et non ce test, qui garantit que le flux
    fold-majeur tire exactement les memes `long_aleatoire` que la voie
    variante-majeure.
    """
    racine = preparer_marche(tmp_path, paires=3, n_jours=220)
    folds = folds_de_test(2)
    grille = grille_factice(2)
    variantes = lancer_campagne.variantes_de_grille(grille)
    univers = {f.index: univers_commun(racine, f)[0] for f in folds}
    bases = tmp_path / "bases"
    resultats = campagne_mod.executer(racine, folds, variantes, StrategieRythmee, bases,
                                      univers_par_fold=univers)
    assert all(set(resultats[v.nom]) == {f.index for f in folds} for v in variantes), (
        "la campagne n'a pas produit un resultat par fold : le test ne mesure rien"
    )

    # Ancien chemin : dict precalcule pour TOUS les folds, variante par variante.
    marches_precalcules = {f.index: univers_commun(racine, f) for f in folds}
    mesures = {v.nom: excedents_de_variante(marches_precalcules, bases, folds, v,
                                            resultats[v.nom], graine=0)
              for v in variantes}
    ancien = ({nom: m[0] for nom, m in mesures.items()},
             {nom: m[1] for nom, m in mesures.items()},
             {nom: m[2] for nom, m in mesures.items()})

    # Nouveau chemin : cache-de-un, fold-majeur.
    marches_paresseux = lancer_campagne.MarchesParesseux(racine, folds)
    nouveau = lancer_campagne.excedents_toutes_variantes(
        marches_paresseux, bases, folds, variantes, resultats, graine=0)

    assert json.dumps(ancien, sort_keys=True) == json.dumps(nouveau, sort_keys=True)
