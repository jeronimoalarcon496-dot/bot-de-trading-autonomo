# Bot de trading automático (acciones de EE. UU.)

Bot en Python que **decide solo qué acciones comprar y cuáles vender** y envía las órdenes al broker
[Alpaca](https://alpaca.markets). Por defecto opera en la **cuenta de práctica (dinero ficticio)**.

> ⚠️ **Importante:** ningún bot garantiza ganancias. Esta estrategia puede perder dinero.
> Pruébalo primero con el backtest y luego varias semanas en la cuenta de práctica antes de usar dinero real.
> No es asesoramiento financiero.

## Cómo decide

Cada día de mercado, 20 minutos antes del cierre:

| Paso | Regla |
|---|---|
| **Filtro de mercado** | Solo compra si el S&P 500 (SPY) está por encima de su media de 200 días. Si cae por debajo, **vende todo** y espera en efectivo. |
| **Qué comprar** | Ordena ~50 acciones grandes por *momentum* ajustado a riesgo (subida de los últimos 6 meses sin contar el último mes, dividida por su volatilidad). Compra las mejores que estén por encima de su media de 100 días y no estén sobrecompradas (RSI < 80). Máximo 8 posiciones. |
| **Cuándo vender** | (1) **Stop dinámico**: el precio cae 3 × ATR por debajo de su máximo desde la compra · (2) cierra por debajo de su media de 100 días · (3) cae fuera del top 16 del ranking · (4) el mercado se vuelve bajista. |
| **Riesgo** | Ninguna posición > 15 % del capital · 3 % siempre en efectivo · si hoy pierde > 3 % no abre compras · si cae > 20 % desde el máximo, **liquida todo y se detiene**. |

Todos los parámetros están en `bot/config.py`.

## Instalación

```bash
cd trading-bot
pip install -r requirements.txt
cp .env.example .env     # y pon tus claves de Alpaca
```

Para conseguir las claves: crea una cuenta gratis en alpaca.markets → *Paper Trading* → *API Keys*.

## Uso

```bash
# 1. Prueba la estrategia en el pasado (no necesita claves)
python main.py backtest --desde 2015-01-01

# 2. Ver qué compraría/vendería hoy, sin enviar órdenes
python main.py analizar

# 3. Operar una vez
python main.py operar

# 4. Dejarlo funcionando solo (opera cada día automáticamente)
python main.py auto
```

Para que funcione solo de verdad, deja `python main.py auto` corriendo en un ordenador o servidor encendido
(por ejemplo un VPS barato), o programa `python main.py operar` con cron a las 15:40 hora de Nueva York.

Archivos que genera: `bot.log` (todo lo que hace), `trades.csv` (cada compra/venta y su motivo),
`state.json` (fechas de entrada y máximo del capital).

## Pasar a dinero real (solo cuando estés seguro)

1. Pon en `.env` las claves de la cuenta real y `ALPACA_PAPER=false`.
2. Ejecuta `python main.py auto --acepto-dinero-real` (sin ese flag el bot se niega).

## Pruebas

```bash
python -m pytest -q tests
```
