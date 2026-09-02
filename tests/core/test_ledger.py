import sqlite3

import pytest

from tbot.core.ledger import Ledger, MissingMark, ReconciliationError


def corrompre(led, delta: float) -> None:
    """Desynchronise la colonne pnl du chemin cash, pour armer reconcile().

    Cet outil vit dans les tests : une methode dont le seul role est de
    desynchroniser la source de verite comptable n'a rien a faire dans le
    module dont tout le projet depend.
    """
    led.conn.execute(
        "UPDATE trades SET pnl = pnl + ? WHERE run_id=? AND exit_px IS NOT NULL",
        (delta, led.run_id),
    )
    led.conn.commit()


def make_ledger(tmp_path, capital=1000.0):
    return Ledger(
        db_path=tmp_path / "ledger.sqlite3",
        run_id="run-test-001",
        capital_base=capital,
        fee_bps=10.0,
    )


def test_un_aller_retour_a_prix_constant_reduit_l_equity_du_cout(tmp_path):
    led = make_ledger(tmp_path)
    led.record_entry("d1", "BTC/USDT", qty=1.0, entry_px=100.0, spread_bps=0.0, ts_ms=1000)
    pnl = led.record_exit("d1", exit_px=100.0, spread_bps=0.0, ts_ms=2000, reason="time_stop")
    assert pnl == pytest.approx(-0.2, abs=1e-9)
    assert led.equity(marks={}) == pytest.approx(1000.0 - 0.2, abs=1e-9)


def test_invariant_comptable_vert_apres_un_cycle_complet(tmp_path):
    led = make_ledger(tmp_path)
    led.record_entry("d1", "ETH/USDT", qty=2.0, entry_px=50.0, spread_bps=4.0, ts_ms=1)
    led.record_exit("d1", exit_px=52.0, spread_bps=4.0, ts_ms=2, reason="take_profit")
    led.reconcile(marks={})


def test_invariant_vert_avec_une_position_encore_ouverte(tmp_path):
    led = make_ledger(tmp_path)
    led.record_entry("d1", "SOL/USDT", qty=3.0, entry_px=20.0, spread_bps=0.0, ts_ms=1)
    led.reconcile(marks={"SOL/USDT": 21.0})


def test_invariant_rouge_si_le_ledger_est_corrompu(tmp_path):
    """Le test qui aurait attrape les 15.94 USDT de frais manquants en 5 secondes."""
    led = make_ledger(tmp_path)
    led.record_entry("d1", "BTC/USDT", qty=1.0, entry_px=100.0, spread_bps=0.0, ts_ms=1)
    led.record_exit("d1", exit_px=110.0, spread_bps=0.0, ts_ms=2, reason="take_profit")
    corrompre(led, delta=5.0)
    with pytest.raises(ReconciliationError):
        led.reconcile(marks={})


def test_position_ouverte_sans_mark_leve_une_erreur(tmp_path):
    """Fail-closed : pas de prix, pas de valorisation inventee."""
    led = make_ledger(tmp_path)
    led.record_entry("d1", "PEPE/USDT", qty=10.0, entry_px=1.0, spread_bps=0.0, ts_ms=1)
    with pytest.raises(MissingMark):
        led.equity(marks={})


def test_chaque_ligne_porte_les_cinq_colonnes_de_tracabilite(tmp_path):
    led = make_ledger(tmp_path)
    led.record_entry("d1", "BTC/USDT", qty=1.0, entry_px=100.0, spread_bps=3.0, ts_ms=1)
    rows = led.raw_rows()
    assert len(rows) == 1
    r = rows[0]
    for col in ("run_id", "capital_base", "fee_bps", "spread_bps", "decision_id"):
        assert r[col] is not None, f"colonne de tracabilite manquante: {col}"
    assert r["run_id"] == "run-test-001"
    assert r["capital_base"] == 1000.0


