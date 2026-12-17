"""Prueba el ciclo diario del bot con un broker falso (sin internet ni claves)."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

import pandas as pd

from bot import live
from bot.config import Config
from tests.test_bot import synthetic_ohlc


class FakeClient:
    def __init__(self, positions=None, cash=10_000.0):
        self.positions = positions or []
        self.cash = cash
        self.orders = []

    def get_account(self):
        eq = self.cash + sum(float(p.market_value) for p in self.positions)
        return NS(equity=str(eq), last_equity=str(eq), cash=str(self.cash))

    def get_all_positions(self):
        return self.positions

    def get_orders(self, req):
        return self.orders

    def get_portfolio_history(self, req):
        return NS(equity=[10_000.0])

    def submit_order(self, req):
        self.orders.append(NS(symbol=req.symbol, side=req.side, client_order_id=req.client_order_id,
                              submitted_at=datetime.now(timezone.utc), filled_at=None,
                              qty=req.qty, notional=req.notional))

    def close_all_positions(self, cancel_orders=True):
        self.orders.append("close_all")


def make_bot(monkeypatch, client, cfg):
    ohlc, _ = synthetic_ohlc(seed=3)
    # el último día de los datos sintéticos = hoy
    shift = pd.Timestamp.now(tz=live.NY).normalize().tz_localize(None) - ohlc["close"].index[-1]
    ohlc = {k: v.set_axis(v.index + shift) for k, v in ohlc.items()}
    monkeypatch.setattr(live, "from_alpaca", lambda *a, **k: ohlc)
    bot = live.LiveBot.__new__(live.LiveBot)
    bot.cfg, bot.dry_run, bot.client = cfg, False, client
    monkeypatch.setattr(live.time, "sleep", lambda s: None)
    return bot, ohlc


def test_buys_from_cash_then_does_not_repeat(monkeypatch):
    cfg = Config()
    cfg.universe = cfg.universe[:20]
    client = FakeClient()
    bot, _ = make_bot(monkeypatch, client, cfg)
    bot.run_once()
    buys = [o for o in client.orders if str(o.side.value) == "buy"]
    assert 0 < len(buys) <= cfg.max_positions
    assert all(o.client_order_id.startswith(live.ORDER_PREFIX) for o in buys)
    assert sum(o.notional for o in buys) <= 10_000 * (1 - cfg.cash_buffer) + 1
    n = len(client.orders)
    bot.run_once()            # segunda ejecución el mismo día: no debe enviar nada
    assert len(client.orders) == n


def test_sells_position_that_broke_trend(monkeypatch):
    cfg = Config()
    cfg.universe = cfg.universe[:20]
    client = FakeClient(cash=5_000)
    bot, ohlc = make_bot(monkeypatch, client, cfg)
    close = ohlc["close"][cfg.universe]
    sma = close.rolling(cfg.trend_sma).mean().iloc[-1]
    weak = (close.iloc[-1] / sma).idxmin()          # la acción más débil
    assert close.iloc[-1][weak] < sma[weak]
    client.positions = [NS(symbol=weak, qty="10", market_value=str(10 * close.iloc[-1][weak]))]
    client.orders = [NS(symbol=weak, side=NS(value="buy"), client_order_id="x", filled_at=datetime.now(timezone.utc) - timedelta(days=60),
                        submitted_at=datetime.now(timezone.utc) - timedelta(days=60))]
    client.get_portfolio_history = lambda req: NS(equity=[float(client.get_account().equity)])
    bot.run_once()
    sells = [o for o in client.orders if getattr(o, "side", None) is not None and str(o.side.value) == "sell"]
    assert [o.symbol for o in sells] == [weak]
    assert sells[0].qty == 10


def test_drawdown_halt_liquidates(monkeypatch):
    cfg = Config()
    client = FakeClient(positions=[NS(symbol="AAPL", qty="1", market_value="100")], cash=7_000)
    client.get_portfolio_history = lambda req: NS(equity=[10_000.0])   # capital 7.100 = -29%
    bot, _ = make_bot(monkeypatch, client, cfg)
    bot.run_once()
    assert client.orders == ["close_all"]
