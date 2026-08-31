"""Selection de l'univers de recherche.

Biais de survie assume et declare (spec §5.6) : l'univers est constitue de
paires actuellement cotees. Il est neutralise par construction du critere,
puisque le benchmark buy-and-hold est calcule sur le MEME univers.
"""

from tbot.data.binance_client import ParseRejected
from tbot.validation.folds import JOUR_MS

SUFFIXES_LEVIER = ("UPUSDT", "DOWNUSDT", "BULLUSDT", "BEARUSDT")
STABLES = frozenset({
    "USDCUSDT", "FDUSDUSDT", "TUSDUSDT", "BUSDUSDT", "DAIUSDT",
    "USDPUSDT", "EURUSDT", "AEURUSDT",
})
ANCRES = ("BTCUSDT", "ETHUSDT")

TOLERANCE_ANCIENNETE_MS = 24 * 60 * 60 * 1000
"""Ecart maximal accepte entre `debut_ms` et la premiere bougie servie : 24 h.

Trois faits fixent cette valeur :
  - /api/v3/klines rend la premiere bougie d'open_time >= startTime. Pour une
    paire deja cotee, l'ecart vaut au plus un intervalle (60 s), le temps
    d'aligner un `debut_ms` quelconque sur la minute.
  - Une interruption de cotation (maintenance, migration de symbole) tombant
    pile sur `debut_ms` decalerait cette premiere bougie de quelques heures
    sans que la paire manque d'historique : 24 h absorbent ce cas.
  - La marge reste negligeable devant le seuil qu'elle protege : 1 jour sur
    les 540 exiges, soit 0,19 %. Une paire refusee ici a donc moins de 539
    jours d'historique et serait de toute facon ecartee apres telechargement.
"""

MOTIF_PAYLOAD_VIDE = "[payload_vide]"
"""Prefixe emis par BinanceClient._rejeter quand l'API rend une liste vide."""


def _candidats_eligibles(client) -> list[str]:
    """Symboles cotes, hors stablecoins et hors tokens a levier, tries."""
    bruts = client.get_exchange_symbols(quote="USDT")
    if not bruts:
        raise ValueError("aucun symbole USDT renvoye par l'exchange")

    eligibles = [
        s for s in bruts
        if s not in STABLES and not s.endswith(SUFFIXES_LEVIER)
    ]
    if not eligibles:
        raise ValueError(
            f"aucun symbole eligible parmi {len(bruts)} symboles : "
            "tout a ete filtre par les exclusions stablecoins/levier"
        )
    return eligibles


def _ancres_obligatoires(eligibles: list[str], taille: int) -> list[str]:
    retenus = [a for a in ANCRES if a in eligibles]
    if taille < len(retenus):
        raise ValueError(
            f"taille={taille} est inferieure au nombre d'ancres obligatoires "
            f"({len(retenus)} : {retenus}). BTC sert de benchmark obligatoire (spec 7.3)."
        )
    return retenus


def selectionner_univers(client, taille: int = 60) -> list[str]:
    """Renvoie la liste des symboles retenus, ancres BTC/ETH incluses.

    Selection alphabetique, sans critere d'anciennete : reserve aux usages ou
    l'historique n'importe pas. Pour un telechargement, voir
    `selectionner_univers_avec_historique`.
    """
    eligibles = _candidats_eligibles(client)
    retenus = _ancres_obligatoires(eligibles, taille)
    for s in eligibles:
        if len(retenus) >= taille:
            break
        if s not in retenus:
            retenus.append(s)
    return retenus[:taille]


def a_assez_d_historique(client, symbole: str, debut_ms: int) -> bool:
    """Vrai si le symbole cotait deja a debut_ms.

    Une seule requete par candidat (limit=1) au lieu des ~1000 que couterait
    le telechargement complet d'une paire qu'on ecarterait ensuite.

    L'API rend la premiere bougie DISPONIBLE a partir de startTime : une paire
    listee recemment rend donc une bougie bien posterieure a debut_ms, et une
    paire jamais cotee a cette date rend une reponse vide. Les deux signaux
    valent anciennete insuffisante.
    """
    try:
        bougies = client.get_klines(symbole, "1m", debut_ms, limit=1)
    except ParseRejected as rejet:
        if MOTIF_PAYLOAD_VIDE not in str(rejet):
            # Schema inattendu, valeur illisible : anomalie de parsing, pas une
            # paire recente. Elle remonte telle quelle.
            raise
        return False
    if not bougies:
        return False
    return bougies[0].open_time_ms - debut_ms <= TOLERANCE_ANCIENNETE_MS


