from pathlib import Path

import numpy as np
import pytest

from tbot.data.binance_client import BinanceClient
from tbot.data.colonnes import charger, fenetre
from tbot.data.volume import VolumeStore
from tbot.validation.folds import JOUR_MS
from tbot.validation.marche_du_fold import _VolumeDesColonnes


def test_le_volume_quote_est_lu_a_l_indice_7(monkeypatch):
    """parse_klines ecarte le volume quote : il faut un chemin dedie."""
    client = BinanceClient(pause_s=0.0)
    payload = [
        [1_000, "1.0", "2.0", "0.5", "1.5", "10", 2_000, "1234.5", 7, "0", "0", "0"],
        [2_000, "1.0", "2.0", "0.5", "1.5", "10", 3_000, "6789.0", 7, "0", "0", "0"],
    ]
    monkeypatch.setattr(client, "_get", lambda chemin, params, poids: payload)
    assert client.get_volume_quote_journalier("BTCUSDT", 0) == [
        (1_000, 1234.5),
        (2_000, 6789.0),
    ]


def test_un_payload_mal_forme_est_rejete(monkeypatch):
    from tbot.data.binance_client import ParseRejected

    client = BinanceClient(pause_s=0.0)
    monkeypatch.setattr(client, "_get", lambda chemin, params, poids: [[1, "2"]])
    with pytest.raises(ParseRejected):
        client.get_volume_quote_journalier("BTCUSDT", 0)


def test_le_store_ecrit_et_relit(tmp_path):
    s = VolumeStore(tmp_path)
    s.ecrire("BTC/USDT", [(0, 100.0), (86_400_000, 200.0)])
    assert s.lire("BTC/USDT") == {0: 100.0, 86_400_000: 200.0}


def test_la_moyenne_est_bornee_a_la_fenetre(tmp_path):
    s = VolumeStore(tmp_path)
    s.ecrire("BTC/USDT", [(0, 100.0), (86_400_000, 200.0), (2 * 86_400_000, 900.0)])
    assert s.moyenne_sur("BTC/USDT", 0, 86_400_001) == pytest.approx(150.0)


def test_une_fenetre_sans_donnee_leve(tmp_path):
    """Fail-closed : pas de volume, pas de selection — jamais un zero invente."""
    s = VolumeStore(tmp_path)
    s.ecrire("BTC/USDT", [(0, 100.0)])
    with pytest.raises(ValueError, match="aucun volume"):
        s.moyenne_sur("BTC/USDT", 10 * 86_400_000, 20 * 86_400_000)


# --------------------------------------------------------------------------
# Les DEUX implementations du meme critere, confrontees sur des paires reelles.
# --------------------------------------------------------------------------

RACINE_DEPOT = Path(__file__).resolve().parent.parent.parent
KLINES_REELLES = RACINE_DEPOT / "data" / "klines"

PAIRES_TEMOINS = ("BTC/USDT", "ETH/USDT", "SOL/USDT")
"""Trois paires reelles d'ordres de grandeur de volume differents : un classement
qui coincide par hasard sur deux paires ne coincide pas par hasard sur trois."""


def _volumes_quotidiens(colonnes, debut_ms: int, fin_ms: int) -> list[tuple[int, float]]:
    """Volume quote agrege par jour, tel que `VolumeStore` le recevrait de l'API 1d.

    `VolumeStore` stocke le champ quote de klines journalieres ; le magasin du depot ne
    porte que des bougies 1 minute. On reconstruit donc le meme agregat a partir d'elles,
    ce qui est precisement l'hypothese que `_VolumeDesColonnes` fait en silence.
    """
    m = (colonnes.open_time_ms >= debut_ms) & (colonnes.open_time_ms < fin_ms)
    ts, quote = colonnes.open_time_ms[m], colonnes.volume[m] * colonnes.close[m]
    jours = ts // JOUR_MS
    return [(int(j) * JOUR_MS, float(quote[jours == j].sum())) for j in np.unique(jours)]


@pytest.mark.skipif(not KLINES_REELLES.exists(),
                    reason="magasin reel absent (data/ n'est pas versionne)")
def test_le_proxy_des_colonnes_classe_comme_le_magasin_de_volume(tmp_path):
    """`VolumeStore` est teste mais n'a aucun appelant ; c'est `_VolumeDesColonnes`
    qui classe reellement l'univers, et rien ne le verifiait.

    Les deux ne rendent pas le meme NOMBRE — l'un moyenne par minute, l'autre par
    jour, d'ou un facteur ~1440 — mais ils doivent rendre le meme CLASSEMENT, seul
    usage qu'`univers_du_fold` en fasse. Le rapport doit aussi rester stable d'une
    paire a l'autre : c'est ce qui rend le proxy defendable plutot que fortuit.
    """
    disponibles = [p for p in PAIRES_TEMOINS
                   if (KLINES_REELLES / f"{p.replace('/', '_')}.parquet").exists()]
    if len(disponibles) < 2:
        pytest.skip("moins de deux paires temoins dans le magasin")

    colonnes = {p: charger(KLINES_REELLES, p) for p in disponibles}
    debut = max(int(c.open_time_ms[0]) for c in colonnes.values())
    fin = debut + 30 * JOUR_MS

    store = VolumeStore(tmp_path)
    for pair, c in colonnes.items():
        store.ecrire(pair, _volumes_quotidiens(c, debut, fin))

    par_colonnes = _VolumeDesColonnes({p: fenetre(c, debut, fin) for p, c in colonnes.items()})
    mesures = {
        p: (par_colonnes.moyenne_sur(p, debut, fin), store.moyenne_sur(p, debut, fin))
        for p in disponibles
    }
    classement = lambda i: sorted(mesures, key=lambda p: -mesures[p][i])  # noqa: E731
    assert classement(0) == classement(1), f"classements divergents : {mesures}"

    rapports = [magasin / proxy for proxy, magasin in mesures.values()]
    assert all(r == pytest.approx(rapports[0], rel=0.05) for r in rapports), (
        f"le rapport magasin/proxy varie d'une paire a l'autre : {rapports}")


@pytest.mark.skipif(not KLINES_REELLES.exists(),
                    reason="magasin reel absent (data/ n'est pas versionne)")
def test_les_deux_implementations_refusent_la_meme_fenetre_vide():
    """Meme contrat fail-closed des deux cotes : une paire dont on ne sait rien
    n'est pas une paire a volume nul, elle sort du classement."""
    pair = PAIRES_TEMOINS[0]
    if not (KLINES_REELLES / f"{pair.replace('/', '_')}.parquet").exists():
        pytest.skip(f"{pair} absente du magasin")
    c = charger(KLINES_REELLES, pair)
    debut = int(c.open_time_ms[0])
    proxy = _VolumeDesColonnes({pair: fenetre(c, debut, debut + JOUR_MS)})
    with pytest.raises(ValueError, match="aucun volume"):
        proxy.moyenne_sur(pair, debut - 10 * JOUR_MS, debut - 9 * JOUR_MS)
