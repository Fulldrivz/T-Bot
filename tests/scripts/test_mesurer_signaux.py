"""Tests de la passe de mesure : geometrie, agregation, critere gele, bout-en-bout.

Le marche synthetique vient TEL QUEL de `tests/validation/test_campagne.py` : la
passe partage le moteur de la campagne (S7.1), et une fixture parallele ecrite
pour l'occasion pourrait etre complaisante la ou la fixture du harnais ne l'est
pas. Seul le decoupage change — la geometrie de la passe exige 66 jours de train
la ou `folds_de_test` en offre 600 minutes.

Le fold reel du bout-en-bout a une fenetre de test SANS AUCUNE BOUGIE : le
marche s'arrete a `train_fin`. Si la passe touchait le test reel, elle leverait
au chargement. L'etancheite n'est donc pas seulement asserte, elle est
structurellement invivable a violer sur cette fixture.
"""

import json
import shutil
import sqlite3
import statistics
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from scripts import (  # noqa: E402
    armement_signaux,
    jeu_de_passe,
    mesurer_signaux,
    rapport_signaux,
)
from scripts.mesurer_signaux import (  # noqa: E402
    CODE_ABSTENTION,
    CODE_GAGNANT,
    CODE_GARDE,
    CODE_PANNE,
    SIGNAUX_PASSE,  # noqa: E402
    SPREAD_BPS_PASSE,
    agreger,
    critere_de,
    executer_la_passe,
    gagnant,
    pseudo_fold,
)
from scripts.rapport_signaux import Identite, chemins_de_passe, rendre  # noqa: E402
from tbot.core.costs import FEE_BPS_DEFAUT  # noqa: E402
from tbot.core.ledger import Ledger  # noqa: E402
from tbot.core.types import Candle  # noqa: E402
from tbot.data.klines import KlineStore  # noqa: E402
from tbot.engine.barrieres import Barrieres  # noqa: E402
from tbot.validation.campagne import CAPITAL_BASE, Variante, run_id_de  # noqa: E402
from tbot.validation.folds import JOUR_MS, Fold, decouper  # noqa: E402
from tbot.validation.marche_du_fold import paires_du_fold  # noqa: E402
from tbot.validation.registre import Registre  # noqa: E402
from tbot.validation.verdict import (  # noqa: E402
    ResultatFold,
    effet_minimal_detectable,
    rendement_sur_notionnel,
)
from tests.validation.test_campagne import bougies_de_marche, preparer_marche  # noqa: E402

RACINE = Path(__file__).resolve().parent.parent.parent
HEURE_MS = 3_600_000
TRAIN_JOURS = 66
"""60 j de seuils, 1 j de purge, 5 j de jeu — le plus court train qui fasse TIRER
le jeu declare, et non le plus court que la geometrie accepte (62 j).

Herite de la passe n°2, dont le jeu etait ENTIEREMENT de niveau indice : un signal
d'indice ne tire que les jours ou l'indice fait son record ou franchit son
percentile, et sur un jeu d'UN jour la fixture ne produisait aucun trade. La
valeur reste juste pour la passe n°3 : la plus longue fenetre transversale vaut
20 jours, et le classement doit exister des le premier jour du jeu (jour 61).

`PAIRES_DE_LA_PASSE` dit, elle, pourquoi l'univers de la fixture a change."""

PAIRES_DE_LA_PASSE = 6
"""L'univers synthetique de la passe n°3 — SIX paires la ou la passe n°2 en
mesurait trois.

Ce n'est pas un confort : `ClassementTransversal.est_parmi` LEVE quand l'effectif
classe descend sous `2 x B`, et B vaut `K_MAX_PASSE` = 3. A trois paires, un
podium de 3 sur 3 designerait l'univers entier — ce n'est plus une selection, et
la passe mourait a sa premiere decision (« effectif 3 au jour 60 : il en faut 6 »).
Six est le PLUS PETIT univers qui rende le classement lisible sous B = 3.

Les rendements DIVERGENT deja d'une paire a l'autre : `bougies_de_marche` tire une
graine differente par paire (`graine=k+1`), donc six marches aleatoires
independants. Un marche plat, ou toutes les paires bougeraient ensemble, ne
classerait que par egalites et les six signaux ne se distingueraient plus — la
fixture n'a pas eu besoin d'etre retouchee sur ce point."""

VARIANTES = [
    Variante("passe-1h", HEURE_MS, Barrieres(3.0, 3.0), SPREAD_BPS_PASSE),
    Variante("passe-4h", 4 * HEURE_MS, Barrieres(8.0, 4.0), SPREAD_BPS_PASSE),
]

IDENTITE = Identite(0, 400 * JOUR_MS, "c184ee9ac8ac792e")
"""La fenetre declaree et le hash de gel de la grille : ce qui NOMME le livrable.
Le hash est celui de la grille gelee reelle — le nom du fichier doit le porter."""

ALPHA_CAMPAGNE_1 = 0.00625
"""L'alpha que la campagne 1 paiera apres le re-gel v2 : DEUX lignes au registre
(le gel v1, le re-gel v2), donc ALPHA_TOTAL x 2^-3. C'est celui-la que la porte de
puissance amendee oppose aux couples — la barre la plus dure du projet a ce jour."""

CRITERE = critere_de(ALPHA_CAMPAGNE_1)
"""Le critere tel que la passe le publierait a cet alpha. Il n'est plus une
CONSTANTE depuis l'amendement de SP9 : la porte de puissance depend de l'alpha
disponible au registre, donc du nombre de crans deja payes."""


@pytest.fixture(autouse=True)
def registre_de_passe(tmp_path, monkeypatch):
    """AUCUN test de ce fichier ne lit le registre REEL du depot.

    Le defaut d'`executer_la_passe` est le registre du depot — c'est le ruling, et
    c'est juste en production : l'alpha de la porte de puissance est le prix qu'une
    campagne paierait aujourd'hui. Mais un test qui l'emprunte fait dependre son
    verdict d'un fichier hors `git`, que le re-gel v2 va precisement allonger : le
    meme test rendrait deux resultats avant et apres un geste du controleur, et rien
    ne le dirait. Le defaut est donc REDIRIGE, ici et pour tout le fichier, vers un
    journal de `tmp_path` a DEUX lignes — le gel v1 et le re-gel v2 — dont
    `alpha_disponible` vaut exactement `ALPHA_CAMPAGNE_1`.
    """
    chemin = tmp_path / "registre_de_passe.jsonl"
    registre = Registre(chemin)
    for numero in range(2):
        registre.enregistrer(f"h{numero}", 0.0, "gel", "sha", "donnees")
    assert registre.alpha_disponible() == ALPHA_CAMPAGNE_1
    monkeypatch.setattr(mesurer_signaux, "REGISTRE", chemin)
    return registre


def livrables(sortie: Path, extension: str) -> list[Path]:
    """Les livrables ecrits sous `sortie`, par ordre de numero de passe."""
    return sorted(Path(sortie).glob(f"signaux_candidats_*.{extension}"))


def livrable(sortie: Path, extension: str) -> Path:
    """L'unique livrable d'une passe. Leve si la passe en a ecrit zero ou deux."""
    trouves = livrables(sortie, extension)
    assert len(trouves) == 1, f"une passe ecrit UN livrable, trouve {[p.name for p in trouves]}"
    return trouves[0]


def marche_et_fold(tmp_path, paires: int = PAIRES_DE_LA_PASSE) -> tuple:
    """Le marche synthetique de `test_campagne`, sur un fold REEL de 66 j de train.

    Le marche s'arrete a `train_fin` : la fenetre de test reelle du fold n'a pas
    une bougie. Rend (racine des klines, fold reel, paires stockees).
    """
    preparer_marche(tmp_path, paires=paires, n_bougies=TRAIN_JOURS * 1440)
    train_fin = TRAIN_JOURS * JOUR_MS
    fold = Fold(0, 0, train_fin, train_fin + JOUR_MS, train_fin + 31 * JOUR_MS)
    return tmp_path / "klines", fold, [f"P{k:02d}/USDT" for k in range(paires)]


def marche_et_folds_glissants(tmp_path, paires: int = PAIRES_DE_LA_PASSE) -> tuple:
    """DEUX folds reels produits par `decouper` lui-meme, trains chevauchants.

    Calendrier comprime — train 66 j (le minimum qui fasse tirer le jeu), test 1 j,
    glissement 1 j, reserve 1 j — mais c'est la MEME fonction que la campagne
    utilisera, avec le MEME chevauchement de trains que tout glissement inferieur
    a la longueur du train produit. Le marche s'arrete au `train_fin` du DERNIER
    fold : aucune fenetre de test reelle n'existe.
    """
    folds = decouper(0, 70 * JOUR_MS, max(v.horizon_ms for v in VARIANTES),
                     train_jours=TRAIN_JOURS, test_jours=1, glissement_jours=1,
                     reserve_jours=1)
    assert len(folds) == 2, f"la fixture doit rendre 2 folds glissants, pas {len(folds)}"
    preparer_marche(tmp_path, paires=paires, n_bougies=(TRAIN_JOURS + 1) * 1440)
    return tmp_path / "klines", folds


def ajouter_paire(racine: Path, pair: str, debut_ms: int, minutes: int, graine: int) -> None:
    """Une paire cotee depuis PEU : ses bougies commencent tard dans la fenetre de
    seuils, donc `seuil_spike` n'a pas ses 1000 rendements 30 min. C'est le cas reel
    qui a tue la passe au premier contact (`BERA/USDT` : 722 < 1000)."""
    KlineStore(Path(racine)).ecrire(pair, [
        Candle(debut_ms + b.open_time_ms, b.open, b.high, b.low, b.close, b.volume)
        for b in bougies_de_marche(minutes, graine)])


def mesure(edges: list[float], pnl_par_jour: dict, n_trades: int,
           trades_par_paire: dict[str, int], jours_avec_trade: int, ts_max=None,
           n_fin_de_fold: int = 0) -> dict:
    """Une mesure de couple SIMULEE, avec toutes ses cles.

    `agreger` exige la decomposition (`trades_par_paire`, `jours_avec_trade`,
    `n_fin_de_fold`) au meme titre que les edges : une cle absente doit lever,
    jamais etre comblee par un zero qui se lirait ensuite comme « ce couple n'a
    trade qu'une paire » ou « rien n'a ete censure ».
    """
    return {"edges": edges, "pnl_par_jour": pnl_par_jour, "n_trades": n_trades,
            "trades_par_paire": trades_par_paire, "jours_avec_trade": jours_avec_trade,
            "ts_max": ts_max, "n_fin_de_fold": n_fin_de_fold,
            "censure": n_fin_de_fold / n_trades if n_trades else 0.0}


def test_le_pseudo_fold_vit_entierement_dans_le_train():
    f = Fold(3, 0, 90 * JOUR_MS, 91 * JOUR_MS, 121 * JOUR_MS)
    p = pseudo_fold(f)
    assert p.index == f.index
    assert p.train_debut_ms == f.train_debut_ms
    assert p.train_fin_ms == f.train_debut_ms + 60 * JOUR_MS
    assert p.test_debut_ms == f.train_debut_ms + 61 * JOUR_MS       # purge d'1 jour
    assert p.test_fin_ms == f.train_fin_ms
    assert p.test_fin_ms <= f.train_fin_ms                           # JAMAIS le test reel


def test_un_train_trop_court_pour_la_geometrie_leve():
    f = Fold(0, 0, 45 * JOUR_MS, 46 * JOUR_MS, 76 * JOUR_MS)
    with pytest.raises(ValueError, match="train"):
        pseudo_fold(f)


def test_l_agregation_pondere_par_le_nombre_de_trades():
    lignes = agreger({
        ("s", "v", 0): mesure([1.0, 1.0], {0: 0.02}, 2, {"P00/USDT": 2}, 1),
        ("s", "v", 1): mesure([4.0], {1: 0.04}, 1, {"P01/USDT": 1}, 1),
    })
    ligne = next(x for x in lignes if x["signal"] == "s" and x["variante"] == "v")
    assert ligne["edge_net_par_trade"] == pytest.approx(2.0)      # (1+1+4)/3
    assert ligne["mediane_trades_par_fold"] == pytest.approx(1.5)
    assert ligne["concentration"] == pytest.approx(0.04 / 0.06)


def test_deux_folds_au_meme_numero_de_jour_ne_s_ecrasent_pas():
    """La concentration porte sur les jours de TOUS les folds, pas sur un dict
    fusionne : deux folds dont un jour porte la meme cle donneraient sinon une
    concentration de 1.0 la ou la charge est parfaitement partagee."""
    lignes = agreger({
        ("s", "v", 0): mesure([1.0], {7: 0.05}, 1, {"P00/USDT": 1}, 1),
        ("s", "v", 1): mesure([1.0], {7: 0.05}, 1, {"P00/USDT": 1}, 1),
    })
    assert lignes[0]["concentration"] == pytest.approx(0.5)


def test_une_ligne_sans_trade_reste_au_tableau_mais_jamais_au_choix():
    """« Un fold sans trade est un resultat » : la ligne est CONSIGNEE, avec un
    edge qui n'existe pas plutot qu'un zero qui se comparerait a la barre."""
    lignes = agreger({("muet", "v", 0): mesure([], {}, 0, {}, 0)})
    assert lignes[0]["signal"] == "muet" and lignes[0]["n_trades_total"] == 0
    assert lignes[0]["edge_net_par_trade"] is None
    assert lignes[0]["concentration"] == 0.0
    assert gagnant(lignes, ALPHA_CAMPAGNE_1) is None


