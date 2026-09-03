#!/usr/bin/env python3
"""Le lanceur : le point d'entree unique qui rend le verdict.

Trois campagnes a FWER 5 % font 14,3 % de chance globale d'engager de l'argent sur du bruit. Une
regle ecrite en markdown n'est pas contraignante ; un lanceur qui LIT le registre et REFUSE de
produire un verdict hors grille l'est. La porte d'acceptation elle-meme vit
dans `porte_campagne` : ici on decide QUAND l'opposer, la-bas CE qu'elle exige.

Neuf etapes, dans un ordre impose et non choisi : (1) grille gelee confrontee au registre ; (2)
declaration ex ante imprimee AVANT tout run — une variante dont la porte statistique depasse la
porte economique est MARQUEE sous-puissante, jamais retiree, la retirer reviendrait a modifier la
grille gelee ; (3) campagne ; (4) quatre baselines et excedents journaliers ; (5) Romano-Wolf au
budget du registre, Bonferroni affiche a cote ; (6) jackknife de bloc ; (7) porte complete ; (8)
verdict consigne ; (9) code de sortie non nul des qu'une garde tombe ou que le verdict est 0/N.

Fail-closed partout. Un `PuissanceInsuffisante` n'est JAMAIS lu comme « pas d'edge » : la variante
est marquee sous-puissante jusque dans le verdict. Aucun ordre reel, aucune strategie inventee :
la strategie est INJECTEE — soit par `strategie_fabrique`, soit par `--signal`, qui arme un signal
SP4 sur le train de chaque fold. Sans l'un ni l'autre, le defaut leve.
"""

import argparse
import json
import sys
import traceback
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# `executer_fold_par_fold` est range avec la fabrique qu'il sert, parce que le lanceur touche
# ses 400 lignes ; il reste importable d'ici, ou vit LA DECISION (quel signal, sur quel univers).
from scripts.armement_signaux import executer_fold_par_fold, fabrique_du_fold  # noqa: E402
from scripts.excedents_campagne import (  # noqa: E402
    BASELINES,
    empreinte_donnees,
    excedents_de_variante,
    longueur_bloc_jours,
    sha_git_courant,
    univers_commun,
)

# Re-exportes : le lanceur reste le point d'entree unique du harnais, et un appelant n'a pas a
# savoir dans lequel de ses deux modules la porte a ete rangee.
from scripts.gardes_campagne import (  # noqa: E402, F401
    ALPHA_PLANCHER,
    CAMPAGNES_MAX,
    RESERVE_JOURS,
    _gardes_d_entree,
    bases_de_la_campagne,
    verifier_avant_run,
    verifier_la_reserve,
)
from scripts.porte_campagne import (  # noqa: E402, F401
    EDGE_BORNE_BASSE_PCT,
    EDGE_ECONOMIQUE_PCT,
    N_TIRAGES,
    _portes,
    porte_complete,
)
from scripts.rapport_campagne import (  # noqa: E402, F401
    CONDUITE_ECRITE,
    _rendre_declaration,
    _rendre_rapport,
)
from tbot.engine.barrieres import Barrieres  # noqa: E402
from tbot.strategie.signaux import NOMS_SIGNAUX  # noqa: E402
from tbot.validation import campagne, jackknife, romano_wolf  # noqa: E402
from tbot.validation.folds import Fold, decouper  # noqa: E402
from tbot.validation.journal_campagne import JournalSature  # noqa: E402
from tbot.validation.registre import Registre, hash_gel, hash_grille  # noqa: E402

RACINE = Path(__file__).resolve().parent.parent
GRILLE_GELEE = RACINE / "data" / "grille_gelee.json"
REGISTRE = RACINE / "data" / "registre_campagnes.jsonl"
KLINES = RACINE / "data" / "klines"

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


def consigner_verdict(
    registre: Registre, hash_grille: str, alpha: float, retenues: dict[str, bool],
    sha_git: str, hash_donnees: str, sous_puissantes: list[str] | tuple[str, ...] = (),
    fenetre: tuple[int, int] | None = None,
) -> tuple[str, int]:
    """Le verdict au registre, append-only : immuable par construction.

    Les sous-puissantes sont nommees DANS le verdict : sans cela, leur echec statistique se
    relirait plus tard comme une absence d'edge. Rend (verdict, numero de campagne).
    """
    verdict = f"{sum(1 for garde in retenues.values() if garde)}/{len(retenues)}"
    if sous_puissantes:
        verdict += f" — sous-puissantes : {', '.join(sorted(sous_puissantes))}"
    numero = registre.enregistrer(hash_grille, alpha, verdict, sha_git, hash_donnees, fenetre)
    return verdict, numero


