#!/usr/bin/env python3
"""Les excedents journaliers d'une campagne, contre les quatre baselines.

Separe de `lancer_campagne` parce que ce sont deux questions distinctes : ici
« de quoi la campagne parle-t-elle, et quels chiffres produit-elle jour par
jour », la-bas « que decide-t-on de ces chiffres ». La porte, les gardes, la
correction de multiplicite et le verdict restent au lanceur ; ce module mesure
et identifie — il ne decide de rien, et aucun mot decisionnel n'y figure.

Budget memoire, mesure sur les donnees reelles (re-relecture de la vague finale) : les series
minute de `long_aleatoire` coutent ~100,9 Mo PAR FOLD (60 paires x 30 j), retenues toutes a la
fois par `lancer()` — 2 603,6 Mo de RSS a 15 folds, pic tracemalloc 2 283 Mo. Le budget de
~3 Go tient jusqu'a ~19 folds ; au-dela (fenetre >= 900 j -> 20 folds), il faut passer les
folds en flux au lieu de precalculer `marches` — la campagne les consomme deja un par un.

Deux contraintes d'ordre y sont gelees :
  - les baselines raisonnent au JOUR, le magasin porte le pas natif : les
    series sont agregees par jour calendaire, et une paire trouee est ECARTEE,
    jamais completee par un prix voisin ;
  - `long_aleatoire` se calcule APRES la strategie du MEME fold, son
    `n_trades` venant d'elle : comparer a nombre d'operations egal, pas a
    capital egal.
"""

import hashlib
import math
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tbot.core.costs import FEE_BPS_DEFAUT  # noqa: E402
from tbot.core.ledger import Ledger  # noqa: E402
from tbot.data.colonnes import FenetreVide, PaireColonnes, charger, fenetre  # noqa: E402
from tbot.validation import baselines, campagne  # noqa: E402
from tbot.validation.folds import INTERVALLE_MS, JOUR_MS, Fold  # noqa: E402
from tbot.validation.marche_du_fold import paires_du_fold  # noqa: E402

RACINE_PROJET = Path(__file__).resolve().parent.parent
KLINES = RACINE_PROJET / "data" / "klines"

BASELINES = ("buy_and_hold", "buy_and_hold_btc", "cash", "long_aleatoire")
"""Les quatre lignes de reference, exigees EN CONJONCTION par la porte. Le test
intersection-union ne demande aucune correction de multiplicite entre elles —
mais il n'accorde aucune moyenne non plus : trois sur quatre ne vaut rien."""

PAIRE_BTC = "BTC/USDT"
"""Ancre obligatoire (S7.3) : quatrieme baseline ET seuil economique."""


def sha_git_courant(racine: Path = RACINE_PROJET) -> str:
    """`git rev-parse HEAD` au moment du run. Leve si git ne repond pas.

    Provenance du CODE, comme `empreinte_donnees` est celle des DONNEES : ni l'une ni
    l'autre ne decide quoi que ce soit, elles disent seulement de quoi le verdict parle.
    """
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(racine), capture_output=True,
                          text=True, check=True).stdout.strip()


def arbre_git_propre(racine: Path = RACINE_PROJET) -> bool:
    """`git status --porcelain` vide. Leve si git ne repond pas.

    Le SHA seul ne decrit pas le code EXECUTE : une passe lancee sur un arbre
    modifie imprime le SHA de son dernier commit et rien ne le dit. Or le §6 fait
    reposer sur cette empreinte la detection d'un re-gel (« toute retouche des
    regles apres la premiere execution de la passe est un re-gel de fait, visible
    au diff git »). Consigner la proprete de l'arbre a cote du SHA est ce qui rend
    l'empreinte aussi forte que sa formulation.
    """
    sortie = subprocess.run(["git", "status", "--porcelain"], cwd=str(racine),
                            capture_output=True, text=True, check=True).stdout
    return sortie.strip() == ""


def empreinte_donnees(racine_klines: Path = KLINES) -> str:
    """sha256 du magasin : une campagne est rejouable, ou elle n'est pas."""
    chemins = sorted(Path(racine_klines).glob("*.parquet"))
    if not chemins:
        raise FileNotFoundError(f"aucune paire stockee sous {racine_klines}")
    total = hashlib.sha256()
    for chemin in chemins:
        total.update(chemin.name.encode())
        total.update(hashlib.sha256(chemin.read_bytes()).digest())
    return total.hexdigest()[:16]


