"""Magasin en colonnes numpy : le prealable au regime portefeuille.

La spec S2.2 retient le regime PORTEFEUILLE (K = 3 a 5 positions simultanees
toutes paires confondues). Simuler un portefeuille exige toutes les paires en
pas de temps synchronise : on ne peut pas decider d'ouvrir sur ETH sans savoir
combien de positions sont deja ouvertes ailleurs.

Or l'univers entier en objets `Candle` ne tient pas en memoire. MESURE sur une
paire reelle de 895 284 bougies : 38 Mo en colonnes contre 216 Mo en objets
(x5,7 en pic d'allocation, x4,9 en memoire retenue), et 0,20 s contre 12,79 s
(x63,6 — 98,4 % du cout de chargement est la materialisation des `Candle`).
Extrapole a 72 paires : ~2,8 Go en colonnes contre ~15,5 Go en objets. Ce n'est
pas une optimisation, c'est ce qui rend le regime retenu realisable.

Trois regles fail-closed y sont gelees :
  - une paire qui ne cote pas a un horodatage est ABSENTE du dictionnaire de
    `prix_a`, jamais a zero : on ne peut pas y ouvrir de position, et un zero
    la ferait passer pour un prix ;
  - une vue demandee sur une paire absente leve, elle ne rend pas une serie
    vide qu'un appelant pourrait sommer sans s'en apercevoir ;
  - toute tranche rendue est en LECTURE SEULE. Elle partage le buffer du
    marche : ecrivable, une affectation d'une strategie corromprait les prix
    de toutes les paires et de tous les folds suivants.
"""

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

ABSENT = -1
"""Marqueur d'absence dans la table d'indices : cette paire ne cote pas ici."""


class FenetreVide(ValueError):
    """Aucune bougie dans la fenetre demandee.

    Exception DEDIEE, et non un `ValueError` nu : l'appelant qui traite une
    paire non cotee sur une fenetre (elle n'est alors pas classable) doit
    pouvoir le faire sans attraper au passage un desalignement de colonnes,
    qui est un bug et non une condition de marche.
    """

OUVERTURE, HAUT, BAS, CLOTURE = 0, 1, 2, 3
"""Positions dans le quadruplet rendu par `MarcheAligne.prix_a`."""


@dataclass(frozen=True, slots=True)
class PaireColonnes:
    """Une paire en six colonnes alignees. Aucun objet par bougie.

    Les six tableaux ont exactement la meme longueur : l'indice i designe la
    meme bougie dans tous. Une tranche `[a:b]` de chacun reste une VUE numpy,
    donc borner une serie ne recopie rien.
    """

    pair: str
    open_time_ms: np.ndarray
    open: np.ndarray
    high: np.ndarray
    low: np.ndarray
    close: np.ndarray
    volume: np.ndarray

    def __post_init__(self) -> None:
        tailles = {a.size for a in self.tableaux()}
        if len(tailles) != 1:
            raise ValueError(
                f"colonnes desalignees pour {self.pair!r} : tailles {sorted(tailles)} — "
                "l'indice i doit designer la meme bougie dans les six colonnes"
            )
        if self.open_time_ms.size == 0:
            raise FenetreVide(
                f"aucune bougie pour {self.pair!r} sur cette fenetre — une serie vide "
                "n'est pas une serie de zeros, et rien ne s'y valorise"
            )

    def tableaux(self) -> tuple[np.ndarray, ...]:
        return (self.open_time_ms, self.open, self.high, self.low, self.close, self.volume)

    def __len__(self) -> int:
        return int(self.open_time_ms.size)


def charger(racine: Path, pair: str) -> PaireColonnes:
    """Lit une paire en colonnes numpy, sans materialiser un seul Candle.

    La materialisation represente 95 % du cout de chargement (1,211 s sur 1,28 s)
    et un facteur 10,9 en memoire. Le regime portefeuille exige 60 paires
    simultanement : en objets ce serait 32 Go, en colonnes ~3 Go.
    """
    chemin = Path(racine) / f"{pair.replace('/', '_')}.parquet"
    if not chemin.exists():
        raise FileNotFoundError(f"aucune donnee stockee pour {pair!r} ({chemin})")
    df = pd.read_parquet(chemin).sort_values("open_time_ms")
    return PaireColonnes(
        pair=pair,
        open_time_ms=df["open_time_ms"].to_numpy(dtype=np.int64),
        open=df["open"].to_numpy(dtype=np.float64),
        high=df["high"].to_numpy(dtype=np.float64),
        low=df["low"].to_numpy(dtype=np.float64),
        close=df["close"].to_numpy(dtype=np.float64),
        volume=df["volume"].to_numpy(dtype=np.float64),
    )


