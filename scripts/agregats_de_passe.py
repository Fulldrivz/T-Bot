#!/usr/bin/env python3
"""Ce qu'une passe COMPTE : l'univers mesurable de chaque fold, puis les agregats.

Range a part de `mesurer_signaux` comme `decomposition_signaux` et `rapport_signaux`
le sont deja, et pour une raison de meme nature : ici « ce que les mesures donnent »,
la-bas « ce qu'on en decide ». Aucune barre n'est opposee dans ce module, aucun
representant ni aucun gagnant n'y est choisi. Il filtre, il compte, il moyenne — et
il LEVE quand une donnee manque, jamais il ne la comble. La DECISION (critere gele,
representants, gagnant, gardes, codes de sortie, CLI) reste au script.

La coupe n'est pas cosmetique. `mesurer_signaux` tenait 400 lignes sur 400 sous la
metrique de `tools/check_limits.py` — zero marge — et le constat n°3 de la revue SP8
en tirait la consequence : toute retouche future y est precedee d'une extraction
OBLIGATOIRE. Ce module paie cette dette AVANT que l'amendement de SP9 ne touche la
porte, et il ne deplace RIEN d'autre : pas une ligne de comportement ne change.
"""

import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.armement_signaux import univers_mesurable  # noqa: E402
from scripts.decomposition_signaux import cumul_par_paire, par_fold  # noqa: E402
from scripts.jeu_de_passe import pseudo_fold  # noqa: E402
from tbot.validation.folds import Fold  # noqa: E402
from tbot.validation.marche_du_fold import paires_du_fold  # noqa: E402


def univers_par_fold(
    racine_klines: Path, folds: list[Fold],
) -> tuple[dict[int, list[str]], list[dict]]:
    """Un univers filtre par pseudo-fold, et la disclosure qui l'accompagne.

    Un univers VIDE apres filtrage arrete la passe en nommant le fold : il ne porte
    aucun seuil mesurable, et le taire ferait juger le jeu entier sur rien.
    """
    univers: dict[int, list[str]] = {}
    exclusions: list[dict] = []
    for fold in folds:
        pseudo = pseudo_fold(fold)
        retenues, ecartees = univers_mesurable(
            racine_klines, pseudo, paires_du_fold(racine_klines, pseudo))
        if not retenues:
            raise ValueError(
                f"univers vide au fold {fold.index} apres le filtre de mesurabilite : "
                f"{len(ecartees)} paire(s) ecartee(s), aucune ne porte de seuil mesurable "
                "sur sa fenetre de seuils")
        univers[pseudo.index] = retenues
        exclusions.append({"fold": pseudo.index, "ecartees": ecartees})
    return univers, exclusions


def agreger(par_couple: dict[tuple, dict]) -> list[dict]:
    """Une ligne par (signal, variante), tous folds confondus, ET sa decomposition.

    L'edge est la moyenne de TOUS les edges concatenes : la ponderation par trade
    est acquise par construction, la ou une moyenne de moyennes par fold donnerait
    le meme poids a un fold de 3 trades qu'a un fold de 300. La concentration porte
    sur les jours de TOUS les folds, en LISTE et non en dictionnaire fusionne : deux
    folds peuvent porter la meme cle de jour. Une ligne sans trade n'a pas d'edge —
    `None`, jamais 0.0, qui se lirait comme une mesure et se comparerait a la barre.

    Les agregats seuls ne suffisaient pas : un artefact de decision doit etre
    auditable SANS re-calcul, et le tableau precedent n'ecrivait que sept scalaires
    par ligne. `par_fold`, `trades_par_paire` et `jours_avec_trade` accompagnent
    donc chaque ligne — ils disent sur combien de paires et de journees de marche
    reposent reellement les trades comptes, ce qu'un `n_trades_total` de 219 ne dit
    pas quand ces 219 tirages viennent de 3 paires et de 30 jours.

    La CENSURE dit quelle part de ces trades n'a pas fini sa course, la cloture du
    fold les ayant fermes : structurelle aux horizons longs, elle ne se contourne
    pas — elle s'affiche, a cote de l'edge qu'elle explique en partie."""
    groupes: dict[tuple[str, str], list[tuple[int, dict]]] = {}
    # Tri par la CLE seule : c'est l'ordre de concatenation des edges, donc
    # l'ordre de sommation en virgule flottante, donc la reproductibilite.
    for (signal, variante, fold), mesure in sorted(par_couple.items(), key=lambda kv: kv[0]):
        groupes.setdefault((signal, variante), []).append((fold, mesure))
    lignes = []
    for (signal, variante), couples in sorted(groupes.items()):
        mesures = [m for _index, m in couples]
        edges = [e for m in mesures for e in m["edges"]]
        charges = [abs(v) for m in mesures for v in m["pnl_par_jour"].values()]
        total = sum(charges)
        trades = [m["n_trades"] for m in mesures]
        n_trades = sum(trades)
        censures = sum(m["n_fin_de_fold"] for m in mesures)
        lignes.append({
            "signal": signal,
            "variante": variante,
            "edge_net_par_trade": sum(edges) / len(edges) if edges else None,
            "mediane_trades_par_fold": statistics.median(trades),
            "concentration": max(charges) / total if total > 0.0 else 0.0,
            # Rapport de COMPTES, jamais moyenne des parts : celle-ci donnerait le
            # meme poids a un fold de 3 trades qu'a un fold de 300.
            "censure": censures / n_trades if n_trades else None,
            "n_trades_total": n_trades,
            "n_folds": len(mesures),
            "jours_avec_trade": sum(m["jours_avec_trade"] for m in mesures),
            "trades_par_paire": cumul_par_paire(mesures),
            "par_fold": par_fold(couples),
        })
    return lignes


__all__ = ["agreger", "univers_par_fold"]
