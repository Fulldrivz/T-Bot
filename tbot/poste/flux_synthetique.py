"""Source synthetique DETERMINISTE (graine declaree) : cotations et bougies au meme format
que le flux public. Sa nature est portee dans chaque enregistrement (source = "synthetic").
Jamais un cours.
"""

import random

from tbot.core.types import Candle
from tbot.poste.cotation import CotationSpot
from tbot.poste.horloge import Horloge

MINUTE_MS = 60_000
PLAFOND_BOUGIES = 10_000


class FluxSynthetique:
    def __init__(
        self,
        pair: str,
        prix_initial: float,
        seed: int,
        horloge: Horloge,
        spread_bps: float = 10.0,
        qty: float = 5.0,
    ) -> None:
        if prix_initial <= 0 or spread_bps < 0 or qty <= 0:
            raise ValueError("prix_initial > 0, spread_bps >= 0, qty > 0 attendus")
        self.pair, self.horloge, self.spread_bps, self.qty = pair, horloge, spread_bps, qty
        self._alea = random.Random(seed)
        self._mid = float(prix_initial)
        self._alea_bougies = random.Random(seed ^ 0x5EED)
        self._mid_bougies = float(prix_initial)
        # D2 : rien avant la creation ; rattrapage borne a PLAFOND_BOUGIES par appel.
        self._derniere_minute_rendue = -(-horloge.utc_ms() // MINUTE_MS) - 1  # 1re minute complete

    def cotation(self, t_requete_ms: int | None = None) -> CotationSpot:
        depart = self.horloge.utc_ms() if t_requete_ms is None else int(t_requete_ms)
        self._mid *= 1.0 + self._alea.gauss(0.0, 0.0005)
        demi = self._mid * self.spread_bps / 20_000.0
        return CotationSpot(
            self.pair,
            self._mid - demi,
            self.qty,
            self._mid + demi,
            self.qty,
            depart,
            self.horloge.utc_ms(),
            self.horloge.mono_ns(),
            "synthetic",
        )

    def bougies_closes(self, jusqua_ms: int) -> list[Candle]:
        derniere_close = jusqua_ms // MINUTE_MS - 1  # derniere minute entierement ecoulee
        derniere_close = min(derniere_close, self._derniere_minute_rendue + PLAFOND_BOUGIES)
        bougies = []
        for minute in range(self._derniere_minute_rendue + 1, derniere_close + 1):
            o = self._mid_bougies
            c = o * (1.0 + self._alea_bougies.gauss(0.0, 0.002))
            h = max(o, c) * (1.0 + abs(self._alea_bougies.gauss(0.0, 0.001)))
            b = min(o, c) * (1.0 - abs(self._alea_bougies.gauss(0.0, 0.001)))
            bougies.append(
                Candle(minute * MINUTE_MS, o, h, b, c, 1.0 + self._alea_bougies.random())
            )
            self._mid_bougies = c
            self._derniere_minute_rendue = minute
        return bougies
