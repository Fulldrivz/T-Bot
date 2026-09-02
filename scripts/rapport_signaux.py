#!/usr/bin/env python3
"""Le tableau des signaux candidats : le rendu seul, aucune decision.

Range a part de `mesurer_signaux` comme `rapport_campagne` l'est de
`lancer_campagne`, et pour la meme raison : ici « comment le resultat se lit »,
la-bas « ce qu'on en decide ». La geometrie, le critere, le gagnant et le
representant de chaque signal ARRIVENT deja choisis ; ce module n'en recalcule
aucun, et aucun mot decisionnel n'y figure.

Aucun chiffre n'est arrondi — seule difference assumee avec le format de
`grille_candidate.md`, qui affiche a 4 decimales : quatre decimales suffisent a
masquer le franchissement de la barre de 0,5 %/trade dont depend le lancement de
la campagne 1.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.excedents_campagne import sha_git_courant  # noqa: E402


def en_texte(valeur) -> str:
    """La valeur telle quelle, jamais arrondie : c'est un edge de 0,4999 lu
    « 0,50 » qui lancerait une campagne que le critere refuse."""
    return "—" if valeur is None else repr(valeur)


def _lignes_du_tableau(lignes: list[dict]) -> list[str]:
    return [
        f"| `{x['signal']}` | `{x['variante']}` | {en_texte(x['edge_net_par_trade'])} "
        f"| {en_texte(x['mediane_trades_par_fold'])} | {en_texte(x['concentration'])} "
        f"| {x['n_trades_total']} | {x['n_folds']} |"
        for x in lignes
    ]


def _preuves_du_tableau(preuves: list[dict]) -> list[str]:
    return [f"| {p['fold']} | {en_texte(p['ts_max'])} | {p['train_fin_ms']} "
            f"| {en_texte(p['marge_jours'])} |" for p in preuves]


def _exclusions_en_texte(exclusions: list[dict]) -> list[str]:
    """Les paires ecartees du pseudo-fold, AVEC leur raison chiffree.

    Une exclusion tue est une substitution silencieuse : le tableau porterait un
    univers different de celui annonce, et personne ne pourrait le savoir. Zero
    ecartee se dit « aucune », pas par une absence de ligne.
    """
    lignes = []
    for entree in exclusions:
        hors = entree["ecartees"]
        lignes.append(f"- fold {entree['fold']} : "
                      + (f"{len(hors)} paire(s) ecartee(s)" if hors else "aucune"))
        lignes += [f"  - `{x['paire']}` — {x['raison']}" for x in hors]
    return lignes


def _chiffres(couple: dict) -> str:
    return (f"edge {en_texte(couple['edge_net_par_trade'])} %/trade, mediane "
            f"{en_texte(couple['mediane_trades_par_fold'])} trades/fold, concentration "
            f"{en_texte(couple['concentration'])}")


def _barres_manquees(couple: dict, critere: dict) -> list[str]:
    """Les criteres que ce couple MANQUE, chacun nomme avec son ecart chiffre.

    Les trois chiffres etaient deja imprimes ; l'IMPUTATION ne l'etait pas, et le
    lecteur devait remonter a la section « Critere de lancement » puis refaire les
    trois comparaisons pour chacun des quatre representants. Le compte rendu de la
    passe reelle s'y est trompe : « recale uniquement sur la frequence » pour une
    cellule qui manquait AUSSI la barre d'edge, de 0.18896230141580395 point — un
    ecart relatif plus grand que celui de la frequence. Un « non » dont on ne peut
    pas relire SUR QUOI il a manque n'est pas une mesure.

    Aucun arrondi ici non plus : l'ecart est rendu par `en_texte`, comme les
    chiffres qu'il commente.
    """
    manquees = []
    edge, barre = couple["edge_net_par_trade"], critere["edge_minimal_pct"]
    if edge < barre:
        manquees.append(f"edge {en_texte(edge)} < {en_texte(barre)} : "
                        f"manque {en_texte(barre - edge)} pt")
    mediane, plancher = couple["mediane_trades_par_fold"], critere["trades_minimum_median"]
    if mediane < plancher:
        manquees.append(f"mediane {en_texte(mediane)} < {en_texte(plancher)} : "
                        f"manque {en_texte(plancher - mediane)} trades")
    concentration, plafond = couple["concentration"], critere["concentration_max"]
    if concentration > plafond:
        manquees.append(f"concentration {en_texte(concentration)} > {en_texte(plafond)} : "
                        f"depasse de {en_texte(concentration - plafond)}")
    return manquees


def _representant_en_texte(signal: str, couple: dict | None, critere: dict) -> str:
    """Une ligne par signal : ses trois chiffres, PUIS les barres qu'il manque."""
    if couple is None:
        return f"- `{signal}` : muet — aucun trade, donc aucun edge a comparer"
    manquees = _barres_manquees(couple, critere)
    if not manquees:
        return (f"- `{signal}` (`{couple['variante']}`) : {_chiffres(couple)} — "
                "passe les trois criteres")
    return (f"- `{signal}` (`{couple['variante']}`) : {_chiffres(couple)} — echoue sur "
            f"{len(manquees)} critere(s) : " + " ; ".join(manquees))


