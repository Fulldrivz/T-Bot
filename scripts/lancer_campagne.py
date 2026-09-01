#!/usr/bin/env python3
"""Le lanceur : le point d'entree unique qui rend le verdict.

Trois campagnes a FWER 5 % font 14,3 % de chance globale d'engager de l'argent sur du bruit. Une
regle ecrite en markdown n'est pas contraignante ; un lanceur qui LIT le registre et REFUSE de
produire un verdict hors grille l'est. C'est aussi le seul endroit ou la porte d'acceptation
complete est assemblee : les quatre baselines battues EN CONJONCTION, net de couts.

Neuf etapes, dans un ordre impose et non choisi : (1) grille gelee confrontee au registre ; (2)
declaration ex ante imprimee AVANT tout run — une variante dont la porte statistique depasse la
porte economique est MARQUEE sous-puissante, jamais retiree, la retirer reviendrait a modifier la
grille gelee ; (3) campagne ; (4) quatre baselines et excedents journaliers ; (5) Romano-Wolf au
budget du registre, Bonferroni affiche a cote ; (6) jackknife de bloc ; (7) porte complete ; (8)
verdict consigne ; (9) code de sortie non nul des qu'une garde tombe ou que le verdict est 0/N.

Fail-closed partout. Un `PuissanceInsuffisante` n'est JAMAIS lu comme « pas d'edge » : la variante
est marquee sous-puissante jusque dans le verdict. Aucun ordre reel, aucune strategie : la
strategie est injectee (SP4 la livrera).
"""

import argparse
import json
import sys
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.excedents_campagne import (  # noqa: E402
    BASELINES,
    empreinte_donnees,
    excedents_de_variante,
    longueur_bloc_jours,
    sha_git_courant,
    univers_commun,
)
from tbot.engine.barrieres import Barrieres  # noqa: E402
from tbot.validation import bootstrap, campagne, jackknife, romano_wolf  # noqa: E402
from tbot.validation.folds import Fold, decouper  # noqa: E402
from tbot.validation.journal_campagne import JournalSature  # noqa: E402
from tbot.validation.registre import Registre, hash_gel, hash_grille  # noqa: E402

RACINE = Path(__file__).resolve().parent.parent
GRILLE_GELEE = RACINE / "data" / "grille_gelee.json"
REGISTRE = RACINE / "data" / "registre_campagnes.jsonl"
KLINES = RACINE / "data" / "klines"

CAMPAGNES_MAX = 3


class _RegistreDeReference:
    """Registre fictif de N lignes, sans fichier : il INTERROGE `Registre.alpha_disponible`
    au lieu d'en recopier la formule, pour que le plancher suive toute revision du budget de
    `registre.py` au lieu de diverger le jour ou l'une des deux copies bouge."""

    def __init__(self, lignes: int) -> None:
        self._lignes = [None] * lignes

    def campagnes(self) -> list:
        return self._lignes


ALPHA_PLANCHER = Registre.alpha_disponible(_RegistreDeReference(CAMPAGNES_MAX))
"""Budget restant a la CAMPAGNES_MAX-ieme campagne, LU du registre. Un cran se paie a la LIGNE,
gels compris : apres la declaration de gel et CAMPAGNES_MAX - 1 verdicts il reste exactement
cette valeur, et en dessous la suivante serait une variante de plus, pas une campagne.
Corollaire : une continuation qui RE-GELE consomme un cran, il n'en reste alors que deux."""

EDGE_ECONOMIQUE_PCT = 0.5
"""Edge moyen net exige par trade (S7.5) : la porte ECONOMIQUE, a laquelle la declaration ex
ante compare l'effet minimal DETECTABLE."""

N_TIRAGES = 20_000
SPREAD_BPS_DEFAUT = 5.0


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


