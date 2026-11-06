"""Scores et diagnostics descriptifs; aucune selection de seuil ou de gagnant."""

import numpy as np
from sklearn.metrics import brier_score_loss, log_loss


def observations(r):
    m = r.loc[r.cible.notna()]
    out = {
        "n_previsions": len(r),
        "n_mesurables": len(m),
        "jours_distincts": int(m.index.normalize().nunique()),
        "statuts": {str(k): int(v) for k, v in r.statut.value_counts().items()},
    }
    noms = (
        "hausse_pct",
        "egalites_pct",
        "prob_moyenne_pct",
        "net_long_moyen_pct",
        "net_long_positif_pct",
        "brut_median_pct",
        "brut_q10_pct",
    )
    if m.empty:
        return out | dict.fromkeys(noms)
    return out | {
        "hausse_pct": float(m.cible.mean() * 100),
        "egalites_pct": float((m.rendement_brut_pct == 0).mean() * 100),
        "prob_moyenne_pct": float(m.prob_hausse.mean() * 100),
        "net_long_moyen_pct": float(m.rendement_net_long_pct.mean()),
        "net_long_positif_pct": float((m.rendement_net_long_pct > 0).mean() * 100),
        "brut_median_pct": float(m.rendement_brut_pct.median()),
        "brut_q10_pct": float(m.rendement_brut_pct.quantile(0.1)),
    }


def scores(r):
    m = r.loc[r.cible.notna()]
    out = observations(r)
    if m.empty:
        return out | dict.fromkeys(
            (
                "brier",
                "brier_prior",
                "gain_brier_pct",
                "log_loss",
                "log_loss_prior",
                "exactitude_pct",
                "exactitude_prior_pct",
            )
        )
    y, p, prior = m.cible.to_numpy(), m.prob_hausse.to_numpy(), m.prob_prior.to_numpy()
    b, bp = float(brier_score_loss(y, p)), float(brier_score_loss(y, prior))
    return out | {
        "brier": b,
        "brier_prior": bp,
        "gain_brier_pct": (bp - b) / bp * 100 if bp else None,
        "log_loss": float(log_loss(y, p, labels=[0, 1])),
        "log_loss_prior": float(log_loss(y, prior, labels=[0, 1])),
        "exactitude_pct": float(np.mean((p >= 0.5) == y) * 100),
        "exactitude_prior_pct": float(np.mean((prior >= 0.5) == y) * 100),
    }


def calibration(r):
    bins = np.minimum((r.prob_hausse.to_numpy() * 10).astype(int), 9)
    return [
        {
            "borne_basse": i / 10,
            "borne_haute": (i + 1) / 10,
            **observations(r.iloc[np.flatnonzero(bins == i)]),
        }
        for i in range(10)
    ]


def confiances(r):
    selections = {
        "hausse": r.prob_hausse >= 0.6,
        "non_hausse": r.prob_hausse <= 0.4,
        "abstention": (r.prob_hausse > 0.4) & (r.prob_hausse < 0.6),
    }
    return [
        {"groupe": nom, "couverture_pct": float(masque.mean() * 100), **observations(r.loc[masque])}
        for nom, masque in selections.items()
    ]


def mesurer(previsions, motifs):
    resumes, motifs_mesures = [], []
    for horizon, p in previsions.groupby("horizon_h"):
        prior = p.loc[p.modele == "prior", ["prob_hausse"]].rename(
            columns={"prob_hausse": "prob_prior"}
        )
        if not prior.index.is_unique:
            raise ValueError("previsions du prior dupliquees")
        for nom, r in p.groupby("modele", sort=False):
            r = r.join(prior)
            if r.prob_prior.isna().any():
                raise ValueError("prevision sans prior comparable")
            resumes.append(
                {
                    "horizon_h": int(horizon),
                    "modele": nom,
                    **scores(r),
                    "annees": [{"annee": int(a), **scores(g)} for a, g in r.groupby(r.index.year)],
                    "calibration": calibration(r),
                    "confiances": confiances(r),
                }
            )
        base = p.loc[p.modele == "prior"]
        flags = motifs.reindex(base.index)
        if flags.isna().any().any():
            raise ValueError("motifs non alignes avec les previsions")
        for nom in flags.columns:
            r = base.loc[flags[nom]]
            motifs_mesures.append(
                {
                    "horizon_h": int(horizon),
                    "motif": nom,
                    **observations(r),
                    "annees": [
                        {"annee": int(a), **observations(g)} for a, g in r.groupby(r.index.year)
                    ],
                }
            )
    return {"modeles": resumes, "motifs": motifs_mesures}