def longueur_bloc_jours(horizon_ms: int) -> int:
    """S7.3 : max(1 jour, horizon + embargo), l'embargo valant lui-meme
    l'horizon plus une barre (`folds.decouper`)."""
    return max(1, math.ceil((2 * horizon_ms + INTERVALLE_MS) / JOUR_MS))


def _cloture_par_jour(colonnes: PaireColonnes, jours: list[int]) -> dict[int, float] | None:
    """Cloture de chaque jour calendaire. None des qu'un jour n'a aucune bougie :
    un jour sans cotation n'est pas un jour a completer, et une paire completee
    fausserait le benchmark en silence."""
    ts = colonnes.open_time_ms
    out: dict[int, float] = {}
    for jour in jours:
        m = (ts >= jour) & (ts < jour + JOUR_MS)
        if not m.any():
            return None
        out[jour] = float(colonnes.close[m][-1])
    return out


def _bougies_vivantes(colonnes: PaireColonnes) -> PaireColonnes | None:
    """La serie privee de ses bougies a volume nul, ou None s'il n'en reste rien.

    S6.2, applique a la baseline comme au moteur : une bougie sans transaction
    porte un prix REPORTE. Le S7.1 exige « le meme moteur » des deux cotes —
    laisser le singe entrer et sortir sur des bougies mortes que la strategie
    ne voit plus desapparierait a nouveau les deux jambes.
    """
    vivantes = colonnes.volume > 0.0
    if int(vivantes.sum()) < 2:
        return None
    return PaireColonnes(colonnes.pair, *(a[vivantes] for a in colonnes.tableaux()))


def series_journalieres(
    racine_klines: Path, paires: list[str], fold: Fold
) -> tuple[dict[str, dict[int, float]], dict[str, PaireColonnes]]:
    """Clotures journalieres ET serie au pas natif de la fenetre de TEST.

    Les baselines de detention (`cash`, `buy_and_hold`, `buy_and_hold_btc`)
    raisonnent au JOUR : elles recoivent les clotures. `long_aleatoire`, elle,
    evalue des BARRIERES : elle recoit la serie 1 minute, sans quoi TP et SL
    tombent dans la meme bougie et la convention gelee « le stop l'emporte »
    impose la perte d'office (mesure : 9,85 % des jours pour BTC, 25,80 % pour
    ETH, contre ~0 % des minutes).

    Une paire absente du test, ou trouee, est ECARTEE et l'ecart est declare —
    jamais completee. Aucune paire survivante leve : un benchmark vide ne se
    remplace pas par un zero.
    """
    jours = list(range(fold.test_debut_ms, fold.test_fin_ms, JOUR_MS))
    prix: dict[str, dict[int, float]] = {}
    minutes: dict[str, PaireColonnes] = {}
    ecartees = []
    for pair in paires:
        try:
            colonnes = fenetre(charger(racine_klines, pair), fold.test_debut_ms, fold.test_fin_ms)
        except FenetreVide:
            # Absence de cotation sur la fenetre : condition de marche, pas un bug.
            ecartees.append(pair)
            continue
        par_jour = _cloture_par_jour(colonnes, jours)
        vivantes = _bougies_vivantes(colonnes)
        if par_jour is None or vivantes is None:
            ecartees.append(pair)
            continue
        prix[pair] = par_jour
        minutes[pair] = vivantes
    if ecartees:
        print(f"      fold {fold.index} : {len(ecartees)} paire(s) ecartee(s), cotation "
              f"incomplete : {', '.join(sorted(ecartees))}")
    if not prix:
        raise ValueError(f"aucune paire cotee sur toute la fenetre de test du fold {fold.index}")
    return prix, minutes