def couple_mesure(signal: str, edge: float | None, sigma: float | None = 1.0, n: int = 63,
                  concentration: float = 0.10, variante: str = "v1",
                  mediane: float = 40.0) -> dict:
    """Une ligne d'agregat reduite a ce que la porte LIT.

    `mediane_trades_par_fold` y figure toujours — la passe la MESURE encore et
    l'imprime — mais l'amendement de SP9 l'a retiree du critere : elle vaut 40 par
    defaut ici precisement pour qu'aucun test de la porte ne puisse dependre d'elle
    sans le dire. Ce qui decide desormais, c'est `sigma_edges` et `n_trades_total`,
    d'ou sort l'effet minimal detectable oppose a l'edge.
    """
    return {"signal": signal, "variante": variante, "edge_net_par_trade": edge,
            "sigma_edges": sigma, "n_trades_total": n,
            "mediane_trades_par_fold": mediane, "concentration": concentration}


def test_le_gagnant_respecte_les_trois_criteres_ou_n_existe_pas():
    lignes = [
        couple_mesure("a", 0.9),
        # edge plus haut, mais l'effet detectable a ce sigma vaut 2,88 : la
        # campagne ne pourrait pas voir cet edge-la. Sous l'ancienne barre, ce
        # couple etait RECALE pour une raison differente (« trop peu de trades »).
        couple_mesure("b", 1.5, sigma=6.4),
        couple_mesure("c", 1.2, concentration=0.35),      # trop concentre
    ]
    g = gagnant(lignes, ALPHA_CAMPAGNE_1)
    assert g["signal"] == "a"                    # le seul dont le meilleur couple passe TOUT
    assert gagnant([couple_mesure("a", 0.3)], ALPHA_CAMPAGNE_1) is None


def test_le_meilleur_couple_d_un_signal_est_celui_qui_le_represente():
    """Le critere porte sur le SIGNAL par son MEILLEUR couple : un couple faible
    du meme signal ne le disqualifie pas, et un couple fort d'un signal recale
    ne le repeche pas."""
    lignes = [
        couple_mesure("a", 0.1, variante="faible"),
        couple_mesure("a", 0.8, variante="forte"),
        couple_mesure("b", 2.0, variante="forte", concentration=0.90),
    ]
    g = gagnant(lignes, ALPHA_CAMPAGNE_1)
    assert (g["signal"], g["variante"]) == ("a", "forte")


def test_le_gagnant_est_deterministe_en_cas_d_egalite():
    """Aucun depart au hasard ni a l'ordre d'insertion : a edge egal, le nom
    tranche, et deux passes identiques rendent le meme verdict."""
    lignes = [couple_mesure("z", 1.0, variante="v"), couple_mesure("a", 1.0, variante="v")]
    assert gagnant(lignes, ALPHA_CAMPAGNE_1)["signal"] == "a"
    assert gagnant(list(reversed(lignes)), ALPHA_CAMPAGNE_1)["signal"] == "a"


# --------------------------------------------------------------------------
# SP9 — L'AMENDEMENT PRE-ENREGISTRE. La barre de frequence (« mediane >= 30
# trades/fold ») est REMPLACEE par sa raison d'etre : la puissance. Le diff de
# ces tests EST le pre-enregistrement — les epinglages de la barre 30 ont ete
# retires ici et remplaces, avant la seule mesure qui compte (la campagne).
# --------------------------------------------------------------------------


def test_l_amendement_remplace_la_barre_de_frequence_par_la_puissance():
    """La porte amendee : `EMD(stdev(edges du couple), n, alpha) <= edge`.

    L'ancienne constante n'existe PLUS. La laisser vivre a cote de la porte
    amendee laisserait croire qu'une des deux barres s'applique encore, et un
    lecteur du tableau ne saurait pas laquelle a recale quoi.

    Le cas construit est celui de la cellule vedette de l'exploratoire, aux
    ordres de grandeur mesures : sigma 6,4 %/trade, n = 63, alpha de campagne
    0,00625 — l'effet detectable vaut 2,88 %/trade. Un edge de 3,0 le franchit
    (la campagne PEUT voir cet edge-la) ; un edge de 0,6 ne le franchit pas, et
    ce n'est pas une absence d'edge, c'est une absence de puissance.
    """
    assert not hasattr(mesurer_signaux, "TRADES_MINIMUM_MEDIAN")
    emd = effet_minimal_detectable(6.4, 63, ALPHA_CAMPAGNE_1)
    assert 2.88 < emd < 2.89, emd
    assert mesurer_signaux.passe_le_critere(
        couple_mesure("s", 3.0, sigma=6.4), ALPHA_CAMPAGNE_1)
    assert not mesurer_signaux.passe_le_critere(
        couple_mesure("s", 0.6, sigma=6.4), ALPHA_CAMPAGNE_1)
    # La mediane de trades ne decide PLUS rien : a 1 trade par fold de mediane,
    # un couple assez puissant passe. C'est exactement l'amendement, et c'est
    # exactement ce que l'ancienne barre interdisait.
    assert mesurer_signaux.passe_le_critere(
        couple_mesure("s", 3.0, sigma=6.4, mediane=1.0), ALPHA_CAMPAGNE_1)
    # Les deux AUTRES barres ne bougent pas : edge >= 0,5 et concentration <= 0,20.
    assert not mesurer_signaux.passe_le_critere(couple_mesure("s", 0.49), ALPHA_CAMPAGNE_1)
    assert not mesurer_signaux.passe_le_critere(
        couple_mesure("s", 3.0, concentration=0.21), ALPHA_CAMPAGNE_1)


PHRASES_DU_PRE_ENREGISTREMENT = (
    "première retouche d'un critère gelé",
    "pré-enregistré",
    "la campagne garde TOUTES ses barres intactes",
)
"""Le §2 de la spec SP9, verbatim. Il vit dans le docstring de la porte amendee
parce qu'un amendement qui ne dit pas qu'il en est un se relit, six mois plus
tard, comme un reglage."""


def test_l_amendement_porte_son_pre_enregistrement():
    """Le risque post-hoc est ECRIT dans le code qui le prend.

    La spec l'exige au mot pres : « Ce paragraphe est reproduit dans le code
    (docstring de la porte amendée) ». Retirer l'aveu ne casserait rien
    d'observable — la porte calculerait le meme EMD, la passe rendrait le meme
    tableau — et c'est precisement la mutation que ce test existe pour mordre.
    """
    doc = mesurer_signaux.passe_le_critere.__doc__
    assert doc is not None
    for phrase in PHRASES_DU_PRE_ENREGISTREMENT:
        assert phrase in doc, f"le pre-enregistrement a perdu : {phrase!r}"
    # L'aveu porte aussi sur ce qu'il ne fait PAS : les barres de la campagne.
    assert "0/N" in doc and "n'aura excusé aucun verdict" in doc


def test_alpha_vient_du_registre_au_moment_de_la_passe(tmp_path):
    """Alpha n'est pas un litteral : c'est le prix courant d'un verdict.

    Chaque ligne du registre — gels compris — divise le budget par deux. Une
    porte qui coderait 0,0125 en dur continuerait de juger au prix d'AVANT le
    re-gel, c'est-a-dire declarerait mesurable un edge que la campagne ne pourra
    plus voir. Le couple construit ici bascule EXACTEMENT entre les deux alphas :
    EMD 2,945 a 1 ligne de registre, 3,154 a 2 lignes, pour un edge de 3,0.
    """
    chemin = tmp_path / "registre.jsonl"
    registre = Registre(chemin)
    registre.enregistrer("h0", 0.025, "gel", "sha", "donnees")
    assert registre.alpha_disponible() == 0.0125
    couple = couple_mesure("s", 3.0, sigma=7.0)
    assert mesurer_signaux.passe_le_critere(couple, registre.alpha_disponible())

    registre.enregistrer("h1", 0.0125, "gel", "sha", "donnees")
    assert registre.alpha_disponible() == ALPHA_CAMPAGNE_1
    assert not mesurer_signaux.passe_le_critere(couple, registre.alpha_disponible())


def test_la_passe_lit_l_alpha_du_registre_qu_on_lui_donne(tmp_path):
    """Le cablage, de bout en bout : l'alpha imprime au livrable est celui du
    registre passe a la passe, et le critere publie le porte."""
    racine, fold, _paires = marche_et_fold(tmp_path)
    registre = Registre(tmp_path / "registre.jsonl")
    registre.enregistrer("h0", 0.025, "gel", "sha", "donnees")
    registre.enregistrer("h1", 0.0125, "gel", "sha", "donnees")
    executer_la_passe(racine, [fold], VARIANTES, tmp_path / "out", IDENTITE,
                      registre=registre)
    document = json.loads(livrable(tmp_path / "out", "json").read_text())
    assert document["critere"] == critere_de(ALPHA_CAMPAGNE_1)
    assert document["critere"]["alpha"] == ALPHA_CAMPAGNE_1
    assert f"alpha = {ALPHA_CAMPAGNE_1}" in livrable(tmp_path / "out", "md").read_text()


def test_moins_de_deux_edges_rend_la_puissance_incalculable_et_recale():
    """`stdev` exige deux observations : sous ce seuil, il n'y a pas de sigma.

    Un sigma de repli — 0, ou celui d'un autre couple, ou celui du gel — ferait
    passer pour mesuree une puissance que personne n'a mesuree. Le couple est
    RECALE, et le tableau dit pourquoi. Un sigma nul (tous les edges egaux)
    tombe sous la meme regle : ce n'est pas une variance de zero, c'est un
    echantillon qui n'en porte pas.
    """
    for sigma, n in ((None, 1), (None, 0), (0.0, 63)):
        couple = couple_mesure("s", 3.0, sigma=sigma, n=n)
        assert mesurer_signaux.effet_detectable(couple, ALPHA_CAMPAGNE_1) is None
        assert not mesurer_signaux.passe_le_critere(couple, ALPHA_CAMPAGNE_1)
    assert gagnant([couple_mesure("s", 3.0, sigma=None, n=1)], ALPHA_CAMPAGNE_1) is None


def test_un_registre_VIDE_ou_ABSENT_arrete_la_porte_de_puissance(tmp_path):
    """Le sens de l'ecart n'est PAS toujours durcissant : un registre perdu OUVRE.

    `Registre.campagnes()` rend une liste vide quand le fichier manque, sans lever,
    et `alpha_disponible` rendrait alors 0,025 — la barre la plus lache du projet.
    Le couple construit ici le montre : sigma 8,0 / n 64 donne un EMD de 3,083 a
    registre perdu, 3,339 a une ligne, 3,576 a deux. Un edge de 3,2 PASSERAIT sur le
    journal perdu et manque la porte dans les deux cas reels. Meme esprit que la
    garde du lanceur : sans declaration prealable, il n'existe pas d'alpha a opposer.
    """
    perdu = couple_mesure("s", 3.2, sigma=8.0, n=64)
    assert mesurer_signaux.passe_le_critere(perdu, 0.025), "le cas n'est pas ouvrant"
    assert not mesurer_signaux.passe_le_critere(perdu, 0.0125)
    assert not mesurer_signaux.passe_le_critere(perdu, ALPHA_CAMPAGNE_1)

    absent = Registre(tmp_path / "jamais_ecrit.jsonl")
    assert absent.campagnes() == [] and absent.alpha_disponible() == 0.025
    with pytest.raises(ValueError, match="aucune ligne au registre"):
        mesurer_signaux.alpha_de_la_porte(absent)
    vide = tmp_path / "vide.jsonl"
    vide.write_text("")
    with pytest.raises(ValueError, match="aucune ligne au registre"):
        mesurer_signaux.alpha_de_la_porte(Registre(vide))


def test_la_passe_refuse_de_tourner_sur_un_registre_perdu(tmp_path):
    """La garde tombe AVANT toute mesure et n'ecrit aucun livrable : un tableau
    produit sur un alpha de repli se relirait plus tard comme une mesure valide.

    Le marche n'est meme pas prepare : si la garde tombait plus tard, la passe
    mourrait au chargement des klines — une autre erreur, un autre message."""
    fold = Fold(0, 0, TRAIN_JOURS * JOUR_MS, TRAIN_JOURS * JOUR_MS + JOUR_MS,
                TRAIN_JOURS * JOUR_MS + 31 * JOUR_MS)
    with pytest.raises(ValueError, match="aucune ligne au registre"):
        executer_la_passe(tmp_path / "klines", [fold], VARIANTES, tmp_path / "out", IDENTITE,
                          registre=Registre(tmp_path / "jamais_ecrit.jsonl"))
    assert livrables(tmp_path / "out", "md") == []
    assert livrables(tmp_path / "out", "json") == []


def test_la_cli_rend_une_garde_sur_un_registre_perdu(tmp_path, monkeypatch):
    """Code 2, jamais 1 : un journal absent n'est pas « aucun signal ne passe »."""
    monkeypatch.setattr(mesurer_signaux, "charger_grille", lambda _c: _grille_factice())
    argv = ["--klines", str(tmp_path / "klines"), "--sortie", str(tmp_path / "out"),
            "--grille", str(tmp_path / "g.json"), "--debut-ms", "0",
            "--fin-ms", str(400 * JOUR_MS),
            "--registre", str(tmp_path / "jamais_ecrit.jsonl")]
    assert mesurer_signaux.main(argv) == CODE_GARDE


