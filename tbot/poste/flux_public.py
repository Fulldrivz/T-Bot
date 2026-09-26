"""Source PUBLIQUE d'une paire : adapte les deux lecteurs (cotations, bougies) au contrat du pilote.

Les lecteurs recoivent des fonctions de lecture injectees (production : `BinanceClient`) ;
aucun reseau ici. Les filtres de taille viennent d'`exchangeInfo`, fail-closed.
"""

from collections.abc import Callable

from tbot.core.types import Candle
from tbot.data.binance_client import ParseRejected
from tbot.poste.cotation import CotationSpot
from tbot.poste.fills import FiltresSymbole
from tbot.poste.flux_bougies import MINUTE_MS, LecteurBougies
from tbot.poste.flux_cotations import LecteurCotations
from tbot.poste.horloge import Horloge

SOURCE = "binance_public"


class SourcePublique:
    def __init__(
        self,
        pair: str,
        lire_cotations: Callable[[list[str]], list[dict]],
        lire_klines: Callable[[str, int], list[Candle]],
        horloge: Horloge,
        depuis_ms: int = 0,
    ) -> None:
        self.pair = pair
        self._cotations = LecteurCotations(lire_cotations, horloge, SOURCE)
        self._bougies = LecteurBougies(lire_klines, horloge, SOURCE)
        self._depuis_ms = depuis_ms
        self._marge_ms = self._bougies.marge_ms

    def cotation(self, t_requete_ms: int | None = None) -> CotationSpot:
        lues = [c for c in self._cotations.lire_cotations([self.pair]) if c.pair == self.pair]
        if not lues:
            raise ValueError(f"aucune cotation pour {self.pair} dans la reponse")
        return lues[0]

    def bougies_closes(self, jusqua_ms: int) -> list[Candle]:
        """Aucune requete tant que la premiere minute COMPLETE autorisee n'est pas close (CX-012) ;
        un rejet du parseur (reponse vide, schema) est une erreur de FLUX, jamais une panne."""
        premiere = -(-self._depuis_ms // MINUTE_MS) * MINUTE_MS
        if jusqua_ms < premiere + MINUTE_MS + self._marge_ms:
            return []
        try:
            lues = self._bougies.bougies_closes(self.pair, premiere)
        except ParseRejected as exc:
            raise ValueError(f"flux bougies {self.pair} : {exc}") from exc
        closes = [
            b
            for b in lues
            if b.open_time_ms >= premiere and b.open_time_ms + MINUTE_MS <= jusqua_ms
        ]
        if closes:
            self._depuis_ms = closes[-1].open_time_ms + MINUTE_MS
        return closes


def filtres_depuis_exchange_info(info: dict, symbole: str) -> FiltresSymbole:
    """LOT_SIZE.stepSize et NOTIONAL.minNotional du symbole ; tout manque LEVE."""
    entrees = [s for s in info.get("symbols", []) if s.get("symbol") == symbole]
    if not entrees:
        raise ValueError(f"symbole {symbole} absent d'exchangeInfo")
    filtres = {f.get("filterType"): f for f in entrees[0].get("filters", [])}
    if "LOT_SIZE" not in filtres or "stepSize" not in filtres["LOT_SIZE"]:
        raise ValueError(f"filtre LOT_SIZE absent pour {symbole}")
    if "NOTIONAL" not in filtres or "minNotional" not in filtres["NOTIONAL"]:
        raise ValueError(f"filtre NOTIONAL absent pour {symbole}")
    return FiltresSymbole(
        float(filtres["LOT_SIZE"]["stepSize"]), float(filtres["NOTIONAL"]["minNotional"])
    )
