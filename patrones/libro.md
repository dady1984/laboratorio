# Libro de patrones

Versión 2026-11-30 revisión 1. Sale de `/home/david/laboratorio/informes/2026-11-30_base`. Solo estadística, sin opiniones.

## Cómo leerlo

- **Exceso**: cuánto más (o menos) ganaste comprando al día siguiente de la señal, comparado con comprar ese mismo activo un día cualquiera. Es un promedio de los meses (o semanas/trimestres) en que hubo señal, y cada período pesa igual.
- **Sube**: % de veces que terminó arriba, y entre paréntesis lo normal para ese activo.
- **¿Real?**: ✔ si es difícil que sea casualidad (q < 0,10 y se repite en las dos mitades del período). t mide qué tan lejos de cero está el exceso.
- **ETFs** (solo acciones): si el efecto también aparece usando solo ETFs (SPY, QQQ, etc.), que no tienen el sesgo de elegir acciones que ya sabemos que ganaron.
- **Costos**: si el exceso alcanza para pagar ida y vuelta (1% en acciones/CEDEARs, 0,2% en cripto). Ojo: solo mira el tamaño. Un "sí" sin ✔ en ¿Real? puede ser pura casualidad (en cripto, sobre todo).
- **Estado oficial**: regla fijada antes de ver los datos, a 20 días. Descubrir: 2005-2017 en acciones y 2018-2022 en cripto. Confirmar: 2018-2026 y 2023-2026.

## Resumen

| Patrón | Acciones | Acciones (solo ETFs) | Cripto |
|---|---|---|---|
| P1 5 días seguidos de baja | descartado | descartado | descartado |
| P2 Caída 5 días < -2σ | descartado | descartado | descartado |
| P3 P2 + día 6 en suba | dudoso | descartado | descartado |
| P4 Caída 1 día < -3σ | descartado | descartado | descartado |
| P5 Suba 1 día > +3σ | descartado | descartado | descartado |
| P6 5 días seguidos de suba | descartado | descartado | descartado |
| P7 Cruce arriba de media 50 | descartado | descartado | descartado |
| P8 Cruce dorado (50>200) | descartado | descartado | descartado |
| P9 Cruce de la muerte (50<200) | descartado | descartado | descartado |
| P10 RSI14 < 30 (1er día) | dudoso | descartado | descartado |
| P11 RSI14 > 70 (1er día) | descartado | descartado | descartado |
| P12 Nuevo máximo de 1 año | descartado | descartado | descartado |
| P13 Nuevo mínimo de 1 año | dudoso | descartado | descartado |
| P14 1ª caída > 20% desde máx. 1 año | descartado | descartado | descartado |
| P15 Tras P14, 1er cierre > media 20 | descartado | descartado | descartado |
| P16 Volumen > 3x prom. 20, con suba | descartado | descartado | descartado |
| P17 Volumen > 3x prom. 20, con baja | descartado | descartado | descartado |
| P18 Compresión: rango 20d mínimo del año | descartado | descartado | descartado |

## P1 · 5 días seguidos de baja

5 días seguidos de cierre en baja (de cualquier tamaño).

- Regla exacta: `racha de días con r<0 que termina en t llega exactamente a 5` (el día en que la racha llega a 5 (una vez por racha)).

**Acciones** — ⚪ **Descartado**: no se vio de forma clara.

| Plazo | Veces | Exceso | Sube (normal) | t | ¿Real? | ETFs | Costos |
|---|---|---|---|---|---|---|---|
| 5 días | 3134 | +0.22% | 57% (55%) | 1.4 | — | débil (mismo signo, t bajo 1,5) | no |
| 10 días | 3125 | +0.41% | 55% (56%) | 1.8 | — | débil (mismo signo, t bajo 1,5) | no |
| 20 días | 3118 | +0.61% | 59% (58%) | 1.7 | — | sí | no |
| 60 días | 3088 | +1.06% | 64% (62%) | 1.2 | — | débil (mismo signo, t bajo 1,5) | sí |

**Cripto** — ⚪ **Descartado**: no se vio de forma clara.

