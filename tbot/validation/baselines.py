"""Les quatre lignes de reference, produites par le meme moteur de couts.

Le buy-and-hold de l'univers rend -69,7 a -78,4 % sur la fenetre de test : un
bot a -10 % le battrait et debloquerait de l'argent reel, alors que ne rien
faire (cash) rend 0 %. Ces quatre baselines doivent donc partager exactement
le meme modele de couts que la strategie evaluee, sans quoi la comparaison
est truquee des le depart :

- `cash` est le zero de reference, sans cout, par construction.
- `buy_and_hold` est REBALANCE (sinon il derive vers la concentration sur les
  gagnants et cesse d'etre equipondere) et paie les memes couts que la
  strategie via `round_trip_cost` : le seul endroit du systeme qui en calcule un.
  Chaque transaction reelle (entree, sortie, jambe d'un rebalancement) ne paie
  qu'UNE jambe, `round_trip_cost(N) / 2` : cette division est licite car
  `round_trip_cost(N)/2 == N*fee/1e4 + N*spread/2e4`, exactement les frais
  pleins de cette jambe plus la moitie du spread. Facturer l'aller-retour
  complet a la fois a l'entree et a la sortie surfacturerait le B&H, donc
  affaiblirait la barre que la strategie doit franchir — un biais dans le
  MAUVAIS sens, puisque c'est cette barre qui garde l'argent reel.
- `long_aleatoire` sort par les memes barrieres que la strategie et paie son
  PnL via `pnl_net` (de vrais allers-retours) : le seul endroit qui en calcule un.
- Aucune des quatre ne passe par `position_size` : elles deploient 100 % du
  capital, la comparaison avec une strategie plafonnee se normalise en
  pourcentage du notionnel des deux cotes, pas au niveau de ces courbes.
"""

from dataclasses import dataclass
from itertools import pairwise

import numpy as np

from tbot.core.costs import round_trip_cost
from tbot.core.ledger import pnl_net
from tbot.core.types import Candle
from tbot.engine.barrieres import Barrieres, evaluer
from tbot.validation.folds import JOUR_MS, Fold


@dataclass(frozen=True, slots=True)
class Courbe:
    """Une equity curve nommee, en multiple du capital de depart (1.0 = 100 %)."""

    nom: str
    equity_par_jour: dict[int, float]

    def rendements(self) -> dict[int, float]:
        """Variation relative d'un jour au suivant. Le premier jour n'en a pas."""
        jours = sorted(self.equity_par_jour)
        e = self.equity_par_jour
        return {cur: (e[cur] - e[prev]) / e[prev] for prev, cur in pairwise(jours)}


def _jours_test(fold: Fold) -> list[int]:
    """Un point par jour calendaire de la fenetre de test, borne exclue."""
    return list(range(fold.test_debut_ms, fold.test_fin_ms, JOUR_MS))


def cash(fold: Fold) -> Courbe:
    """Le zero de reference : equity constante a 1.0, aucun cout, par construction."""
    return Courbe("cash", dict.fromkeys(_jours_test(fold), 1.0))


def _rebalancer(
    qty: dict[str, float],
    prix_par_paire: dict[str, dict[int, float]],
    paires: list[str],
    jour: int,
    poids: float,
    mtm_total: float,
    fee_bps: float,
    spread_bps: float,
) -> float:
    """Ramene chaque paire au poids cible, facture le volume echange, mute `qty`.

    Extrait a part car appele depuis la boucle de `buy_and_hold` : le garder
    inline y ferait depasser la limite de 60 lignes par fonction.
    """
    cout = 0.0
    for paire in paires:
        prix = prix_par_paire[paire][jour]
        valeur_actuelle = qty[paire] * prix
        # Convention : on rebalance vers le mtm BRUT, les couts restant en
        # deduction separee (cout_cumule). Neutre en valeur au bit pres ici,
        # et le biais de second ordre va vers un benchmark plus fort.
        cible = poids * mtm_total
        volume = abs(cible - valeur_actuelle)
        if volume > 0:
            # Un rebalancement vend le surpondere et achete le sous-pondere :
            # chaque paire n'echange qu'UNE jambe, pas un aller-retour.
            cout += round_trip_cost(volume, spread_bps, fee_bps) / 2
        qty[paire] = cible / prix
    return cout


def buy_and_hold(
    prix_par_paire: dict[str, dict[int, float]],
    fold: Fold,
    fee_bps: float,
    spread_bps: float,
    rebalance_jours: int = 30,
) -> Courbe:
    """Equiponderation a l'entree, rebalancee, une jambe payee par transaction.

    Une jambe (`round_trip_cost(N) / 2`) est facturee a l'entree, une jambe a
    la sortie (liquidation implicite en fin de fenetre), et une jambe par
    volume rebalance — jamais un aller-retour complet a chaque bout, ce qui
    doublerait le cout reel d'une detention et affaiblirait a tort la barre
    que la strategie doit franchir. `round_trip_cost` reste le seul endroit
    du systeme qui calcule un cout ; la division par deux est la decomposition
    lineaire exacte d'une jambe, pas une reimplementation.
    Aucun appel a `position_size` : 100 % du capital est deploye.
    """
    paires = sorted(prix_par_paire)
    if not paires:
        raise ValueError("aucune paire disponible pour le buy-and-hold")
    jours = _jours_test(fold)
    poids = 1.0 / len(paires)
    entree = jours[0]
    qty = {p: poids / prix_par_paire[p][entree] for p in paires}
    # Une jambe par paire a l'entree (achat) : voir le docstring du module.
    cout_cumule = sum(round_trip_cost(poids, spread_bps, fee_bps) / 2 for _ in paires)

    equity: dict[int, float] = {}
    for i, jour in enumerate(jours):
        mtm = sum(qty[p] * prix_par_paire[p][jour] for p in paires)
        if i > 0 and i % rebalance_jours == 0:
            cout_cumule += _rebalancer(
                qty, prix_par_paire, paires, jour, poids, mtm, fee_bps, spread_bps
            )
        equity[jour] = mtm - cout_cumule

    dernier = jours[-1]
    # Une jambe par paire a la sortie (liquidation implicite) : idem.
    cout_sortie = sum(
        round_trip_cost(qty[p] * prix_par_paire[p][dernier], spread_bps, fee_bps) / 2
        for p in paires
    )
    equity[dernier] -= cout_sortie
    return Courbe("buy_and_hold", equity)


