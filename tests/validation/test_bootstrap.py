import numpy as np
import pytest

from tbot.validation.bootstrap import (
    PLANCHER_TAILLE_EFFECTIVE,
    PuissanceInsuffisante,
    _serie_ar1,
    borne_basse,
    couverture_empirique,
    exiger_puissance,
    intervalle,
    longueur_bloc_adaptee,
    longueur_bloc_selon_rho,
    taille_effective,
)


def test_l_intervalle_encadre_la_moyenne():
    d = {j: 1.0 for j in range(100)}
    bas, haut = intervalle(d, longueur_bloc=1, n_tirages=2000)
    assert bas == pytest.approx(1.0)
    assert haut == pytest.approx(1.0)


def test_une_serie_bruitee_donne_un_intervalle_non_degenere():
    rng = np.random.default_rng(1)
    d = {j: float(v) for j, v in enumerate(rng.normal(0.5, 1.0, 400))}
    bas, haut = intervalle(d, longueur_bloc=1, n_tirages=4000)
    assert bas < 0.5 < haut
    assert haut - bas > 0.05


def test_la_borne_basse_est_le_quantile_unilateral():
    rng = np.random.default_rng(2)
    d = {j: float(v) for j, v in enumerate(rng.normal(1.0, 1.0, 300))}
    bas_bi, _ = intervalle(d, longueur_bloc=1, alpha=0.10, n_tirages=4000, graine=7)
    assert borne_basse(
        d, longueur_bloc=1, alpha=0.05, n_tirages=4000, graine=7
    ) == pytest.approx(bas_bi, abs=1e-9)


def test_le_tirage_est_reproductible():
    rng = np.random.default_rng(3)
    d = {j: float(v) for j, v in enumerate(rng.normal(0.0, 1.0, 200))}
    assert intervalle(d, longueur_bloc=1, graine=42, n_tirages=2000) == intervalle(
        d, longueur_bloc=1, graine=42, n_tirages=2000
    )


def test_une_serie_vide_est_refusee():
    with pytest.raises(ValueError, match="vide"):
        intervalle({}, longueur_bloc=1, n_tirages=100)


def test_la_couverture_est_correcte_sur_donnees_synthetiques():
    """Le test bloquant de la spec S7.3 : 95 % +/- 2 points.

    Sans lui, rien ne garantit que l'intervalle qui autorise l'argent reel
    couvre ce qu'il pretend couvrir.
    """
    taux = couverture_empirique(
        moyenne_vraie=0.5, ecart_type=1.0, n_jours=250,
        n_repetitions=400, n_tirages=1500, graine=11, longueur_bloc=1,
    )
    assert 0.93 <= taux <= 0.97, f"couverture {taux:.3f} hors de 95 % +/- 2 points"


def test_la_couverture_tient_sous_autocorrelation_avec_un_bloc_adapte():
    """Le bloc mobile restaure une couverture utilisable, sans atteindre 95 %.

    Mesure : 0,3400 a longueur_bloc=1, 0,7850 a longueur_bloc=20, pic ~0,80 vers
    25-30, jamais >= 0,85 sur [15, 100]. Le plafond est dans les donnees, pas dans
    l'algorithme : a phi=0,90 le facteur d'inflation de variance vaut 19, donc
    250 jours ne portent que ~13 observations effectives. Le garde-fou de taille
    effective (voir `taille_effective`) est ce qui rend ce cas explicite plutot
    que silencieux.

    `adapter_au_rho=False` sur le bras temoin : la regle adaptative rendrait ici
    un bloc long d'office, et le defaut d'origine ne serait plus reproductible.
    """
    sans_bloc = couverture_empirique(
        moyenne_vraie=0.5, ecart_type=1.0, n_jours=250, n_repetitions=200,
        n_tirages=1000, graine=11, phi=0.9, longueur_bloc=1, adapter_au_rho=False,
    )
    avec_bloc = couverture_empirique(
        moyenne_vraie=0.5, ecart_type=1.0, n_jours=250, n_repetitions=200,
        n_tirages=1000, graine=11, phi=0.9, longueur_bloc=20, adapter_au_rho=False,
    )
    assert sans_bloc < 0.60, f"le defaut ne se reproduit pas : {sans_bloc:.3f}"
    assert avec_bloc >= 0.75, f"le bloc mobile ne restaure rien : {avec_bloc:.3f}"