| Plazo | Veces | Exceso | Sube (normal) | t | ¿Real? | Costos |
|---|---|---|---|---|---|---|
| 5 días | 245 | -1.34% | 44% (49%) | -1.7 | — | no (exceso ≤ 0) |
| 10 días | 245 | +0.33% | 49% (49%) | 0.2 | — | sí |
| 20 días | 241 | +0.34% | 46% (48%) | 0.1 | — | sí |
| 60 días | 236 | +18.32% | 55% (49%) | 1.0 | — | sí |

## P2 · Caída 5 días < -2σ

La caída de los últimos 5 días es mayor a 2 desvíos de 5 días.

- Regla exacta: `c_t/c_{t-5}-1 < -2 × sigma60_{t-5} × √5` (primer día de cada racha en que se cumple).

**Acciones** — ⚪ **Descartado**: no se vio de forma clara.

| Plazo | Veces | Exceso | Sube (normal) | t | ¿Real? | ETFs | Costos |
|---|---|---|---|---|---|---|---|
| 5 días | 3543 | +0.26% | 59% (55%) | 1.7 | — | sí | no |
| 10 días | 3531 | +0.70% | 57% (57%) | 2.7 | — | sí | no |
| 20 días | 3509 | +0.63% | 60% (59%) | 1.8 | — | sí | no |
| 60 días | 3493 | +2.14% | 67% (63%) | 2.3 | — | sí | sí |

**Cripto** — ⚪ **Descartado**: no se vio de forma clara.

| Plazo | Veces | Exceso | Sube (normal) | t | ¿Real? | Costos |
|---|---|---|---|---|---|---|
| 5 días | 197 | -2.23% | 46% (49%) | -2.2 | — | no (exceso ≤ 0) |
| 10 días | 196 | -2.70% | 47% (50%) | -2.0 | — | no (exceso ≤ 0) |
| 20 días | 186 | -2.11% | 51% (49%) | -1.2 | — | no (exceso ≤ 0) |
| 60 días | 186 | +13.95% | 44% (50%) | 0.6 | — | sí |

## P3 · P2 + día 6 en suba

Se dio P2 ayer y hoy cerró en suba (el rebote ya empezó).

- Regla exacta: `condición P2 verdadera en t-1 y r_t > 0` (primer día de cada racha en que se cumple).

**Acciones** — 🟡 **Dudoso**: se vio claro en uno solo de los dos períodos.

| Plazo | Veces | Exceso | Sube (normal) | t | ¿Real? | ETFs | Costos |
|---|---|---|---|---|---|---|---|
| 5 días | 3405 | -0.27% | 56% (55%) | -1.6 | — | débil (mismo signo, t bajo 1,5) | no (exceso ≤ 0) |
| 10 días | 3403 | +0.48% | 57% (57%) | 1.8 | — | sí | no |
| 20 días | 3379 | +0.65% | 60% (59%) | 1.7 | — | sí | no |
| 60 días | 3367 | +1.84% | 67% (63%) | 1.8 | — | sí | sí |

**Cripto** — ⚪ **Descartado**: no se vio de forma clara.

| Plazo | Veces | Exceso | Sube (normal) | t | ¿Real? | Costos |
|---|---|---|---|---|---|---|
| 5 días | 227 | -0.61% | 52% (50%) | -0.6 | — | no (exceso ≤ 0) |
| 10 días | 226 | -0.36% | 53% (50%) | -0.3 | — | no (exceso ≤ 0) |
| 20 días | 216 | -2.07% | 57% (49%) | -1.0 | — | no (exceso ≤ 0) |
| 60 días | 216 | +10.89% | 53% (51%) | 0.7 | — | sí |

## P4 · Caída 1 día < -3σ

Caída de un día mayor a 3 desvíos.

- Regla exacta: `r_t < -3 × sigma60_{t-1}` (primer día de cada racha en que se cumple).

**Acciones** — ⚪ **Descartado**: no se vio de forma clara.

