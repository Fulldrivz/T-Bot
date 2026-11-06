"""Indicateurs causaux sur barres completes; un trou reinitialise l'amorcage."""

import numpy as np
import pandas as pd


def lissage(serie: pd.Series, periode: int, alpha: float) -> pd.Series:
    if periode < 1 or not 0 < alpha <= 1:
        raise ValueError("periode ou alpha invalide")
    resultat = np.full(len(serie), np.nan)
    compte, somme, moyenne = 0, 0.0, np.nan
    for i, valeur in enumerate(serie.to_numpy(dtype=float)):
        if not np.isfinite(valeur):
            compte, somme, moyenne = 0, 0.0, np.nan
            continue
        if compte < periode:
            compte += 1
            somme += valeur
            if compte == periode:
                moyenne = somme / periode
        else:
            moyenne += alpha * (valeur - moyenne)
        resultat[i] = moyenne
    return pd.Series(resultat, index=serie.index)


def rsi(close: pd.Series, periode: int = 14) -> pd.Series:
    variation = close.diff()
    gain = lissage(variation.clip(lower=0), periode, 1 / periode)
    perte = lissage((-variation).clip(lower=0), periode, 1 / periode)
    total = gain + perte
    return (100 * gain / total).mask(total == 0, 50.0)


def atr(barres: pd.DataFrame, periode: int = 14) -> pd.Series:
    precedent = barres.close.shift(1)
    vrai = pd.concat(
        [barres.high - barres.low, (barres.high - precedent).abs(), (barres.low - precedent).abs()],
        axis=1,
    ).max(axis=1, skipna=False)
    return lissage(vrai, periode, 1 / periode)


def ema(close: pd.Series, periode: int = 200) -> pd.Series:
    return lissage(close, periode, 2 / (periode + 1))


def retracement(barres: pd.DataFrame) -> float:
    """Jambe montante dans les 168 dernieres heures CLOSES, sans pivot futur."""
    f = barres.iloc[-168:]
    if len(f) != 168 or not np.isfinite(f[["high", "low", "close"]].to_numpy()).all():
        return float("nan")
    bas = int(np.argmin(f.low.to_numpy()))
    haut = int(np.argmax(f.high.to_numpy()))
    amplitude = float(f.high.iloc[haut] - f.low.iloc[bas])
    if bas >= haut or amplitude <= 0:
        return float("nan")
    return float((f.high.iloc[haut] - f.close.iloc[-1]) / amplitude)
