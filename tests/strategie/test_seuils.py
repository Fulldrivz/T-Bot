import numpy as np
import pytest

from tbot.data.colonnes import PaireColonnes
from tbot.strategie.indice import IndiceDeMarche
from tbot.strategie.seuils import (
    FENETRE_ESTIMATION_JOURS,
    FENETRE_REFERENCE_JOURS,
    SeuilNonMesurable,
    heures_favorables,
    seuil_profondeur,
    seuil_proximite,
    seuil_spike,
)
from tbot.validation.folds import JOUR_MS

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


def _indice_de(n_jours: int) -> IndiceDeMarche:
    """Un indice journalier synthetique, non monotone et sans tirage : deux
    cycles plus une pente haussiere, de quoi que min et max de chaque fenetre de
    reference tombent a des jours differents ET que les percentiles mesures
    soient STRICTEMENT positifs — sur une serie qui touche son plus-bas un jour
    sur deux, un p10 nul rendrait `creux_partiel` indiscernable du record et le
    test ne dirait plus rien."""
    jours = np.arange(n_jours, dtype=np.float64)
    valeurs = (1.0 + 0.0035 * jours + 0.04 * np.sin(jours / 6.0)
               + 0.03 * np.cos(jours / 19.0))
    jours_fin = (np.arange(n_jours, dtype=np.int64) + 1) * JOUR_MS
    return IndiceDeMarche(0, jours_fin, valeurs)


def _observations_attendues(
    indice: IndiceDeMarche, fin_ms: int, debut_ms: int = 0, bornee: bool = True,
) -> tuple[list, list]:
    """Les memes observations, recalculees a la main sur `indice.valeurs`.

    Un jour clos avant `fin_ms` est une observation SI ET SEULEMENT SI les jours
    de la fenetre de reference sont tous clos avec lui ET s'il tombe dans la
    fenetre d'ESTIMATION. `bornee=False` retire cette derniere borne : c'est le
    contre-modele, ce que le seuil vaudrait s'il se mesurait sur tout le train.
    """
    v = indice.valeurs
    debut = max(debut_ms, fin_ms - FENETRE_ESTIMATION_JOURS * JOUR_MS) if bornee else debut_ms
    proximites, drawdowns = [], []
    for n in range(FENETRE_REFERENCE_JOURS, len(v) + 1):
        if n * JOUR_MS >= fin_ms:
            break
        if n * JOUR_MS < debut:
            continue
        fenetre = v[n - FENETRE_REFERENCE_JOURS:n]
        proximites.append(fenetre[-1] / fenetre.min() - 1.0)
        drawdowns.append(1.0 - fenetre[-1] / fenetre.max())
    return proximites, drawdowns


def test_les_seuils_d_indice_sont_les_percentiles_exacts():
    """p10 des proximites au plus-bas de la fenetre de reference, p75 des
    drawdowns depuis son plus-haut — mesures sur les jours CLOS de
    [debut_ms ; fin_ms)."""
    indice = _indice_de(100)
    fin = 100 * JOUR_MS
    proximites, drawdowns = _observations_attendues(indice, fin)
    assert len(proximites) == 60, "la fenetre d'estimation borne l'echantillon a 60 jours"
    assert seuil_proximite(indice, 0, fin) == pytest.approx(
        float(np.percentile(proximites, 10.0)))
    assert seuil_profondeur(indice, 0, fin) == pytest.approx(
        float(np.percentile(drawdowns, 75.0)))
    # Le percentile n'est pas un extremum : il tombe DANS la distribution.
    assert min(proximites) <= seuil_proximite(indice, 0, fin) <= max(proximites)
    assert min(drawdowns) <= seuil_profondeur(indice, 0, fin) <= max(drawdowns)


def test_le_percentile_demande_est_bien_celui_qui_est_rendu():
    """p10 et p75 sont des DEFAUTS, pas des constantes cachees : demander un
    autre percentile doit deplacer le seuil, sinon l'argument serait decoratif."""
    indice = _indice_de(100)
    proximites, drawdowns = _observations_attendues(indice, 100 * JOUR_MS)
    assert seuil_proximite(indice, 0, 100 * JOUR_MS, percentile=50.0) == pytest.approx(
        float(np.percentile(proximites, 50.0)))
    assert seuil_profondeur(indice, 0, 100 * JOUR_MS, percentile=25.0) == pytest.approx(
        float(np.percentile(drawdowns, 25.0)))
    assert seuil_proximite(indice, 0, 100 * JOUR_MS, percentile=50.0) \
        != seuil_proximite(indice, 0, 100 * JOUR_MS)


def test_les_seuils_d_indice_ne_lisent_que_les_jours_clos_de_leur_fenetre():
    """La fenetre de mesure est bornee des DEUX cotes : les jours du jeu qui
    suivent `fin_ms` ne doivent pas entrer dans la distribution du train, sinon
    le seuil serait ajuste sur les donnees qu'il servira a juger."""
    court = _indice_de(95)
    long = _indice_de(200)
    assert seuil_proximite(court, 0, 95 * JOUR_MS) == seuil_proximite(long, 0, 95 * JOUR_MS)
    assert seuil_profondeur(court, 0, 95 * JOUR_MS) == seuil_profondeur(long, 0, 95 * JOUR_MS)


