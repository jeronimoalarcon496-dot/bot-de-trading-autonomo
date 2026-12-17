"""Estrategia: momentum con filtro de tendencia, filtro de mercado y stop dinámico por ATR.

Lógica (cada día, con datos de cierre):
  1. Mercado: si SPY está por debajo de su media de 200 días -> no se compra nada y se vende todo.
  2. Ranking: se ordenan las acciones por momentum ajustado a riesgo (6 meses, sin el último mes).
  3. COMPRAR: las mejores del ranking que estén por encima de su media de 100 días,
     con momentum positivo y RSI < 80, hasta llenar `max_positions`.
  4. VENDER una posición si:
       - toca su stop dinámico (máximo cierre desde la compra - 3 x ATR), o
       - cierra por debajo de su media de 100 días, o
       - cae fuera del top `keep_rank` del ranking (solo en días de re-evaluación), o
       - el filtro de mercado se apaga.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from . import indicators as ind
from .config import Config


@dataclass
class Indicators:
    close: pd.DataFrame
    trend: pd.DataFrame
    rsi: pd.DataFrame
    atr: pd.DataFrame
    mom: pd.DataFrame
    regime: pd.Series  # True = mercado alcista


def compute_indicators(ohlc: dict[str, pd.DataFrame], cfg: Config) -> Indicators:
    """`ohlc` = {"open"|"high"|"low"|"close": DataFrame(fechas x símbolos)}; debe incluir el benchmark."""
    close = ohlc["close"]
    bench = close[cfg.benchmark]
    stocks = [s for s in cfg.universe if s in close.columns]
    c = close[stocks]
    return Indicators(
        close=c,
        trend=ind.sma(c, cfg.trend_sma),
        rsi=ind.rsi(c, cfg.rsi_period),
        atr=ind.atr(ohlc["high"][stocks], ohlc["low"][stocks], c, cfg.atr_period),
        mom=ind.momentum(c, cfg.momentum_lookback, cfg.momentum_skip),
        regime=(bench > bench.rolling(cfg.regime_sma, min_periods=cfg.regime_sma).mean()),
    )


@dataclass
class Decision:
    date: pd.Timestamp
    regime_ok: bool
    sells: dict[str, str] = field(default_factory=dict)   # símbolo -> motivo
    buys: list[str] = field(default_factory=list)
    ranking: pd.DataFrame = field(default_factory=pd.DataFrame)


def decide(
    I: Indicators,
    t: pd.Timestamp,
    holdings: dict[str, pd.Timestamp],
    cfg: Config,
    rerank: bool,
    allow_buys: bool = True,
) -> Decision:
    """Decide qué vender y qué comprar en la fecha `t`.

    `holdings` = {símbolo: fecha de entrada} de las posiciones abiertas.
    """
    regime_ok = bool(I.regime.get(t, False))
    d = Decision(date=t, regime_ok=regime_ok)

    row = pd.DataFrame({
        "close": I.close.loc[t], "trend": I.trend.loc[t], "rsi": I.rsi.loc[t],
        "atr": I.atr.loc[t], "mom": I.mom.loc[t],
    }).dropna()
    row = row.sort_values("mom", ascending=False)
    row["rank"] = range(1, len(row) + 1)
    d.ranking = row

    # --- Ventas ---
    for sym, entry in holdings.items():
        if sym not in row.index:
            continue  # sin datos hoy: no se toca
        r = row.loc[sym]
        peak = I.close.loc[entry:t, sym].max()
        stop = peak - cfg.atr_stop_mult * r["atr"]
        if not regime_ok:
            d.sells[sym] = "mercado bajista (SPY < SMA200)"
        elif r["close"] < stop:
            d.sells[sym] = f"stop ATR ({r['close']:.2f} < {stop:.2f})"
        elif r["close"] < r["trend"]:
            d.sells[sym] = f"perdió la tendencia (< SMA{cfg.trend_sma})"
        elif rerank and r["rank"] > cfg.keep_rank:
            d.sells[sym] = f"salió del top {cfg.keep_rank} (puesto {int(r['rank'])})"

    # --- Compras ---
    if regime_ok and allow_buys and rerank:
        kept = [s for s in holdings if s not in d.sells]
        slots = cfg.max_positions - len(kept)
        eligible = row[(row["mom"] > 0) & (row["close"] > row["trend"]) & (row["rsi"] < cfg.rsi_max_entry)]
        for sym in eligible.index:
            if slots <= 0:
                break
            if sym in holdings:
                continue
            d.buys.append(sym)
            slots -= 1
    return d


def target_value(equity: float, cfg: Config) -> float:
    """Dinero a invertir en cada nueva posición."""
    per_slot = equity * (1 - cfg.cash_buffer) / cfg.max_positions
    return min(per_slot, equity * cfg.max_position_pct)