def verifier_avant_run(registre: Registre, hash_execute: str) -> float:
    """Les deux gardes qui precedent tout calcul : la grille, puis le budget. Rend l'alpha
    disponible. `verifier_grille` leve sur un registre vide : sans declaration prealable, il
    n'existe rien contre quoi verifier la grille."""
    registre.verifier_grille(hash_execute)
    alpha = registre.alpha_disponible()
    if alpha < ALPHA_PLANCHER:
        raise ValueError(f"budget de multiplicite epuise : alpha disponible {alpha} < "
                         f"{ALPHA_PLANCHER} apres {len(registre.campagnes())} lignes de registre "
                         f"— chaque ligne (gel compris) divise le budget par deux, et "
                         f"{CAMPAGNES_MAX} verdicts au plus tiennent au-dessus du plancher")
    return alpha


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


def _rendre_declaration(lignes: list[dict], alpha: float) -> str:
    return "\n".join([
        f"DECLARATION EX ANTE — alpha = {alpha}, puissance 0.80",
        "| Variante | sigma | n | edge min. detectable | edge economique | sous-puissante |",
        "|---|---|---|---|---|---|",
        *(f"| {d['nom']} | {d['sigma']} | {d['n']} | {d['edge_minimal_detectable']:.6f} "
          f"| {d['edge_economique']} | {'OUI' if d['sous_puissante'] else 'non'} |"
          for d in lignes),
    ])


def porte_complete(
    excedents: dict[str, dict[int, float]], rendement_net: float, alpha: float,
    longueur_bloc: int, n_tirages: int = N_TIRAGES, graine: int = 0,
) -> dict:
    """Les quatre baselines en conjonction, plus le rendement absolu net.

    Chaque condition qui echoue est NOMMEE : un booleen agrege muet laisserait l'operateur deviner
    laquelle des quatre a manque. Le seuil economique BTC est un point-estime AFFICHE, declare non
    teste : il ne ferme aucune porte.
    """
    manquantes = [b for b in BASELINES if b not in excedents]
    if manquantes:
        raise ValueError(
            f"baseline(s) absente(s) : {manquantes} — la conjonction n'accorde aucune "
            "moyenne, et une baseline manquante l'affaiblirait en silence"
        )
    conditions = {}
    for baseline in BASELINES:
        bootstrap.exiger_puissance(excedents[baseline])
        conditions[f"excedent_{baseline}"] = bootstrap.borne_basse(
            excedents[baseline], longueur_bloc, alpha, n_tirages, graine) > 0.0
    conditions["rendement_absolu_net"] = rendement_net > 0.0
    return {
        "conditions": conditions,
        "echecs": sorted(nom for nom, ok in conditions.items() if not ok),
        "passe": all(conditions.values()),
        "seuil_economique_btc": sum(excedents["buy_and_hold_btc"].values()),
        "seuil_economique_btc_teste": False,
    }


def consigner_verdict(
    registre: Registre, hash_grille: str, alpha: float, retenues: dict[str, bool],
    sha_git: str, hash_donnees: str, sous_puissantes: list[str] | tuple[str, ...] = (),
) -> str:
    """Le verdict au registre, append-only : immuable par construction.

    Les sous-puissantes sont nommees DANS le verdict : sans cela, leur echec statistique se
    relirait plus tard comme une absence d'edge.
    """
    verdict = f"{sum(1 for garde in retenues.values() if garde)}/{len(retenues)}"
    if sous_puissantes:
        verdict += f" — sous-puissantes : {', '.join(sorted(sous_puissantes))}"
    registre.enregistrer(hash_grille, alpha, verdict, sha_git, hash_donnees)
    return verdict


def code_de_sortie(retenues: dict[str, bool]) -> int:
    """0 seulement si une variante au moins est retenue. « 0 sur N » est un resultat honnete et
    final, et reste un echec pour le script appelant.
    """
    return 0 if any(retenues.values()) else 1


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


