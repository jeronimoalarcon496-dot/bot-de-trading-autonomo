"""Configuración del bot. Cambia aquí los parámetros de la estrategia y del riesgo."""
from __future__ import annotations

import os
from dataclasses import dataclass, field

from dotenv import load_dotenv

load_dotenv()

# Acciones grandes y líquidas del S&P 500 (puedes cambiar la lista).
DEFAULT_UNIVERSE = [
    "AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "AVGO", "TSLA", "JPM", "V",
    "MA", "UNH", "LLY", "JNJ", "XOM", "PG", "HD", "COST", "ABBV", "MRK",
    "PEP", "KO", "WMT", "BAC", "CRM", "ORCL", "ADBE", "AMD", "NFLX", "CSCO",
    "TMO", "ACN", "MCD", "LIN", "ABT", "DHR", "TXN", "QCOM", "INTU", "CAT",
    "GE", "AMGN", "IBM", "NOW", "GS", "ISRG", "BKNG", "UBER", "PLTR", "CVX",
]


@dataclass
class Config:
    universe: list[str] = field(default_factory=lambda: list(DEFAULT_UNIVERSE))
    benchmark: str = "SPY"           # filtro de mercado: solo compra si SPY va al alza

    # --- Señales ---
    momentum_lookback: int = 126     # ~6 meses de rentabilidad
    momentum_skip: int = 21          # ignora el último mes (evita reversiones de corto plazo)
    trend_sma: int = 100             # la acción debe estar por encima de su media de 100 días
    regime_sma: int = 200            # SPY por encima de su media de 200 días = mercado alcista
    rsi_period: int = 14
    rsi_max_entry: float = 80.0      # no compra si está muy sobrecomprada
    atr_period: int = 20
    atr_stop_mult: float = 3.0       # stop dinámico: máximo desde la compra - 3 x ATR

    # --- Cartera ---
    max_positions: int = 8           # cuántas acciones a la vez
    keep_rank: int = 16              # se mantiene mientras siga en el top 16 (evita rotar en exceso)
    cash_buffer: float = 0.03        # % del capital que siempre queda en efectivo
    rerank_every_days: int = 5       # re-evalúa el ranking cada semana (en vivo: primera sesión de la semana)

    # --- Riesgo ---
    max_position_pct: float = 0.15   # ninguna posición supera el 15% del capital
    daily_loss_limit: float = 0.03   # si hoy pierde >3%, no abre nuevas compras
    max_drawdown_halt: float = 0.20  # si cae >20% desde el máximo del último año, vende todo y no compra

    # --- Ejecución / backtest ---
    cost_bps: float = 5.0            # comisión + deslizamiento por operación (puntos básicos)

    # --- Credenciales (desde .env) ---
    api_key: str = field(default_factory=lambda: os.getenv("ALPACA_API_KEY", ""))
    api_secret: str = field(default_factory=lambda: os.getenv("ALPACA_API_SECRET", ""))
    paper: bool = field(default_factory=lambda: os.getenv("ALPACA_PAPER", "true").lower() != "false")
    data_feed: str = field(default_factory=lambda: os.getenv("ALPACA_DATA_FEED", "iex"))

    @property
    def warmup(self) -> int:
        return max(self.regime_sma, self.momentum_lookback + self.momentum_skip) + 5
