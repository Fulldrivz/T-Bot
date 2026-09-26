"""Cotations bid/ask par lecteur injecte (production : BinanceClient.get_book_tickers).

Deux instants captures autour de l'appel : `t_requete` avant, `t_recu` apres (I2). Aucun
horodatage de marche n'est fabrique.
"""

from collections.abc import Callable

from tbot.poste.cotation import CotationSpot
from tbot.poste.horloge import Horloge

CHAMPS = ("symbol", "bidPrice", "bidQty", "askPrice", "askQty")


class LecteurCotations:
    def __init__(
        self, lire: Callable[[list[str]], list[dict]], horloge: Horloge, source: str
    ) -> None:
        self.lire, self.horloge, self.source = lire, horloge, source

    def lire_cotations(self, pairs: list[str]) -> list[CotationSpot]:
        t_requete = self.horloge.utc_ms()
        brut = self.lire(list(pairs))
        t_recu, t_mono = self.horloge.utc_ms(), self.horloge.mono_ns()
        cotations = []
        for d in brut:
            for champ in CHAMPS:
                if champ not in d:
                    raise ValueError(f"cotation incomplete : champ {champ} absent dans {sorted(d)}")
            cotations.append(
                CotationSpot(
                    str(d["symbol"]),
                    float(d["bidPrice"]),
                    float(d["bidQty"]),
                    float(d["askPrice"]),
                    float(d["askQty"]),
                    t_requete,
                    t_recu,
                    t_mono,
                    self.source,
                )
            )
        return cotations