def test_moins_de_30_jours_mesurables_leve():
    """La fenetre de reference mange le debut de la fenetre de mesure : un train
    de 45 jours n'offre que 25 observations. Un seuil par defaut serait un
    mensonge — et le type dit que la fenetre est pauvre, pas que le code est
    casse."""
    indice = _indice_de(45)
    for seuil in (seuil_proximite, seuil_profondeur):
        with pytest.raises(SeuilNonMesurable) as leve:
            seuil(indice, 0, 45 * JOUR_MS)
        assert "25" in str(leve.value) and "30" in str(leve.value)
    assert seuil_proximite(indice, 0, 45 * JOUR_MS, minimum_jours=25) == pytest.approx(
        float(np.percentile(_observations_attendues(indice, 45 * JOUR_MS)[0], 10.0)))


def test_un_train_plus_court_que_la_fenetre_de_reference_leve_sans_percentile_vide():
    """Zero observation : le calcul ne doit pas atteindre `np.percentile`, qui
    rendrait un `nan` sur un tableau vide — un seuil `nan` ne compare jamais
    vrai et le signal deviendrait silencieusement muet."""
    indice = _indice_de(15)
    with pytest.raises(SeuilNonMesurable, match="0 jour"):
        seuil_proximite(indice, 0, 15 * JOUR_MS)


def _indice_a_deux_regimes() -> IndiceDeMarche:
    """90 jours : 30 de chute reguliere, puis 60 de calme haussier.

    Les deux regimes ont des distributions radicalement differentes — en chute
    l'indice est chaque jour a son plus-bas (proximite nulle, drawdown profond),
    au calme il oscille au-dessus. Un seuil qui melangerait les deux ne serait le
    seuil d'aucun des deux."""
    chute = np.linspace(2.0, 1.0, 30)
    calme_j = np.arange(60, dtype=np.float64)
    calme = (1.0 + 0.0035 * calme_j + 0.04 * np.sin(calme_j / 6.0)
             + 0.03 * np.cos(calme_j / 19.0))
    valeurs = np.concatenate([chute, calme])
    jours_fin = (np.arange(90, dtype=np.int64) + 1) * JOUR_MS
    return IndiceDeMarche(0, jours_fin, valeurs)


def test_le_seuil_se_mesure_sur_les_60_DERNIERS_jours_du_train_recu():
    """LE SEUIL DEPLOYE DOIT ETRE LE SEUIL MESURE — ruling « mesurable =
    deployable » (SP4-W4, le R du record ramene de 90 a 60 des deux cotes).

    Sans cette borne, la fenetre d'estimation serait celle du train RECU : 60
    jours pour le pseudo-fold de la passe, 90 pour une campagne. Le signal arme
    en campagne porterait un seuil que la passe n'a jamais mesure, et la
    selection ne vaudrait plus rien. Sur un train de 90 jours dont les 30
    premiers sont d'un autre regime, le seuil doit donc valoir EXACTEMENT celui
    des 60 derniers jours seuls, et differer de celui du train entier.
    """
    indice = _indice_a_deux_regimes()
    train_90, train_60 = (0, 90 * JOUR_MS), (30 * JOUR_MS, 90 * JOUR_MS)
    for seuil in (seuil_proximite, seuil_profondeur):
        assert seuil(indice, *train_90) == seuil(indice, *train_60)

    # Et le contre-modele : ce que le seuil vaudrait sur TOUT le train recu.
    entier = _observations_attendues(indice, 90 * JOUR_MS, bornee=False)
    borne = _observations_attendues(indice, 90 * JOUR_MS)
    assert len(entier[0]) == 70 and len(borne[0]) == 60, "les deux echantillons different"
    assert seuil_proximite(indice, *train_90) != pytest.approx(
        float(np.percentile(entier[0], 10.0)))
    assert seuil_profondeur(indice, *train_90) != pytest.approx(
        float(np.percentile(entier[1], 75.0)))
    assert seuil_proximite(indice, *train_90) == pytest.approx(
        float(np.percentile(borne[0], 10.0)))
    assert seuil_profondeur(indice, *train_90) == pytest.approx(
        float(np.percentile(borne[1], 75.0)))


def test_un_train_plus_court_que_la_fenetre_d_estimation_est_pris_ENTIER():
    """La borne retire, elle ne complete jamais : le pseudo-fold de la passe fait
    exactement 60 jours, et son seuil doit se mesurer sur tout ce qu'il a."""
    indice = _indice_de(60)
    attendues = _observations_attendues(indice, 60 * JOUR_MS)
    assert len(attendues[0]) == 40, "60 j de train moins 20 j de fenetre de reference"
    assert seuil_proximite(indice, 0, 60 * JOUR_MS, minimum_jours=30) == pytest.approx(
        float(np.percentile(attendues[0], 10.0)))