def test_le_sigma_du_couple_est_l_ecart_type_D_ECHANTILLON_de_ses_edges():
    """n-1, jamais n. La difference n'est pas cosmetique a petit n : sur les 63
    trades de la cellule vedette, l'ecart-type de population sous-estime celui
    d'echantillon de 0,8 %, donc sous-estime l'EMD — du cote qui fait PASSER.

    Le sigma est celui du COUPLE, mesure par la passe elle-meme, et non le sigma
    de variante scelle au gel : celui-la melange toutes les entrees mecaniques
    d'un balayage, pas les trades qu'un signal a reellement pris.
    """
    edges = [1.0, 2.0, 4.0, 8.0]
    lignes = agreger({("s", "v", 0): mesure(edges, {0: 0.02}, len(edges),
                                            {"P00/USDT": len(edges)}, 1)})
    assert lignes[0]["sigma_edges"] == statistics.stdev(edges)
    assert lignes[0]["sigma_edges"] != statistics.pstdev(edges)
    assert lignes[0]["sigma_edges"] != statistics.variance(edges)


def test_un_couple_sans_deux_edges_n_a_pas_de_sigma_au_tableau():
    """L'absence est ECRITE `None`, jamais comblee : une cellule muette et une
    cellule d'un seul trade n'ont pas d'ecart-type, et le tableau l'imprime."""
    lignes = agreger({
        ("muet", "v", 0): mesure([], {}, 0, {}, 0),
        ("unique", "v", 0): mesure([3.0], {0: 0.03}, 1, {"P00/USDT": 1}, 1),
    })
    assert {x["signal"]: x["sigma_edges"] for x in lignes} == {"muet": None, "unique": None}


def test_la_passe_de_bout_en_bout_sur_marche_synthetique(tmp_path):
    """Mini bout-en-bout : klines synthetiques via la fixture de test_campagne,
    1 fold, 2 variantes factices, les six signaux du jeu — le tableau sort, le
    JSON porte le sha, et AUCUN horodatage consomme n'atteint le test reel."""
    racine, fold, _paires = marche_et_fold(tmp_path)
    sortie = tmp_path / "out"
    resultat = executer_la_passe(racine, [fold], VARIANTES, sortie, IDENTITE)
    assert livrable(sortie, "md").exists()
    assert livrable(sortie, "json").exists()
    # etancheite : le max des ts de sortie de TOUS les ledgers < train_fin du fold reel
    assert resultat["ts_max_consomme"] < fold.train_fin_ms

    document = json.loads(livrable(sortie, "json").read_text())
    assert document["sha_git"] and len(document["sha_git"]) == 40
    assert document["ts_max_consomme"] == resultat["ts_max_consomme"]
    assert document["lignes"] == resultat["lignes"]
    assert document["etancheite_par_fold"] == [
        {"fold": 0, "ts_max": resultat["ts_max_consomme"],
         "train_fin_ms": fold.train_fin_ms,
         "marge_jours": (fold.train_fin_ms - resultat["ts_max_consomme"]) / JOUR_MS}]
    tableau = livrable(sortie, "md").read_text()
    assert document["sha_git"] in tableau
    assert str(fold.train_fin_ms) in tableau


def test_la_passe_rend_toujours_tous_les_signaux_du_jeu(tmp_path):
    """Les controles miroirs sont OBLIGATOIRES : chaque `fort_L` sort du tableau
    meme muet, sinon « faible_L gagne » ne serait plus qu'une affirmation sans son
    refutateur. Un couple par (signal, variante), jamais moins."""
    racine, fold, _paires = marche_et_fold(tmp_path)
    resultat = executer_la_passe(racine, [fold], VARIANTES, tmp_path / "out", IDENTITE)
    couples = {(x["signal"], x["variante"]) for x in resultat["lignes"]}
    assert couples == {(nom, v.nom) for nom in SIGNAUX_PASSE for v in VARIANTES}
    tableau = livrable(tmp_path / "out", "md").read_text()
    assert all(nom in tableau for nom in SIGNAUX_PASSE)


def test_les_six_signaux_transversaux_TIRENT_REELLEMENT_sur_la_fixture(tmp_path):
    """La fixture doit faire TIRER le jeu, pas seulement le traverser.

    Un bout-en-bout sans un seul trade ne verifierait que la plomberie — c'est le
    defaut que la passe n°2 avait corrige en allongeant le train a 66 jours. Pour
    des signaux RELATIFS le risque change de nature : ce n'est plus la duree qui
    manque, c'est la DISPERSION. Sur un marche ou toutes les paires bougeraient
    ensemble, les six rangs ne se departageraient que par egalites, l'ordre de
    l'univers deciderait tout, et les six signaux rendraient le meme tableau.

    `bougies_de_marche` tire une graine par paire : six marches aleatoires
    independants, donc des rendements glissants qui divergent. Ce test est la
    mesure de cette hypothese, et non son affirmation.
    """
    racine, fold, _paires = marche_et_fold(tmp_path)
    resultat = executer_la_passe(racine, [fold], VARIANTES, tmp_path / "out", IDENTITE)
    trades = {nom: sum(x["n_trades_total"] for x in resultat["lignes"] if x["signal"] == nom)
              for nom in SIGNAUX_PASSE}
    muets = sorted(nom for nom, n in trades.items() if n == 0)
    assert not muets, f"fixture trop plate : {muets} n'ouvrent rien ({trades})"
    # Et les six ne rendent pas TOUS le meme compte : sans dispersion, un
    # classement par egalites ferait de `faible_5` et `fort_5` des jumeaux.
    assert len(set(trades.values())) > 1, f"les six comptes sont identiques : {trades}"


def test_le_json_porte_la_decomposition_et_elle_redonne_l_agregat(tmp_path):
    """L'artefact est auditable SANS re-calcul : chaque ligne porte sa
    decomposition par fold, par paire et en jours de marche.

    Le defaut mesure : le tableau n'ecrivait que sept scalaires, et savoir si
    « 219 trades » venait de 219 tirages independants ou de 3 paires sur 30 jours
    exigeait de RE-EXECUTER un fold entier. Les identites verifiees ici sont
    exactement celles qui rendaient ce re-calcul necessaire — somme des n_trades
    par fold, somme des trades par paire, et la moyenne ponderee des edges de fold
    qui redonne l'edge agrege compare a la barre.
    """
    racine, fold, paires = marche_et_fold(tmp_path)
    resultat = executer_la_passe(racine, [fold], VARIANTES, tmp_path / "out", IDENTITE)
    document = json.loads(livrable(tmp_path / "out", "json").read_text())
    assert document["lignes"] == resultat["lignes"]

    actives = [x for x in document["lignes"] if x["n_trades_total"] > 0]
    assert actives, "sans une seule ligne active, l'identite porterait sur du vide"
    for ligne in document["lignes"]:
        folds = ligne["par_fold"]
        assert [f["fold"] for f in folds] == sorted(f["fold"] for f in folds)
        assert len(folds) == ligne["n_folds"]
        assert sum(f["n_trades"] for f in folds) == ligne["n_trades_total"]
        assert sum(ligne["trades_par_paire"].values()) == ligne["n_trades_total"]
        assert set(ligne["trades_par_paire"]) <= set(paires)
        assert ligne["jours_avec_trade"] == sum(f["jours_avec_trade"] for f in folds)
        if ligne["n_trades_total"] == 0:
            assert ligne["edge_net_par_trade"] is None and ligne["jours_avec_trade"] == 0
            continue
        # La moyenne des moyennes de fold, PONDEREE par n_trades, est l'agregat.
        somme = sum(f["edge_net_par_trade"] * f["n_trades"]
                    for f in folds if f["edge_net_par_trade"] is not None)
        assert somme / ligne["n_trades_total"] == pytest.approx(ligne["edge_net_par_trade"])


def test_la_decomposition_dit_sur_combien_de_paires_repose_un_agregat(tmp_path):
    """La question que la revue n'a pu trancher qu'en rejouant un fold : les
    trades d'une cellule sont-ils etales sur l'univers, ou epingles sur quelques
    paires ? Le compte par paire y repond depuis le seul artefact."""
    racine, fold, paires = marche_et_fold(tmp_path)
    resultat = executer_la_passe(racine, [fold], VARIANTES, tmp_path / "out", IDENTITE)
    active = max(resultat["lignes"], key=lambda x: x["n_trades_total"])
    assert active["n_trades_total"] > 0, "la fixture doit produire au moins un trade"
    assert active["trades_par_paire"], "un couple qui trade nomme les paires qu'il a tradees"
    assert list(active["trades_par_paire"]) == sorted(active["trades_par_paire"])
    assert 1 <= len(active["trades_par_paire"]) <= len(paires)
    assert active["jours_avec_trade"] >= 1


def test_la_passe_ne_lit_jamais_le_test_reel_du_fold(tmp_path):
    """La geometrie tient meme quand la fenetre de test reelle n'existe PAS.

    Le marche s'arrete a `train_fin` : une passe qui deborderait sur le test
    reel leverait au chargement du marche. Le succes est la preuve.
    """
    racine, fold, _paires = marche_et_fold(tmp_path)
    pseudo = pseudo_fold(fold)
    assert pseudo.test_fin_ms == fold.train_fin_ms
    resultat = executer_la_passe(racine, [fold], VARIANTES, tmp_path / "out", IDENTITE)
    assert resultat["ts_max_consomme"] < pseudo.test_fin_ms


def test_l_abstention_est_consignee_avec_ses_chiffres(tmp_path):
    """Un « non » dont on ne peut pas relire de combien il a manque n'est pas
    une mesure : le tableau nomme le meilleur couple de CHAQUE signal et ses
    trois chiffres, y compris ceux des signaux muets."""
    racine, fold, _paires = marche_et_fold(tmp_path)
    resultat = executer_la_passe(racine, [fold], VARIANTES, tmp_path / "out", IDENTITE)
    assert resultat["gagnant"] is None, "la fixture doit produire une abstention"
    tableau = livrable(tmp_path / "out", "md").read_text()
    assert "ABSTENTION" in tableau
    for signal in SIGNAUX_PASSE:
        couple = mesurer_signaux.meilleur_couple(resultat["lignes"], signal)
        if couple is None:
            assert f"`{signal}` : muet" in tableau
        else:
            assert repr(couple["edge_net_par_trade"]) in tableau


SIGMA_RECONSTITUE = 2.5
"""L'ecart-type des edges de la cellule reelle n'a JAMAIS ete publie : la passe qui
l'a produite ne le mesurait pas — c'est l'amendement de SP9 qui l'introduit. La
valeur ci-dessous est donc une reconstitution DECLAREE comme telle, du meme ordre
que les sigma de variante scelles au gel v1 (1,375). Elle sert a exercer
l'imputation de la porte de puissance, jamais a documenter la cellule."""

CELLULE_REELLE = {
    "signal": "creux_de_marche", "variante": "12h-tp8-1c1",
    "edge_net_par_trade": 0.31103769858419605,
    "mediane_trades_par_fold": 14, "concentration": 0.09061871961445628,
    # La passe qui a produit cette cellule ne mesurait pas encore la censure : la
    # colonne est ABSENTE de ce qu'elle a publie, donc `None` — « — » au tableau —
    # et non un zero qui se lirait comme « aucun trade coupe en fin de fold ».
    "censure": None,
    "n_trades_total": 219, "n_folds": 15, "jours_avec_trade": 30,
    "sigma_edges": SIGMA_RECONSTITUE,
    "edge_minimal_detectable": effet_minimal_detectable(
        SIGMA_RECONSTITUE, 219, ALPHA_CAMPAGNE_1),
    "trades_par_paire": {}, "par_fold": [],
}
"""La seule cellule positive de la passe REELLE, avec ses chiffres exacts. Le
compte rendu de la branche l'a dite « recalee uniquement sur la frequence » : elle
manque DEUX barres sur trois, et c'est ce que le verdict doit imprimer. Sous
l'amendement de SP9 la seconde barre manquee a CHANGE DE NOM sans changer de
verdict — ce n'est plus la frequence, c'est la puissance qu'elle approximait."""


PREAMBULE = mesurer_signaux.preambule_de_selection(
    len(SIGNAUX_PASSE) * len(VARIANTES))
"""L'aveu de selection tel que la passe le calcule : `rendre` le RECOIT, il ne le
decide pas — le test appelle donc le rendu avec le meme texte que la passe."""

PROVENANCE = {"debut_ms": 0, "fin_ms": 400 * JOUR_MS, "hash_gel": "c184ee9ac8ac792e",
              "exploratoire": False, "sha_git": "0" * 40, "arbre_propre": True}
"""La provenance telle qu'`ecrire` la construit — `asdict(identite)` plus le code.
`exploratoire` en fait partie : l'omettre ferait LEVER le rendu, et c'est voulu —
un tableau dont on ne sait pas s'il arme quelque chose ne doit pas s'ecrire."""


def _resultat_nu(lignes: list[dict]) -> dict:
    return {"lignes": lignes, "gagnant": None, "ts_max_consomme": 1,
            "etancheite_par_fold": [{"fold": 0, "ts_max": 1, "train_fin_ms": 2,
                                     "marge_jours": 0.0}],
            "paires_ecartees_par_fold": [{"fold": 0, "ecartees": []}]}


