"""Tests du Poste visuel : rejeu-garde, assemblage des donnees, garde de reserve.

Le marche synthetique vient TEL QUEL de `tests/validation/test_campagne.py`, comme
celui de la passe : le poste partage le moteur (S7.1), et une fixture parallele
ecrite pour l'occasion pourrait etre complaisante la ou celle du harnais ne l'est
pas. La grille factice est fabriquee par les fonctions de GEL reelles
(`hash_grille`, `hash_gel`) et relue par `charger_grille` en tmp_path : le poste
n'accepte qu'un document dont les deux empreintes se recalculent, la vraie grille
gelee n'est jamais touchee.

Une PAIRE SENTINELLE, tres posterieure au fold, porte le dernier horodatage global
du magasin. C'est elle qui place la frontiere de reserve au-dela de la fenetre de
jeu — exactement la geometrie reelle, ou les folds vivent 180 jours avant le
dernier prix connu. Sans elle, le magasin synthetique serait entierement dans sa
propre reserve et la garde refuserait tout.
"""

import hashlib
import json
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from scripts import poste_visuel  # noqa: E402
from scripts.excedents_campagne import empreinte_donnees  # noqa: E402
from scripts.lancer_campagne import charger_grille  # noqa: E402
from scripts.mesurer_signaux import pseudo_fold  # noqa: E402
from scripts.poste_visuel import (  # noqa: E402
    LOOKBACK_AFFICHAGE_MINUTES,
    RESERVE_JOURS,
    _budget_du_journal,
    fenetre_reelle,
    frontiere_reserve,
    poids,
    rejouer_et_garder,
    taille_cumulee,
)
from scripts.rendu_poste import SCRIPT, URL_LIB, ecrire_page, rendre_page  # noqa: E402
from tbot.core.types import Candle  # noqa: E402
from tbot.data.klines import KlineStore  # noqa: E402
from tbot.validation.folds import INTERVALLE_MS, JOUR_MS, Fold  # noqa: E402
from tbot.validation.registre import hash_gel, hash_grille  # noqa: E402
from tests.validation.test_campagne import bougies_de_marche, preparer_marche  # noqa: E402

RACINE = Path(__file__).resolve().parent.parent.parent
RACINE_KLINES = RACINE / "data" / "klines"
ARTEFACTS = ("grille_gelee.json", "registre_campagnes.jsonl",
             "signaux_candidats.json", "signaux_candidats.md")
"""Ce que le poste doit trouver INTACT apres son passage : la grille gelee, le
registre qui porte le budget de multiplicite, et les livrables de la passe."""

FENETRE_DECLAREE_DEBUT_MS = 1725931920000
FENETRE_DECLAREE_FIN_MS = 1788198900000
"""La fenetre DECLAREE de la campagne 1. SP10 etend le magasin vers le PASSE : la
fenetre auto-derivee du magasin bouge donc a chaque mois telecharge, et le decoupage
avec elle. Le test reel epingle la fenetre declaree pour porter toujours sur le MEME
fold — celui que la campagne a mesure —, pas sur un decoupage qui derive."""

FOLD_DECLARE = 14
"""Le dernier fold de la fenetre declaree, sous l'horizon maximal de la grille gelee."""


HEURE_MS = 3_600_000
TRAIN_JOURS = 62
"""Le plus court train que la geometrie gelee accepte : 60 j de seuils, 1 j de
purge, 1 j de jeu. Meme choix que les tests de la passe, pour la meme raison."""

SIGNAL = "fade_de_spike"
NOM_VARIANTE = "1h-tp3-1c1"
SENTINELLE_JOURS = 250
"""Recul de la paire sentinelle. 250 > 62 (fin du jeu) + 180 (reserve) : la
fenetre de jeu du pseudo-fold vit entierement avant la frontiere."""


