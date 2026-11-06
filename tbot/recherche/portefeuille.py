"""Allocation descriptive sur sorties minute et marques passees, sans trading reel."""

from collections import Counter
from dataclasses import asdict

import numpy as np

from tbot.core.ledger import pnl_net
from tbot.core.sizing import MIN_NOTIONAL_BINANCE, position_size
from tbot.recherche.resistance import MINUTE, barrieres, motif_refus

CAPITAL = 500.0


def _valoriser(positions, marques, i, cash, frais, spread):
    valeur, ouvert, perime = cash, 0.0, False
    for pair, p in positions.items():
        if p["non_resolue"]:
            perime = True
            continue  # Scenario EXPLICITE de perte totale, jamais un prix de transaction.
        prix, age = marques[pair][0][i], marques[pair][1][i]
        if not np.isfinite(prix) or prix <= 0:
            raise ValueError(f"position sans marque passee : {pair}")
        valeur += p["debourse"] + pnl_net(p["entree_px"], prix, p["qty"], frais, spread)
        ouvert += p["qty"] * prix
        perime |= age > 15 * MINUTE
    return valeur, ouvert, perime


def _clore(ctx, ts):
    for pair, p in list(ctx["positions"].items()):
        issue = p["issue"]
        if p["non_resolue"] or issue.sortie_ms > ts:
            continue
        if issue.sortie_px is None:
            p["non_resolue"], ctx["invalide"] = True, True
            ctx["refus"]["sortie_non_resolue"] += 1
            continue
        gain = pnl_net(p["entree_px"], issue.sortie_px, p["qty"], ctx["frais"], ctx["spread"])
        ctx["cash"] += p["debourse"] + gain
        ctx["trades"].append(
            {
                "pair": pair,
                "decision_ms": p["observation"].decision_ms,
                "entree_ms": issue.entree_ms,
                "sortie_ms": issue.sortie_ms,
                "entree_px": p["entree_px"],
                "sortie_px": issue.sortie_px,
                "qty": p["qty"],
                "notionnel": p["qty"] * p["entree_px"],
                "pnl": gain,
                "raison": issue.raison,
                "retard_ms": issue.retard_ms,
                "minutes_sans_cotation": issue.minutes_sans_cotation,
            }
        )
        del ctx["positions"][pair]


def _ouvrir(ctx, o, i, echantillon, variante):
    mode = "atr" if variante.sorties_atr else "fixe"
    issue = echantillon.sorties[o.pair, o.decision_ms, mode]
    if issue.entree_px is None:
        ctx["refus"]["entree_indisponible"] += 1
        return
    equity, ouvert, perime = _valoriser(
        ctx["positions"], echantillon.marques, i, ctx["cash"], ctx["frais"], ctx["spread"]
    )
    if perime:
        ctx["refus"]["marque_perimee"] += 1
        return
    _, stop = barrieres(o, variante).prix(issue.entree_px)
    qty = position_size(
        equity,
        issue.entree_px,
        stop,
        ouvert,
        risk_pct=0.005,
        max_position_pct=0.20,
        max_portfolio_pct=0.60,
    )
    cout_unitaire = issue.entree_px * (1 + ctx["spread"] / 20_000) * (1 + ctx["frais"] / 10_000)
    qty = min(qty, 0.01 * o.quote_heure / issue.entree_px, ctx["cash"] / cout_unitaire)
    if qty * issue.entree_px < MIN_NOTIONAL_BINANCE:
        ctx["refus"]["taille"] += 1
        return
    debourse = qty * cout_unitaire
    ctx["cash"] -= debourse
    ctx["positions"][o.pair] = {
        "observation": o,
        "issue": issue,
        "qty": qty,
        "entree_px": issue.entree_px,
        "debourse": debourse,
        "non_resolue": False,
    }


def _allouer(ctx, candidats, i, echantillon, variante):
    eligibles = []
    for o in candidats:
        refus = motif_refus(o, variante)
        if refus is not None:
            ctx["refus"][refus] += 1
        elif o.pair in ctx["positions"]:
            ctx["refus"]["deja_ouverte"] += 1
        else:
            eligibles.append(o)
    eligibles.sort(key=lambda o: (-o.resistance, -o.quote_heure, o.pair))
    capacite = max(0, 3 - len(ctx["positions"]))
    ctx["refus"]["capacite"] += max(0, len(eligibles) - capacite)
    # Les rangs sont choisis AVANT d'interroger les prix futurs de remplissage.
    for o in eligibles[:capacite]:
        _ouvrir(ctx, o, i, echantillon, variante)


def simuler(echantillon, variante, spread_bps=7.0, fee_bps=7.5):
    if not np.isfinite(spread_bps) or not np.isfinite(fee_bps) or min(spread_bps, fee_bps) < 0:
        raise ValueError("cout invalide")
    calendrier = {}
    for o in echantillon.observations:
        calendrier.setdefault(o.decision_ms + MINUTE, []).append(o)
    ctx = {
        "positions": {},
        "cash": CAPITAL,
        "frais": fee_bps,
        "spread": spread_bps,
        "trades": [],
        "refus": Counter(),
        "invalide": False,
    }
    courbe, max_positions = [], 0
    for i, ts in enumerate(echantillon.axe):
        _clore(ctx, int(ts))
        if not ctx["invalide"]:
            _allouer(ctx, calendrier.get(int(ts), []), i, echantillon, variante)
        equity, _, perime = _valoriser(
            ctx["positions"], echantillon.marques, i, ctx["cash"], fee_bps, spread_bps
        )
        courbe.append((int(ts), equity))
        max_positions = max(max_positions, len(ctx["positions"]))
        ctx["refus"]["observations_marque_perimee"] += int(perime)
        assert ctx["cash"] >= -1e-8 and max_positions <= 3
    non_resolues = [asdict(p["issue"]) | {"pair": pair} for pair, p in ctx["positions"].items()]
    if not non_resolues:
        attendu = CAPITAL + sum(t["pnl"] for t in ctx["trades"])
        if abs(ctx["cash"] - attendu) > 1e-7:
            raise AssertionError("comptabilite non reconciliee")
    return {
        "variante": variante.nom,
        "spread_bps": spread_bps,
        "fee_bps": fee_bps,
        "capital_initial": CAPITAL,
        "capital_final": courbe[-1][1],
        "valide_execution": not non_resolues,
        "non_resolues": non_resolues,
        "trades": ctx["trades"],
        "courbe": courbe,
        "refus": dict(ctx["refus"]),
        "max_positions": max_positions,
    }
