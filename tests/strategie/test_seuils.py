import numpy as np
import pytest

from tbot.data.colonnes import PaireColonnes
from tbot.strategie.seuils import SeuilNonMesurable, heures_favorables, seuil_spike

MINUTE_MS = 60_000
HEURE_MS = 3_600_000


def _minutes(closes: np.ndarray, debut_ms: int = 0, volume: float = 10.0) -> PaireColonnes:
    n = len(closes)
    ts = debut_ms + np.arange(n, dtype=np.int64) * MINUTE_MS
    c = np.asarray(closes, dtype=np.float64)
    return PaireColonnes("T/USDT", ts, c, c, c, c, np.full(n, volume))


def test_le_seuil_spike_est_le_percentile_des_rendements_30_minutes():
    rng = np.random.default_rng(1)
    closes = 100.0 * np.exp(np.cumsum(rng.normal(0.0, 0.001, 5000)))
    p = _minutes(closes)
    seuil = seuil_spike(p, 0, 5000 * MINUTE_MS)
    r30 = closes[30:] / closes[:-30] - 1.0
    assert seuil == pytest.approx(float(np.percentile(r30, 1.0)))
    assert seuil < 0.0


def test_le_seuil_spike_ignore_les_bougies_mortes():
    closes = np.full(2000, 100.0)
    closes[1000:] = 50.0                      # un « rendement » de -50 %...
    p = _minutes(closes)
    p.volume[900:1100] = 0.0                  # ...entierement porte par des bougies mortes
    seuil_vivant = seuil_spike(_minutes(np.full(2000, 100.0)), 0, 2000 * MINUTE_MS)
    assert seuil_spike(p, 0, 2000 * MINUTE_MS) == pytest.approx(seuil_vivant)


def test_moins_de_mille_rendements_leve():
    p = _minutes(np.full(500, 100.0))
    with pytest.raises(ValueError, match="1000"):
        seuil_spike(p, 0, 500 * MINUTE_MS)


def test_les_heures_favorables_sont_les_k_meilleures_en_rendement_forward_net():
    # 30 jours de minutes : l'heure 3 UTC monte de 0.6 %/h, les autres sont plates.
    n = 30 * 24 * 60
    closes = np.full(n, 100.0)
    for i in range(1, n):
        heure = ((i * MINUTE_MS) // HEURE_MS) % 24
        closes[i] = closes[i - 1] * (1.0 + (0.0001 if heure == 3 else 0.0))
    p = _minutes(closes)
    heures = heures_favorables({"T/USDT": p}, 0, n * MINUTE_MS, horizon_ms=HEURE_MS, k=1)
    assert heures == frozenset({3})


def test_une_heure_sous_echantillonnee_leve():
    p = _minutes(np.full(3 * 60, 100.0))      # 3 heures de donnees : 21 heures vides
    with pytest.raises(ValueError, match="heure"):
        heures_favorables({"T/USDT": p}, 0, 3 * 60 * MINUTE_MS, horizon_ms=HEURE_MS)


def test_un_seuil_non_mesurable_leve_un_TYPE_dedie_et_non_un_texte():
    """L'exclusion d'une paire se reconnaissait par correspondance de TEXTE sur le
    message (« il en faut au moins »), copie litterale d'un fichier a l'autre :
    une reformulation du message aurait casse le couplage en silence, et le
    lecteur aurait relu une non-mesurabilite comme un bug — ou l'inverse.

    Le type reste une `ValueError` : les gardes qui l'attrapent par ce type
    continuent de le faire, et le code de sortie 2 ne change pas.
    """
    court = _minutes(100.0 + np.arange(200, dtype=np.float64))
    with pytest.raises(SeuilNonMesurable) as leve:
        seuil_spike(court, 0, 200 * MINUTE_MS)
    assert issubclass(SeuilNonMesurable, ValueError)
    assert "1000" in str(leve.value)


def test_un_desalignement_de_colonnes_n_est_PAS_un_seuil_non_mesurable():
    """La frontiere que le type existe pour tenir : un bug ne devient jamais une
    exclusion. `PaireColonnes` refuse des colonnes de tailles differentes, et
    cette `ValueError`-la n'est pas une `SeuilNonMesurable`."""
    with pytest.raises(ValueError) as leve:
        PaireColonnes("T/USDT", np.zeros(5), np.zeros(5), np.zeros(5),
                      np.zeros(5), np.zeros(5), np.zeros(7))
    assert "desalignees" in str(leve.value)
    assert not isinstance(leve.value, SeuilNonMesurable)


def test_le_ruling_conditionnel_de_la_saisonnalite_survit_dans_le_code():
    """Le ruling « si saisonnalite arme une campagne, exclure d'abord les
    observations dont le delai reel depasse horizon + 5 min » ne vivait qu'a UN
    endroit du disque : un journal de travail sous un repertoire git-ignore. Un
    clone, un nettoyage ou une nouvelle session l'effacaient sans trace — alors
    qu'il est la precondition d'un tir qui consomme un cran d'alpha irreversible.

    Ce test n'est pas une formalite : c'est ce qui fait qu'une reecriture de la
    docstring doit RE-DECIDER le ruling au lieu de le perdre par inadvertance.
    """
    doc = heures_favorables.__doc__
    assert "RULING SP4" in doc
    assert "horizon + 5 min" in doc
    assert "OBLIGATOIRE avant tout" in doc