def univers_commun(
    racine_klines: Path, fold: Fold
) -> tuple[list[str], dict[str, dict[int, float]], dict[str, PaireColonnes]]:
    """L'UNIQUE univers du fold, servi a la strategie ET aux baselines.

    `paires_du_fold` classe par volume du train, `series_journalieres` ecarte
    ensuite les paires dont la fenetre de test est trouee. L'intersection est
    calculee ICI, une fois, AVANT la campagne — et c'est elle qui part des deux
    cotes de la barre.

    Sans ce point unique, la strategie tradait les paires que le benchmark
    avait ecartees (mesure : 13 trades sur une paire absente du benchmark), ce
    qui casse exactement l'argument de neutralisation du biais de survie du
    S5.6 : il « ne tient que si strategie et benchmark portent sur la MEME
    fenetre ». Les paires ecartees sont celles qui s'interrompent — halte,
    migration, delisting — donc typiquement les pires : leur retrait renforce
    le benchmark, mais laisser la strategie les jouer compte tout gain qu'elle
    en tire sans contrepartie.

    L'ordre par volume est PRESERVE par la filtration : c'est lui qui decide
    quelles paires sont servies quand `k_max` borne la capacite.
    """
    paires = paires_du_fold(racine_klines, fold)
    prix, minutes = series_journalieres(racine_klines, paires, fold)
    return [p for p in paires if p in prix], prix, minutes


@dataclass(frozen=True, slots=True)
class Rejeu:
    """Ce qu'un couple (fold, variante) rend au harnais, lu du ledger seul."""

    courbe: baselines.Courbe
    n_trades: int
    paires: set[str]
    edges_par_jour: dict[int, list[float]]
    """Edge net de chaque trade, en % du notionnel engage, range au jour de
    sortie. C'est la statistique du S7.5 (« edge moyen net >= 0,5 %/trade »),
    et le jour est le bloc indivisible du S7.3."""


def _refuser_un_autre_cout(lignes: list[dict], fee_bps: float, run_id: str) -> None:
    """Le taux relu doit etre celui ECRIT. Divergence => on s'arrete.

    Un run ne porte qu'un modele de cout (P7, `Ledger._refuser_si_config_a_change`),
    mais rien n'obligeait la LECTURE a annoncer le meme. Relire a 10,0 des trades
    factures a 7,5, c'est prendre le cote strategie d'une comparaison dont l'autre
    cote paie autre chose : les deux cotes paient le meme cout, ou la comparaison
    ment. Le seul symptome aurait ete un excedent faux.
    """
    ecrits = {float(ligne["fee_bps"]) for ligne in lignes}
    if ecrits - {fee_bps}:
        raise ValueError(
            f"ledger de {run_id!r} ecrit a fee_bps={sorted(ecrits)} et relu a {fee_bps} : "
            "la strategie serait comparee a des baselines qui ne paient pas le meme cout")


def courbe_strategie(chemin_ledger: Path, run_id: str, fold: Fold,
                     fee_bps: float = FEE_BPS_DEFAUT) -> Rejeu:
    """Equity journaliere de la strategie, ses trades, ses paires, ses edges.

    Batie sur les trades FERMES, attribues a leur jour de sortie : une position
    encore ouverte ne se valorise pas au prix d'une autre minute. La cloture de
    fold les ferme toutes, donc le dernier point porte le resultat complet.
    Rendue en multiple du capital de depart, comme les quatre baselines.

    `fee_bps` est le taux sous lequel le ledger a ete ECRIT : il est oppose aux
    lignes relues (voir `_refuser_un_autre_cout`), et c'est ce qui empeche le
    cote strategie d'une comparaison de payer autre chose que ses baselines.
    """
    ledger = Ledger(chemin_ledger, run_id, campagne.CAPITAL_BASE, fee_bps)
    try:
        lignes = ledger.raw_rows()      # la seule lecture : rien ne suit sur la connexion
    finally:
        ledger.close()
    _refuser_un_autre_cout(lignes, fee_bps, run_id)
    jours = list(range(fold.test_debut_ms, fold.test_fin_ms, JOUR_MS))
    pnl_par_jour = dict.fromkeys(jours, 0.0)
    edges: dict[int, list[float]] = {j: [] for j in jours}
    for ligne in lignes:
        if ligne["exit_ts_ms"] is None:
            raise ValueError(
                f"position {ligne['decision_id']!r} jamais fermee dans {run_id!r} : une "
                "equity journaliere ne se calcule pas sur un trade sans sortie"
            )
        indice = (int(ligne["exit_ts_ms"]) - fold.test_debut_ms) // JOUR_MS
        jour = jours[min(max(indice, 0), len(jours) - 1)]
        pnl_par_jour[jour] += float(ligne["pnl"])
        notionnel = float(ligne["notional"])
        if notionnel <= 0.0:
            raise ValueError(
                f"trade {ligne['decision_id']!r} a un notionnel de {notionnel} : un edge "
                "par trade ne se normalise pas sur un capital jamais engage"
            )
        edges[jour].append(float(ligne["pnl"]) / notionnel * 100.0)
    equity, cumul = {}, campagne.CAPITAL_BASE
    for jour in jours:
        cumul += pnl_par_jour[jour]
        equity[jour] = cumul / campagne.CAPITAL_BASE
    return Rejeu(baselines.Courbe("strategie", equity), len(lignes),
                 {str(ligne["pair"]) for ligne in lignes}, edges)