CODE_RETENUE, CODE_ZERO_SUR_N, CODE_GARDE, CODE_PANNE = 0, 1, 2, 3
"""Les quatre issues, distinctes par construction.

1 et 3 etaient confondus : toute exception non prevue par la clause de garde — NotImplementedError,
sqlite3.IntegrityError, MemoryError — sortait en 1 par la voie par defaut de l'interpreteur, donc
exactement comme un « 0 sur N » honnete. Or c'est sur ce signal que se branche la CONDUITE ECRITE
du S9 : un crash relu comme un « 0 sur N » declencherait le gel definitif des donnees sur une
campagne qui n'a jamais produit de mesure."""


def code_de_sortie(retenues: dict[str, bool]) -> int:
    """0 seulement si une variante au moins est retenue. « 0 sur N » est un resultat honnete et
    final, et reste un echec pour le script appelant.
    """
    return CODE_RETENUE if any(retenues.values()) else CODE_ZERO_SUR_N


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


def _analyser(excedents, rendements, edges, declaration, alpha, bloc, n_tirages,
              graine) -> dict:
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
    portes, sous_run = _portes(excedents, rendements, edges, alpha, bloc, n_tirages, graine)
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


def _fabrique_par_fold(
    racine_klines: Path, univers: dict[int, list[str]], variantes: list[campagne.Variante],
    nom_signal: str | None, strategie_fabrique: Callable[[campagne.Variante], object], k_max: int,
) -> Callable[[Fold], Callable[[campagne.Variante], object]]:
    """LA DECISION : quel signal la campagne arme, et sur quelles paires.

    Sans `--signal`, la fabrique donnee en parametre est rendue telle quelle pour chaque fold —
    le lanceur n'invente aucune strategie, et le defaut `_strategie_absente` leve. Avec un
    signal, l'indice et les seuils se mesurent sur l'UNIVERS COMMUN du fold, celui-la meme que
    les baselines : les mesurer sur un autre univers ferait juger la strategie sur un marche
    que le S5.6 ne neutralise plus. `k_max` devient le B des signaux transversaux :
    LA valeur passee au moteur, jamais un B fige a cote de la capacite reelle.
    """
    if nom_signal is None:
        return lambda _fold: strategie_fabrique
    horizons = frozenset(v.horizon_ms for v in variantes)
    return lambda fold: fabrique_du_fold(racine_klines, fold, univers[fold.index], nom_signal,
                                         FENETRE_RECORD_JOURS, horizons, k_max)


def lancer(
    racine_klines: Path, racine_bases: Path, registre: Registre, grille: dict,
    strategie_fabrique: Callable[[campagne.Variante], object], folds: list[Fold], sortie: Path,
    debut_ms: int, fin_ms: int, spread_bps: float = SPREAD_BPS_DEFAUT, k_max: int = 3,
    n_tirages: int = N_TIRAGES, graine: int = 0, edge_economique: float = EDGE_ECONOMIQUE_PCT,
    mesures: list[dict] | None = None, nom_signal: str | None = None,
) -> int:
    """Les neuf etapes, dans l'ordre impose. Rend le code de sortie.

    `mesures` est un OVERRIDE DE TEST : en usage reel les sigma et n viennent du document gele,
    sous la garde de `hash_gel`.

    `debut_ms` et `fin_ms` sont la fenetre DECLAREE, celle dont `decouper` tire les folds et
    donc les seaux de 24 h de tout l'appareil statistique. Elle est consignee au registre.
    `fin_ms` est la borne dont `decouper` retranche la reserve.
    Elle est exigee, et non deduite des folds : c'est elle que la garde de frontiere oppose a
    l'ancre consignee au gel, et la deduire des folds rendrait la garde plus lache ou plus
    dure selon la facon dont l'appelant a tape son appel.

    `nom_signal` arme un signal SP4 au train de chaque fold ; sans lui, `strategie_fabrique` sert.
    """
    alpha = _gardes_d_entree(registre, grille, folds, fin_ms)
    hash_donnees, prefixe = empreinte_donnees(racine_klines), grille["hash_gel"][:8]
    bases = bases_de_la_campagne(racine_bases, grille["hash_gel"], hash_donnees)
    print(f"[1/9] grille {grille['hash_gel']} conforme au registre, alpha = {alpha} — "
          f"bases de la campagne : {bases}")
    scellees = mesures_de_grille(grille) if mesures is None else mesures
    declaration = declaration_ex_ante(scellees, alpha, edge_economique)
    print("[2/9] " + _rendre_declaration(declaration, alpha))
    variantes = variantes_de_grille(grille, spread_bps)
    # L'univers commun est arrete AVANT la campagne : la strategie et les
    # quatre baselines portent sur les MEMES paires, ou le S5.6 ne neutralise
    # plus rien. `excedents_de_variante` refuse ensuite tout trade hors univers.
    marches = {f.index: univers_commun(racine_klines, f) for f in folds}
    univers = {index: mesure[0] for index, mesure in marches.items()}
    print(f"[3/9] campagne : {len(variantes)} variante(s) x {len(folds)} fold(s), univers commun "
          f"de {min(map(len, univers.values()))} a {max(map(len, univers.values()))} paires")
    fabrique = _fabrique_par_fold(racine_klines, univers, variantes, nom_signal,
                                  strategie_fabrique, k_max)
    resultats = executer_fold_par_fold(racine_klines, folds, variantes, fabrique, bases, univers,
                                       prefixe, k_max=k_max)
    print("[4/9] quatre baselines et excedents journaliers")
    mesures_par_variante = {
        v.nom: excedents_de_variante(marches, bases, folds, v, resultats[v.nom], graine, prefixe)
        for v in variantes}
    excedents = {nom: m[0] for nom, m in mesures_par_variante.items()}
    rendements = {nom: m[1] for nom, m in mesures_par_variante.items()}
    edges = {nom: m[2] for nom, m in mesures_par_variante.items()}
    bloc = max(longueur_bloc_jours(v.horizon_ms) for v in variantes)
    print(f"[5/9] Romano-Wolf a alpha = {alpha}, blocs mobiles de {bloc} jour(s)")
    etat = _analyser(excedents, rendements, edges, declaration, alpha, bloc, n_tirages, graine)
    etat |= {"hash_grille": grille["hash_gel"], "alpha": alpha,
             "sha_git": sha_git_courant(), "hash_donnees": hash_donnees}
    etat["verdict"], numero = consigner_verdict(
        registre, grille["hash_gel"], alpha, etat["retenues"], etat["sha_git"],
        etat["hash_donnees"], etat["sous_puissantes"], (debut_ms, fin_ms))
    print(f"[8/9] verdict consigne : {etat['verdict']} (campagne {numero})")
    return _ecrire_le_rapport(etat, Path(sortie), grille["hash_gel"], numero)


