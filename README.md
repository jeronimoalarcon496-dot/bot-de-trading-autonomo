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
| **Riesgo** | Ninguna posición > 15 % del capital · 3 % siempre en efectivo · si hoy pierde > 3 % no abre compras · si cae > 20 % desde su máximo del último año, **vende todo y no compra** hasta que se recupere o ese máximo quede atrás. |

Todos los parámetros están en `bot/config.py`.

## Ponerlo en marcha (sin ordenador encendido) — GitHub Actions

El repositorio ya trae una tarea programada (`.github/workflows/operar.yml`) que ejecuta el bot
**gratis en los servidores de GitHub** cada día laborable, en la última hora antes del cierre de Wall Street.

1. Crea una cuenta gratis en [alpaca.markets](https://alpaca.markets) → **Paper Trading** → **API Keys** → *Generate*.
2. En GitHub, en este repositorio: **Settings → Secrets and variables → Actions → New repository secret** y crea:
   - `ALPACA_API_KEY` = tu *API Key ID*
   - `ALPACA_API_SECRET` = tu *Secret Key*
3. Pestaña **Actions → Operar cada día → Run workflow → modo `analizar`**. Verás en el registro
   qué compraría y vendería hoy, sin enviar órdenes.
4. Listo: desde ahí opera solo cada día en la **cuenta de práctica**. Lo que hace queda en
   **Actions** (registro de cada día) y en tu panel de Alpaca (posiciones y órdenes).

> GitHub desactiva las tareas programadas de repos públicos tras 60 días sin cambios en el repo.
> Si pasa, entra en **Actions** y pulsa *Enable workflow*.

### Ver cómo le habría ido en el pasado

**Actions → Backtest → Run workflow**. El resumen de la ejecución muestra la rentabilidad total,
por año, la peor caída y la comparación con:
- **comprar y mantener SPY** (el índice S&P 500), y
- **comprar y mantener las 50 acciones** del bot. Esta es la comparación que importa: la lista de 50 son
  las grandes empresas de *hoy*, así que cualquier backtest sale mejor de lo que habría sido de verdad.
  Si el bot no supera a esas mismas 50 acciones compradas y olvidadas, no aporta nada.

## Uso en tu ordenador (opcional)

```bash
pip install -r requirements.txt
cp .env.example .env              # y pon tus claves de Alpaca
python main.py backtest --desde 2015-01-01   # simular el pasado (no necesita claves)
python main.py analizar                      # qué haría hoy, sin enviar órdenes
python main.py operar                        # operar una vez
python main.py auto                          # quedarse corriendo y operar cada día
```

El bot no guarda archivos de estado: fechas de compra, máximo del capital y si ya operó hoy
los lee de Alpaca. Puedes alternar entre ordenador y GitHub Actions sin perder nada
(pero no uses los dos a la vez).

## ¿Va a ganar dinero?

Nadie lo puede prometer. Lo realista:
- Las estrategias de momentum han funcionado a largo plazo en estudios académicos, pero tienen
  **años malos**, sobre todo cuando el mercado cambia de dirección de golpe.
- El filtro de mercado busca evitar las grandes caídas (como 2008 o 2022), a cambio de perder
  parte de las subidas rápidas.
- El objetivo razonable es parecerse al mercado con caídas menores, **no** hacerse rico rápido.
- Alpaca no cobra comisión por comprar acciones de EE. UU., pero los impuestos sobre las ganancias sí cuentan.

Camino recomendado: **backtest → 2–3 meses en práctica → dinero real pequeño → aumentar si va bien**.

## Pasar a dinero real (solo cuando estés seguro)

1. Abre y fondea la cuenta real en Alpaca y genera claves **de la cuenta real**.
2. Sustituye los secretos `ALPACA_API_KEY` y `ALPACA_API_SECRET` por las claves reales.
3. En **Settings → Secrets and variables → Actions → Variables** crea:
   - `ALPACA_PAPER` = `false`
   - `ACEPTO_DINERO_REAL` = `si`

   Sin las dos variables, el bot se niega a operar con dinero real.
4. Para volver a práctica, borra esas variables y pon de nuevo las claves de práctica.

## Pruebas

```bash
python -m pytest -q tests
```