def _verifier_ancres(client, retenus: list[str], debut_ms: int) -> None:
    """Une ancre sans historique suffisant est une anomalie, pas un filtre."""
    for ancre in retenus:
        if not a_assez_d_historique(client, ancre, debut_ms):
            raise ValueError(
                f"{ancre} n'a pas d'historique a partir de {debut_ms} : "
                "les ancres BTC/ETH sont les benchmarks obligatoires (spec 7.3), "
                "leur absence est une anomalie de l'exchange, pas un motif d'exclusion"
            )


def selectionner_univers_avec_historique(
    client, debut_ms: int, taille: int = 60, journal=print
) -> list[str]:
    """Univers pre-filtre sur l'anciennete, une requete par candidat examine.

    Le filtre applique apres telechargement faisait payer ~1000 requetes par
    paire jetee ; il en coute ici une seule, et le balayage s'arrete des que
    `taille` paires eligibles sont reunies.
    """
    eligibles = _candidats_eligibles(client)
    absentes = [a for a in ANCRES if a not in eligibles]
    if absentes:
        raise ValueError(
            f"ancres absentes de l'univers eligible : {absentes}. BTC et ETH sont les "
            "benchmarks obligatoires (spec 7.3) ; leur absence est une anomalie de "
            "l'exchange, pas un motif de construire l'univers sans elles."
        )
    retenus = _ancres_obligatoires(eligibles, taille)
    _verifier_ancres(client, retenus, debut_ms)

    examines = 0
    ecartes = 0
    for symbole in eligibles:
        if len(retenus) >= taille:
            break
        if symbole in retenus:
            continue
        examines += 1
        if a_assez_d_historique(client, symbole, debut_ms):
            retenus.append(symbole)
        else:
            ecartes += 1
    journal(
        f"pre-filtre anciennete : {examines} candidats examines, "
        f"{ecartes} ecartes, {len(retenus)} retenus"
    )
    if len(retenus) < taille:
        raise ValueError(
            f"anciennete insuffisante : {len(retenus)} paires retenues sur {taille} "
            f"demandees apres examen de {examines} candidats sur {len(eligibles)} "
            "eligibles. Un univers incomplet fausserait toute comparaison."
        )
    return retenus


PLANCHER_VOL_PCT_H = 0.20
"""Volatilite horaire minimale, calculee DANS LE TRAIN du fold.

Le seuil initial de 0,15 %/h etait inerte : le minimum mesure sur un actif reel
est 0,481 %/h (BTC) sur l'ensemble, et 0,331 %/h sur la pire fenetre de train.
A 0,20 %/h il ecarte les stablecoins sans effleurer un actif reel, et il ne
depend d'aucune liste ecrite a la main — USD1USDT est 6e par volume et n'y figure pas.
"""

FENETRE_VOLUME_JOURS = 30
"""Le classement porte sur les 30 derniers jours du train, jamais au-dela."""


def univers_du_fold(
    volume_store,
    volatilites: dict[str, float],
    fold,
    candidats: list[str],
    taille: int = 60,
    plancher_vol_pct_h: float = PLANCHER_VOL_PCT_H,
) -> list[str]:
    """Univers du fold : les `taille` plus liquides du TRAIN, au-dessus du plancher.

    Aucune information posterieure a `fold.train_fin_ms` n'entre ici. Trier par
    la liquidite d'aujourd'hui vaut +15,3 %/an d'information du futur (mesure :
    ex-ante -8,086 %/mois contre post-hoc -6,893 %/mois, t = 1,99).
    """
    debut = fold.train_fin_ms - FENETRE_VOLUME_JOURS * JOUR_MS
    classables: list[tuple[float, str]] = []
    for pair in candidats:
        if volatilites.get(pair, 0.0) < plancher_vol_pct_h:
            continue
        try:
            classables.append((volume_store.moyenne_sur(pair, debut, fold.train_fin_ms), pair))
        except (ValueError, FileNotFoundError):
            # Pas de volume sur la fenetre du train : la paire n'est pas
            # classable a cet instant. Ce n'est pas un zero, c'est une absence.
            continue
    if not classables:
        raise ValueError(
            f"aucune paire classable au fold {fold.index} parmi {len(candidats)} candidats"
        )
    classables.sort(key=lambda x: -x[0])
    return [pair for _, pair in classables[:taille]]
