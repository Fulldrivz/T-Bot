#!/usr/bin/env python3
"""La passe de MESURE qui gele la grille de la campagne.

Une grille gelee par raisonnement fige l'axe qui ne discrimine pas. Le design initial
l'avait fait : entre 12 h et 3 j, 5 % des trades separent les deux horizons (455,7 contre
448,0 par 30 jours), tandis que l'echelle de barriere — retiree au motif qu'elle serait
« deja couverte » — fait passer de 448,0 a 110,5 trades. Ce script ne raisonne pas : il
balaie {1 h, 4 h, 12 h, 3 j} x {2 %, 3 %, 5 %, 8 %} x {2:1, 1:1} et rend le tableau.

Trois regles gelees ici :

  - **La reserve n'est jamais vue.** Les `JOURS_RESERVE` derniers jours de CHAQUE paire
    sont scelles pour le verdict final : choisir la grille en ayant vu les donnees qui
    doivent la juger, c'est se donner le resultat. `tronquer_hors_reserve` coupe avant
    toute mesure, et le tableau publie le dernier horodatage mesure a cote du dernier
    horodatage disponible.
  - **L'echantillon de paires ne se choisit pas sur le marche.** Ordre par sha256 du nom,
    correle ni a la liquidite ni au rendement : trier par le volume d'aujourd'hui vaudrait
    +15,3 %/an d'information du futur (mesure dans `tbot/data/volume.py`), et l'ordre
    alphabetique concentrerait l'echantillon sur les prefixes numeriques.
  - **Le gel est un geste humain** : le script s'arrete au tableau, et c'est l'operateur
    qui lit, choisit 4 a 6 variantes, et lance `--geler`.

La contrainte de la spec parente — TP >= 2 % ET SL >= 2 x p75(|r|) — est SIGNALEE
(`stop_sous_le_bruit`) et jamais contournee : a 12 h, la tenir sous un rapport 2:1
demanderait un TP de 18,9 %, hors grille, et choisir en silence laquelle des deux
relacher serait le contournement.
"""

import argparse
import hashlib
import json
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Re-exportes : `mesurer_combinaison` et consorts restent lisibles depuis la passe qui les
# orchestre, et les appelants n'ont pas a savoir dans lequel des deux modules ils vivent.
from scripts.excedents_campagne import empreinte_donnees, sha_git_courant  # noqa: E402
from scripts.mesures_grille import (  # noqa: E402, F401
    ALPHA_MESURE,
    MINIMUM_TRADES,
    SORTIE_HORIZON,
    agreger,
    bougies_de,
    mesurer_combinaison,
    p75_bruit_pct,
)
from tbot.core.costs import PLANCHER_COUT_PCT  # noqa: E402
from tbot.data.colonnes import PaireColonnes, charger, fenetre  # noqa: E402
from tbot.engine.barrieres import Barrieres  # noqa: E402
from tbot.validation.registre import Registre, hash_gel, hash_grille  # noqa: E402

MS_PAR_JOUR = 86_400_000
JOURS_RESERVE = 180
"""Tranche scellee en fin de serie de CHAQUE paire, reservee au verdict final."""
VERDICT_GEL = "gel"
"""Libelle du verdict porte par la ligne de declaration de gel au registre."""

JOURS_MESURE = 90
"""Fenetre de mesure, immediatement AVANT la reserve, bornee volontairement : 90 jours de
bougies 1 minute font ~129 600 barres/paire, ~41 M evaluations de barrieres pour 10 paires
x 32 combinaisons."""

HORIZONS_MS = {"1h": 3600_000, "4h": 4 * 3600_000, "12h": 12 * 3600_000, "3j": 72 * 3600_000}
ECHELLES_TP_PCT = (2.0, 3.0, 5.0, 8.0)
"""Du plancher S7.6 (TP >= 2 %) a 8 % : CET axe fait varier le nombre de trades x4."""
RAPPORTS = {"2:1": 2.0, "1:1": 1.0}
"""TP:SL. `sl_pct = tp_pct / rapport`."""

