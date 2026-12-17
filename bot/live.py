"""Bot en vivo: se conecta a Alpaca (cuenta de práctica por defecto) y opera una vez al día antes del cierre.

No guarda estado en disco: todo (fechas de compra, máximo del capital, si ya operó hoy) se lee del
broker. Así puede ejecutarse en un servidor, en tu ordenador o en GitHub Actions sin perder nada.
"""
from __future__ import annotations

import logging
import time
import uuid
from datetime import datetime, timedelta, timezone

import pandas as pd

from .config import Config
from .data import from_alpaca
from .strategy import compute_indicators, decide, target_value

log = logging.getLogger("bot")
ORDER_PREFIX = "mombot-"   # marca las órdenes del bot para reconocerlas
NY = "America/New_York"


class LiveBot:
    def __init__(self, cfg: Config, dry_run: bool = False):
        from alpaca.trading.client import TradingClient

        if not cfg.api_key or not cfg.api_secret:
            raise SystemExit("Faltan ALPACA_API_KEY / ALPACA_API_SECRET (en .env o en los secretos de GitHub).")
        self.cfg = cfg
        self.dry_run = dry_run
        self.client = TradingClient(cfg.api_key, cfg.api_secret, paper=cfg.paper)

    # ------------------------------------------------------------------ datos del broker
    def _orders_since(self, days: int, symbols: list[str] | None = None) -> list:
        from alpaca.trading.enums import QueryOrderStatus
        from alpaca.trading.requests import GetOrdersRequest

        req = GetOrdersRequest(status=QueryOrderStatus.ALL, limit=500, symbols=symbols,
                               after=datetime.now(timezone.utc) - timedelta(days=days))
        return list(self.client.get_orders(req))

    def _entry_dates(self, symbols: list[str], today: pd.Timestamp) -> dict[str, pd.Timestamp]:
        """Fecha de la primera compra desde la última venta completa de cada posición."""
        entries = {s: today for s in symbols}
        if not symbols:
            return entries
        fills = sorted((o for o in self._orders_since(400, symbols) if o.filled_at),
                       key=lambda o: o.filled_at)
        for s in symbols:
            entry = None
            for o in (o for o in fills if o.symbol == s):
                if str(o.side.value) == "sell":
                    entry = None
                elif entry is None:
                    entry = o.filled_at
            if entry is not None:
                entries[s] = pd.Timestamp(entry).tz_convert(NY).normalize().tz_localize(None)
        return entries

    def _peak_equity(self, equity: float) -> float:
        from alpaca.trading.requests import GetPortfolioHistoryRequest

        try:
            h = self.client.get_portfolio_history(GetPortfolioHistoryRequest(period="1A", timeframe="1D"))
            return max([e for e in (h.equity or []) if e] + [equity])
        except Exception:  # noqa: BLE001
            log.warning("No se pudo leer el historial del capital; uso el capital actual como máximo.")
            return equity

    def _already_traded_today(self) -> bool:
        today = pd.Timestamp.now(tz=NY).date()
        return any(
            o.client_order_id.startswith(ORDER_PREFIX)
            and pd.Timestamp(o.submitted_at).tz_convert(NY).date() == today
            for o in self._orders_since(2)
        )

    # ------------------------------------------------------------------ ciclo diario
    def run_once(self, force: bool = False) -> None:
        cfg = self.cfg
        if not force and self._already_traded_today():
            log.info("El bot ya envió órdenes hoy. No hago nada.")
            return

        acct = self.client.get_account()
        equity, last_equity = float(acct.equity), float(acct.last_equity)
        peak = self._peak_equity(equity)
        day_ret = equity / last_equity - 1 if last_equity else 0.0
        dd = equity / peak - 1
        log.info("Cuenta %s | capital $%.2f | hoy %+.2f%% | desde el máximo %.2f%%",
                 "PRÁCTICA" if cfg.paper else "REAL", equity, day_ret * 100, dd * 100)

        positions = {p.symbol: p for p in self.client.get_all_positions()}
        if dd < -cfg.max_drawdown_halt:
            log.error("Caída de %.1f%% desde el máximo (límite %.0f%%): vendo todo y no compro.",
                      dd * 100, cfg.max_drawdown_halt * 100)
            if positions and not self.dry_run:
                self.client.close_all_positions(cancel_orders=True)
            return

        symbols = sorted(set(cfg.universe) | {cfg.benchmark})
        ohlc = from_alpaca(symbols, cfg.warmup + 60, cfg.api_key, cfg.api_secret, cfg.data_feed)
        I = compute_indicators(ohlc, cfg)
        t = I.close.index[-1]
        mine = [s for s in positions if s in I.close.columns]
        holdings = self._entry_dates(mine, t)
        if t.date() != pd.Timestamp.now(tz=NY).date():
            log.warning("Los datos terminan el %s, no hoy: las decisiones usan el último cierre.", t.date())
        # Revisión del ranking: primera sesión de la semana (aunque el lunes sea festivo) o sin posiciones
        prev = I.close.index[-2]
        rerank = t.isocalendar()[:2] != prev.isocalendar()[:2] or not holdings
        d = decide(I, t, holdings, cfg, rerank=rerank, allow_buys=day_ret > -cfg.daily_loss_limit)

        log.info("Datos hasta %s | mercado alcista: %s | revisión del ranking: %s",
                 t.date(), d.regime_ok, rerank)
        log.info("Top 10 por momentum:\n%s", d.ranking.head(10).round(2).to_string())
        others = [s for s in positions if s not in I.close.columns]
        if others:
            log.info("Posiciones fuera del universo (el bot no las toca): %s", ", ".join(others))

        for sym, reason in d.sells.items():
            log.info("VENDER %s ($%.2f): %s", sym, float(positions[sym].market_value), reason)
            if not self.dry_run:
                self._order(sym, "sell", qty=abs(float(positions[sym].qty)))

        if d.sells and d.buys and not self.dry_run:
            time.sleep(15)  # deja que se ejecuten las ventas para liberar efectivo
        cash = float(self.client.get_account().cash)
        for sym in d.buys:
            amount = min(target_value(equity, cfg), cash - equity * cfg.cash_buffer)
            if amount < 50:
                log.info("Sin efectivo suficiente para más compras.")
                break
            log.info("COMPRAR %s ($%.2f): momentum puesto %d", sym, amount, int(d.ranking.at[sym, "rank"]))
            if not self.dry_run:
                self._order(sym, "buy", notional=amount)
            cash -= amount

        if not d.sells and not d.buys:
            log.info("Sin cambios hoy. Posiciones: %s", ", ".join(holdings) or "ninguna (en efectivo)")
        if self.dry_run:
            log.info("(modo análisis: no se ha enviado ninguna orden)")

    def _order(self, sym: str, side: str, qty: float | None = None, notional: float | None = None) -> None:
        from alpaca.trading.enums import OrderSide, TimeInForce
        from alpaca.trading.requests import MarketOrderRequest

        self.client.submit_order(MarketOrderRequest(
            symbol=sym, side=OrderSide(side), time_in_force=TimeInForce.DAY,
            qty=qty, notional=round(notional, 2) if notional else None,
            client_order_id=f"{ORDER_PREFIX}{uuid.uuid4().hex[:20]}",
        ))

    # ------------------------------------------------------------------ ejecución programada
    def scheduled(self, window_minutes: int = 70) -> None:
        """Para tareas programadas (GitHub Actions, cron): opera solo si el mercado está abierto
        y faltan menos de `window_minutes` minutos para el cierre."""
        clock = self.client.get_clock()
        if not clock.is_open:
            log.info("Mercado cerrado. Nada que hacer.")
            return
        mins = (clock.next_close - clock.timestamp).total_seconds() / 60
        if mins > window_minutes:
            log.info("Faltan %.0f min para el cierre; opero en la última hora.", mins)
            return
        self.run_once()

    def loop(self, minutes_before_close: int = 20) -> None:
        """Se queda corriendo: cada día de mercado opera `minutes_before_close` minutos antes del cierre."""
        log.info("Bot automático iniciado (%s). Ctrl+C para detener.", "PRÁCTICA" if self.cfg.paper else "DINERO REAL")
        while True:
            try:
                clock = self.client.get_clock()
                if clock.is_open:
                    secs = (clock.next_close - clock.timestamp).total_seconds()
                    if secs <= minutes_before_close * 60:
                        self.run_once()
                        time.sleep(max(secs, 60) + 60)
                        continue
                    wait = secs - minutes_before_close * 60
                else:
                    wait = (clock.next_open - clock.timestamp).total_seconds() + 60
                wait = min(max(wait, 30), 3600)
                log.info("Esperando %.0f min...", wait / 60)
                time.sleep(wait)
            except KeyboardInterrupt:
                log.info("Detenido por el usuario.")
                return
            except Exception:  # noqa: BLE001 - el bot no debe morir por un error puntual de red
                log.exception("Error; reintento en 5 minutos.")
                time.sleep(300)