def _ecrire_le_rapport(etat: dict, sortie: Path, hash_du_gel: str, numero: int) -> int:
    """Etape 9 : la conduite ecrite, le rapport humain, et le code de sortie.

    Le nom porte le NUMERO DE CAMPAGNE. La continuation 1 du S9 — « plus de donnees, avec la
    MEME grille » — conserve le meme `hash_gel` : sans numero, elle detruisait le rapport du
    « 0 sur N » qu'elle prolonge, alors que le S9 pose que ce verdict est un RESULTAT FINAL,
    consigne. Le registre gardait la chaine des verdicts, mais la declaration ex ante, les
    conditions en echec par variante et le jackknife de la campagne precedente etaient perdus.
    """
    if not any(etat["retenues"].values()):
        print(CONDUITE_ECRITE)
    chemin = sortie / f"campagne_{hash_du_gel}_c{numero:02d}.md"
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
    # Le choix est CLOS sur `NOMS_SIGNAUX` : un nom libre laisserait la campagne s'armer d'autre
    # chose que ce que le registre pourra relire. Sans le flag, aucune strategie n'est fabriquee.
    parseur.add_argument("--signal", choices=NOMS_SIGNAUX, default=None,
                         help="signal d'entree a armer, mesure au train de chaque fold")
    args = parseur.parse_args(argv)
    try:
        grille = charger_grille(args.grille)
        return lancer(
            racine_klines=args.klines, racine_bases=args.bases,
            registre=Registre(args.registre), grille=grille,
            strategie_fabrique=_strategie_absente,
            folds=decouper(args.debut_ms, args.fin_ms,
                           max(v["horizon_ms"] for v in grille["variantes"])),
            sortie=args.sortie, debut_ms=args.debut_ms, fin_ms=args.fin_ms,
            k_max=args.k_max, nom_signal=args.signal,
        )
    except (ValueError, KeyError, FileNotFoundError, JournalSature) as garde:
        print(f"GARDE : {garde}", file=sys.stderr)
        return CODE_GARDE
    except Exception:
        # PANNE TECHNIQUE, code 3 : distincte du « 0 sur N » (code 1) et de la garde (code 2).
        # Rien n'est avale — la trace complete part sur stderr — mais l'appelant automatise
        # doit pouvoir distinguer « la campagne a tourne et n'a rien retenu » de « la campagne
        # s'est ecrasee », sans quoi la conduite ecrite du S9 se declencherait sur un crash.
        print("PANNE TECHNIQUE — aucun verdict n'a ete produit :", file=sys.stderr)
        traceback.print_exc()
        return CODE_PANNE


if __name__ == "__main__":
    raise SystemExit(main())