| Plazo | Veces | Exceso | Sube (normal) | t | ¿Real? | ETFs | Costos |
|---|---|---|---|---|---|---|---|
| 5 días | 2128 | -0.11% | 55% (55%) | -0.6 | — | no (signo opuesto) | no (exceso ≤ 0) |
| 10 días | 2127 | +0.04% | 54% (57%) | 0.1 | — | débil (mismo signo, t bajo 1,5) | no |
| 20 días | 2103 | +0.09% | 58% (59%) | 0.2 | — | débil (mismo signo, t bajo 1,5) | no |
| 60 días | 2090 | +1.73% | 66% (64%) | 1.8 | — | débil (mismo signo, t bajo 1,5) | sí |

**Cripto** — ⚪ **Descartado**: no se vio de forma clara.

| Plazo | Veces | Exceso | Sube (normal) | t | ¿Real? | Costos |
|---|---|---|---|---|---|---|
| 5 días | 156 | -2.74% | 38% (49%) | -1.8 | — | no (exceso ≤ 0) |
| 10 días | 154 | -1.16% | 43% (50%) | -0.7 | — | no (exceso ≤ 0) |
| 20 días | 148 | -2.91% | 46% (49%) | -1.3 | — | no (exceso ≤ 0) |
| 60 días | 145 | +1.32% | 45% (50%) | 0.1 | — | sí |

## P5 · Suba 1 día > +3σ

Suba de un día mayor a 3 desvíos.

- Regla exacta: `r_t > +3 × sigma60_{t-1}` (primer día de cada racha en que se cumple).

**Acciones** — ⚪ **Descartado**: no se vio de forma clara.

| Plazo | Veces | Exceso | Sube (normal) | t | ¿Real? | ETFs | Costos |
|---|---|---|---|---|---|---|---|
| 5 días | 2030 | +0.00% | 52% (55%) | 0.0 | — | no (signo opuesto) | no |
| 10 días | 2029 | -0.15% | 56% (56%) | -0.6 | — | débil (mismo signo, t bajo 1,5) | no (exceso ≤ 0) |
| 20 días | 2014 | -0.06% | 58% (58%) | -0.2 | — | débil (mismo signo, t bajo 1,5) | no (exceso ≤ 0) |
| 60 días | 2001 | -0.42% | 64% (63%) | -0.5 | — | débil (mismo signo, t bajo 1,5) | no (exceso ≤ 0) |

**Cripto** — ⚪ **Descartado**: no se vio de forma clara.

| Plazo | Veces | Exceso | Sube (normal) | t | ¿Real? | Costos |
|---|---|---|---|---|---|---|
| 5 días | 236 | +2.10% | 53% (49%) | 1.0 | — | sí |
| 10 días | 236 | +1.51% | 54% (49%) | 0.7 | — | sí |
| 20 días | 236 | +1.84% | 52% (48%) | 0.5 | — | sí |
| 60 días | 235 | -3.81% | 52% (49%) | -0.4 | — | no (exceso ≤ 0) |

## P6 · 5 días seguidos de suba

5 días seguidos de cierre en suba.

- Regla exacta: `racha de días con r>0 que termina en t llega exactamente a 5` (el día en que la racha llega a 5 (una vez por racha)).

**Acciones** — ⚪ **Descartado**: no se vio de forma clara.

| Plazo | Veces | Exceso | Sube (normal) | t | ¿Real? | ETFs | Costos |
|---|---|---|---|---|---|---|---|
| 5 días | 4716 | -0.42% | 55% (55%) | -3.7 | ✔ | sí | no (exceso ≤ 0) |
| 10 días | 4714 | -0.72% | 57% (57%) | -3.2 | ✔ | sí | no (exceso ≤ 0) |
| 20 días | 4709 | -0.63% | 59% (59%) | -2.0 | — | débil (mismo signo, t bajo 1,5) | no (exceso ≤ 0) |
| 60 días | 4677 | -1.26% | 62% (64%) | -1.7 | — | sí | no (exceso ≤ 0) |

**Cripto** — ⚪ **Descartado**: no se vio de forma clara.

