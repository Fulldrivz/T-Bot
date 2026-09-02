#!/usr/bin/env python3
"""La porte d'acceptation : ce qu'une variante doit franchir pour valoir de l'argent reel.

Separee du lanceur parce que ce sont deux questions distinctes : le lanceur repond a « dans quel
ordre, sous quelles gardes, avec quel budget alpha », cette porte repond a « qu'exige-t-on du
resultat ». Elle n'ecrit rien, ne consigne rien, ne decide d'aucun code de sortie.

Le S7.4 exige les quatre baselines EN CONJONCTION (test intersection-union : aucune moyenne
n'est accordee, trois sur quatre ne vaut rien) plus le rendement absolu net > 0. Le S7.5 y
ajoute les deux seuils ECONOMIQUES, qui n'etaient opposes nulle part : « edge moyen net
>= 0,5 %/trade, borne basse unilaterale > 0,3 % ». Sans eux, une variante a edge positif mais
derisoire — sous le plancher de cout de 0,27 % l'aller-retour du S1.3 — passait la porte des que
ses excedents journaliers franchissaient zero.

Chaque condition qui echoue est NOMMEE. Un booleen agrege muet laisserait l'operateur deviner
laquelle a manque, et c'est exactement ce qu'un rapport doit interdire.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.excedents_campagne import BASELINES  # noqa: E402
from tbot.validation import bootstrap  # noqa: E402

N_TIRAGES = 20_000

EDGE_ECONOMIQUE_PCT = 0.5
"""Edge moyen net exige par trade (S7.5) : la porte ECONOMIQUE, a laquelle la declaration ex
ante compare l'effet minimal DETECTABLE — et que `porte_complete` OPPOSE au resultat."""

EDGE_BORNE_BASSE_PCT = 0.3
"""Second seuil du S7.5 : « edge moyen net >= 0,5 %/trade, borne basse unilaterale > 0,3 % ».

Les deux sont exiges ensemble. La moyenne seule laisserait passer un edge dont l'intervalle
franchit largement zero ; la borne seule laisserait passer un edge derisoire mais tres bien
estime, alors que le plancher de cout S1.3 est deja a 0,27 % l'aller-retour."""


def _porte_economique(
    edges_par_jour: dict[int, list[float]], alpha: float, longueur_bloc: int,
    n_tirages: int, graine: int,
) -> tuple[dict[str, bool], float, float]:
    """Les deux seuils chiffres du S7.5, opposes au resultat.

    « edge moyen net >= 0,5 %/trade, borne basse unilaterale > 0,3 % ». Aucune des deux n'etait
    opposee nulle part : `EDGE_ECONOMIQUE_PCT` ne servait qu'a la declaration ex ante, et la
    porte ne testait que quatre bornes basses d'excedent JOURNALIER contre zero. Une variante a
    edge positif mais derisoire — bien en dessous du plancher de cout de 0,27 % l'aller-retour —
    passait donc la porte des que ses excedents franchissaient zero.

    Zero trade n'est pas un edge nul : les deux conditions echouent, nommees, sans bootstrap.

    Couverture de `borne_basse_par_trade` mesuree par simulation (re-relecture de la vague
    finale, estimand par Monte-Carlo long, 1000 repetitions, n = 420 j) : 0,915-0,975 a
    alpha = 0,05 selon le regime, 0,963-0,986 au point de fonctionnement reel alpha = 0,0125.
    La ponderation par trade n'ajoute aucune sous-couverture propre ; le deficit residuel a
    phi = 0,5 est le plafond de saturation deja mesure et assume par le test bloquant T12.
    """
    total = sum(len(v) for v in edges_par_jour.values())
    if total == 0:
        return {"edge_moyen_net_par_trade": False, "borne_basse_edge_par_trade": False}, 0.0, 0.0
    moyen = sum(sum(v) for v in edges_par_jour.values()) / total
    borne = bootstrap.borne_basse_par_trade(
        edges_par_jour, longueur_bloc, alpha, n_tirages, graine
    )
    return (
        {"edge_moyen_net_par_trade": moyen >= EDGE_ECONOMIQUE_PCT,
         "borne_basse_edge_par_trade": borne > EDGE_BORNE_BASSE_PCT},
        moyen, borne,
    )


def porte_complete(
    excedents: dict[str, dict[int, float]], rendement_net: float, alpha: float,
    longueur_bloc: int, edges_par_jour: dict[int, list[float]] | None = None,
    n_tirages: int = N_TIRAGES, graine: int = 0,
) -> dict:
    """Les quatre baselines en conjonction, le rendement absolu net, et les seuils du S7.5.

    Chaque condition qui echoue est NOMMEE : un booleen agrege muet laisserait l'operateur deviner
    laquelle a manque. Le seuil economique BTC est un point-estime AFFICHE, declare non teste : il
    ne ferme aucune porte.
    """
    manquantes = [b for b in BASELINES if b not in excedents]
    if manquantes:
        raise ValueError(
            f"baseline(s) absente(s) : {manquantes} — la conjonction n'accorde aucune "
            "moyenne, et une baseline manquante l'affaiblirait en silence"
        )
    conditions = {}
    for baseline in BASELINES:
        bootstrap.exiger_puissance(excedents[baseline])
        conditions[f"excedent_{baseline}"] = bootstrap.borne_basse(
            excedents[baseline], longueur_bloc, alpha, n_tirages, graine) > 0.0
    conditions["rendement_absolu_net"] = rendement_net > 0.0
    economiques, edge_moyen, edge_borne = _porte_economique(
        edges_par_jour or {}, alpha, longueur_bloc, n_tirages, graine
    )
    conditions |= economiques
    return {
        "conditions": conditions,
        "echecs": sorted(nom for nom, ok in conditions.items() if not ok),
        "passe": all(conditions.values()),
        "seuil_economique_btc": sum(excedents["buy_and_hold_btc"].values()),
        "seuil_economique_btc_teste": False,
        "edge_moyen_net_par_trade": edge_moyen,
        "borne_basse_edge_par_trade": edge_borne,
    }



def _portes(excedents, rendements, edges, alpha, bloc, n_tirages, graine):
    """La porte de chaque variante. `PuissanceInsuffisante` MARQUE, ne conclut pas."""
    portes, sous_puissantes = {}, []
    for nom, exc in excedents.items():
        try:
            portes[nom] = porte_complete(exc, rendements[nom], alpha, bloc, edges[nom],
                                         n_tirages, graine)
        except bootstrap.PuissanceInsuffisante as manque:
            # Pas un refus ordinaire : les donnees ne portent pas d'intervalle.
            sous_puissantes.append(nom)
            portes[nom] = {
                "conditions": {}, "echecs": ["puissance_insuffisante"], "passe": False,
                "motif": str(manque), "seuil_economique_btc_teste": False,
                "seuil_economique_btc": sum(exc["buy_and_hold_btc"].values()),
            }
    return portes, sous_puissantes