def _correction_multiplicite(excedents, bloc, alpha, n_tirages, graine):
    """Romano-Wolf par baseline, Bonferroni affiche a cote. Aucune correction ENTRE les quatre
    baselines : elles sont exigees en conjonction. La correction porte sur les VARIANTES, qui
    partagent les memes jours — c'est ce partage que Romano-Wolf absorbe sans l'estimer.
    """
    retenues, replis = dict.fromkeys(excedents, True), dict.fromkeys(excedents, True)
    for baseline in BASELINES:
        par_variante = {nom: exc[baseline] for nom, exc in excedents.items()}
        rw = romano_wolf.romano_wolf(par_variante, bloc, alpha, n_tirages, graine)
        bf = romano_wolf.bonferroni(par_variante, bloc, alpha, n_tirages, graine)
        for nom in retenues:
            retenues[nom], replis[nom] = retenues[nom] and rw[nom], replis[nom] and bf[nom]
    return retenues, replis


def _portes(excedents, rendements, alpha, bloc, n_tirages, graine):
    """La porte de chaque variante. `PuissanceInsuffisante` MARQUE, ne conclut pas."""
    portes, sous_puissantes = {}, []
    for nom, exc in excedents.items():
        try:
            portes[nom] = porte_complete(exc, rendements[nom], alpha, bloc, n_tirages, graine)
        except bootstrap.PuissanceInsuffisante as manque:
            # Pas un refus ordinaire : les donnees ne portent pas d'intervalle.
            sous_puissantes.append(nom)
            portes[nom] = {
                "conditions": {}, "echecs": ["puissance_insuffisante"], "passe": False,
                "motif": str(manque), "seuil_economique_btc_teste": False,
                "seuil_economique_btc": sum(exc["buy_and_hold_btc"].values()),
            }
    return portes, sous_puissantes


def _analyser(excedents, rendements, declaration, alpha, bloc, n_tirages, graine) -> dict:
    """Etapes 5 a 7 : multiplicite, robustesse, porte. Rend l'etat du verdict."""
    rw, bonf = _correction_multiplicite(excedents, bloc, alpha, n_tirages, graine)
    print(f"      Romano-Wolf {rw} | Bonferroni (repli) {bonf}")
    print("[6/9] jackknife de bloc sur les variantes retenues")
    robustesse = {
        nom: all(jackknife.jackknife_de_bloc(excedents[nom][b], bloc, alpha,
                                             n_tirages=n_tirages, graine=graine).tient
                 for b in BASELINES)
        for nom in excedents if rw[nom]
    }
    print("[7/9] porte : quatre baselines en conjonction, net de couts")
    portes, sous_run = _portes(excedents, rendements, alpha, bloc, n_tirages, graine)
    retenues = {nom: bool(rw[nom] and robustesse.get(nom, False) and portes[nom]["passe"])
                for nom in excedents}
    for nom in sorted(portes):
        print(f"      {nom} : retenue={retenues[nom]} echecs={portes[nom]['echecs'] or '—'} "
              f"| somme d_t vs BTC, point-estime NON TESTE : "
              f"{portes[nom]['seuil_economique_btc']}")
    return {
        "rw": rw, "bonferroni": bonf, "robustesse": robustesse, "portes": portes,
        "retenues": retenues, "declaration": declaration,
        "sous_puissantes": sorted({d["nom"] for d in declaration if d["sous_puissante"]}
                                  | set(sous_run)),
    }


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