def buy_and_hold_btc(
    prix_btc: dict[int, float], fold: Fold, fee_bps: float, spread_bps: float
) -> Courbe:
    """Cas particulier a une seule paire : pas de rebalancement a effectuer."""
    c = buy_and_hold({"BTC/USDT": prix_btc}, fold, fee_bps, spread_bps)
    return Courbe("buy_and_hold_btc", c.equity_par_jour)


def _simuler_un_trade(
    prix_par_paire: dict[str, dict[int, Candle]],
    paires: list[str],
    jours: list[int],
    barrieres: Barrieres,
    rng: np.random.Generator,
    notional: float,
    fee_bps: float,
    spread_bps: float,
    pnl_par_jour: dict[int, float],
) -> None:
    """Un tirage : paire et jour d'entree uniformes.

    Sortie a la premiere barriere touchee ; si aucune ne l'est jamais avant la
    fin de la fenetre, LIQUIDATION FORCEE au close du dernier jour, via
    `pnl_net` (l'entree voulue plus la sortie forcee : un vrai aller-retour,
    comme la liquidation implicite de `buy_and_hold`). Sans cette sortie
    forcee, un trade jamais resolu disparaissait sans PnL ni cout, comme s'il
    n'avait jamais existe : dans une fenetre baissiere ca SURESTIME la
    baseline (biais cote sur, la barre est trop dure a franchir) ; dans une
    fenetre haussiere ca la SOUS-ESTIME et AFFAIBLIT la barre - le sens
    dangereux, puisque c'est cette barre qui garde l'argent reel.
    """
    paire = paires[int(rng.integers(len(paires)))]
    bougies = prix_par_paire[paire]
    idx_entree = int(rng.integers(len(jours) - 1))
    entree = jours[idx_entree]
    if entree not in bougies:
        raise KeyError(f"aucune bougie pour {paire!r} au jour {entree}")
    entry_px = bougies[entree].close
    qty = notional / entry_px
    for jour in jours[idx_entree + 1 :]:
        if jour not in bougies:
            raise KeyError(f"aucune bougie pour {paire!r} au jour {jour}")
        resultat = evaluer(barrieres, entry_px, bougies[jour])
        if resultat is None:
            continue
        _, exit_px = resultat
        pnl_par_jour[jour] += pnl_net(entry_px, exit_px, qty, fee_bps, spread_bps)
        return
    dernier = jours[-1]
    pnl_par_jour[dernier] += pnl_net(entry_px, bougies[dernier].close, qty, fee_bps, spread_bps)


def long_aleatoire(
    prix_par_paire: dict[str, dict[int, Candle]],
    fold: Fold,
    barrieres: Barrieres,
    n_trades: int,
    fee_bps: float,
    spread_bps: float,
    graine: int,
) -> Courbe:
    """Baseline "singe" : n_trades longs a entree aleatoire, sortie par barrieres.

    `n_trades` vient de la strategie evaluee sur le MEME fold, et n'est connu
    qu'APRES son propre calcul : cette baseline se calcule donc apres la
    strategie, jamais avant. Ce n'est pas une fuite d'information — le nombre
    de trades ne renseigne sur aucun prix ni aucune decision de la strategie,
    seuls la fenetre de test et les prix (deja disponibles au fold) alimentent
    le tirage — mais une contrainte de comparabilite : comparer a nombre
    d'operations egal, pas a capital egal, et pas via `position_size`.
    """
    paires = sorted(prix_par_paire)
    if not paires:
        raise ValueError("aucune paire disponible pour le tirage aleatoire")
    if n_trades <= 0:
        raise ValueError(f"n_trades doit etre strictement positif, recu {n_trades}")
    jours = _jours_test(fold)
    if len(jours) < 2:
        raise ValueError("fenetre de test trop courte pour un tirage aleatoire")

    rng = np.random.default_rng(graine)
    notional = 1.0 / n_trades
    pnl_par_jour = dict.fromkeys(jours, 0.0)
    for _ in range(n_trades):
        _simuler_un_trade(
            prix_par_paire, paires, jours, barrieres, rng,
            notional, fee_bps, spread_bps, pnl_par_jour,
        )

    equity, cumul = {}, 1.0
    for jour in jours:
        cumul += pnl_par_jour[jour]
        equity[jour] = cumul
    return Courbe("long_aleatoire", equity)


def excedent(a: Courbe, b: Courbe) -> dict[int, float]:
    """d_t = r_a,t - r_b,t, jour par jour. Refuse deux courbes aux jours differents."""
    ra, rb = a.rendements(), b.rendements()
    if sorted(ra) != sorted(rb):
        raise ValueError(f"{a.nom!r} et {b.nom!r} n'ont pas les memes jours de rendement")
    return {jour: ra[jour] - rb[jour] for jour in ra}