def test_le_verdict_impute_nommement_chaque_barre_manquee_avec_son_ecart():
    """Les trois chiffres etaient la, l'imputation ne l'etait pas.

    Sur la cellule REELLE, le verdict doit nommer DEUX criteres echoues, avec
    l'ecart exact et sans arrondi : c'est le contre-exemple du recit « recale
    uniquement sur la frequence », qui invitait a chercher des trades alors que
    l'edge est a 62 % de sa barre.
    """
    texte = rendre(_resultat_nu([CELLULE_REELLE]), mesurer_signaux.GEOMETRIE, CRITERE,
                   {"creux_de_marche": CELLULE_REELLE}, PROVENANCE, PREAMBULE)
    assert "echoue sur 2 critere(s)" in texte
    assert "edge 0.31103769858419605 < 0.5 : manque 0.18896230141580395 pt" in texte
    # La seconde barre est la PUISSANCE depuis l'amendement de SP9, et l'ecart est
    # chiffre comme les autres : « EMD x > edge y », sans arrondi.
    emd = CELLULE_REELLE["edge_minimal_detectable"]
    assert f"puissance : EMD {emd!r} > edge 0.31103769858419605" in texte
    assert "mediane" not in texte.split("echoue sur 2 critere(s) :")[1]
    # La concentration est la seule barre TENUE : elle est chiffree, jamais imputee.
    imputation = texte.split("echoue sur 2 critere(s) :")[1]
    assert "concentration" not in imputation


def test_le_verdict_impute_aussi_la_concentration_quand_elle_deborde():
    """Le troisieme critere s'impute dans l'autre sens : un PLAFOND depasse, pas
    un plancher manque. Sans ce cas, la barre de concentration ne serait jamais
    exercee par le rendu — elle ne l'a jamais ete par la passe reelle (max 0,0969)."""
    trop_concentre = {**CELLULE_REELLE, "edge_net_par_trade": 0.9,
                      "mediane_trades_par_fold": 40, "concentration": 0.35}
    texte = rendre(_resultat_nu([trop_concentre]), mesurer_signaux.GEOMETRIE, CRITERE,
                   {"creux_de_marche": trop_concentre}, PROVENANCE, PREAMBULE)
    assert "echoue sur 1 critere(s)" in texte
    assert "concentration 0.35 > 0.2 : depasse de " in texte


def test_l_imputation_du_verdict_est_ecrite_par_la_passe_reelle(tmp_path):
    """Bout-en-bout : le .md que la passe ecrit porte l'imputation, pas seulement
    le rendu appele a la main."""
    racine, fold, _paires = marche_et_fold(tmp_path)
    resultat = executer_la_passe(racine, [fold], VARIANTES, tmp_path / "out", IDENTITE)
    assert resultat["gagnant"] is None, "la fixture doit produire une abstention"
    verdict = livrable(tmp_path / "out", "md").read_text().split("## Verdict")[1]
    assert "echoue sur" in verdict
    assert "manque" in verdict


def test_un_fold_trop_court_arrete_la_passe_avant_toute_mesure(tmp_path):
    """Fail-closed : un fold dont le train n'accueille pas la geometrie n'est
    pas mesure « au mieux », il arrete la passe."""
    racine, _fold, _paires = marche_et_fold(tmp_path)
    court = Fold(0, 0, 30 * JOUR_MS, 31 * JOUR_MS, 61 * JOUR_MS)
    with pytest.raises(ValueError, match="train"):
        executer_la_passe(racine, [court], VARIANTES, tmp_path / "out", IDENTITE)


def univers_simule(monkeypatch, folds: list[Fold]) -> None:
    """Court-circuite le pre-filtre pour les tests qui SIMULENT des mesures : ils
    n'ont pas de marche, et c'est la garde d'aval qu'ils exercent."""
    monkeypatch.setattr(
        mesurer_signaux, "_univers_par_fold",
        lambda *_a, **_k: ({f.index: ["P00/USDT"] for f in folds},
                           [{"fold": f.index, "ecartees": []} for f in folds]))


def test_deux_folds_glissants_reels_passent_la_garde_et_produisent_le_tableau(tmp_path):
    """Le cas que `min(train_fin des folds)` tuait, et qui est POURTANT etanche.

    Sous folds glissants, le train du fold k commence plus tard : le jeu de son
    pseudo-fold depasse le `train_fin` du fold 0 des k = 1. Les trains se
    chevauchent par construction du glissement, et c'est legitime — l'invariant
    est que la mesure du fold k reste dans le train DU FOLD K. L'assertion
    centrale est la seconde : elle prouve que ce test exerce reellement le cas
    que l'ancienne garde globale rejetait, et non un cas trivialement etanche.
    """
    racine, folds = marche_et_folds_glissants(tmp_path)
    resultat = executer_la_passe(racine, folds, VARIANTES, tmp_path / "out", IDENTITE)

    preuves = {p["fold"]: p for p in resultat["etancheite_par_fold"]}
    assert sorted(preuves) == [f.index for f in folds]
    for fold in folds:
        assert preuves[fold.index]["train_fin_ms"] == fold.train_fin_ms
        assert preuves[fold.index]["ts_max"] < fold.train_fin_ms
    # Ce que l'ancienne garde globale refusait : le fold 1 consomme AU-DELA du
    # train du fold 0, sans jamais sortir du sien.
    assert preuves[1]["ts_max"] >= folds[0].train_fin_ms

    assert {x["n_folds"] for x in resultat["lignes"]} == {2}      # l'agregation multi-fold
    tableau = livrable(tmp_path / "out", "md").read_text()
    assert all(str(f.train_fin_ms) in tableau for f in folds)
    document = json.loads(livrable(tmp_path / "out", "json").read_text())
    assert document["etancheite_par_fold"] == resultat["etancheite_par_fold"]


def test_un_ts_hors_du_train_de_son_propre_fold_leve_en_nommant_le_fold(tmp_path, monkeypatch):
    """L'invariant est PAR FOLD, dans les deux sens : un ts du fold 1 au-dela du
    train du fold 0 est legitime, le meme ts au-dela du train DU FOLD 1 ne l'est
    pas — et la garde nomme le fold fautif, pas un chiffre global anonyme."""
    folds = [Fold(0, 0, 90 * JOUR_MS, 91 * JOUR_MS, 121 * JOUR_MS),
             Fold(1, 30 * JOUR_MS, 120 * JOUR_MS, 121 * JOUR_MS, 151 * JOUR_MS)]
    univers_simule(monkeypatch, folds)

    def couples(ts_du_fold_1: int) -> dict:
        return {(nom, VARIANTES[0].nom, k): mesure(
            [1.0], {k: 0.01}, 1, {"P00/USDT": 1}, 1,
            ts_max=89 * JOUR_MS if k == 0 else ts_du_fold_1)
            for nom in SIGNAUX_PASSE for k in (0, 1)}

    monkeypatch.setattr(mesurer_signaux, "_mesurer_les_signaux",
                        lambda *_a, **_k: couples(119 * JOUR_MS))
    resultat = executer_la_passe(tmp_path / "klines", folds, VARIANTES,
                                 tmp_path / "sain", IDENTITE)
    assert resultat["ts_max_consomme"] == 119 * JOUR_MS > folds[0].train_fin_ms

    monkeypatch.setattr(mesurer_signaux, "_mesurer_les_signaux",
                        lambda *_a, **_k: couples(120 * JOUR_MS))
    with pytest.raises(ValueError, match="etancheite rompue au fold 1"):
        executer_la_passe(tmp_path / "klines", folds, VARIANTES, tmp_path / "fuite", IDENTITE)
    assert livrables(tmp_path / "fuite", "md") == []


def test_la_passe_ne_laisse_que_son_tableau_derriere_elle(tmp_path):
    """Les bases de chaque couple sont rendues des leurs metriques extraites.

    La passe ne LIT jamais son journal — le ledger porte toutes ses metriques —
    et le retenir coutait ~172 Go projetes contre 50 Go de disque (tache 9). Ce
    que la retention garantissait est remplace par la reproductibilite : le
    determinisme est prouve par sha, re-executer regenere tout a l'identique.
    """
    racine, fold, _paires = marche_et_fold(tmp_path)
    executer_la_passe(racine, [fold], VARIANTES, tmp_path / "out", IDENTITE)
    restes = sorted(p.name for p in (tmp_path / "out" / "bases").iterdir())
    assert restes == [], f"la passe a laisse des bases derriere elle : {restes}"
    md, js = chemins_de_passe(tmp_path / "out", IDENTITE, 1)
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == sorted(
        ["bases", md.name, js.name])


def test_le_regime_de_capacite_est_nomme_servi_et_consigne(tmp_path, monkeypatch):
    """`k_max` valait 3 par le DEFAUT du moteur, jamais nomme par la passe, alors
    que `lancer_campagne` expose `--k-max` : rien ne liait le regime sous lequel
    les quatre signaux ont ete compares a celui sous lequel le gagnant serait arme.

    Il decide pourtant qui est trade — les paires sont servies dans l'ordre de
    volume et la capacite s'epuise au 3e creneau. La passe le passe desormais
    explicitement au moteur ET le consigne au tableau.
    """
    recu: dict = {}
    vrai_executer = mesurer_signaux.campagne.executer

    def espion(*args, **kwargs):
        recu["k_max"] = kwargs.get("k_max")
        return vrai_executer(*args, **kwargs)

    monkeypatch.setattr(mesurer_signaux.campagne, "executer", espion)
    racine, fold, _paires = marche_et_fold(tmp_path)
    executer_la_passe(racine, [fold], VARIANTES, tmp_path / "out", IDENTITE)

    assert recu["k_max"] == mesurer_signaux.K_MAX_PASSE == 3
    assert mesurer_signaux.GEOMETRIE["k_max"] == 3
    document = json.loads(livrable(tmp_path / "out", "json").read_text())
    assert document["geometrie"]["k_max"] == 3
    assert "k_max = 3" in livrable(tmp_path / "out", "md").read_text()


def test_le_B_des_signaux_transversaux_EST_le_k_max_de_la_passe(tmp_path, monkeypatch):
    """`bornes_selection` recu par la fabrique == `K_MAX_PASSE` == le `k_max`
    passe au moteur, a chaque couple.

    B est la CAPACITE du portefeuille : on elit autant de paires qu'on peut en
    tenir. Une constante locale de 3 cote fabrique se confondrait aujourd'hui
    avec `K_MAX_PASSE` et divergerait en silence le jour ou le regime de capacite
    de la passe changerait — la selection porterait alors sur un nombre de paires
    que le moteur ne peut pas detenir, ou l'inverse.
    """
    assert mesurer_signaux.K_MAX_PASSE == 3 == mesurer_signaux.GEOMETRIE["k_max"]
    recu: dict = {"bornes": [], "k_max": []}
    vraie_fabrique = mesurer_signaux.fabrique_du_fold
    vrai_executer = mesurer_signaux.campagne.executer

    def espion_fabrique(*args, **kwargs):
        recu["bornes"].append(args[6] if len(args) > 6 else kwargs["bornes_selection"])
        return vraie_fabrique(*args, **kwargs)

    def espion_moteur(*args, **kwargs):
        recu["k_max"].append(kwargs.get("k_max"))
        return vrai_executer(*args, **kwargs)

    # La constante est DEPLACEE, pas seulement lue : un `3` litteral au point
    # d'appel se confondrait avec elle tant qu'elle vaut 3, et la mutation
    # passerait sous un test qui comparerait les deux. 2 et non 4 : l'univers de
    # la fixture compte 6 paires, et `est_parmi` exige un effectif >= 2 x B.
    monkeypatch.setattr(mesurer_signaux, "K_MAX_PASSE", 2)
    monkeypatch.setattr(mesurer_signaux, "fabrique_du_fold", espion_fabrique)
    monkeypatch.setattr(mesurer_signaux.campagne, "executer", espion_moteur)
    racine, fold, _paires = marche_et_fold(tmp_path)
    executer_la_passe(racine, [fold], VARIANTES, tmp_path / "out", IDENTITE)

    assert recu["bornes"] == [2] * len(SIGNAUX_PASSE)
    assert recu["k_max"] == [2] * len(SIGNAUX_PASSE)


def test_le_tableau_annonce_la_fenetre_de_record_que_la_campagne_armera(tmp_path):
    """La passe mesurait R = 60 et la campagne armait R = 90, sans que le tableau
    ne le dise : le signal mesure n'etait pas le signal deployable. Les deux
    valeurs sont desormais la meme, et le tableau l'ecrit."""
    racine, fold, _paires = marche_et_fold(tmp_path)
    executer_la_passe(racine, [fold], VARIANTES, tmp_path / "out", IDENTITE)
    tableau = livrable(tmp_path / "out", "md").read_text()
    assert "Record d'indice : 60 jours — LA MEME fenetre que la campagne armerait" in tableau