| Plazo | Veces | Exceso | Sube (normal) | t | ¿Real? | Costos |
|---|---|---|---|---|---|---|
| 5 días | 265 | -0.10% | 50% (50%) | -0.1 | — | no (exceso ≤ 0) |
| 10 días | 265 | -1.48% | 51% (50%) | -1.0 | — | no (exceso ≤ 0) |
| 20 días | 265 | -2.02% | 48% (49%) | -0.8 | — | no (exceso ≤ 0) |
| 60 días | 265 | -6.51% | 58% (50%) | -0.8 | — | no (exceso ≤ 0) |

## P7 · Cruce arriba de media 50

El precio cruza hacia arriba la media de 50.

- Regla exacta: `c_t > SMA50_t y c_{t-1} ≤ SMA50_{t-1}` (el día del cruce).

**Acciones** — ⚪ **Descartado**: no se vio de forma clara.

| Plazo | Veces | Exceso | Sube (normal) | t | ¿Real? | ETFs | Costos |
|---|---|---|---|---|---|---|---|
| 5 días | 9379 | -0.23% | 54% (55%) | -2.7 | — | sí | no (exceso ≤ 0) |
| 10 días | 9376 | -0.22% | 57% (57%) | -1.2 | — | débil (mismo signo, t bajo 1,5) | no (exceso ≤ 0) |
| 20 días | 9354 | -0.27% | 58% (59%) | -1.0 | — | débil (mismo signo, t bajo 1,5) | no (exceso ≤ 0) |
| 60 días | 9263 | -0.04% | 63% (63%) | -0.1 | — | no (signo opuesto) | no (exceso ≤ 0) |

**Cripto** — ⚪ **Descartado**: no se vio de forma clara.

| Plazo | Veces | Exceso | Sube (normal) | t | ¿Real? | Costos |
|---|---|---|---|---|---|---|
| 5 días | 599 | -0.97% | 49% (49%) | -1.8 | — | no (exceso ≤ 0) |
| 10 días | 599 | -1.31% | 47% (49%) | -0.9 | — | no (exceso ≤ 0) |
| 20 días | 599 | -0.07% | 48% (48%) | -0.0 | — | no (exceso ≤ 0) |
| 60 días | 597 | -3.04% | 45% (50%) | -0.4 | — | no (exceso ≤ 0) |

## P8 · Cruce dorado (50>200)

Cruce dorado: la media de 50 cruza arriba de la de 200.

- Regla exacta: `SMA50_t > SMA200_t y SMA50_{t-1} ≤ SMA200_{t-1}` (el día del cruce).

**Acciones** — ⚪ **Descartado**: no se vio de forma clara.

| Plazo | Veces | Exceso | Sube (normal) | t | ¿Real? | ETFs | Costos |
|---|---|---|---|---|---|---|---|
| 5 días | 693 | +0.04% | 57% (55%) | 0.2 | — | débil (mismo signo, t bajo 1,5) | no |
| 10 días | 692 | -0.11% | 61% (56%) | -0.3 | — | no (signo opuesto) | no (exceso ≤ 0) |
| 20 días | 692 | -0.63% | 60% (58%) | -1.2 | — | no (signo opuesto) | no (exceso ≤ 0) |
| 60 días | 682 | -0.54% | 65% (62%) | -0.4 | — | débil (mismo signo, t bajo 1,5) | no (exceso ≤ 0) |

**Cripto** — ⚪ **Descartado**: no se vio de forma clara.

| Plazo | Veces | Exceso | Sube (normal) | t | ¿Real? | Costos |
|---|---|---|---|---|---|---|
| 5 días | 65 | +0.41% | 42% (49%) | 0.2 | — | sí |
| 10 días | 65 | +0.24% | 48% (49%) | 0.1 | — | sí |
| 20 días | 65 | +1.93% | 55% (48%) | 0.5 | — | sí |
| 60 días | 63 | +55.53% | 59% (50%) | 1.1 | — | sí |

## P9 · Cruce de la muerte (50<200)

Cruce de la muerte: la media de 50 cruza abajo de la de 200.

