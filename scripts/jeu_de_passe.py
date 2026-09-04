#!/usr/bin/env python3
"""Ce qu'une passe DECLARE avant de mesurer : son jeu, sa geometrie, son cout, son aveu.

Range a part de `mesurer_signaux` comme `gardes_campagne` l'est de
`lancer_campagne`, et pour la meme raison : ici ce qui est GELE AVANT la mesure,
la-bas ce que la mesure decide (agregation, critere, representants, gagnant,
gardes). La separation n'est pas cosmetique — c'est le gel qui fait qu'un « non »
est un resultat plutot qu'un reglage, et il doit se relire sans traverser la
machinerie qui le consomme.

SP8 y ajoute le reste de ce qui est gele avant la mesure — la geometrie du
pseudo-fold, la capacite, le cout — et le LECTEUR du document hypothetique. Deux
raisons, dans cet ordre : ces constantes conditionnent la decision sans en faire
partie, et `mesurer_signaux` butait sur les 400 lignes. La coupe suit donc la
ligne que ce module tracait deja, pas une commodite : LA DECISION reste au script.
"""

import hashlib
import json
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tbot.core.costs import FEE_BPS_DEFAUT  # noqa: E402
from tbot.engine.barrieres import Barrieres  # noqa: E402
from tbot.strategie.signaux import NOMS_SIGNAUX  # noqa: E402
from tbot.validation.campagne import Variante  # noqa: E402
from tbot.validation.folds import JOUR_MS, Fold  # noqa: E402

SIGNAUX_PASSE = ("faible_5", "faible_10", "faible_20",
                 "fort_5", "fort_10", "fort_20")
"""LE JEU de la passe n°3, declare AVANT la mesure (spec SP7 §2).

Ce n'est pas `NOMS_SIGNAUX`, qui dit ce qui est ARMABLE : les huit noms des passes
n°1 et n°2 restent armables par `--signal` mais sortent du JEU. Deux passes ont
epuise la famille du TIMING contrarien d'indice — sa frontiere frequence-edge est
monotone et passe sous le coin du critere — et les re-mesurer regonflerait le biais
de selection sans apporter d'hypothese nouvelle. Les six retenus sont tous de la
famille de la SELECTION : classer chaque jour les paires entre elles, acheter les
elues. Un classement existe CHAQUE JOUR : la frequence est gratuite, et toute la
mesure se concentre sur l'edge — c'est exactement la frontiere mesuree qui est
attaquee.

Le jeu dans le code est celui de la passe COURANTE ; chaque passe est figee par le
SHA imprime dans son artefact, et les artefacts anterieurs sont versionnes et
conserves. Relire la passe n°2 se fait par son livrable, pas par ce tuple. Une
passe EXPLORATOIRE, elle, porte son jeu dans son document versionne (SP8) : le
tuple ci-dessus reste celui de la passe gelee.

Les TROIS MIROIRS `fort_L` y sont TOUJOURS, un par fenetre. Ce sont les controles :
s'ils gagnent, le momentum transversal regne et la mesure l'aura dit. Un jeu sans
eux ferait de « faible gagne » une affirmation sans refutateur, et la garde
d'exhaustivite de la passe le verifie a chaque execution — comme
`sommet_de_marche` a la passe n°2.
"""

SEUILS_JOURS = 60
PURGE_JOURS = 1
FENETRE_RECORD_PASSE_JOURS = 60
SPREAD_BPS_PASSE = 7.0        # 2 x 10 bps de frais + 7 bps de spread = 0,27 % (S1.3)
K_MAX_PASSE = 3
"""Positions simultanees TOUTES PAIRES, le regime sous lequel les signaux du jeu sont
compares. Il valait deja 3 — le defaut de `campagne.executer` — mais la passe ne le
NOMMAIT pas, alors que `lancer_campagne` expose `--k-max` : rien ne liait le regime de
capacite de la comparaison a celui sous lequel le gagnant serait arme. Or il decide qui
est trade : les paires sont servies dans l'ordre de volume et la capacite s'epuise au
3e creneau, donc un `--k-max` different au lancement invaliderait la selection. Passe
explicitement au moteur et consigne au tableau.

A la passe n°3 il porte un SECOND role, et c'est le meme nombre a dessein : il est
le B des signaux transversaux, le nombre de paires elues chaque jour (spec SP7 §2).
On elit autant qu'on peut tenir — un B superieur a `k_max` ferait tirer des paires
que le portefeuille refuserait, un B inferieur laisserait des creneaux vides. Les
deux valeurs viennent donc de CETTE constante, transmise a `fabrique_du_fold` comme
au moteur ; les separer ferait mesurer une selection que la capacite dement."""

