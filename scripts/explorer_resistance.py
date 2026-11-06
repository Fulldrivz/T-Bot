#!/usr/bin/env python3
"""Comparer les candidats resistance-BTC hors campagne et hors reserve."""

import argparse
import json
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path

import pandas as pd

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))

from tbot.recherche.portefeuille import CAPITAL, simuler  # noqa: E402
from tbot.recherche.rapport_resistance import rendre, reperes, resumer  # noqa: E402
from tbot.recherche.resistance import DEBUT_MS, FIN_MS, VARIANTES  # noqa: E402
from tbot.recherche.sources_resistance import (  # noqa: E402
    empreinte,
    lire_minutes,
    marques_passees,
    preparer,
)


def _json(path, valeur):
    path.write_text(json.dumps(valeur, indent=2, ensure_ascii=False, allow_nan=False) + "\n")


def _declarer(source, sortie):
    grille = RACINE / "data/grille_gelee_v2.json"
    registre = RACINE / "data/registre_campagnes.jsonl"
    donnees = json.loads(grille.read_text())
    if donnees["provenance"]["frontiere_reserve_ms"] <= FIN_MS:
        raise ValueError("borne exploratoire incompatible avec la reserve gelee")
    if sortie.resolve().is_relative_to(source.resolve()):
        raise ValueError("les sorties ne doivent pas recouvrir la source exploratoire")
    if sortie.exists():
        raise FileExistsError("sortie existante : aucun resultat ne sera ecrase")
    sortie.mkdir(parents=True)
    protegees = [grille, registre, RACINE / "data/bases/bb85fe37-a770c766/ledger.sqlite"]
    hashes = {str(p): empreinte(p) for p in protegees}
    codes = sorted((RACINE / "tbot/recherche").glob("*.py")) + [
        Path(__file__),
        RACINE / "docs/specs/2026-09-09-resistance-btc-exploratoire.md",
    ]
    declaration = {
        "statut": "EXPLORATION POST-HOC, PAS DE VERDICT, PAS DE TRADING REEL",
        "debut_ms": DEBUT_MS,
        "fin_ms_exclu": FIN_MS,
        "variantes": [asdict(v) for v in VARIANTES],
        "spreads_bps": [7.0, 17.0, 32.0],
        "capital_simule": CAPITAL,
        "source_evenements_sha": empreinte(source / "evenements.parquet"),
        "source_btc_horaire_sha": empreinte(source / "hourly/BTC_USDT.parquet"),
        "hashes_proteges": hashes,
        "hashes_code": {str(p.relative_to(RACINE)): empreinte(p) for p in codes},
        "git_sha": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=RACINE)
        .decode()
        .strip(),
        "git_status": subprocess.check_output(
            ["git", "status", "--porcelain"], cwd=RACINE
        ).decode(),
        "date_utc": pd.Timestamp.now(tz="UTC").isoformat(),
    }
    _json(sortie / "declaration.json", declaration)
    return declaration


def lancer(source, sortie):
    declaration = _declarer(source, sortie)
    e = preparer(source, RACINE / "data/klines", journal=lambda x: print(x, flush=True))
    btc = lire_minutes(RACINE / "data/klines/BTC_USDT.parquet")
    marques_btc, _ = marques_passees(btc, e.axe)
    del btc
    _json(sortie / "sources.json", e.provenance)
    resumes = []
    for spread in (7.0, 17.0, 32.0):
        for variante in VARIANTES:
            r = simuler(e, variante, spread_bps=spread)
            nom = f"{variante.nom}_spread{int(spread)}"
            pd.DataFrame(r["trades"]).to_parquet(sortie / f"{nom}_trades.parquet", index=False)
            pd.DataFrame(r["courbe"], columns=["ts_ms", "equity"]).to_parquet(
                sortie / f"{nom}_courbe.parquet", index=False
            )
            resume = resumer(r)
            resumes.append(resume)
            print(
                f"{nom}: n={resume['n_trades']} capital={resume['capital_final']:.2f} "
                f"DD={resume['drawdown_horaire_pct']:.2f}% "
                f"resolue={resume['valide_execution']}",
                flush=True,
            )
    for path, avant in declaration["hashes_proteges"].items():
        if empreinte(Path(path)) != avant:
            raise ValueError(f"fichier protege modifie : {path}")
    contexte = {
        "observations": len(e.observations),
        "hashes_proteges_inchanges": True,
        "reperes": reperes(marques_btc, CAPITAL, 7.5, 7.0),
    }
    _json(sortie / "resultats.json", {"contexte": contexte, "comparaisons": resumes})
    (sortie / "rapport.md").write_text(rendre(resumes, contexte))
    print(f"Rapport exploratoire : {sortie / 'rapport.md'}", flush=True)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source-exploration", type=Path, required=True)
    p.add_argument("--sortie", type=Path, required=True)
    args = p.parse_args(argv)
    lancer(args.source_exploration, args.sortie)


if __name__ == "__main__":
    main()
