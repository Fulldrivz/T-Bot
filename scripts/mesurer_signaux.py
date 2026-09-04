#!/usr/bin/env python3
"""La passe qui departage les signaux d'un jeu declare — train-only, meme moteur que la campagne.

Geometrie : seuils sur train[0;60j), purge 1 j, jeu sur train[61j;90j). Les seuils viennent du
passe du jeu, comme en campagne. La passe REUTILISE `campagne.executer` : mesure et campagne
partagent le moteur au bit pres (S7.1).

Critere de lancement, gele par la spec AVANT toute mesure : le gagnant est le SIGNAL dont le
meilleur couple (signal x variante) a le plus haut edge net par trade agrege, ET ce couple
satisfait : edge >= 0,5 %/trade, mediane >= 30 trades/fold, concentration <= 20 %. Sinon :
ABSTENTION, consignee, code 1 — le cran d'alpha reste au registre. La campagne, elle, passera
le signal gagnant sur LES 5 VARIANTES de la grille gelee entiere.

Le journal contrefactuel n'est PAS retenu par la passe, et c'est un choix, pas un oubli. Il est
retenu pour les CAMPAGNES : 48 couples, regime sature, et c'est le verdict qui engage de
l'argent. La passe n°3 compte 450 couples (6 signaux x 5 variantes x 15 folds) et tourne, elle,
au regime SATURE — a la difference des passes n°1 et n°2, dont les signaux d'indice ne tiraient
que les jours de record : un signal TRANSVERSAL elit ses B paires CHAQUE JOUR, donc `k_max` se
remplit et les paires non elues ecrivent leur ligne de rejet a chaque barre. Le majorant
structurel ne bouge pas — chacune des 60 paires une ligne par barre — mais il est desormais
APPROCHE au lieu d'etre lointain : 2,5 M lignes par couple au maximum structurel, 359 o la
ligne, 11,46 Go par fold, ~172 Go projetes pour 15 folds contre 50 Go de disque et un plafond
de 10 Go par journal (mesure de la tache 9 : mort en `JournalSature` au 19e couple du fold 0).
La passe ne LIT jamais son journal — ses metriques viennent du ledger seul, via
`courbe_strategie`. Chaque couple (fold, signal) recoit donc un repertoire de bases NEUF, ses
metriques sont extraites, et le repertoire est SUPPRIME avant le suivant : le pic disque vaut
un seul couple (~4,5 Go au pire signal). Ce que la retention d'audit garantissait ici est
remplace par la REPRODUCTIBILITE : le determinisme est prouve par sha, donc re-executer la
passe regenere tout a l'identique — et par la DECOMPOSITION que `decomposition_signaux` extrait
de chaque couple avant la suppression, sans laquelle re-executer restait le seul moyen de
savoir sur combien de paires et de jours de marche un agregat repose.

`decomposition_signaux` porte la lecture d'un couple au ledger, `jeu_de_passe` ce qui est
declare AVANT elle (jeu, geometrie, cout, document exploratoire) ; ce module garde la
DECISION — agregation, critere gele, representants, gagnant, gardes.
"""

import argparse
import shutil
import statistics
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.armement_signaux import fabrique_du_fold, univers_mesurable  # noqa: E402
from scripts.decomposition_signaux import (  # noqa: E402
    cumul_par_paire,
    mesurer_couple,
    par_fold,
)

# Les cinq constantes marquees F401 sont des RE-EXPORTS : `poste_visuel` et les epinglages
# lisent le jeu et la geometrie par CE module, inchange depuis que `jeu_de_passe` les declare.
from scripts.jeu_de_passe import (  # noqa: E402
    DECLARATION_GELEE,
    FENETRE_RECORD_PASSE_JOURS,
    GEOMETRIE,  # noqa: F401
    K_MAX_PASSE,
    PURGE_JOURS,  # noqa: F401
    SEUILS_JOURS,  # noqa: F401
    SIGNAUX_PASSE,  # noqa: F401
    SPREAD_BPS_PASSE,  # noqa: F401
    Declaration,
    charger_hypothetique,
    declaration_de,
    empreinte_declaration,
    geometrie_de,
    preambule_de_selection,
    pseudo_fold,
    variantes_declarees,
)
from scripts.lancer_campagne import charger_grille, variantes_de_grille  # noqa: E402
from scripts.rapport_signaux import Identite, ecrire  # noqa: E402
from tbot.validation import campagne  # noqa: E402
from tbot.validation.campagne import Variante  # noqa: E402
from tbot.validation.folds import JOUR_MS, Fold, decouper  # noqa: E402
from tbot.validation.marche_du_fold import paires_du_fold  # noqa: E402

