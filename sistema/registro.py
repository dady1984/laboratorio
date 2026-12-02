"""Registro hacia adelante: detección del día, expectativas del libro, entrada en t+1 y verificación a 5/10/20/60.

Archivos en ~/laboratorio/registro/ (fuera de git):
  eventos.csv          una fila por evento (fecha, activo, grupo, patrón) con lo que espera el libro y lo que pasó
  estado.json          último día procesado por activo (para no repetir y para ponerse al día si la Pi estuvo apagada)
  inicio.json          fecha desde la que cuenta el registro (real: 2026-11-30). Eventos anteriores no se registran.
  dias/AAAA-MM-DD.json resumen de cada corrida (lo que muestra /hoy)
  semanal/AAAA-MM-DD.txt informe semanal enviado
El % de aciertos que prometía la historia se guarda aparte, en informes/2026-11-30_base/historia_aciertos.json.
Pruebas y simulaciones nunca escriben acá (van a ~/laboratorio/pruebas/).
"""
import os

import numpy as np
import pandas as pd

from comun import (ANIO, AVISAN, CODIGOS, INFORME_BASE, INICIO_REAL, LIBRO_JSON, NOMBRES, PLAZOS, REGISTRO,
                   SIMULACION, UMBRAL_MUCHAS, detectar, grupo_analisis, guardar_json, leer_json)
import universo as U

EVENTOS = os.path.join(REGISTRO, "eventos.csv")
ESTADO = os.path.join(REGISTRO, "estado.json")
INICIO = os.path.join(REGISTRO, "inicio.json")
HISTORIA = os.path.join(INFORME_BASE, "historia_aciertos.json")

COLS_FECHA = ["fecha_senal", "fecha_entrada"] + [f"fecha_salida_{h}" for h in PLAZOS]


# ---------------------------------------------------------------- libro y bases (congelados en la investigación)
_libro = None
_bases = {}


def libro():
    global _libro
    if _libro is None:
        _libro = leer_json(LIBRO_JSON)
    return _libro


def esperado(grupo, patron):
    """Lo que promete el libro para (grupo, patrón): estado oficial y, por plazo, exceso por período,
    % de veces que subió vs lo normal, si se sostiene en ETFs y el signo esperado."""
    g = libro()["patrones"][patron]["grupos"][grupo]
    hist = historia()
    out = {"estado_oficial": g["estado_oficial"], "plazos": {}}
    for h in PLAZOS:
        x = g["plazos"].get(str(h), {})
        exc = x.get("exceso_periodo")
        out["plazos"][h] = {
            "exceso_periodo": exc, "pct_pos": x.get("pct_pos"), "base_pct_pos": x.get("base_pct_pos"),
            "sostiene_etf": x.get("sostiene_etf", "—"), "n_hist": x.get("n"),
            "signo": 0 if exc is None else int(np.sign(exc)),
            "hist_acierto": hist.get(f"{grupo}|{patron}|{h}")}
    return out


def base_media(grupo, tk, df=None):
    """Retorno medio a h ruedas comprando cualquier día (la misma base que usó la investigación).
    Monedas cripto sumadas después (fuera de la base): la base guardada en el alta (universo.BASES), calculada solo
    con velas hasta el día anterior al alta. Si no hay base guardada, se calcula con la serie CORTADA en esa misma
    fecha (nunca con velas posteriores: eso sería usar información del futuro)."""
    clave = f"{grupo}/{tk}"
    if clave not in _bases:
        m = _manifiesto()
        nueva = grupo == "cripto" and U.fuera_base(tk, m)
        b = leer_json(U.ruta_base(tk) if nueva else os.path.join(INFORME_BASE, "cache", f"{grupo}_{tk}_base.json"))
        if b:
            _bases[clave] = {int(x["plazo"]): x["media"] for x in b["base"]}
        elif df is not None:                     # activo sin base guardada: se calcula con la serie hasta el corte
            corte = U.corte_base(tk, m) if grupo == "cripto" else pd.Timestamp(U.CORTE_ORIGINALES)
            _bases[clave] = {int(x["plazo"]): x["media"] for x in U.calcular_base(df, corte, tk)["base"]}
        else:
            return {}
    return _bases[clave]


def _manifiesto():
    try:
        return U.D.manifiesto()
    except Exception:                                                # noqa: BLE001
        return {}


def es_nueva(grupo_datos, tk):
    """True si el activo es una cripto sumada después del libro (fuera de la base histórica)."""
    return grupo_datos == "cripto" and U.fuera_base(tk, _manifiesto())


