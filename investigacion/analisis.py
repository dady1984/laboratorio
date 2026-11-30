"""Análisis revisado (revisión 1 del informe base). No cambia la detección de patrones; solo cómo se resume y decide.

Qué mide el t:
  1. Los eventos se agrupan por período de calendario según la fecha de entrada (semana para 5d, mes para 10/20d,
     trimestre para 60d).
  2. En cada período se promedia el exceso de todos sus eventos (de todos los activos del grupo).
  3. El t es el test t de una muestra sobre esos promedios: t = media / (desvío / raíz(n_períodos)).
  Por eso el exceso que realmente se testea es el "exceso por período" (cada período pesa igual), no el
  "exceso por evento" (cada evento pesa igual). Si en un período hay muchos eventos con un resultado grande
  (crisis), el promedio por evento lo refleja mucho y el promedio por período poco: de ahí los signos distintos.
  Desde esta revisión, TODAS las decisiones usan el exceso por período (el mismo que el t).
"""
import numpy as np
import pandas as pd
from scipy import stats

from patrones import NOMBRES

PLAZOS = [5, 10, 20, 60]
CLUSTER = {5: "W", 10: "M", 20: "M", 60: "Q"}
COSTO = {"acciones": 0.01, "cripto": 0.002}          # ida y vuelta
ETFS = ["SPY", "QQQ", "DIA", "IWM", "EEM", "EWZ", "XLE", "XLF", "XLK", "GLD", "VIG"]
# Regla fijada originalmente: descubrir / confirmar
PERIODOS = {
    "acciones": (("2005-01-01", "2017-12-31"), ("2018-01-01", "2026-12-31")),
    "cripto": (("2018-01-01", "2022-12-31"), ("2023-01-01", "2026-12-31")),
}
PLAZO_CLASIF = 20
N_MIN, T_DESC, T_CONF = 30, 2.0, 1.5


def estadistica(sub: pd.DataFrame, h: int) -> dict:
    """Exceso por evento, exceso por período (el testeado) y su t / p."""
    sub = sub.dropna(subset=[f"exc_{h}"])
    out = {"n": len(sub), "n_periodos": 0, "exc_evento": np.nan, "exc_periodo": np.nan, "t": np.nan, "p": np.nan}
    if sub.empty:
        return out
    medias = sub.groupby(sub["fecha_entrada"].dt.to_period(CLUSTER[h]))[f"exc_{h}"].mean()
    out.update(n_periodos=len(medias), exc_evento=sub[f"exc_{h}"].mean(), exc_periodo=medias.mean())
    if len(medias) >= 5 and medias.std() > 0:
        t, p = stats.ttest_1samp(medias.values, 0.0)
        out.update(t=t, p=p)
    return out


def bh(p: pd.Series) -> pd.Series:
    """Benjamini-Hochberg."""
    q = pd.Series(np.nan, index=p.index)
    ok = p.dropna()
    if ok.empty:
        return q
    orden = ok.sort_values()
    n = len(orden)
    acum, vals = 1.0, {}
    for rango, (idx, val) in reversed(list(enumerate(orden.items(), start=1))):
        acum = min(acum, val * n / rango)
        vals[idx] = acum
    q.loc[list(vals)] = pd.Series(vals)
    return q


