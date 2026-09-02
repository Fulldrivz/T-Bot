#!/usr/bin/env python3
"""Ce que le harnais ECRIT a l'operateur : la declaration ex ante, la conduite, le rapport.

Separe du lanceur parce que rendre n'est pas decider. Aucune de ces fonctions ne lit un
registre, n'ouvre une base, ni ne choisit un code de sortie : elles mettent en forme un etat
deja arrete. Les valeurs sont ecrites SANS ARRONDI — un rapport qui arrondit ne permet plus
de rejouer le verdict qu'il presente.
"""

CONDUITE_ECRITE = """CONDUITE ECRITE — aucune variante ne passe la porte.

« 0 sur N » est un RESULTAT FINAL, consigne avec son SHA git et son hash de
grille. Aucune variante supplementaire n'est jamais evaluee sur ces donnees.
Trois continuations legitimes, et trois seulement :
  1. plus de donnees, avec la MEME grille ;
  2. une nouvelle classe d'hypotheses, sur la tranche de reserve scellee ;
  3. arret sans argent reel — l'issue par defaut.
Chaque ligne de registre divise le budget alpha par deux, gels compris : la
continuation 2 exige un re-gel, qui consomme un cran — apres elle il ne
reste de budget que pour UNE campagne, pas deux."""


def _rendre_declaration(lignes: list[dict], alpha: float) -> str:
    return "\n".join([
        f"DECLARATION EX ANTE — alpha = {alpha}, puissance 0.80",
        "| Variante | sigma | n | edge min. detectable | edge economique | sous-puissante |",
        "|---|---|---|---|---|---|",
        *(f"| {d['nom']} | {d['sigma']} | {d['n']} | {d['edge_minimal_detectable']:.6f} "
          f"| {d['edge_economique']} | {'OUI' if d['sous_puissante'] else 'non'} |"
          for d in lignes),
    ])


def _rendre_rapport(etat: dict) -> str:
    """Le rapport humain. Les valeurs sont ecrites sans arrondi."""
    lignes = [
        f"# Campagne {etat['hash_grille']}", "",
        f"- alpha du registre : {etat['alpha']}", f"- SHA git : {etat['sha_git']}",
        f"- hash des donnees : {etat['hash_donnees']}", f"- verdict : {etat['verdict']}", "",
        "## Declaration ex ante", "", _rendre_declaration(etat["declaration"], etat["alpha"]),
        "", "## Verdict par variante", "",
        "| Variante | Romano-Wolf | Bonferroni (repli) | jackknife | porte | conditions en "
        "echec | somme d_t vs BTC (non testee) | retenue |",
        "|---|---|---|---|---|---|---|---|",
        *(f"| {nom} | {etat['rw'][nom]} | {etat['bonferroni'][nom]} "
          f"| {etat['robustesse'].get(nom, 'non evalue')} | {etat['portes'][nom]['passe']} "
          f"| {', '.join(etat['portes'][nom]['echecs']) or '—'} "
          f"| {etat['portes'][nom]['seuil_economique_btc']} | {etat['retenues'][nom]} |"
          for nom in sorted(etat["portes"])),
    ]
    if etat["sous_puissantes"]:
        lignes += ["", "**Sous-puissantes (marquees, jamais retirees)** : "
                   f"{', '.join(etat['sous_puissantes'])}"]
    if not any(etat["retenues"].values()):
        lignes += ["", "## Conduite", "", "```", CONDUITE_ECRITE, "```"]
    return "\n".join(lignes) + "\n"