def grille_factice(tmp_path: Path) -> dict:
    """Une grille gelee JOUABLE, scellee par les fonctions de gel REELLES.

    Ecrite en tmp_path puis relue par `charger_grille` : les deux empreintes sont
    donc reellement verifiees, et `data/grille_gelee.json` n'est jamais approche.
    """
    variantes = [{"nom": NOM_VARIANTE, "horizon_ms": HEURE_MS, "tp_pct": 3.0, "sl_pct": 3.0}]
    contenu = {
        "variantes": variantes,
        "mesures": [{"nom": NOM_VARIANTE, "sigma": 1.0, "n": 1000}],
        "hash_grille": hash_grille(variantes),
    }
    contenu["hash_gel"] = hash_gel(contenu)
    chemin = tmp_path / "grille_factice.json"
    chemin.write_text(json.dumps(contenu, indent=2, sort_keys=True))
    return charger_grille(chemin)


def sentinelle(racine: Path, jours: int, minutes: int = 10) -> int:
    """Une paire posterieure au fold, qui porte le dernier horodatage GLOBAL.

    Elle ne cote pas une seule minute du train : `paires_du_fold` l'ecarte, donc
    elle n'entre dans aucun univers. Rend son dernier horodatage.
    """
    debut = jours * JOUR_MS
    KlineStore(Path(racine)).ecrire("ZZSENTINELLE/USDT", [
        Candle(debut + b.open_time_ms, b.open, b.high, b.low, b.close, b.volume)
        for b in bougies_de_marche(minutes, graine=99)])
    return debut + (minutes - 1) * INTERVALLE_MS


def magasin(base: Path, paires: int = 3) -> tuple[Path, Fold]:
    """Le marche de `test_campagne` sur un fold reel de 62 j de train, et sa
    sentinelle. Le marche s'arrete a `train_fin` : la fenetre de test REELLE du
    fold n'a pas une bougie, donc toucher le test reel leverait au chargement."""
    preparer_marche(base, paires=paires, n_bougies=TRAIN_JOURS * 1440)
    sentinelle(base / "klines", SENTINELLE_JOURS)
    train_fin = TRAIN_JOURS * JOUR_MS
    return base / "klines", Fold(0, 0, train_fin, train_fin + JOUR_MS, train_fin + 31 * JOUR_MS)


@pytest.fixture(scope="module")
def rejeu(tmp_path_factory):
    """UN rejeu-garde, partage : le moteur rejoue un jour de marche sur 3 paires,
    et tous les tests de lecture portent sur SES bases, gardees comme en reel."""
    base = tmp_path_factory.mktemp("poste")
    racine, fold = magasin(base)
    grille = grille_factice(base)
    visuel = base / "v"
    donnees = rejouer_et_garder(racine, fold, SIGNAL, NOM_VARIANTE, grille, visuel)
    return SimpleNamespace(racine=racine, fold=fold, grille=grille, visuel=visuel,
                           donnees=donnees, pseudo=pseudo_fold(fold),
                           bases=visuel / f"fold{fold.index}-{SIGNAL}-{NOM_VARIANTE}")


def trades_du_ledger(bases: Path) -> list[dict]:
    """Les lignes du ledger GARDE, lues en sqlite direct — chemin independant de
    celui du poste, comme le depot l'exige partout ou deux lectures se croisent."""
    conn = sqlite3.connect(Path(bases) / "ledger.sqlite")
    conn.row_factory = sqlite3.Row
    lignes = [dict(r) for r in conn.execute("SELECT * FROM trades ORDER BY decision_id")]
    conn.close()
    return lignes


def test_le_rejeu_garde_le_ledger_et_rend_les_trades(rejeu):
    d = rejeu.donnees
    assert (rejeu.bases / "ledger.sqlite").exists()          # GARDE, pas ephemere
    n_trades_ledger = len(trades_du_ledger(rejeu.bases))
    n_trades_rendus = sum(len(p["trades"]) for p in d["par_paire"].values())
    assert n_trades_rendus == n_trades_ledger and n_trades_ledger > 0
    assert d["agregats"]["n_trades"] == n_trades_ledger