def test_la_taille_effective_chute_quand_l_autocorrelation_monte():
    rng = np.random.default_rng(3)
    iid = {j: float(v) for j, v in enumerate(rng.normal(0.0, 1.0, 250))}
    serie = [0.0]
    for _ in range(249):
        serie.append(0.9 * serie[-1] + float(rng.normal(0.0, 1.0)))
    correle = {j: v for j, v in enumerate(serie)}
    assert taille_effective(iid) > 200
    assert taille_effective(correle) < 60


def test_une_serie_trop_dependante_est_refusee():
    """Fail-closed : mieux vaut refuser que d'afficher une borne que les donnees
    ne portent pas."""
    rng = np.random.default_rng(4)
    serie = [0.0]
    for _ in range(199):
        serie.append(0.97 * serie[-1] + float(rng.normal(0.0, 1.0)))
    with pytest.raises(PuissanceInsuffisante, match="observations effectives"):
        exiger_puissance({j: v for j, v in enumerate(serie)})


def test_une_serie_independante_passe_le_plancher():
    rng = np.random.default_rng(5)
    d = {j: float(v) for j, v in enumerate(rng.normal(0.0, 1.0, 250))}
    assert exiger_puissance(d) > 200


def test_une_autocorrelation_negative_ne_gonfle_pas_la_taille():
    """On ne s'accorde jamais plus d'information que d'observations reelles."""
    d = {j: float((-1) ** j) for j in range(200)}
    assert taille_effective(d) <= 200


# --------------------------------------------------------------------------
# T12 : la couverture aux rho INTERMEDIAIRES, la ou le garde-fou n_eff ne mord pas.
# --------------------------------------------------------------------------


def test_la_couverture_tient_a_rho_intermediaire_avec_le_bloc_adapte():
    """TEST BLOQUANT a phi = 0,5, seuil FIXE PAR MESURE.

    LE DEFAUT. La regle du S7.3 — max(1 jour, horizon + embargo) — vaut 1 jour aux
    horizons 1 h et 4 h, soit DEUX des quatre horizons de la grille : le bootstrap y
    redevient un tirage jour par jour. Couverture mesuree a longueur_bloc=1, n = 420
    jours, 300 repetitions : 0,950 a phi=0 mais 0,830 a phi=0,3, 0,737 a phi=0,5 et
    0,567 a phi=0,7 — et le garde-fou `exiger_puissance` (plancher n_eff = 30) laisse
    passer les TROIS cas (n_eff 230 / 144 / 78). Un intervalle qui couvre 74 % au lieu
    de 95 % est trop etroit, donc la borne basse est trop haute et franchit zero trop
    souvent : c'est le mode de panne « IC 5,7x trop etroit » du S7.3, revenu par l'axe
    temporel.

    LA MESURE QUI FIXE LE SEUIL (configuration EXACTE de ce test — n = 250 jours,
    200 repetitions, 1000 tirages — sur DIX graines : 11, 5, 3, 7, 42, 2026, 101,
    20260901, 1234, 99) :

        phi = 0,5   regle adaptee : min 0,870  moyenne 0,911  max 0,945
                    L = 1 fige    : min 0,705  moyenne 0,746  max 0,795

    Les deux distributions ne se recouvrent pas : le pire cas adapte (0,870) reste
    au-dessus du meilleur cas fige (0,795). Le seuil bloquant est pose a 0,86, un point
    sous le minimum mesure sur dix graines — pas sur la graine la plus complaisante,
    qui rendrait 0,945.

    ECART A LA SPEC S7.3, assume. Elle exige 95 % +/- 2 points ; a phi = 0,5 ce n'est
    pas atteignable a cette taille d'echantillon, quelle que soit la longueur de bloc.
    Mesure de saturation, n = 420, cinq graines, couverture minimale : 2 x vif 0,895 ;
    3 x vif 0,890 ; 4 x vif 0,890 ; 6 x vif 0,885 ; Politis-White 0,905 ;
    Politis-White x2 0,875 — les blocs vont de 6 a 21 et la couverture ne bouge pas.
    Le plafond est dans les DONNEES : a phi = 0,5 le facteur d'inflation de variance
    vaut 3, donc 420 jours ne portent que ~140 observations effectives. La bande de la
    spec reste exigee la ou elle est atteignable, phi = 0 (test ci-dessus).
    """
    adaptee = couverture_empirique(
        moyenne_vraie=0.5, ecart_type=1.0, n_jours=250, n_repetitions=200,
        n_tirages=1000, graine=11, phi=0.5, longueur_bloc=1,
    )
    figee = couverture_empirique(
        moyenne_vraie=0.5, ecart_type=1.0, n_jours=250, n_repetitions=200,
        n_tirages=1000, graine=11, phi=0.5, longueur_bloc=1, adapter_au_rho=False,
    )
    assert adaptee >= 0.86, f"couverture {adaptee:.3f} a phi=0,5, sous le seuil mesure"
    assert figee < 0.80, f"le defaut ne se reproduit pas : {figee:.3f}"
    assert adaptee - figee >= 0.10, (
        f"l'adaptation n'apporte plus rien : {adaptee:.3f} contre {figee:.3f}")


