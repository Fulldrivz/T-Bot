#!/usr/bin/env python3
"""Ce qu'un couple (signal, variante, fold) a produit, et sa DECOMPOSITION.

Range a part de `mesurer_signaux` comme `rapport_signaux` l'est de lui, et pour
une raison de meme nature : ici « ce que le ledger dit du couple », la-bas « ce
qu'on en agrege et ce qu'on en decide ». Aucun critere, aucun gagnant, aucun mot
decisionnel n'y figure — le module lit et compte, il ne compare rien a une barre.

L'existence de ce module est le remede a un defaut mesure : la passe n'ecrivait
que sept scalaires par (signal, variante), et departager « 219 tirages
independants » de « 3 paires sur ~30 jours de marche » a exige de RE-EXECUTER un
fold entier (95 s) pour une seule cellule. L'information etait pourtant deja en
memoire a chaque couple ; seule la recopie manquait. Un artefact de decision doit
etre auditable sans re-calcul.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.excedents_campagne import courbe_strategie  # noqa: E402
from tbot.core.costs import FEE_BPS_DEFAUT  # noqa: E402
from tbot.core.ledger import Ledger  # noqa: E402
from tbot.validation import campagne  # noqa: E402
from tbot.validation.campagne import Variante, run_id_de  # noqa: E402
from tbot.validation.folds import Fold  # noqa: E402
from tbot.validation.pas_de_campagne import MOTIF_FIN_DE_FOLD  # noqa: E402
from tbot.validation.verdict import ResultatFold  # noqa: E402

TOLERANCE_CROISEMENT = 1e-9
"""Ecart tolere entre le rendement rendu par le MOTEUR et celui relu du LEDGER.

Les deux somment exactement les memes trades dans des ordres differents —
`Ledger.cash()` ligne a ligne, la courbe jour par jour — donc seuls les derniers
bits peuvent differer. C'est la meme tolerance que celle de la reconciliation."""


def trades_par_paire(lignes: list[dict]) -> dict[str, int]:
    """Combien de trades chaque paire a porte. Trie par nom : ordre stable au json."""
    compte: dict[str, int] = {}
    for ligne in lignes:
        paire = str(ligne["pair"])
        compte[paire] = compte.get(paire, 0) + 1
    return dict(sorted(compte.items()))


def cumul_par_paire(mesures: list[dict]) -> dict[str, int]:
    """Les trades d'un (signal, variante), par paire, tous folds confondus."""
    cumul: dict[str, int] = {}
    for m in mesures:
        for paire, compte in m["trades_par_paire"].items():
            cumul[paire] = cumul.get(paire, 0) + compte
    return dict(sorted(cumul.items()))


def par_fold(couples: list[tuple[int, dict]]) -> list[dict]:
    """La decomposition FOLD PAR FOLD d'un (signal, variante).

    L'edge est rendu comme MOYENNE du fold accompagnee de son `n_trades` : les deux
    ensemble redonnent exactement l'agregat (somme des edges = moyenne x n), donc
    « combien de folds sont positifs », « le signe tient-il sans le meilleur fold »
    et « la mediane vient-elle de quels folds » se relisent sans re-executer la
    passe. Publier les 219 a 10 995 edges bruts de chaque cellule ne repondrait a
    rien de plus et rendrait l'artefact illisible.

    `n_fin_de_fold` y figure au meme titre : la censure d'une cellule est un
    RAPPORT DE COMPTES, et sans son numerateur par fold on ne saurait pas si elle
    vient d'un fold entier coupe ou d'une queue repartie partout.
    """
    return [{"fold": index,
             "n_trades": m["n_trades"],
             "edge_net_par_trade": sum(m["edges"]) / len(m["edges"]) if m["edges"] else None,
             "jours_avec_trade": m["jours_avec_trade"],
             "n_fin_de_fold": m["n_fin_de_fold"],
             "trades_par_paire": m["trades_par_paire"]}
            for index, m in sorted(couples, key=lambda x: x[0])]


