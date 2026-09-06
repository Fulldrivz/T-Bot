"""Tests de la passe de mesure qui gele la grille de la campagne.

Aucune donnee reelle ici : les series sont synthetiques et seedees, donc les
quatre grandeurs qui decident sont reproductibles bit a bit d'une machine a
l'autre. La passe sur donnees reelles, elle, est bornee par la troncature de
reserve — testee plus bas, parce qu'une seule bougie de la reserve entree dans
l'echantillon ferait du gel un mensonge ex-ante.
"""

import hashlib
import json
from pathlib import Path

import numpy as np
import pytest

from scripts.parametriser_grille import (
    JOURS_RESERVE,
    MS_PAR_JOUR,
    VERDICT_GEL,
    geler,
    grille_a_balayer,
    main,
    mesurer,
    mesurer_combinaison,
    sorties_de,
    tronquer_hors_reserve,
)
from tbot.core.types import Candle
from tbot.data.colonnes import PaireColonnes
from tbot.data.klines import KlineStore
from tbot.engine.barrieres import Barrieres
from tbot.validation.registre import Registre, hash_gel, hash_grille

PAS_MS = 60_000
"""Bougies 1 minute, comme le magasin."""

PROVENANCE = {
    "paires": ["BTC/USDT"], "jours_reserve": JOURS_RESERVE,
    "fenetre_mesure_debut_ms": 0, "fenetre_mesure_fin_ms": 100,
    "frontiere_reserve_ms": 100, "hash_donnees": "d0", "sha_git": "sha0",
}
"""Ce que la passe de mesure consigne : de quelles donnees la grille a ete tiree."""


def bougies_synthetiques(
    n: int, derive: float, bruit: float, graine: int,
    prix_initial: float = 100.0, pas_ms: int = PAS_MS,
) -> list[Candle]:
    """Marche geometrique seedee, a prix strictement positifs.

    `derive` et `bruit` sont des LOG-rendements par barre : le prix est
    `prix_initial * exp(cumsum(derive + bruit * z))`, donc jamais nul ni
    negatif — `Candle` refuse tout prix <= 0. Les meches sont tirees HORS du
    corps (facteur exp(+x) au-dessus, exp(-x) en dessous), ce qui garantit
    high >= max(open, close) >= min(open, close) >= low par construction.
    """
    rng = np.random.default_rng(graine)
    cloture = prix_initial * np.exp(np.cumsum(derive + bruit * rng.standard_normal(n)))
    ouverture = np.concatenate(([prix_initial], cloture[:-1]))
    haut_corps = np.maximum(ouverture, cloture) * np.exp(np.abs(rng.standard_normal(n)) * bruit)
    bas_corps = np.minimum(ouverture, cloture) * np.exp(-np.abs(rng.standard_normal(n)) * bruit)
    volume = 1.0 + np.abs(rng.standard_normal(n))
    return [
        Candle(
            open_time_ms=i * pas_ms, open=float(ouverture[i]), high=float(haut_corps[i]),
            low=float(bas_corps[i]), close=float(cloture[i]), volume=float(volume[i]),
        )
        for i in range(n)
    ]


def colonnes_synthetiques(n_jours: int, graine: int = 7) -> PaireColonnes:
    """Une paire en colonnes, une bougie par jour : de quoi couvrir 400 jours
    sans materialiser 576 000 bougies minute."""
    bougies = bougies_synthetiques(
        n=n_jours, derive=0.0, bruit=0.01, graine=graine, pas_ms=MS_PAR_JOUR
    )
    return PaireColonnes(
        pair="TEST/USDT",
        open_time_ms=np.array([b.open_time_ms for b in bougies], dtype=np.int64),
        open=np.array([b.open for b in bougies], dtype=np.float64),
        high=np.array([b.high for b in bougies], dtype=np.float64),
        low=np.array([b.low for b in bougies], dtype=np.float64),
        close=np.array([b.close for b in bougies], dtype=np.float64),
        volume=np.array([b.volume for b in bougies], dtype=np.float64),
    )