def test_chaque_trade_rendu_vient_du_ledger_champ_a_champ(rejeu):
    """Aucun champ recalcule : le trade rendu EST la ligne sqlite."""
    lignes = {(t["pair"], t["entry_ts_ms"]): t for t in trades_du_ledger(rejeu.bases)}
    rendus = [t for p in rejeu.donnees["par_paire"].values() for t in p["trades"]]
    assert len(rendus) == len(lignes)
    for rendu in rendus:
        ligne = lignes[(rendu["pair"], rendu["entry_ts_ms"])]
        for champ in ("pair", "qty", "entry_px", "notional", "entry_ts_ms",
                      "exit_px", "exit_ts_ms", "exit_reason", "pnl"):
            assert rendu[champ] == ligne[champ], champ
        assert set(rendu) == {"pair", "qty", "entry_px", "notional", "entry_ts_ms",
                              "exit_px", "exit_ts_ms", "exit_reason", "pnl"}


def test_un_repertoire_existant_est_refuse(tmp_path, rejeu):
    """Meme doctrine que la passe : un residu ferait relire les trades d'un rejeu
    precedent sous les memes run_id. Le refus NOMME le repertoire a supprimer."""
    visuel = tmp_path / "v"
    bases = visuel / f"fold{rejeu.fold.index}-{SIGNAL}-{NOM_VARIANTE}"
    bases.mkdir(parents=True)
    with pytest.raises(ValueError) as leve:
        rejouer_et_garder(rejeu.racine, rejeu.fold, SIGNAL, NOM_VARIANTE,
                          rejeu.grille, visuel)
    assert str(bases) in str(leve.value)


def test_les_bougies_rendues_s_arretent_a_la_fenetre_de_jeu(rejeu):
    """La reserve ne s'affiche jamais, et le contexte affiche est BORNE : rien
    au-dela de la fin du jeu, rien avant le lookback declare."""
    pseudo = rejeu.pseudo
    plancher = pseudo.test_debut_ms - LOOKBACK_AFFICHAGE_MINUTES * 60_000
    assert rejeu.donnees["par_paire"], "aucune paire tradee : le test porterait sur du vide"
    for paire in rejeu.donnees["par_paire"].values():
        temps = [c["time"] * 1000 for c in paire["candles"]]
        assert temps, "une paire tradee sans bougie n'est pas affichable"
        assert max(temps) < pseudo.test_fin_ms
        assert min(temps) >= plancher


def test_la_frontiere_de_reserve_refuse_au_dela(tmp_path):
    """`frontiere_reserve` = dernier horodatage GLOBAL - 180 j, et toute fenetre
    de jeu qui la mord leve. La geometrie pseudo-fold la respecte deja ; la garde
    est la ceinture, et un humain qui regarde la reserve la contamine."""
    racine = tmp_path / "klines"
    preparer_marche(tmp_path, paires=1, n_bougies=10)
    dernier = sentinelle(racine, jours=5, minutes=7)
    assert frontiere_reserve(racine) == dernier - RESERVE_JOURS * JOUR_MS
    # Un fold dont la fenetre de jeu tombe apres la frontiere : le magasin entier
    # vit dans sa propre reserve, donc rien n'y est affichable.
    train_fin = TRAIN_JOURS * JOUR_MS
    fold = Fold(0, 0, train_fin, train_fin + JOUR_MS, train_fin + 31 * JOUR_MS)
    with pytest.raises(ValueError, match="reserve"):
        rejouer_et_garder(racine, fold, SIGNAL, NOM_VARIANTE,
                          grille_factice(tmp_path), tmp_path / "v")


def test_un_signal_ou_une_variante_inconnus_sont_refuses(tmp_path):
    """Interface CLOSE des deux cotes : `NOMS_SIGNAUX` pour le signal, la grille
    gelee pour la variante. Un nom inconnu leve AVANT tout calcul."""
    grille = grille_factice(tmp_path)
    train_fin = TRAIN_JOURS * JOUR_MS
    fold = Fold(0, 0, train_fin, train_fin + JOUR_MS, train_fin + 31 * JOUR_MS)
    with pytest.raises(ValueError, match="signal"):
        rejouer_et_garder(tmp_path / "klines", fold, "signal_invente", NOM_VARIANTE,
                          grille, tmp_path / "v")
    with pytest.raises(ValueError, match="variante"):
        rejouer_et_garder(tmp_path / "klines", fold, SIGNAL, "12h-tp8-1c1",
                          grille, tmp_path / "v")