def excedents_du_fold(
    courbe, prix: dict, minutes: dict, fold: Fold, variante, n_trades: int, graine: int,
    fee_bps: float = FEE_BPS_DEFAUT,
) -> dict[str, dict[int, float]]:
    """Les quatre baselines du fold, et l'excedent journalier contre chacune.

    `fee_bps` est le MEME taux que celui facture au moteur : les deux cotes de
    toute comparaison paient le meme cout, ou la comparaison ment. Un forfait
    fige ici pendant que le moteur baisse (engagement BNB de SP8 : 7,5 bps par
    cote) offrirait la difference a la strategie, jambe par jambe. `cash` ne le
    recoit pas : elle ne trade rien, donc elle ne paie rien.

    UN FOLD SANS TRADE EST UN RESULTAT. Une variante inactive sur un fold est une
    condition de marche parfaitement ordinaire — filtre selectif, horizon long sature
    par k_max — et non une anomalie. Lever emportait les autres folds ET les autres
    variantes a l'etape 4, apres l'integralite du calcul de campagne : aucun rapport,
    aucune ligne de registre, donc AUCUN cran d'alpha consomme. L'operateur pouvait
    alors relacher sa strategie jusqu'a ce qu'elle trade partout, gratuitement — une
    pression de selection exercee entierement hors du budget de multiplicite, et
    orientee vers les strategies qui tradent le plus.
    """
    if PAIRE_BTC not in prix:
        raise KeyError(
            f"{PAIRE_BTC} absente du fold {fold.index} : le seuil economique et la "
            "quatrieme baseline sont l'ancre obligatoire de la spec S7.3"
        )
    return {c.nom: baselines.excedent(courbe, c) for c in [
        baselines.cash(fold),
        baselines.buy_and_hold(prix, fold, fee_bps, variante.spread_bps),
        baselines.buy_and_hold_btc(prix[PAIRE_BTC], fold, fee_bps, variante.spread_bps),
        _singe_du_fold(minutes, fold, variante, n_trades, graine, fee_bps),
    ]}


def _singe_du_fold(minutes: dict, fold: Fold, variante, n_trades: int, graine: int,
                   fee_bps: float):
    """La baseline aleatoire du fold — ou le cash quand la strategie n'a rien fait.

    `long_aleatoire` se compare A NOMBRE D'OPERATIONS EGAL : son `n_trades` vient de la
    strategie du MEME fold. Zero operation d'un cote se compare donc a zero operation de
    l'autre, et zero operation rend exactement le cash — rendement nul, aucun cout, par
    construction. Ce n'est pas un repli : c'est la baseline que la regle de comparaison
    designe. Tirer un nombre de trades arbitraire, ou retomber sur un autre benchmark,
    ferait juger une strategie inactive contre une activite qu'elle n'a pas eue.

    La courbe garde le NOM `long_aleatoire` : la porte exige les quatre lignes en
    conjonction et une baseline manquante l'affaiblirait en silence.
    """
    if n_trades > 0:
        return baselines.long_aleatoire(minutes, fold, variante.barrieres, variante.horizon_ms,
                                        n_trades, fee_bps, variante.spread_bps, graine)
    print(f"      fold {fold.index} : {variante.nom!r} n'a ouvert aucun trade — la baseline "
          "aleatoire vaut le cash (0 operation contre 0 operation)")
    return baselines.Courbe("long_aleatoire", baselines.cash(fold).equity_par_jour)


