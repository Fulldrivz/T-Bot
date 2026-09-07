#!/usr/bin/env python3
"""Ce qu'une campagne LIT et DECLARE avant tout run : la grille gelee, son cout, sa geometrie.

Range a part de `lancer_campagne` comme `jeu_de_passe` l'est de `mesurer_signaux`, et
pour la meme raison : ici ce qui est GELE AVANT le verdict — le document scelle, les
deux empreintes qui le protegent, le cout facture, la fenetre de record armee, et la
declaration ex ante qui dit AVANT le run laquelle des variantes est sous-puissante —
la-bas ce que la campagne decide (quel signal, quelles gardes, quel code de sortie).

La separation n'est pas cosmetique. `lancer_campagne` tenait 400 lignes sur 400 sous la
metrique de `tools/check_limits.py` — zero marge — et la dette C6/SP7 exigeait une
extraction AVANT toute retouche. Ce module la paie, et il ne deplace RIEN d'autre : pas
une ligne de comportement ne change. Le lanceur re-exporte tout ce qui vit ici, parce
qu'il reste le point d'entree unique du harnais et qu'un appelant n'a pas a savoir dans
lequel de ses modules la lecture du gel a ete rangee.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.excedents_campagne import univers_commun  # noqa: E402
from tbot.engine.barrieres import Barrieres  # noqa: E402
from tbot.validation import campagne  # noqa: E402
from tbot.validation.folds import Fold  # noqa: E402
from tbot.validation.registre import hash_gel, hash_grille  # noqa: E402

RACINE = Path(__file__).resolve().parent.parent
GRILLE_GELEE = RACINE / "data" / "grille_gelee.json"

SPREAD_BPS_DEFAUT = 7.0
"""Spread facture par la campagne, en bps. Avec FEE_BPS_DEFAUT = 10, l'aller-retour vaut
2 x 10 + 7 = 27 bps = 0,27 %, soit exactement PLANCHER_COUT_PCT — le plancher du S1.3.

Le plancher MESURE vaut 0,2504 % (0,20 % de frais + 0,0504 % de spread median) ; la spec
l'arrondit vers le haut a 0,27 % « pour couvrir un slippage jamais mesure ». A 5,0 bps la
campagne facturait 0,2500 % l'aller-retour, c'est-a-dire le spread median NU : la marge de
slippage que la spec avait ajoutee pour proteger la barre etait perdue entre la passe de gel
(qui facture bien 0,27 %) et la campagne qui juge la grille gelee — 0,02 point de % par
aller-retour, 8,0 % du cout facture.

Le sous-facturage n'est pas symetrique : une strategie sous barrieres tourne bien plus vite
qu'un buy-and-hold, donc facturer moins abaisse la barre d'autant plus que la strategie trade —
exactement le cote que la marge existe pour proteger. Et les paires reellement tradees ont un
spread plus large que la mediane, jamais plus etroit."""


FENETRE_RECORD_JOURS = 60
"""Fenetre de record des signaux d'indice en campagne, en jours. ECART ASSUME A LA SPEC §4.

La spec fait autorite sur 90 : « R = longueur du train (90 j) » pour `creux_de_marche`, « R =
90 j, miroir exact » pour `sommet_de_marche`. La passe qui DEPARTAGE les signaux ne peut pas
mesurer R = 90 — son pseudo-fold joue les jours 61 a 90 du train, donc `IndiceDeMarche._fenetre`
leve des la premiere decision (folds reels 0, 1, 2 : « fenetre de 90 j demandee, 61 jour(s)
clos »). Le signal MESURABLE doit etre le signal DEPLOYABLE, ou la passe ne mesure rien.

L'ecart n'est pas formel. `record_bas(R=90)` implique `record_bas(R=60)` — un plus-bas sur 90 j
est un plus-bas sur 60 j, jamais l'inverse — donc le deploye serait STRICTEMENT plus rare que
le mesure. Mesure de la vague finale sur les fenetres de TEST des 15 folds reels : R = 60 ouvre
37 jours sur 450, R = 90 en ouvre 30, soit -19 %, et deux folds sur quinze (1 et 6) ne
tireraient jamais a R = 90 alors qu'ils tirent a R = 60. Un GO decerne a 60 aurait donc ete
execute a 90 : une frequence plus basse que celle qui a franchi la barre des 30 trades/fold, et
des evenements plus profonds dont l'edge n'a jamais ete mesure.