def json_embarque(html: str) -> dict:
    """Le bloc `<script type="application/json" id="donnees">` de la page.

    C'est la SOURCE UNIQUE du JS : compter les marqueurs revient donc a compter
    ce bloc, et le comparer au ledger ferme la porte a un ecran qui inventerait.
    """
    ouverture = '<script type="application/json" id="donnees">'
    debut = html.index(ouverture) + len(ouverture)
    return json.loads(html[debut:html.index("</script>", debut)])


def test_la_page_porte_autant_de_marqueurs_que_de_trades(rejeu):
    embarque = json_embarque(rendre_page(rejeu.donnees))
    n_embarques = sum(len(p["trades"]) for p in embarque["par_paire"].values())
    assert n_embarques == len(trades_du_ledger(rejeu.bases)) > 0


def test_l_en_tete_reprend_les_agregats_du_ledger_sans_recalcul(rejeu):
    """L'en-tete est peint par le JS depuis le JSON embarque : si celui-ci porte
    les agregats a l'identique, aucun chiffre de l'en-tete n'est recalcule."""
    embarque = json_embarque(rendre_page(rejeu.donnees))
    assert embarque["agregats"] == rejeu.donnees["agregats"]
    assert embarque["identite"] == rejeu.donnees["identite"]


def test_deux_rendus_du_meme_ledger_sont_sha_identiques(tmp_path, rejeu):
    """Determinisme de bout en bout : le MEME couple rejoue dans un autre
    repertoire rend le meme ledger, donc la meme page, au sha pres. Une horloge
    murale dans la page — ne serait-ce qu'une date de generation — les separerait."""
    bis = rejouer_et_garder(rejeu.racine, rejeu.fold, SIGNAL, NOM_VARIANTE,
                            rejeu.grille, tmp_path / "v")
    empreintes = [hashlib.sha256(rendre_page(d).encode()).hexdigest()
                  for d in (rejeu.donnees, bis)]
    assert empreintes[0] == empreintes[1]


def test_la_librairie_est_epinglee_et_le_repli_est_visible(rejeu):
    """Le CDN est epingle a une version EXACTE, et son echec se voit : une page
    blanche silencieuse ferait croire a l'absence de trades."""
    html = rendre_page(rejeu.donnees)
    assert html.count(URL_LIB) == 1
    assert "lightweight-charts@4.2.0" in URL_LIB
    assert "librairie non chargee" in html.lower()
    assert "onerror=" in html and "typeof LightweightCharts" in html


def test_la_page_refuse_d_ecraser_un_chemin_existant(tmp_path, rejeu):
    """Meme doctrine que la passe : un livrable ne s'ecrase pas en silence."""
    chemin = tmp_path / "poste.html"
    ecrire_page(rejeu.donnees, chemin)
    assert chemin.read_text(encoding="utf-8") == rendre_page(rejeu.donnees)
    with pytest.raises(ValueError) as leve:
        ecrire_page(rejeu.donnees, chemin)
    assert str(chemin) in str(leve.value)


def empreintes_du_depot() -> dict[str, str]:
    """Le magasin et les artefacts de decision, au hash pres. `empreinte_donnees`
    est la MEME lecture que celle dont la campagne tire son identite de donnees."""
    empreintes = {"klines": empreinte_donnees(RACINE_KLINES)}
    for nom in ARTEFACTS:
        chemin = RACINE / "data" / nom
        empreintes[nom] = (hashlib.sha256(chemin.read_bytes()).hexdigest()
                           if chemin.exists() else "absent")
    return empreintes


@pytest.mark.skipif(not RACINE_KLINES.exists(),
                    reason="data/klines absent : integrite reelle uniquement")