BALAYAGE_HISTORIQUE = (
    "1h-tp2-2c1", "1h-tp2-1c1", "1h-tp3-2c1", "1h-tp3-1c1",
    "1h-tp5-2c1", "1h-tp5-1c1", "1h-tp8-2c1", "1h-tp8-1c1",
    "4h-tp2-2c1", "4h-tp2-1c1", "4h-tp3-2c1", "4h-tp3-1c1",
    "4h-tp5-2c1", "4h-tp5-1c1", "4h-tp8-2c1", "4h-tp8-1c1",
    "12h-tp2-2c1", "12h-tp2-1c1", "12h-tp3-2c1", "12h-tp3-1c1",
    "12h-tp5-2c1", "12h-tp5-1c1", "12h-tp8-2c1", "12h-tp8-1c1",
    "3j-tp2-2c1", "3j-tp2-1c1", "3j-tp3-2c1", "3j-tp3-1c1",
    "3j-tp5-2c1", "3j-tp5-1c1", "3j-tp8-2c1", "3j-tp8-1c1",
)
"""Le balayage de SP3, epingle VERBATIM et DANS SON ORDRE.

C'est lui qui a produit `grille_candidate.md`, la grille gelee v1 et le hash
`c184ee9ac8ac792e` consigne au registre. Retirer, deplacer ou renommer une seule de
ces 32 combinaisons rendrait les artefacts v1 illisibles — et l'ordre compte autant
que le contenu : plusieurs tests gelent `grille_a_balayer()[:4]`, et le tableau
publie se relit ligne a ligne contre celui de SP3."""

VARIANTES_LONGUES_DECLAREES = (
    "1j-tp8-1c1", "1j-tp25-1c1", "3j-tp8-1c1",
    "3j-tp25-1c1", "7j-tp8-1c1", "7j-tp25-1c1",
)
"""Les SIX variantes de `docs/declarations/2026-09-04-passe-exploratoire-longue.json`,
celles que le gel v2 scelle sans en retirer aucune. `3j-tp8-1c1` etait DEJA balayee
par v1 : c'est la seule des six a ne pas etre un ajout."""


def test_le_balayage_HISTORIQUE_est_intact_a_la_combinaison_pres():
    """La comparabilite des artefacts v1 tient a ce test.

    SP9 AJOUTE des combinaisons ; il n'en deplace ni n'en retire aucune. Une
    permutation ne casserait rien d'observable — le tableau sortirait, `--geler`
    marcherait — mais `grille_a_balayer()[:4]` designerait d'autres variantes et le
    tableau ne se lirait plus contre celui de SP3.
    """
    noms = [c.nom for c in grille_a_balayer()]
    assert noms[:len(BALAYAGE_HISTORIQUE)] == list(BALAYAGE_HISTORIQUE)
    assert len(BALAYAGE_HISTORIQUE) == 32


def test_le_balayage_gagne_les_horizons_longs_de_la_declaration():
    """{1 j, 3 j, 7 j} x TP {8, 25} x 1:1, et rien d'autre.

    Les six variantes du gel v2 doivent TOUTES etre mesurables, sinon `--geler`
    refuserait « variantes hors grille balayee ou non mesurees ». Le compte est
    37 et non 38 : `3j-tp8-1c1` appartient deja au balayage historique, et deux
    lignes homonymes au tableau rendraient le gel ambigu.
    """
    combinaisons = grille_a_balayer()
    noms = [c.nom for c in combinaisons]
    assert len(noms) == len(set(noms)) == 37, "37 combinaisons distinctes, jamais un doublon"
    for nom in VARIANTES_LONGUES_DECLAREES:
        assert nom in noms, f"{nom} n'est pas mesurable : le gel v2 la refuserait"
    assert noms[len(BALAYAGE_HISTORIQUE):] == [
        "1j-tp8-1c1", "1j-tp25-1c1", "3j-tp25-1c1", "7j-tp8-1c1", "7j-tp25-1c1"]
    # Les barrieres des longues sont 1:1, et leurs horizons ceux de la declaration.
    par_nom = {c.nom: c for c in combinaisons}
    attendus = {"1j": 86_400_000, "3j": 259_200_000, "7j": 604_800_000}
    for nom in VARIANTES_LONGUES_DECLAREES:
        combinaison = par_nom[nom]
        assert combinaison.horizon_ms == attendus[combinaison.horizon]
        assert combinaison.barrieres.tp_pct == combinaison.barrieres.sl_pct
        assert combinaison.barrieres.tp_pct in (8.0, 25.0)
        assert combinaison.rapport == "1:1"


