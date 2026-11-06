"""Rapport descriptif; aucune porte de validation ni promotion automatique."""

import numpy as np
import pandas as pd

from tbot.core.ledger import pnl_net


def resumer(resultat):
    trades = resultat["trades"]
    curve = pd.Series(dict(resultat["courbe"])).sort_index()
    curve.index = pd.to_datetime(curve.index, unit="ms", utc=True)
    drawdown = curve / curve.cummax() - 1
    annees, precedent = [], resultat["capital_initial"]
    for annee, valeurs in curve.groupby(curve.index.year):
        fin = float(valeurs.iloc[-1])
        annees.append({"annee": int(annee), "rendement_pct": (fin / precedent - 1) * 100})
        precedent = fin
    edges = [t["pnl"] / t["notionnel"] * 100 for t in trades]
    gains = sum(max(0.0, t["pnl"]) for t in trades)
    pertes = -sum(min(0.0, t["pnl"]) for t in trades)
    return {k: v for k, v in resultat.items() if k not in ("trades", "courbe")} | {
        "n_trades": len(trades),
        "rendement_pct": (curve.iloc[-1] / curve.iloc[0] - 1) * 100,
        "drawdown_horaire_pct": float(drawdown.min() * 100),
        "annees": annees,
        "edge_moyen_pct": float(np.mean(edges)) if edges else None,
        "taux_gagnants_pct": float(np.mean(np.array(edges) > 0) * 100) if edges else None,
        "profit_factor": gains / pertes if pertes else None,
        "pire_trade_pct": min(edges) if edges else None,
        "sorties_retardees": sum(t["retard_ms"] > 0 for t in trades),
        "max_retard_minutes": max((t["retard_ms"] / 60_000 for t in trades), default=0.0),
    }


def reperes(btc_prix, capital, fee, spread):
    vivants = btc_prix[np.isfinite(btc_prix)]
    if len(vivants) < 2:
        raise ValueError("repere BTC non mesurable")
    entree, sortie = float(vivants[0]), float(vivants[-1])
    qty = capital / (entree * (1 + spread / 20_000) * (1 + fee / 10_000))
    return {
        "cash_rendement_pct": 0.0,
        "btc_detention_rendement_pct": pnl_net(entree, sortie, qty, fee, spread) / capital * 100,
        "exposition": "BTC expose a 100%, portefeuille plafonne a 60%; comparaison descriptive",
    }


def _nombre(x):
    return "n/a" if x is None else f"{x:.3f}"


def _entete(provenance):
    repere = provenance["reperes"]["btc_detention_rendement_pct"]
    return [
        "# Resistance BTC v0 : comparaison exploratoire",
        "",
        "**AUCUNE STRATEGIE VALIDEE. Aucune connexion a un courtier. "
        "Aucun nouveau verdict alpha.**",
        "",
        f"Observations sources : {provenance['observations']}; periode juillet 2020-decembre 2025.",
        "Toutes les annees sont deja observees. Le classement in-sample "
        "ne choisit pas une strategie live.",
        "500 USDT simules, risque nominal 0.5% au stop, 3 positions, "
        "20% par position / 60% au total.",
        "Liquidite : 57/60 minutes vivantes, 5 dernieres vivantes, 20 000 USDT/h minimum.",
        "Entree : 1 minute de delai; horizon 24h; attente maximale de sortie 1h. "
        "Pas de prix invente.",
        "Stops et PnL reutilisent le moteur existant. "
        "Le stop ne garantit pas la perte maximale en gap.",
        "RSI14 Wilder 40-65, ATR14 x2 borne a 1-8%, TP=2R; BTC>EMA200 pour la tendance.",
        "Fibonacci : retracement 38.2-61.8% sur jambe montante passee 168h; temoin 25.0-48.6%.",
        f"Reperes descriptifs : cash 0%; detention BTC 100% investi {repere:.2f}%. "
        "Expositions differentes : ceci ne mesure pas un excedent ajuste du risque.",
        "",
        "| Variante | Cout AR approx. % | Trades | Capital final | Rendement % | "
        "DD horaire % | Net/trade % | Sorties tardives | Execution resolue |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---|",
    ]


def _comparaisons(resumes):
    lignes = []
    for r in resumes:
        cout = (2 * r["fee_bps"] + r["spread_bps"]) / 100
        lignes.append(
            f"| {r['variante']} | {cout:.2f} | {r['n_trades']} | {r['capital_final']:.2f} | "
            f"{r['rendement_pct']:.2f} | {r['drawdown_horaire_pct']:.2f} | "
            f"{_nombre(r['edge_moyen_pct'])} | {r['sorties_retardees']} | "
            f"{'oui' if r['valide_execution'] else 'NON: perte totale simulee'} |"
        )
    return lignes


def _annees(resumes):
    lignes = [
        "",
        "## Annees au cout de base",
        "",
        "| Variante | 2020 partiel | 2021 | 2022 | 2023 | 2024 | 2025 |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for r in resumes:
        if r["spread_bps"] == 7:
            annees = {a["annee"]: a["rendement_pct"] for a in r["annees"]}
            lignes.append(
                "| "
                + r["variante"]
                + " | "
                + " | ".join(_nombre(annees.get(y)) for y in range(2020, 2026))
                + " |"
            )
    return lignes


def _risques(resumes):
    lignes = ["", "## Refus et risques au cout de base"]
    for r in resumes:
        if r["spread_bps"] == 7:
            lignes += [
                "",
                f"### {r['variante']}",
                str(r["refus"]),
                f"Pire trade: {_nombre(r['pire_trade_pct'])}%; profit factor: "
                f"{_nombre(r['profit_factor'])}; "
                f"sorties non resolues: {len(r['non_resolues'])}.",
            ]
    return lignes


def _limites():
    return [
        "",
        "## Limites",
        "- Huit variantes et trois couts, plus annees et diagnostics: "
        "recherche multiple, non confirmatoire.",
        "- Pas de regles historiques de pas de quantite/prix, carnet "
        "ou slippage mesure sur chaque ordre.",
        "- Drawdown sur grille horaire; les creux intraminute peuvent etre plus profonds.",
        "- Une execution resolue signifie seulement une cote disponible dans le modele, "
        "pas une rentabilite prouvee.",
        "- La reserve, la grille et le registre de campagne sont intacts; "
        "aucun fichier de production existant modifie.",
        "- Un nouveau protocole avec donnees independantes est necessaire avant toute validation.",
        "",
        "Les details reproductibles figurent dans resultats.json "
        "et les parquets de trades/courbes.",
        "Les couts stresses sont appliques au portefeuille entier, "
        "pas simplement soustraits a une moyenne.",
    ]


def rendre(resumes, provenance):
    lignes = (
        _entete(provenance)
        + _comparaisons(resumes)
        + _annees(resumes)
        + _risques(resumes)
        + _limites()
    )
    return "\n".join(lignes) + "\n"