def excedents_de_variante(marches, racine_bases, folds, variante, resultats, graine,
                          prefixe_run="", fee_bps=FEE_BPS_DEFAUT):
    """Excedents journaliers, rendement S6.3, et edges par trade, sur tous les folds.

    `fee_bps` descend d'un seul point aux DEUX cotes de la barre : la lecture du
    ledger de la strategie (qui refuse un ledger ecrit a un autre taux) et les
    trois baselines qui paient. C'est le seul endroit ou l'egalite des couts est
    garantie par construction plutot que par relecture.

    Le rendement rendu est celui sur NOTIONNEL deploye, moyenne des folds :
    rapporte au capital de depart, il vaudrait 56x le chiffre qui autorise
    l'engagement d'argent reel.

    `marches[index] = (univers, prix, minutes)` — l'univers voyage AVEC les
    prix pour que la garde d'univers commun soit opposee la ou les deux cotes
    de la barre se rencontrent, et non dans un appelant qui pourrait l'oublier.
    """
    excedents: dict[str, dict[int, float]] = {nom: {} for nom in BASELINES}
    edges: dict[int, list[float]] = {}
    for fold in folds:
        univers, prix, minutes = marches[fold.index]
        rejeu = courbe_strategie(
            Path(racine_bases) / "ledger.sqlite",
            campagne.run_id_de(fold.index, variante, prefixe_run), fold, fee_bps
        )
        hors_univers = sorted(rejeu.paires - set(univers))
        if hors_univers:
            raise ValueError(
                f"{variante.nom!r} au fold {fold.index} a trade {hors_univers}, hors de "
                "l'univers sur lequel les baselines sont calculees — un seul univers par "
                "fold, servi aux deux cotes de la barre (S4/S5.6), ou aucun verdict"
            )
        for nom, d in excedents_du_fold(rejeu.courbe, prix, minutes, fold, variante,
                                        rejeu.n_trades, graine + fold.index, fee_bps).items():
            excedents[nom].update(d)
        edges.update(rejeu.edges_par_jour)
    rendement = sum(r.rendement_sur_notionnel for r in resultats.values()) / len(resultats)
    return excedents, rendement, edges


def excedents_toutes_variantes(
    marches, racine_bases, folds, variantes, resultats, graine,
    prefixe_run="", fee_bps=FEE_BPS_DEFAUT,
) -> tuple[dict, dict, dict]:
    """Etape 4, FOLD-MAJEUR : un seul chargement de marche par fold, pour toutes les variantes.

    `excedents_de_variante` reste la reference (VARIANTE-majeure, `marches` y porte
    TOUS les folds — la dette memoire gelee depuis SP4). Ici chaque fold est charge
    UNE fois (`marches`, un `MarchesParesseux` cache-de-un) pour TOUTES les variantes
    avant le fold suivant ; `hors_univers` reste opposee a l'identique, par (fold,
    variante). `graine + fold.index` ne depend d'aucune variante ni d'aucun ordre
    d'appel : les deux voies tirent le meme `long_aleatoire` (arbitre : un test
    bit-identique). Rend le MEME tuple que `excedents_de_variante`, empile par variante.
    """
    excedents = {v.nom: {nom: {} for nom in BASELINES} for v in variantes}
    edges: dict[str, dict[int, list[float]]] = {v.nom: {} for v in variantes}
    ledger = Path(racine_bases) / "ledger.sqlite"
    for fold in folds:
        univers, prix, minutes = marches[fold.index]
        for variante in variantes:
            run_id = campagne.run_id_de(fold.index, variante, prefixe_run)
            rejeu = courbe_strategie(ledger, run_id, fold, fee_bps)
            hors_univers = sorted(rejeu.paires - set(univers))
            if hors_univers:
                raise ValueError(
                    f"{variante.nom!r} au fold {fold.index} a trade {hors_univers}, hors de "
                    "l'univers sur lequel les baselines sont calculees — un seul univers par "
                    "fold, servi aux deux cotes de la barre (S4/S5.6), ou aucun verdict"
                )
            for nom, d in excedents_du_fold(rejeu.courbe, prix, minutes, fold, variante,
                                            rejeu.n_trades, graine + fold.index, fee_bps).items():
                excedents[variante.nom][nom].update(d)
            edges[variante.nom].update(rejeu.edges_par_jour)
    rendements = {v.nom: sum(r.rendement_sur_notionnel for r in resultats[v.nom].values())
                 / len(resultats[v.nom]) for v in variantes}
    return excedents, rendements, edges