def magasin_synthetique(racine: Path, paires: int, n_jours: int) -> Path:
    """Un magasin parquet de bougies JOURNALIERES : la passe de gel ne suppose
    aucun pas de temps — elle raisonne en horodatages — et 400 bougies suffisent
    la ou 400 jours de bougies minute en demanderaient 576 000 par paire."""
    magasin = Path(racine) / "klines"
    store = KlineStore(magasin)
    for k in range(paires):
        store.ecrire(f"P{k:02d}/USDT", bougies_synthetiques(
            n=n_jours, derive=0.0, bruit=0.02, graine=k + 1, pas_ms=MS_PAR_JOUR))
    return magasin


def test_les_six_variantes_longues_sont_REELLEMENT_mesurees(tmp_path):
    """Bout-en-bout de la passe de mesure : les 37 combinaisons rendent un agregat.

    L'epinglage dit que les noms existent ; ceci dit que la MESURE aboutit sur
    chacun — c'est `sigma` et `n` que le gel v2 scellera, et une combinaison qui
    leverait (moins de deux trades, dispersion nulle) tuerait la passe entiere
    plutot que de sceller un sigma de repli.
    """
    racine = magasin_synthetique(tmp_path, paires=2, n_jours=400)
    lignes, preuves, agregats, provenance = mesurer(racine, taille=2)
    assert len(lignes) == 37 and len(preuves) == 2
    assert sorted(agregats) == sorted(c.nom for c in grille_a_balayer())
    for nom in VARIANTES_LONGUES_DECLAREES:
        assert agregats[nom]["n_trades"] >= 2
        assert agregats[nom]["sigma_pct"] > 0.0
        assert agregats[nom]["edge_minimal_detectable"] > 0.0
        assert f"`{nom}`" in "\n".join(lignes)
    # La reserve n'a pas ete vue : la fenetre mesuree s'arrete avant la frontiere.
    assert provenance["fenetre_mesure_fin_ms"] < provenance["frontiere_reserve_ms"]


def test_la_sortie_de_gel_se_versionne_SANS_toucher_la_v1(tmp_path):
    """Le gel v2 est un NOUVEAU fichier : l'histoire ne s'ecrase pas.

    Les verdicts deja consignes nomment leur grille par son `hash_gel`, et `data/`
    n'est pas versionne : ecraser `grille_gelee.json` rendrait ces verdicts
    irreproductibles, sans qu'aucune empreinte ne diverge pour le dire. On mesure
    ici l'octet : le fichier v1 est identique AVANT et APRES le second gel.
    """
    tableau, mesures = passe_mesuree(tmp_path)
    v1 = tmp_path / "grille_gelee.json"
    noms_v1 = [c.nom for c in grille_a_balayer()[:4]]
    geler(noms_v1, chemin=v1, tableau=tableau, mesures=mesures,
          registre=tmp_path / "registre.jsonl")
    empreinte_v1 = hashlib.sha256(v1.read_bytes()).hexdigest()

    v2 = tmp_path / "grille_gelee_v2.json"
    geler(list(VARIANTES_LONGUES_DECLAREES), chemin=v2, tableau=tableau, mesures=mesures,
          registre=tmp_path / "registre.jsonl")

    assert hashlib.sha256(v1.read_bytes()).hexdigest() == empreinte_v1, "la v1 a ete touchee"
    assert json.loads(v2.read_text())["hash_gel"] != json.loads(v1.read_text())["hash_gel"]
    assert [v["nom"] for v in json.loads(v2.read_text())["variantes"]] == list(
        VARIANTES_LONGUES_DECLAREES)
    # Le cran se paie a la LIGNE : deux gels distincts, deux lignes au registre.
    assert len(Registre(tmp_path / "registre.jsonl").campagnes()) == 2


