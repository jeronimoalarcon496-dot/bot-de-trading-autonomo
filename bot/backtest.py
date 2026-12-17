"""Backtest: simula la estrategia en el pasado. Decide al cierre del día t y ejecuta en la apertura de t+1."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .config import Config
from .strategy import compute_indicators, decide, target_value


@dataclass
class Result:
    equity: pd.Series
    benchmark: pd.Series
    trades: pd.DataFrame
    equal_weight: pd.Series | None = None

    def stats(self) -> dict[str, dict[str, float]]:
        out = {"bot": _stats(self.equity, self.trades), "comprar y mantener SPY": _stats(self.benchmark)}
        if self.equal_weight is not None:
            out["comprar y mantener las 50"] = _stats(self.equal_weight)
        return out


def _stats(eq: pd.Series, trades: pd.DataFrame | None = None) -> dict[str, float]:
    rets = eq.pct_change().dropna()
    years = max((eq.index[-1] - eq.index[0]).days / 365.25, 1e-9)
    out = {
        "rentabilidad_total_%": (eq.iloc[-1] / eq.iloc[0] - 1) * 100,
        "CAGR_%": ((eq.iloc[-1] / eq.iloc[0]) ** (1 / years) - 1) * 100,
        "max_drawdown_%": ((eq / eq.cummax()) - 1).min() * 100,
        "sharpe": (rets.mean() / rets.std() * np.sqrt(252)) if rets.std() > 0 else 0.0,
    }
    if trades is not None:
        closed = trades[trades["side"] == "sell"]
        out["operaciones"] = len(trades)
        out["aciertos_%"] = (closed["pnl"] > 0).mean() * 100 if len(closed) else 0.0
    return out


def run(ohlc: dict[str, pd.DataFrame], cfg: Config, capital: float = 10_000.0) -> Result:
    I = compute_indicators(ohlc, cfg)
    opens = ohlc["open"]
    dates = I.close.index
    cost = cfg.cost_bps / 10_000

    cash = capital
    pos: dict[str, dict] = {}   # sym -> {"qty", "entry_date", "entry_px"}
    curve, trades = [], []

    def equity_at(i: int) -> float:
        px = I.close.iloc[i]
        return cash + sum(p["qty"] * px.get(s, p["entry_px"]) for s, p in pos.items())

    for i in range(cfg.warmup, len(dates) - 1):
        t, nxt = dates[i], dates[i + 1]
        eq = equity_at(i)
        # Igual que el bot en vivo: máximo del capital del último año
        peak_equity = max(curve[-252:] + [eq, capital if len(curve) < 252 else 0.0])
        prev_eq = curve[-1] if curve else capital
        allow_buys = (eq / prev_eq - 1) > -cfg.daily_loss_limit

        halted = eq / peak_equity - 1 < -cfg.max_drawdown_halt
        holdings = {s: p["entry_date"] for s, p in pos.items()}
        rerank = (i - cfg.warmup) % cfg.rerank_every_days == 0
        d = decide(I, t, holdings, cfg, rerank=rerank, allow_buys=allow_buys and not halted)
        if halted:
            d.sells = {s: "parada por drawdown máximo" for s in pos}

        # Ejecuta en la apertura siguiente
        for sym, reason in d.sells.items():
            px = opens.at[nxt, sym]
            if np.isnan(px):
                continue
            p = pos.pop(sym)
            cash += p["qty"] * px * (1 - cost)
            trades.append({"date": nxt, "symbol": sym, "side": "sell", "price": px, "qty": p["qty"],
                           "pnl": (px * (1 - cost) / p["entry_px"] - 1) * 100, "reason": reason})
        eq_now = cash + sum(p["qty"] * opens.at[nxt, s] for s, p in pos.items() if not np.isnan(opens.at[nxt, s]))
        for sym in d.buys:
            px = opens.at[nxt, sym]
            if np.isnan(px):
                continue
            alloc = min(target_value(eq_now, cfg), cash - eq_now * cfg.cash_buffer)
            if alloc <= 50:
                break
            qty = alloc / (px * (1 + cost))
            cash -= alloc
            pos[sym] = {"qty": qty, "entry_date": nxt, "entry_px": px * (1 + cost)}
            trades.append({"date": nxt, "symbol": sym, "side": "buy", "price": px, "qty": qty,
                           "pnl": np.nan, "reason": f"momentum puesto {int(d.ranking.at[sym, 'rank'])}"})
        curve.append(equity_at(i + 1))

    idx = dates[cfg.warmup + 1: len(dates)]
    equity = pd.Series(curve, index=idx[: len(curve)], name="bot")
    bench_px = ohlc["close"][cfg.benchmark].reindex(equity.index)
    benchmark = (bench_px / bench_px.iloc[0] * capital).rename("SPY")
    # Mismas acciones del universo, mismo peso, sin tocarlas (mide el sesgo de elegir ganadoras de hoy)
    uni = I.close.reindex(equity.index)
    uni = uni.loc[:, uni.iloc[0].notna()]
    ew = (uni / uni.iloc[0]).ffill().mean(axis=1) * capital
    return Result(equity, benchmark, pd.DataFrame(trades), ew.rename("universo"))