def lancer(
    racine_klines: Path, racine_bases: Path, registre: Registre, grille: dict,
    strategie_fabrique: Callable[[campagne.Variante], object], folds: list[Fold], sortie: Path,
    spread_bps: float = SPREAD_BPS_DEFAUT, k_max: int = 3, n_tirages: int = N_TIRAGES,
    graine: int = 0, edge_economique: float = EDGE_ECONOMIQUE_PCT,
    mesures: list[dict] | None = None,
) -> int:
    """Les neuf etapes, dans l'ordre impose. Rend le code de sortie.

    `mesures` est un OVERRIDE DE TEST : en usage reel les sigma et n viennent du document gele,
    sous la garde de `hash_gel`.
    """
    alpha = verifier_avant_run(registre, grille["hash_gel"])
    print(f"[1/9] grille {grille['hash_gel']} conforme au registre, alpha = {alpha}")
    scellees = mesures_de_grille(grille) if mesures is None else mesures
    declaration = declaration_ex_ante(scellees, alpha, edge_economique)
    print("[2/9] " + _rendre_declaration(declaration, alpha))
    variantes = variantes_de_grille(grille, spread_bps)
    # L'univers commun est arrete AVANT la campagne : la strategie et les
    # quatre baselines portent sur les MEMES paires, ou le S5.6 ne neutralise
    # plus rien. `excedents_de_variante` refuse ensuite tout trade hors univers.
    marches = {f.index: univers_commun(racine_klines, f) for f in folds}
    print(f"[3/9] campagne : {len(variantes)} variante(s) x {len(folds)} fold(s), "
          f"univers commun de {min(len(m[0]) for m in marches.values())} a "
          f"{max(len(m[0]) for m in marches.values())} paires")
    resultats = campagne.executer(racine_klines, folds, variantes, strategie_fabrique,
                                  racine_bases, k_max,
                                  univers_par_fold={f.index: marches[f.index][0] for f in folds})
    print("[4/9] quatre baselines et excedents journaliers")
    excedents, rendements = {}, {}
    for variante in variantes:
        excedents[variante.nom], rendements[variante.nom] = excedents_de_variante(
            marches, racine_bases, folds, variante, resultats[variante.nom], graine
        )
    bloc = max(longueur_bloc_jours(v.horizon_ms) for v in variantes)
    print(f"[5/9] Romano-Wolf a alpha = {alpha}, blocs mobiles de {bloc} jour(s)")
    etat = _analyser(excedents, rendements, declaration, alpha, bloc, n_tirages, graine)
    etat |= {"hash_grille": grille["hash_gel"], "alpha": alpha,
             "sha_git": sha_git_courant(), "hash_donnees": empreinte_donnees(racine_klines)}
    etat["verdict"] = consigner_verdict(
        registre, grille["hash_gel"], alpha, etat["retenues"], etat["sha_git"],
        etat["hash_donnees"], etat["sous_puissantes"],
    )
    print(f"[8/9] verdict consigne : {etat['verdict']}")
    if not any(etat["retenues"].values()):
        print(CONDUITE_ECRITE)
    chemin = Path(sortie) / f"campagne_{grille['hash_gel']}.md"
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text(_rendre_rapport(etat))
    code = code_de_sortie(etat["retenues"])
    print(f"[9/9] rapport ecrit dans {chemin} — code de sortie {code}")
    return code


def _strategie_absente(variante):
    raise NotImplementedError(
        f"aucune strategie n'est livree par SP3 pour la variante {variante.nom!r} : le lanceur "
        "en prend une en parametre (`lancer(strategie_fabrique=...)`), rappelee AVEC la variante "
        "pour qu'elle connaisse les barrieres et l'horizon geles, et n'en fabrique aucune"
    )


def main(argv: list[str] | None = None) -> int:
    parseur = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parseur.add_argument("--grille", type=Path, default=GRILLE_GELEE)
    parseur.add_argument("--registre", type=Path, default=REGISTRE)
    parseur.add_argument("--klines", type=Path, default=KLINES)
    parseur.add_argument("--bases", type=Path, default=RACINE / "data" / "bases")
    parseur.add_argument("--sortie", type=Path, default=RACINE / "data")
    parseur.add_argument("--debut-ms", type=int, required=True)
    parseur.add_argument("--fin-ms", type=int, required=True)
    parseur.add_argument("--k-max", type=int, default=3)
    args = parseur.parse_args(argv)
    try:
        grille = charger_grille(args.grille)
        return lancer(
            racine_klines=args.klines, racine_bases=args.bases,
            registre=Registre(args.registre), grille=grille,
            strategie_fabrique=_strategie_absente,
            folds=decouper(args.debut_ms, args.fin_ms,
                           max(v["horizon_ms"] for v in grille["variantes"])),
            sortie=args.sortie, k_max=args.k_max,
        )
    except (ValueError, KeyError, FileNotFoundError, JournalSature) as garde:
        print(f"GARDE : {garde}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
