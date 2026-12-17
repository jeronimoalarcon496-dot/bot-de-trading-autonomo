"""Descarga de precios diarios (Yahoo Finance para backtest, Alpaca para el bot en vivo)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd

FIELDS = ["open", "high", "low", "close"]


def from_yahoo(symbols: list[str], start: str, end: str | None = None) -> dict[str, pd.DataFrame]:
    import yfinance as yf

    raw = yf.download(symbols, start=start, end=end, auto_adjust=True, progress=False, group_by="column")
    if raw.empty:
        raise RuntimeError("Yahoo Finance no devolvió datos (¿sin conexión?).")
    out = {f: raw[f.capitalize()].copy() for f in FIELDS}
    for f in FIELDS:
        out[f].index = pd.to_datetime(out[f].index).tz_localize(None)
    return out


def from_alpaca(symbols: list[str], days: int, api_key: str, api_secret: str, feed: str = "iex") -> dict[str, pd.DataFrame]:
    from alpaca.data.enums import Adjustment, DataFeed
    from alpaca.data.historical import StockHistoricalDataClient
    from alpaca.data.requests import StockBarsRequest
    from alpaca.data.timeframe import TimeFrame

    client = StockHistoricalDataClient(api_key, api_secret)
    req = StockBarsRequest(
        symbol_or_symbols=symbols,
        timeframe=TimeFrame.Day,
        start=datetime.now(timezone.utc) - timedelta(days=int(days * 1.5) + 10),
        adjustment=Adjustment.ALL,
        feed=DataFeed(feed),
    )
    df = client.get_stock_bars(req).df.reset_index()
    df["timestamp"] = pd.to_datetime(df["timestamp"]).dt.tz_convert("America/New_York").dt.normalize().dt.tz_localize(None)
    return {f: df.pivot(index="timestamp", columns="symbol", values=f).sort_index() for f in FIELDS}