def fenetre(paire_colonnes: PaireColonnes, debut_ms: int, fin_ms: int) -> PaireColonnes:
    """Sous-serie [debut_ms, fin_ms), borne superieure exclue.

    Les six colonnes sont des VUES numpy sur les tableaux d'origine : borner
    une paire au train ou au test d'un fold ne recopie pas ses 500 000 bougies.
    """
    if fin_ms <= debut_ms:
        raise ValueError(f"fenetre vide : debut_ms={debut_ms} >= fin_ms={fin_ms}")
    t = paire_colonnes.open_time_ms
    debut = int(np.searchsorted(t, debut_ms, side="left"))
    fin = int(np.searchsorted(t, fin_ms, side="left"))
    return _tranche(paire_colonnes, debut, fin)


def dernieres(colonnes: "PaireColonnes", n: int) -> "PaireColonnes":
    """Les `n` DERNIERES bougies, en vues numpy — aucune recopie.

    Sert a BORNER le passe qu'une strategie peut lire. Rendue telle quelle si la
    serie est deja plus courte : borner ne complete jamais.
    """
    if n <= 0:
        raise ValueError(f"n doit etre strictement positif, recu {n}")
    taille = len(colonnes)
    if taille <= n:
        return colonnes
    return _tranche(colonnes, taille - n, taille)


def _borner(tableau: np.ndarray, debut: int, fin: int) -> np.ndarray:
    """Tranche numpy en LECTURE SEULE : une vue, jamais une recopie.

    `writeable = False` sur la vue, pas sur le tableau source : le magasin
    reste modifiable par son proprietaire, et le gain memoire — la raison
    d'etre du module — est intact.
    """
    vue = tableau[debut:fin]
    vue.flags.writeable = False
    return vue


def _tranche(c: PaireColonnes, debut: int, fin: int) -> PaireColonnes:
    return PaireColonnes(c.pair, *(_borner(a, debut, fin) for a in c.tableaux()))


