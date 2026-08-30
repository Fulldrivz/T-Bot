"""Selection de l'univers de recherche.

Biais de survie assume et declare (spec §5.6) : l'univers est constitue de
paires actuellement cotees. Il est neutralise par construction du critere,
puisque le benchmark buy-and-hold est calcule sur le MEME univers.
"""

SUFFIXES_LEVIER = ("UPUSDT", "DOWNUSDT", "BULLUSDT", "BEARUSDT")
STABLES = frozenset({
    "USDCUSDT", "FDUSDUSDT", "TUSDUSDT", "BUSDUSDT", "DAIUSDT",
    "USDPUSDT", "EURUSDT", "AEURUSDT",
})
ANCRES = ("BTCUSDT", "ETHUSDT")


def selectionner_univers(client, taille: int = 60) -> list[str]:
    """Renvoie la liste des symboles retenus, ancres BTC/ETH incluses."""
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

    retenus = [a for a in ANCRES if a in eligibles]
    if taille < len(retenus):
        raise ValueError(
            f"taille={taille} est inferieure au nombre d'ancres obligatoires "
            f"({len(retenus)} : {retenus}). BTC sert de benchmark obligatoire (spec 7.3)."
        )
    for s in eligibles:
        if len(retenus) >= taille:
            break
        if s not in retenus:
            retenus.append(s)
    return retenus[:taille]
