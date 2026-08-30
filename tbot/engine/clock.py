"""Vue bornee sur l'historique : le look-ahead n'est pas interdit, il est impossible.

Le legacy faisait `random.shuffle(samples)` avant un split 80/20 sur des ticks
separes de secondes. Sur 235 modules, la discipline avait deja echoue.
"""

from tbot.core.types import Candle


class LookaheadError(Exception):
    """Une strategie a tente de lire une donnee posterieure a l'instant courant."""


class BoundedView:
    """Fenetre en lecture seule sur les bougies jusqu'a `index` inclus."""

    __slots__ = ("_bougies", "_index")

    def __init__(self, bougies: list[Candle], index: int):
        if not 0 <= index < len(bougies):
            raise IndexError(f"index {index} hors de la serie de {len(bougies)} bougies")
        self._bougies = bougies
        self._index = index

    @property
    def now(self) -> Candle:
        return self._bougies[self._index]

    def passe(self, n: int) -> list[Candle]:
        """Les n dernieres bougies, la courante incluse."""
        if n <= 0:
            raise ValueError(f"n doit etre strictement positif, recu {n}")
        debut = max(0, self._index - n + 1)
        return self._bougies[debut : self._index + 1]

    def __len__(self) -> int:
        return self._index + 1

    def __getitem__(self, i: int) -> Candle:
        if i > self._index:
            raise LookaheadError(
                f"lecture de l'index {i} alors que l'instant courant est {self._index} — "
                "le moteur ne donne pas acces aux donnees futures"
            )
        if i < 0:
            reel = self._index + 1 + i
            if reel < 0:
                raise IndexError(f"index {i} hors des {self._index + 1} bougies disponibles")
            return self._bougies[reel]
        return self._bougies[i]

    def __setitem__(self, i: int, valeur: object) -> None:
        raise TypeError("BoundedView est en lecture seule")
