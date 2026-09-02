import numpy as np
import pytest  # noqa: F401 — utilise par les taches 4 et 5, ajoutees dans ce meme fichier

from tbot.data.colonnes import PaireColonnes
from tbot.strategie.signaux import CreuxDeMarche, SommetDeMarche
from tbot.validation.folds import JOUR_MS
from tests.strategie.test_indice import _marche, _paire

MINUTE_MS = 60_000


def _vue_neutre() -> PaireColonnes:
    ts = np.arange(40, dtype=np.int64) * MINUTE_MS
    c = np.full(40, 100.0)
    return PaireColonnes("X/USDT", ts, c, c, c, c, np.full(40, 10.0))


def _indice_en_v():
    from tbot.strategie.indice import construire_indice
    closes = [100.0, 98.0, 96.0, 94.0, 92.0, 95.0, 97.0, 99.0, 101.0, 103.0]
    a = _paire("A/USDT", closes)
    return construire_indice(_marche([a]), ["A/USDT"], 0, 10 * JOUR_MS)


def test_creux_tire_au_record_bas_et_pas_ailleurs():
    signal = CreuxDeMarche(_indice_en_v(), fenetre_jours=5)
    assert signal.nom == "creux_de_marche"
    assert signal.tire(_vue_neutre(), 5 * JOUR_MS + MINUTE_MS) is True     # jour 4 clos : creux
    assert signal.tire(_vue_neutre(), 9 * JOUR_MS + MINUTE_MS) is False    # remontee


def test_sommet_est_le_miroir_exact():
    signal = SommetDeMarche(_indice_en_v(), fenetre_jours=5)
    assert signal.nom == "sommet_de_marche"
    assert signal.tire(_vue_neutre(), 5 * JOUR_MS + MINUTE_MS) is False
    assert signal.tire(_vue_neutre(), 9 * JOUR_MS + MINUTE_MS) is True


def test_les_signaux_d_indice_ignorent_la_paire_interrogee():
    """Le signal est de niveau MARCHE : la meme reponse quelle que soit la vue."""
    signal = CreuxDeMarche(_indice_en_v(), fenetre_jours=5)
    autre = _vue_neutre()
    ts = 5 * JOUR_MS + MINUTE_MS
    assert signal.tire(_vue_neutre(), ts) == signal.tire(autre, ts)


def test_le_signal_est_deterministe_et_pur():
    signal = CreuxDeMarche(_indice_en_v(), fenetre_jours=5)
    ts = 5 * JOUR_MS + MINUTE_MS
    assert [signal.tire(_vue_neutre(), ts) for _ in range(3)] == [True, True, True]


def test_decisions_identiques_a_serie_tronquee_et_entiere():
    """LE verrou d'etancheite : tronquer l'indice au present ne change AUCUNE
    decision passee — donc aucune decision ne lisait le futur."""
    from tbot.strategie.indice import IndiceDeMarche
    entier = _indice_en_v()
    for n_jours in range(5, 10):
        tronque = IndiceDeMarche(
            entier.debut_ms, entier.jours_fin_ms[:n_jours], entier.valeurs[:n_jours]
        )
        ts = n_jours * JOUR_MS + MINUTE_MS
        for cls in (CreuxDeMarche, SommetDeMarche):
            assert cls(entier, 5).tire(_vue_neutre(), ts) == \
                cls(tronque, 5).tire(_vue_neutre(), ts)