def test_le_poste_reel_produit_sa_page_sans_rien_toucher_ailleurs(tmp_path):
    """Le couple par DEFAUT, sur les vraies bougies, dans la fenetre DECLAREE.

    POURQUOI la fenetre est passee explicitement : SP10 etend le magasin vers le
    passe, donc la fenetre auto-derivee du magasin — et le decoupage qu'elle produit —
    changent a chaque mois telecharge ; laisser le poste deriver sa fenetre ferait
    porter ce test sur un fold different a chaque run (un fold recent sans trade,
    par exemple), au lieu du fold que la campagne a reellement mesure.

    Trois choses qu'aucune fixture ne peut prouver : que la CLI decoupe la fenetre et
    y choisit son fold ; que les marqueurs de la page reelle comptent exactement les
    trades du ledger reel ; et que l'ecran n'ecrit RIEN hors de sa sortie — grille,
    registre, klines et artefacts de passe sont compares au hash avant et apres.
    """
    avant = empreintes_du_depot()
    assert poste_visuel.main([
        "--sortie", str(tmp_path),
        "--debut-ms", str(FENETRE_DECLAREE_DEBUT_MS),
        "--fin-ms", str(FENETRE_DECLAREE_FIN_MS),
    ]) == poste_visuel.CODE_PAGE
    assert empreintes_du_depot() == avant, "le poste a modifie le depot hors de sa sortie"

    # « la CLI trouve seule sa fenetre » reste verifie — mais plus rien n'en depend :
    # le magasin doit COUVRIR la fenetre declaree, il n'a plus a lui etre egal.
    premier, dernier = fenetre_reelle(RACINE_KLINES)
    assert premier <= FENETRE_DECLAREE_DEBUT_MS
    assert dernier >= FENETRE_DECLAREE_FIN_MS

    pages = sorted(tmp_path.glob("poste_creux_de_marche_12h-tp8-1c1_fold*.html"))
    assert len(pages) == 1, f"une page attendue, trouve {[p.name for p in pages]}"
    bases = sorted(tmp_path.glob("fold*-creux_de_marche-12h-tp8-1c1"))
    assert len(bases) == 1 and (bases[0] / "ledger.sqlite").exists()   # bases GARDEES

    embarque = json_embarque(pages[0].read_text(encoding="utf-8"))
    assert embarque["identite"]["fold"] == FOLD_DECLARE
    trades = trades_du_ledger(bases[0])
    n_marques = sum(len(p["trades"]) for p in embarque["par_paire"].values())
    assert n_marques == len(trades) > 0
    assert embarque["agregats"]["n_trades"] == len(trades)
    assert embarque["agregats"]["pnl_net_total"] == sum(t["pnl"] for t in trades)

    # La reserve ne s'affiche JAMAIS, verifie sur la frontiere REELLE du magasin.
    frontiere = frontiere_reserve(RACINE_KLINES)
    for paire in embarque["par_paire"].values():
        assert max(c["time"] for c in paire["candles"]) * 1000 < frontiere

    # Le journal contrefactuel du fold reel pese ~800 Mo. Le poste le GARDE — c'est
    # sa doctrine —, mais pytest retient les trois derniers `tmp_path` : on le rend
    # ici pour que la suite ne laisse pas 2,4 Go derriere elle. Le ledger, lui, reste.
    (bases[0] / "journal.sqlite").unlink()


def test_les_onglets_suivent_l_ordre_de_volume_et_non_l_alphabet(rejeu):
    """`sort_keys=True` retrie les cles de `par_paire` a l'embarquement : lire
    l'ordre des onglets dans ce dictionnaire donnerait l'ALPHABET, alors que
    l'ordre de volume du train est ce qui decide quelles paires k_max a servies.
    C'est pour cela que l'ordre voyage dans une LISTE, `ordre_paires`.

    Le fold reel ne pouvait pas reveler le defaut : BTC/ETH/SOL est a la fois
    l'ordre de volume et l'ordre alphabetique. Les paires sont donc renommees
    ici en ordre volontairement ANTI-alphabetique.
    """
    assert rejeu.donnees["ordre_paires"] == list(rejeu.donnees["par_paire"])
    noms = ["ZZZ/USDT", "MMM/USDT", "AAA/USDT"]
    par_paire = dict(zip(noms, rejeu.donnees["par_paire"].values(), strict=True))
    donnees = {**rejeu.donnees, "ordre_paires": noms, "par_paire": par_paire}
    embarque = json_embarque(rendre_page(donnees))
    assert embarque["ordre_paires"] == noms                      # l'ordre du dict
    assert list(embarque["par_paire"]) == sorted(noms) != noms   # les cles, elles, triees
    # Et c'est bien la LISTE que le JS parcourt pour construire ses onglets.
    assert "socle.ordre_paires" in SCRIPT
    assert "Object.keys(socle.par_paire)" not in SCRIPT