def test_la_cli_route_le_gel_vers_la_sortie_demandee_et_pas_ailleurs(tmp_path):
    """`--sortie-gel` route l'ECRITURE ; sans lui, le defaut reste l'historique."""
    tableau, gelee, mesures = sorties_de(tmp_path / "klines")
    tableau.write_text("mesure")
    mesures.write_text(json.dumps({
        "agregats": {c.nom: {"sigma_pct": 1.375, "n_trades": 5000}
                     for c in grille_a_balayer()},
        "provenance": PROVENANCE,
    }))
    ailleurs = tmp_path / "ailleurs" / "grille_gelee_v2.json"
    ailleurs.parent.mkdir()
    commun = ["--racine", str(tmp_path / "klines"),
              "--registre", str(tmp_path / "registre.jsonl"), "--geler"]
    assert main([*commun, *VARIANTES_LONGUES_DECLAREES,
                 "--sortie-gel", str(ailleurs)]) == 0
    assert ailleurs.exists() and not gelee.exists(), "le defaut a ete ecrit malgre --sortie-gel"

    assert main([*commun, *[c.nom for c in grille_a_balayer()[:4]]]) == 0
    assert gelee.exists(), "sans --sortie-gel, le gel va au fichier historique"


def test_la_mesure_rend_les_quatre_grandeurs_qui_decident():
    bougies = bougies_synthetiques(n=5000, derive=0.0, bruit=0.005, graine=1)
    m = mesurer_combinaison(bougies, horizon_ms=4 * 3600_000,
                            barrieres=Barrieres(3.0, 1.5), cout_pct=0.27)
    for cle in ("n_trades", "part_time_stop", "part_tp", "edge_minimal_detectable"):
        assert cle in m


def test_une_barriere_plus_large_produit_moins_de_trades():
    """C'est l'axe qui discrimine : 448 -> 110 trades par 30 jours."""
    bougies = bougies_synthetiques(n=20000, derive=0.0, bruit=0.005, graine=2)
    serre = mesurer_combinaison(bougies, 4 * 3600_000, Barrieres(2.0, 1.0), 0.27)
    large = mesurer_combinaison(bougies, 4 * 3600_000, Barrieres(8.0, 4.0), 0.27)
    assert large["n_trades"] < serre["n_trades"]


def test_un_horizon_plus_long_reduit_la_part_de_time_stop():
    """61,7 % a 1 h, 0,1 % a 3 j : au-dela de 12 h l'horizon ne discrimine plus."""
    bougies = bougies_synthetiques(n=20000, derive=0.0, bruit=0.005, graine=3)
    court = mesurer_combinaison(bougies, 3600_000, Barrieres(3.0, 1.5), 0.27)
    long_ = mesurer_combinaison(bougies, 72 * 3600_000, Barrieres(3.0, 1.5), 0.27)
    assert long_["part_time_stop"] < court["part_time_stop"]