RACINE = Path(__file__).resolve().parent.parent
KLINES = RACINE / "data" / "klines"
GRILLE_GELEE = RACINE / "data" / "grille_gelee.json"
SORTIE = RACINE / "data"

EDGE_MINIMAL_PCT = 0.5
TRADES_MINIMUM_MEDIAN = 30
CONCENTRATION_MAX = 0.20

CRITERE = {"edge_minimal_pct": EDGE_MINIMAL_PCT,
           "trades_minimum_median": TRADES_MINIMUM_MEDIAN,
           "concentration_max": CONCENTRATION_MAX}
"""Le critere que la passe consigne d'elle-meme, mesure et rapport lisant LA MEME
source : annoncer une autre barre que celle appliquee serait un faux. La GEOMETRIE,
elle, est declaree AVANT la mesure — elle vit dans `jeu_de_passe`."""

PREFIXE_PASSE = "passe-"
"""Entre dans le `run_id` : passe et campagne partagent un repertoire de bases
sans que l'une relise les trades de l'autre."""

CODE_GAGNANT, CODE_ABSTENTION, CODE_GARDE, CODE_PANNE = 0, 1, 2, 3
"""Quatre issues, distinctes par construction — la convention de `lancer_campagne`.
L'abstention (1) est un RESULTAT, elle laisse le cran d'alpha au registre ; la garde (2)
dit qu'une regle a refuse ; la panne (3) dit que le moteur s'est arrete sans mesurer.
Confondre 1 et 3 ferait relire un crash comme « aucun signal ne passe le critere »."""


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


def passe_le_critere(ligne: dict) -> bool:
    """Les trois conditions, en conjonction. Aucune moyenne entre elles."""
    return (ligne["edge_net_par_trade"] is not None
            and ligne["edge_net_par_trade"] >= EDGE_MINIMAL_PCT
            and ligne["mediane_trades_par_fold"] >= TRADES_MINIMUM_MEDIAN
            and ligne["concentration"] <= CONCENTRATION_MAX)


def meilleur_couple(lignes: list[dict], signal: str) -> dict | None:
    """Le couple qui REPRESENTE le signal : son plus haut edge. None s'il n'a
    jamais trade. A edge egal, le nom de variante tranche — jamais l'ordre
    d'insertion, qui rendrait le verdict dependant du parcours du dictionnaire.
    """
    couples = [x for x in lignes
               if x["signal"] == signal and x["edge_net_par_trade"] is not None]
    if not couples:
        return None
    return sorted(couples, key=lambda x: (-x["edge_net_par_trade"], x["variante"]))[0]


def gagnant(lignes: list[dict]) -> dict | None:
    """Le signal au meilleur « meilleur couple » PARMI ceux qui passent les trois.

    L'ordre compte : on choisit d'abord le representant de chaque signal, on
    filtre ensuite. Filtrer d'abord repecherait un signal par un couple
    secondaire alors que son meilleur couple echoue — c'est-a-dire choisirait
    la variante APRES avoir vu laquelle passe la barre.
    """
    representants = [meilleur_couple(lignes, s) for s in sorted({x["signal"] for x in lignes})]
    admissibles = [x for x in representants if x is not None and passe_le_critere(x)]
    if not admissibles:
        return None
    return sorted(admissibles, key=lambda x: (-x["edge_net_par_trade"], x["signal"]))[0]