def test_le_livrable_porte_sa_fenetre_sa_grille_et_son_code(tmp_path):
    """L'artefact ne consignait que le SHA du CODE — invariant a la grille, a la
    fenetre et aux donnees, alors que ce sont elles qui font le tableau.

    Le nom du fichier ET l'en-tete portent maintenant la fenetre declaree et le
    hash de gel ; le json les porte aussi, avec la proprete de l'arbre de travail
    a cote du SHA. Sans cela, deux passes sur des grilles differentes rendent des
    fichiers indiscernables — et `data/` n'est pas versionne.
    """
    racine, fold, _paires = marche_et_fold(tmp_path)
    executer_la_passe(racine, [fold], VARIANTES, tmp_path / "out", IDENTITE)

    chemin = livrable(tmp_path / "out", "md")
    assert chemin.name == f"signaux_candidats_0-{400 * JOUR_MS}_c184ee9a_p01.md"
    tableau = chemin.read_text()
    assert "--debut-ms 0" in tableau and f"--fin-ms {400 * JOUR_MS}" in tableau
    assert "hash_gel `c184ee9ac8ac792e`" in tableau
    assert "arbre de travail" in tableau

    document = json.loads(livrable(tmp_path / "out", "json").read_text())
    assert document["debut_ms"] == 0 and document["fin_ms"] == 400 * JOUR_MS
    assert document["hash_gel"] == "c184ee9ac8ac792e"
    assert len(document["sha_git"]) == 40
    assert document["arbre_propre"] in (True, False)


def test_une_seconde_passe_n_ecrase_pas_la_premiere_et_prend_le_numero_suivant(tmp_path):
    """Le defaut ferme : le tableau s'ecrivait sous un nom FIXE et le run suivant
    detruisait le precedent sans un mot. C'est le miroir exact de ce que
    `lancer_campagne._ecrire_le_rapport` avait deja ferme avec son numero.
    """
    racine, fold, _paires = marche_et_fold(tmp_path)
    executer_la_passe(racine, [fold], VARIANTES, tmp_path / "out", IDENTITE)
    premier = livrable(tmp_path / "out", "md")
    empreinte = premier.read_bytes()

    executer_la_passe(racine, [fold], VARIANTES, tmp_path / "out", IDENTITE)
    ecrits = livrables(tmp_path / "out", "md")
    assert [c.name for c in ecrits] == [
        f"signaux_candidats_0-{400 * JOUR_MS}_c184ee9a_p{n:02d}.md" for n in (1, 2)]
    assert premier.read_bytes() == empreinte, "la premiere passe a ete ecrasee"
    # Le NUMERO n'entre pas dans le contenu : le determinisme du §8 survit au
    # nom versionne — deux passes identiques rendent deux documents identiques.
    assert ecrits[1].read_bytes() == empreinte


def test_une_autre_grille_ou_une_autre_fenetre_ne_partage_pas_le_nom(tmp_path):
    """Une grille alternative proprement gelee passait la garde de `charger_grille`
    et ecrasait le tableau officiel en rendant un fichier indiscernable de lui.
    Le nom seul les separe desormais."""
    racine, fold, _paires = marche_et_fold(tmp_path)
    autre_grille = Identite(IDENTITE.debut_ms, IDENTITE.fin_ms, "da41ab6d63f14c15")
    autre_fenetre = Identite(IDENTITE.debut_ms + 1, IDENTITE.fin_ms, IDENTITE.hash_gel)
    for identite in (IDENTITE, autre_grille, autre_fenetre):
        executer_la_passe(racine, [fold], VARIANTES, tmp_path / "out", identite)
    assert len({c.name for c in livrables(tmp_path / "out", "md")}) == 3


def test_ecrire_refuse_d_ecraser_un_livrable_existant(tmp_path, monkeypatch):
    """La garde de dernier ressort : meme si le numero etait force sur un fichier
    deja ecrit, l'ecriture refuse au lieu de detruire le seul exemplaire."""
    racine, fold, _paires = marche_et_fold(tmp_path)
    executer_la_passe(racine, [fold], VARIANTES, tmp_path / "out", IDENTITE)
    monkeypatch.setattr(rapport_signaux, "prochain_numero", lambda *_a, **_k: 1)
    with pytest.raises(ValueError, match="existe deja"):
        executer_la_passe(racine, [fold], VARIANTES, tmp_path / "out", IDENTITE)


def test_le_numero_de_passe_saute_les_numeros_deja_pris(tmp_path):
    """Un seul des deux fichiers suffit a considerer le numero comme pris : un
    livrable a moitie ecrit ne se complete pas par-dessus."""
    identite, sortie = IDENTITE, tmp_path / "out"
    sortie.mkdir()
    assert rapport_signaux.prochain_numero(sortie, identite) == 1
    chemins_de_passe(sortie, identite, 1)[0].write_text("le md seul")
    assert rapport_signaux.prochain_numero(sortie, identite) == 2
    chemins_de_passe(sortie, identite, 2)[1].write_text("le json seul")
    assert rapport_signaux.prochain_numero(sortie, identite) == 3


def test_une_identite_sans_grille_ou_a_fenetre_inversee_leve():
    """Donnee absente = lever. Un tableau qui ne nomme pas sa grille ne peut pas
    etre re-identifie, et une fenetre inversee ne decoupe aucun fold."""
    with pytest.raises(ValueError, match="hash_gel"):
        Identite(0, 1, "   ")
    with pytest.raises(ValueError, match="fenetre inversee"):
        Identite(10, 10, "c184ee9ac8ac792e")


def test_un_cablage_casse_entre_moteur_et_ledger_leve_au_lieu_de_se_lire_muet(tmp_path):
    """Le retour de `campagne.executer` etait jete : la passe re-derivait tout du
    ledger via un `run_id` reconstruit independamment, sans aucun croisement.

    Mode d'echec silencieux : un `run_id` divergent rendait 0 ligne,
    `courbe_strategie` ne levait pas, l'edge valait None et le rapport ecrivait
    « muet — aucun trade ». Un cablage casse se lisait comme une mesure.
    """
    racine, fold, _paires = marche_et_fold(tmp_path)
    univers, _ = mesurer_signaux._univers_par_fold(racine, [fold])
    bases = tmp_path / "bases" / "sonde"
    pseudo = pseudo_fold(fold)
    horizons = frozenset(v.horizon_ms for v in VARIANTES)
    fabrique = armement_signaux.fabrique_du_fold(
        racine, pseudo, univers[pseudo.index], "fade_de_spike",
        mesurer_signaux.FENETRE_RECORD_PASSE_JOURS, horizons, mesurer_signaux.K_MAX_PASSE)
    resultats = mesurer_signaux.campagne.executer(
        racine, [pseudo], VARIANTES, fabrique, bases, k_max=mesurer_signaux.K_MAX_PASSE,
        univers_par_fold={pseudo.index: univers[pseudo.index]}, prefixe_run="sonde-")
    variante = VARIANTES[0]
    moteur = resultats[variante.nom][pseudo.index]
    assert moteur.rendement != 0.0, "sans trade, le croisement porterait sur du vide"

    # Le prefixe DIVERGE : exactement la panne de cablage que rien ne disait.
    with pytest.raises(ValueError, match="croisement rompu"):
        mesurer_signaux.mesurer_couple(bases, "prefixe-faux", pseudo, variante, moteur)
    # Le bon prefixe, lui, croise et rend la mesure.
    mesure = mesurer_signaux.mesurer_couple(bases, "sonde-", pseudo, variante, moteur)
    assert mesure["n_trades"] > 0


def test_la_colonne_folds_compte_les_folds_QUI_ONT_TRADE(tmp_path):
    """La colonne annoncait `n_folds` — les folds MESURES, 15 sur toutes les
    lignes — et se lisait a cote de l'edge comme une largeur d'evidence, alors
    que la seule cellule positive de la passe reelle est muette sur 7 folds."""
    racine, folds = marche_et_folds_glissants(tmp_path)
    resultat = executer_la_passe(racine, folds, VARIANTES, tmp_path / "out", IDENTITE)
    tableau = livrable(tmp_path / "out", "md").read_text()
    assert "| Folds avec trade / mesures |" in tableau
    for ligne in resultat["lignes"]:
        avec_trade = sum(1 for f in ligne["par_fold"] if f["n_trades"] > 0)
        assert f"| {ligne['n_trades_total']} | {avec_trade} / {ligne['n_folds']} |" in tableau


def _connexion_fermee(conn) -> bool:
    """Vrai si la connexion refuse toute requete parce qu'elle est close."""
    try:
        conn.execute("SELECT 1")
    except sqlite3.ProgrammingError as ferme:
        return "closed" in str(ferme)
    return False


def test_aucune_connexion_sqlite_ne_survit_a_la_suppression_des_bases(tmp_path, monkeypatch):
    """La cause du residu observe en reel : `shutil.rmtree` tombait sur des bases
    encore OUVERTES.

    Aucune connexion n'etait fermee nulle part — 20 par couple, ~1 200 sur la
    passe reelle — et `rmtree` ne fait qu'un `unlink` : POSIX ne rend les blocs
    qu'a la fermeture du dernier descripteur. Le pic disque reellement non rendu
    valait 11 980 800 o contre 4 173 824 o budgetes (facteur 2,87), borne par la
    seule cadence du ramasse-miettes. Ici on ne mesure pas des octets — on mesure
    la propriete qui les libere : toute connexion ouverte pendant la passe est
    fermee quand la passe rend la main.
    """
    ouvertes: list = []
    vrai_connect = sqlite3.connect

    def espion(*args, **kwargs):
        connexion = vrai_connect(*args, **kwargs)
        ouvertes.append(connexion)
        return connexion

    monkeypatch.setattr(sqlite3, "connect", espion)
    racine, fold, _paires = marche_et_fold(tmp_path)
    executer_la_passe(racine, [fold], VARIANTES, tmp_path / "out", IDENTITE)

    assert ouvertes, "sans une seule connexion ouverte, le test ne mesure rien"
    survivantes = [c for c in ouvertes if not _connexion_fermee(c)]
    assert not survivantes, f"{len(survivantes)} connexion(s) sqlite sur {len(ouvertes)} ouverte(s)"
    assert livrables(tmp_path / "out", "md"), "la passe doit avoir produit son tableau"


def test_les_bases_sont_fermees_meme_quand_le_fold_leve(tmp_path, monkeypatch):
    """La fermeture tombe dans un `finally` : une panne en plein fold ne laisse
    pas de descripteur ouvert sur des bases que l'operateur devra nettoyer."""
    ouvertes: list = []
    vrai_connect = sqlite3.connect

    def espion(*args, **kwargs):
        connexion = vrai_connect(*args, **kwargs)
        ouvertes.append(connexion)
        return connexion

    def pas_qui_casse(*_a, **_k):
        raise MemoryError("simulation : le moteur tombe en plein fold")

    monkeypatch.setattr(sqlite3, "connect", espion)
    monkeypatch.setattr(mesurer_signaux.campagne, "avancer_un_pas", pas_qui_casse)
    racine, fold, _paires = marche_et_fold(tmp_path)
    with pytest.raises(MemoryError):
        executer_la_passe(racine, [fold], VARIANTES, tmp_path / "out", IDENTITE)

    assert ouvertes, "sans une seule connexion ouverte, le test ne mesure rien"
    assert all(_connexion_fermee(c) for c in ouvertes)


class _BasesArchivees:
    """Un `shutil` de test : il COPIE le repertoire du couple avant de le supprimer.

    C'est le seul moyen de comparer ce que la passe a extrait AVANT la suppression
    a ce qu'on lirait sur les MEMES bases conservees."""

    def __init__(self, archive: Path) -> None:
        self.archive = archive

    def rmtree(self, chemin) -> None:
        shutil.copytree(chemin, self.archive / Path(chemin).name)
        shutil.rmtree(chemin)


def _resultat_du_moteur(bases: Path, run_id: str) -> ResultatFold:
    """Le `ResultatFold` que le moteur a rendu, reconstruit des bases conservees.

    Reconstruction INDEPENDANTE, par les memes formules que `_executer_un_fold` :
    les bases archivees sont celles-la memes que le moteur a ecrites."""
    ledger = Ledger(bases / "ledger.sqlite", run_id, CAPITAL_BASE, FEE_BPS_DEFAUT)
    try:
        return ResultatFold(
            rendement=(ledger.cash() - CAPITAL_BASE) / CAPITAL_BASE,
            rendement_sur_notionnel=rendement_sur_notionnel(ledger))
    finally:
        ledger.close()


def test_les_metriques_extraites_valent_celles_des_bases_conservees(tmp_path, monkeypatch):
    """La suppression ne change RIEN a ce qui est mesure : l'extraction precede,
    et relire les bases conservees rend le meme dictionnaire, `ts_max` compris."""
    racine, fold, _paires = marche_et_fold(tmp_path)
    monkeypatch.setattr(mesurer_signaux, "shutil", _BasesArchivees(tmp_path / "archive"))
    univers, _ecartees = mesurer_signaux._univers_par_fold(racine, [fold])
    par_couple = mesurer_signaux._mesurer_les_signaux(racine, [fold], VARIANTES,
                                                      tmp_path / "bases", univers)
    pseudo = pseudo_fold(fold)
    assert list((tmp_path / "bases").iterdir()) == []
    assert any(m["n_trades"] > 0 for m in par_couple.values()), "l'egalite porterait sur du vide"
    for nom in SIGNAUX_PASSE:
        conservees = tmp_path / "archive" / f"fold{pseudo.index}-{nom}"
        prefixe = mesurer_signaux.PREFIXE_PASSE + nom
        for variante in VARIANTES:
            moteur = _resultat_du_moteur(conservees, run_id_de(pseudo.index, variante, prefixe))
            relu = mesurer_signaux.mesurer_couple(
                conservees, prefixe, pseudo, variante, moteur)
            assert relu == par_couple[(nom, variante.nom, pseudo.index)]