def test_la_contrainte_de_stop_est_signalee_et_non_contournee():
    """TP >= 2 % et SL >= 2 x p75 sont incompatibles a 12 h : la mesure doit
    le DIRE, pas choisir en silence laquelle relacher."""
    bougies = bougies_synthetiques(n=20000, derive=0.0, bruit=0.02, graine=4)
    m = mesurer_combinaison(bougies, 12 * 3600_000, Barrieres(2.0, 1.0), 0.27)
    assert "stop_sous_le_bruit" in m
    assert isinstance(m["stop_sous_le_bruit"], bool)


def test_le_drapeau_de_stop_discrimine_au_lieu_d_etre_toujours_vrai():
    """Un signal toujours allume ne signale rien : sur un marche calme et un
    stop large, le stop n'est PAS sous le bruit."""
    bougies = bougies_synthetiques(n=20000, derive=0.0, bruit=0.0002, graine=5)
    m = mesurer_combinaison(bougies, 3600_000, Barrieres(8.0, 4.0), 0.27)
    assert m["stop_sous_le_bruit"] is False
    assert m["p75_bruit_pct"] > 0.0


def test_les_trades_ne_se_chevauchent_pas():
    """Une position a la fois. Des entrees chevauchantes multiplieraient
    `n_trades` par la duree de l'horizon et diviseraient d'autant l'effet
    minimal detectable : la campagne se croirait capable de trancher."""
    bougies = bougies_synthetiques(n=6000, derive=0.0, bruit=0.0002, graine=6)
    m = mesurer_combinaison(bougies, 60 * 60_000, Barrieres(8.0, 4.0), 0.27)
    assert m["part_time_stop"] == 1.0, "les barrieres larges ne devaient pas etre touchees"
    assert 80 <= m["n_trades"] <= 6000 // 60 + 1, (
        f"{m['n_trades']} trades pour 6000 barres et un horizon de 60 barres — "
        "les positions se chevauchent"
    )


def test_aucune_bougie_de_la_reserve_n_entre_dans_l_echantillon():
    """Les 180 derniers jours de CHAQUE paire sont scelles pour le verdict
    final. Une seule bougie de la reserve vue par la passe de gel rendrait la
    grille choisie sur les donnees qui doivent la juger."""
    colonnes = colonnes_synthetiques(400)
    frontiere = int(colonnes.open_time_ms[-1]) - JOURS_RESERVE * MS_PAR_JOUR

    mesurable = tronquer_hors_reserve(colonnes)

    assert int(mesurable.open_time_ms[-1]) < frontiere
    assert int(mesurable.open_time_ms.max()) < frontiere
    # Borne EXCLUE : la bougie posee SUR la frontiere est scellee elle aussi.
    # Si erreur il y a, elle doit sceller une bougie de trop, jamais une de moins.
    assert len(mesurable) == 400 - JOURS_RESERVE - 1, (
        f"{len(mesurable)} bougies conservees sur 400 pour une reserve de {JOURS_RESERVE} jours"
    )


def test_une_serie_entierement_dans_la_reserve_leve():
    """Fail-closed : une paire trop courte n'est pas une paire mesurable sur
    une fenetre vide, elle est une paire qu'on n'a pas le droit de mesurer."""
    with pytest.raises(ValueError, match="reserve"):
        tronquer_hors_reserve(colonnes_synthetiques(100))


def passe_mesuree(tmp_path) -> tuple[Path, Path]:
    """Les deux traces qu'une passe de mesure laisse : le tableau lu par
    l'operateur, et les agregats EXACTS que `--geler` scelle."""
    tableau = tmp_path / "candidate.md"
    tableau.write_text("mesure")
    mesures = tmp_path / "mesures.json"
    mesures.write_text(json.dumps({
        "agregats": {
            c.nom: {"sigma_pct": 1.375 + i / 100.0, "n_trades": 5000 + i}
            for i, c in enumerate(grille_a_balayer())
        },
        "provenance": PROVENANCE,
    }))
    return tableau, mesures