GEOMETRIE = {"seuils_jours": SEUILS_JOURS, "purge_jours": PURGE_JOURS,
             "fenetre_record_jours": FENETRE_RECORD_PASSE_JOURS,
             "k_max": K_MAX_PASSE, "spread_bps": SPREAD_BPS_PASSE,
             "fee_bps": FEE_BPS_DEFAUT}
"""Ce que la passe GELEE consigne d'elle-meme, mesure et rapport lisant LA MEME
source : un tableau qui annoncerait une autre geometrie que celle mesuree serait
un faux. `geometrie_de` en tire celle d'une declaration quelconque."""

PREAMBULE_SELECTION = (
    "{n} cellules mesurees : l'edge du gagnant est optimiste par selection — "
    "la campagne (alpha, Romano-Wolf) reste l'arbitre.")
"""Le §4 de la spec, dit en face sur le livrable lui-meme."""

BANDEAU_EXPLORATOIRE = (
    "**EXPLORATOIRE — ce tableau n'arme rien.** Les variantes mesurees ici ne sont "
    "PAS dans la grille gelee et n'y entrent pas par cette passe : un franchissement "
    "n'arme RIEN — il justifie un re-gel, au coût d'un cran d'α, puis une passe "
    "confirmatoire. Aucun cran n'est consomme par ce document.")
"""Le §3 de SP8, imprime EN TETE du livrable exploratoire.

Le texte vit dans le CODE et non dans le document mesure : un document qui
choisirait son propre bandeau pourrait choisir de ne pas s'annoncer, et c'est
precisement ce que le bandeau existe pour empecher. `rapport_signaux` le recoit
et l'imprime ; il ne le decide pas.
"""

CLES_DECLAREES = ("exploratoire", "fee_bps", "spread_bps", "signaux", "variantes")
"""Ce qu'un document hypothetique doit porter. Une cle absente LEVE : un cout ou un
jeu de repli ferait mesurer autre chose que ce que la declaration annonce."""


def preambule_de_selection(n_cellules: int) -> str:
    """L'aveu de biais de selection, avec le compte REEL des cellules.

    Le nombre est CALCULE (signaux du jeu x variantes de la grille), jamais
    recopie : un compte fige mentirait des que la grille ou le jeu change, et
    c'est precisement l'ampleur du biais qu'il sert a dire. `rapport_signaux`
    recoit ce texte et l'imprime ; il ne le decide pas.

    Zero cellule LEVE : une passe qui n'a rien mesure n'a pas de biais a avouer,
    et imprimer « 0 cellules mesurees » sous un tableau vide se lirait comme une
    mesure sans selection.
    """
    if n_cellules <= 0:
        raise ValueError(f"{n_cellules} cellule(s) : une passe qui ne mesure rien "
                         "n'a pas de biais de selection a avouer")
    return PREAMBULE_SELECTION.format(n=n_cellules)


