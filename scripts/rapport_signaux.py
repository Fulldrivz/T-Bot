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
from dataclasses import asdict, dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.excedents_campagne import arbre_git_propre, sha_git_courant  # noqa: E402
from tbot.core.costs import round_trip_cost  # noqa: E402

NOTIONNEL_UNITAIRE = 100.0
"""Le notionnel dont `round_trip_cost` rend directement un POURCENTAGE : le cout de
100 unites de compte EST le cout en % du notionnel. Aucune arithmetique de conversion
ne s'ajoute donc au calcul, et le seul endroit du systeme qui calcule un cout le reste."""

PASSES_MAX = 99
"""Deux chiffres au nom de fichier. Au-dela, la passe refuse plutot que de
reutiliser un numero : deux tableaux homonymes seraient indiscernables."""


@dataclass(frozen=True, slots=True)
class Identite:
    """De QUOI le tableau parle : la fenetre exacte et ce qui l'a produit.

    Le livrable s'ecrivait sous un nom FIXE et ne consignait que le SHA du CODE —
    invariant a la grille, a la fenetre et aux donnees, alors que `--grille`,
    `--debut-ms` et `--fin-ms` changent entierement le tableau. Une passe sur une
    grille alternative proprement gelee (hash de gel da41ab6d63f14c15 au lieu de
    c184ee9ac8ac792e, memes noms de variantes) ecrasait le tableau officiel et
    rendait un fichier indiscernable de lui. `data/` etant git-ignore, il n'existe
    aucun second temoin pour trancher lequel des runs a produit le survivant.
    C'est exactement le defaut que `lancer_campagne._ecrire_le_rapport` avait
    ferme de son cote en nommant `campagne_{hash_du_gel}_c{numero:02d}.md`.
    """

    debut_ms: int
    fin_ms: int
    hash_gel: str
    """L'empreinte de CE QUI a produit le tableau : le hash de gel de la grille en
    mode normal, celle du document declare en mode exploratoire (SP8). Le champ
    garde son nom — il est la cle du json de tous les livrables anterieurs — et
    `exploratoire` dit laquelle des deux il porte."""
    exploratoire: bool = False
    """Vrai quand le tableau ne decide RIEN : il marque le nom du livrable et le
    json. Faux par defaut — une passe qui arme est le cas normal, et c'est
    l'exception qui doit se declarer."""

    def __post_init__(self) -> None:
        if not self.hash_gel.strip():
            raise ValueError("hash_gel vide : un tableau qui ne nomme pas la grille ou la "
                             "declaration qu'il mesure ne peut pas etre re-identifie")
        if self.fin_ms <= self.debut_ms:
            raise ValueError(f"fenetre inversee : {self.debut_ms} -> {self.fin_ms}")

    def base_du_nom(self) -> str:
        """Le nom sans numero ni extension. AUCUN horodatage : deux passes de meme
        fenetre et de meme grille doivent rendre des fichiers comparables au sha.

        Le mot `exploratoire` entre DANS le nom : range dans le meme repertoire que
        les tableaux qui designent un signal de campagne, un tableau qui n'arme rien
        doit se distinguer avant d'etre ouvert."""
        marque = "exploratoire_" if self.exploratoire else ""
        return f"signaux_candidats_{marque}{self.debut_ms}-{self.fin_ms}_{self.hash_gel[:8]}"


def chemins_de_passe(racine_sortie: Path, identite: Identite, numero: int) -> tuple[Path, Path]:
    """Les deux chemins du livrable pour ce numero de passe. Stables et purs."""
    racine_sortie = Path(racine_sortie)
    base = f"{identite.base_du_nom()}_p{numero:02d}"
    return racine_sortie / f"{base}.md", racine_sortie / f"{base}.json"


def prochain_numero(racine_sortie: Path, identite: Identite) -> int:
    """Le premier numero dont AUCUN des deux fichiers n'existe deja.

    Le numero n'entre pas dans le contenu : deux passes identiques rendent des
    documents identiques au sha sous des noms differents, et le determinisme du §8
    reste verifiable.
    """
    for numero in range(1, PASSES_MAX + 1):
        md, js = chemins_de_passe(racine_sortie, identite, numero)
        if not md.exists() and not js.exists():
            return numero
    raise ValueError(
        f"{PASSES_MAX} passes deja ecrites pour {identite.base_du_nom()} sous "
        f"{racine_sortie} : la passe refuse de reutiliser un numero, deux tableaux "
        "homonymes seraient indiscernables")