def test_le_gel_refuse_une_grille_qui_n_a_pas_ete_mesuree(tmp_path):
    """Le gel est POSTERIEUR a la mesure. Sans le tableau, `--geler` gelerait
    une grille choisie par raisonnement — exactement ce que la passe corrige."""
    noms = [c.nom for c in grille_a_balayer()[:4]]
    _, mesures = passe_mesuree(tmp_path)
    with pytest.raises(FileNotFoundError, match="mesuree"):
        geler(noms, chemin=tmp_path / "gelee.json", tableau=tmp_path / "absent.md",
              mesures=mesures)


def test_le_gel_refuse_une_grille_dont_les_mesures_manquent(tmp_path):
    """Le gel scelle les sigma et n que la passe a VUS. Sans eux, la declaration
    ex ante du lanceur n'aurait rien a declarer."""
    tableau, _ = passe_mesuree(tmp_path)
    noms = [c.nom for c in grille_a_balayer()[:4]]
    with pytest.raises(FileNotFoundError, match="sigma et n"):
        geler(noms, chemin=tmp_path / "gelee.json", tableau=tableau,
              mesures=tmp_path / "absent.json")


def test_le_gel_tient_le_budget_de_multiplicite(tmp_path):
    """Spec S7.3 : 4 a 6 variantes. Au-dela, Romano-Wolf mange l'effet."""
    tableau, mesures = passe_mesuree(tmp_path)
    noms = [c.nom for c in grille_a_balayer()]
    for choix in (noms[:3], noms[:7]):
        with pytest.raises(ValueError, match="4 a 6"):
            geler(choix, chemin=tmp_path / "gelee.json", tableau=tableau, mesures=mesures)


def test_le_gel_ecrit_les_variantes_et_un_hash_stable(tmp_path):
    """Le hash est ce que le registre opposera au lanceur : il ne doit dependre
    ni de l'ordre des variantes ni du moment ou on l'a calcule."""
    tableau, mesures = passe_mesuree(tmp_path)
    noms = [c.nom for c in grille_a_balayer()[:5]]
    chemin = tmp_path / "gelee.json"

    contenu = geler(noms, chemin=chemin, tableau=tableau, mesures=mesures,
                    registre=tmp_path / "registre.jsonl")
    inverse = geler(list(reversed(noms)), chemin=chemin, tableau=tableau, mesures=mesures,
                    registre=tmp_path / "registre.jsonl")

    assert contenu["hash_grille"] == inverse["hash_grille"]
    assert [v["nom"] for v in contenu["variantes"]] == noms
    assert json.loads(chemin.read_text())["hash_grille"] == contenu["hash_grille"]


def test_le_gel_scelle_les_sigma_et_n_mesures(tmp_path):
    """Sans eux dans le document gele, le lanceur recevrait ses sigma a la main —
    la seule entree qui echapperait a la garde anti-retouche."""
    tableau, mesures = passe_mesuree(tmp_path)
    noms = [c.nom for c in grille_a_balayer()[:4]]
    contenu = geler(noms, chemin=tmp_path / "gelee.json", tableau=tableau, mesures=mesures,
                    registre=tmp_path / "registre.jsonl")
    attendus = json.loads(mesures.read_text())["agregats"]
    par_nom = {m["nom"]: m for m in contenu["mesures"]}
    assert sorted(par_nom) == sorted(noms)
    for nom in noms:
        assert par_nom[nom]["sigma"] == attendus[nom]["sigma_pct"]
        assert par_nom[nom]["n"] == attendus[nom]["n_trades"]


def test_le_hash_de_gel_couvre_les_mesures(tmp_path):
    """`hash_grille` ne couvre que les variantes : truquer un sigma ne le bougerait
    pas. C'est `hash_gel` qui rend la retouche detectable."""
    tableau, mesures = passe_mesuree(tmp_path)
    noms = [c.nom for c in grille_a_balayer()[:4]]
    contenu = geler(noms, chemin=tmp_path / "gelee.json", tableau=tableau, mesures=mesures,
                    registre=tmp_path / "registre.jsonl")

    truque = json.loads(json.dumps(contenu))
    truque["mesures"][0]["n"] = 50
    assert hash_grille(truque["variantes"]) == contenu["hash_grille"]
    assert hash_gel(truque) != contenu["hash_gel"]


