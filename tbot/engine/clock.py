"""Vue bornee sur l'historique : le look-ahead impossible PAR ACCIDENT.

Le systeme precedent melangeait ses echantillons avec random.shuffle() avant un
decoupage 80/20, sur des donnees separees de secondes. La reponse n'est pas
d'interdire de lire le futur, c'est de ne pas le donner.

PORTEE EXACTE DE LA GARANTIE — a lire avant de s'y fier :
  - Aucun attribut ordinaire n'expose la serie : le nom est mangle, donc
    `vue._bougies` n'existe pas.
  - La serie est un tuple : elle ne peut pas etre mutee a travers la vue, et
    aucune fausse bougie ne peut etre injectee dans la serie du moteur.
  - Un contournement DELIBERE reste possible (`vue._BoundedView__serie`), comme
    partout en Python. Il est alors visible en relecture de code, ce qui est le
    niveau de garantie reellement atteignable.

Ce docstring ne promet pas davantage. Un module qui affirme une garantie qu'il
ne tient pas est le defaut, pas le remede.
"""

from collections.abc import Iterator

from tbot.core.types import Candle


class LookaheadError(Exception):
    """Une strategie a tente de lire une donnee posterieure a l'instant courant."""


class BoundedView:
    """Fenetre en lecture seule sur les bougies jusqu'a `index` inclus."""

    __slots__ = ("_BoundedView__serie", "_index")

    def __init__(self, bougies: list[Candle], index: int):
        if not 0 <= index < len(bougies):
            raise IndexError(f"index {index} hors de la serie de {len(bougies)} bougies")
        self.__serie = tuple(bougies)
        self._index = index

    @property
    def now(self) -> Candle:
        return self.__serie[self._index]

    def passe(self, n: int) -> list[Candle]:
        """Les n dernieres bougies, la courante incluse."""
        if n <= 0:
            raise ValueError(f"n doit etre strictement positif, recu {n}")
        debut = max(0, self._index - n + 1)
        return list(self.__serie[debut : self._index + 1])

    def __len__(self) -> int:
        return self._index + 1

    def __getitem__(self, i: int) -> Candle:
        if isinstance(i, slice):
            raise TypeError("BoundedView ne supporte pas le decoupage ; utiliser passe(n)")
        if i > self._index:
            raise LookaheadError(
                f"lecture de l'index {i} alors que l'instant courant est {self._index} — "
                "le moteur ne donne pas acces aux donnees futures"
            )
        if i < 0:
            reel = self._index + 1 + i
            if reel < 0:
                raise IndexError(f"index {i} hors des {self._index + 1} bougies disponibles")
            return self.__serie[reel]
        return self.__serie[i]

    def __iter__(self) -> Iterator[Candle]:
        """Itere sur le passe visible uniquement. Ne leve jamais LookaheadError."""
        return iter(self.__serie[: self._index + 1])

    def __setitem__(self, i: int, valeur: object) -> None:
        raise TypeError("BoundedView est en lecture seule")
