"""Le pilote d'une session : un tic = lire, marquer, sorties, fills, etat. Compte manuel.

Ordre impose par le contrat temporel (spec §3, §7) : la cotation est journalisee AVANT tout
usage ; les sorties se declenchent sur la cotation recue et se remplissent a une cotation
DEMANDEE apres le declenchement ; les entrees de meme ; write-ahead dans le journal live
avant toute ecriture au ledger, reconciliation au demarrage (`reprise`).
"""

from tbot.core.ledger import Ledger
from tbot.poste.cotation import CotationSpot
from tbot.poste.fills import (
    DemandeSortie,
    Fill,
    FiltresSymbole,
    Intention,
    Position,
    Refus,
    motif_sortie,
    perimee,
    prix_entree,
    tenter_fill_entree,
    tenter_fill_sortie,
)
from tbot.poste.horloge import Horloge
from tbot.poste.journal_live import JournalLive
from tbot.poste.reprise import (
    reconcilier,
    reconstruire_intentions,
    reconstruire_positions,
    reconstruire_sorties,
    signaler_trou_de_reprise,
)
from tbot.poste.session import ConfigSession, EtatSession, MagasinSession
from tbot.poste.taille import quantite_et_raison
from tbot.poste.valorisation import compte, equity, positions, statut_valorisation, suivre_equity
from tbot.poste.vues import vues_ordres

ERREURS_FLUX = (ConnectionError, OSError, ValueError, TimeoutError)


