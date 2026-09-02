import numpy as np
import pytest

from tbot.data.colonnes import MarcheAligne, PaireColonnes
from tbot.strategie.indice import IndiceDeMarche, construire_indice  # noqa: F401 — type produit
from tbot.validation.folds import JOUR_MS

MINUTE_MS = 60_000


def _paire(nom: str, closes_jour: list[float], debut_ms: int = 0) -> PaireColonnes:
    """Une bougie VIVANTE par jour, au dernier pas du jour : suffisant pour un
    indice journalier, et minuscule."""
    n = len(closes_jour)
    ts = debut_ms + np.arange(n, dtype=np.int64) * JOUR_MS + (JOUR_MS - MINUTE_MS)
    c = np.asarray(closes_jour, dtype=np.float64)
    return PaireColonnes(nom, ts, c, c, c, c, np.full(n, 10.0))


def _marche(paires: list[PaireColonnes]) -> MarcheAligne:
    # Note d'implementation : `MarcheAligne.assembler` n'existe pas dans ce
    # depot. Le vrai constructeur est `MarcheAligne(dict[str, PaireColonnes])`,
    # qui calcule lui-meme son axe temporel (union triee des horodatages).
    return MarcheAligne({p.pair: p for p in paires})


def test_l_indice_est_la_moyenne_equiponderee_des_rendements_journaliers():
    a = _paire("A/USDT", [100.0, 110.0, 121.0])   # +10 %, +10 %
    b = _paire("B/USDT", [200.0, 180.0, 162.0])   # -10 %, -10 %
    indice = construire_indice(_marche([a, b]), ["A/USDT", "B/USDT"], 0, 3 * JOUR_MS)
    # jour 1 : moyenne(+10 %, -10 %) = 0 % ; jour 2 : idem. Base 1.0 au soir du jour 0.
    assert indice.valeurs[0] == 1.0
    assert indice.valeurs[1] == pytest.approx(1.0)
    assert indice.valeurs[2] == pytest.approx(1.0)


def test_l_acces_est_borne_au_jour_strictement_clos_avant_ts():
    a = _paire("A/USDT", [100.0, 110.0, 121.0])
    indice = construire_indice(_marche([a]), ["A/USDT"], 0, 3 * JOUR_MS)
    # Au milieu du jour 1, seul le jour 0 est clos : valeur = base 1.0.
    assert indice.valeur_a(JOUR_MS + 5 * MINUTE_MS) == 1.0
    # Juste apres la cloture du jour 1, sa valeur (1.10) devient visible.
    assert indice.valeur_a(2 * JOUR_MS) == pytest.approx(1.10)
    assert indice.jours_clos_avant(2 * JOUR_MS) == 2


def test_le_record_bas_est_vrai_au_creux_et_faux_ailleurs():
    # 10 jours : descente puis remontee. Records bas aux jours 0..4, plus apres.
    closes = [100.0, 98.0, 96.0, 94.0, 92.0, 95.0, 97.0, 99.0, 101.0, 103.0]
    a = _paire("A/USDT", closes)
    indice = construire_indice(_marche([a]), ["A/USDT"], 0, 10 * JOUR_MS)
    ts_apres = lambda j: (j + 1) * JOUR_MS  # noqa: E731 — premier instant ou le jour j est clos
    assert indice.record_bas_a(ts_apres(4), fenetre_jours=5) is True
    assert indice.record_bas_a(ts_apres(8), fenetre_jours=5) is False
    assert indice.record_haut_a(ts_apres(8), fenetre_jours=5) is True


def test_une_fenetre_plus_longue_que_l_historique_clos_leve():
    a = _paire("A/USDT", [100.0, 101.0, 102.0])
    indice = construire_indice(_marche([a]), ["A/USDT"], 0, 3 * JOUR_MS)
    with pytest.raises(ValueError, match="fenetre"):
        indice.record_bas_a(2 * JOUR_MS, fenetre_jours=10)


def test_un_jour_sans_aucune_paire_cotee_leve():
    # A ne cote pas le jour 1 (bougie absente) et il est la seule paire.
    ts = np.array([JOUR_MS - MINUTE_MS, 2 * JOUR_MS + 1], dtype=np.int64)
    c = np.array([100.0, 101.0])
    a = PaireColonnes("A/USDT", ts, c, c, c, c, np.full(2, 10.0))
    with pytest.raises(ValueError, match="aucune paire"):
        construire_indice(_marche([a]), ["A/USDT"], 0, 3 * JOUR_MS)


def test_une_bougie_morte_n_est_pas_une_cotation_pour_l_indice():
    """S6.2 : volume 0 = pas de cote. Le close reporte d'une bougie morte ne
    doit pas entrer dans l'indice."""
    n = 3
    ts = np.arange(n, dtype=np.int64) * JOUR_MS + (JOUR_MS - MINUTE_MS)
    c = np.array([100.0, 100.0, 90.0])
    vol = np.array([10.0, 0.0, 10.0])          # jour 1 : mort
    a = PaireColonnes("A/USDT", ts, c, c, c, c, vol)
    b = _paire("B/USDT", [50.0, 55.0, 60.0])
    indice = construire_indice(_marche([a, b]), ["A/USDT", "B/USDT"], 0, 3 * JOUR_MS)
    # Jour 1 : seule B cote (+10 %) -> indice 1.10. Jour 2 : A revient
    # (90/100 = -10 % sur DEUX jours de silence, mesure contre sa DERNIERE
    # cotation vivante), B +9.09 % -> moyenne des deux.
    assert indice.valeurs[1] == pytest.approx(1.10)
