"""Universo cripto ampliado: las 7 monedas del libro + las de la whitelist del bot de 15 de Freqtrade.

- Las 7 originales (BTC, ETH, SOL, XRP, BNB, ADA, DOGE) son las que armaron el libro de cripto. Las que se suman
  después quedan marcadas en datos/manifiesto.json con "fuera_base": true (el libro NO se recalcula: siguen las
  mismas expectativas y estados oficiales de cripto, pero sus eventos se cuentan aparte).
- Alta: se baja la historia diaria completa de Binance (velas cerradas) y se calcula la "base" (retorno medio
  comprando un día cualquiera, misma fórmula que investigacion/medir.py) SOLO con velas hasta el día anterior al
  alta, para que no use información del futuro. Se guarda en informes/2026-12-01_cripto_ampliada/bases/.
- Los eventos de una moneda nueva cuentan desde su fecha de alta (nunca antes).
- Revisión MENSUAL (primera corrida diaria de cada mes): se lee la última "Whitelist with N pairs" del log del bot
  de 15 (solo lectura, ver bots.py). Si aparece una moneda que el laboratorio no tiene, se suma. NUNCA se saca
  ninguna (aunque salga del bot), para no cortar el seguimiento hacia adelante.
- Si una moneda tiene menos de MIN_DIAS de historia, queda pendiente y se vuelve a mirar el mes siguiente.
- Lo que pasó queda en estado/universo_cripto.json; el informe del domingo avisa las altas y los errores.

Uso: universo.py --revisar [--fecha AAAA-MM-DD]   revisa la whitelist ya (sin esperar al mes) y suma lo nuevo
"""
import os
import sys

import pandas as pd

from comun import BASE, ESTADO_DIR, PLAZOS, guardar_json, leer_json, log
import bots as B
import datos_diarios as D

CARPETA = os.path.join(BASE, "informes", "2026-12-01_cripto_ampliada")
BASES = os.path.join(CARPETA, "bases")
ESTADO = os.path.join(ESTADO_DIR, "universo_cripto.json")
CORTE_ORIGINALES = "2026-11-29"      # última vela que usó la investigación para la base de las 7 originales
MIN_DIAS = 365                       # los patrones de 1 año (P7, P8, ...) necesitan al menos esto
ORIGEN = "whitelist del bot de 15"


# ---------------------------------------------------------------- consultas
def info(tk):
    return D.manifiesto().get("cripto", {}).get(tk, {})


def fuera_base(tk, m=None):
    m = m or D.manifiesto()
    return bool(m.get("cripto", {}).get(tk, {}).get("fuera_base"))


def alta_de(tk, m=None):
    """Fecha de alta (pd.Timestamp) de una moneda fuera de la base, o None."""
    m = m or D.manifiesto()
    a = m.get("cripto", {}).get(tk, {}).get("alta")
    return pd.Timestamp(a) if a else None


def corte_base(tk, m=None):
    """Última vela que puede usar la base de esa moneda."""
    m = m or D.manifiesto()
    return pd.Timestamp(m.get("cripto", {}).get(tk, {}).get("base_hasta") or CORTE_ORIGINALES)


def ruta_base(tk):
    return os.path.join(BASES, f"cripto_{tk}_base.json")


# ---------------------------------------------------------------- base
def calcular_base(df, corte, tk="?"):
    """Misma fórmula que investigacion/medir.py (procesar_activo), con velas hasta `corte` inclusive."""
    df = df[df.index <= pd.Timestamp(corte)]
    c = df["close"]
    base = []
    for h in PLAZOS:
        incond = (c.shift(-h) / c - 1).dropna()
        base.append({"grupo": "cripto", "activo": tk, "plazo": h, "n": int(len(incond)),
                     "media": float(incond.mean()), "mediana": float(incond.median()),
                     "pct_pos": float((incond > 0).mean())})
    firma = f"{len(df)}|{df.index[-1].date()}|{float(c.iloc[-1]):.6g}"
    return {"firma": firma, "hasta": str(df.index[-1].date()), "base": base}


# ---------------------------------------------------------------- whitelist del bot de 15
def whitelist_bot15():
    """(lista de monedas sin /USDT, None) o (None, motivo). Solo lee el log del bot."""
    try:
        b = next(x for x in B.cfg()["bot"] if x["clave"] == "bot15")
        edad, wl = B.info_log(b["log"])
    except Exception as e:                                           # noqa: BLE001
        return None, f"no pude leer el log del bot de 15 ({type(e).__name__})"
    if not wl:
        return None, "el log del bot de 15 no tiene ninguna línea de whitelist"
    out = [p.split("/")[0] for p in wl if p.endswith("/USDT")]
    return out, None


