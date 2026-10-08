#!/usr/bin/env python3
"""Lance le Poste de simulation (SP12) : service + serveur local. AUCUN ORDRE REEL.

Etape 1 : compte manuel, flux synthetique ou public (donnees de marche seules, sans cle).
Le serveur HTTP est celui de `tbot.poste.http` (Codex) ; il est importe paresseusement.
"""

import argparse
import sys
import threading
import time
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))

from tbot.poste.horloge import HorlogeSysteme  # noqa: E402
from tbot.poste.service import Service  # noqa: E402
from tbot.poste.strategie_live import SCHEMA_SIGNAUX  # noqa: E402

AVERTISSEMENT = "Poste de simulation SP12 — aucun ordre reel, aucune cle, donnees de marche seules."


def fabrique_flux_public(horloge):
    """Branche le client Binance public ; construit une source par paire, filtres fail-closed."""
    from tbot.data.binance_client import BinanceClient
    from tbot.poste.flux_public import SourcePublique, filtres_depuis_exchange_info

    client = BinanceClient()

    def fabrique(config, depuis_ms: int):
        """Frontiere D2 : `depuis_ms` (creation ou reprise) borne la requete AVANT le reseau."""
        pair = config.instrument
        filtres = filtres_depuis_exchange_info(client.get_exchange_info(pair), pair)
        source = SourcePublique(
            pair,
            client.get_book_tickers,
            lambda symbole, depuis: client.get_klines(symbole, "1m", depuis),
            horloge,
            depuis_ms=depuis_ms,
        )
        return source, source, filtres

    return fabrique


def _session_demo(service: Service) -> str:
    config = {
        "instrument": "BTCUSDT",
        "initial_capital": 500.0,
        "account_mode": "manual",
        "feed_mode": "synthetic",
        "fee_bps": 10.0,
        "slippage_bps": 5.0,
        "risk_pct": 0.02,
        "max_position_pct": 0.25,
        "max_portfolio_pct": 0.75,
        "stop_loss_pct": 0.02,
        "take_profit_pct": 0.04,
        "seed": 42,
    }
    snap = service.create_session(
        {
            "request_id": f"demo-{int(time.time())}",
            "expected_revision": 0,
            "name": "Demo synthetique",
            "config": config,
        }
    )
    service.command(
        snap["id"], "start", {"request_id": f"start-{snap['id']}", "expected_revision": None}
    )
    return snap["id"]


def _boucle(service: Service, cadence_s: float, arret: threading.Event, tics: int | None) -> None:
    faits = 0
    while not arret.is_set() and (tics is None or faits < tics):
        service.tick_all()
        faits += 1
        if tics is None or faits < tics:
            arret.wait(cadence_s)


def _servir(serveur, fil: threading.Thread, arret: threading.Event, tics: int | None) -> int:
    """Sert jusqu'a Ctrl+C ; avec `--tics`, sert le temps de la boucle puis s'arrete proprement."""
    if tics is None:
        try:
            serveur.serve_forever()
        except KeyboardInterrupt:
            print("arret demande par l'utilisateur", flush=True)
        finally:
            arret.set()
            fil.join(timeout=30)
        return 0
    fil_serveur = threading.Thread(target=serveur.serve_forever, daemon=True)
    fil_serveur.start()
    fil.join()
    arret.set()
    serveur.shutdown()
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--racine", type=Path, default=RACINE / "data" / "paper")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--cadence-s", type=float, default=5.0)
    p.add_argument("--synthetique", action="store_true", help="n'autorise que le flux synthetique")
    p.add_argument("--sans-serveur", action="store_true", help="tourne sans HTTP (session demo)")
    p.add_argument("--tics", type=int, default=None, help="nombre de tics puis arret (tests)")
    args = p.parse_args(argv)
    print(AVERTISSEMENT, flush=True)
    horloge = HorlogeSysteme()
    fabrique = None if args.synthetique else fabrique_flux_public(horloge)
    service = Service(args.racine, horloge, fabrique, thread_dedie=True)
    capacites = {
        "manual": True,
        "bot": False,  # creation bot a l'ecran : lot Codex, apres son comparateur (CX-002)
        "auto": False,
        "signals": SCHEMA_SIGNAUX,
        "feeds": ["synthetic"] if args.synthetique else ["synthetic", "binance"],
        "instruments": ["BTCUSDT"],
    }
    try:
        if args.sans_serveur:
            sid = _session_demo(service)
            _boucle(
                service,
                0.0 if args.tics is not None else args.cadence_s,
                threading.Event(),
                args.tics,
            )
            snap = service.snapshot(sid)
            print(
                f"session {sid} [{snap['feed']['source']}] {snap['lifecycle']} "
                f"cash={snap['account']['cash']:.2f} flux={snap['feed']['status']}",
                flush=True,
            )
            return 0
        try:
            from tbot.poste.http import make_server
        except ImportError as exc:
            print(
                f"serveur HTTP indisponible ({exc}) : lancer avec --sans-serveur", file=sys.stderr
            )
            return 2
        arret = threading.Event()
        fil = threading.Thread(
            target=_boucle, args=(service, args.cadence_s, arret, args.tics), daemon=True
        )
        fil.start()
        serveur = make_server(service, port=args.port, capabilities=capacites)
        print(
            f"http://127.0.0.1:{args.port}  (Ctrl+C pour arreter ; `caffeinate -dims` conseille)",
            flush=True,
        )
        return _servir(serveur, fil, arret, args.tics)
    finally:
        service.close()


if __name__ == "__main__":
    sys.exit(main())