def test_deux_sorties_sur_la_meme_decision_sont_refusees(tmp_path):
    led = make_ledger(tmp_path)
    led.record_entry("d1", "BTC/USDT", qty=1.0, entry_px=100.0, spread_bps=0.0, ts_ms=1)
    led.record_exit("d1", exit_px=101.0, spread_bps=0.0, ts_ms=2, reason="tp")
    with pytest.raises(ValueError):
        led.record_exit("d1", exit_px=102.0, spread_bps=0.0, ts_ms=3, reason="tp")


def test_sortie_sans_entree_est_refusee(tmp_path):
    led = make_ledger(tmp_path)
    with pytest.raises(KeyError):
        led.record_exit("inconnu", exit_px=100.0, spread_bps=0.0, ts_ms=1, reason="tp")


@pytest.mark.parametrize(
    ("champ", "valeur"),
    [("qty", 0.0), ("qty", -1.0), ("entry_px", 0.0), ("entry_px", -100.0),
     ("spread_bps", -1.0)],
)
def test_record_entry_refuse_ce_que_pnl_net_refuse(tmp_path, champ, valeur):
    """Meme contrat aux trois points d'entree : Candle, pnl_net, record_entry.

    Une ligne empoisonnee rend l'invariant INCALCULABLE (ValueError de bas niveau
    au lieu de ReconciliationError) et la position definitivement infermable.
    """
    led = make_ledger(tmp_path)
    args = {"qty": 1.0, "entry_px": 100.0, "spread_bps": 0.0}
    args[champ] = valeur
    with pytest.raises(ValueError):
        led.record_entry("d1", "BTC/USDT", ts_ms=1, **args)
    assert led.raw_rows() == [], "une ligne empoisonnee a ete ecrite"


def test_appender_apres_un_changement_de_capital_est_refuse(tmp_path):
    """P7. Le capital du legacy a bascule cinq fois entre 100 et 10 000 USDT
    dans le meme ledger. capital_base s'annule algebriquement des deux cotes de
    l'invariant : reconcile() reste vert et ne peut donc pas l'attraper."""
    db = tmp_path / "ledger.sqlite3"
    petit = Ledger(db_path=db, run_id="run-1", capital_base=100.0, fee_bps=10.0)
    petit.record_entry("d1", "BTC/USDT", qty=0.1, entry_px=100.0, spread_bps=0.0, ts_ms=1)

    gros = Ledger(db_path=db, run_id="run-1", capital_base=10_000.0, fee_bps=10.0)
    with pytest.raises(ValueError, match="capital_base"):
        gros.record_entry("d2", "BTC/USDT", qty=0.1, entry_px=100.0, spread_bps=0.0, ts_ms=2)
    assert len(petit.raw_rows()) == 1


def test_appender_apres_un_changement_de_fee_bps_est_refuse(tmp_path):
    db = tmp_path / "ledger.sqlite3"
    a = Ledger(db_path=db, run_id="run-1", capital_base=1000.0, fee_bps=10.0)
    a.record_entry("d1", "BTC/USDT", qty=1.0, entry_px=100.0, spread_bps=0.0, ts_ms=1)

    b = Ledger(db_path=db, run_id="run-1", capital_base=1000.0, fee_bps=2.0)
    with pytest.raises(ValueError, match="fee_bps"):
        b.record_entry("d2", "BTC/USDT", qty=1.0, entry_px=100.0, spread_bps=0.0, ts_ms=2)


def test_un_autre_run_id_dans_le_meme_fichier_reste_libre(tmp_path):
    """Le verrou porte sur le run, pas sur le fichier : deux runs cohabitent."""
    db = tmp_path / "ledger.sqlite3"
    a = Ledger(db_path=db, run_id="run-1", capital_base=100.0, fee_bps=10.0)
    a.record_entry("d1", "BTC/USDT", qty=0.1, entry_px=100.0, spread_bps=0.0, ts_ms=1)
    b = Ledger(db_path=db, run_id="run-2", capital_base=10_000.0, fee_bps=2.0)
    b.record_entry("d1", "BTC/USDT", qty=0.1, entry_px=100.0, spread_bps=0.0, ts_ms=1)
    assert len(b.raw_rows()) == 1


