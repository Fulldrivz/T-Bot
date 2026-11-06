from datetime import UTC, date, datetime, time, timedelta

import pytest

from tbot.labo_fxcm.calendrier import (
    CalendrierSession,
    fenetre_utc,
    jour_admissible,
    jours_admissibles,
)

EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def ms(annee, mois, jour, heure, minute):
    instant = datetime(annee, mois, jour, heure, minute, tzinfo=UTC)
    return (instant - EPOCH) // timedelta(milliseconds=1)


def cash(**changements):
    valeurs = {
        "fuseau": "Europe/Paris",
        "ouverture": time(9, 0),
        "fermeture": time(17, 30),
        "jours_fermes_hebdo": frozenset({5, 6}),
        "dates_fermees": frozenset({date(2026, 5, 1)}),
        "validite_debut": date(2026, 1, 1),
        "validite_fin": date(2026, 12, 31),
    }
    return CalendrierSession(**(valeurs | changements))


def continu():
    return cash(ouverture=time(0, 0), fermeture=time(23, 59), jours_fermes_hebdo=frozenset())


def test_fenetre_0915_1015_paris_en_hiver_et_en_ete():
    assert fenetre_utc(cash(), date(2026, 1, 15), time(9, 15), time(10, 15)) == (
        ms(2026, 1, 15, 8, 15),
        ms(2026, 1, 15, 9, 15),
    )
    assert fenetre_utc(cash(), date(2026, 7, 15), time(9, 15), time(10, 15)) == (
        ms(2026, 7, 15, 7, 15),
        ms(2026, 7, 15, 8, 15),
    )


def test_fenetre_les_dimanches_de_transition_dst():
    assert fenetre_utc(continu(), date(2026, 3, 29), time(9, 15), time(10, 15)) == (
        ms(2026, 3, 29, 7, 15),
        ms(2026, 3, 29, 8, 15),
    )
    assert fenetre_utc(continu(), date(2026, 10, 25), time(9, 15), time(10, 15)) == (
        ms(2026, 10, 25, 8, 15),
        ms(2026, 10, 25, 9, 15),
    )


def test_lendemains_de_transition_en_calendrier_cash():
    fenetre = time(9, 15), time(10, 15)
    assert fenetre_utc(cash(), date(2026, 3, 30), *fenetre)[0] == ms(2026, 3, 30, 7, 15)
    assert fenetre_utc(cash(), date(2026, 10, 26), *fenetre)[0] == ms(2026, 10, 26, 8, 15)


def test_heure_locale_inexistante_refusee():
    with pytest.raises(ValueError, match="inexistante"):
        fenetre_utc(continu(), date(2026, 3, 29), time(2, 30), time(3, 30))


def test_heure_locale_ambigue_refusee():
    with pytest.raises(ValueError, match="ambigu"):
        fenetre_utc(continu(), date(2026, 10, 25), time(2, 30), time(3, 30))


def test_resultat_en_millisecondes_entieres():
    debut, fin = fenetre_utc(cash(), date(2026, 2, 2), time(9, 15), time(10, 15))
    assert type(debut) is int and type(fin) is int
    assert fin - debut == 3_600_000


def test_ferie_declare_non_admissible():
    assert not jour_admissible(cash(), date(2026, 5, 1))
    with pytest.raises(ValueError, match="admissible"):
        fenetre_utc(cash(), date(2026, 5, 1), time(9, 15), time(10, 15))


def test_week_end_non_admissible():
    assert not jour_admissible(cash(), date(2026, 3, 28))
    assert not jour_admissible(cash(), date(2026, 3, 29))
    assert jour_admissible(cash(), date(2026, 3, 30))


@pytest.mark.parametrize("jour", [date(2025, 12, 31), date(2027, 1, 4)])
def test_date_hors_validite_leve_plutot_que_supposer_ouvert(jour):
    with pytest.raises(ValueError, match="validite"):
        jour_admissible(cash(), jour)
    with pytest.raises(ValueError, match="validite"):
        fenetre_utc(cash(), jour, time(9, 15), time(10, 15))