- Regla exacta: `SMA200_t > SMA50_t y SMA200_{t-1} ≤ SMA50_{t-1}` (el día del cruce).

**Acciones** — ⚪ **Descartado**: no se vio de forma clara.

| Plazo | Veces | Exceso | Sube (normal) | t | ¿Real? | ETFs | Costos |
|---|---|---|---|---|---|---|---|
| 5 días | 700 | -0.10% | 55% (55%) | -0.5 | — | no (signo opuesto) | no (exceso ≤ 0) |
| 10 días | 700 | +0.30% | 60% (56%) | 0.7 | — | débil (mismo signo, t bajo 1,5) | no |
| 20 días | 697 | -0.19% | 62% (58%) | -0.3 | — | débil (mismo signo, t bajo 1,5) | no (exceso ≤ 0) |
| 60 días | 693 | +1.32% | 68% (62%) | 1.3 | — | débil (mismo signo, t bajo 1,5) | sí |

**Cripto** — ⚪ **Descartado**: no se vio de forma clara.

| Plazo | Veces | Exceso | Sube (normal) | t | ¿Real? | Costos |
|---|---|---|---|---|---|---|
| 5 días | 63 | +1.68% | 68% (49%) | 1.2 | — | sí |
| 10 días | 61 | +2.23% | 67% (49%) | 1.4 | — | sí |
| 20 días | 61 | +0.06% | 54% (48%) | 0.0 | — | no |
| 60 días | 60 | +6.66% | 60% (50%) | 0.9 | — | sí |

## P10 · RSI14 < 30 (1er día)

RSI de 14 por debajo de 30.

- Regla exacta: `RSI14_t < 30 (RSI de Wilder, media exponencial alfa=1/14)` (primer día de cada racha bajo 30).

**Acciones** — 🟡 **Dudoso**: se vio claro en uno solo de los dos períodos.

| Plazo | Veces | Exceso | Sube (normal) | t | ¿Real? | ETFs | Costos |
|---|---|---|---|---|---|---|---|
| 5 días | 2646 | +0.40% | 58% (55%) | 2.0 | — | sí | no |
| 10 días | 2635 | +1.24% | 58% (56%) | 4.2 | ✔ | sí | sí |
| 20 días | 2617 | +1.22% | 59% (58%) | 2.5 | — | sí | sí |
| 60 días | 2591 | +2.51% | 66% (62%) | 2.3 | — | sí | sí |

**Cripto** — ⚪ **Descartado**: no se vio de forma clara.

| Plazo | Veces | Exceso | Sube (normal) | t | ¿Real? | Costos |
|---|---|---|---|---|---|---|
| 5 días | 258 | +0.62% | 53% (49%) | 0.5 | — | sí |
| 10 días | 258 | +0.42% | 53% (49%) | 0.2 | — | sí |
| 20 días | 252 | +0.26% | 54% (48%) | 0.1 | — | sí |
| 60 días | 246 | +1.39% | 53% (48%) | 0.2 | — | sí |

## P11 · RSI14 > 70 (1er día)

RSI de 14 por encima de 70.

- Regla exacta: `RSI14_t > 70 (RSI de Wilder)` (primer día de cada racha sobre 70).

**Acciones** — ⚪ **Descartado**: no se vio de forma clara.

| Plazo | Veces | Exceso | Sube (normal) | t | ¿Real? | ETFs | Costos |
|---|---|---|---|---|---|---|---|
| 5 días | 5875 | -0.23% | 54% (55%) | -2.6 | — | sí | no (exceso ≤ 0) |
| 10 días | 5873 | -0.53% | 56% (57%) | -3.0 | ✔ | sí | no (exceso ≤ 0) |
| 20 días | 5855 | -0.67% | 59% (59%) | -2.3 | — | sí | no (exceso ≤ 0) |
| 60 días | 5810 | -1.86% | 63% (64%) | -2.6 | — | sí | no (exceso ≤ 0) |

**Cripto** — ⚪ **Descartado**: no se vio de forma clara.