def test_aucun_outil_de_corruption_n_est_livre_dans_le_ledger():
    """Une methode dont le seul role est de desynchroniser la source de verite
    comptable, importable par n'importe quel appelant, dans le module dont tout
    le projet depend. L'outil vit dans les tests, pas dans tbot/."""
    assert not hasattr(Ledger, "_corrompre_pour_test")


def test_le_notionnel_est_stocke_a_l_entree(tmp_path):
    """Sans lui, comparer une strategie a 25 % d'exposition a un B&H a 100 %
    est impossible : le verdict doit etre rendu en % du notionnel deploye."""
    led = make_ledger(tmp_path)
    led.record_entry("d1", "BTC/USDT", qty=2.0, entry_px=50.0, spread_bps=0.0, ts_ms=1)
    assert led.raw_rows()[0]["notional"] == pytest.approx(100.0)


def test_le_notionnel_deploye_cumule_les_entrees(tmp_path):
    led = make_ledger(tmp_path)
    led.record_entry("d1", "BTC/USDT", qty=2.0, entry_px=50.0, spread_bps=0.0, ts_ms=1)
    led.record_entry("d2", "ETH/USDT", qty=1.0, entry_px=30.0, spread_bps=0.0, ts_ms=2)
    assert led.notional_deploye() == pytest.approx(130.0)


def test_notional_deploye_vaut_zero_sur_un_ledger_vide(tmp_path):
    assert make_ledger(tmp_path).notional_deploye() == 0.0


def connexion_fermee(conn) -> bool:
    """Vrai si la connexion refuse toute requete parce qu'elle est close.

    On INTERROGE la connexion plutot que de croire un drapeau : c'est le
    descripteur rendu au systeme qui est en jeu, pas un booleen de notre cru.
    """
    try:
        conn.execute("SELECT 1")
    except sqlite3.ProgrammingError as ferme:
        return "closed" in str(ferme)
    return False


def test_le_ledger_se_ferme_et_la_fermeture_est_idempotente(tmp_path):
    """AJOUT D'API du harnais. `rmtree` ne fait qu'un `unlink` et POSIX ne rend
    les blocs qu'a la fermeture du dernier descripteur : sans `close()`, l'heure
    a laquelle une base supprimee est rendue au systeme etait decidee par le
    ramasse-miettes. Deux appels ne doivent pas lever — un `finally` peut tomber
    sur un ledger deja ferme."""
    led = make_ledger(tmp_path)
    led.record_entry("d1", "BTC/USDT", 1.0, 100.0, 0.0, 1_000)
    assert not connexion_fermee(led.conn)
    led.close()
    assert connexion_fermee(led.conn)
    led.close()
    assert connexion_fermee(led.conn)


def test_la_fermeture_ne_perd_aucune_ecriture_deja_faite(tmp_path):
    """`close()` ne commite ni n'annule : chaque ecriture l'a deja ete par la
    methode qui l'a faite. Une fermeture qui perdrait une ligne emporterait la
    piste d'audit du fold, qui est ce qu'on veut lire apres un incident."""
    led = make_ledger(tmp_path)
    led.record_entry("d1", "BTC/USDT", 1.0, 100.0, 0.0, 1_000)
    led.record_exit("d1", 110.0, 0.0, 2_000, "tp")
    attendu = led.raw_rows()
    led.close()
    relu = make_ledger(tmp_path)
    assert relu.raw_rows() == attendu
    relu.close()


def test_les_lignes_brutes_sortent_TRIEES_par_decision_id(tmp_path):
    """L'ordre de `raw_rows` est l'ordre de SOMMATION des edges en virgule
    flottante, donc celui du chiffre publie a 17 chiffres significatifs. Il
    venait du plan de requete : l'index `(run_id, decision_id)` le rendait deja
    trie, mais un ANALYZE ou un index de plus l'auraient change. Determinisme de
    principe, et non plus seulement de fait."""
    led = make_ledger(tmp_path)
    for decision in ("z-3", "a-1", "m-2"):
        led.record_entry(decision, "BTC/USDT", 1.0, 100.0, 0.0, 1_000)
    assert [r["decision_id"] for r in led.raw_rows()] == ["a-1", "m-2", "z-3"]
    led.close()
