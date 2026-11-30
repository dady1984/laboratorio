"""Actualización incremental de ~/laboratorio/datos/ (mismo formato que investigacion/descargar.py).

- Universo FIJO: los activos de datos/manifiesto.json (los mismos del libro). No se agregan activos nuevos.
- Cripto (Binance spot, ccxt): todos los días, solo velas diarias cerradas (fecha UTC < hoy UTC).
- Acciones (yfinance, auto_adjust=True): solo ruedas cerradas (se incluye el día D recién después de las
  16:30 de Nueva York de D). Fin de semana o feriado: no aparece fila nueva y no se hace nada.
- Se bajan los últimos días y se pisan las fechas que se solapan (Yahoo a veces corrige la última vela).
  Si los cierres solapados cambian más de 0,5% (ajuste por dividendo o split: Yahoo re-escala la historia),
  se vuelve a bajar la historia completa de ese activo para que toda la serie quede en la misma escala.
- Si un activo falla, se anota y se sigue con el resto.
"""
import json
import os
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd

from comun import DATOS, guardar_json, log

NY = ZoneInfo("America/New_York")
CIERRE_NY = (16, 30)
SOLAPE = 10                 # días de calendario hacia atrás que se vuelven a bajar
TOLERANCIA_AJUSTE = 0.005
PARES = {"BTC": "BTC/USDT", "ETH": "ETH/USDT", "SOL": "SOL/USDT", "XRP": "XRP/USDT", "BNB": "BNB/USDT",
         "ADA": "ADA/USDT", "DOGE": "DOGE/USDT"}


def manifiesto():
    return json.load(open(os.path.join(DATOS, "manifiesto.json"), encoding="utf-8"))


def ruta(grupo, tk):
    return os.path.join(DATOS, grupo, f"{tk}.parquet")


def cargar(grupo, tk):
    return pd.read_parquet(ruta(grupo, tk))


def _guardar(df, r):
    df.to_parquet(r + ".tmp")
    os.replace(r + ".tmp", r)


def ultima_rueda_cerrada(ahora=None):
    """Última fecha (naive) cuya rueda de NY ya cerró. No sabe de feriados: si no hubo rueda, Yahoo no trae fila."""
    ahora = (ahora or datetime.now(NY)).astimezone(NY)
    hoy = pd.Timestamp(ahora.date())
    return hoy if (ahora.hour, ahora.minute) >= CIERRE_NY else hoy - pd.Timedelta(days=1)


def _bajar_cripto(ex, par, desde):
    hoy = pd.Timestamp.now("UTC").tz_localize(None).normalize()
    filas, ms = [], ex.parse8601(desde.strftime("%Y-%m-%dT00:00:00Z"))
    while True:
        lote = ex.fetch_ohlcv(par, "1d", since=ms, limit=1000)
        if not lote:
            break
        filas += lote
        ms = lote[-1][0] + 86_400_000
        if len(lote) < 1000:
            break
        time.sleep(ex.rateLimit / 1000)
    df = pd.DataFrame(filas, columns=["ts", "open", "high", "low", "close", "volume"])
    df["date"] = pd.to_datetime(df["ts"], unit="ms").dt.normalize()
    df = df.drop(columns="ts").drop_duplicates("date").set_index("date").sort_index()
    return df[df.index < hoy]           # sin la vela del día en curso (incompleta)


def _bajar_accion(tk, desde):
    import yfinance as yf
    df = yf.download(tk, start=desde.strftime("%Y-%m-%d"), auto_adjust=True, progress=False, threads=False)
    if df is None or df.empty:
        return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    df = df.rename(columns=str.lower)[["open", "high", "low", "close", "volume"]].dropna(subset=["close"])
    df.index = pd.to_datetime(df.index).tz_localize(None).normalize()
    df.index.name = "date"
    return df[df.index <= ultima_rueda_cerrada()]


def _unir(viejo, nuevo):
    """(df combinado, cambió_escala). Pisa el solape con lo nuevo."""
    comun = viejo.index.intersection(nuevo.index)[:-1]   # la última fecha vieja puede no haber sido definitiva
    if len(comun):
        dif = (nuevo.loc[comun, "close"] / viejo.loc[comun, "close"] - 1).abs().max()
        if dif > TOLERANCIA_AJUSTE:
            return None, True
    df = pd.concat([viejo[~viejo.index.isin(nuevo.index)], nuevo[viejo.columns]]).sort_index()
    df.index.name = "date"
    return df, False


def actualizar(grupos=("cripto", "acciones")):
    """Devuelve {'nuevas': {grupo/tk: n filas nuevas}, 'errores': {tk: texto}, 'rehechos': [tk], 'ultimo': {grupo/tk: fecha}}."""
    m = manifiesto()
    out = {"nuevas": {}, "errores": {}, "rehechos": [], "ultimo": {}}
    ex = None
    for grupo in grupos:
        for tk in sorted(m.get(grupo, {})):
            clave = f"{grupo}/{tk}"
            try:
                viejo = cargar(grupo, tk)
                corte = (pd.Timestamp.now("UTC").tz_localize(None).normalize() - pd.Timedelta(days=1)
                         if grupo == "cripto" else ultima_rueda_cerrada())
                viejo = viejo[viejo.index <= corte]   # descarta velas que se guardaron sin estar cerradas
                desde = viejo.index[-1] - pd.Timedelta(days=SOLAPE)
                if grupo == "cripto":
                    if ex is None:
                        import ccxt
                        ex = ccxt.binance({"enableRateLimit": True})
                    nuevo = _bajar_cripto(ex, PARES.get(tk, f"{tk}/USDT"), desde)
                else:
                    nuevo = _bajar_accion(tk, desde)
                if nuevo.empty:
                    raise RuntimeError("la fuente no devolvió datos")
                df, reescala = _unir(viejo, nuevo)
                if reescala:
                    log(f"datos {clave}: cambió la escala (dividendo/split), bajo la historia completa")
                    inicio = pd.Timestamp(m[grupo][tk]["desde"])
                    df = (_bajar_cripto(ex, PARES.get(tk, f"{tk}/USDT"), inicio) if grupo == "cripto"
                          else _bajar_accion(tk, inicio))
                    if len(df) < len(viejo) * 0.98:
                        raise RuntimeError(f"historia completa sospechosa ({len(df)} filas vs {len(viejo)})")
                    out["rehechos"].append(clave)
                n_nuevas = int((df.index > viejo.index[-1]).sum())
                _guardar(df, ruta(grupo, tk))
                m[grupo][tk].update(hasta=str(df.index[-1].date()), dias=len(df))
                out["nuevas"][clave] = n_nuevas
                out["ultimo"][clave] = str(df.index[-1].date())
                if grupo == "acciones":
                    time.sleep(0.3)
            except Exception as e:                                   # noqa: BLE001
                out["errores"][clave] = f"{type(e).__name__}: {e}"[:200]
                log(f"datos {clave}: ERROR {type(e).__name__}: {str(e)[:120]} (sigo con el resto)")
    m["actualizado"] = pd.Timestamp.now().isoformat(timespec="seconds")
    m["errores_diario"] = out["errores"]
    guardar_json(os.path.join(DATOS, "manifiesto.json"), m)
    log(f"datos: {sum(1 for v in out['nuevas'].values() if v)} activos con velas nuevas, "
        f"{len(out['errores'])} con error, {len(out['rehechos'])} rehechos")
    return out
