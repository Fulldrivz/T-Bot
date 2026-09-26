#!/usr/bin/env python3
"""Outil QA explicite. Ni flux de marche ni moteur de simulation de production."""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tbot.poste.http import make_server  # noqa: E402
from tests.fixtures.poste_ui import UIFixtureService  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixtures", action="store_true", help="confirmer le mode QA fictif")
    parser.add_argument("--port", type=int, default=8766)
    args = parser.parse_args()
    if not args.fixtures:
        parser.error("--fixtures requis : cet outil ne simule pas des trades de marche")
    caps = {"manual": True, "bot": False, "auto": False, "feeds": ["synthetic"],
            "instruments": ["BTCUSDT"], "qa_preview": True}
    with make_server(UIFixtureService(), port=args.port, capabilities=caps) as server:
        print(f"QA UI UNIQUEMENT : http://127.0.0.1:{server.server_port}", flush=True)
        print("Donnees fictives, aucune comptabilite de simulation validee.", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("Arret de la previsualisation QA.")


if __name__ == "__main__":
    main()
