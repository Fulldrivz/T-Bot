"""La facade consommee par le serveur HTTP (contrat CX-022, gele pour la tranche 1).

Aucun objet HTTP ici. `ServiceError` derive de RuntimeError et porte `status`/`code`.
Un seul thread PROPRIETAIRE des pilotes et de leurs connexions SQLite (`thread_dedie=True`) :
les appels venant d'autres threads passent par une file de commandes et attendent leur
resultat. L'idempotence d'une commande se juge AVANT la revision : un retry identique rend
le meme resultat sans rien re-executer.
"""

import json
import queue
import threading
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from tbot.poste.fills import FiltresSymbole
from tbot.poste.flux_synthetique import FluxSynthetique
from tbot.poste.horloge import Horloge
from tbot.poste.journal_live import ConflitCommande
from tbot.poste.pilote import Pilote
from tbot.poste.session import ConfigSession, MagasinSession
from tbot.poste.vues import vues_bougies

ACTIONS = ("start", "pause", "stop", "order", "close")
FILTRES_SYNTHETIQUES = FiltresSymbole(pas_qty=0.001, min_notional=5.0)
PRIX_SYNTHETIQUE_INITIAL = 100.0
FabriqueFluxPublic = Callable[[ConfigSession, int], tuple[object, object, FiltresSymbole]]


class ServiceError(RuntimeError):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


class SourceIndisponible:
    """Flux public sans fabrique : chaque lecture est une coupure explicite, jamais un prix."""

    def cotation(self, t_requete_ms=None):
        raise ConnectionError("flux public indisponible dans ce processus")

    def bougies_closes(self, jusqua_ms):
        raise ConnectionError("flux public indisponible dans ce processus")


def _request_id(payload: dict) -> str:
    rid = payload.get("request_id") if isinstance(payload, dict) else None
    if not isinstance(rid, str) or not rid.strip():
        raise ServiceError(400, "bad_request", "request_id obligatoire")
    return rid


def _empreinte(valeur) -> str:
    return json.dumps(valeur, sort_keys=True, ensure_ascii=False, default=str)


def _contenu(action: str, payload: dict) -> dict:
    """Le contenu canonique d'une commande, tel que le pilote le journalise."""
    if action == "order":
        try:
            return {
                "notional": float(payload.get("notional")),
                "stop_loss_pct": float(payload.get("stop_loss_pct")),
                "take_profit_pct": float(payload.get("take_profit_pct")),
            }
        except (TypeError, ValueError) as exc:
            raise ServiceError(
                400, "bad_request", "notional, stop_loss_pct, take_profit_pct numeriques attendus"
            ) from exc
    if action == "close":
        return {"decision_id": payload.get("decision_id")}
    return {}