| Plazo | Veces | Exceso | Sube (normal) | t | ¿Real? | Costos |
|---|---|---|---|---|---|---|
| 5 días | 400 | +1.19% | 56% (50%) | 1.4 | — | sí |
| 10 días | 400 | -0.71% | 56% (50%) | -0.5 | — | no (exceso ≤ 0) |
| 20 días | 400 | -1.49% | 56% (49%) | -0.6 | — | no (exceso ≤ 0) |
| 60 días | 400 | -15.06% | 51% (50%) | -1.8 | — | no (exceso ≤ 0) |

## P12 · Nuevo máximo de 1 año

Nuevo máximo de 1 año (cierre).

- Regla exacta: `c_t > máx(c_{t-A} … c_{t-1})` (primer día de cada racha de nuevos máximos).

**Acciones** — ⚪ **Descartado**: no se vio de forma clara.

| Plazo | Veces | Exceso | Sube (normal) | t | ¿Real? | ETFs | Costos |
|---|---|---|---|---|---|---|---|
| 5 días | 9663 | -0.16% | 55% (56%) | -1.9 | — | sí | no (exceso ≤ 0) |
| 10 días | 9660 | -0.60% | 57% (58%) | -3.4 | ✔ | sí | no (exceso ≤ 0) |
| 20 días | 9637 | -0.72% | 59% (60%) | -2.5 | — | sí | no (exceso ≤ 0) |
| 60 días | 9584 | -2.23% | 63% (65%) | -2.7 | — | sí | no (exceso ≤ 0) |

**Cripto** — ⚪ **Descartado**: no se vio de forma clara.

| Plazo | Veces | Exceso | Sube (normal) | t | ¿Real? | Costos |
|---|---|---|---|---|---|---|
| 5 días | 249 | +1.49% | 58% (50%) | 1.5 | — | sí |
| 10 días | 249 | +1.39% | 57% (51%) | 0.7 | — | sí |
| 20 días | 249 | +1.41% | 57% (50%) | 0.4 | — | sí |
| 60 días | 249 | +0.17% | 55% (51%) | 0.0 | — | no |

## P13 · Nuevo mínimo de 1 año

Nuevo mínimo de 1 año (cierre).

- Regla exacta: `c_t < mín(c_{t-A} … c_{t-1})` (primer día de cada racha de nuevos mínimos).

**Acciones** — 🟡 **Dudoso**: se vio claro en uno solo de los dos períodos.

| Plazo | Veces | Exceso | Sube (normal) | t | ¿Real? | ETFs | Costos |
|---|---|---|---|---|---|---|---|
| 5 días | 1814 | +0.18% | 58% (54%) | 0.6 | — | débil (mismo signo, t bajo 1,5) | no |
| 10 días | 1798 | +1.46% | 58% (56%) | 2.9 | — | débil (mismo signo, t bajo 1,5) | sí |
| 20 días | 1786 | +1.86% | 62% (57%) | 2.2 | — | débil (mismo signo, t bajo 1,5) | sí |
| 60 días | 1761 | +4.76% | 63% (61%) | 2.6 | — | sí | sí |

**Cripto** — ⚪ **Descartado**: no se vio de forma clara.

| Plazo | Veces | Exceso | Sube (normal) | t | ¿Real? | Costos |
|---|---|---|---|---|---|---|
| 5 días | 150 | -0.33% | 53% (48%) | -0.3 | — | no (exceso ≤ 0) |
| 10 días | 146 | +0.15% | 61% (48%) | 0.1 | — | no |
| 20 días | 144 | +0.08% | 56% (47%) | 0.0 | — | no |
| 60 días | 143 | -1.40% | 60% (48%) | -0.3 | — | no (exceso ≤ 0) |

## P14 · 1ª caída > 20% desde máx. 1 año

Primera vez que cae más de 20% desde su máximo de 1 año.

- Regla exacta: `c_t / máx(c_{t-A+1} … c_t) - 1 < -0,20, con el episodio 'armado'` (una vez por episodio; se rearma recién cuando el cierre hace un nuevo máximo de 1 año).

**Acciones** — ⚪ **Descartado**: no se vio de forma clara.

