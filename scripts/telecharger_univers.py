#!/usr/bin/env python3
"""Telecharge 24 mois de bougies 1 minute et produit le rapport de qualite."""

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tbot.data.binance_client import BinanceClient  # noqa: E402
from tbot.data.integrity import analyser, segmenter  # noqa: E402
from tbot.data.klines import KlineStore  # noqa: E402
from tbot.data.universe import selectionner_univers  # noqa: E402

MOIS = 24
TAILLE_UNIVERS = 60
LOT_ECRITURE = 50_000
"""Nombre de bougies accumulees avant une ecriture Parquet.

`KlineStore.ecrire` relit et reecrit tout le fichier de la paire a chaque appel.
Appele une fois par page de 1000 bougies, le cout cumule serait quadratique :
~500 M de lignes reecrites par paire sur 24 mois. En vidant par lots de 50 000,
on tombe a ~20 reecritures par paire, pour ~10 Mo de tampon memoire.
"""
RACINE = Path(__file__).resolve().parent.parent / "data" / "klines"


def telecharger_paire(client: BinanceClient, store: KlineStore, symbole: str, debut_ms: int):
    pair = symbole[:-4] + "/USDT"
    curseur, total = debut_ms, 0
    tampon: list = []
    maintenant_ms = int(datetime.now(tz=UTC).timestamp() * 1000)
    while curseur < maintenant_ms:
        bougies = client.get_klines(symbole, "1m", curseur, limit=1000)
        if not bougies:
            break
        tampon.extend(bougies)
        total += len(bougies)
        curseur = bougies[-1].open_time_ms + 60_000
        if len(tampon) >= LOT_ECRITURE:
            store.ecrire(pair, tampon)
            tampon = []
        print(f"  {pair}: {total} bougies", end="\r", flush=True)
    if tampon:
        store.ecrire(pair, tampon)
    print(f"  {pair}: {total} bougies          ")
    return pair


def main() -> int:
    client = BinanceClient()
    store = KlineStore(RACINE)
    univers = selectionner_univers(client, taille=TAILLE_UNIVERS)
    debut_ms = int((datetime.now(tz=UTC) - timedelta(days=MOIS * 30)).timestamp() * 1000)
    print(f"Univers: {len(univers)} paires, {MOIS} mois d'historique\n")

    lignes = [
        "# Rapport de qualite des donnees\n",
        "| Paire | Bougies | Segments | Heures | Jours | Plus long segment (min) |",
        "|---|---|---|---|---|---|",
    ]
    for symbole in univers:
        pair = telecharger_paire(client, store, symbole, debut_ms)
        bougies = store.lire(pair)
        segments = segmenter(pair, bougies)
        r = analyser(pair, bougies, segments)
        r.raise_if_unusable(min_heures=100.0, min_jours=30)
        lignes.append(
            f"| {r.pair} | {r.n_bougies} | {r.n_segments} | {r.heures_continues:.0f} "
            f"| {r.jours_distincts} | {r.plus_long_segment_minutes:.0f} |"
        )

    rapport = RACINE.parent / "rapport_qualite.md"
    rapport.write_text("\n".join(lignes) + "\n")
    print(f"\nRapport ecrit: {rapport}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