R = 60 laisse en outre 30 jours de marge a la premiere decision du test (90 jours clos, fenetre
de 60) la ou R = 90 tenait a ZERO — la campagne mourait a sa premiere decision si train_jours,
l'embargo ou R bougeaient d'un jour. Plus courte encore, la fenetre jugerait « record » un
plus-bas de quinze jours. Epinglee par test, et egale a
`mesurer_signaux.FENETRE_RECORD_PASSE_JOURS`."""


def charger_grille(chemin: Path = GRILLE_GELEE) -> dict:
    """Le document gele : variantes, mesures, et les DEUX empreintes. `hash_grille` couvre les
    variantes (interface close de la tache 13) ; `hash_gel` couvre le document entier — sans lui,
    truquer un `n` ne ferait diverger aucune empreinte, alors qu'il decide du marquage."""
    chemin = Path(chemin)
    if not chemin.exists():
        raise FileNotFoundError(
            f"{chemin} absent : la grille n'est pas gelee. Le gel est un geste humain "
            "(`parametriser_grille.py --geler`), et aucun verdict ne le precede")
    contenu = json.loads(chemin.read_text())
    for cle, recalcule in (("hash_grille", hash_grille(contenu["variantes"])),
                           ("hash_gel", hash_gel(contenu))):
        if contenu[cle] != recalcule:
            raise ValueError(
                f"{cle} incoherent dans {chemin} : {contenu[cle]} annonce, {recalcule} "
                "recalcule — le fichier a ete retouche apres le gel")
    return contenu


def variantes_de_grille(grille: dict, spread_bps: float = SPREAD_BPS_DEFAUT) -> list:
    """Les variantes gelees, telles quelles. Aucune ajoutee, aucune retiree."""
    return [campagne.Variante(v["nom"], v["horizon_ms"],
                              Barrieres(v["tp_pct"], v["sl_pct"]), spread_bps)
            for v in grille["variantes"]]


def mesures_de_grille(grille: dict) -> list[dict]:
    """`sigma` et `n` scelles au gel, une entree par variante. Absents, la declaration ex ante
    ne s'imprime pas — et c'est elle qui dit AVANT le run laquelle des variantes est
    sous-puissante ; un sigma de repli ferait passer une variante non mesuree pour mesuree."""
    mesures = grille.get("mesures")
    if not mesures:
        raise ValueError("aucune mesure (sigma, n) scellee au gel : sans elle la sous-puissance "
                         "ne serait connue qu'apres coup, trop tard pour etre une declaration")
    attendus = {v["nom"] for v in grille["variantes"]}
    manquantes = attendus - {m["nom"] for m in mesures}
    if manquantes:
        raise ValueError(f"mesures manquantes pour {sorted(manquantes)}")
    return [m for m in mesures if m["nom"] in attendus]


def declaration_ex_ante(variantes: list[dict], alpha: float, edge_economique: float) -> list[dict]:
    """Effet minimal detectable de chaque variante, en regard de l'edge requis. Une variante
    dont la porte STATISTIQUE depasse la porte ECONOMIQUE est marquee sous-puissante : son echec
    ulterieur ne dira rien de son edge, il dira que la campagne n'a pas pu le voir."""
    if not variantes:
        raise ValueError("aucune variante a declarer : une grille vide ne se lance pas")
    if edge_economique <= 0.0:
        raise ValueError(f"edge_economique doit etre strictement positif, recu {edge_economique}")
    emds = {v["nom"]: campagne.effet_minimal_detectable(v["sigma"], v["n"], alpha)
            for v in variantes}
    return [{"nom": v["nom"], "sigma": v["sigma"], "n": v["n"],
             "edge_minimal_detectable": emds[v["nom"]], "edge_economique": edge_economique,
             "sous_puissante": emds[v["nom"]] > edge_economique} for v in variantes]


class MarchesParesseux:
    """Mapping fold -> (univers, prix, minutes), CACHE-DE-UN, paresseux.

    Range ici plutot que dans `excedents_campagne` (qu'elle importe pour `univers_commun`) :
    le lanceur avait epuise sa marge de 400 lignes (SP7), et cette classe sert le meme role
    que `charger_grille` — armer une campagne avant qu'elle tourne — sans en etre le calcul.

    `__getitem__(index)` recharge `univers_commun` des que l'index demande differe du
    DERNIER servi — y compris un retour a un fold deja vu : ce n'est pas un defaut, c'est
    le prix du flux. Precalculer `{f.index: univers_commun(...) for f in folds}` retenait
    les prix/minutes de TOUS les folds a la fois (~100,9 Mo/fold, dette gelee depuis SP4) ;
    au-dela d'~19 folds le budget de ~3 Go explosait. Un consommateur FOLD-MAJEUR
    (`excedents_toutes_variantes`) n'accede jamais qu'a UN seul index par fold : le
    cache-de-un ne recharge donc jamais deux fois le meme dans son usage reel.
    """

    def __init__(self, racine_klines: Path, folds: list[Fold]) -> None:
        self._racine_klines = Path(racine_klines)
        self._folds = {f.index: f for f in folds}
        self._index: int | None = None
        self._marche: tuple[list[str], dict, dict] | None = None

    def __getitem__(self, index: int) -> tuple[list[str], dict, dict]:
        if index != self._index:
            self._marche = univers_commun(self._racine_klines, self._folds[index])
            self._index = index
        return self._marche


__all__ = ["FENETRE_RECORD_JOURS", "GRILLE_GELEE", "SPREAD_BPS_DEFAUT", "MarchesParesseux",
           "charger_grille", "declaration_ex_ante", "mesures_de_grille", "variantes_de_grille"]