def pseudo_fold(fold: Fold) -> Fold:
    """Le fold de mesure, taille ENTIEREMENT dans le train du fold reel.

    Seuils sur les 60 premiers jours, purge d'un jour (> l'horizon maximal de
    12 h de la grille), jeu jusqu'au bout du train. `test_fin` du pseudo-fold
    est `train_fin` du fold reel : le test reel n'est jamais effleure, et c'est
    ce qui autorise la passe a tourner AVANT la campagne sans consommer
    l'echantillon sur lequel celle-ci rendra son verdict.
    """
    minimum_ms = (SEUILS_JOURS + PURGE_JOURS + 1) * JOUR_MS
    duree_ms = fold.train_fin_ms - fold.train_debut_ms
    if duree_ms < minimum_ms:
        raise ValueError(
            f"train de {duree_ms} ms ({duree_ms / JOUR_MS} j) au fold {fold.index} : la "
            f"geometrie ({SEUILS_JOURS} j de seuils, {PURGE_JOURS} j de purge, 1 j de jeu "
            f"au moins) en exige {minimum_ms // JOUR_MS}, et raccourcir la fenetre de "
            "seuils reviendrait a choisir la geometrie apres avoir vu les donnees"
        )
    return Fold(
        fold.index,
        fold.train_debut_ms,
        fold.train_debut_ms + SEUILS_JOURS * JOUR_MS,
        fold.train_debut_ms + (SEUILS_JOURS + PURGE_JOURS) * JOUR_MS,
        fold.train_fin_ms,
    )


@dataclass(frozen=True, slots=True)
class Declaration:
    """Le jeu, le cout et le bandeau d'UNE passe, geles avant sa premiere mesure.

    Les trois voyagent ensemble parce qu'ils se contredisent separement : un jeu
    mesure a un cout que le tableau n'annonce pas, ou un tableau qui s'annonce
    exploratoire en mesurant la grille gelee, seraient des faux silencieux. Le
    moteur, les baselines et l'en-tete du livrable lisent LA MEME source.
    """

    signaux: tuple[str, ...]
    fee_bps: float
    spread_bps: float
    bandeau: str = ""
    """Vide = passe normale. Le bandeau n'est pas une donnee du document mesure
    (voir `BANDEAU_EXPLORATOIRE`), c'est le mode qui le porte."""

    def __post_init__(self) -> None:
        if not self.signaux:
            raise ValueError("un jeu vide ne departage rien : la passe n'a rien a mesurer")
        inconnus = sorted(set(self.signaux) - set(NOMS_SIGNAUX))
        if inconnus:
            raise ValueError(
                f"signaux inconnus dans le jeu declare : {inconnus} (armables : "
                f"{NOMS_SIGNAUX}) — un nom hors registre leverait a la fabrique, "
                "apres le decoupage des folds et l'ouverture des bases")
        if len(set(self.signaux)) != len(self.signaux):
            raise ValueError(
                f"un signal repete dans {list(self.signaux)} : ses couples s'ecraseraient "
                "au tableau et le compte de cellules du biais de selection serait faux")
        if self.fee_bps < 0 or self.spread_bps < 0:
            raise ValueError(f"cout negatif declare : fee_bps={self.fee_bps}, "
                             f"spread_bps={self.spread_bps} — une subvention n'est pas un cout")


DECLARATION_GELEE = Declaration(SIGNAUX_PASSE, FEE_BPS_DEFAUT, SPREAD_BPS_PASSE)
"""Ce que la passe n°3 declare : son jeu, le cout VIP0 de la spec, aucun bandeau.

C'est le defaut d'`executer_la_passe` — la passe gelee reste ce qu'elle etait, et
le mode exploratoire est ce qui doit etre demande explicitement, jamais l'inverse.
"""


def geometrie_de(declaration: Declaration) -> dict:
    """La geometrie REELLEMENT portee par une passe : son cout vient de sa declaration.

    Le reste — fenetre de seuils, purge, record, capacite — ne depend pas du mode :
    une passe exploratoire mesure la MEME geometrie a un autre cout, sans quoi son
    tableau ne serait comparable a aucun des trois qui l'ont precede. Sur
    `DECLARATION_GELEE`, la fonction rend exactement `GEOMETRIE`.
    """
    return {**GEOMETRIE, "spread_bps": declaration.spread_bps, "fee_bps": declaration.fee_bps}


def declaration_de(document: dict) -> Declaration:
    """La declaration que porte un document hypothetique. Le bandeau vient du CODE."""
    return Declaration(tuple(document["signaux"]), float(document["fee_bps"]),
                       float(document["spread_bps"]), BANDEAU_EXPLORATOIRE)


