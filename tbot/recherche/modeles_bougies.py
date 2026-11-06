"""Apprentissage chronologique, cibles test exclues de chaque ajustement."""

import warnings

import numpy as np
import pandas as pd
from sklearn.dummy import DummyClassifier
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.exceptions import ConvergenceWarning
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

from tbot.recherche.features_bougies import CONTEXTE
from tbot.recherche.resistance import DEBUT_MS, FIN_MS, HEURE

MODELES = (
    "prior",
    "logistique_contexte",
    "logistique_bougies",
    "arbres_contexte",
    "arbres_bougies",
)
PARAMETRES_ARBRES = {
    "max_iter": 100,
    "learning_rate": 0.05,
    "max_leaf_nodes": 7,
    "max_depth": 3,
    "min_samples_leaf": 200,
    "l2_regularization": 10.0,
    "early_stopping": False,
    "random_state": 13,
}


def modele(nom):
    if nom == "prior":
        return DummyClassifier(strategy="prior")
    if nom in ("logistique_contexte", "logistique_bougies"):
        return make_pipeline(StandardScaler(), LogisticRegression(C=0.1, max_iter=1000))
    if nom in ("arbres_contexte", "arbres_bougies"):
        return HistGradientBoostingClassifier(**PARAMETRES_ARBRES)
    raise ValueError(f"modele inconnu : {nom}")


def partager(x, cibles, debut, fin):
    if not x.index.equals(cibles.index) or not x.index.is_unique:
        raise ValueError("index des cibles non aligne")
    if not x.index.is_monotonic_increasing or x.index.tz is None:
        raise ValueError("horodatages non ordonnes ou sans timezone")
    debut_ms, fin_ms = debut.value // 1_000_000, fin.value // 1_000_000
    if not DEBUT_MS < debut_ms < fin_ms <= FIN_MS:
        raise ValueError("fold hors du perimetre autorise")
    valide = np.isfinite(x.to_numpy()).all(axis=1)
    train = valide & cibles.cible.notna().to_numpy()
    train &= cibles.sortie_ms.to_numpy() < debut_ms - HEURE
    train &= x.index.as_unit("ms").asi8 < debut_ms - HEURE
    test = valide & (x.index >= debut) & (x.index < fin)
    return np.flatnonzero(train), np.flatnonzero(test)


def _predire(x_train, y_train, x_test, nom):
    if len(np.unique(y_train)) != 2:
        raise ValueError("les deux classes doivent exister dans l'apprentissage")
    contexte = nom in ("logistique_contexte", "arbres_contexte")
    colonnes = list(CONTEXTE) if contexte else list(x_train.columns)
    m = modele(nom)
    with warnings.catch_warnings(), threadpool_limits(limits=1):
        warnings.simplefilter("error", ConvergenceWarning)
        m.fit(x_train[colonnes], y_train)
        resultat = m.predict_proba(x_test[colonnes])[:, int(np.flatnonzero(m.classes_ == 1)[0])]
    if not np.isfinite(resultat).all() or np.any((resultat < 0) | (resultat > 1)):
        raise ValueError("probabilites invalides")
    return resultat


def _un_fold(x, cibles, debut, fin, numero, min_train, noms):
    train, test = partager(x, cibles, debut, fin)
    if len(train) < min_train or not len(test):
        raise ValueError(f"fold {numero}: apprentissage ou evaluation insuffisant")
    previsions = []
    for nom in noms:
        prob = _predire(x.iloc[train], cibles.cible.iloc[train].to_numpy(), x.iloc[test], nom)
        p = pd.DataFrame({"modele": nom, "fold": numero, "prob_hausse": prob}, index=x.index[test])
        # Les cibles test n'arrivent qu'APRES la production des previsions.
        previsions.append(p.join(cibles.iloc[test]))
    journal = {
        "fold": numero,
        "debut_test": debut.isoformat(),
        "fin_test": fin.isoformat(),
        "n_train": len(train),
        "n_previsions_par_modele": len(test),
        "max_sortie_train_ms": int(cibles.sortie_ms.iloc[train].max()),
        "max_decision_train_ms": int(x.index[train].as_unit("ms").asi8.max()),
        "lignes_test_sans_features": int(((x.index >= debut) & (x.index < fin)).sum()) - len(test),
    }
    return pd.concat(previsions), journal


def evaluer_horizon(
    x, cibles, debut="2021-01-01", fin="2026-01-01", min_train=2000, noms=MODELES, journal=print
):
    if not noms or len(set(noms)) != len(noms) or not set(noms) <= set(MODELES):
        raise ValueError("liste de modeles invalide")
    bornes = pd.date_range(debut, fin, freq="QS", tz="UTC")
    if len(bornes) < 2 or bornes[0] != pd.Timestamp(debut, tz="UTC"):
        raise ValueError("debut requis au premier jour d'un trimestre")
    if bornes[-1] != pd.Timestamp(fin, tz="UTC"):
        raise ValueError("fin requise au premier jour d'un trimestre")
    previsions, folds = [], []
    for i, (a, b) in enumerate(zip(bornes[:-1], bornes[1:], strict=True)):
        p, f = _un_fold(x, cibles, a, b, i, min_train, noms)
        previsions.append(p)
        folds.append(f)
        journal(
            f"trimestre {i + 1}/{len(bornes) - 1}: {f['n_train']} train, "
            f"{f['n_previsions_par_modele']} previsions/modele"
        )
    return pd.concat(previsions).rename_axis("decision"), folds