def _univers_par_fold(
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


def _mesurer_les_signaux(
    racine_klines: Path, folds: list[Fold], variantes: list[Variante], racine_bases: Path,
    univers_par_fold: dict[int, list[str]], declaration: Declaration = DECLARATION_GELEE,
) -> dict[tuple, dict]:
    """Les signaux DU JEU x variantes x folds, un couple (fold, signal) a la fois.

    Chaque couple recoit un repertoire de bases NEUF et le rend AUSSITOT : ses
    metriques extraites, le repertoire est supprime avant le couple suivant. Le
    pic disque vaut un seul couple au lieu des ~172 Go que la passe accumulait
    (doctrine de retention : docstring du module). L'univers arrive DEJA filtre
    de ses paires non mesurables et sert a TOUS les signaux comme au moteur :
    l'indice et les seuils se mesurent sur les paires que le moteur tradera.

    Le JEU et le COUT viennent de `declaration` : le moteur facture ce qu'elle
    annonce, et `mesurer_couple` relit sous le MEME taux — un ledger ecrit a 7,5
    et relu a 10,0 est refuse a la lecture."""
    horizons = frozenset(v.horizon_ms for v in variantes)
    par_couple: dict[tuple, dict] = {}
    for fold in folds:
        pseudo = pseudo_fold(fold)
        univers = univers_par_fold[pseudo.index]
        for nom in declaration.signaux:
            prefixe, bases = f"{PREFIXE_PASSE}{nom}", racine_bases / f"fold{pseudo.index}-{nom}"
            if bases.exists():
                raise ValueError(
                    f"{bases} existe deja : la passe ecrit dans un repertoire NEUF par couple "
                    "et le supprime ensuite ; un residu ferait relire les trades d'une passe "
                    "precedente sous les memes run_id (n_trades gonfle, mediane faussee)")
            # B = K_MAX_PASSE, la MEME capacite que celle passee au moteur trois
            # lignes plus bas : les signaux transversaux elisent autant de paires
            # que le portefeuille peut en tenir sous le regime de la comparaison.
            fabrique = fabrique_du_fold(racine_klines, pseudo, univers, nom,
                                        FENETRE_RECORD_PASSE_JOURS, horizons, K_MAX_PASSE)
            # Le retour du moteur n'est PAS jete : il est croise avec la lecture
            # du ledger, couple par couple, dans `mesurer_couple`.
            resultats = campagne.executer(
                racine_klines, [pseudo], variantes, fabrique, bases, k_max=K_MAX_PASSE,
                univers_par_fold={pseudo.index: univers}, prefixe_run=prefixe,
                fee_bps=declaration.fee_bps)
            for variante in variantes:
                par_couple[(nom, variante.nom, pseudo.index)] = mesurer_couple(
                    bases, prefixe, pseudo, variante, resultats[variante.nom][pseudo.index],
                    declaration.fee_bps)
            shutil.rmtree(bases)      # tout est extrait : le journal a fini son office
    return par_couple


def etancheite_par_fold(par_couple: dict[tuple, dict], folds: list[Fold]) -> list[dict]:
    """La preuve d'etancheite, FOLD PAR FOLD — parce que l'invariant est par fold.

    Un `min(train_fin)` global serait FAUX sous folds glissants : le train du fold k
    commence 30k jours plus tard, donc le jeu de son pseudo-fold (jours 61 a 90 de SON
    train) depasse le `train_fin` du fold 0 des k = 1, et la garde tuait la passe reelle
    alors qu'aucune mesure ne fuyait. Les trains de folds differents se chevauchent par
    construction du glissement, et c'est legitime ; ce qui ne l'est pas, c'est qu'une
    mesure sorte du train de SON PROPRE fold. Leve en nommant le fold fautif.
    """
    frontieres = {f.index: f.train_fin_ms for f in folds}
    preuves = []
    for index in sorted(frontieres):
        frontiere = frontieres[index]
        ts_max = max((m["ts_max"] for (_s, _v, k), m in par_couple.items()
                      if k == index and m["ts_max"] is not None), default=None)
        if ts_max is not None and ts_max >= frontiere:
            raise ValueError(
                f"etancheite rompue au fold {index} : dernier horodatage consomme {ts_max} "
                f">= {frontiere}, la frontiere de SON train — la passe aurait vu ce que la "
                "campagne doit juger sur ce fold")
        preuves.append({
            "fold": index, "ts_max": ts_max, "train_fin_ms": frontiere,
            "marge_jours": None if ts_max is None else (frontiere - ts_max) / JOUR_MS})
    return preuves


def executer_la_passe(
    racine_klines: Path, folds: list[Fold], variantes: list[Variante], racine_sortie: Path,
    identite: Identite, declaration: Declaration = DECLARATION_GELEE,
) -> dict:
    """La passe entiere : mesure, agregation, garde d'etancheite, tableau.

    La garde tombe AVANT l'ecriture : un tableau dont l'etancheite n'est pas
    prouvee ne doit pas exister sur le disque, ou il serait lu plus tard comme
    une mesure valide. La passe s'interdit elle-meme.

    `identite` — fenetre declaree et empreinte de ce qui est mesure — n'est pas
    optionnelle : c'est elle qui nomme le livrable et qui le rend re-identifiable.
    Un tableau anonyme ne peut etre ni rejoue ni oppose a un autre. `declaration`
    porte le jeu, le cout et le bandeau ; son defaut est la passe GELEE — le mode
    exploratoire se demande, il ne s'obtient pas par omission."""
    folds, variantes = list(folds), list(variantes)
    if not folds:
        raise ValueError("aucun fold : la passe ne departage rien dans le vide")
    if not variantes:
        raise ValueError("aucune variante : la grille gelee est ce que la passe mesure")
    indices = [f.index for f in folds]
    if len(set(indices)) != len(indices):
        raise ValueError(f"index de fold repete dans {indices} : le `run_id` ne porte que "
                         "l'index, deux folds homonymes partageraient leur ledger")
    racine_sortie = Path(racine_sortie)
    univers, exclusions = _univers_par_fold(racine_klines, folds)
    par_couple = _mesurer_les_signaux(racine_klines, folds, variantes,
                                      racine_sortie / "bases", univers, declaration)
    lignes = agreger(par_couple)
    absents = set(declaration.signaux) - {x["signal"] for x in lignes}
    if absents:
        raise ValueError(f"signaux absents du tableau : {sorted(absents)} — les "
                         f"{len(declaration.signaux)} du jeu declare sont rendus, et le "
                         "controle miroir n'est pas optionnel")
    preuves = etancheite_par_fold(par_couple, folds)
    ts_max = max((p["ts_max"] for p in preuves if p["ts_max"] is not None), default=None)
    resultat = {"lignes": lignes, "gagnant": gagnant(lignes), "ts_max_consomme": ts_max,
                "etancheite_par_fold": preuves, "paires_ecartees_par_fold": exclusions}
    representants = {s: meilleur_couple(lignes, s) for s in sorted({x["signal"] for x in lignes})}
    ecrire(resultat, racine_sortie, geometrie_de(declaration), CRITERE, representants, identite,
           preambule_de_selection(len(declaration.signaux) * len(variantes)),
           declaration.bandeau)
    return resultat


def _source_de_la_passe(args) -> tuple[Declaration, list[Variante], Identite]:
    """Ce que la passe va mesurer : sa declaration, ses variantes, son identite.

    DEUX CHEMINS, jamais melanges. `--grille` charge la grille GELEE, dont
    `charger_grille` verifie les empreintes : la passe garde son jeu et son cout
    declares, et son tableau designe le signal d'une campagne — la grille gelee
    reste le SEUL chemin vers un armement. `--grille-hypothetique` charge un
    document EXPLORATOIRE, refuse s'il porte un `hash_gel` : le jeu, le cout et
    les variantes en viennent, son empreinte nomme le livrable, et le bandeau
    vient du code, pas du document."""
    if args.grille_hypothetique is not None:
        document = charger_hypothetique(args.grille_hypothetique)
        return (declaration_de(document), variantes_declarees(document),
                Identite(args.debut_ms, args.fin_ms, empreinte_declaration(document),
                         exploratoire=True))
    grille = charger_grille(args.grille)
    return (DECLARATION_GELEE, variantes_de_grille(grille, DECLARATION_GELEE.spread_bps),
            Identite(args.debut_ms, args.fin_ms, grille["hash_gel"]))


def main(argv: list[str] | None = None) -> int:
    """La passe en ligne de commande. 0 gagnant, 1 abstention, 2 garde, 3 panne."""
    parseur = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parseur.add_argument("--klines", type=Path, default=KLINES)
    parseur.add_argument("--sortie", type=Path, default=SORTIE)
    # Exclusifs : une passe mesure UNE declaration. Les deux ensemble, ce sont
    # deux jeux, deux couts et deux identites de livrable.
    source = parseur.add_mutually_exclusive_group()
    source.add_argument("--grille", type=Path, default=GRILLE_GELEE)
    source.add_argument("--grille-hypothetique", type=Path, default=None)
    parseur.add_argument("--debut-ms", type=int, required=True)
    parseur.add_argument("--fin-ms", type=int, required=True)
    args = parseur.parse_args(argv)
    try:
        declaration, variantes, identite = _source_de_la_passe(args)
        # L'horizon MAXIMAL dimensionne l'embargo de `decouper` : un embargo
        # taille sur un horizon plus court laisserait le label de fin de train
        # chevaucher le debut du test des folds reels.
        folds = decouper(args.debut_ms, args.fin_ms, max(v.horizon_ms for v in variantes))
        resultat = executer_la_passe(args.klines, folds, variantes, args.sortie, identite,
                                     declaration)
    except (ValueError, KeyError, FileNotFoundError) as garde:
        print(f"GARDE : {garde}", file=sys.stderr)
        return CODE_GARDE
    except Exception:
        # PANNE TECHNIQUE, code 3. Le moteur partage leve autre chose qu'un ValueError —
        # `JournalSature`, `ReconciliationError`, sqlite3, MemoryError — et sans ce code
        # elles sortaient en 1 par la voie par defaut de l'interpreteur, donc exactement
        # comme une ABSTENTION. Rien n'est avale : la trace complete part sur stderr.
        print("PANNE TECHNIQUE — aucune mesure n'a ete produite :", file=sys.stderr)
        traceback.print_exc()
        return CODE_PANNE
    if resultat["gagnant"] is None:
        print("ABSTENTION : aucun signal ne passe les trois criteres geles.", file=sys.stderr)
        return CODE_ABSTENTION
    print(f"GAGNANT : {resultat['gagnant']['signal']} "
          f"(variante {resultat['gagnant']['variante']})")
    return CODE_GAGNANT


if __name__ == "__main__":
    raise SystemExit(main())