class Service:
    def __init__(
        self,
        racine_paper: Path,
        horloge: Horloge,
        fabrique_flux_public: FabriqueFluxPublic | None = None,
        thread_dedie: bool = False,
    ) -> None:
        self.racine, self.horloge, self.fabrique = Path(racine_paper), horloge, fabrique_flux_public
        self._verrou = threading.RLock()
        self._pilotes: dict[str, Pilote] = {}
        self._creations: dict[str, tuple[str, str | None]] = {}
        self._file: queue.Queue | None = None
        self._thread: threading.Thread | None = None
        if thread_dedie:
            self._file = queue.Queue()
            self._thread = threading.Thread(
                target=self._boucle_worker, name="poste-worker", daemon=True
            )
            self._thread.start()
        self._executer(self._charger_tout)

    # --- thread proprietaire ---------------------------------------------------------------------

    def thread_proprietaire(self) -> threading.Thread | None:
        return self._thread

    def _executer(self, fn, *args):
        if self._thread is None or threading.current_thread() is self._thread:
            with self._verrou:
                return fn(*args)
        boite, pret = {}, threading.Event()
        self._file.put((fn, args, boite, pret))
        pret.wait()
        if "erreur" in boite:
            raise boite["erreur"]
        return boite["resultat"]

    def _boucle_worker(self) -> None:
        while True:
            item = self._file.get()
            if item is None:
                return
            fn, args, boite, pret = item
            try:
                boite["resultat"] = fn(*args)
            except BaseException as exc:  # noqa: BLE001 - relevee dans le thread appelant
                boite["erreur"] = exc
            finally:
                pret.set()

    # --- chargement -----------------------------------------------------------------------------

    def _charger_tout(self) -> None:
        for id_ in MagasinSession.lister(self.racine):
            magasin = MagasinSession(self.racine, id_)
            self._charger(magasin.lire_config(), magasin)

    def _charger(self, config: ConfigSession, magasin: MagasinSession) -> Pilote:
        if config.feed_mode == "synthetic":
            graine = 0 if config.seed is None else config.seed
            flux = FluxSynthetique(
                config.instrument, PRIX_SYNTHETIQUE_INITIAL, graine, self.horloge
            )
            cotations, bougies, filtres = flux, flux, FILTRES_SYNTHETIQUES
        elif self.fabrique is not None:
            depuis = config.created_at_ms
            if magasin.etat_existe() and magasin.lire_etat().last_closed_bar_ms is not None:
                depuis = magasin.lire_etat().last_closed_bar_ms + config.cadence_bougies_ms
            cotations, bougies, filtres = self.fabrique(config, depuis)
        else:
            cotations, bougies, filtres = (
                SourceIndisponible(),
                SourceIndisponible(),
                FILTRES_SYNTHETIQUES,
            )
        pilote = Pilote(config, magasin, self.horloge, cotations, bougies, filtres)
        self._pilotes[config.id] = pilote
        if config.creation_request_id:
            self._creations[config.creation_request_id] = (config.id, config.creation_empreinte)
        return pilote

    # --- facade ---------------------------------------------------------------------------------

    def list_sessions(self) -> dict:
        return self._executer(
            lambda: {"sessions": [self._instantane(p) for p in self._pilotes.values()]}
        )

    def create_session(self, payload: dict) -> dict:
        return self._executer(self._create_session, payload)

    def _create_session(self, payload: dict) -> dict:
        rid = _request_id(payload)
        config_brute = payload.get("config")
        if not isinstance(config_brute, dict) or "name" not in payload:
            raise ServiceError(400, "bad_request", "name et config obligatoires")
        empreinte = _empreinte({"name": payload["name"], "config": config_brute})
        if rid in self._creations:
            id_, connue = self._creations[rid]
            if connue is not None and connue != empreinte:
                raise ServiceError(
                    409,
                    "request_id_conflict",
                    f"request_id {rid!r} deja utilise, contenu different",
                )
            return self._instantane(self._pilotes[id_])
        if config_brute.get("feed_mode") == "binance" and self.fabrique is None:
            raise ServiceError(409, "public_feed_unavailable", "flux public non branche")
        maintenant = self.horloge.utc_ms()
        id_ = f"s{maintenant}-{len(self._pilotes) + 1}"
        try:
            config = ConfigSession.depuis_payload(
                {**config_brute, "name": payload["name"]}, id_, maintenant
            )
        except ValueError as exc:
            raise ServiceError(400, "bad_request", str(exc)) from exc
        config = replace(config, creation_request_id=rid, creation_empreinte=empreinte)
        magasin = MagasinSession(self.racine, id_)
        magasin.ecrire_config(config)
        return self._instantane(self._charger(config, magasin))

    def snapshot(self, session_id: str) -> dict:
        return self._executer(lambda: self._instantane(self._pilote(session_id)))

    def events(self, session_id: str, after: int = 0, limit: int = 100) -> dict:
        return self._executer(self._events, session_id, after, limit)

    def _events(self, session_id: str, after: int, limit: int) -> dict:
        pilote = self._pilote(session_id)
        try:
            lignes, curseur = pilote.journal.evenements(int(after), min(int(limit), 500))
        except ValueError as exc:
            raise ServiceError(400, "bad_request", str(exc)) from exc
        return {"events": lignes, "next_cursor": curseur}

    def command(self, session_id: str, action: str, payload: dict) -> dict:
        return self._executer(self._command, session_id, action, payload)

    def _command(self, session_id: str, action: str, payload: dict) -> dict:
        pilote = self._pilote(session_id)
        rid = _request_id(payload)
        if action not in ACTIONS:
            raise ServiceError(400, "bad_request", f"action inconnue : {action!r}")
        contenu = _contenu(action, payload)
        existante = pilote.journal.commande(rid)
        if existante is not None:
            if existante["action"] != action or existante["contenu"] != contenu:
                raise ServiceError(
                    409,
                    "request_id_conflict",
                    f"request_id {rid!r} deja utilise, contenu different",
                )
            return {
                "command": self._vue_commande(pilote, existante),
                "snapshot": self._instantane(pilote),
            }
        attendue = payload.get("expected_revision")
        if attendue is not None and attendue != pilote.etat.revision:
            raise ServiceError(
                409,
                "revision_conflict",
                f"revision attendue {attendue}, courante {pilote.etat.revision}",
            )
        try:
            commande = self._executer_commande(pilote, action, rid, contenu)
        except ConflitCommande as exc:
            raise ServiceError(409, "request_id_conflict", str(exc)) from exc
        except ValueError as exc:
            raise ServiceError(400, "bad_request", str(exc)) from exc
        except KeyError as exc:
            raise ServiceError(404, "not_found", str(exc)) from exc
        except RuntimeError as exc:
            raise ServiceError(409, "conflict", str(exc)) from exc
        return {"command": commande, "snapshot": self._instantane(pilote)}

    def _executer_commande(self, pilote: Pilote, action: str, rid: str, contenu: dict) -> dict:
        if action == "order":
            vue = pilote.ordre_achat(
                rid, contenu["notional"], contenu["stop_loss_pct"], contenu["take_profit_pct"]
            )
            return {"request_id": rid, "action": action, **vue}
        if action == "close":
            vue = pilote.fermer(rid, contenu["decision_id"])
            return {"request_id": rid, "action": action, **vue}
        maintenant = self.horloge.utc_ms()
        pilote.journal.enregistrer_commande(rid, action, {}, maintenant)
        {"start": pilote.demarrer, "pause": pilote.suspendre, "stop": pilote.drainer}[action]()
        pilote.journal.maj_commande(
            rid, "executee", {"lifecycle": pilote.etat.lifecycle}, maintenant
        )
        return {
            "request_id": rid,
            "action": action,
            "status": "executed",
            "lifecycle": pilote.etat.lifecycle,
        }

    def _vue_commande(self, pilote: Pilote, ligne: dict) -> dict:
        rid, action = ligne["request_id"], ligne["action"]
        if action in ("order", "close"):
            kind = "entry" if action == "order" else "exit"
            ordre = next(
                (o for o in pilote.ordres() if o["kind"] == kind and o["request_id"] == rid), None
            )
            if ordre is not None:
                return {"request_id": rid, "action": action, **ordre}
        return {
            "request_id": rid,
            "action": action,
            "status": ligne["statut"],
            "result": ligne["resultat"],
        }

    def get_command(self, session_id: str, request_id: str) -> dict:
        return self._executer(self._get_command, session_id, request_id)

    def _get_command(self, session_id: str, request_id: str) -> dict:
        pilote = self._pilote(session_id)
        ligne = pilote.journal.commande(request_id)
        if ligne is None:
            raise ServiceError(404, "not_found", f"commande inconnue : {request_id}")
        ordre = next((o for o in pilote.ordres() if o["request_id"] == request_id), None)
        return {
            "command": {
                "request_id": request_id,
                "action": ligne["action"],
                "status": ligne["statut"],
                "result": ligne["resultat"],
                "order": ordre,
            }
        }

    def tick_all(self) -> None:
        self._executer(self._tick_all)

    def _tick_all(self) -> None:
        for pilote in self._pilotes.values():
            if pilote.etat.lifecycle in ("running", "paused", "draining"):
                try:
                    pilote.tick()
                except Exception:  # noqa: BLE001 - la session est deja en `error`, les autres continuent
                    continue

    def close(self) -> None:
        self._executer(self._fermer_tout)
        if self._thread is not None:
            self._file.put(None)
            self._thread.join(timeout=10)
            self._thread = None

    def _fermer_tout(self) -> None:
        for pilote in self._pilotes.values():
            pilote.close()
        self._pilotes.clear()

    # --- instantane -----------------------------------------------------------------------------

    def _pilote(self, session_id: str) -> Pilote:
        if session_id not in self._pilotes:
            raise ServiceError(404, "not_found", f"session inconnue : {session_id}")
        return self._pilotes[session_id]

    def _instantane(self, pilote: Pilote) -> dict:
        c, etat, cotation = pilote.config, pilote.etat, pilote.derniere_cotation()
        caches = ("id", "name", "creation_request_id", "creation_empreinte")
        config = {k: v for k, v in c.vers_dict().items() if k not in caches}
        return {
            "id": c.id,
            "name": c.name,
            "revision": etat.revision,
            "config": config,
            "lifecycle": etat.lifecycle,
            "feed": {
                "status": etat.feed_health,
                "source": c.feed_mode,
                "received_at_ms": None if cotation is None else cotation.t_recu_ms,
                "bid": None if cotation is None else cotation.bid,
                "ask": None if cotation is None else cotation.ask,
            },
            "account": pilote.compte(),
            "positions": pilote.positions(),
            "orders": pilote.ordres(),
            "candles": vues_bougies(pilote.journal, c.instrument),
            "versions": [],
            "incidents": pilote.incidents(),
        }