RACINE = Path(__file__).resolve().parent.parent / "data" / "klines"
TABLEAU = RACINE.parent / "grille_candidate.md"
GRILLE_GELEE = RACINE.parent / "grille_gelee.json"
MESURES = RACINE.parent / "grille_mesures.json"
REGISTRE = RACINE.parent / "registre_campagnes.jsonl"
"""Les agregats EXACTS de la passe, sans arrondi : c'est ce que `--geler` scelle dans le
document gele, plutot que le tableau arrondi a 4 decimales."""

ENTETE = (
    "| Combinaison | Horizon | TP % | SL % | Rapport | Trades mesures | Trades / 30 j | % TP "
    "| % SL | % time-stop | Sigma nette % | Edge min. detectable % | p75 bruit % "
    "| Stop sous le bruit |", "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")


@dataclass(frozen=True, slots=True)
class Combinaison:
    """Un point de la grille candidate. `nom` est la cle passee a `--geler`."""

    nom: str
    horizon: str
    horizon_ms: int
    rapport: str
    barrieres: Barrieres

    def en_variante(self) -> dict:
        """Forme canonique consommee par `hash_grille`, sans arrondi."""
        return {"nom": self.nom, "horizon_ms": self.horizon_ms,
                "tp_pct": self.barrieres.tp_pct, "sl_pct": self.barrieres.sl_pct}


def grille_a_balayer() -> list[Combinaison]:
    """Les 32 combinaisons balayees. Aucune n'est privilegiee a priori."""
    return [
        Combinaison(
            nom=f"{horizon}-tp{tp:g}-{rapport.replace(':', 'c')}", horizon=horizon,
            horizon_ms=horizon_ms, rapport=rapport,
            barrieres=Barrieres(tp_pct=tp, sl_pct=tp / valeur),
        )
        for horizon, horizon_ms in HORIZONS_MS.items()
        for tp in ECHELLES_TP_PCT
        for rapport, valeur in RAPPORTS.items()
    ]


def tronquer_hors_reserve(
    colonnes: PaireColonnes, jours_reserve: int = JOURS_RESERVE
) -> PaireColonnes:
    """Coupe la serie a `dernier_ts - jours_reserve`, borne EXCLUE.

    Seule porte par laquelle les donnees entrent dans la passe de gel : une bougie de la
    reserve dans l'echantillon ferait du gel un mensonge ex-ante, qu'aucun verdict
    ulterieur ne rattraperait."""
    ts = colonnes.open_time_ms
    frontiere = int(ts[-1]) - jours_reserve * MS_PAR_JOUR
    if frontiere <= int(ts[0]):
        raise ValueError(f"{colonnes.pair!r} (du {int(ts[0])} au {int(ts[-1])}) tient "
                         f"entierement dans la reserve de {jours_reserve} jours — la mesurer "
                         "reviendrait a geler la grille sur la tranche scellee")
    return fenetre(colonnes, int(ts[0]), frontiere)


def fenetre_de_mesure(colonnes: PaireColonnes, jours: int = JOURS_MESURE) -> PaireColonnes:
    """Les `jours` derniers jours de la serie DEJA tronquee de sa reserve."""
    dernier = int(colonnes.open_time_ms[-1])
    return fenetre(colonnes, dernier - jours * MS_PAR_JOUR, dernier + 1)


def paires_ordonnees(racine: Path) -> list[str]:
    """Ordre deterministe par sha256 du nom — voir le module pour le pourquoi."""
    noms = sorted(p.stem.replace("_", "/") for p in Path(racine).glob("*.parquet"))
    if not noms:
        raise FileNotFoundError(f"aucune paire stockee sous {racine}")
    return sorted(noms, key=lambda nom: hashlib.sha256(nom.encode()).hexdigest())