class MarcheAligne:
    """Toutes les paires sur un axe temporel commun, en pas synchronise.

    L'axe est l'union triee des horodatages de toutes les paires. Pour chaque
    paire, une table d'indices vers ses propres colonnes, valant `ABSENT` la
    ou elle ne cote pas — jamais un indice de repli, qui ferait valoriser une
    position sur le prix d'une autre minute.
    """

    def __init__(self, paires: dict[str, PaireColonnes]):
        if not paires:
            raise ValueError("un marche aligne sans aucune paire n'a pas d'axe temporel")
        self._paires = dict(paires)
        self._axe = np.unique(
            np.concatenate([c.open_time_ms for c in self._paires.values()])
        )
        self._indices = {nom: self._projeter(c) for nom, c in self._paires.items()}

    def _projeter(self, colonnes: PaireColonnes) -> np.ndarray:
        """Indice de chaque horodatage de l'axe dans les colonnes de la paire."""
        positions = np.searchsorted(colonnes.open_time_ms, self._axe)
        positions = np.clip(positions, 0, colonnes.open_time_ms.size - 1)
        present = colonnes.open_time_ms[positions] == self._axe
        return np.where(present, positions, ABSENT)

    def horodatages(self) -> np.ndarray:
        """L'axe temporel commun, trie et sans doublon."""
        return self._axe

    def paires(self) -> list[str]:
        return sorted(self._paires)

    def _verifier(self, indice: int) -> None:
        if not 0 <= indice < self._axe.size:
            raise IndexError(f"pas {indice} hors de l'axe de {self._axe.size} horodatages")

    def _prix(self, indice: int, vivantes_seules: bool) -> dict[str, tuple[float, ...]]:
        self._verifier(indice)
        prix: dict[str, tuple[float, float, float, float]] = {}
        for nom, table in self._indices.items():
            j = int(table[indice])
            if j == ABSENT:
                continue
            c = self._paires[nom]
            if vivantes_seules and float(c.volume[j]) <= 0.0:
                continue
            prix[nom] = (float(c.open[j]), float(c.high[j]), float(c.low[j]), float(c.close[j]))
        return prix

    def prix_a(self, indice: int) -> dict[str, tuple[float, float, float, float]]:
        """(open, high, low, close) de chaque paire QUI COTE a ce pas.

        Une paire absente n'apparait pas dans le dictionnaire. Elle n'est pas a
        zero : on ne peut ni la valoriser, ni y ouvrir de position a cet instant.

        Une bougie a volume nul EST rendue ici : ce niveau ne connait que
        l'absence de LIGNE. Le contrat S6.2 — une bougie sans transaction est
        une bougie absente — s'oppose par `prix_vivants_a`, que le moteur de
        campagne appelle a sa place.
        """
        return self._prix(indice, vivantes_seules=False)

    def prix_vivants_a(self, indice: int) -> dict[str, tuple[float, float, float, float]]:
        """(open, high, low, close) des paires qui COTENT REELLEMENT a ce pas.

        Spec S6.2 : « une bougie sans transaction est une bougie ABSENTE au sens
        du contrat de `Segment`. Entree ET sortie y sont interdites. » Une bougie
        a volume nul porte un prix REPORTE, qu'aucune contrepartie n'a servi :
        16,73 % des 60,9 M de bougies du magasin en sont, par series allant
        jusqu'a 79 minutes consecutives (BNT 47,44 %, ARK 39,77 %). C'est le
        mecanisme de la position TUT tenue 21,7 jours sans une cotation,
        reproduit a l'echelle de l'heure.

        Elle est donc traitee exactement comme une paire absente : ni fill, ni
        evaluation de barriere, ni mark de sizing a son prix.
        """
        return self._prix(indice, vivantes_seules=True)

    def vue_a(self, pair: str, indice: int) -> PaireColonnes:
        """Les colonnes de `pair` bornees au pas courant INCLUS.

        C'est ce qu'une strategie voit : le passe de la paire, jamais son futur.

        PORTEE EXACTE DE LA GARANTIE — a lire avant de s'y fier :
          - l'acces ACCIDENTEL au futur est impossible. Les six colonnes sont
            tronquees a `indice` : une indexation au-dela leve IndexError, un
            sur-slicing est tronque silencieusement par numpy, et toute
            reduction (`mean`, `max`, `[-1]`, iteration) ne porte que sur le
            passe visible.
          - les vues sont en LECTURE SEULE : une affectation leve. Sans cela,
            elles partagent le buffer du marche et une strategie corromprait
            les prix de toutes les paires et de tous les folds suivants.
          - le futur reste PHYSIQUEMENT dans le meme buffer. Un contournement
            DELIBERE (`vue.close.base`, `np.lib.stride_tricks.as_strided`,
            reactiver `writeable` sur la base) reste possible, comme partout
            en numpy. Il est alors visible en relecture de code, ce qui est le
            niveau de garantie reellement atteignable — et ce serait un
            mensonge fait au harnais, pas un accident.

        Ce docstring ne promet pas davantage : recopier la tranche fermerait le
        contournement mais couterait le gain memoire qui justifie ce module.

        Leve KeyError si la paire ne cote pas a ce pas : rendre une vue
        s'arretant a sa derniere cotation ferait passer un prix perime pour
        le prix courant.
        """
        self._verifier(indice)
        if pair not in self._indices:
            raise KeyError(f"{pair!r} ne fait pas partie de ce marche aligne")
        j = int(self._indices[pair][indice])
        if j == ABSENT:
            raise KeyError(
                f"{pair!r} ne cote pas au pas {indice} ({int(self._axe[indice])}) — "
                "fail-closed : aucune vue n'est rendue sur une paire qui ne cote pas"
            )
        return _tranche(self._paires[pair], 0, j + 1)
