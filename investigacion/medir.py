"""Paso 3: mide qué hizo el precio después de cada patrón. Solo estadística.

- Señal detectada al cierre de t; entrada al cierre de t+1; salida al cierre de t+1+h, con h = 5, 10, 20, 60 ruedas.
- Base incondicional: el retorno a h ruedas comprando al cierre de CUALQUIER día del mismo activo.
- Exceso = retorno del evento − retorno medio incondicional de ese activo a ese plazo.
- Significancia: los eventos se superponen en el tiempo (otros activos el mismo día, plazos que se pisan),
  así que se agrupan por período de calendario (semana para 5d, mes para 10/20d, trimestre para 60d),
  se promedia el exceso de cada período y el test t se hace sobre esos promedios. Después se corrige por
  comparaciones múltiples (Benjamini-Hochberg, q < 0,10) sobre todas las pruebas.
"""
import json
import os
import sys

import numpy as np
import pandas as pd
from scipy import stats

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from patrones import CODIGOS, NOMBRES, detectar  # noqa: E402

BASE = os.path.expanduser("~/laboratorio")
DATOS = os.path.join(BASE, "datos")
SALIDA = os.path.join(BASE, "informes", "2026-11-30_base")
PLAZOS = [5, 10, 20, 60]
CLUSTER = {5: "W", 10: "M", 20: "M", 60: "Q"}
ANIO = {"cripto": 365, "acciones": 252}


def cargar():
    for grupo in ("cripto", "acciones"):
        carpeta = os.path.join(DATOS, grupo)
        for f in sorted(os.listdir(carpeta)):
            if f.endswith(".parquet"):
                yield grupo, f[:-8], pd.read_parquet(os.path.join(carpeta, f))


def procesar_activo(grupo, tk, df):
    c = df["close"]
    señales = detectar(df, ANIO[grupo])
    fwd, base = {}, []
    for h in PLAZOS:
        # retorno comprando al cierre de t+1 y vendiendo al cierre de t+1+h, indexado en t
        fwd[h] = (c.shift(-(1 + h)) / c.shift(-1) - 1)
        incond = (c.shift(-h) / c - 1).dropna()
        base.append({"grupo": grupo, "activo": tk, "plazo": h, "n": len(incond),
                     "media": incond.mean(), "mediana": incond.median(), "pct_pos": (incond > 0).mean()})
    base_media = {b["plazo"]: b["media"] for b in base}
    base_pos = {b["plazo"]: b["pct_pos"] for b in base}

    filas = []
    for cod in CODIGOS:
        idx = np.flatnonzero(señales[cod].values)
        for i in idx:
            fila = {"grupo": grupo, "activo": tk, "patron": cod, "fecha_senal": df.index[i],
                    "fecha_entrada": df.index[i + 1] if i + 1 < len(df) else pd.NaT}
            for h in PLAZOS:
                r = fwd[h].iloc[i]
                fila[f"ret_{h}"] = r
                fila[f"exc_{h}"] = r - base_media[h] if pd.notna(r) else np.nan
                fila[f"basepos_{h}"] = base_pos[h]
            filas.append(fila)
    return filas, base


def resumir(ev):
    """Desde la revisión 1 el resumen lo hace analisis.resumir (exceso por período = el testeado)."""
    import analisis
    return analisis.resumir(ev)


def _procesar_con_cache(grupo, tk, df, log):
    """Guarda los eventos y la base de cada activo apenas termina; si ya están (y el dato no cambió), los reusa."""
    cache = os.path.join(SALIDA, "cache")
    os.makedirs(cache, exist_ok=True)
    f_ev = os.path.join(cache, f"{grupo}_{tk}_eventos.parquet")
    f_base = os.path.join(cache, f"{grupo}_{tk}_base.json")
    firma = f"{len(df)}|{df.index[-1].date()}|{float(df['close'].iloc[-1]):.6g}"
    if os.path.exists(f_ev) and os.path.exists(f_base):
        b = json.load(open(f_base, encoding="utf-8"))
        if b.get("firma") == firma:
            log(f"patrones {grupo} {tk}: ya estaba, salteo")
            return pd.read_parquet(f_ev), b["base"]
    filas, base = procesar_activo(grupo, tk, df)
    ev = pd.DataFrame(filas)
    ev.to_parquet(f_ev + ".tmp")
    os.replace(f_ev + ".tmp", f_ev)
    with open(f_base + ".tmp", "w", encoding="utf-8") as f:
        json.dump({"firma": firma, "base": base}, f)
    os.replace(f_base + ".tmp", f_base)
    log(f"patrones {grupo} {tk}: {len(ev)} eventos")
    return ev, base


def main(log=print):
    os.makedirs(SALIDA, exist_ok=True)
    eventos, bases = [], []
    for grupo, tk, df in cargar():
        ev_a, b = _procesar_con_cache(grupo, tk, df, log)
        eventos.append(ev_a)
        bases += b
    ev = pd.concat(eventos, ignore_index=True)
    ev.to_parquet(os.path.join(SALIDA, "eventos.parquet"))
    pd.DataFrame(bases).to_csv(os.path.join(SALIDA, "base_incondicional.csv"), index=False)

    res = resumir(ev)
    res.to_csv(os.path.join(SALIDA, "resumen.csv"), index=False, float_format="%.5f")

    por_act = []
    for (grupo, tk, cod), g in ev.groupby(["grupo", "activo", "patron"]):
        fila = {"grupo": grupo, "activo": tk, "patron": cod}
        for h in PLAZOS:
            s = g[f"ret_{h}"].dropna()
            fila[f"n_{h}"] = len(s)
            fila[f"ret_medio_{h}"] = s.mean() if len(s) else np.nan
            fila[f"pct_pos_{h}"] = (s > 0).mean() if len(s) else np.nan
            fila[f"exceso_medio_{h}"] = g[f"exc_{h}"].dropna().mean() if len(s) else np.nan
        por_act.append(fila)
    pd.DataFrame(por_act).to_csv(os.path.join(SALIDA, "por_activo.csv"), index=False, float_format="%.5f")
    log(f"medición: {len(ev)} eventos, {len(res)} pruebas, {int(res['filtro_q_mitades'].sum())} pasan q+mitades")
    return ev, res


if __name__ == "__main__":
    main()