def echantillon(racine: Path, taille: int) -> list[str]:
    """Les `taille` premieres paires de l'ordre ayant assez d'historique. Une paire trop
    courte est ECARTEE, jamais mesuree sur une fenetre reduite : deux durees differentes ne
    s'agregent pas en trades par 30 jours."""
    retenues, ecartees = [], []
    for pair in paires_ordonnees(racine):
        if len(retenues) == taille:
            break
        colonnes = charger(racine, pair)
        couverture = (int(colonnes.open_time_ms[-1]) - int(colonnes.open_time_ms[0])) / MS_PAR_JOUR
        if couverture < JOURS_RESERVE + JOURS_MESURE:
            ecartees.append(f"{pair} ({couverture:.1f} j)")
            continue
        retenues.append(pair)
    if len(retenues) < taille:
        raise ValueError(f"{len(retenues)} paires seulement couvrent "
                         f"{JOURS_RESERVE + JOURS_MESURE} jours sur les {taille} demandees "
                         f"— ecartees : {', '.join(ecartees)}")
    return retenues


def _ligne(combinaison: Combinaison, a: dict) -> str:
    return (
        f"| `{combinaison.nom}` | {combinaison.horizon} | {combinaison.barrieres.tp_pct:g} "
        f"| {combinaison.barrieres.sl_pct:g} | {combinaison.rapport} | {a['n_trades']} "
        f"| {a['trades_par_30j']:.1f} | {a['part_tp'] * 100.0:.1f} | {a['part_sl'] * 100.0:.1f} "
        f"| {a['part_time_stop'] * 100.0:.1f} | {a['sigma_pct']:.4f} "
        f"| {a['edge_minimal_detectable']:.4f} | {a['p75_bruit_pct']:.4f} "
        f"| {a['paires_stop_sous_le_bruit']}/{a['paires']} |")


def rendre_tableau(lignes: list[str], preuves: list[str]) -> str:
    """Le tableau brut, precede de la preuve que la reserve n'a pas ete vue."""
    entete = [
        "# Grille candidate — mesuree, pas raisonnee", "",
        f"Fenetre de mesure : les {JOURS_MESURE} jours precedant la reserve. Reserve scellee : "
        f"les {JOURS_RESERVE} derniers jours de chaque paire, jamais vus par cette passe. "
        f"alpha indicatif = {ALPHA_MESURE}, cout aller-retour = {PLANCHER_COUT_PCT} %.", "",
        "## Preuve de troncature — dernier horodatage mesure vs dernier disponible", "",
        "| Paire | Dernier ts disponible | Dernier ts mesure | Ecart (jours) |",
        "|---|---|---|---|", *preuves, "", "## Tableau brut", ""]
    pied = ["", "**Le gel est un geste humain.** Lire ce tableau, choisir 4 a 6",
            "variantes, puis : `parametriser_grille.py --geler <nom> ...`", ""]
    return "\n".join(entete + list(ENTETE) + lignes + pied)