# ---------------------------------------------------------------- alta
def alta(tk, hoy, ex=None):
    """Baja la historia, guarda serie y base, y suma la moneda al manifiesto. Devuelve (ok, motivo)."""
    hoy = pd.Timestamp(hoy).normalize()
    corte = hoy - pd.Timedelta(days=1)
    if ex is None:
        import ccxt
        ex = ccxt.binance({"enableRateLimit": True})
    df = D._bajar_cripto(ex, f"{tk}/USDT", pd.Timestamp("2017-01-01"))
    if df.empty:
        return False, "Binance no devolvió datos"
    if (df.index <= corte).sum() < MIN_DIAS:
        return False, f"tiene {int((df.index <= corte).sum())} días de historia (mínimo {MIN_DIAS})"
    b = calcular_base(df, corte, tk)
    os.makedirs(BASES, exist_ok=True)
    guardar_json(ruta_base(tk), b)
    os.makedirs(os.path.dirname(D.ruta("cripto", tk)), exist_ok=True)
    D._guardar(df, D.ruta("cripto", tk))
    m = D.manifiesto()
    m["cripto"][tk] = {"desde": str(df.index[0].date()), "hasta": str(df.index[-1].date()), "dias": len(df),
                       "fuera_base": True, "alta": str(hoy.date()), "base_hasta": b["hasta"], "origen": ORIGEN}
    guardar_json(os.path.join(D.DATOS, "manifiesto.json"), m)
    log(f"universo: alta de {tk} ({len(df)} días desde {df.index[0].date()}, base hasta {b['hasta']})")
    return True, None


def revisar(hoy, forzar=False):
    """Revisión mensual. Devuelve None si este mes ya se revisó (y no se forzó); si no, el resultado guardado."""
    hoy = pd.Timestamp(hoy).normalize()
    est = leer_json(ESTADO, {}) or {}
    mes = hoy.strftime("%Y-%m")
    if est.get("ultima_revision") == mes and not forzar:
        return None
    est.setdefault("altas", [])
    est.setdefault("pendientes", {})
    res = {"fecha": str(hoy.date()), "altas": [], "pendientes": {}, "error": None}
    wl, err = whitelist_bot15()
    if err:
        res["error"] = err
        log(f"universo: {err}")
    else:
        tiene = set(D.manifiesto().get("cripto", {}))
        ex = None
        for tk in wl:
            if tk in tiene:
                est["pendientes"].pop(tk, None)
                continue
            try:
                if ex is None:
                    import ccxt
                    ex = ccxt.binance({"enableRateLimit": True})
                ok, motivo = alta(tk, hoy, ex)
            except Exception as e:                                   # noqa: BLE001
                ok, motivo = False, f"{type(e).__name__}: {str(e)[:120]}"
            if ok:
                res["altas"].append(tk)
                est["altas"].append({"moneda": tk, "fecha": str(hoy.date()), "origen": ORIGEN})
                est["pendientes"].pop(tk, None)
            else:
                res["pendientes"][tk] = motivo
                est["pendientes"][tk] = {"motivo": motivo, "fecha": str(hoy.date())}
                log(f"universo: {tk} queda pendiente ({motivo})")
        res["whitelist"] = wl
    # si no se pudo leer la whitelist, no se marca el mes como revisado: se reintenta en la próxima corrida
    if not res["error"]:
        est["ultima_revision"] = mes
    est["ultimo_resultado"] = res
    guardar_json(ESTADO, est)
    return res


def novedades(desde, hasta):
    """Para el informe del domingo: altas con fecha en [desde, hasta], pendientes y error de la última revisión."""
    est = leer_json(ESTADO, {}) or {}
    d, h = str(pd.Timestamp(desde).date()), str(pd.Timestamp(hasta).date())
    altas = [a for a in est.get("altas", []) if d <= a["fecha"] <= h]
    ult = est.get("ultimo_resultado") or {}
    error = ult.get("error") if d <= ult.get("fecha", "") <= h else None
    pend = {tk: p["motivo"] for tk, p in est.get("pendientes", {}).items() if d <= p.get("fecha", "") <= h}
    return {"altas": altas, "pendientes": pend, "error": error}


def lineas_informe(nov):
    """Líneas fijas (por código) para arriba del informe semanal."""
    L = []
    if nov["altas"]:
        por_fecha = {}
        for a in nov["altas"]:
            por_fecha.setdefault(a["fecha"], []).append(a["moneda"])
        for f, ms in por_fecha.items():
            L.append(f"➕ Se sumó al laboratorio el {pd.Timestamp(f).strftime('%d/%m')}: {', '.join(ms)} "
                     f"(de la {ORIGEN}; sus eventos se cuentan aparte, fuera de la base histórica).")
    if nov["pendientes"]:
        L.append("⏳ Monedas nuevas del bot que todavía no se suman: "
                 + "; ".join(f"{tk} ({m})" for tk, m in nov["pendientes"].items()))
    if nov["error"]:
        L.append(f"⚠️ Revisión mensual de monedas: {nov['error']}. Se reintenta en la próxima corrida.")
    return L


if __name__ == "__main__":
    a = sys.argv[1:]
    if "--revisar" not in a:
        print(__doc__)
        sys.exit(1)
    fecha = a[a.index("--fecha") + 1] if "--fecha" in a else str(pd.Timestamp.now().date())
    print(revisar(pd.Timestamp(fecha), forzar=True))