def resumir(ev: pd.DataFrame) -> pd.DataFrame:
    """Una fila por grupo × patrón × plazo. BH sobre todas las filas de este DataFrame (una familia)."""
    filas = []
    for (grupo, cod), g in ev.groupby(["grupo", "patron"]):
        corte = g["fecha_entrada"].median()
        for h in PLAZOS:
            sub = g.dropna(subset=[f"ret_{h}"])
            if sub.empty:
                continue
            e = estadistica(sub, h)
            m1 = estadistica(sub[sub["fecha_entrada"] <= corte], h)
            m2 = estadistica(sub[sub["fecha_entrada"] > corte], h)
            r = sub[f"ret_{h}"]
            por_act = sub.groupby("activo")[f"exc_{h}"].agg(["mean", "size"])
            por_act = por_act[por_act["size"] >= 3]["mean"]
            filas.append({
                "grupo": grupo, "patron": cod, "nombre": NOMBRES[cod], "plazo": h,
                "n_eventos": e["n"], "n_activos": sub["activo"].nunique(), "n_periodos": e["n_periodos"],
                "ret_medio": r.mean(), "ret_mediana": r.median(), "pct_pos": (r > 0).mean(),
                "base_pct_pos": sub[f"basepos_{h}"].mean(),
                "exceso_evento": e["exc_evento"], "exceso_periodo": e["exc_periodo"],
                "exceso_mediana": sub[f"exc_{h}"].median(),
                "t_cluster": e["t"], "p_valor": e["p"],
                "exc_periodo_1ra_mitad": m1["exc_periodo"], "exc_periodo_2da_mitad": m2["exc_periodo"],
                "pct_activos_exceso_pos": (por_act > 0).mean() if len(por_act) else np.nan,
            })
    res = pd.DataFrame(filas)
    res["q_bh"] = bh(res["p_valor"])
    misma = np.sign(res["exc_periodo_1ra_mitad"]) == np.sign(res["exc_periodo_2da_mitad"])
    res["misma_senal_mitades"] = misma & res["exc_periodo_1ra_mitad"].notna() & res["exc_periodo_2da_mitad"].notna()
    res["filtro_q_mitades"] = (res["q_bh"] < 0.10) & res["misma_senal_mitades"]
    res["costo_ida_vuelta"] = res["grupo"].map(COSTO)
    res["supera_costos"] = np.where(res["exceso_periodo"] <= 0, "no (exceso ≤ 0)",
                                    np.where(res["exceso_periodo"] > res["costo_ida_vuelta"], "sí", "no"))
    return res


def clasificar(ev: pd.DataFrame, plazo: int = PLAZO_CLASIF) -> pd.DataFrame:
    """Regla original. Literal: t > 2 al descubrir y t > 1,5 al confirmar (t con signo, o sea a favor de comprar)."""
    filas = []
    for (grupo, cod), g in ev.groupby(["grupo", "patron"]):
        (d0, d1), (c0, c1) = PERIODOS[grupo]
        fe = g["fecha_entrada"]
        d = estadistica(g[(fe >= d0) & (fe <= d1)], plazo)
        c = estadistica(g[(fe >= c0) & (fe <= c1)], plazo)
        cumple_d = d["n"] >= N_MIN and pd.notna(d["t"]) and d["t"] > T_DESC
        cumple_c = c["n"] >= N_MIN and pd.notna(c["t"]) and c["t"] > T_CONF
        misma = pd.notna(d["exc_periodo"]) and pd.notna(c["exc_periodo"]) and np.sign(d["exc_periodo"]) == np.sign(c["exc_periodo"])
        if cumple_d and cumple_c and misma:
            estado = "prometedor"
        elif cumple_d != cumple_c:
            estado = "dudoso"
        else:
            estado = "descartado"
        # lectura simétrica (solo informativa): lo mismo con |t|, para señales de "evitar"
        sd = d["n"] >= N_MIN and pd.notna(d["t"]) and abs(d["t"]) > T_DESC
        sc = c["n"] >= N_MIN and pd.notna(c["t"]) and abs(c["t"]) > T_CONF
        if sd and sc and misma:
            simetrico = "prometedor"
        elif sd != sc:
            simetrico = "dudoso"
        else:
            simetrico = "descartado"
        filas.append({"grupo": grupo, "patron": cod, "nombre": NOMBRES[cod], "plazo": plazo,
                      "desc_n": d["n"], "desc_exceso_periodo": d["exc_periodo"], "desc_t": d["t"],
                      "conf_n": c["n"], "conf_exceso_periodo": c["exc_periodo"], "conf_t": c["t"],
                      "mismo_signo": bool(misma), "estado_oficial": estado, "estado_simetrico_info": simetrico})
    return pd.DataFrame(filas)


def sostiene_etf(fila_todas, fila_etf) -> str:
    """¿El efecto de 'todas las acciones' aparece también solo en ETFs (que no tienen sesgo de supervivencia)?"""
    if fila_etf is None or pd.isna(fila_etf["exceso_periodo"]) or pd.isna(fila_todas["exceso_periodo"]):
        return "sin datos"
    if np.sign(fila_etf["exceso_periodo"]) != np.sign(fila_todas["exceso_periodo"]):
        return "no (signo opuesto)"
    if pd.notna(fila_etf["t_cluster"]) and abs(fila_etf["t_cluster"]) >= 1.5:
        return "sí"
    return "débil (mismo signo, t bajo 1,5)"