| Plazo | Veces | Exceso | Sube (normal) | t | ¿Real? | ETFs | Costos |
|---|---|---|---|---|---|---|---|
| 5 días | 467 | +0.25% | 56% (54%) | 0.6 | — | sí | no |
| 10 días | 465 | -0.05% | 55% (56%) | -0.1 | — | débil (mismo signo, t bajo 1,5) | no (exceso ≤ 0) |
| 20 días | 463 | -1.06% | 56% (57%) | -1.2 | — | no (signo opuesto) | no (exceso ≤ 0) |
| 60 días | 458 | +2.38% | 66% (62%) | 1.4 | — | débil (mismo signo, t bajo 1,5) | sí |

**Cripto** — ⚪ **Descartado**: no se vio de forma clara.

| Plazo | Veces | Exceso | Sube (normal) | t | ¿Real? | Costos |
|---|---|---|---|---|---|---|
| 5 días | 65 | +3.49% | 65% (49%) | 1.4 | — | sí |
| 10 días | 65 | +5.11% | 54% (49%) | 1.3 | — | sí |
| 20 días | 65 | +10.18% | 58% (48%) | 1.4 | — | sí |
| 60 días | 65 | +32.59% | 51% (49%) | 1.0 | — | sí |

## P15 · Tras P14, 1er cierre > media 20

Después de un P14, la primera vez que cierra arriba de la media de 20.

- Regla exacta: `c_t > SMA20_t, en un día posterior al P14 y antes de un nuevo máximo de 1 año` (una vez por episodio de P14).

**Acciones** — ⚪ **Descartado**: no se vio de forma clara.

| Plazo | Veces | Exceso | Sube (normal) | t | ¿Real? | ETFs | Costos |
|---|---|---|---|---|---|---|---|
| 5 días | 461 | -0.55% | 51% (54%) | -1.4 | — | no (signo opuesto) | no (exceso ≤ 0) |
| 10 días | 460 | -0.95% | 55% (56%) | -1.2 | — | débil (mismo signo, t bajo 1,5) | no (exceso ≤ 0) |
| 20 días | 459 | -0.99% | 56% (57%) | -1.2 | — | débil (mismo signo, t bajo 1,5) | no (exceso ≤ 0) |
| 60 días | 457 | +2.63% | 63% (62%) | 1.4 | — | no (signo opuesto) | sí |

**Cripto** — ⚪ **Descartado**: no se vio de forma clara.

| Plazo | Veces | Exceso | Sube (normal) | t | ¿Real? | Costos |
|---|---|---|---|---|---|---|
| 5 días | 65 | +1.56% | 49% (49%) | 0.7 | — | sí |
| 10 días | 65 | +1.01% | 32% (49%) | 0.2 | — | sí |
| 20 días | 65 | +11.90% | 46% (48%) | 1.0 | — | sí |
| 60 días | 65 | +27.69% | 45% (49%) | 0.9 | — | sí |

## P16 · Volumen > 3x prom. 20, con suba

Volumen mayor a 3 veces el promedio de 20 días, en un día de suba.

- Regla exacta: `v_t > 3 × promedio(v_{t-20} … v_{t-1}) y r_t > 0` (primer día de cada racha en que se cumple).

**Acciones** — ⚪ **Descartado**: no se vio de forma clara.

| Plazo | Veces | Exceso | Sube (normal) | t | ¿Real? | ETFs | Costos |
|---|---|---|---|---|---|---|---|
| 5 días | 1227 | +0.01% | 53% (54%) | 0.0 | — | sí | no |
| 10 días | 1227 | -0.36% | 56% (55%) | -1.0 | — | no (signo opuesto) | no (exceso ≤ 0) |
| 20 días | 1227 | -0.58% | 59% (57%) | -1.2 | — | no (signo opuesto) | no (exceso ≤ 0) |
| 60 días | 1220 | -1.66% | 60% (61%) | -1.4 | — | no (signo opuesto) | no (exceso ≤ 0) |

**Cripto** — ⚪ **Descartado**: no se vio de forma clara.

