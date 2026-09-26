"""Bougies 1 m par lecteur injecte : seules les bougies CLOSES sont rendues, jamais la courante.

Une bougie manquante n'est jamais comblee ; le desordre et le doublon levent.
"""

from collections.abc import Callable

from tbot.core.types import Candle
from tbot.poste.horloge import Horloge

MINUTE_MS = 60_000


class LecteurBougies:
    def __init__(
        self,
        lire_klines: Callable[[str, int], list[Candle]],
        horloge: Horloge,
        source: str,
        marge_ms: int = 5_000,
    ) -> None:
        self.lire_klines, self.horloge, self.source = lire_klines, horloge, source
        self.marge_ms = marge_ms

    def bougies_closes(self, pair: str, depuis_ms: int) -> list[Candle]:
        brut = self.lire_klines(pair, depuis_ms)
        t_recu = self.horloge.utc_ms()
        closes, precedent = [], -1
        for b in brut:
            if b.open_time_ms <= precedent:
                raise ValueError(f"bougies hors ordre ou dupliquees : {pair} {b.open_time_ms}")
            precedent = b.open_time_ms
            if b.open_time_ms + MINUTE_MS <= t_recu - self.marge_ms:
                closes.append(b)
        return closes