def test_une_variante_hors_grille_balayee_ne_peut_pas_etre_gelee(tmp_path):
    """On ne gele que ce qui a ete mesure : une variante inventee apres coup
    n'a pas de ligne dans le tableau, donc aucune mesure derriere elle."""
    tableau, mesures = passe_mesuree(tmp_path)
    noms = [c.nom for c in grille_a_balayer()[:3]] + ["6h-tp4-2c1"]
    with pytest.raises(ValueError, match="hors grille"):
        geler(noms, chemin=tmp_path / "gelee.json", tableau=tableau, mesures=mesures,
              registre=tmp_path / "registre.jsonl")


# --------------------------------------------------------------------------
# T8 : la chaine gel -> declaration -> lancement aboutit.
# --------------------------------------------------------------------------


def test_le_gel_ecrit_la_declaration_au_registre(tmp_path):
    """Sans cette ligne, `verifier_avant_run` levait « aucune campagne enregistree »
    et la chaine documentee — `--geler` puis `lancer_campagne.py` — sortait en code
    2 sur son chemin LEGITIME. L'operateur devait fabriquer a la main une ligne du
    journal append-only qui est precisement l'ancre anti-p-hacking du lot."""
    tableau, mesures = passe_mesuree(tmp_path)
    registre = tmp_path / "registre.jsonl"
    contenu = geler([c.nom for c in grille_a_balayer()[:4]], chemin=tmp_path / "gelee.json",
                    tableau=tableau, mesures=mesures, registre=registre)
    lignes = Registre(registre).campagnes()
    assert len(lignes) == 1
    assert lignes[0]["hash_grille"] == contenu["hash_gel"]
    assert lignes[0]["verdict"] == VERDICT_GEL
    assert lignes[0]["alpha_consomme"] == 0.025
    assert (lignes[0]["sha_git"], lignes[0]["hash_donnees"]) == (
        PROVENANCE["sha_git"], PROVENANCE["hash_donnees"])


def test_la_note_du_gel_est_consignee_au_registre_verbatim(tmp_path):
    """Le §2 de SP9 exige le paragraphe post-hoc « dans le code ET dans le registre au
    moment du re-gel ». Le registre est append-only : c'est la SEULE occasion de
    l'ecrire, et `--geler` est la seule commande qui y ajoute une ligne."""
    tableau, mesures = passe_mesuree(tmp_path)
    registre = tmp_path / "registre.jsonl"
    note = ("Amendement pre-enregistre (SP9 §2) : la barre de frequence des passes est "
            "remplacee par la puissance qu'elle approximait — EMD <= edge.")
    geler([c.nom for c in grille_a_balayer()[:4]], chemin=tmp_path / "gelee.json",
          tableau=tableau, mesures=mesures, registre=registre, note=note)
    assert Registre(registre).campagnes()[-1]["note"] == note

    # Sans note, la ligne n'en porte pas : le comportement v1 est intact.
    geler([c.nom for c in grille_a_balayer()[4:8]], chemin=tmp_path / "gelee2.json",
          tableau=tableau, mesures=mesures, registre=registre)
    assert "note" not in Registre(registre).campagnes()[-1]


