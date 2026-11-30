"""Paso 1: descarga datos diarios y los guarda en ~/laboratorio/datos/.

- Cripto: Binance spot vía ccxt, desde 2018-01-01 (o desde que existe el par).
- Acciones: yfinance con precios ajustados (auto_adjust=True), desde 2005-01-01.
De ~/mercado solo se LEE la lista de CEDEARs (universo.json, cartera.json y la lista fija del bot).
"""
import ast
import json
import os
import re
import time

import ccxt
import pandas as pd
import yfinance as yf

BASE = os.path.expanduser("~/laboratorio")
DATOS = os.path.join(BASE, "datos")
MERCADO = os.path.expanduser("~/mercado")
MIN_ANIOS = 2.0

CRIPTO = ["BTC/USDT", "ETH/USDT", "SOL/USDT", "XRP/USDT", "BNB/USDT", "ADA/USDT", "DOGE/USDT"]
EXTRAS = ["SPY", "QQQ", "GGAL", "YPF"]

# No son CEDEARs de acciones/ETFs del exterior (bonos, ONs, acciones locales, fondos locales).
EXCLUIR = {"MERV", "PNIZF", "DNCBD", "MGCVO", "TLCPD", "TLCPO", "TTCDD",
           "VSCVD", "VSCVO", "VSCXC", "VSCXD", "VSCXO"}
# Ticker del CEDEAR (sin .BA) -> ticker original en Yahoo, cuando difieren.
MAPA = {"BRKB": "BRK-B"}


def _lista_fija_mercado():
    """Lee SCAN_UNIVERSO_RESPALDO y LOCALES del bot sin importarlo (parseo del texto)."""
    src = open(os.path.join(MERCADO, "alertas_mercado_v3.py"), encoding="utf-8").read()
    arbol = ast.parse(src)
    out = {}
    for nodo in arbol.body:
        if isinstance(nodo, ast.Assign) and isinstance(nodo.targets[0], ast.Name):
            nombre = nodo.targets[0].id
            if nombre in ("SCAN_UNIVERSO_RESPALDO", "LOCALES"):
                out[nombre] = ast.literal_eval(nodo.value)
    return list(out.get("SCAN_UNIVERSO_RESPALDO", [])), set(out.get("LOCALES", set()))


def lista_acciones():
    fija, locales = _lista_fija_mercado()
    u = json.load(open(os.path.join(MERCADO, "universo.json"), encoding="utf-8"))
    c = json.load(open(os.path.join(MERCADO, "cartera.json"), encoding="utf-8"))
    crudos = set(fija) | set(u.get("tickers", [])) | set(u.get("anterior", [])) | set(c.get("posiciones", {}))
    bases = {t[:-3] if t.endswith(".BA") else t for t in crudos}
    orig = set()
    for b in bases:
        # variantes en dólares (D) / cable (C) del mismo CEDEAR: AMZND -> AMZN
        if re.fullmatch(r"[A-Z]+[DC]", b) and b[:-1] in bases:
            b = b[:-1]
        if b in EXCLUIR or b in locales or b[:-1] in locales:
            continue
        orig.add(MAPA.get(b, b))
    return sorted(orig | set(EXTRAS)), sorted(crudos)


def bajar_cripto(ex, par):
    desde = ex.parse8601("2018-01-01T00:00:00Z")
    filas = []
    while True:
        lote = ex.fetch_ohlcv(par, "1d", since=desde, limit=1000)
        if not lote:
            break
        filas += lote
        desde = lote[-1][0] + 86_400_000
        if len(lote) < 1000:
            break
        time.sleep(ex.rateLimit / 1000)
    df = pd.DataFrame(filas, columns=["ts", "open", "high", "low", "close", "volume"])
    df["date"] = pd.to_datetime(df["ts"], unit="ms").dt.normalize()
    df = df.drop(columns="ts").drop_duplicates("date").set_index("date").sort_index()
    hoy = pd.Timestamp.now('UTC').tz_localize(None).normalize()
    return df[df.index < hoy]  # sin la vela del día en curso (incompleta)