def fuera_base_col(ev):
    """Columna fuera_base como bool (los eventos anteriores a la ampliación no la tienen: False)."""
    if "fuera_base" not in ev:
        return pd.Series(False, index=ev.index)
    return ev["fuera_base"].map(lambda v: str(v).strip().lower() in ("true", "1", "1.0")).astype(bool)


ETIQUETA_NUEVAS = "cripto nuevas (fuera de la base)"


def etiqueta_grupo(ev):
    """Grupo para contar: las cripto nuevas van aparte de las del libro."""
    return pd.Series([ETIQUETA_NUEVAS if n else g for g, n in zip(ev["grupo"], fuera_base_col(ev))], index=ev.index)


def historia():
    """% de eventos históricos cuyo exceso tuvo el signo del exceso por período del libro (lo que 'prometía' la historia)."""
    h = leer_json(HISTORIA)
    if h:
        return h
    ev = pd.read_parquet(os.path.join(INFORME_BASE, "eventos.parquet"))
    lib = leer_json(LIBRO_JSON)
    h = {}
    for (grupo, patron), g in ev.groupby(["grupo", "patron"]):
        for p in PLAZOS:
            exc = lib["patrones"][patron]["grupos"][grupo]["plazos"].get(str(p), {}).get("exceso_periodo")
            s = g[f"exc_{p}"].dropna()
            if exc is None or not len(s) or exc == 0:
                continue
            h[f"{grupo}|{patron}|{p}"] = round(float((np.sign(s) == np.sign(exc)).mean()), 4)
    guardar_json(HISTORIA, h)
    return h


def inicio():
    """{'inicio': 'AAAA-MM-DD', 'simulacion': bool}. El registro real se crea con INICIO_REAL; una simulación
    tiene que haber guardado el suyo (con simulacion=true) al crearse."""
    i = leer_json(INICIO)
    if i:
        return i
    if SIMULACION:
        raise RuntimeError(f"la carpeta de simulación {REGISTRO} no tiene inicio.json")
    i = {"inicio": INICIO_REAL, "simulacion": False,
         "nota": "registro hacia adelante; solo cuentan eventos con fecha de señal desde este día"}
    guardar_json(INICIO, i)
    return i


# ---------------------------------------------------------------- detección
def detectar_desde(df, grupo, despues_de):
    """Eventos (fecha, patrón) con fecha > despues_de. Usa detectar() de investigacion/patrones.py sobre TODA la
    historia, así la regla 'una vez por episodio' (inicio de racha, episodios de P14/P15) es idéntica."""
    s = detectar(df, ANIO[grupo])
    if despues_de is not None:
        s = s[s.index > pd.Timestamp(despues_de)]
    out = []
    for fecha, fila in s.iterrows():
        for cod in CODIGOS:
            if fila[cod]:
                out.append((fecha, cod))
    return out


# ---------------------------------------------------------------- registro
def leer_eventos():
    if not os.path.exists(EVENTOS):
        return pd.DataFrame(columns=["id"])
    ev = pd.read_csv(EVENTOS, dtype={"id": str, "activo": str})
    for c in COLS_FECHA:
        if c in ev:
            ev[c] = pd.to_datetime(ev[c])
    return ev


def guardar_eventos(ev):
    os.makedirs(REGISTRO, exist_ok=True)
    ev = ev.sort_values(["fecha_senal", "grupo", "activo", "patron"])
    ev.to_csv(EVENTOS + ".tmp", index=False, date_format="%Y-%m-%d", float_format="%.6g")
    os.replace(EVENTOS + ".tmp", EVENTOS)


def fila_evento(fecha, grupo_datos, tk, patron, df):
    """grupo_datos = carpeta de la serie (acciones/cripto). El evento se registra con el grupo de ANÁLISIS
    (comun.GRUPO_ANALISIS: IBIT -> cripto), que decide el libro, el día de muchas señales y si avisa."""
    grupo = grupo_analisis(grupo_datos, tk)
    e = esperado(grupo, patron)
    b = base_media(grupo_datos, tk, df)
    f = {"id": f"{fecha.date()}|{grupo}|{tk}|{patron}", "fecha_senal": fecha, "grupo": grupo, "datos": grupo_datos,
         "fuera_base": es_nueva(grupo_datos, tk),
         "activo": tk, "patron": patron, "nombre": NOMBRES[patron], "avisa": grupo == "acciones" and patron in AVISAN,
         "estado_oficial": e["estado_oficial"], "registrado": pd.Timestamp.now().isoformat(timespec="seconds"),
         "fecha_entrada": pd.NaT, "precio_entrada": np.nan}
    for h in PLAZOS:
        x = e["plazos"][h]
        f.update({f"esp_exc_{h}": x["exceso_periodo"], f"esp_pos_{h}": x["pct_pos"], f"base_pos_{h}": x["base_pct_pos"],
                  f"etf_{h}": x["sostiene_etf"], f"signo_{h}": x["signo"], f"hist_acierto_{h}": x["hist_acierto"],
                  f"base_media_{h}": b.get(h), f"fecha_salida_{h}": pd.NaT, f"ret_{h}": np.nan, f"exc_{h}": np.nan,
                  f"acierto_{h}": np.nan, f"verificado_{h}": None})
    return f


