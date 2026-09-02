import sqlite3

import pytest

from tbot.engine.journal import ACTION_ENTREE, ACTION_REJET, Journal


def test_une_entree_et_un_rejet_sont_tous_deux_enregistres(tmp_path):
    """Le legacy a journalise 158 decisions et 158 entrees : ZERO rejet.
    Sans contrefactuelle, la selectivite du filtre est immesurable."""
    j = Journal(tmp_path / "j.sqlite3", run_id="r1")
    j.enregistrer("d1", "BTC/USDT", 1000, ACTION_ENTREE, "momentum_ok")
    j.enregistrer("d2", "ETH/USDT", 1001, ACTION_REJET, "spread_trop_large")
    rows = j.rows()
    assert len(rows) == 2
    assert {r["action"] for r in rows} == {ACTION_ENTREE, ACTION_REJET}


def test_le_taux_de_rejet_est_calculable(tmp_path):
    j = Journal(tmp_path / "j.sqlite3", run_id="r1")
    j.enregistrer("d1", "BTC/USDT", 1, ACTION_ENTREE, "ok")
    for i in range(3):
        j.enregistrer(f"r{i}", "ETH/USDT", 2 + i, ACTION_REJET, "spread")
    assert j.taux_de_rejet() == pytest.approx(0.75)


def test_un_taux_de_rejet_de_100_pourcent_est_detectable(tmp_path):
    """Un filtre qui rejette tout est le symptome d'un capteur mort, pas de selectivite."""
    j = Journal(tmp_path / "j.sqlite3", run_id="r1")
    for i in range(10):
        j.enregistrer(f"r{i}", "BTC/USDT", i, ACTION_REJET, "donnee_absente")
    assert j.taux_de_rejet() == 1.0


def test_une_action_inconnue_est_refusee(tmp_path):
    j = Journal(tmp_path / "j.sqlite3", run_id="r1")
    with pytest.raises(ValueError):
        j.enregistrer("d1", "BTC/USDT", 1, "peut-etre", "hmm")


def test_une_raison_vide_est_refusee(tmp_path):
    """Un rejet sans raison ne vaut pas mieux qu'un silence."""
    j = Journal(tmp_path / "j.sqlite3", run_id="r1")
    with pytest.raises(ValueError):
        j.enregistrer("d1", "BTC/USDT", 1, ACTION_REJET, "")


def test_les_details_sont_stockes_en_json(tmp_path):
    j = Journal(tmp_path / "j.sqlite3", run_id="r1")
    j.enregistrer("d1", "BTC/USDT", 1, ACTION_REJET, "spread", {"spread_bps": 42.0})
    import json

    assert json.loads(j.rows()[0]["details"])["spread_bps"] == 42.0


def test_journal_vide_a_un_taux_de_rejet_nul(tmp_path):
    j = Journal(tmp_path / "j.sqlite3", run_id="r1")
    assert j.taux_de_rejet() == 0.0


def test_une_raison_none_est_refusee(tmp_path):
    j = Journal(tmp_path / "j.sqlite3", run_id="r1")
    with pytest.raises(ValueError):
        j.enregistrer("d1", "BTC/USDT", 1, ACTION_REJET, None)


def test_le_journal_refuse_une_ligne_dupliquee(tmp_path):
    """Sans index unique, une reprise apres incident double les lignes."""
    import sqlite3

    j = Journal(tmp_path / "j.sqlite3", run_id="r1")
    j.enregistrer("d1", "BTC/USDT", 1, ACTION_ENTREE, "ok")
    with pytest.raises(sqlite3.IntegrityError):
        j.enregistrer("d1", "BTC/USDT", 1, ACTION_ENTREE, "ok")


def test_le_mode_batch_ne_commite_qu_au_flush(tmp_path):
    """300 us par ligne contre 1,4 us en batch : facteur 214 sur le goulot."""
    chemin = tmp_path / "j.sqlite3"
    j = Journal(chemin, run_id="r1", batch=True)
    for i in range(5):
        j.enregistrer(f"d{i}", "BTC/USDT", i, ACTION_REJET, "raison")
    autre = Journal(chemin, run_id="r1")
    assert autre.rows() == [], "les lignes ne doivent pas etre visibles avant flush"
    j.flush()
    assert len(Journal(chemin, run_id="r1").rows()) == 5


def connexion_fermee(conn) -> bool:
    """Vrai si la connexion refuse toute requete parce qu'elle est close."""
    try:
        conn.execute("SELECT 1")
    except sqlite3.ProgrammingError as ferme:
        return "closed" in str(ferme)
    return False


def test_le_journal_se_ferme_et_la_fermeture_est_idempotente(tmp_path):
    """AJOUT D'API du harnais, meme motif que `Ledger.close` : un repertoire de
    bases supprime dont les descripteurs restaient ouverts n'etait pas rendu au
    systeme de fichiers, et un `journal.sqlite-journal` orphelin a ete observe."""
    j = Journal(tmp_path / "j.sqlite3", run_id="r1")
    j.enregistrer("d1", "BTC/USDT", 1, ACTION_ENTREE, "ok")
    assert not connexion_fermee(j.conn)
    j.close()
    assert connexion_fermee(j.conn)
    j.close()
    assert connexion_fermee(j.conn)


def test_la_fermeture_du_journal_ne_commite_pas_a_la_place_de_flush(tmp_path):
    """En mode batch, c'est `flush()` qui commite. Faire commiter `close()`
    transformerait une fermeture en ecriture et rendrait durable ce qu'une
    interruption avait laisse en transaction."""
    chemin = tmp_path / "j.sqlite3"
    j = Journal(chemin, run_id="r1", batch=True)
    j.enregistrer("d1", "BTC/USDT", 1, ACTION_ENTREE, "ok")
    j.close()
    relu = Journal(chemin, run_id="r1")
    assert relu.rows() == []
    relu.close()


def test_flush_puis_fermeture_conserve_les_lignes(tmp_path):
    """Le pendant du precedent : ce que `flush()` a commite survit a la fermeture."""
    chemin = tmp_path / "j.sqlite3"
    j = Journal(chemin, run_id="r1", batch=True)
    j.enregistrer("d1", "BTC/USDT", 1, ACTION_ENTREE, "ok")
    j.flush()
    j.close()
    relu = Journal(chemin, run_id="r1")
    assert len(relu.rows()) == 1
    relu.close()
