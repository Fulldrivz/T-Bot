"""Le journal de campagne : son plafond d'octets, et la censure qu'il declare.

La doctrine est gardee — une ligne par candidat evalue, sans quoi la
selectivite du filtre serait immesurable — mais elle a un cout disque qu'il
faut opposer avant de le subir. MESURE : 222 octets par ligne (264 sur un fold
reel, index compris), soit ~4,0 Go pour la campagne complete au regime sature
et jusqu'a ~33 Go en borne selective (1 ligne par paire et par pas : 43 200 pas
x 72 paires x 48 couples), sur un disque qui offre 47 Go libres.

La reponse n'est ni la troncature ni l'echantillonnage — un journal ampute
ment sur la contrefactuelle exactement la ou elle sert — mais un plafond
fail-closed : au-dela, on refuse d'ecrire et on le dit.

Deuxieme piece : quand `k_max` sature, la campagne n'interroge plus les paires
restantes, et leur absence du journal serait indiscernable d'une strategie qui
les aurait vues et refusees. Une ligne par barre declare donc combien de
paires n'ont PAS ete interrogees. La regle d'allocation qui decide lesquelles
(aujourd'hui l'ordre alphabetique) est un choix de strategie, parque pour SP4.
"""

from pathlib import Path

from tbot.engine.journal import ACTION_REJET, Journal

PLAFOND_JOURNAL_OCTETS_DEFAUT = 10_000_000_000
"""10 Go : sous les 47 Go libres mesures, et au-dessus des ~4,0 Go du regime
sature. Ce n'est pas une estimation du besoin, c'est la borne qu'on accepte."""

PAIRE_PORTEFEUILLE = "(portefeuille)"
"""Valeur de la colonne `pair` d'une ligne qui ne concerne AUCUNE paire.

Marqueur explicite, et non le nom d'une paire arbitraire : une ligne de censure
porte sur l'etat du portefeuille, et lui attribuer une paire la rendrait
indiscernable d'une decision reelle sur cette paire.
"""

MOTIF_CENSURE = "censure_kmax"


class JournalSature(Exception):
    """Le journal a depasse son plafond d'octets. La campagne s'arrete."""


def verifier_plafond(chemin: Path, plafond_octets: int) -> None:
    """Oppose le plafond apres un flush. Ne tronque jamais, ne sondage jamais."""
    taille = Path(chemin).stat().st_size
    if taille > plafond_octets:
        raise JournalSature(
            f"journal a {taille} octets, au-dela du plafond de {plafond_octets} "
            f"({taille / plafond_octets:.2f}x) — ni troncature ni echantillonnage : "
            "un journal ampute ment sur la contrefactuelle la ou elle sert"
        )


def censurer_kmax(
    journal: Journal, decision_id: str, ts_ms: int, non_interrogees: int, disponibles: int
) -> None:
    """Declare, pour cette barre, la fraction de contrefactuelle non observee."""
    journal.enregistrer(
        decision_id, PAIRE_PORTEFEUILLE, ts_ms, ACTION_REJET,
        f"{MOTIF_CENSURE} : {non_interrogees} paires non interrogees, capacite epuisee",
        {"non_interrogees": non_interrogees, "disponibles": disponibles},
    )