def marcar_muchas(ev):
    """Cuenta cuántos activos del grupo tuvieron el mismo patrón el mismo día. Las cripto nuevas (fuera de la base)
    se cuentan entre ellas y NUNCA marcan "día de muchas señales": el umbral de cripto (4) se fijó con las 7
    originales + IBIT y así sigue significando lo mismo."""
    if ev.empty:
        return ev
    nueva = fuera_base_col(ev)
    ev["fuera_base"] = nueva
    k = ev.assign(_n=nueva).groupby(["grupo", "_n", "patron", "fecha_senal"])["activo"].transform("count")
    ev["n_mismo_dia"] = k.astype(int)
    ev["muchas_senales"] = [(not n) and k_ >= UMBRAL_MUCHAS[g] for k_, g, n in zip(k, ev["grupo"], nueva)]
    return ev


def grupo_datos(r):
    """Carpeta de la serie de un evento (columna 'datos'; los eventos viejos no la tienen: usan 'grupo')."""
    d = r.get("datos")
    return d if isinstance(d, str) and d else r["grupo"]


def completar(ev, series, hoy):
    """Completa entrada (cierre de t+1) y verifica plazos vencidos. Devuelve (ev, lista de verificaciones nuevas)."""
    nuevas = []
    hoy_s = str(pd.Timestamp(hoy).date())
    for i, r in ev.iterrows():
        df = series.get(f"{grupo_datos(r)}/{r['activo']}")
        if df is None:
            continue
        idx = df.index
        pos = idx.searchsorted(r["fecha_senal"])
        if pos >= len(idx) or idx[pos] != r["fecha_senal"]:
            continue
        c = df["close"].values
        if pd.isna(r["fecha_entrada"]) and pos + 1 < len(idx):
            ev.at[i, "fecha_entrada"] = idx[pos + 1]
            ev.at[i, "precio_entrada"] = float(c[pos + 1])
        for h in PLAZOS:
            if pd.notna(r.get(f"ret_{h}")) or pos + 1 + h >= len(idx):
                continue
            ret = float(c[pos + 1 + h] / c[pos + 1] - 1)      # misma serie para entrada y salida (precios ajustados)
            bm = r.get(f"base_media_{h}")
            exc = ret - bm if pd.notna(bm) else np.nan
            sg = r.get(f"signo_{h}")
            acierto = float(np.sign(exc) == sg) if (pd.notna(exc) and sg) else np.nan
            ev.at[i, f"fecha_salida_{h}"] = idx[pos + 1 + h]
            ev.at[i, f"ret_{h}"] = ret
            ev.at[i, f"exc_{h}"] = exc
            ev.at[i, f"acierto_{h}"] = acierto
            ev.at[i, f"verificado_{h}"] = hoy_s
            nuevas.append({"id": r["id"], "plazo": h})
    return ev, nuevas


def acumulado(ev):
    """Tabla por grupo/patrón/plazo: casos verificados, aciertos hacia adelante y lo que prometía la historia."""
    filas = []
    if ev.empty or "patron" not in ev:
        return pd.DataFrame(filas)
    for (grupo, patron), g in ev.assign(_g=etiqueta_grupo(ev)).groupby(["_g", "patron"]):
        for h in PLAZOS:
            v = g[g[f"acierto_{h}"].notna()]
            filas.append({"grupo": grupo, "patron": patron, "plazo": h, "eventos": len(g), "verificados": len(v),
                          "aciertos": int(v[f"acierto_{h}"].sum()) if len(v) else 0,
                          "pct_aciertos": float(v[f"acierto_{h}"].mean()) if len(v) else None,
                          "pct_historia": g[f"hist_acierto_{h}"].dropna().iloc[0] if g[f"hist_acierto_{h}"].notna().any() else None,
                          "exceso_real_medio": float(v[f"exc_{h}"].mean()) if len(v) else None,
                          "exceso_libro": g[f"esp_exc_{h}"].dropna().iloc[0] if g[f"esp_exc_{h}"].notna().any() else None})
    return pd.DataFrame(filas)
