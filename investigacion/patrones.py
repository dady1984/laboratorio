"""Paso 2: detección de patrones P1..P18. Definidos antes de ver resultados.

Regla general: cada señal del día t usa SOLO datos hasta el cierre de t.
Regla de eventos: cuenta el PRIMER día de cada racha en que la condición es verdadera
(condición verdadera en t y falsa en t-1), así un mismo episodio no se cuenta varias veces.

Desvío ("sigma"): desvío estándar de los retornos diarios de los últimos 60 días.
- Para movimientos de 1 día (P4, P5) se usa el sigma hasta t-1 (la volatilidad previa al movimiento).
- Para la caída de 5 días (P2) se usa el sigma hasta t-5 (previo a la ventana) escalado por sqrt(5).

"1 año" = 252 ruedas en acciones y 365 en cripto (que opera todos los días).
Medias, RSI y volumen se miden en ruedas (20/50/200/14/20) en ambos.
"""
import numpy as np
import pandas as pd

NOMBRES = {
    "P1": "5 días seguidos de baja",
    "P2": "Caída 5 días < -2σ",
    "P3": "P2 + día 6 en suba",
    "P4": "Caída 1 día < -3σ",
    "P5": "Suba 1 día > +3σ",
    "P6": "5 días seguidos de suba",
    "P7": "Cruce arriba de media 50",
    "P8": "Cruce dorado (50>200)",
    "P9": "Cruce de la muerte (50<200)",
    "P10": "RSI14 < 30 (1er día)",
    "P11": "RSI14 > 70 (1er día)",
    "P12": "Nuevo máximo de 1 año",
    "P13": "Nuevo mínimo de 1 año",
    "P14": "1ª caída > 20% desde máx. 1 año",
    "P15": "Tras P14, 1er cierre > media 20",
    "P16": "Volumen > 3x prom. 20, con suba",
    "P17": "Volumen > 3x prom. 20, con baja",
    "P18": "Compresión: rango 20d mínimo del año",
}
CODIGOS = list(NOMBRES)


def _inicio_racha(cond: pd.Series) -> pd.Series:
    cond = cond.fillna(False).astype(bool)
    return cond & ~cond.shift(1, fill_value=False)


def _racha(cond: pd.Series) -> pd.Series:
    """Largo de la racha de True consecutivos que termina en cada día."""
    cond = cond.fillna(False).astype(bool)
    grupo = (~cond).cumsum()
    return cond.astype(int).groupby(grupo).cumsum()


def _cruce_arriba(a: pd.Series, b: pd.Series) -> pd.Series:
    return (a > b) & (a.shift(1) <= b.shift(1))


def rsi_wilder(close: pd.Series, n: int = 14) -> pd.Series:
    d = close.diff()
    sube = d.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    baja = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    rs = sube / baja
    return 100 - 100 / (1 + rs)


def _episodios_drawdown(close: pd.Series, max1y: pd.Series, sma20: pd.Series):
    """P14: primera vez que el cierre cae >20% bajo el máximo de 1 año (se rearma al hacer nuevo máximo de 1 año).
    P15: dentro de ese episodio, el primer cierre por encima de la media de 20 posterior al día P14."""
    n = len(close)
    p14 = np.zeros(n, bool)
    p15 = np.zeros(n, bool)
    c, m, s = close.values, max1y.values, sma20.values
    armado, buscando15 = True, False
    for i in range(n):
        if np.isnan(m[i]):
            continue
        if c[i] >= m[i]:            # nuevo máximo de 1 año: termina el episodio
            armado, buscando15 = True, False
            continue
        if buscando15 and not np.isnan(s[i]) and c[i] > s[i]:
            p15[i] = True
            buscando15 = False
        if armado and c[i] / m[i] - 1 < -0.20:
            p14[i] = True
            armado, buscando15 = False, True
    return pd.Series(p14, close.index), pd.Series(p15, close.index)


def detectar(df: pd.DataFrame, anio: int) -> pd.DataFrame:
    """df con columnas open/high/low/close/volume, índice diario. Devuelve DataFrame booleano P1..P18."""
    c, h, l, v = df["close"], df["high"], df["low"], df["volume"]
    r = c.pct_change()
    sigma = r.rolling(60, min_periods=60).std()

    sma20 = c.rolling(20, min_periods=20).mean()
    sma50 = c.rolling(50, min_periods=50).mean()
    sma200 = c.rolling(200, min_periods=200).mean()
    rsi = rsi_wilder(c)

    baja = r < 0
    sube = r > 0
    r5 = c / c.shift(5) - 1
    p2_cond = r5 < -2 * sigma.shift(5) * np.sqrt(5)

    max_prev = c.shift(1).rolling(anio, min_periods=anio).max()   # máximo de 1 año sin incluir hoy
    min_prev = c.shift(1).rolling(anio, min_periods=anio).min()
    max1y_incl = c.rolling(anio, min_periods=anio).max()          # incluye hoy (para el drawdown)

    vol_prom = v.shift(1).rolling(20, min_periods=20).mean()
    vol_alto = (v > 3 * vol_prom) & (vol_prom > 0)

    rango20 = (h.rolling(20, min_periods=20).max() - l.rolling(20, min_periods=20).min()) / c
    rango_min_anio = rango20.rolling(anio, min_periods=anio).min()

    p14, p15 = _episodios_drawdown(c, max1y_incl, sma20)

    out = pd.DataFrame(index=df.index)
    out["P1"] = _racha(baja) == 5
    out["P2"] = _inicio_racha(p2_cond)
    out["P3"] = _inicio_racha(p2_cond.shift(1, fill_value=False) & sube)
    out["P4"] = _inicio_racha(r < -3 * sigma.shift(1))
    out["P5"] = _inicio_racha(r > 3 * sigma.shift(1))
    out["P6"] = _racha(sube) == 5
    out["P7"] = _cruce_arriba(c, sma50)
    out["P8"] = _cruce_arriba(sma50, sma200)
    out["P9"] = _cruce_arriba(sma200, sma50)
    out["P10"] = _inicio_racha(rsi < 30)
    out["P11"] = _inicio_racha(rsi > 70)
    out["P12"] = _inicio_racha(c > max_prev)
    out["P13"] = _inicio_racha(c < min_prev)
    out["P14"] = p14
    out["P15"] = p15
    out["P16"] = _inicio_racha(vol_alto & sube)
    out["P17"] = _inicio_racha(vol_alto & baja)
    out["P18"] = _inicio_racha((rango20 <= rango_min_anio) & rango_min_anio.notna())
    return out.fillna(False).astype(bool)