class Pilote:
    def __init__(
        self,
        config: ConfigSession,
        magasin: MagasinSession,
        horloge: Horloge,
        cotations,
        bougies,
        filtres: FiltresSymbole,
    ) -> None:
        self.config, self.magasin, self.horloge = config, magasin, horloge
        self.cotations, self.bougies, self.filtres = cotations, bougies, filtres
        self.modele = config.modele_fill()
        self.journal = JournalLive(magasin.chemin_journal_live)
        self.ledger = Ledger(
            magasin.chemin_ledger, config.id, config.initial_capital, config.fee_bps
        )
        self.etat = magasin.lire_etat() if magasin.etat_existe() else EtatSession()
        if self.etat.lifecycle in ("preparing", "running", "paused"):
            self.etat.lifecycle = "ready"
        if self.etat.equity_max is None:
            self.etat.equity_max = config.initial_capital
        self._marque: CotationSpot | None = None
        self._tics_sans_cotation = 0
        self._incident_flux: int | None = None
        self._derniere_lecture_bougies_ms = 0
        self._mutation = False
        reconcilier(self.journal, self.ledger)
        self._raisons: dict[str, str] = {}
        if signaler_trou_de_reprise(self.journal, self.etat, self.config, self.horloge.utc_ms()):
            self._mutation = True
        self._positions = reconstruire_positions(self.journal, self.ledger)
        self._sorties = reconstruire_sorties(self.journal)
        self._intentions = reconstruire_intentions(self.journal)
        self._persister()

    # --- cycle de vie ---------------------------------------------------------------------------

    def _persister(self, significatif: bool = True) -> None:
        """La revision ne bouge que sur mutation significative (CX-008) ; l'etat est ecrit."""
        if significatif or self._mutation:
            self.etat.revision += 1
        self._mutation = False
        self.magasin.ecrire_etat(self.etat)

    def demarrer(self) -> None:
        if self.etat.lifecycle not in ("ready", "paused"):
            raise RuntimeError(f"demarrage impossible depuis {self.etat.lifecycle!r}")
        self.etat.lifecycle = "running"
        self._persister()

    def suspendre(self) -> None:
        if self.etat.lifecycle != "running":
            raise RuntimeError(f"suspension impossible depuis {self.etat.lifecycle!r}")
        self._annuler_intentions("suspension")
        self.etat.lifecycle = "paused"
        self._persister()

    def drainer(self) -> None:
        if self.etat.lifecycle not in ("ready", "running", "paused"):
            raise RuntimeError(f"drainage impossible depuis {self.etat.lifecycle!r}")
        self._annuler_intentions("drainage")
        maintenant = self.horloge.utc_ms()
        for decision_id in self._positions:
            if decision_id not in self._sorties:
                self._demander_sortie(decision_id, "drain", maintenant, None)
        self.etat.lifecycle = "ended" if not self._positions else "draining"
        self._persister()

    def _annuler_intentions(self, motif: str) -> None:
        maintenant = self.horloge.utc_ms()
        for id_ in list(self._intentions):
            self.journal.maj_intention(id_, "annulee", maintenant, motif=motif)
            del self._intentions[id_]

    # --- commandes -------------------------------------------------------------------------------

    def ordre_achat(
        self, request_id: str, notionnel: float, stop_loss_pct: float, take_profit_pct: float
    ) -> dict:
        if self.etat.lifecycle != "running":
            raise RuntimeError("ordre refuse : la session n'est pas en cours")
        if not isinstance(notionnel, (int, float)) or not notionnel > 0 or notionnel != notionnel:
            raise ValueError(f"notional : nombre strictement positif attendu, recu {notionnel!r}")
        if not 0 < stop_loss_pct < 1 or not take_profit_pct > 0:
            raise ValueError("stop_loss_pct dans ]0, 1[ et take_profit_pct > 0 attendus")
        maintenant = self.horloge.utc_ms()
        contenu = {
            "notional": float(notionnel),
            "stop_loss_pct": stop_loss_pct,
            "take_profit_pct": take_profit_pct,
        }
        self.journal.enregistrer_commande(request_id, "order", contenu, maintenant)
        id_ = f"{self.config.id}|{request_id}"
        if not any(i["id"] == id_ for i in self.journal.intentions()):
            intention = Intention(
                id_,
                "manual",
                self.config.instrument,
                take_profit_pct * 100,
                stop_loss_pct * 100,
                self.config.horizon_ms,
                maintenant,
                request_id,
            )
            self.journal.enregistrer_intention(intention)
            self._intentions[id_] = (intention, float(notionnel))
            self.journal.maj_commande(request_id, "acceptee", {"intention_id": id_}, maintenant)
            self._persister()
        return self._vue_ordre("entry", id_)

    def fermer(self, request_id: str, decision_id: str) -> dict:
        if decision_id not in self._positions:
            raise KeyError(f"position inconnue : {decision_id}")
        maintenant = self.horloge.utc_ms()
        self.journal.enregistrer_commande(
            request_id, "close", {"decision_id": decision_id}, maintenant
        )
        if decision_id in self._sorties:
            if self._sorties[decision_id][2] == request_id:
                return self._vue_ordre("exit", decision_id)
            raise RuntimeError(f"sortie deja demandee pour {decision_id}")
        self._demander_sortie(decision_id, "manual", maintenant, request_id)
        self.journal.maj_commande(request_id, "acceptee", {"decision_id": decision_id}, maintenant)
        self.etat.manual_interventions += 1
        self._persister()
        return self._vue_ordre("exit", decision_id)

    def _vue_ordre(self, kind: str, decision_id: str) -> dict:
        return next(
            o for o in self.ordres() if o["kind"] == kind and o["decision_id"] == decision_id
        )

    def _demander_sortie(
        self, decision_id: str, motif: str, t_ms: int, request_id: str | None
    ) -> None:
        demande = DemandeSortie(decision_id, motif, t_ms)
        sortie_id = self.journal.enregistrer_sortie(demande, request_id=request_id)
        self._sorties[decision_id] = (sortie_id, demande, request_id)
        self._mutation = True

    # --- le tic ---------------------------------------------------------------------------------

    def tick(self) -> None:
        try:
            cotation = self._lire_cotation()
            self._lire_bougies()
            self._traiter_sorties(cotation)
            self._traiter_entrees(cotation)
            if self.etat.lifecycle == "draining" and not self._positions and not self._intentions:
                self.etat.lifecycle, self._mutation = "ended", True
            self._suivre_equity()
            self._persister(significatif=False)
        except Exception:
            self.etat.lifecycle = "error"
            self._persister()
            raise

    def _lire_cotation(self) -> CotationSpot | None:
        maintenant = self.horloge.utc_ms()
        try:
            cotation = self.cotations.cotation()
        except ERREURS_FLUX as exc:
            self._tics_sans_cotation += 1
            if self._incident_flux is None:
                self._mutation = True
                self._incident_flux = self.journal.enregistrer_incident(
                    "flux", maintenant, {"erreur": f"{type(exc).__name__}: {exc}"}
                )
            self._sante_du_flux(maintenant)
            return None
        if cotation.pair != self.config.instrument:
            raise ValueError(f"cotation {cotation.pair!r} etrangere a {self.config.instrument!r}")
        self.journal.enregistrer_cotation(cotation, "tick")
        self._marque, self._tics_sans_cotation = cotation, 0
        if self._incident_flux is not None:
            self.journal.clore_incident(self._incident_flux, maintenant)
            self._incident_flux, self._mutation = None, True
        self.etat.last_quote_received_ms, self.etat.feed_health = cotation.t_recu_ms, "fresh"
        return cotation

    def _lire_bougies(self) -> None:
        """Bougies closes pour le graphe et, en tranche 2, les signaux ; jamais bloquant."""
        maintenant = self.horloge.utc_ms()
        if maintenant - self._derniere_lecture_bougies_ms < self.config.cadence_bougies_ms:
            return
        self._derniere_lecture_bougies_ms = maintenant
        try:
            nouvelles = self.bougies.bougies_closes(maintenant)
        except ERREURS_FLUX as exc:
            self.journal.enregistrer_incident(
                "bougies", maintenant, {"erreur": f"{type(exc).__name__}: {exc}"}
            )
            return
        for b in nouvelles:
            self.journal.enregistrer_bougie(
                self.config.instrument,
                b.open_time_ms,
                b.open,
                b.high,
                b.low,
                b.close,
                b.volume,
                maintenant,
                self._source(),
            )
            self.etat.last_closed_bar_ms = b.open_time_ms

    def _source(self) -> str:
        return "synthetic" if self.config.feed_mode == "synthetic" else "binance_public"

    def _sante_du_flux(self, maintenant: int) -> None:
        depuis = self.etat.last_quote_received_ms
        if depuis is None:
            depuis = self.config.created_at_ms
        if maintenant - depuis >= self.config.ttl_ms:
            self.etat.feed_health = "disconnected"
        elif self._tics_sans_cotation >= 2:
            self.etat.feed_health = "stale"

    def _traiter_sorties(self, cotation: CotationSpot | None) -> None:
        maintenant = self.horloge.utc_ms()
        if cotation is not None:
            for decision_id, p in list(self._positions.items()):
                if decision_id not in self._sorties:
                    motif = motif_sortie(p, cotation, maintenant)
                    if motif is not None:
                        self._demander_sortie(decision_id, motif, maintenant, None)
        for decision_id, (sortie_id, demande, _) in list(self._sorties.items()):
            fill = tenter_fill_sortie(
                demande, self._positions[decision_id], cotation, self.modele, maintenant
            )
            if fill is not None:
                self._fermer(decision_id, sortie_id, demande, fill)

    def _fermer(self, decision_id: str, sortie_id: int, demande: DemandeSortie, fill: Fill) -> None:
        cotation_id = self.journal.enregistrer_cotation(fill.cotation, "fill_sortie")
        self.journal.maj_sortie(
            sortie_id, "en_cours_de_fill", fill.t_fill_ms, cotation_id, fill.prix
        )
        self.ledger.record_exit(decision_id, fill.prix, 0.0, fill.t_fill_ms, demande.motif)
        self.journal.maj_sortie(sortie_id, "fermee", fill.t_fill_ms, cotation_id, fill.prix)
        del self._positions[decision_id]
        del self._sorties[decision_id]
        self._mutation = True

    def _traiter_entrees(self, cotation: CotationSpot | None) -> None:
        maintenant = self.horloge.utc_ms()
        for id_, (intention, notionnel) in list(self._intentions.items()):
            if perimee(intention, self.modele, maintenant):
                resultat: Fill | Refus | None = Refus(id_, "perimee", maintenant)
            else:
                qty = self._quantite(intention, notionnel, cotation)
                if qty is None:
                    continue
                resultat = tenter_fill_entree(
                    intention, cotation, self.modele, maintenant, qty, self.filtres
                )
            if isinstance(resultat, Fill):
                self._ouvrir(intention, resultat)
            elif isinstance(resultat, Refus):
                statut = "perimee" if resultat.motif == "perimee" else "refusee"
                self.journal.maj_intention(id_, statut, maintenant, motif=resultat.motif)
                del self._intentions[id_]
                self._mutation = True

    def _quantite(
        self, intention: Intention, notionnel: float, cotation: CotationSpot | None
    ) -> float | None:
        if cotation is None:
            return None
        prix = prix_entree(cotation, self.modele)
        equity = self._equity()
        if equity is None:
            return None
        ouvert = sum(p.qty * p.entry_px for p in self._positions.values())
        qty, raison = quantite_et_raison(
            self.config,
            self.filtres,
            equity,
            self.ledger.cash(),
            ouvert,
            prix,
            prix * (1 - intention.sl_pct / 100),
            notionnel,
        )
        self._raisons[intention.id] = raison  # transparence : la raison du plafond, pour l'ecran
        return qty

    def _ouvrir(self, intention: Intention, fill: Fill) -> None:
        budget = self._intentions[intention.id][1]
        if fill.qty * fill.prix * (1 + self.config.fee_bps / 10_000) > budget + 1e-9:
            raise ValueError("debit frais compris superieur au budget saisi : bug de sizing")
        cotation_id = self.journal.enregistrer_cotation(fill.cotation, "fill_entree")
        self.journal.maj_intention(
            intention.id, "en_cours_de_fill", fill.t_fill_ms, cotation_id, fill.prix, fill.qty
        )
        self.ledger.record_entry(
            intention.id, intention.pair, fill.qty, fill.prix, 0.0, fill.t_fill_ms
        )
        self.journal.maj_intention(
            intention.id,
            "remplie",
            fill.t_fill_ms,
            cotation_id,
            fill.prix,
            fill.qty,
            motif=self._raisons.pop(intention.id, None),
        )
        self._positions[intention.id] = Position(
            intention.id,
            intention.pair,
            fill.qty,
            fill.prix,
            fill.t_fill_ms,
            fill.prix * (1 + intention.tp_pct / 100),
            fill.prix * (1 - intention.sl_pct / 100),
            fill.t_fill_ms + intention.horizon_ms,
            intention.origine,
        )
        del self._intentions[intention.id]
        self._mutation = True

    # --- valorisation (deleguee) ----------------------------------------------------------------

    def _statut_valorisation(self) -> str:
        return statut_valorisation(self)

    def _equity(self) -> float | None:
        return equity(self)

    def _suivre_equity(self) -> None:
        suivre_equity(self)

    def compte(self) -> dict:
        return compte(self)

    def positions(self) -> list[dict]:
        return positions(self)

    def ordres(self) -> list[dict]:
        return vues_ordres(self.journal, self.ledger, self._sorties)

    def incidents(self) -> list[dict]:
        return self.journal.incidents()

    def derniere_cotation(self) -> CotationSpot | None:
        return self._marque

    def close(self) -> None:
        self.journal.close()
        self.ledger.close()