| Plazo | Veces | Exceso | Sube (normal) | t | ¿Real? | Costos |
|---|---|---|---|---|---|---|
| 5 días | 208 | +3.35% | 55% (48%) | 1.3 | — | sí |
| 10 días | 208 | +3.15% | 58% (48%) | 1.4 | — | sí |
| 20 días | 208 | +2.89% | 57% (47%) | 0.7 | — | sí |
| 60 días | 208 | -4.67% | 53% (48%) | -0.4 | — | no (exceso ≤ 0) |

## P17 · Volumen > 3x prom. 20, con baja

Volumen mayor a 3 veces el promedio de 20 días, en un día de baja.

- Regla exacta: `v_t > 3 × promedio(v_{t-20} … v_{t-1}) y r_t < 0` (primer día de cada racha en que se cumple).

**Acciones** — ⚪ **Descartado**: no se vio de forma clara.

| Plazo | Veces | Exceso | Sube (normal) | t | ¿Real? | ETFs | Costos |
|---|---|---|---|---|---|---|---|
| 5 días | 1296 | -0.29% | 51% (54%) | -1.3 | — | no (signo opuesto) | no (exceso ≤ 0) |
| 10 días | 1295 | -0.31% | 50% (56%) | -0.9 | — | sí | no (exceso ≤ 0) |
| 20 días | 1283 | -0.54% | 55% (58%) | -1.2 | — | débil (mismo signo, t bajo 1,5) | no (exceso ≤ 0) |
| 60 días | 1268 | +0.02% | 63% (62%) | 0.0 | — | no (signo opuesto) | no |

**Cripto** — ⚪ **Descartado**: no se vio de forma clara.

| Plazo | Veces | Exceso | Sube (normal) | t | ¿Real? | Costos |
|---|---|---|---|---|---|---|
| 5 días | 164 | -1.27% | 45% (49%) | -0.8 | — | no (exceso ≤ 0) |
| 10 días | 164 | +0.30% | 49% (49%) | 0.1 | — | sí |
| 20 días | 163 | -2.28% | 51% (48%) | -0.8 | — | no (exceso ≤ 0) |
| 60 días | 162 | -3.52% | 43% (49%) | -0.5 | — | no (exceso ≤ 0) |

## P18 · Compresión: rango 20d mínimo del año

Compresión: el rango de los últimos 20 días es el más chico del último año.

- Regla exacta: `R_t = (máx(high, 20) - mín(low, 20)) / c_t ; R_t ≤ mín(R_{t-A+1} … R_t)` (primer día de cada racha en que se cumple).

**Acciones** — ⚪ **Descartado**: no se vio de forma clara.

| Plazo | Veces | Exceso | Sube (normal) | t | ¿Real? | ETFs | Costos |
|---|---|---|---|---|---|---|---|
| 5 días | 1619 | -0.18% | 53% (55%) | -1.1 | — | sí | no (exceso ≤ 0) |
| 10 días | 1619 | -0.25% | 56% (57%) | -0.8 | — | débil (mismo signo, t bajo 1,5) | no (exceso ≤ 0) |
| 20 días | 1619 | -0.32% | 59% (59%) | -0.7 | — | sí | no (exceso ≤ 0) |
| 60 días | 1606 | -1.09% | 63% (63%) | -0.9 | — | débil (mismo signo, t bajo 1,5) | no (exceso ≤ 0) |

**Cripto** — ⚪ **Descartado**: no se vio de forma clara.

| Plazo | Veces | Exceso | Sube (normal) | t | ¿Real? | Costos |
|---|---|---|---|---|---|---|
| 5 días | 122 | -0.36% | 46% (49%) | -0.4 | — | no (exceso ≤ 0) |
| 10 días | 122 | -3.89% | 48% (49%) | -2.1 | — | no (exceso ≤ 0) |
| 20 días | 122 | -5.47% | 47% (48%) | -2.4 | — | no (exceso ≤ 0) |
| 60 días | 122 | -7.28% | 50% (50%) | -1.1 | — | no (exceso ≤ 0) |

