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
- `long_aleatoire` sort par les memes barrieres que la strategie, SUR LE MEME
  PAS DE TEMPS (la serie 1 minute, pas une bougie par jour), avec le meme
  butoir d'horizon, et paie son PnL via `pnl_net` (de vrais allers-retours) :
  le seul endroit qui en calcule un. Sur une bougie JOURNALIERE, TP et SL
  tombent tres souvent dans la meme bougie et la convention gelee « le stop
  l'emporte » impose alors la perte d'office — mesure sur les donnees reelles,
  TP 2 % / SL 1 % : 9,85 % des jours pour BTC/USDT et 25,80 % pour ETH/USDT,
  contre 0,0000 % et 0,0005 % des bougies 1 minute. La baseline etait donc
  poussee au stop par un pur artefact d'agregation, ce qui ABAISSAIT la barre
  que la strategie doit franchir — le sens dangereux.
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
from tbot.data.colonnes import PaireColonnes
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


def _bougie_de(serie: PaireColonnes, i: int) -> Candle:
    """La i-eme bougie de la serie, materialisee pour `evaluer`."""
    return Candle(
        open_time_ms=int(serie.open_time_ms[i]), open=float(serie.open[i]),
        high=float(serie.high[i]), low=float(serie.low[i]),
        close=float(serie.close[i]), volume=float(serie.volume[i]),
    )


def _premiere_barriere(
    serie: PaireColonnes, entry_px: float, barrieres: Barrieres, depart: int
) -> int | None:
    """Indice de la PREMIERE bougie qui franchit une barriere, ou None.

    Le balayage est vectorise, mais la decision reste `evaluer` : ce pre-tri ne
    dit QUE ou regarder — quelle barriere l'emporte et a quel prix le fill se
    fait restent le fait du seul module qui en decide. Materialiser un `Candle`
    par minute pour l'interroger couterait des millions d'objets par fold.
    """
    tp, sl = barrieres.prix(entry_px)
    touchees = (serie.low[depart:] <= sl) | (serie.high[depart:] >= tp)
    if not touchees.any():
        return None
    return depart + int(np.argmax(touchees))


def _sortie(
    serie: PaireColonnes, depart: int, entry_px: float, barrieres: Barrieres, horizon_ms: int
) -> tuple[int, float]:
    """(indice, prix) de la sortie : barriere, sinon time-stop, sinon liquidation.

    Meme ordre que le moteur de campagne : la barre d'entree est DEJA evaluee
    pour ses barrieres (le moteur remplit puis evalue au meme pas), et a barre
    egale la barriere l'emporte sur le butoir d'horizon. Le time-stop sort a
    l'OUVERTURE de la premiere barre a `horizon_ms` ou plus de l'entree, comme
    `_fermer_les_touchees`.

    Si ni barriere ni horizon n'est atteint avant la fin de la fenetre :
    LIQUIDATION FORCEE au close de la derniere bougie, via `pnl_net` (un vrai
    aller-retour, comme la liquidation implicite de `buy_and_hold`). Sans elle,
    un trade jamais resolu disparaissait sans PnL ni cout, comme s'il n'avait
    jamais existe : dans une fenetre haussiere ca SOUS-ESTIME la baseline et
    AFFAIBLIT la barre — le sens dangereux, puisque c'est cette barre qui garde
    l'argent reel.
    """
    n = len(serie)
    entree_ts = int(serie.open_time_ms[depart])
    barriere = _premiere_barriere(serie, entry_px, barrieres, depart)
    butoir = int(np.searchsorted(serie.open_time_ms, entree_ts + horizon_ms, side="left"))
    if barriere is not None and (butoir >= n or barriere <= butoir):
        touche = evaluer(barrieres, entry_px, _bougie_de(serie, barriere))
        if touche is None:
            raise ValueError(
                f"desaccord entre le balayage et `evaluer` a la barre {barriere} : "
                "le pre-tri ne doit designer que des bougies reellement touchees"
            )
        return barriere, touche[1]
    if butoir < n:
        return butoir, float(serie.open[butoir])
    return n - 1, float(serie.close[n - 1])


def _simuler_un_trade(
    minutes: dict[str, PaireColonnes],
    paires: list[str],
    jours: list[int],
    barrieres: Barrieres,
    horizon_ms: int,
    rng: np.random.Generator,
    notional: float,
    fee_bps: float,
    spread_bps: float,
    pnl_par_jour: dict[int, float],
) -> None:
    """Un tirage : paire et instant d'entree uniformes sur la fenetre de test.

    L'instant est tire sur la serie 1 MINUTE — « instants tires uniformement
    sur la fenetre de test » (S7.1) — et l'entree se fait a l'OUVERTURE de
    cette barre, comme un fill du moteur. La derniere barre n'est jamais tiree :
    une entree sans barre suivante n'a pas de sortie observable.
    """
    serie = minutes[paires[int(rng.integers(len(paires)))]]
    depart = int(rng.integers(len(serie) - 1))
    entry_px = float(serie.open[depart])
    qty = notional / entry_px
    indice, exit_px = _sortie(serie, depart, entry_px, barrieres, horizon_ms)
    ecoule = (int(serie.open_time_ms[indice]) - jours[0]) // JOUR_MS
    pnl_par_jour[jours[min(max(ecoule, 0), len(jours) - 1)]] += pnl_net(
        entry_px, exit_px, qty, fee_bps, spread_bps
    )


def long_aleatoire(
    minutes: dict[str, PaireColonnes],
    fold: Fold,
    barrieres: Barrieres,
    horizon_ms: int,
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

    `minutes` porte la serie au PAS NATIF du magasin, et `horizon_ms` celui de
    la variante : c'est ce que le S7.1 appelle « le meme moteur ». Evaluer ces
    memes barrieres sur une bougie par jour forcait le stop dans 9,85 % (BTC) a
    25,80 % (ETH) des entrees par pur artefact d'agregation.
    """
    paires = sorted(minutes)
    if not paires:
        raise ValueError("aucune paire disponible pour le tirage aleatoire")
    if n_trades <= 0:
        raise ValueError(f"n_trades doit etre strictement positif, recu {n_trades}")
    if horizon_ms <= 0:
        raise ValueError(f"horizon_ms doit etre strictement positif, recu {horizon_ms}")
    jours = _jours_test(fold)
    if len(jours) < 2:
        raise ValueError("fenetre de test trop courte pour un tirage aleatoire")
    for pair in paires:
        if len(minutes[pair]) < 2:
            raise ValueError(f"{pair!r} n'a qu'une bougie sur la fenetre de test : "
                             "aucune sortie n'y est observable")

    rng = np.random.default_rng(graine)
    notional = 1.0 / n_trades
    pnl_par_jour = dict.fromkeys(jours, 0.0)
    for _ in range(n_trades):
        _simuler_un_trade(
            minutes, paires, jours, barrieres, horizon_ms, rng,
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
