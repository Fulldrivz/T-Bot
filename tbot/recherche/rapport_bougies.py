"""Rendu de toutes les comparaisons de prevision, sans recommandation live."""


def _f(x, decimales=2):
    return "n/a" if x is None else f"{x:.{decimales}f}"


def _scores(d):
    lignes = [
        "## Previsions chronologiques",
        "",
        "Brier et log-loss : plus petit = meilleur. Gain Brier positif = "
        "amelioration descriptive sur le prior, pas preuve de rentabilite.",
        "",
        "| Horizon h | Modele | N mesures | Exactitude % | Prior % | Brier | "
        "Gain Brier % | Log-loss |",
        "|---:|---|---:|---:|---:|---:|---:|---:|",
    ]
    for r in d["modeles"]:
        lignes.append(
            f"| {r['horizon_h']} | {r['modele']} | {r['n_mesurables']} | "
            f"{_f(r['exactitude_pct'])} | {_f(r['exactitude_prior_pct'])} | "
            f"{_f(r['brier'], 5)} | {_f(r['gain_brier_pct'])} | "
            f"{_f(r['log_loss'], 5)} |"
        )
    return lignes


def _confiance(d):
    lignes = [
        "",
        "## Previsions haussieres >= 60 %",
        "",
        "Net/observation = achat hypothetique, pas portefeuille. Les observations "
        "se chevauchent; une hausse minuscule peut rester perdante apres frais.",
        "",
        "| H | Modele | Couverture % | N mesures | Jours | Proba annoncee % | "
        "Hausses observees % | Net/observation % |",
        "|---:|---|---:|---:|---:|---:|---:|---:|",
    ]
    for r in d["modeles"]:
        c = next(c for c in r["confiances"] if c["groupe"] == "hausse")
        lignes.append(
            f"| {r['horizon_h']} | {r['modele']} | {_f(c['couverture_pct'])} | "
            f"{c['n_mesurables']} | {c['jours_distincts']} | "
            f"{_f(c['prob_moyenne_pct'])} | {_f(c['hausse_pct'])} | "
            f"{_f(c['net_long_moyen_pct'], 3)} |"
        )
    return lignes


def _annees(d):
    lignes = [
        "",
        "## Gain Brier par annee",
        "",
        "| H | Modele | 2021 | 2022 | 2023 | 2024 | 2025 |",
        "|---:|---|---:|---:|---:|---:|---:|",
    ]
    for r in d["modeles"]:
        annees = {a["annee"]: a["gain_brier_pct"] for a in r["annees"]}
        chiffres = " | ".join(_f(annees.get(y)) for y in range(2021, 2026))
        lignes.append(f"| {r['horizon_h']} | {r['modele']} | {chiffres} |")
    return lignes


def _motifs(d):
    lignes = [
        "",
        "## Motifs descriptifs",
        "",
        "Prior = probabilite apprise sur le passe du trimestre concerne. "
        "Les comparaisons ne sont ni independantes, ni confirmatoires.",
        "",
        "| H | Motif | N mesures | Jours | Hausse % | Prior % | Net long moyen % |",
        "|---:|---|---:|---:|---:|---:|---:|",
    ]
    for r in d["motifs"]:
        lignes.append(
            f"| {r['horizon_h']} | {r['motif']} | {r['n_mesurables']} | "
            f"{r['jours_distincts']} | {_f(r['hausse_pct'])} | "
            f"{_f(r['prob_moyenne_pct'])} | {_f(r['net_long_moyen_pct'], 3)} |"
        )
    return lignes


def rendre(d, contexte):
    lignes = [
        "# BTC : previsions par les bougies, exploration v0",
        "",
        "**AUCUNE PREVISION ACTUELLE, AUCUNE STRATEGIE VALIDEE, AUCUN ORDRE REEL.**",
        "",
        "Apprentissage depuis juillet 2020, evaluation chronologique trimestrielle "
        "2021-2025. Toutes ces annees ont deja ete observees dans le projet.",
        "Une prevision = probabilite de hausse du prix entre la minute suivant "
        "la decision et l'horizon 1/4/24h. Le complement inclut les egalites.",
        "Entrees/sorties absentes non remplacees. Commissions 7.5 bps/jambe, "
        "spread 7 bps, environ 0.22 % aller-retour.",
        f"Caracteristiques : {contexte['n_features']}; "
        f"minutes source bornees : {contexte['n_minutes']}; "
        f"heures source : {contexte['n_heures']}.",
        "",
    ]
    lignes += _scores(d) + _confiance(d) + _annees(d) + _motifs(d)
    lignes += [
        "",
        "## Limites",
        "",
        "- Cinq modeles, trois horizons et dix motifs : recherche multiple, "
        "pas un verdict sur un echantillon vierge.",
        "- Probabilites brutes des modeles : leur calibration se MESURE, "
        "elle n'est jamais supposee correcte.",
        "- Les labels a 4/24 h se chevauchent. N observations n'est pas "
        "N paris independants; aucun intervalle binomial naif n'est fourni.",
        "- Aucune selection automatique de la meilleure variante, "
        "aucune adaptation des seuils apres mesure.",
        "- Cotes minute avec volume ne sont pas un carnet executable; "
        "tailles, slippage et portefeuille ne sont pas simules ici.",
        "- La reserve et les trois fichiers proteges sont inchanges.",
        "- resultats.json conserve calibration, non-hausses, abstentions, "
        "statuts non mesurables et detail annuel des motifs.",
    ]
    return "\n".join(lignes) + "\n"