def mesurer(racine: Path, taille: int) -> tuple[list[str], list[str], dict]:
    """Balaie la grille. Rend (lignes du tableau, preuves, agregats, provenance)."""
    combinaisons = grille_a_balayer()
    par_combinaison: dict[str, list[dict]] = {c.nom: [] for c in combinaisons}
    preuves, mesurees, frontieres, debuts, fins = [], [], [], [], []
    for pair in echantillon(racine, taille):
        colonnes = charger(racine, pair)
        dernier_donnees = int(colonnes.open_time_ms[-1])
        bougies = bougies_de(fenetre_de_mesure(tronquer_hors_reserve(colonnes)))
        dernier_mesure = bougies[-1].open_time_ms
        mesurees.append(pair)
        frontieres.append(dernier_donnees - JOURS_RESERVE * MS_PAR_JOUR)
        debuts.append(bougies[0].open_time_ms)
        fins.append(dernier_mesure)
        preuves.append(f"| {pair} | {dernier_donnees} | {dernier_mesure} | "
                       f"{(dernier_donnees - dernier_mesure) / MS_PAR_JOUR:.4f} |")
        print(f"{pair}: {len(bougies)} bougies mesurees, dernier ts {bougies[-1].open_time_ms} "
              f"(donnees jusqu'a {dernier_donnees})", flush=True)
        for combinaison in combinaisons:
            par_combinaison[combinaison.nom].append(mesurer_combinaison(
                bougies, combinaison.horizon_ms, combinaison.barrieres, PLANCHER_COUT_PCT))
    agregats = {c.nom: agreger(par_combinaison[c.nom]) for c in combinaisons}
    provenance = {
        "paires": sorted(mesurees),
        "jours_reserve": JOURS_RESERVE,
        "fenetre_mesure_debut_ms": min(debuts),
        "fenetre_mesure_fin_ms": max(fins),
        # ANCRE GLOBALE : le maximum des frontieres per-paire, donc le point le plus
        # tardif qu'une mesure de cette passe ait PU atteindre. `tronquer_hors_reserve`
        # ancre sur le dernier ts de CHAQUE paire tandis que `folds.decouper` ancre sur
        # `--fin-ms` : consigner le max rend l'ecart opposable au lancement, au lieu de le
        # laisser dependre de l'etalement des derniers horodatages.
        "frontiere_reserve_ms": max(frontieres),
        "hash_donnees": empreinte_donnees(racine),
        "sha_git": sha_git_courant(),
    }
    return [_ligne(c, agregats[c.nom]) for c in combinaisons], preuves, agregats, provenance


def sorties_de(racine: Path) -> tuple[Path, Path, Path]:
    """(tableau, grille gelee, mesures) a cote du magasin designe par `--racine`.

    `--racine` redirigeait la LECTURE sans rediriger les ecritures : mesurer sur un
    magasin quelconque ecrasait `data/grille_mesures.json`, et `--geler` scellait ces
    mesures dans la grille canonique sans laisser trace de leur origine.
    """
    base = Path(racine).parent
    return (base / "grille_candidate.md", base / "grille_gelee.json",
            base / "grille_mesures.json")


def declarer_le_gel(registre: Registre, hash_du_gel: str, provenance: dict) -> float | None:
    """Ecrit la ligne de gel au registre. Rend l'alpha consomme, ou None si deja declaree.

    Sans elle, `verifier_avant_run` levait « aucune campagne enregistree : rien a
    verifier » et la chaine documentee — `--geler` puis `lancer_campagne.py` — sortait en
    code 2 sur son chemin LEGITIME. L'operateur devait fabriquer a la main une ligne du
    journal append-only qui est precisement l'ancre anti-p-hacking du lot, en choisissant
    lui-meme un hash dont le champ porte un autre nom (`hash_grille` au registre pour la
    valeur de `hash_gel`).

    Un cran se paie a la LIGNE : re-geler le MEME document ne doit pas en consommer un
    second, sans quoi une simple relance de `--geler` retirerait une campagne du budget.
    """
    lignes = registre.campagnes()
    if lignes and lignes[-1]["hash_grille"] == hash_du_gel:
        return None
    alpha = registre.alpha_disponible()
    registre.enregistrer(hash_du_gel, alpha, VERDICT_GEL, provenance["sha_git"],
                         provenance["hash_donnees"])
    return alpha


