"""Limiteur de debit explicite, exprime dans l'unite que Binance compte : le poids.

Pourquoi une classe et pas la latence du reseau
-----------------------------------------------
Avant ce module, la seule borne du systeme etait `time.sleep(pause_s)` et la
latence du jour : une borne accidentelle, qui disparaissait des que le reseau
devenait rapide ou que la requete echouait (30 appels en erreur passaient en
0,030 s, soit 986 req/s). Le plafond doit etre une PROPRIETE DU CODE, verifiable
sans reseau, partagee par tous les threads.

Le budget assume (decision A)
-----------------------------
  budget Binance             6000 unites de poids / minute / IP, partage entre
                             toutes les applications de l'IP (compteur mesure a
                             67 avant la moindre de nos requetes)
  fraction assumee           25 %
  budget T-Bot               1500 unites / minute
  cout d'une requete klines  2 unites (limit=1000)
  plafond en requetes        1500 / 2 = 750 requetes / minute = 12,5 req/s
  debit attendu              5 threads x ~1 req/s = ~5 req/s

Le limiteur ne mordra donc jamais en regime nominal : c'est voulu. Il est une
assurance contre un futur ou la latence tombe, ou la concurrence monte, ou un
endpoint change de tarif — pas un regulateur du fonctionnement courant.
"""

import threading
import time
from collections import deque

BUDGET_TOTAL_BINANCE = 6000
"""Unites de poids par minute et par IP, tous consommateurs confondus."""

FRACTION_ASSUMEE = 0.25
"""Part du budget d'IP que T-Bot s'autorise (decision A)."""

BUDGET_ASSUME_PAR_MINUTE = int(BUDGET_TOTAL_BINANCE * FRACTION_ASSUMEE)

POIDS_KLINES = 2
"""/api/v3/klines avec limit=1000."""

POIDS_BOOK_TICKER = 4
"""/api/v3/ticker/bookTicker avec une liste de symboles (SP12 : meilleur bid/ask
des paires utiles au poste, sans horodatage de marche)."""

POIDS_EXCHANGE_INFO = 20
"""/api/v3/exchangeInfo sans filtre. Le cout est porte par l'appelant, jamais
suppose uniforme : deux endpoints n'ont pas le meme tarif."""

FRACTION_FREINAGE = 0.5
"""Fraction du budget TOTAL au-dela de laquelle le limiteur se freine seul.

Justification du 50 % : notre part assumee est de 25 %. Si le compteur d'IP
depasse 3000, les autres consommateurs en prennent plus du double de ce qu'on
leur supposait, et les 3000 unites restantes ne couvrent que deux minutes de
notre propre plafond. Freiner la — plutot qu'a 5900 — laisse une marge reelle
avant le 429, au lieu d'attendre l'avertissement pour reagir.
"""

SEUIL_FREINAGE_POIDS = int(BUDGET_TOTAL_BINANCE * FRACTION_FREINAGE)


class LimiteurDePoids:
    """Fenetre glissante en unites de poids, partageable entre threads.

    `reserver` bloque l'appelant tant que la fenetre est pleine, et rend le
    temps effectivement attendu. Aucun appel ne passe hors budget : la reserve
    est inscrite sous verrou, l'attente se fait verrou relache.
    """

    def __init__(
        self,
        budget_par_minute: int = BUDGET_ASSUME_PAR_MINUTE,
        fenetre_s: float = 60.0,
        seuil_freinage: int = SEUIL_FREINAGE_POIDS,
        horloge=time.monotonic,
        attendre=time.sleep,
    ):
        self._budget = budget_par_minute
        self._fenetre_s = fenetre_s
        self._seuil_freinage = seuil_freinage
        self._horloge = horloge
        self._attendre = attendre
        self._verrou = threading.Lock()
        self._entrees: deque[tuple[float, int]] = deque()
        self._consomme = 0
        self._poids_binance: int | None = None

    def signaler_poids_binance(self, poids: int | None) -> None:
        """Enregistre le X-MBX-USED-WEIGHT-1M lu sur une reponse.

        None signifie « pas de mesure », jamais « zero » : une absence ne
        relache pas un freinage deja declenche.
        """
        if poids is None:
            return
        self._poids_binance = poids

    def budget_effectif(self) -> int:
        """Budget applique maintenant, freinage compris."""
        mesure = self._poids_binance
        if mesure is not None and mesure >= self._seuil_freinage:
            return self._budget // 2
        return self._budget

    def _purger(self, maintenant: float) -> None:
        limite = maintenant - self._fenetre_s
        while self._entrees and self._entrees[0][0] <= limite:
            _, poids = self._entrees.popleft()
            self._consomme -= poids

    def _delai_de_liberation(self, maintenant: float, manque: int) -> float:
        """Instant ou assez de poids sera retombe hors de la fenetre."""
        libere = 0
        for instant, poids in self._entrees:
            libere += poids
            if libere >= manque:
                return max(0.0, instant + self._fenetre_s - maintenant)
        # Inatteignable : `reserver` refuse deja un poids superieur au budget.
        return self._fenetre_s

    def reserver(self, poids: int) -> float:
        """Bloque jusqu'a ce que `poids` unites tiennent dans la fenetre.

        Renvoie le temps total attendu, en secondes (0.0 si le budget etait
        libre). Un poids superieur au budget est refuse plutot que d'attendre
        pour toujours — un blocage infini serait une panne silencieuse.
        """
        if poids <= 0:
            raise ValueError(f"poids invalide : {poids}, une requete coute au moins 1 unite")
        attendu = 0.0
        while True:
            with self._verrou:
                maintenant = self._horloge()
                self._purger(maintenant)
                budget = self.budget_effectif()
                if poids > budget:
                    raise ValueError(
                        f"poids {poids} superieur au budget effectif {budget} "
                        f"unites/{self._fenetre_s:.0f}s : la requete ne passerait jamais"
                    )
                if self._consomme + poids <= budget:
                    self._entrees.append((maintenant, poids))
                    self._consomme += poids
                    return attendu
                delai = self._delai_de_liberation(maintenant, self._consomme + poids - budget)
            self._attendre(delai)
            attendu += delai


LIMITEUR_PARTAGE = LimiteurDePoids()
"""Limiteur par defaut de tout `BinanceClient`.

Le budget Binance se compte par IP : le partager a l'echelle du processus est
l'approximation la plus proche disponible en local. Un client construit sans
limiteur explicite rejoint donc ce compteur, plutot que de s'en creer un
prive — le defaut est sur, l'isolement est ce qui doit etre demande.
"""