@pytest.mark.parametrize("debut,fin", [(time(8, 30), time(9, 30)), (time(17, 0), time(18, 0))])
def test_fenetre_hors_session_refusee(debut, fin):
    with pytest.raises(ValueError, match="session"):
        fenetre_utc(cash(), date(2026, 2, 2), debut, fin)


@pytest.mark.parametrize("debut,fin", [(time(10, 15), time(9, 15)), (time(9, 15), time(9, 15))])
def test_fenetre_fin_avant_ou_egale_au_debut_refusee(debut, fin):
    with pytest.raises(ValueError, match="fin"):
        fenetre_utc(cash(), date(2026, 2, 2), debut, fin)


def test_heure_avec_fuseau_refusee():
    with pytest.raises(ValueError, match="fuseau"):
        fenetre_utc(cash(), date(2026, 2, 2), time(9, 15, tzinfo=UTC), time(10, 15))


def test_jours_admissibles_ordonnes_sans_fermes():
    assert jours_admissibles(cash(), date(2026, 4, 27), date(2026, 5, 4)) == [
        date(2026, 4, 27),
        date(2026, 4, 28),
        date(2026, 4, 29),
        date(2026, 4, 30),
        date(2026, 5, 4),
    ]


def test_jours_admissibles_bornes_inversees_ou_hors_validite_refusees():
    with pytest.raises(ValueError, match="fin"):
        jours_admissibles(cash(), date(2026, 5, 4), date(2026, 4, 27))
    with pytest.raises(ValueError, match="validite"):
        jours_admissibles(cash(), date(2026, 12, 28), date(2027, 1, 4))


@pytest.mark.parametrize(
    "changements,motif",
    [
        ({"fuseau": "Europe/Nulle-Part"}, "fuseau"),
        ({"ouverture": time(17, 30)}, "ouverture"),
        ({"validite_debut": date(2027, 1, 1)}, "validite"),
        ({"dates_fermees": frozenset({date(2027, 5, 1)})}, "validite"),
        ({"jours_fermes_hebdo": frozenset({7})}, "hebdo"),
    ],
)
def test_calendrier_incoherent_refuse(changements, motif):
    with pytest.raises(ValueError, match=motif):
        cash(**changements)


def test_calendrier_immuable():
    cal = cash()
    with pytest.raises(AttributeError):
        cal.fuseau = "UTC"


def demi_seances(**changements):
    noel = frozenset({(date(2026, 12, 24), time(14, 5))})
    return cash(fermetures_anticipees=noel, **changements)


def test_demi_seance_declaree_ferme_plus_tot():
    cal, veille = demi_seances(), date(2026, 12, 24)
    assert fenetre_utc(cal, veille, time(9, 15), time(10, 15))[0] == ms(2026, 12, 24, 8, 15)
    assert fenetre_utc(cal, veille, time(13, 0), time(14, 5))[1] == ms(2026, 12, 24, 13, 5)
    with pytest.raises(ValueError, match="session"):
        fenetre_utc(cal, veille, time(13, 30), time(14, 30))
    avant_veille = date(2026, 12, 23)
    assert fenetre_utc(cal, avant_veille, time(13, 30), time(14, 30))[1] == ms(2026, 12, 23, 13, 30)


def test_sans_declaration_une_demi_seance_est_supposee_complete_donc_a_declarer():
    fin = fenetre_utc(cash(), date(2026, 12, 24), time(13, 30), time(14, 30))[1]
    assert fin == ms(2026, 12, 24, 13, 30)


@pytest.mark.parametrize(
    "fermetures,motif",
    [
        ({(date(2027, 12, 24), time(14, 5))}, "validite"),
        ({(date(2026, 12, 24), time(17, 30))}, "anticipee"),
        ({(date(2026, 12, 24), time(9, 0))}, "anticipee"),
        ({(date(2026, 5, 1), time(14, 5))}, "fermee"),
        ({(date(2026, 12, 24), time(14, 5)), (date(2026, 12, 24), time(13, 0))}, "anticipee"),
    ],
)
def test_demi_seance_incoherente_refusee(fermetures, motif):
    with pytest.raises(ValueError, match=motif):
        cash(fermetures_anticipees=frozenset(fermetures))