def geler(noms: list[str], chemin: Path = GRILLE_GELEE, tableau: Path = TABLEAU,
          mesures: Path = MESURES, registre: Path = REGISTRE) -> dict:
    """Ecrit la grille gelee, sa provenance, et DECLARE le gel au registre.

    Le budget S7.3 tient 4 a 6 variantes : au-dela, Romano-Wolf mange l'effet cherche.
    Les `sigma` et `n` sceles sont ceux que CETTE passe a mesures — le lanceur les relit
    pour sa declaration ex ante au lieu de les recevoir a la main — et `hash_gel` les
    couvre, comme il couvre la provenance : sans quoi elles seraient les seules entrees
    du lanceur hors garde anti-retouche.

    La PROVENANCE dit de quoi la grille a ete tiree : fenetre de mesure, frontiere de
    reserve (ancre globale), empreinte du magasin, SHA git. La campagne consigne deja son
    `hash_donnees` a chaque verdict ; sans symetrie, rien n'empechait de mesurer sur un
    sous-echantillon favorable puis de geler, et aucun verdict ulterieur ne l'aurait revele.
    """
    if not tableau.exists():
        raise FileNotFoundError(f"{tableau} absent : on ne gele pas une grille non mesuree")
    if not mesures.exists():
        raise FileNotFoundError(f"{mesures} absent : le gel scelle des sigma et n mesures")
    if not 4 <= len(noms) <= 6:
        raise ValueError(f"{len(noms)} variantes : la spec S7.3 en tient 4 a 6")
    document = json.loads(mesures.read_text())
    for cle in ("agregats", "provenance"):
        if cle not in document:
            raise ValueError(f"{mesures} sans {cle!r} : relancer la passe de mesure — un gel "
                             "sans provenance ne dit pas de quelles donnees il a ete tire")
    agregats, provenance = document["agregats"], document["provenance"]
    connues = {c.nom: c for c in grille_a_balayer()}
    inconnues = [n for n in noms if n not in connues or n not in agregats]
    if inconnues:
        raise ValueError(f"variantes hors grille balayee ou non mesurees : {', '.join(inconnues)}")
    variantes = [connues[nom].en_variante() for nom in noms]
    contenu = {"variantes": variantes, "hash_grille": hash_grille(variantes),
               "mesures": [{"nom": n, "sigma": agregats[n]["sigma_pct"],
                            "n": agregats[n]["n_trades"]} for n in noms],
               "provenance": provenance}
    contenu["hash_gel"] = hash_gel(contenu)
    chemin.write_text(json.dumps(contenu, sort_keys=True, indent=2) + "\n")
    alpha = declarer_le_gel(Registre(registre), contenu["hash_gel"], provenance)
    print(f"Gel declare au registre {registre} : alpha consomme {alpha}" if alpha is not None
          else f"Gel deja declare au registre {registre} : aucun cran d'alpha consomme")
    return contenu


def main(argv: list[str] | None = None) -> int:
    parseur = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parseur.add_argument("--paires", type=int, default=10, help="taille de l'echantillon")
    parseur.add_argument("--racine", type=Path, default=RACINE, help="magasin de bougies")
    parseur.add_argument("--geler", nargs="*", metavar="NOM",
                         help="geste de l'operateur : gele 4 a 6 variantes deja mesurees")
    parseur.add_argument("--registre", type=Path, default=REGISTRE,
                         help="registre de multiplicite ou la declaration de gel est ecrite")
    args = parseur.parse_args(argv)
    tableau, gelee, mesures = sorties_de(args.racine)
    if args.geler is not None:
        contenu = geler(args.geler, chemin=gelee, tableau=tableau, mesures=mesures,
                        registre=args.registre)
        print(f"Grille gelee dans {gelee} — hash de gel {contenu['hash_gel']}")
        return 0
    lignes, preuves, agregats, provenance = mesurer(args.racine, args.paires)
    tableau.write_text(rendre_tableau(lignes, preuves))
    mesures.write_text(json.dumps({"agregats": agregats, "provenance": provenance},
                                  sort_keys=True, indent=2) + "\n")
    print(f"\n{len(lignes)} combinaisons mesurees -> {tableau} et {mesures}")
    print("Le gel est un geste humain : relire le tableau, puis --geler.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
