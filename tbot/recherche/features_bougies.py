"""Geometrie et contexte des bougies closes; aucune cible future ici."""

import numpy as np
import pandas as pd

from tbot.recherche.indicateurs import atr, ema, rsi

CONTEXTE = (
    "ret_1h",
    "ret_3h",
    "ret_6h",
    "ret_24h",
    "vol_24h",
    "atr_pct",
    "rsi14",
    "ecart_ema24",
    "ecart_ema200",
    "volume24",
)


def _contexte(h):
    close = h.close
    x = pd.DataFrame(index=h.index)
    for n in (1, 3, 6, 24):
        x[f"ret_{n}h"] = close.pct_change(n, fill_method=None)
    x["vol_24h"] = x.ret_1h.rolling(24).std()
    x["atr_pct"] = atr(h) / close
    x["rsi14"] = rsi(close)
    for n in (24, 200):
        x[f"ecart_ema{n}"] = close / ema(close, n) - 1
    x["volume24"] = h.volume / h.volume.shift(1).rolling(24).mean()
    return x


def _geometrie(h):
    amplitude = h.high - h.low
    denominateur = amplitude.where(amplitude > 0)
    corps = h.close - h.open
    haut = h.high - h[["open", "close"]].max(axis=1, skipna=False)
    bas = h[["open", "close"]].min(axis=1, skipna=False) - h.low
    g = pd.DataFrame(
        {
            "corps": corps / denominateur,
            "meche_haute": haut / denominateur,
            "meche_basse": bas / denominateur,
            "cloture_relative": (h.close - h.low) / denominateur,
            "amplitude_atr": amplitude / atr(h).shift(1),
            "plate": (amplitude == 0).astype(float).where(amplitude.notna()),
        }
    )
    # Convention geometrique pour une bougie plate, jamais pour une bougie absente.
    g.loc[amplitude == 0, ["corps", "meche_haute", "meche_basse"]] = 0.0
    g.loc[amplitude == 0, "cloture_relative"] = 0.5
    return g


def _structure(h):
    a = atr(h).shift(1)
    precedent_valide = h[["high", "low"]].notna().all(axis=1)
    deux_valides = precedent_valide & precedent_valide.shift(1, fill_value=False)
    return pd.DataFrame(
        {
            "distance_haut24": (h.close - h.high.shift(1).rolling(24).max()) / a,
            "distance_bas24": (h.close - h.low.shift(1).rolling(24).min()) / a,
            "compression3": (h.high - h.low).shift(1).rolling(3).mean() / a,
            "incluse": ((h.high < h.high.shift(1)) & (h.low > h.low.shift(1)))
            .astype(float)
            .where(deux_valides),
            "englobante": ((h.high > h.high.shift(1)) & (h.low < h.low.shift(1)))
            .astype(float)
            .where(deux_valides),
            "volume1": h.volume / h.volume.shift(1),
            "volume168": h.volume / h.volume.shift(1).rolling(168).mean(),
        }
    )


def caracteristiques(h: pd.DataFrame) -> pd.DataFrame:
    if not isinstance(h.index, pd.DatetimeIndex) or h.index.tz is None:
        raise ValueError("index horaire avec timezone requis")
    if not h.index.is_unique or not h.index.is_monotonic_increasing:
        raise ValueError("index non ordonne ou duplique")
    if len(h) > 1 and not (h.index.to_series().diff().iloc[1:] == pd.Timedelta(hours=1)).all():
        raise ValueError("les heures absentes doivent etre materialisees")
    geo = _geometrie(h)
    blocs = [_contexte(h), _structure(h)]
    for retard in range(3):
        blocs.append(geo.shift(retard).add_suffix(f"_j{retard}"))
    x = pd.concat(blocs, axis=1).replace([np.inf, -np.inf], np.nan)
    x.index = x.index + pd.Timedelta(hours=1)
    x.index.name = "decision"
    return x


def motifs(h: pd.DataFrame) -> pd.DataFrame:
    g = _geometrie(h)
    volume = h.volume / h.volume.shift(1).rolling(24).mean()
    r3 = h.close.pct_change(3, fill_method=None)
    haut24, bas24 = h.high.shift(1).rolling(24).max(), h.low.shift(1).rolling(24).min()
    compression = (h.high - h.low).shift(1).rolling(3).mean() / atr(h).shift(1)
    vert, rouge = h.close > h.open, h.close < h.open
    out = {
        "rejet_bas": (g.meche_basse >= 0.6)
        & (g.meche_haute <= 0.15)
        & (g.cloture_relative >= 0.75)
        & (r3 < 0),
        "rejet_haut": (g.meche_haute >= 0.6)
        & (g.meche_basse <= 0.15)
        & (g.cloture_relative <= 0.25)
        & (r3 > 0),
        "avalement_haussier": vert
        & rouge.shift(1, fill_value=False)
        & (h.close >= h.open.shift(1))
        & (h.open <= h.close.shift(1)),
        "avalement_baissier": rouge
        & vert.shift(1, fill_value=False)
        & (h.close <= h.open.shift(1))
        & (h.open >= h.close.shift(1)),
        "cassure_haute_volume": (h.close > haut24) & (volume >= 1.5),
        "cassure_basse_volume": (h.close < bas24) & (volume >= 1.5),
        "fausse_cassure_basse": (h.low < bas24)
        & (h.close > bas24)
        & (g.cloture_relative >= 0.6)
        & (volume >= 1.5),
        "fausse_cassure_haute": (h.high > haut24)
        & (h.close < haut24)
        & (g.cloture_relative <= 0.4)
        & (volume >= 1.5),
        "compression_sortie_haute": (compression < 0.6)
        & (volume >= 1.5)
        & (h.close > h.high.shift(1).rolling(3).max()),
        "compression_sortie_basse": (compression < 0.6)
        & (volume >= 1.5)
        & (h.close < h.low.shift(1).rolling(3).min()),
    }
    m = pd.DataFrame(out)
    m.index = m.index + pd.Timedelta(hours=1)
    return m