def _croiser(mesure: dict, moteur: ResultatFold, run_id: str) -> None:
    """Le chiffre du MOTEUR contre celui du LEDGER. Divergence => on s'arrete.

    Le retour de `campagne.executer` etait jete : la passe re-derivait tout du
    ledger seul, via un `run_id` reconstruit INDEPENDAMMENT. Aucun croisement, et
    le mode d'echec etait silencieux — un `run_id` ou un prefixe divergents
    rendaient 0 ligne, `courbe_strategie` ne levait pas (elle ne leve que sur un
    trade sans sortie), l'edge valait `None`, et le rapport ecrivait « muet —
    aucun trade ». Un cablage casse se lisait comme une mesure. Le depot valorise
    partout le chemin independant : `Ledger.cash()` existe explicitement pour
    cela, et le legacy est condamne pour ses quatre sommes de PnL divergentes.
    Ici les deux chemins existaient et un seul etait lu.
    """
    if mesure["n_trades"] == 0 and moteur.rendement != 0.0:
        raise ValueError(
            f"croisement rompu sur {run_id!r} : le moteur rend un rendement de "
            f"{moteur.rendement} et le ledger relu ne porte AUCUN trade — un cablage "
            "casse se lirait comme un signal muet")
    ecart = abs(moteur.rendement - mesure["rendement"])
    if ecart > TOLERANCE_CROISEMENT:
        raise ValueError(
            f"croisement rompu sur {run_id!r} : rendement {moteur.rendement} rendu par le "
            f"moteur contre {mesure['rendement']} relu du ledger, ecart {ecart} — deux "
            "chiffres divergents sur le meme ledger, c'est le defaut du legacy")


def mesurer_couple(racine_bases: Path, prefixe: str, pseudo: Fold, variante: Variante,
                   moteur: ResultatFold, fee_bps: float = FEE_BPS_DEFAUT) -> dict:
    """Ce qu'un couple (signal, variante, fold) a produit, lu du LEDGER seul.

    Aucun PnL n'est recalcule ici : `courbe_strategie` est la meme lecture que celle
    dont la campagne tire ses excedents — deux chiffres divergents sur le meme ledger,
    c'est le defaut du legacy. `ts_max` vaut None quand le couple n'a rien trade : une
    absence, jamais un zero qui se comparerait a la frontiere du train.

    `trades_par_paire` et `jours_avec_trade` sont la decomposition du couple : sur
    combien de paires et de journees de marche reposent reellement les trades
    comptes. Elles viennent de ce que la lecture avait deja en main — le ledger
    porte la paire de chaque ligne, `courbe_strategie` range ses edges au jour.

    `censure` est la part des trades fermes par la CLOTURE du fold et non par une
    barriere — au sens de l'analyse de survie. Elle est lue des MEMES lignes que
    `ts_max`, sans un seul recalcul, et elle croit avec l'horizon : a 7 jours dans
    une fenetre de jeu de 29, un quart des entrees en releve. Un couple sans trade
    n'a rien censure (0.0) ; c'est l'AGREGAT d'une cellule muette qui vaut `None`,
    parce qu'une part de rien ne se compare a rien.

    `moteur` est le `ResultatFold` que `campagne.executer` vient de rendre pour ce
    couple : il est CROISE avec la lecture du ledger avant tout retour. Voir
    `_croiser` pour le mode d'echec que ce croisement ferme.

    `fee_bps` est le taux sous lequel le ledger a ete ECRIT — la lecture le rend a
    `courbe_strategie`, qui refuse un ledger facture a un autre taux.
    """
    chemin_ledger = Path(racine_bases) / "ledger.sqlite"
    run_id = run_id_de(pseudo.index, variante, prefixe)
    rejeu = courbe_strategie(chemin_ledger, run_id, pseudo, fee_bps)
    ledger = Ledger(chemin_ledger, run_id, campagne.CAPITAL_BASE, fee_bps)
    try:
        lignes = ledger.raw_rows()
    finally:
        # Ferme AVANT que le pilote ne supprime le repertoire du couple : `rmtree`
        # sur une base encore ouverte ne rend pas ses blocs au systeme de fichiers.
        ledger.close()
    equity, precedent, pnl_par_jour = rejeu.courbe.equity_par_jour, 1.0, {}
    for jour in sorted(equity):
        pnl_par_jour[jour] = equity[jour] - precedent
        precedent = equity[jour]
    censures = sum(1 for ligne in lignes if ligne["exit_reason"] == MOTIF_FIN_DE_FOLD)
    mesure = {
        "edges": [e for jour in sorted(rejeu.edges_par_jour) for e in rejeu.edges_par_jour[jour]],
        "pnl_par_jour": pnl_par_jour,
        "n_trades": rejeu.n_trades,
        "rendement": precedent - 1.0,     # equity finale du fold, en multiple du capital
        "ts_max": max((int(ligne["exit_ts_ms"]) for ligne in lignes), default=None),
        "trades_par_paire": trades_par_paire(lignes),
        "jours_avec_trade": sum(1 for jour in rejeu.edges_par_jour if rejeu.edges_par_jour[jour]),
        "n_fin_de_fold": censures,
        "censure": censures / rejeu.n_trades if rejeu.n_trades else 0.0,
    }
    _croiser(mesure, moteur, run_id)
    return mesure


__all__ = ["cumul_par_paire", "mesurer_couple", "par_fold", "trades_par_paire"]
