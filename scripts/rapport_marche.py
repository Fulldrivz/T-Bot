#!/usr/bin/env python3
"""Le rapport de la marche a reculons : comptes, trous, divergences.

Range a part de `marche_archives.py` comme `rendu_poste` l'est de
`poste_visuel` : la-bas la MECANIQUE (mois, manifeste, regle d'arret), ici le
seul rendu de texte. La separation tient les deux fichiers loin des 400 lignes
et garde la mecanique lisible sans traverser le formatage.

Jamais un mot de rendement (doctrine SP10) : la marche calcule une borne et
compte des bougies, elle ne mesure aucune performance.
"""

from scripts.marche_archives import ResultatMarche, formater_mois, mois_suivant

NOM_RAPPORT = "rapport_extension.md"


def _section_trous(trous: list[tuple[str, str]]) -> list[str]:
    if not trous:
        return []
    lignes = ["", f"## Trous d'archives ({len(trous)})", ""]
    return lignes + [f"- {symbole} : {mois}" for symbole, mois in trous]


def _section_divergences(divergences: list[tuple[str, str, int]]) -> list[str]:
    """Ce que l'archive a CHANGE sur des bougies deja au magasin (ruling C20).

    Un COMPTAGE, jamais une mesure. La section est toujours rendue, meme a zero :
    l'absence de section se lirait comme « pas verifie », pas comme « aucun
    ecart ». Seuls les couples a compte non nul sont nommes."""
    total = sum(n for _, _, n in divergences)
    lignes = ["", f"## Bougies divergentes (archive vs magasin) : {total}", ""]
    if not divergences:
        return [*lignes, "- aucune : l'archive rend les memes valeurs que le magasin"]
    return lignes + [f"- {symbole} {mois} : {n}" for symbole, mois, n in divergences]


def rendre_rapport(resultat: ResultatMarche, symboles: list[str]) -> str:
    """Comptes, couvertures, mois — jamais un mot de rendement (doctrine
    SP10 : la marche calcule une borne, elle ne mesure rien)."""
    lignes = [
        "# Rapport d'extension du magasin", "", "## Marche a reculons", "",
        f"- Univers eligible (bucket d'archives) : {len(symboles)} symboles",
        f"- Mois de depart : {formater_mois(resultat.jusqua)} "
        "(dernier mois du magasin, sauf --jusqua explicite)",
        f"- Mois couverts : {len(resultat.mois_couverts)}",
    ]
    if resultat.arret_mecanique:
        lignes.append(
            f"- Mois d'arret : {formater_mois(resultat.mois_arret)} — motif : {resultat.motif}"
        )
        lignes.append(
            f"- debut_ms de la campagne suivante : {resultat.debut_ms} "
            f"(premier ms UTC de {formater_mois(mois_suivant(resultat.mois_arret))})"
        )
    else:
        lignes.append(
            f"- Arret NON mecanique : {resultat.motif} — "
            "AUCUNE borne n'est etablie par ce run (pas un geste du controleur)"
        )
    lignes += ["", "## Comptes de paires mesurables par mois", "",
               "| Mois | Paires mesurables |", "|---|---|"]
    lignes += [f"| {mois} | {resultat.comptes[mois]} |" for mois in sorted(resultat.comptes)]
    lignes += _section_trous(resultat.trous)
    lignes += _section_divergences(resultat.divergences)
    return "\n".join(lignes) + "\n"
