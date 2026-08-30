"""Tests du limiteur de debit. Aucun reseau : l'horloge et l'attente sont reelles
mais les fenetres sont raccourcies, et la propriete verifiee est celle du budget."""

import threading
import time

import pytest

from tbot.data.debit import (
    BUDGET_ASSUME_PAR_MINUTE,
    BUDGET_TOTAL_BINANCE,
    FRACTION_ASSUMEE,
    POIDS_EXCHANGE_INFO,
    POIDS_KLINES,
    SEUIL_FREINAGE_POIDS,
    LimiteurDePoids,
)


def test_la_fraction_assumee_du_budget_est_celle_decidee():
    """Decision (A) : 25 % de 6000 = 1500 poids/min, soit 750 requetes klines/min."""
    assert BUDGET_TOTAL_BINANCE == 6000
    assert FRACTION_ASSUMEE == 0.25
    assert BUDGET_ASSUME_PAR_MINUTE == 1500
    assert BUDGET_ASSUME_PAR_MINUTE // POIDS_KLINES == 750


def test_le_limiteur_ne_bloque_pas_quand_le_budget_est_disponible():
    limiteur = LimiteurDePoids()
    debut = time.monotonic()
    for _ in range(200):
        assert limiteur.reserver(POIDS_KLINES) == 0.0
    assert time.monotonic() - debut < 0.1


def test_le_limiteur_bloque_quand_la_fenetre_est_epuisee():
    fenetre = 0.2
    limiteur = LimiteurDePoids(budget_par_minute=10, fenetre_s=fenetre)
    for _ in range(10):
        limiteur.reserver(1)
    debut = time.monotonic()
    attendu = limiteur.reserver(1)
    ecoule = time.monotonic() - debut
    assert attendu > 0.0, "le 11e poids est passe sans attendre : budget non borne"
    assert ecoule >= fenetre * 0.8, f"attente {ecoule:.3f} s pour une fenetre de {fenetre} s"


def test_le_debit_agrege_reste_borne_sous_charge_multithread():
    """La propriete verifiee n'est pas une moyenne : AUCUNE fenetre glissante
    ne doit contenir plus que le budget, quel que soit l'entrelacement."""
    fenetre, budget, threads, par_thread = 0.25, 20, 5, 8
    limiteur = LimiteurDePoids(budget_par_minute=budget, fenetre_s=fenetre)
    instants: list[float] = []
    verrou = threading.Lock()

    def travail():
        for _ in range(par_thread):
            limiteur.reserver(1)
            with verrou:
                instants.append(time.monotonic())

    fils = [threading.Thread(target=travail) for _ in range(threads)]
    debut = time.monotonic()
    for f in fils:
        f.start()
    for f in fils:
        f.join()
    ecoule = time.monotonic() - debut

    assert len(instants) == threads * par_thread
    instants.sort()
    for i, depart in enumerate(instants):
        dans_fenetre = sum(1 for t in instants[i:] if t - depart < fenetre)
        assert dans_fenetre <= budget, (
            f"{dans_fenetre} reservations dans une fenetre de {fenetre} s "
            f"pour un budget de {budget}"
        )
    minimum = (threads * par_thread / budget - 1) * fenetre
    assert ecoule >= minimum, f"{ecoule:.3f} s pour 40 poids a 20/fenetre, attendu >= {minimum}"


def test_un_poids_superieur_au_budget_est_refuse_au_lieu_de_bloquer_a_jamais():
    limiteur = LimiteurDePoids(budget_par_minute=10, fenetre_s=0.1)
    with pytest.raises(ValueError, match="budget"):
        limiteur.reserver(11)


def test_un_poids_nul_ou_negatif_est_refuse():
    limiteur = LimiteurDePoids()
    for mauvais in (0, -1):
        with pytest.raises(ValueError, match="poids"):
            limiteur.reserver(mauvais)


def test_le_poids_annonce_par_binance_freine_le_limiteur():
    """Au-dela de SEUIL_FREINAGE_POIDS, les autres consommateurs de l'IP mangent
    plus que la part qu'on leur supposait : on divise notre budget par deux."""
    limiteur = LimiteurDePoids()
    assert limiteur.budget_effectif() == BUDGET_ASSUME_PAR_MINUTE
    limiteur.signaler_poids_binance(SEUIL_FREINAGE_POIDS - 1)
    assert limiteur.budget_effectif() == BUDGET_ASSUME_PAR_MINUTE
    limiteur.signaler_poids_binance(SEUIL_FREINAGE_POIDS)
    assert limiteur.budget_effectif() == BUDGET_ASSUME_PAR_MINUTE // 2
    limiteur.signaler_poids_binance(10)
    assert limiteur.budget_effectif() == BUDGET_ASSUME_PAR_MINUTE


def test_une_absence_de_mesure_ne_freine_ni_ne_relache():
    """None = pas de signal. Jamais interprete comme un zero rassurant."""
    limiteur = LimiteurDePoids()
    limiteur.signaler_poids_binance(SEUIL_FREINAGE_POIDS)
    limiteur.signaler_poids_binance(None)
    assert limiteur.budget_effectif() == BUDGET_ASSUME_PAR_MINUTE // 2


def test_le_freinage_bloque_effectivement_plus_tot():
    fenetre = 0.2
    limiteur = LimiteurDePoids(budget_par_minute=10, fenetre_s=fenetre, seuil_freinage=1)
    limiteur.signaler_poids_binance(1)
    for _ in range(5):
        limiteur.reserver(1)
    debut = time.monotonic()
    limiteur.reserver(1)
    assert time.monotonic() - debut >= fenetre * 0.8, "le budget freine n'a pas mordu"


def test_la_marge_voulue_est_une_propriete_du_code_pas_de_la_latence():
    """1500 poids/min / 2 poids par requete = 750 req/min = 12,5 req/s, contre
    ~5 req/s attendues a 5 threads x ~1 req/s. Le facteur 2,5 est assume."""
    requetes_par_seconde = (BUDGET_ASSUME_PAR_MINUTE / POIDS_KLINES) / 60
    assert requetes_par_seconde == pytest.approx(12.5)
    assert requetes_par_seconde > 5.0
    assert POIDS_EXCHANGE_INFO > POIDS_KLINES, "exchangeInfo coute plus cher qu'une kline"
