"""Indicadores técnicos vectorizados (cada columna es una acción, cada fila un día)."""
from __future__ import annotations

import numpy as np
import pandas as pd


def sma(close: pd.DataFrame, n: int) -> pd.DataFrame:
    return close.rolling(n, min_periods=n).mean()


def rsi(close: pd.DataFrame, n: int = 14) -> pd.DataFrame:
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / n, min_periods=n, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / n, min_periods=n, adjust=False).mean()
    rs = gain / loss.replace(0, float("nan"))
    return (100 - 100 / (1 + rs)).fillna(100.0).where(gain.notna())


def atr(high: pd.DataFrame, low: pd.DataFrame, close: pd.DataFrame, n: int = 20) -> pd.DataFrame:
    prev = close.shift(1)
    tr = np.fmax(np.fmax(high - low, (high - prev).abs()), (low - prev).abs())
    return tr.ewm(alpha=1 / n, min_periods=n, adjust=False).mean()


def momentum(close: pd.DataFrame, lookback: int, skip: int) -> pd.DataFrame:
    """Rentabilidad de t-lookback a t-skip, dividida por la volatilidad (momentum ajustado a riesgo)."""
    ret = close.shift(skip) / close.shift(lookback) - 1
    vol = close.pct_change().rolling(lookback, min_periods=lookback).std() * (252 ** 0.5)
    return ret / vol