def variantes_declarees(document: dict) -> list[Variante]:
    """Les variantes du document, CONSTRUITES — donc validees par leurs propres gardes.

    Elles ne passent pas par `variantes_de_grille` : ce chemin-la est celui de la
    grille GELEE, verifiee contre le registre, et croiser les deux ferait un jour
    emprunter a l'un les gardes de l'autre. Deux chemins separes, un seul gel.
    """
    spread_bps = float(document["spread_bps"])
    return [Variante(v["nom"], v["horizon_ms"], Barrieres(v["tp_pct"], v["sl_pct"]), spread_bps)
            for v in document["variantes"]]


def empreinte_declaration(document: dict) -> str:
    """sha256 canonique du document ENTIER, tronque a 16 : ce qui NOMME le livrable.

    Meme recette que `registre.hash_gel`, sans en etre un : rien n'est scelle ici,
    rien n'est oppose au registre, aucun cran d'alpha n'est engage. L'empreinte sert
    a re-identifier le tableau — deux declarations differentes ne partagent pas un
    nom de fichier, et une declaration retouchee apres coup ne peut plus se faire
    passer pour celle qui a produit le tableau deja ecrit.
    """
    return hashlib.sha256(json.dumps(document, sort_keys=True).encode()).hexdigest()[:16]


def charger_hypothetique(chemin: Path) -> dict:
    """Le document d'une passe EXPLORATOIRE : valide, et REFUSE s'il est gele.

    Double verrou, et les deux sens comptent. Un document portant `hash_gel` est
    une grille gelee : elle passe par `--grille` et `charger_grille`, qui verifient
    ses deux empreintes et l'opposent au registre ; la laisser entrer ici la
    priverait de cette verification et ferait mesurer la grille officielle sous un
    bandeau qui dit n'engager a rien. Reciproquement `"exploratoire": true` doit
    etre ECRIT : un document muet sur son statut serait exploratoire par defaut, et
    un defaut n'est pas une declaration.

    Le jeu est borne a `NOMS_SIGNAUX` et chaque variante est construite ici meme —
    `Variante` et `Barrieres` opposent leurs gardes AVANT qu'un fold ne soit
    decoupe, la ou l'echec coute une seconde au lieu d'une passe entiere.
    """
    chemin = Path(chemin)
    if not chemin.exists():
        raise FileNotFoundError(
            f"{chemin} absent : une passe exploratoire mesure un document DECLARE, "
            "versionne dans le depot avant que la mesure ne commence")
    document = json.loads(chemin.read_text())
    if "hash_gel" in document:
        raise ValueError(
            f"{chemin} porte un hash_gel : une grille GELEE se charge par `--grille` "
            "et `charger_grille`, qui verifie ses empreintes et l'oppose au registre. "
            "Le mode hypothetique ne verifie aucun gel et n'arme rien — il ne doit "
            "jamais devenir un second chemin vers la grille officielle")
    manquantes = [cle for cle in CLES_DECLAREES if cle not in document]
    if manquantes:
        raise ValueError(f"{chemin} sans {manquantes} : une declaration incomplete ferait "
                         "mesurer un cout ou un jeu de repli que personne n'a declare")
    if document["exploratoire"] is not True:
        raise ValueError(
            f'{chemin} ne declare pas "exploratoire": true — le statut s\'ecrit, il ne '
            "se deduit pas, et c'est lui qui met le bandeau sur le livrable")
    declaration_de(document)        # le jeu et les couts, valides par leurs gardes
    variantes_declarees(document)   # chaque variante, construite pour de vrai
    return document


__all__ = ["BANDEAU_EXPLORATOIRE", "DECLARATION_GELEE", "FENETRE_RECORD_PASSE_JOURS",
           "GEOMETRIE", "K_MAX_PASSE", "PREAMBULE_SELECTION", "PURGE_JOURS", "SEUILS_JOURS",
           "SIGNAUX_PASSE", "SPREAD_BPS_PASSE", "Declaration", "charger_hypothetique",
           "declaration_de", "empreinte_declaration", "geometrie_de",
           "preambule_de_selection", "pseudo_fold", "variantes_declarees"]