def test_l_equity_est_chronologique_et_finit_sur_le_pnl_du_ledger(rejeu):
    """Trois proprietes, sans lesquelles la courbe serait un dessin.

    (a) temps STRICTEMENT croissant — lightweight-charts refuse le reste, et un
    cumul range par `decision_id` (paire, puis entree) serait un zigzag ;
    (b) le dernier point vaut le PnL net total du ledger — les deux chemins
    somment les MEMES trades dans deux ordres, donc seuls les derniers bits
    peuvent differer (meme tolerance que le croisement de la passe) ;
    (c) un point par INSTANT DE SORTIE distinct : deux trades sortis a la meme
    minute n'en font qu'un, celui qui porte le cumul apres les deux.
    """
    equity = rejeu.donnees["equity"]
    temps = [point["time"] for point in equity]
    assert temps == sorted(temps) and len(set(temps)) == len(temps) and temps

    trades = trades_du_ledger(rejeu.bases)
    total = sum(t["pnl"] for t in trades)
    assert equity[-1]["value"] == pytest.approx(total, rel=1e-12)
    assert equity[-1]["value"] == pytest.approx(
        rejeu.donnees["agregats"]["pnl_net_total"], rel=1e-12)

    instants = {t["exit_ts_ms"] for t in trades}
    assert len(equity) == len(instants)
    # Sur cette fixture aucune minute n'est partagee, donc la courbe porte bien
    # un point par trade ferme. Sur le fold reel 14, 17 trades rendent 12 points.
    assert len(equity) == len(trades)


def test_une_sortie_deja_au_plafond_refuse_en_nommant_quoi_supprimer(tmp_path, rejeu):
    """Le poste GARDE ses bases et n'efface jamais rien : sans borne sur le CUMUL,
    dix rejeux deposent 8 Go sans qu'aucune regle ne s'y oppose. Le refus nomme le
    plus lourd — un `JournalSature` leve en cours de rejeu dirait qu'on est au bout
    du budget, jamais ce qui l'occupe."""
    visuel = tmp_path / "v"
    (visuel / "fold9-vieux_rejeu-1h").mkdir(parents=True)
    (visuel / "fold9-vieux_rejeu-1h" / "journal.sqlite").write_bytes(b"x" * 4096)
    with pytest.raises(ValueError) as leve:
        rejouer_et_garder(rejeu.racine, rejeu.fold, SIGNAL, NOM_VARIANTE,
                          rejeu.grille, visuel, plafond_octets=1024)
    assert "fold9-vieux_rejeu-1h" in str(leve.value) and "plafond" in str(leve.value)


def test_le_budget_du_journal_est_le_plafond_moins_ce_qui_est_deja_la(tmp_path):
    """Ce que le refus prealable ne couvre pas, `verifier_plafond` le tient : le
    residu part au moteur, donc le journal NEUF depasse son budget exactement
    quand le repertoire depasserait le plafond."""
    visuel = tmp_path / "v"
    visuel.mkdir()
    assert _budget_du_journal(visuel, 1000) == 1000          # sortie vide : tout le budget
    (visuel / "deja.sqlite").write_bytes(b"x" * 600)
    assert _budget_du_journal(visuel, 1000) == 400           # le CUMUL est deduit
    assert taille_cumulee(visuel) == 600 and poids(600) == "600 o"