def bajar_accion(tk):
    df = yf.download(tk, start="2005-01-01", auto_adjust=True, progress=False, threads=False)
    if df is None or df.empty:
        return None
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    df = df.rename(columns=str.lower)[["open", "high", "low", "close", "volume"]].dropna(subset=["close"])
    df.index = pd.to_datetime(df.index).tz_localize(None).normalize()
    df.index.name = "date"
    return df


def _guardar_manifiesto(m):
    tmp = os.path.join(DATOS, "manifiesto.json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(m, f, ensure_ascii=False, indent=1)
    os.replace(tmp, os.path.join(DATOS, "manifiesto.json"))


def _guardar_parquet(df, ruta):
    tmp = ruta + ".tmp"
    df.to_parquet(tmp)
    os.replace(tmp, ruta)   # atómico: nunca queda un parquet a medio escribir


def main(log=print):
    """Reanudable: saltea lo que ya figura en manifiesto.json (bajado o descartado) y guarda tras cada activo.
    Los errores de red NO se marcan como descartados: se reintentan en la próxima corrida."""
    os.makedirs(os.path.join(DATOS, "cripto"), exist_ok=True)
    os.makedirs(os.path.join(DATOS, "acciones"), exist_ok=True)
    ruta_m = os.path.join(DATOS, "manifiesto.json")
    m = json.load(open(ruta_m, encoding="utf-8")) if os.path.exists(ruta_m) else {}
    m.setdefault("min_anios", MIN_ANIOS)
    for k in ("cripto", "acciones", "descartados"):
        m.setdefault(k, {})
    m["errores"] = {}

    def hecho(grupo, tk):
        ok = tk in m[grupo] and os.path.exists(os.path.join(DATOS, grupo, f"{tk}.parquet"))
        return ok or tk in m["descartados"]

    def registrar(grupo, tk, df):
        anios = (df.index[-1] - df.index[0]).days / 365.25 if len(df) else 0
        if anios < MIN_ANIOS:
            m["descartados"][tk] = f"solo {anios:.1f} años"
            log(f"{grupo} {tk}: descartado (solo {anios:.1f} años)")
        else:
            _guardar_parquet(df, os.path.join(DATOS, grupo, f"{tk}.parquet"))
            m[grupo][tk] = {"desde": str(df.index[0].date()), "hasta": str(df.index[-1].date()), "dias": len(df)}
            log(f"{grupo} {tk}: {len(df)} días desde {df.index[0].date()}")
        m["actualizado"] = pd.Timestamp.now().isoformat(timespec="seconds")
        _guardar_manifiesto(m)

    ex = ccxt.binance({"enableRateLimit": True})
    for par in CRIPTO:
        sym = par.split("/")[0]
        if hecho("cripto", sym):
            log(f"cripto {sym}: ya estaba, salteo")
            continue
        try:
            registrar("cripto", sym, bajar_cripto(ex, par))
        except Exception as e:
            m["errores"][sym] = f"{type(e).__name__}: {e}"[:200]
            log(f"cripto {sym}: ERROR {type(e).__name__} (se reintenta en la próxima corrida)")

    acciones, crudos = lista_acciones()
    m["cedears_leidos_de_mercado"] = crudos
    for tk in acciones:
        if hecho("acciones", tk):
            log(f"acciones {tk}: ya estaba, salteo")
            continue
        try:
            df = bajar_accion(tk)
        except Exception as e:
            m["errores"][tk] = f"{type(e).__name__}: {e}"[:200]
            log(f"acciones {tk}: ERROR {type(e).__name__} (se reintenta en la próxima corrida)")
            continue
        if df is None or df.empty:
            m["descartados"][tk] = "sin datos en Yahoo"
            log(f"acciones {tk}: descartado (sin datos en Yahoo)")
            _guardar_manifiesto(m)
            continue
        registrar("acciones", tk, df)
        time.sleep(0.5)

    _guardar_manifiesto(m)
    log(f"descarga: {len(m['cripto'])} cripto, {len(m['acciones'])} acciones, "
        f"{len(m['descartados'])} descartados, {len(m['errores'])} con error")
    return m


if __name__ == "__main__":
    main()
