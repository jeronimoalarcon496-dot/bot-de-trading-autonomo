"""Punto de entrada.

  python main.py backtest --desde 2015-01-01       # prueba la estrategia con datos históricos
  python main.py analizar                          # muestra qué compraría/vendería hoy (sin operar)
  python main.py operar                            # opera una vez (cuenta de práctica)
  python main.py auto                              # se queda corriendo y opera solo cada día
"""
from __future__ import annotations

import argparse
import logging
import sys

from bot.config import Config


def main() -> None:
    p = argparse.ArgumentParser(description="Bot de trading por momentum")
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("backtest", help="simular la estrategia en el pasado")
    b.add_argument("--desde", default="2015-01-01")
    b.add_argument("--hasta", default=None)
    b.add_argument("--capital", type=float, default=10_000)
    sub.add_parser("analizar", help="ver las decisiones de hoy sin enviar órdenes")
    o = sub.add_parser("operar", help="ejecutar el ciclo diario una vez")
    o.add_argument("--forzar", action="store_true", help="operar aunque ya se haya operado hoy")
    a = sub.add_parser("auto", help="modo automático (bucle diario)")
    a.add_argument("--minutos-antes-cierre", type=int, default=20)
    for sp in (o, a):
        sp.add_argument("--acepto-dinero-real", action="store_true",
                        help="obligatorio si ALPACA_PAPER=false")
    args = p.parse_args()

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
        handlers=[logging.StreamHandler(sys.stdout), logging.FileHandler("bot.log", encoding="utf-8")],
    )
    cfg = Config()

    if args.cmd == "backtest":
        from bot import backtest
        from bot.data import from_yahoo

        ohlc = from_yahoo(cfg.universe + [cfg.benchmark], args.desde, args.hasta)
        res = backtest.run(ohlc, cfg, args.capital)
        print_report(res)
        return

    from bot.live import LiveBot

    if not cfg.paper and args.cmd in ("operar", "auto") and not args.acepto_dinero_real:
        sys.exit("ALPACA_PAPER=false (dinero real). Añade --acepto-dinero-real si de verdad quieres operar con dinero real.")
    bot = LiveBot(cfg, dry_run=(args.cmd == "analizar"))
    if args.cmd == "analizar":
        bot.run_once(force=True)
    elif args.cmd == "operar":
        bot.run_once(force=args.forzar)
    else:
        bot.loop(args.minutos_antes_cierre)


def print_report(res) -> None:
    import pandas as pd

    print("\n=== RESULTADOS DEL BACKTEST ===")
    print(pd.DataFrame(res.stats()).round(2).to_string())
    if len(res.trades):
        sells = res.trades[res.trades["side"] == "sell"]
        print("\nMotivos de venta:")
        print(sells["reason"].str.split(" \\(").str[0].value_counts().to_string())
        print("\nÚltimas 10 operaciones:")
        print(res.trades.tail(10).round({"price": 2, "qty": 3, "pnl": 2}).to_string(index=False))
    res.equity.to_frame().join(res.benchmark).to_csv("backtest_equity.csv")
    res.trades.to_csv("backtest_trades.csv", index=False)
    print("\nCurva de capital -> backtest_equity.csv | operaciones -> backtest_trades.csv")


if __name__ == "__main__":
    main()