def test_la_longueur_de_bloc_ne_descend_jamais_sous_la_regle_de_la_spec():
    """La regle du S7.3 reste un PLANCHER : elle absorbe l'horizon et l'embargo, que
    le rho de rang 1 ne voit pas. La dependance mesuree peut l'elever, jamais l'abaisser."""
    rng = np.random.default_rng(1)
    iid = {j: float(v) for j, v in enumerate(rng.normal(0.0, 1.0, 400))}
    assert longueur_bloc_selon_rho(iid) == 1
    for plancher in (1, 2, 7, 30):
        assert longueur_bloc_adaptee(iid, plancher) == plancher


def test_la_longueur_de_bloc_croit_avec_la_dependance_mesuree():
    """Elle derive du rho MESURE sur la serie, jamais d'un parametre suppose : au
    moment du calcul, le phi vrai n'est pas observable."""
    rng = np.random.default_rng(2)
    longueurs = [
        longueur_bloc_selon_rho(
            dict(enumerate(_serie_ar1(rng, 0.0, 1.0, 420, phi).tolist()))
        )
        for phi in (0.0, 0.3, 0.5, 0.7)
    ]
    assert longueurs == sorted(longueurs), f"non monotone : {longueurs}"
    assert longueurs[0] == 1 and longueurs[-1] > longueurs[0]


def test_le_bloc_ne_depasse_jamais_le_quart_de_la_serie():
    """Au-dela, ce ne sont plus des blocs mobiles mais un tirage de deux ou trois
    morceaux. Ce plafond n'est pas un garde-fou de puissance : c'est `exiger_puissance`
    qui refuse les series trop dependantes, et il reste."""
    rng = np.random.default_rng(3)
    tres_correlee = dict(enumerate(_serie_ar1(rng, 0.0, 1.0, 60, 0.95).tolist()))
    assert longueur_bloc_adaptee(tres_correlee, 1) <= 60 // 4
    with pytest.raises(PuissanceInsuffisante):
        exiger_puissance(tres_correlee)


def test_le_garde_fou_n_eff_reste_en_place_apres_l_adaptation():
    """L'adaptation ne remplace pas le refus fail-closed : un bloc plus long elargit
    l'intervalle, il ne cree pas d'observations independantes."""
    rng = np.random.default_rng(4)
    serie = dict(enumerate(_serie_ar1(rng, 0.0, 1.0, 200, 0.97).tolist()))
    assert taille_effective(serie) < PLANCHER_TAILLE_EFFECTIVE
    with pytest.raises(PuissanceInsuffisante, match="observations effectives"):
        exiger_puissance(serie)