def _verdict_en_texte(vainqueur: dict | None, representants: dict[str, dict | None],
                      critere: dict) -> list[str]:
    """Le verdict, et l'ABSTENTION consignee AVEC ses chiffres ET l'imputation :
    un « non » dont on ne peut relire ni de combien ni SUR QUOI il a manque n'est
    pas une mesure."""
    if vainqueur is not None:
        return [f"**GAGNANT : `{vainqueur['signal']}`** par sa variante "
                f"`{vainqueur['variante']}` — {_chiffres(vainqueur)}.", "",
                "La campagne 1 passera CE signal sur les 5 variantes de la grille gelee."]
    detail = [_representant_en_texte(signal, couple, critere)
              for signal, couple in sorted(representants.items())]
    return ["**ABSTENTION** — aucun signal ne passe les trois criteres. Meilleur couple de "
            "chaque signal, avec les barres qu'il manque :", "", *detail, "",
            "Aucune campagne n'est lancee : le cran d'alpha reste au registre."]


def _entete(geometrie: dict, critere: dict, preuves: list[dict], ts_max, sha: str,
            exclusions: list[dict]) -> list[str]:
    """En-tete, geometrie, preuve d'etancheite PAR FOLD et paires ecartees."""
    seuils, purge = geometrie["seuils_jours"], geometrie["purge_jours"]
    return [
        "# Signaux candidats — la passe qui departage, train-only", "",
        f"Geometrie, gelee avant la mesure : pour chaque fold reel, un pseudo-fold "
        f"entierement dans le train — seuils sur train[0;{seuils} j), purge {purge} j, jeu "
        f"sur train[{seuils + purge} j; fin du train). Univers : `paires_du_fold` du "
        f"pseudo-train. Record d'indice : {geometrie['fenetre_record_jours']} jours. Cout "
        f"aller-retour = 0.27 % (spread_bps = {geometrie['spread_bps']}). Folds reels : "
        f"{len(preuves)}.", "",
        "## Preuve d'etancheite — PAR FOLD : dernier ts consomme vs frontiere de SON train", "",
        "Les trains de folds glissants se chevauchent : l'invariant est que la mesure d'un "
        "fold reste dans le train de CE fold, jamais qu'elle reste avant le premier.", "",
        "| Fold reel | ts max consomme (sortie de trade) | train_fin du fold | marge (jours) |",
        "|---|---|---|---|", *_preuves_du_tableau(preuves), "",
        f"ts max consomme, tous folds confondus : {en_texte(ts_max)} — SHA git : {sha}", "",
        "## Paires ecartees — seuil non mesurable sur la fenetre de seuils", "",
        "Une paire dont le seuil ne se mesure pas est ECARTEE du pseudo-fold entier, pour "
        "les QUATRE signaux : ils competitionnent sur le meme univers, ou la comparaison "
        "ment. Exclusion disclosee, jamais substitution silencieuse.", "",
        *_exclusions_en_texte(exclusions), "",
        "## Critere de lancement, gele AVANT toute mesure", "",
        f"edge >= {critere['edge_minimal_pct']} %/trade ET mediane >= "
        f"{critere['trades_minimum_median']} trades/fold ET concentration <= "
        f"{critere['concentration_max']}.", "",
    ]


def rendre(resultat: dict, geometrie: dict, critere: dict,
           representants: dict[str, dict | None], sha: str) -> str:
    """Le document entier, dans le format de `grille_candidate.md`."""
    return "\n".join([
        *_entete(geometrie, critere, resultat["etancheite_par_fold"],
                 resultat["ts_max_consomme"], sha, resultat["paires_ecartees_par_fold"]),
        "## Tableau brut", "",
        "| Signal | Variante | Edge net %/trade | Mediane trades/fold | Concentration "
        "| Trades totaux | Folds |", "|---|---|---|---|---|---|---|",
        *_lignes_du_tableau(resultat["lignes"]), "", "## Verdict", "",
        *_verdict_en_texte(resultat["gagnant"], representants, critere), "",
    ])


def ecrire(resultat: dict, racine_sortie: Path, geometrie: dict, critere: dict,
           representants: dict[str, dict | None]) -> None:
    """Le tableau humain et les donnees brutes, memes chiffres, sans arrondi.

    Les deux fichiers sont TOUT ce que la passe laisse derriere elle : les bases
    de chaque couple sont supprimees des leurs metriques extraites, et c'est la
    reproductibilite — le determinisme prouve par sha — qui remplace la
    retention du journal contrefactuel (voir le docstring de `mesurer_signaux`).
    """
    sha = sha_git_courant()
    racine_sortie = Path(racine_sortie)
    racine_sortie.mkdir(parents=True, exist_ok=True)
    (racine_sortie / "signaux_candidats.md").write_text(
        rendre(resultat, geometrie, critere, representants, sha))
    (racine_sortie / "signaux_candidats.json").write_text(json.dumps({
        **resultat, "sha_git": sha, "n_folds": len(resultat["etancheite_par_fold"]),
        "geometrie": geometrie, "critere": critere,
    }, indent=2, sort_keys=True))


__all__ = ["ecrire", "en_texte", "rendre"]
