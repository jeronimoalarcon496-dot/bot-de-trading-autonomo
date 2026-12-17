"""Bot en vivo: se conecta a Alpaca (cuenta de práctica por defecto) y opera una vez al día antes del cierre."""
from __future__ import annotations

import csv
import json
import logging
import time
from datetime import datetime
from pathlib import Path

import pandas as pd

from .config import Config
from .data import from_alpaca
from .strategy import compute_indicators, decide, target_value

log = logging.getLogger("bot")
STATE_FILE = Path("state.json")
TRADES_FILE = Path("trades.csv")


def _load_state() -> dict:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text())
    return {"entries": {}, "peak_equity": 0.0, "last_run": None, "runs": 0, "halted": False}


def _save_state(s: dict) -> None:
    STATE_FILE.write_text(json.dumps(s, indent=2, default=str))


def _record(symbol: str, side: str, amount: float, reason: str) -> None:
    new = not TRADES_FILE.exists()
    with TRADES_FILE.open("a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["fecha", "simbolo", "lado", "importe_usd", "motivo"])
        w.writerow([datetime.now().isoformat(timespec="seconds"), symbol, side, f"{amount:.2f}", reason])


class LiveBot:
    def __init__(self, cfg: Config, dry_run: bool = False):
        from alpaca.trading.client import TradingClient

        if not cfg.api_key or not cfg.api_secret:
            raise SystemExit("Faltan ALPACA_API_KEY / ALPACA_API_SECRET en el archivo .env")
        self.cfg = cfg
        self.dry_run = dry_run
        self.client = TradingClient(cfg.api_key, cfg.api_secret, paper=cfg.paper)

    # ------------------------------------------------------------------ ciclo diario
    def run_once(self, force: bool = False) -> None:
        cfg, state = self.cfg, _load_state()
        today = datetime.now().date().isoformat()
        if state["last_run"] == today and not force:
            log.info("Ya se operó hoy (%s).", today)
            return
        if state.get("halted"):
            log.error("Bot PARADO por drawdown máximo. Revisa y borra 'halted' en state.json para reanudar.")
            return

        acct = self.client.get_account()
        equity, last_equity = float(acct.equity), float(acct.last_equity)
        state["peak_equity"] = max(state["peak_equity"], equity)
        day_ret = equity / last_equity - 1 if last_equity else 0.0
        dd = equity / state["peak_equity"] - 1
        log.info("Capital: $%.2f | hoy %.2f%% | drawdown %.2f%%", equity, day_ret * 100, dd * 100)

        positions = {p.symbol: p for p in self.client.get_all_positions()}
        for sym in positions:
            state["entries"].setdefault(sym, today)
        for sym in list(state["entries"]):
            if sym not in positions:
                del state["entries"][sym]

        if dd < -cfg.max_drawdown_halt:
            log.error("Drawdown %.1f%% supera el límite. Liquidando todo y parando.", dd * 100)
            if not self.dry_run:
                self.client.close_all_positions(cancel_orders=True)
                state["halted"] = True
            _save_state(state)
            return

        symbols = sorted(set(cfg.universe) | {cfg.benchmark})
        ohlc = from_alpaca(symbols, cfg.warmup + 60, cfg.api_key, cfg.api_secret, cfg.data_feed)
        I = compute_indicators(ohlc, cfg)
        t = I.close.index[-1]
        holdings = {s: pd.Timestamp(d) for s, d in state["entries"].items() if s in I.close.columns}
        rerank = state["runs"] % cfg.rerank_every_days == 0
        d = decide(I, t, holdings, cfg, rerank=rerank, allow_buys=day_ret > -cfg.daily_loss_limit)

        log.info("Mercado alcista: %s | re-evaluación: %s", d.regime_ok, rerank)
        log.info("Top 10 por momentum:\n%s", d.ranking.head(10).round(2).to_string())

        for sym, reason in d.sells.items():
            value = float(positions[sym].market_value) if sym in positions else 0.0
            log.info("VENDER %s ($%.2f): %s", sym, value, reason)
            if not self.dry_run:
                self.client.close_position(sym)
                state["entries"].pop(sym, None)
            _record(sym, "venta", value, reason)

        if d.sells and d.buys and not self.dry_run:
            time.sleep(10)  # deja que se ejecuten las ventas para liberar efectivo
        cash = float(self.client.get_account().cash)
        for sym in d.buys:
            amount = min(target_value(equity, cfg), cash - equity * cfg.cash_buffer)
            if amount < 50:
                log.info("Sin efectivo suficiente para más compras.")
                break
            reason = f"momentum puesto {int(d.ranking.at[sym, 'rank'])}"
            log.info("COMPRAR %s ($%.2f): %s", sym, amount, reason)
            if not self.dry_run:
                self._buy(sym, amount)
                state["entries"][sym] = today
            cash -= amount
            _record(sym, "compra", amount, reason)

        if not d.sells and not d.buys:
            log.info("Sin cambios hoy. Posiciones: %s", ", ".join(holdings) or "ninguna")

        if not self.dry_run:
            state["last_run"] = today
            state["runs"] += 1
        _save_state(state)

    def _buy(self, sym: str, amount: float) -> None:
        from alpaca.trading.enums import OrderSide, TimeInForce
        from alpaca.trading.requests import MarketOrderRequest

        self.client.submit_order(MarketOrderRequest(
            symbol=sym, notional=round(amount, 2), side=OrderSide.BUY, time_in_force=TimeInForce.DAY,
        ))

    # ------------------------------------------------------------------ bucle automático
    def loop(self, minutes_before_close: int = 20) -> None:
        """Se queda corriendo: cada día de mercado opera `minutes_before_close` minutos antes del cierre."""
        log.info("Bot automático iniciado (%s). Ctrl+C para detener.", "PRÁCTICA" if self.cfg.paper else "DINERO REAL")
        while True:
            try:
                clock = self.client.get_clock()
                now = clock.timestamp
                if clock.is_open:
                    secs_to_close = (clock.next_close - now).total_seconds()
                    if secs_to_close <= minutes_before_close * 60:
                        self.run_once()
                        time.sleep(max(secs_to_close, 60) + 60)
                        continue
                    wait = secs_to_close - minutes_before_close * 60
                else:
                    wait = (clock.next_open - now).total_seconds() + 60
                wait = min(max(wait, 30), 3600)
                log.info("Esperando %.0f min...", wait / 60)
                time.sleep(wait)
            except KeyboardInterrupt:
                log.info("Detenido por el usuario.")
                return
            except Exception:  # noqa: BLE001 - el bot no debe morir por un error puntual de red
                log.exception("Error; reintento en 5 minutos.")
                time.sleep(300)