def test_rejouer_est_sain_mais_un_residu_de_couple_est_refuse(tmp_path):
    """Deux consequences d'une meme regle. Rejouer la passe dans le meme
    repertoire est desormais sur PAR CONSTRUCTION : chaque couple a rendu ses
    bases. Ce qui reste interdit, c'est d'ecrire par-dessus un residu du meme
    nom — bases d'une passe interrompue — dont les trades se reliraient sous
    les memes `run_id` (n_trades gonfle, mediane faussee).
    """
    racine, fold, _paires = marche_et_fold(tmp_path)
    executer_la_passe(racine, [fold], VARIANTES, tmp_path / "out", IDENTITE)
    executer_la_passe(racine, [fold], VARIANTES, tmp_path / "out", IDENTITE)      # sain, et prouve
    residu = tmp_path / "out" / "bases" / f"fold{fold.index}-{SIGNAUX_PASSE[0]}"
    residu.mkdir(parents=True)
    with pytest.raises(ValueError, match="existe deja"):
        executer_la_passe(racine, [fold], VARIANTES, tmp_path / "out", IDENTITE)


def test_deux_folds_au_meme_index_levent(tmp_path):
    """Le `run_id` ne porte que l'index du fold : deux folds homonymes
    partageraient leur ledger, et le second relirait les trades du premier."""
    fold = Fold(0, 0, 90 * JOUR_MS, 91 * JOUR_MS, 121 * JOUR_MS)
    with pytest.raises(ValueError, match="index de fold"):
        executer_la_passe(tmp_path / "klines", [fold, fold], VARIANTES, tmp_path / "out", IDENTITE)


def test_l_etancheite_rompue_leve_et_n_ecrit_aucun_tableau(tmp_path, monkeypatch):
    """La garde tombe AVANT l'ecriture : un tableau dont l'etancheite n'est pas
    prouvee serait relu plus tard comme une mesure valide. Ici un couple sort
    un trade A la frontiere du train — la borne est stricte."""
    fold = Fold(0, 0, 90 * JOUR_MS, 91 * JOUR_MS, 121 * JOUR_MS)
    fuite = {(nom, VARIANTES[0].nom, 0): mesure(
        [1.0], {0: 0.01}, 1, {"P00/USDT": 1}, 1,
        ts_max=fold.train_fin_ms if nom == SIGNAUX_PASSE[0] else None)
        for nom in SIGNAUX_PASSE}
    univers_simule(monkeypatch, [fold])
    monkeypatch.setattr(mesurer_signaux, "_mesurer_les_signaux",
                        lambda *_a, **_k: fuite)
    with pytest.raises(ValueError, match="etancheite rompue au fold 0"):
        executer_la_passe(tmp_path / "klines", [fold], VARIANTES, tmp_path / "out", IDENTITE)
    assert livrables(tmp_path / "out", "md") == []
    assert livrables(tmp_path / "out", "json") == []


def test_un_signal_absent_du_tableau_arrete_la_passe(tmp_path, monkeypatch):
    """Les six sont rendus, toujours : sans `fort_10`, « faible_10 gagne »
    perdrait son refutateur et ne serait plus une mesure."""
    fold = Fold(0, 0, 90 * JOUR_MS, 91 * JOUR_MS, 121 * JOUR_MS)
    partiel = {(SIGNAUX_PASSE[0], VARIANTES[0].nom, 0): mesure(
        [1.0], {0: 0.01}, 1, {"P00/USDT": 1}, 1, ts_max=1)}
    univers_simule(monkeypatch, [fold])
    monkeypatch.setattr(mesurer_signaux, "_mesurer_les_signaux", lambda *_a, **_k: partiel)
    with pytest.raises(ValueError, match="absents"):
        executer_la_passe(tmp_path / "klines", [fold], VARIANTES, tmp_path / "out", IDENTITE)


def test_une_paire_non_mesurable_est_ecartee_du_pseudo_fold_entier(tmp_path):
    """Une paire trop jeune pour la fenetre de seuils ne tue plus la passe : elle
    est ECARTEE des six signaux — le meme univers pour tous, ou la comparaison
    ment (et pour un signal TRANSVERSAL, l'univers EST la grandeur mesuree) — et
    l'exclusion est DISCLOSEE, chiffree, dans le .md comme dans le .json.
    """
    racine, fold, paires = marche_et_fold(tmp_path)
    ajouter_paire(racine, "JEUNE/USDT", 59 * JOUR_MS, minutes=900, graine=99)
    pseudo = pseudo_fold(fold)
    assert "JEUNE/USDT" in paires_du_fold(racine, pseudo), "le pre-filtre ne mordrait pas"

    resultat = executer_la_passe(racine, [fold], VARIANTES, tmp_path / "out", IDENTITE)
    exclusions = resultat["paires_ecartees_par_fold"]
    assert [x["fold"] for x in exclusions] == [pseudo.index]
    ecartees = exclusions[0]["ecartees"]
    assert [x["paire"] for x in ecartees] == ["JEUNE/USDT"]
    assert "870" in ecartees[0]["raison"] and "1000" in ecartees[0]["raison"]

    # Les six signaux ont bien tourne, sur l'univers REDUIT et sur lui seul.
    assert {x["signal"] for x in resultat["lignes"]} == set(SIGNAUX_PASSE)
    univers, _ = mesurer_signaux._univers_par_fold(racine, [fold])
    attendu = [p for p in paires_du_fold(racine, pseudo) if p != "JEUNE/USDT"]
    assert univers[pseudo.index] == attendu       # l'ordre par volume est PRESERVE
    assert set(attendu) == set(paires)            # et rien d'autre n'a ete retire

    tableau = livrable(tmp_path / "out", "md").read_text()
    assert "JEUNE/USDT" in tableau and ecartees[0]["raison"] in tableau
    document = json.loads(livrable(tmp_path / "out", "json").read_text())
    assert document["paires_ecartees_par_fold"] == exclusions


def test_aucune_ecartee_se_dit_explicitement(tmp_path):
    """Zero exclusion se lit « aucune » : une absence de ligne ne se distingue
    pas d'une section qu'on aurait oublie d'ecrire."""
    racine, fold, _paires = marche_et_fold(tmp_path)
    resultat = executer_la_passe(racine, [fold], VARIANTES, tmp_path / "out", IDENTITE)
    assert resultat["paires_ecartees_par_fold"] == [{"fold": 0, "ecartees": []}]
    assert "- fold 0 : aucune" in livrable(tmp_path / "out", "md").read_text()


def test_un_univers_entierement_non_mesurable_arrete_la_passe(tmp_path):
    """Garde legitime, code 2 : un fold dont AUCUNE paire ne porte de seuil
    mesurable ne departage rien, et la passe le dit en nommant le fold plutot
    que de juger les quatre signaux sur un univers vide."""
    racine = tmp_path / "klines"
    for k in range(3):
        ajouter_paire(racine, f"J{k:02d}/USDT", 59 * JOUR_MS, minutes=900, graine=k + 1)
    fold = Fold(0, 0, TRAIN_JOURS * JOUR_MS, TRAIN_JOURS * JOUR_MS + JOUR_MS,
                TRAIN_JOURS * JOUR_MS + 31 * JOUR_MS)
    with pytest.raises(ValueError, match="univers vide au fold 0"):
        executer_la_passe(racine, [fold], VARIANTES, tmp_path / "out", IDENTITE)
    assert livrables(tmp_path / "out", "md") == []


def test_un_bug_de_seuil_n_est_jamais_converti_en_exclusion(tmp_path, monkeypatch):
    """SEULE la non-mesurabilite declaree ecarte une paire. Un desalignement de
    colonnes ou une fenetre inversee sont des BUGS : les relire « paire ecartee »
    les ferait disparaitre dans une note de bas de tableau, univers ampute et
    tableau produit quand meme."""
    racine, fold, _paires = marche_et_fold(tmp_path)

    def seuil_qui_bugue(*_a, **_k):
        raise ValueError("colonnes desalignees pour 'P00/USDT' : 3 tableaux de tailles 5/7/5")

    monkeypatch.setattr(armement_signaux, "seuil_spike", seuil_qui_bugue)
    with pytest.raises(ValueError, match="desalignees"):
        executer_la_passe(racine, [fold], VARIANTES, tmp_path / "out", IDENTITE)
    assert livrables(tmp_path / "out", "md") == []


def _grille_factice() -> dict:
    return {"hash_gel": "c184ee9ac8ac792e", "variantes": [
        {"nom": "1h", "horizon_ms": HEURE_MS, "tp_pct": 3.0, "sl_pct": 3.0},
        {"nom": "12h", "horizon_ms": 12 * HEURE_MS, "tp_pct": 8.0, "sl_pct": 8.0},
    ]}


def _cli(tmp_path) -> list[str]:
    return ["--klines", str(tmp_path / "klines"), "--sortie", str(tmp_path / "out"),
            "--grille", str(tmp_path / "g.json"), "--debut-ms", "0",
            "--fin-ms", str(400 * JOUR_MS),
            "--registre", str(tmp_path / "registre.jsonl")]


def test_la_cli_rend_zero_sur_gagnant_et_un_sur_abstention(tmp_path, monkeypatch):
    """Les codes de sortie sont le seul canal que lit un appelant automatise :
    l'abstention (1) doit rester discernable du lancement (0)."""
    recu: dict = {}

    def fausse_passe(racine_klines, folds, variantes, racine_sortie, identite, declaration,
                     registre):
        recu.update(folds=folds, variantes=variantes, sortie=racine_sortie,
                    identite=identite, declaration=declaration, registre=registre)
        return {"lignes": [], "gagnant": recu.get("verdict"), "ts_max_consomme": 0}

    monkeypatch.setattr(mesurer_signaux, "charger_grille", lambda _c: _grille_factice())
    monkeypatch.setattr(mesurer_signaux, "executer_la_passe", fausse_passe)

    recu["verdict"] = {"signal": "saisonnalite", "variante": "1h"}
    assert mesurer_signaux.main(_cli(tmp_path)) == CODE_GAGNANT
    recu["verdict"] = None
    assert mesurer_signaux.main(_cli(tmp_path)) == CODE_ABSTENTION
    # Les variantes sont celles de la grille, au cout de la passe (0,27 % l'aller-retour).
    assert [v.spread_bps for v in recu["variantes"]] == [SPREAD_BPS_PASSE] * 2
    # Les folds sont decoupes a l'horizon MAXIMAL de la grille : c'est lui qui
    # dimensionne l'embargo, et le prendre plus court melangerait train et test.
    assert recu["folds"] == mesurer_signaux.decouper(0, 400 * JOUR_MS, 12 * HEURE_MS)
    # L'identite du livrable vient de la CLI et de la grille, jamais d'un defaut.
    assert recu["identite"] == Identite(0, 400 * JOUR_MS, "c184ee9ac8ac792e")
    assert recu["identite"].exploratoire is False
    # `--grille` : la passe GELEE garde son jeu, son cout et son absence de bandeau.
    assert recu["declaration"] == mesurer_signaux.DECLARATION_GELEE
    # L'alpha de la porte de puissance vient du registre DESIGNE, jamais d'un
    # litteral : `--registre` le route, et son defaut est le registre reel.
    assert recu["registre"].chemin == tmp_path / "registre.jsonl"


def test_la_cli_rend_deux_quand_une_garde_tombe(tmp_path, monkeypatch):
    """Une garde n'est pas une abstention : la grille absente, la geometrie
    impossible ou l'etancheite rompue sortent en 2, jamais en 1."""
    monkeypatch.setattr(mesurer_signaux, "charger_grille", lambda _c: _grille_factice())

    def passe_qui_garde(*_args, **_kwargs):
        raise ValueError("etancheite rompue")

    monkeypatch.setattr(mesurer_signaux, "executer_la_passe", passe_qui_garde)
    assert mesurer_signaux.main(_cli(tmp_path)) == CODE_GARDE
    # La grille gelee absente est la meme garde, levee plus tot.
    monkeypatch.undo()
    assert mesurer_signaux.main(_cli(tmp_path)) == CODE_GARDE


PREAMBULE = (
    "import sys\n"
    f"sys.path.insert(0, {str(RACINE)!r})\n"
    "from scripts import mesurer_signaux\n"
    "from tbot.validation.journal_campagne import JournalSature\n"
    'GRILLE = {"hash_gel": "c184ee9ac8ac792e", "variantes": ['
    '{"nom": "1h", "horizon_ms": 3600000, "tp_pct": 3.0, "sl_pct": 3.0},'
    '{"nom": "12h", "horizon_ms": 43200000, "tp_pct": 8.0, "sl_pct": 8.0}]}\n'
)
"""Le prelude des lancements en SOUS-PROCESSUS. Le code de sortie est le seul
canal que lit un appelant automatise, et `main()` appele en process ne le
traverse pas : une exception qui echappe a ses clauses sortirait alors par
`pytest`, pas par l'interpreteur. Seul un vrai processus mesure le vrai code."""


def _code_de_sortie(tmp_path, corps: str, grille: str = "") -> int:
    """Lance `mesurer_signaux.main()` dans un interpreteur NEUF et rend son code."""
    argv = ["--klines", str(tmp_path / "klines"), "--sortie", str(tmp_path / "out"),
            "--grille", grille or str(tmp_path / "absente.json"),
            "--debut-ms", "0", "--fin-ms", str(400 * JOUR_MS)]
    script = tmp_path / "lancement.py"
    script.write_text(f"{PREAMBULE}{corps}\nraise SystemExit(mesurer_signaux.main({argv!r}))\n")
    return subprocess.run([sys.executable, str(script)], capture_output=True,
                          text=True, cwd=str(RACINE)).returncode


