"""Integration reelle courte : le gabarit arme traverse le moteur de campagne.

Tous les autres tests de la chaine tournent sur le marche synthetique de
`test_campagne`. Celui-ci prend de VRAIES bougies, sur un fold court, et verifie
les deux choses qu'une fixture ne peut pas prouver : que le contrat des
barrieres du moteur reel tient face aux intentions que le gabarit produit sur
des prix reels, et que deux executions identiques rendent le meme resultat au
bit pres. Il skippe proprement si `data/klines` est absent — les donnees ne sont
pas dans le depot.

La fenetre est ANCREE 250 jours avant le dernier horodatage reel : elle vit donc
entierement avant la frontiere de la vraie reserve de 180 jours, et
`reserve_jours=0` n'ouvre ici aucune porte sur l'echantillon garde. L'assertion
d'ancrage est dans le test, elle n'est pas une promesse de commentaire.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

RACINE_KLINES = Path(__file__).resolve().parent.parent.parent / "data" / "klines"

pytestmark = pytest.mark.skipif(
    not RACINE_KLINES.exists(),
    reason="data/klines absent : test d'integration sur donnees reelles uniquement",
)

HEURE_MS = 3_600_000
RESERVE_JOURS = 180
"""La reserve reelle de `decouper` : ce dont la fenetre du test doit rester en deca."""

ANCRAGE_JOURS = 250
"""Recul de la fenetre par rapport au dernier horodatage. 250 > 180 + 42 jours de
fold : la fenetre entiere, train compris, tombe avant la frontiere de la reserve."""

NOM_VARIANTE = "1h-tp3-1c1"


def _dernier_horodatage_du_fichier(chemin: Path) -> int:
    """Le plus grand `open_time_ms` d'un parquet, par ses statistiques si elles
    existent, par lecture de la colonne sinon.

    Les statistiques de groupe de lignes rendent la borne en quelques
    millisecondes la ou relire 107 millions d'horodatages en couterait dix
    secondes. Quand elles manquent, on LIT — jamais de borne de repli, qui
    ferait passer une fenetre mal ancree pour une fenetre ancree.
    """
    import pyarrow.compute as pc
    import pyarrow.parquet as pq

    metadonnees = pq.ParquetFile(chemin).metadata
    colonne = metadonnees.schema.names.index("open_time_ms")
    stats = [metadonnees.row_group(g).column(colonne).statistics
             for g in range(metadonnees.num_row_groups)]
    if not stats or any(s is None for s in stats):
        table = pq.read_table(chemin, columns=["open_time_ms"])
        return int(pc.max(table["open_time_ms"]).as_py())
    return max(int(s.max) for s in stats)


def _dernier_horodatage_reel() -> int:
    """Le dernier horodatage du magasin entier — la borne dont se retranche la reserve."""
    fichiers = sorted(RACINE_KLINES.glob("*.parquet"))
    if not fichiers:
        pytest.skip("data/klines vide : aucune bougie reelle a traverser")
    return max(_dernier_horodatage_du_fichier(f) for f in fichiers)


def test_fade_de_spike_traverse_la_campagne_sur_un_fold_court_reel(tmp_path):
    """Le gabarit passe le contrat des barrieres du moteur reel, et deux
    executions sont bit-a-bit identiques (determinisme)."""
    from scripts.armement_signaux import fabrique_du_fold
    from scripts.lancer_campagne import executer_fold_par_fold
    from tbot.core.costs import FEE_BPS_DEFAUT
    from tbot.core.ledger import Ledger
    from tbot.engine.barrieres import Barrieres
    from tbot.validation import campagne
    from tbot.validation.campagne import Variante, run_id_de
    from tbot.validation.folds import JOUR_MS, decouper
    from tbot.validation.marche_du_fold import paires_du_fold

    dernier = _dernier_horodatage_reel()
    fin = dernier - ANCRAGE_JOURS * JOUR_MS
    folds = decouper(fin - 40 * JOUR_MS, fin, horizon_ms=HEURE_MS, train_jours=30,
                     test_jours=2, glissement_jours=30, reserve_jours=0)
    assert len(folds) == 1, "un seul fold court : le test mesure la traversee, pas le volume"
    fold = folds[0]
    # ANCRAGE : la fenetre ENTIERE, train compris, vit avant la frontiere de la
    # vraie reserve. C'est ce qui rend `reserve_jours=0` legitime ici et nulle
    # part ailleurs — sans cette borne, le test consommerait l'echantillon garde.
    assert fold.test_fin_ms < dernier - RESERVE_JOURS * JOUR_MS
    assert fold.train_debut_ms < fold.train_fin_ms < fold.test_debut_ms < fold.test_fin_ms

    paires = paires_du_fold(RACINE_KLINES, fold, taille=6)
    assert paires, "univers vide : le fold n'a rien a rejouer"
    variantes = [Variante(NOM_VARIANTE, HEURE_MS, Barrieres(3.0, 3.0), 7.0)]

    def fabrique(f):
        return fabrique_du_fold(RACINE_KLINES, f, paires, "fade_de_spike", 20,
                                horizons_ms=frozenset({HEURE_MS}), bornes_selection=3)

    a = executer_fold_par_fold(RACINE_KLINES, [fold], variantes, fabrique, tmp_path / "a",
                               {fold.index: paires})
    b = executer_fold_par_fold(RACINE_KLINES, [fold], variantes, fabrique, tmp_path / "b",
                               {fold.index: paires})
    ra, rb = a[NOM_VARIANTE][fold.index], b[NOM_VARIANTE][fold.index]
    assert ra.rendement_sur_notionnel == rb.rendement_sur_notionnel   # determinisme strict
    assert ra.rendement == rb.rendement

    # Le contrat des barrieres n'est EXERCE que si le gabarit a produit des
    # intentions : sans trade, le moteur n'a rien eu a refuser et le test serait
    # vert sur du vide. On exige donc des trades, et on compare les LIGNES du
    # ledger, pas seulement les deux agregats qui pourraient coincider par hasard.
    run_id = run_id_de(fold.index, variantes[0], "")
    lignes = [Ledger(tmp_path / cote / "ledger.sqlite", run_id,
                     campagne.CAPITAL_BASE, FEE_BPS_DEFAUT).raw_rows() for cote in ("a", "b")]
    assert lignes[0], "aucun trade : le contrat des barrieres n'aurait pas ete traverse"
    assert lignes[0] == lignes[1]
