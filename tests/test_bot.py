"""Pruebas con datos sintéticos (no necesitan internet)."""
import numpy as np
import pandas as pd

from bot import backtest
from bot.config import Config
from bot.strategy import compute_indicators, decide


def synthetic_ohlc(n_days=900, seed=0, crash_at=None):
    rng = np.random.default_rng(seed)
    cfg = Config()
    syms = cfg.universe[:20] + [cfg.benchmark]
    idx = pd.bdate_range("2020-01-01", periods=n_days)
    drift = rng.normal(0.0004, 0.0006, len(syms))
    rets = rng.normal(drift, 0.015, (n_days, len(syms)))
    if crash_at:
        rets[crash_at:crash_at + 60] -= 0.01
    close = pd.DataFrame(100 * np.exp(np.cumsum(rets, axis=0)), index=idx, columns=syms)
    noise = np.abs(rng.normal(0, 0.005, close.shape))
    return {
        "open": close.shift(1).fillna(close) * (1 + rng.normal(0, 0.002, close.shape)),
        "high": close * (1 + noise), "low": close * (1 - noise), "close": close,
    }, cfg


def test_backtest_runs_and_respects_limits():
    ohlc, cfg = synthetic_ohlc()
    cfg.universe = [c for c in ohlc["close"].columns if c != cfg.benchmark]
    res = backtest.run(ohlc, cfg, 10_000)
    assert len(res.equity) > 500
    assert (res.equity > 0).all()
    buys = res.trades[res.trades["side"] == "buy"]
    assert len(buys) > 0
    # nunca más de max_positions abiertas a la vez
    open_count = (res.trades["side"].map({"buy": 1, "sell": -1})).cumsum()
    assert open_count.max() <= cfg.max_positions


def test_bear_market_sells_everything():
    ohlc, cfg = synthetic_ohlc(crash_at=600)
    cfg.universe = [c for c in ohlc["close"].columns if c != cfg.benchmark]
    I = compute_indicators(ohlc, cfg)
    t = I.close.index[-200:][~I.regime.iloc[-200:].values][0]
    holdings = {s: I.close.index[500] for s in cfg.universe[:3]}
    d = decide(I, t, holdings, cfg, rerank=True)
    assert not d.regime_ok
    assert set(d.sells) == set(holdings)
    assert d.buys == []


def test_buys_only_top_ranked_in_uptrend():
    ohlc, cfg = synthetic_ohlc(seed=3)
    cfg.universe = [c for c in ohlc["close"].columns if c != cfg.benchmark]
    I = compute_indicators(ohlc, cfg)
    t = I.close.index[I.regime.values][-1]
    d = decide(I, t, {}, cfg, rerank=True)
    assert len(d.buys) <= cfg.max_positions
    for s in d.buys:
        r = d.ranking.loc[s]
        assert r["mom"] > 0 and r["close"] > r["trend"] and r["rsi"] < cfg.rsi_max_entry