GAGNANT_FACTICE = ('mesurer_signaux.charger_grille = lambda _c: GRILLE\n'
                   'mesurer_signaux.executer_la_passe = lambda *a, **k: '
                   '{"gagnant": {"signal": "saisonnalite", "variante": "1h"}}')
ABSTENTION_FACTICE = ('mesurer_signaux.charger_grille = lambda _c: GRILLE\n'
                      'mesurer_signaux.executer_la_passe = lambda *a, **k: {"gagnant": None}')
PANNE_DU_MOTEUR = (
    'mesurer_signaux.charger_grille = lambda _c: GRILLE\n'
    'def _panne(*a, **k):\n'
    '    raise JournalSature("journal sature : le moteur partage s\'est arrete")\n'
    'mesurer_signaux.executer_la_passe = _panne')


def test_le_code_de_sortie_zero_dit_un_gagnant(tmp_path):
    assert _code_de_sortie(tmp_path, GAGNANT_FACTICE) == CODE_GAGNANT


def test_le_code_de_sortie_un_dit_une_abstention(tmp_path):
    assert _code_de_sortie(tmp_path, ABSTENTION_FACTICE) == CODE_ABSTENTION


def test_le_code_de_sortie_deux_dit_une_garde(tmp_path):
    """Bout-en-bout reel, sans aucun monkeypatch : la grille gelee est absente."""
    assert _code_de_sortie(tmp_path, "") == CODE_GARDE


def test_une_panne_du_moteur_sort_en_trois_jamais_en_abstention(tmp_path):
    """`JournalSature`, `ReconciliationError`, sqlite, `MemoryError` : le moteur
    partage leve autre chose qu'un `ValueError`, et sans le code 3 ces pannes
    sortaient en 1 par la voie par defaut de l'interpreteur — donc exactement
    comme une ABSTENTION. C'est la confusion 1/3 que `lancer_campagne` a deja
    fermee ; un appelant automatise lirait « aucun signal ne passe le critere »
    la ou rien n'a ete mesure."""
    code = _code_de_sortie(tmp_path, PANNE_DU_MOTEUR)
    assert code == CODE_PANNE
    assert code != CODE_ABSTENTION


SIGNAUX_DEJA_JUGES = ("creux_de_marche", "sommet_de_marche", "fade_de_spike",
                      "saisonnalite", "creux_40", "creux_20", "creux_partiel", "profondeur")
"""Les huit noms des passes n°1 et n°2 : armables par `--signal`, hors du JEU n°3."""


def test_le_jeu_de_la_passe_3_est_declare_ex_ante_et_porte_ses_miroirs():
    """Six signaux, TOUS de la famille transversale, et un controle par fenetre.

    Les huit noms deja juges perdent partout : deux passes ont epuise la famille
    du timing contrarien d'indice, et les re-mesurer regonflerait le biais de
    selection sans hypothese nouvelle. Ils restent ARMABLES par `--signal` — ils
    sont dans `NOMS_SIGNAUX` — mais sortent du JEU de la passe n°3. C'est la
    declaration du §2 de SP7, faite avant la mesure.
    """
    from tbot.strategie.signaux import NOMS_SIGNAUX
    assert SIGNAUX_PASSE == ("faible_5", "faible_10", "faible_20",
                             "fort_5", "fort_10", "fort_20")
    for fenetre in (5, 10, 20):
        assert f"fort_{fenetre}" in SIGNAUX_PASSE, "le controle miroir n'est pas optionnel"
    assert set(SIGNAUX_PASSE) <= set(NOMS_SIGNAUX), "un signal du jeu doit etre armable"
    assert set(SIGNAUX_DEJA_JUGES).isdisjoint(SIGNAUX_PASSE)
    assert set(SIGNAUX_DEJA_JUGES) <= set(NOMS_SIGNAUX)


def test_la_passe_rend_EXACTEMENT_le_jeu_declare_ni_plus_ni_moins(tmp_path):
    """Ni plus ni moins : un signal en trop gonfle le biais de selection sans
    hypothese nouvelle, un signal en moins retire une cellule du compte declare
    — et si c'est le controle, « creux gagne » cesse d'avoir un refutateur."""
    racine, fold, _paires = marche_et_fold(tmp_path)
    resultat = executer_la_passe(racine, [fold], VARIANTES, tmp_path / "out", IDENTITE)
    assert {x["signal"] for x in resultat["lignes"]} == set(SIGNAUX_PASSE)
    tableau = livrable(tmp_path / "out", "md").read_text()
    for hors_jeu in SIGNAUX_DEJA_JUGES:
        assert hors_jeu not in tableau, f"{hors_jeu} a deja ete juge a une passe precedente"


def test_le_preambule_de_biais_de_selection_est_imprime_avec_son_compte(tmp_path):
    """Le §4, imprime sur le livrable : le nombre de cellules est CALCULE par la
    passe (signaux x variantes), pas recopie a la main — un compte faux
    minimiserait le biais que la phrase existe pour avouer. `rapport_signaux`
    recoit le texte, il ne le decide pas."""
    racine, fold, _paires = marche_et_fold(tmp_path)
    executer_la_passe(racine, [fold], VARIANTES, tmp_path / "out", IDENTITE)
    tableau = livrable(tmp_path / "out", "md").read_text()
    attendu = mesurer_signaux.preambule_de_selection(len(SIGNAUX_PASSE) * len(VARIANTES))
    assert f"{len(SIGNAUX_PASSE) * len(VARIANTES)} cellules mesurees" in attendu
    assert "optimiste par selection" in attendu
    assert "Romano-Wolf" in attendu
    assert attendu in tableau
    # Sous la geometrie, avant le tableau brut : un aveu place apres le verdict
    # se lirait comme une note de bas de page.
    assert tableau.index("Geometrie, gelee") < tableau.index(attendu) < tableau.index(
        "## Tableau brut")


def test_le_preambule_compte_les_cellules_REELLEMENT_mesurees(tmp_path):
    """Le compte suit le jeu et la grille : avec une seule variante, 6 cellules,
    pas 30. Une constante figee mentirait des que la grille change."""
    racine, fold, _paires = marche_et_fold(tmp_path)
    executer_la_passe(racine, [fold], VARIANTES[:1], tmp_path / "out", IDENTITE)
    tableau = livrable(tmp_path / "out", "md").read_text()
    assert f"{len(SIGNAUX_PASSE)} cellules mesurees" in tableau


# --------------------------------------------------------------------------
# SP8 — le mode exploratoire : un document versionne, un bandeau, une censure.
# --------------------------------------------------------------------------

DECLARATION_DU_DEPOT = RACINE / "docs" / "declarations" / \
    "2026-09-04-passe-exploratoire-longue.json"
"""LA declaration de la passe n°4, versionnee AVANT la mesure. Le test qui la
charge la lit avec le lecteur REEL : elle n'est pas un texte decoratif."""

PHRASE_D_ARMEMENT = ("un franchissement n'arme RIEN — il justifie un re-gel, "
                     "au coût d'un cran d'α")
"""Le §3 de SP8, verbatim. Le livrable exploratoire la porte, ou il laisserait
croire qu'un franchissement suffit."""


def document_hypothetique(signaux=("creux_de_marche", "sommet_de_marche"), **retouches) -> dict:
    """Un document exploratoire minimal : 2 signaux, 2 variantes, cout BNB.

    `retouches` sert aux tests de refus — ajouter `hash_gel`, retirer une cle,
    nommer un signal inconnu : le document reste valide partout ailleurs, donc
    c'est bien la garde visee qui tombe, et pas une autre."""
    document = {
        "titre": "passe de test", "exploratoire": True, "fee_bps": 7.5, "spread_bps": 5.0,
        "signaux": list(signaux),
        "variantes": [
            {"nom": "1h-tp3-1c1", "horizon_ms": HEURE_MS, "tp_pct": 3.0, "sl_pct": 3.0},
            {"nom": "4h-tp8-2c1", "horizon_ms": 4 * HEURE_MS, "tp_pct": 8.0, "sl_pct": 4.0},
        ],
    }
    document.update(retouches)
    return document


def ecrire_document(tmp_path, document: dict) -> Path:
    chemin = tmp_path / "hypothetique.json"
    chemin.write_text(json.dumps(document))
    return chemin


def trades_archives(archive: Path) -> list[dict]:
    """Toutes les lignes de ledger des couples ARCHIVES avant suppression.

    La passe supprime le repertoire de chaque couple des ses metriques extraites :
    sans archivage, le cout reellement facture ne serait plus lisible nulle part."""
    lignes = []
    for base in sorted(Path(archive).iterdir()):
        conn = sqlite3.connect(base / "ledger.sqlite")
        conn.row_factory = sqlite3.Row
        lignes += [dict(r) for r in conn.execute("SELECT * FROM trades")]
        conn.close()
    return lignes


def test_le_lecteur_hypothetique_refuse_un_document_avec_hash_gel(tmp_path):
    """Le premier verrou, et le plus important : une grille GELEE n'entre pas ici.

    `charger_grille` verifie les deux empreintes du document et l'oppose au
    registre ; ce lecteur-la ne verifie aucun gel, parce qu'il n'arme rien. Si
    un document portant `hash_gel` pouvait passer par le mode hypothetique, la
    grille officielle serait mesurable sans sa verification, sous un bandeau qui
    dit n'engager a rien — deux chemins vers la meme grille, un seul verifie.
    """
    chemin = ecrire_document(tmp_path, document_hypothetique(hash_gel="c184ee9ac8ac792e"))
    with pytest.raises(ValueError, match="charger_grille"):
        jeu_de_passe.charger_hypothetique(chemin)


def test_le_lecteur_hypothetique_exige_le_statut_exploratoire_ecrit(tmp_path):
    """Le second verrou : `"exploratoire": true` s'ECRIT. Un document muet sur
    son statut serait exploratoire par defaut — et c'est le defaut qui arme."""
    sans = document_hypothetique()
    del sans["exploratoire"]
    with pytest.raises(ValueError, match="exploratoire"):
        jeu_de_passe.charger_hypothetique(ecrire_document(tmp_path, sans))
    faux = ecrire_document(tmp_path, document_hypothetique(exploratoire=False))
    with pytest.raises(ValueError, match="exploratoire"):
        jeu_de_passe.charger_hypothetique(faux)


def test_un_signal_hors_NOMS_SIGNAUX_dans_le_document_leve(tmp_path):
    """Le jeu du document est BORNE aux noms armables. Un nom inconnu leverait
    de toute facon a la fabrique — mais apres le decoupage des folds, l'ouverture
    des bases et le premier couple mesure : la garde doit tomber a la lecture."""
    chemin = ecrire_document(
        tmp_path, document_hypothetique(signaux=["creux_de_marche", "creux_de_lune"]))
    with pytest.raises(ValueError, match="creux_de_lune"):
        jeu_de_passe.charger_hypothetique(chemin)


def test_une_cle_absente_du_document_leve(tmp_path):
    """Donnee absente = lever. Un `fee_bps` manquant ferait mesurer au cout de
    repli du module, pendant que le tableau annoncerait la declaration."""
    for cle in ("fee_bps", "spread_bps", "signaux", "variantes"):
        ampute = document_hypothetique()
        del ampute[cle]
        with pytest.raises(ValueError, match=cle):
            jeu_de_passe.charger_hypothetique(ecrire_document(tmp_path, ampute))


def test_une_variante_impossible_du_document_leve_avant_toute_mesure(tmp_path):
    """Chaque variante est CONSTRUITE au chargement : `Barrieres` et `Variante`
    opposent leurs propres gardes la ou l'echec coute une seconde, pas une passe."""
    chemin = ecrire_document(tmp_path, document_hypothetique(variantes=[
        {"nom": "1h-tp1-1c1", "horizon_ms": HEURE_MS, "tp_pct": 1.0, "sl_pct": 1.0}]))
    with pytest.raises(ValueError, match="tp_pct"):
        jeu_de_passe.charger_hypothetique(chemin)


def test_le_mode_hypothetique_mesure_les_signaux_du_document(tmp_path, monkeypatch):
    """Bout-en-bout exploratoire : le jeu, le cout et le nom viennent du document.

    Quatre choses en une, parce qu'elles se tiennent : les cellules du tableau
    sont EXACTEMENT celles declarees ; le ledger a facture le cout declare (7,5
    bps de frais, 5,0 de spread) et non le forfait du module ; le livrable porte
    le bandeau et la phrase qui disent qu'il n'arme rien ; et son NOM porte
    `exploratoire`, sans quoi il se rangerait a cote des tableaux qui, eux,
    decident.
    """
    racine, fold, _paires = marche_et_fold(tmp_path)
    document = document_hypothetique()
    declaration = jeu_de_passe.declaration_de(document)
    variantes = jeu_de_passe.variantes_declarees(document)
    identite = Identite(0, 400 * JOUR_MS, jeu_de_passe.empreinte_declaration(document),
                        exploratoire=True)
    monkeypatch.setattr(mesurer_signaux, "shutil", _BasesArchivees(tmp_path / "archive"))
    resultat = executer_la_passe(racine, [fold], variantes, tmp_path / "out", identite,
                                 declaration)

    assert {(x["signal"], x["variante"]) for x in resultat["lignes"]} == {
        (signal, v.nom) for signal in document["signaux"] for v in variantes}

    lignes = trades_archives(tmp_path / "archive")
    assert lignes, "sans un seul trade, le cout facture porterait sur du vide"
    assert {ligne["fee_bps"] for ligne in lignes} == {7.5}
    assert {ligne["spread_bps"] for ligne in lignes} == {5.0}

    chemin_md = livrable(tmp_path / "out", "md")
    assert "exploratoire" in chemin_md.name
    tableau = chemin_md.read_text()
    assert "EXPLORATOIRE" in tableau
    assert PHRASE_D_ARMEMENT in tableau
    # Le cout imprime est CALCULE du cout facture : 2 x 7,5 + 5,0 = 20 bps.
    assert "Cout aller-retour = 0.2 %" in tableau
    donnees = json.loads(livrable(tmp_path / "out", "json").read_text())
    assert donnees["geometrie"]["fee_bps"] == 7.5
    assert donnees["geometrie"]["spread_bps"] == 5.0
    assert donnees["exploratoire"] is True