def en_texte(valeur) -> str:
    """La valeur telle quelle, jamais arrondie : c'est un edge de 0,4999 lu
    « 0,50 » qui lancerait une campagne que le critere refuse."""
    return "—" if valeur is None else repr(valeur)


def _folds_avec_trade(ligne: dict) -> int:
    """Les folds ou le couple a REELLEMENT trade, lus de sa decomposition.

    La colonne annoncait `n_folds` — le nombre de folds MESURES, 15 sur toutes les
    lignes — et se lisait, a cote de l'edge, comme une largeur d'evidence. La
    seule cellule positive de la passe reelle est muette sur 7 folds sur 15.
    """
    return sum(1 for f in ligne["par_fold"] if f["n_trades"] > 0)


def _lignes_du_tableau(lignes: list[dict]) -> list[str]:
    return [
        f"| `{x['signal']}` | `{x['variante']}` | {en_texte(x['edge_net_par_trade'])} "
        f"| {en_texte(x['mediane_trades_par_fold'])} | {en_texte(x['concentration'])} "
        f"| {x['n_trades_total']} | {_folds_avec_trade(x)} / {x['n_folds']} "
        f"| {en_texte(x['censure'])} | {en_texte(x['sigma_edges'])} "
        f"| {en_texte(x['edge_minimal_detectable'])} |"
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
    return (f"edge {en_texte(couple['edge_net_par_trade'])} %/trade, EMD "
            f"{en_texte(couple['edge_minimal_detectable'])} (sigma "
            f"{en_texte(couple['sigma_edges'])} sur {couple['n_trades_total']} trades), "
            f"mediane {en_texte(couple['mediane_trades_par_fold'])} trades/fold, "
            f"concentration {en_texte(couple['concentration'])}")


def _barres_manquees(couple: dict, critere: dict) -> list[str]:
    """Les criteres que ce couple MANQUE, chacun nomme avec son ecart chiffre.

    Les trois chiffres etaient deja imprimes ; l'IMPUTATION ne l'etait pas, et le
    lecteur devait remonter a la section « Critere de lancement » puis refaire les
    trois comparaisons pour chacun des quatre representants. Le compte rendu de la
    passe reelle s'y est trompe : « recale uniquement sur la frequence » pour une
    cellule qui manquait AUSSI la barre d'edge, de 0.18896230141580395 point — un
    ecart relatif plus grand que celui de la frequence. Un « non » dont on ne peut
    pas relire SUR QUOI il a manque n'est pas une mesure.

    La barre de PUISSANCE s'impute comme les autres depuis l'amendement de SP9 :
    « EMD x > edge y », chiffre. Elle remplace l'ancienne barre de frequence, dont
    l'imputation disait « mediane 14 < 30 » — un compte de trades la ou ce qui
    manquait etait la capacite a distinguer l'edge du bruit. Une puissance
    INCALCULABLE (moins de deux edges, ou un sigma nul) se dit telle quelle : elle
    n'est pas une puissance nulle, et le tableau ne doit pas la faire lire ainsi.

    Aucun arrondi ici non plus : l'ecart est rendu par `en_texte`, comme les
    chiffres qu'il commente.
    """
    manquees = []
    edge, barre = couple["edge_net_par_trade"], critere["edge_minimal_pct"]
    if edge < barre:
        manquees.append(f"edge {en_texte(edge)} < {en_texte(barre)} : "
                        f"manque {en_texte(barre - edge)} pt")
    emd = couple["edge_minimal_detectable"]
    if emd is None:
        manquees.append(
            f"puissance incalculable : {couple['n_trades_total']} trade(s) et sigma "
            f"{en_texte(couple['sigma_edges'])} — l'ecart-type d'echantillon des edges "
            "n'existe pas, et aucun sigma de repli ne le remplace")
    elif emd > edge:
        manquees.append(f"puissance : EMD {en_texte(emd)} > edge {en_texte(edge)} : "
                        f"manque {en_texte(emd - edge)} pt")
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


def _provenance_en_texte(provenance: dict) -> list[str]:
    """Ce qui identifie CE tableau : sa fenetre, sa grille, son code.

    Sans ces lignes, rejouer la passe suppose de deviner ce qu'on lui avait passe,
    et deux tableaux produits sur des grilles ou des fenetres differentes sont
    indiscernables. La proprete de l'arbre accompagne le SHA : un SHA imprime
    depuis un arbre modifie ne decrit pas le code execute.
    """
    propre = ("propre" if provenance["arbre_propre"]
              else "MODIFIE — le SHA ne decrit pas le code execute")
    source = ("declaration exploratoire : empreinte" if provenance["exploratoire"]
              else "grille gelee : hash_gel")
    return [
        "## Identite de cette passe — de quoi ce tableau parle", "",
        f"- fenetre declaree : `--debut-ms {provenance['debut_ms']}` "
        f"`--fin-ms {provenance['fin_ms']}` (les folds en decoulent par `decouper`)",
        f"- {source} `{provenance['hash_gel']}`",
        f"- code : SHA git `{provenance['sha_git']}`, arbre de travail {propre}",
        "",
        "L'univers de SELECTION de la passe (volume du pseudo-train, jours 30 a 60 du "
        "train reel) n'est pas celui du DEPLOIEMENT en campagne (volume du train reel, "
        "jours 60 a 90) : mesurer dans le train impose ce decalage, et utiliser le volume "
        "des jours 60-90 chevaucherait le jeu. La campagne reste l'arbitre.", "",
    ]


def cout_aller_retour_pct(fee_bps: float, spread_bps: float) -> float:
    """Le cout d'un aller-retour, en % du notionnel, CALCULE par `round_trip_cost`.

    Le chiffre etait ecrit en dur a « 0.27 % » : juste tant que la passe payait 10
    bps de frais, faux des le premier autre cout — et c'est precisement ce que SP8
    fait varier. Aucun arrondi : 2 x 7,5 + 5,0 rend 0.2, pas « 0,20 % ».

    Il etait ensuite RE-DERIVE ici a la main (« 2 x fee + spread »), constat parque
    de la revue SP8 : une violation douce du « un seul endroit calcule un cout »,
    egale aux valeurs reelles et divergente aux exotiques. Le calcul passe desormais
    par `round_trip_cost` — qui sait, lui, que les frais frappent les deux jambes et
    le spread une seule fois — et le rapport de CAMPAGNE appelle cette meme fonction :
    les deux en-tetes ne peuvent plus annoncer deux couts differents.
    """
    return round_trip_cost(NOTIONNEL_UNITAIRE, spread_bps, fee_bps)


def _entete(geometrie: dict, critere: dict, preuves: list[dict], ts_max,
            provenance: dict, exclusions: list[dict], preambule: str,
            bandeau: str = "") -> list[str]:
    """En-tete, identite, geometrie, aveu de selection, etancheite, paires ecartees.

    `preambule` et `bandeau` ARRIVENT ecrits : c'est la passe qui compte ses
    cellules, decide ce qu'elle avoue et sait si elle arme quelque chose ; ce
    module ne fait que l'imprimer — comme pour la geometrie, le critere et le
    gagnant. L'aveu de biais est place SOUS la geometrie et AVANT le tableau brut,
    et le bandeau AVANT TOUT : un tableau qui n'arme rien doit le dire a la
    premiere ligne, pas en note de bas de page."""
    seuils, purge = geometrie["seuils_jours"], geometrie["purge_jours"]
    return [
        *([bandeau, ""] if bandeau else []),
        "# Signaux candidats — la passe qui departage, train-only", "",
        *_provenance_en_texte(provenance),
        f"Geometrie, gelee avant la mesure : pour chaque fold reel, un pseudo-fold "
        f"entierement dans le train — seuils sur train[0;{seuils} j), purge {purge} j, jeu "
        f"sur train[{seuils + purge} j; fin du train). Univers : `paires_du_fold` du "
        f"pseudo-train. Record d'indice : {geometrie['fenetre_record_jours']} jours — LA MEME "
        f"fenetre que la campagne armerait. Capacite : k_max = {geometrie['k_max']} positions "
        "simultanees toutes paires. Cout aller-retour = "
        f"{cout_aller_retour_pct(geometrie['fee_bps'], geometrie['spread_bps'])} % "
        f"(fee_bps = {geometrie['fee_bps']}, spread_bps = {geometrie['spread_bps']}). "
        f"Folds reels : {len(preuves)}.", "",
        f"**Biais de selection.** {preambule}", "",
        "## Preuve d'etancheite — PAR FOLD : dernier ts consomme vs frontiere de SON train", "",
        "Les trains de folds glissants se chevauchent : l'invariant est que la mesure d'un "
        "fold reste dans le train de CE fold, jamais qu'elle reste avant le premier.", "",
        "| Fold reel | ts max consomme (sortie de trade) | train_fin du fold | marge (jours) |",
        "|---|---|---|---|", *_preuves_du_tableau(preuves), "",
        f"ts max consomme, tous folds confondus : {en_texte(ts_max)} — SHA git : "
        f"{provenance['sha_git']}", "",
        "## Paires ecartees — seuil non mesurable sur la fenetre de seuils", "",
        "Une paire dont le seuil ne se mesure pas est ECARTEE du pseudo-fold entier, pour "
        "TOUS les signaux du jeu : ils competitionnent sur le meme univers, ou la "
        "comparaison ment. Exclusion disclosee, jamais substitution silencieuse.", "",
        *_exclusions_en_texte(exclusions), "",
        "## Critere de lancement, gele AVANT toute mesure", "",
        f"edge >= {critere['edge_minimal_pct']} %/trade ET puissance suffisante — "
        f"`effet_minimal_detectable(sigma du couple, n, alpha = {critere['alpha']})` a "
        f"puissance {critere['puissance']} doit tenir SOUS l'edge mesure — ET concentration "
        f"<= {critere['concentration_max']}.", "",
        "La barre de puissance est l'AMENDEMENT PRE-ENREGISTRE de SP9 : elle remplace "
        "« mediane >= 30 trades/fold », qui l'approximait. L'alpha est celui du registre au "
        "moment de la passe — chaque cran deja paye durcit la barre. Les deux autres barres "
        "n'ont pas bouge, et AUCUNE barre de la campagne n'a bouge.", "",
    ]


def rendre(resultat: dict, geometrie: dict, critere: dict,
           representants: dict[str, dict | None], provenance: dict,
           preambule: str, bandeau: str = "") -> str:
    """Le document entier, dans le format de `grille_candidate.md`.

    `bandeau` vide = passe normale, et c'est le defaut : le mode qui n'arme rien
    est celui qui doit se declarer. La colonne de CENSURE ferme le tableau — la
    part des trades que la cloture du fold a coupes, structurelle aux horizons
    longs : une cellule qu'il faudrait deviner ne serait pas une mesure.
    """
    return "\n".join([
        *_entete(geometrie, critere, resultat["etancheite_par_fold"],
                 resultat["ts_max_consomme"], provenance,
                 resultat["paires_ecartees_par_fold"], preambule, bandeau),
        "## Tableau brut", "",
        "| Signal | Variante | Edge net %/trade | Mediane trades/fold | Concentration "
        "| Trades totaux | Folds avec trade / mesures | Censure fin_de_fold "
        "| Sigma des edges | EMD (edge minimal detectable) |",
        "|---|---|---|---|---|---|---|---|---|---|",
        *_lignes_du_tableau(resultat["lignes"]), "", "## Verdict", "",
        *_verdict_en_texte(resultat["gagnant"], representants, critere), "",
    ])


def ecrire(resultat: dict, racine_sortie: Path, geometrie: dict, critere: dict,
           representants: dict[str, dict | None], identite: Identite,
           preambule: str, bandeau: str = "") -> tuple[Path, Path]:
    """Le tableau humain et les donnees brutes, memes chiffres, sans arrondi.

    Les deux fichiers sont TOUT ce que la passe laisse derriere elle : les bases
    de chaque couple sont supprimees des leurs metriques extraites, et c'est la
    reproductibilite — le determinisme prouve par sha — qui remplace la
    retention du journal contrefactuel (voir le docstring de `mesurer_signaux`).

    Ils portent donc leur IDENTITE (fenetre, grille, code) et un NUMERO DE PASSE :
    un tableau qui s'ecrase en place efface le seul exemplaire de ce qu'il
    remplace, et `data/` n'est pas versionne. Rend les deux chemins ecrits.
    """
    numero = prochain_numero(racine_sortie, identite)
    chemin_md, chemin_json = chemins_de_passe(racine_sortie, identite, numero)
    for chemin in (chemin_md, chemin_json):
        if chemin.exists():
            raise ValueError(
                f"{chemin} existe deja : la passe n'ecrase jamais un livrable — "
                "sans second temoin sous `data/`, git-ignore, rien ne dirait plus "
                "quelle fenetre ni quelle grille a produit le survivant")
    provenance = {**asdict(identite), "sha_git": sha_git_courant(),
                  "arbre_propre": arbre_git_propre()}
    chemin_md.parent.mkdir(parents=True, exist_ok=True)
    chemin_md.write_text(
        rendre(resultat, geometrie, critere, representants, provenance, preambule, bandeau))
    chemin_json.write_text(json.dumps({
        **resultat, **provenance, "n_folds": len(resultat["etancheite_par_fold"]),
        "geometrie": geometrie, "critere": critere,
    }, indent=2, sort_keys=True))
    return chemin_md, chemin_json


__all__ = ["Identite", "chemins_de_passe", "cout_aller_retour_pct", "ecrire", "en_texte",
           "prochain_numero", "rendre"]