def test_la_cli_transmet_la_note_telle_quelle(tmp_path):
    """`--note` va du terminal a la ligne du journal sans retouche : ni troncature,
    ni normalisation — c'est la declaration elle-meme."""
    tableau, gelee, mesures = sorties_de(tmp_path / "klines")
    tableau.write_text("mesure")
    mesures.write_text(json.dumps({
        "agregats": {c.nom: {"sigma_pct": 1.375, "n_trades": 5000}
                     for c in grille_a_balayer()},
        "provenance": PROVENANCE,
    }))
    registre = tmp_path / "registre.jsonl"
    note = "premiere retouche d'un critere gele — « pre-enregistre », accents compris"
    assert main(["--racine", str(tmp_path / "klines"), "--registre", str(registre),
                 "--note", note, "--geler",
                 *[c.nom for c in grille_a_balayer()[:4]]]) == 0
    assert Registre(registre).campagnes()[-1]["note"] == note


def test_re_geler_le_meme_document_ne_consomme_pas_un_second_cran(tmp_path):
    """Un cran se paie a la LIGNE. Relancer `--geler` sur le meme document
    retirerait une campagne du budget pour rien."""
    tableau, mesures = passe_mesuree(tmp_path)
    registre = tmp_path / "registre.jsonl"
    noms = [c.nom for c in grille_a_balayer()[:4]]
    for _ in range(3):
        geler(noms, chemin=tmp_path / "gelee.json", tableau=tableau, mesures=mesures,
              registre=registre)
    assert len(Registre(registre).campagnes()) == 1


def test_le_document_gele_porte_sa_provenance(tmp_path):
    """La campagne consigne `hash_donnees` a chaque verdict ; sans symetrie, rien
    n'empechait de mesurer sur un sous-echantillon favorable puis de geler."""
    tableau, mesures = passe_mesuree(tmp_path)
    contenu = geler([c.nom for c in grille_a_balayer()[:4]], chemin=tmp_path / "gelee.json",
                    tableau=tableau, mesures=mesures, registre=tmp_path / "registre.jsonl")
    assert contenu["provenance"] == PROVENANCE
    assert set(PROVENANCE) == {
        "paires", "jours_reserve", "fenetre_mesure_debut_ms", "fenetre_mesure_fin_ms",
        "frontiere_reserve_ms", "hash_donnees", "sha_git",
    }


def test_la_provenance_est_couverte_par_le_hash_de_gel(tmp_path):
    """Retoucher la frontiere consignee doit faire diverger l'empreinte : c'est
    elle que le lanceur oppose a sa propre fenetre."""
    tableau, mesures = passe_mesuree(tmp_path)
    contenu = geler([c.nom for c in grille_a_balayer()[:4]], chemin=tmp_path / "gelee.json",
                    tableau=tableau, mesures=mesures, registre=tmp_path / "registre.jsonl")
    truque = json.loads(json.dumps(contenu))
    truque["provenance"]["frontiere_reserve_ms"] = 0
    assert hash_grille(truque["variantes"]) == contenu["hash_grille"]
    assert hash_gel(truque) != contenu["hash_gel"]


def test_un_gel_sans_provenance_est_refuse(tmp_path):
    """Fail-closed : un gel sans provenance ne dit pas de quelles donnees il vient."""
    tableau, _ = passe_mesuree(tmp_path)
    mesures = tmp_path / "sans_provenance.json"
    mesures.write_text(json.dumps({
        "agregats": {c.nom: {"sigma_pct": 1.0, "n_trades": 10} for c in grille_a_balayer()}
    }))
    with pytest.raises(ValueError, match="provenance"):
        geler([c.nom for c in grille_a_balayer()[:4]], chemin=tmp_path / "gelee.json",
              tableau=tableau, mesures=mesures, registre=tmp_path / "registre.jsonl")


def test_racine_route_aussi_les_sorties(tmp_path):
    """`--racine` redirigeait la LECTURE sans rediriger les ecritures : mesurer sur
    un magasin quelconque ecrasait les livrables canoniques de `data/`."""
    tableau, gelee, mesures = sorties_de(tmp_path / "klines")
    assert tableau.parent == gelee.parent == mesures.parent == tmp_path
    assert (tableau.name, gelee.name, mesures.name) == (
        "grille_candidate.md", "grille_gelee.json", "grille_mesures.json")