def test_le_livrable_gele_ne_porte_ni_bandeau_ni_marque_exploratoire(tmp_path):
    """Le miroir du precedent : sans document hypothetique, RIEN ne change. Un
    bandeau qui apparaitrait sur le tableau de la passe gelee lui ferait dire
    qu'elle n'arme rien, alors qu'elle designe le signal de la campagne 1."""
    racine, fold, _paires = marche_et_fold(tmp_path)
    executer_la_passe(racine, [fold], VARIANTES, tmp_path / "out", IDENTITE)
    chemin_md = livrable(tmp_path / "out", "md")
    assert "exploratoire" not in chemin_md.name
    tableau = chemin_md.read_text()
    assert "EXPLORATOIRE" not in tableau and PHRASE_D_ARMEMENT not in tableau
    assert "Cout aller-retour = 0.27 %" in tableau
    assert json.loads(livrable(tmp_path / "out", "json").read_text())["exploratoire"] is False


def test_la_colonne_de_censure_est_exacte(tmp_path):
    """Cas construit : l'horizon (30 j) excede la fenetre de jeu (5 j), donc
    AUCUNE position ne peut sortir autrement qu'a la cloture du fold.

    A 7 j dans une fenetre de 29 j, la censure structurelle vaut ~un quart des
    entrees : elle ne se contourne pas, elle S'AFFICHE. Le chiffre est recompte
    ICI depuis le ledger, en SQL, sans passer par le code mesure — sinon le test
    ne verifierait que l'accord d'une fonction avec elle-meme.
    """
    racine, fold, _paires = marche_et_fold(tmp_path)
    pseudo = pseudo_fold(fold)
    univers, _ecartees = mesurer_signaux._univers_par_fold(racine, [fold])
    longue = Variante("30j-tp99-1c1", 30 * JOUR_MS, Barrieres(99.0, 99.0), SPREAD_BPS_PASSE)
    bases = tmp_path / "bases" / "censure"
    fabrique = armement_signaux.fabrique_du_fold(
        racine, pseudo, univers[pseudo.index], "faible_5",
        mesurer_signaux.FENETRE_RECORD_PASSE_JOURS, frozenset({longue.horizon_ms}),
        mesurer_signaux.K_MAX_PASSE)
    resultats = mesurer_signaux.campagne.executer(
        racine, [pseudo], [longue], fabrique, bases, k_max=mesurer_signaux.K_MAX_PASSE,
        univers_par_fold={pseudo.index: univers[pseudo.index]}, prefixe_run="censure-")
    mesure_du_couple = mesurer_signaux.mesurer_couple(
        bases, "censure-", pseudo, longue, resultats[longue.nom][pseudo.index])

    conn = sqlite3.connect(bases / "ledger.sqlite")
    total, censures = conn.execute(
        "SELECT COUNT(*), SUM(exit_reason = 'fin_de_fold') FROM trades").fetchone()
    conn.close()
    assert total == mesure_du_couple["n_trades"] > 0
    assert censures == mesure_du_couple["n_fin_de_fold"]
    assert mesure_du_couple["censure"] == censures / total == 1.0


def test_la_censure_agregee_se_compte_en_TRADES_et_pas_en_moyenne_de_parts(tmp_path):
    """Deux folds inegaux : la part censuree de la CELLULE est le rapport des
    comptes, jamais la moyenne des deux parts — qui donnerait le meme poids a un
    fold de 1 trade qu'a un fold de 100. Une cellule sans trade n'a pas de part :
    `None`, comme son edge, et le tableau l'imprime « — »."""
    lignes = agreger({
        ("s", "v", 0): mesure([1.0], {0: 0.02}, 1, {"P00/USDT": 1}, 1, n_fin_de_fold=1),
        ("s", "v", 1): mesure([1.0] * 3, {1: 0.04}, 3, {"P01/USDT": 3}, 1, n_fin_de_fold=1),
        ("muet", "v", 0): mesure([], {}, 0, {}, 0),
    })
    active = next(x for x in lignes if x["signal"] == "s")
    assert active["censure"] == 2 / 4          # et non (1/1 + 1/3) / 2
    assert next(x for x in lignes if x["signal"] == "muet")["censure"] is None


def test_la_censure_est_une_colonne_du_tableau_et_du_json(tmp_path):
    """Elle S'AFFICHE : une censure structurelle qu'il faudrait deviner ne serait
    pas une mesure. La colonne est rendue sans arrondi, comme les autres."""
    racine, fold, _paires = marche_et_fold(tmp_path)
    resultat = executer_la_passe(racine, [fold], VARIANTES, tmp_path / "out", IDENTITE)
    tableau = livrable(tmp_path / "out", "md").read_text()
    assert "| Censure fin_de_fold |" in tableau
    for ligne in resultat["lignes"]:
        assert f"| {rapport_signaux.en_texte(ligne['censure'])} |" in tableau
        if ligne["n_trades_total"] == 0:
            assert ligne["censure"] is None
        else:
            assert 0.0 <= ligne["censure"] <= 1.0
    donnees = json.loads(livrable(tmp_path / "out", "json").read_text())
    assert donnees["lignes"] == resultat["lignes"]
    # La decomposition la porte AUSSI par fold : « d'ou vient la censure » se
    # relit sans re-executer la passe.
    assert all("n_fin_de_fold" in f for x in donnees["lignes"] for f in x["par_fold"])


def test_la_declaration_du_depot_est_valide_et_epinglee():
    """LA declaration de la passe n°4, lue par le lecteur REEL, valeurs verbatim.

    C'est l'engagement ex ante : elle est versionnee dans git AVANT la mesure, et
    c'est ce qui distingue une passe exploratoire d'un balayage. Une retouche du
    FICHIER — 7,5 -> 10,0, une variante ajoutee, un signal de plus — fait echouer
    ce test : le tableau reel serait alors produit sous une declaration que
    personne n'a prise.
    """
    document = jeu_de_passe.charger_hypothetique(DECLARATION_DU_DEPOT)
    assert document["exploratoire"] is True
    assert document["fee_bps"] == 7.5 and document["spread_bps"] == 5.0
    # Engagement BNB du §2 : 2 x 7,5 + 5,0 = 20 bps = 0,20 % l'aller-retour.
    assert 2 * document["fee_bps"] + document["spread_bps"] == 20.0
    assert document["signaux"] == ["creux_de_marche", "creux_40", "sommet_de_marche"]
    assert [(v["nom"], v["horizon_ms"], v["tp_pct"], v["sl_pct"])
            for v in document["variantes"]] == [
        ("1j-tp8-1c1", 86_400_000, 8.0, 8.0), ("1j-tp25-1c1", 86_400_000, 25.0, 25.0),
        ("3j-tp8-1c1", 259_200_000, 8.0, 8.0), ("3j-tp25-1c1", 259_200_000, 25.0, 25.0),
        ("7j-tp8-1c1", 604_800_000, 8.0, 8.0), ("7j-tp25-1c1", 604_800_000, 25.0, 25.0)]
    # Les horizons sont bien {1, 3, 7} jours, et les six barrieres 1:1.
    variantes = jeu_de_passe.variantes_declarees(document)
    assert {v.horizon_ms for v in variantes} == {JOUR_MS, 3 * JOUR_MS, 7 * JOUR_MS}
    assert all(v.barrieres.tp_pct == v.barrieres.sl_pct for v in variantes)
    assert {v.spread_bps for v in variantes} == {5.0}
    # 3 signaux x 6 variantes = 18 cellules, dont le controle `sommet_de_marche`.
    assert len(document["signaux"]) * len(variantes) == 18
    assert "sommet_de_marche" in document["signaux"], "le controle n'est pas optionnel"


def test_la_geometrie_declaree_est_celle_de_la_passe_gelee():
    """`geometrie_de` ne recalcule rien : sur la declaration gelee, elle rend
    EXACTEMENT `GEOMETRIE`. Le mode exploratoire ne change que le cout — la
    fenetre de seuils, la purge, le record et la capacite restent ceux des trois
    passes precedentes, sinon les tableaux ne seraient plus comparables."""
    assert mesurer_signaux.geometrie_de(mesurer_signaux.DECLARATION_GELEE) \
        == mesurer_signaux.GEOMETRIE
    exploratoire = jeu_de_passe.declaration_de(document_hypothetique())
    geometrie = mesurer_signaux.geometrie_de(exploratoire)
    assert geometrie["fee_bps"] == 7.5 and geometrie["spread_bps"] == 5.0
    assert {c: geometrie[c] for c in ("seuils_jours", "purge_jours", "fenetre_record_jours",
                                      "k_max")} == {
        c: mesurer_signaux.GEOMETRIE[c] for c in ("seuils_jours", "purge_jours",
                                                  "fenetre_record_jours", "k_max")}


def test_la_cli_refuse_les_deux_grilles_a_la_fois(tmp_path):
    """Une passe mesure UNE declaration. Les deux drapeaux ensemble, ce sont deux
    jeux, deux couts et deux identites de livrable : argparse refuse avant que
    quoi que ce soit ne soit lu."""
    argv = ["--klines", str(tmp_path / "klines"), "--sortie", str(tmp_path / "out"),
            "--grille", str(tmp_path / "g.json"),
            "--grille-hypothetique", str(tmp_path / "h.json"),
            "--debut-ms", "0", "--fin-ms", str(400 * JOUR_MS)]
    with pytest.raises(SystemExit):
        mesurer_signaux.main(argv)


def test_la_cli_hypothetique_sert_la_declaration_du_document(tmp_path, monkeypatch):
    """Le cablage de bout en bout : `--grille-hypothetique` charge le document,
    en tire le jeu, le cout, les variantes et l'identite du livrable — et le
    bandeau vient du CODE, jamais du document, qui pourrait choisir de ne pas
    s'annoncer."""
    recu: dict = {}

    def fausse_passe(racine_klines, folds, variantes, racine_sortie, identite, declaration,
                     registre):
        recu.update(variantes=variantes, identite=identite, declaration=declaration,
                    registre=registre)
        return {"lignes": [], "gagnant": None, "ts_max_consomme": 0}

    monkeypatch.setattr(mesurer_signaux, "executer_la_passe", fausse_passe)
    document = document_hypothetique()
    chemin = ecrire_document(tmp_path, document)
    argv = ["--klines", str(tmp_path / "klines"), "--sortie", str(tmp_path / "out"),
            "--grille-hypothetique", str(chemin),
            "--debut-ms", "0", "--fin-ms", str(400 * JOUR_MS)]
    assert mesurer_signaux.main(argv) == CODE_ABSTENTION
    assert recu["declaration"].signaux == ("creux_de_marche", "sommet_de_marche")
    assert recu["declaration"].fee_bps == 7.5 and recu["declaration"].spread_bps == 5.0
    assert recu["declaration"].bandeau == jeu_de_passe.BANDEAU_EXPLORATOIRE
    assert [v.nom for v in recu["variantes"]] == ["1h-tp3-1c1", "4h-tp8-2c1"]
    assert recu["identite"] == Identite(
        0, 400 * JOUR_MS, jeu_de_passe.empreinte_declaration(document), exploratoire=True)


def test_un_document_hypothetique_absent_est_une_garde_pas_une_abstention(tmp_path):
    """Le fichier absent sort en 2, comme la grille gelee absente : un appelant
    automatise ne doit pas lire « aucun signal ne passe le critere »."""
    argv = ["--klines", str(tmp_path / "klines"), "--sortie", str(tmp_path / "out"),
            "--grille-hypothetique", str(tmp_path / "absent.json"),
            "--debut-ms", "0", "--fin-ms", str(400 * JOUR_MS)]
    assert mesurer_signaux.main(argv) == CODE_GARDE


def test_deux_declarations_differentes_ne_partagent_pas_un_nom_de_livrable(tmp_path):
    """L'empreinte du document NOMME le tableau : deux declarations differentes
    rendent deux fichiers, et une declaration retouchee ne peut plus se faire
    passer pour celle qui a produit le tableau deja ecrit."""
    document = document_hypothetique()
    autre = document_hypothetique(fee_bps=10.0)
    assert jeu_de_passe.empreinte_declaration(document) != \
        jeu_de_passe.empreinte_declaration(autre)
    identite = Identite(0, 1, jeu_de_passe.empreinte_declaration(document), exploratoire=True)
    gelee = Identite(0, 1, jeu_de_passe.empreinte_declaration(document))
    assert identite.base_du_nom() != gelee.base_du_nom()
    assert "exploratoire" in identite.base_du_nom()
