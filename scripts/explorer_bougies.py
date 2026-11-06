#!/usr/bin/env python3
"""Recherche probabiliste sur les bougies BTC; jamais une prevision live."""

import argparse
import json
import subprocess
import sys
from importlib.metadata import version
from pathlib import Path

import pandas as pd

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))

from tbot.recherche.cibles_bougies import HORIZONS, fabriquer_cibles  # noqa: E402
from tbot.recherche.features_bougies import caracteristiques, motifs  # noqa: E402
from tbot.recherche.mesures_bougies import mesurer  # noqa: E402
from tbot.recherche.modeles_bougies import MODELES, PARAMETRES_ARBRES, evaluer_horizon  # noqa: E402
from tbot.recherche.rapport_bougies import rendre  # noqa: E402
from tbot.recherche.resistance import DEBUT_MS, FIN_MS  # noqa: E402
from tbot.recherche.sources_bougies import verifier_cache  # noqa: E402
from tbot.recherche.sources_resistance import empreinte, lire_heures, lire_minutes  # noqa: E402


def _json(path, valeur):
    path.write_text(json.dumps(valeur, indent=2, ensure_ascii=False, allow_nan=False) + "\n")


def _meta(path):
    s = path.stat()
    return {"bytes": s.st_size, "mtime_ns": s.st_mtime_ns}


def _declarer(cache, sortie):
    grille = RACINE / "data/grille_gelee_v2.json"
    frontiere = json.loads(grille.read_text())["provenance"]["frontiere_reserve_ms"]
    if frontiere <= FIN_MS:
        raise ValueError("perimetre incompatible avec la reserve")
    if sortie.resolve().is_relative_to(cache.resolve().parent):
        raise ValueError("sortie dans le dossier du cache source interdite")
    if sortie.exists():
        raise FileExistsError("sortie existante; aucun resultat ne sera ecrase")
    proteges = [
        grille,
        RACINE / "data/registre_campagnes.jsonl",
        RACINE / "data/bases/bb85fe37-a770c766/ledger.sqlite",
    ]
    codes = sorted((RACINE / "tbot/recherche").glob("*.py")) + [
        Path(__file__),
        RACINE / "docs/specs/2026-09-09-prevision-bougies-exploratoire.md",
        RACINE / "requirements-recherche.txt",
    ]
    d = {
        "statut": "EXPLORATOIRE POST-HOC, PAS DE VERDICT, PAS DE PREVISION ACTUELLE",
        "pair": "BTC_USDT",
        "debut_ms": DEBUT_MS,
        "fin_ms_exclu": FIN_MS,
        "horizons_h": HORIZONS,
        "modeles": MODELES,
        "arbres": PARAMETRES_ARBRES,
        "logistique": {"C": 0.1, "max_iter": 1000},
        "seuils": [0.4, 0.6],
        "debut_evaluation": "2021-01-01",
        "fin_evaluation": "2026-01-01",
        "cache_sha256": empreinte(cache),
        "cache": str(cache.resolve()),
        "minute_source_meta": _meta(RACINE / "data/klines/BTC_USDT.parquet"),
        "hashes_proteges": {str(p): empreinte(p) for p in proteges},
        "hashes_code": {str(p.relative_to(RACINE)): empreinte(p) for p in codes},
        "versions": {
            n: version(n)
            for n in ("pandas", "numpy", "scikit-learn", "scipy", "joblib", "threadpoolctl")
        },
        "python": sys.version,
        "date_utc": pd.Timestamp.now(tz="UTC").isoformat(),
        "git_sha": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=RACINE)
        .decode()
        .strip(),
        "git_status": subprocess.check_output(
            ["git", "status", "--porcelain"], cwd=RACINE
        ).decode(),
    }
    sortie.mkdir(parents=True)
    _json(sortie / "declaration.json", d)
    return d


def _verifier_fin(d, cache):
    if _meta(RACINE / "data/klines/BTC_USDT.parquet") != d["minute_source_meta"]:
        raise ValueError("magasin source modifie pendant la mesure")
    if empreinte(cache) != d["cache_sha256"]:
        raise ValueError("cache source modifie pendant la mesure")
    for path, attendu in d["hashes_proteges"].items():
        if empreinte(Path(path)) != attendu:
            raise ValueError(f"fichier protege modifie : {path}")
    for path, attendu in d["hashes_code"].items():
        if empreinte(RACINE / path) != attendu:
            raise ValueError(f"code ou specification modifie pendant le calcul : {path}")


def lancer(cache, sortie):
    d = _declarer(cache, sortie)
    h = lire_heures(cache)
    m = lire_minutes(RACINE / "data/klines/BTC_USDT.parquet")
    verifier_cache(h, m)
    x, figures = caracteristiques(h), motifs(h)
    x.to_parquet(sortie / "caracteristiques.parquet")
    figures.to_parquet(sortie / "motifs.parquet")
    contexte = {
        "n_features": len(x.columns),
        "n_minutes": len(m),
        "n_heures": len(h),
        "features": list(x.columns),
    }
    previsions, folds = [], []
    for horizon in HORIZONS:
        print(f"Horizon {horizon}h", flush=True)
        cibles = fabriquer_cibles(m, x.index, horizon)
        cibles.to_parquet(sortie / f"cibles_{horizon}h.parquet")
        p, journal = evaluer_horizon(x, cibles, journal=lambda s: print(s, flush=True))
        p["horizon_h"] = horizon
        p.to_parquet(sortie / f"previsions_{horizon}h.parquet")
        previsions.append(p)
        folds.extend({"horizon_h": horizon, **f} for f in journal)
    resultats = mesurer(pd.concat(previsions), figures)
    _verifier_fin(d, cache)
    _json(sortie / "folds.json", folds)
    _json(sortie / "resultats.json", {"contexte": contexte, **resultats})
    (sortie / "rapport.md").write_text(rendre(resultats, contexte))
    print(f"Rapport : {sortie / 'rapport.md'}", flush=True)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--cache",
        type=Path,
        default=RACINE / "data/recherche/exploration_source_20260909/hourly/BTC_USDT.parquet",
    )
    p.add_argument("--sortie", type=Path, required=True)
    args = p.parse_args(argv)
    lancer(args.cache, args.sortie)


if __name__ == "__main__":
    main()
