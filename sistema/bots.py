"""Datos de los bots de Freqtrade para el informe semanal unificado. SOLO LEE: nunca escribe en ~/trading.

- Operaciones: las bases de cada bot, abiertas con sqlite "mode=ro" (solo lectura).
- Saldo inicial, comisión y listas de pares: de los config del bot, tomando solo claves sin secretos.
- Monedas que usa hoy el bot: última línea "Whitelist with ..." de su log (si no está, la lista del config).
- Estado del contenedor: docker inspect (solo mirar). Velas diarias: Binance público (ccxt, sin claves).
- La regla de compra se recalcula acá igual que la estrategia (media 20 > media 50 y precio > media 20; el bot de 15
  además no compra si la volatilidad de 30 días supera 6,23 %). La lógica de saldo y comisiones es la de
  ~/trading/user_data/freqtrade-es/espanol/informe_datos.py (copiada, no importada).
Si un bot no responde o falta un dato, su bloque trae "problemas" con el motivo en castellano y el resto sigue.

    python bots.py [AAAA-MM-DD]     imprime el JSON de la semana que termina ese día (por defecto, hoy)
"""
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
import tomllib
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pandas as pd

from comun import BASE, num, pct

CFG = os.path.join(BASE, "config", "bots.toml")
ARG = ZoneInfo("America/Buenos_Aires")
_WHITELIST = re.compile(r"Whitelist with \d+ pairs: (\[.*?\])")


def cfg():
    with open(CFG, "rb") as f:
        return tomllib.load(f)


def _ruta(p):
    return os.path.expanduser(p)


def _fecha_txt(d):
    return pd.Timestamp(d).strftime("%d/%m/%Y")


# ------------------------------------------------------------------ lectura (sin secretos)
def leer_config(rutas):
    """Une los config como Freqtrade (los últimos pisan) y devuelve SOLO claves sin secretos."""
    unido = {}
    for r in rutas:
        with open(_ruta(r), encoding="utf-8") as f:
            d = json.load(f)
        for k, v in d.items():
            if isinstance(v, dict) and isinstance(unido.get(k), dict):
                unido[k] = {**unido[k], **v}
            else:
                unido[k] = v
    ex = unido.get("exchange", {}) or {}
    return {"dry_run": unido.get("dry_run", True), "billetera": float(unido.get("dry_run_wallet") or 1000),
            "fee": unido.get("fee"), "max_operaciones": unido.get("max_open_trades"),
            "pares": list(ex.get("pair_whitelist") or []), "lista_negra": list(ex.get("pair_blacklist") or [])}


def contenedor(nombre):
    """(estado, desde) del contenedor según docker inspect, o (None, motivo)."""
    try:
        r = subprocess.run(["docker", "inspect", "--format", "{{.State.Status}}|{{.State.StartedAt}}", nombre],
                           capture_output=True, text=True, timeout=20)
    except Exception as e:                                           # noqa: BLE001
        return None, f"no pude consultar docker ({type(e).__name__})"
    if r.returncode != 0:
        return None, "docker no encuentra el contenedor"
    estado, desde = (r.stdout.strip().split("|") + [""])[:2]
    return estado, desde[:19].replace("T", " ")


def info_log(ruta):
    """(antigüedad en horas del último movimiento del log, última whitelist o None)."""
    ruta = _ruta(ruta)
    edad = (time.time() - os.path.getmtime(ruta)) / 3600
    wl = None
    with open(ruta, "rb") as f:                       # solo el final del archivo
        f.seek(max(0, os.path.getsize(ruta) - 3_000_000))
        for linea in f.read().decode("utf-8", "replace").splitlines():
            m = _WHITELIST.search(linea)
            if m:
                wl = m.group(1)
    if wl:
        wl = re.findall(r"'([^']+)'", wl)
    return edad, wl


def leer_base(ruta):
    """(operaciones, hora de arranque del bot en UTC o None). Solo lectura."""
    ruta = _ruta(ruta)
    if not os.path.isfile(ruta):
        raise FileNotFoundError("no existe la base de datos")
    con = sqlite3.connect(f"file:{ruta}?mode=ro", uri=True, timeout=10)
    con.row_factory = sqlite3.Row
    try:
        ops = [dict(r) for r in con.execute(
            "SELECT id, pair, is_open, open_date, close_date, open_rate, close_rate, amount, stake_amount, "
            "close_profit, close_profit_abs, fee_open_cost, fee_close_cost, fee_open, exit_reason FROM trades ORDER BY id")]
        arranque = None
        try:
            fila = con.execute("SELECT datetime_value FROM KeyValueStore WHERE key='bot_start_time'").fetchone()
            arranque = fila[0] if fila else None
        except sqlite3.Error:
            pass
    finally:
        con.close()
    for o in ops:
        o["abre"] = _utc(o["open_date"])
        o["cierra"] = _utc(o["close_date"])
    return ops, _utc(arranque)


def _utc(t):
    if not t:
        return None
    d = pd.Timestamp(str(t).replace("Z", ""))
    return d.tz_localize("UTC") if d.tzinfo is None else d.tz_convert("UTC")


# ------------------------------------------------------------------ precios (Binance público)
def bajar_velas(pares, dias=120):
    """{par: DataFrame con open/close, índice = fecha UTC de la vela}. La última fila es la vela EN CURSO
    (su close es el precio de ahora). Los pares que fallan quedan afuera y se anotan en el segundo valor."""
    import ccxt
    ex = ccxt.binance({"enableRateLimit": True})
    out, fallas = {}, {}
    for par in pares:
        try:
            v = ex.fetch_ohlcv(par, "1d", limit=dias)
            df = pd.DataFrame(v, columns=["ts", "open", "high", "low", "close", "volume"])
            df.index = pd.to_datetime(df.ts, unit="ms", utc=True)
            out[par] = df[["open", "close", "volume"]]
        except Exception as e:                                       # noqa: BLE001
            fallas[par] = type(e).__name__
    return out, fallas


def precio_en(df, t):
    """Precio del par en el instante t (UTC): apertura de la vela que empieza en t, o el último precio si t es ahora."""
    if df is None or not len(df):
        return None
    dia = t.floor("D")
    if dia in df.index and t == dia:
        return float(df.loc[dia, "open"])
    previas = df[df.index <= t]
    return float(previas.close.iloc[-1]) if len(previas) else None


# ------------------------------------------------------------------ cuentas
def _valor_abierta(o, precio, fee):
    """Ganancia si se vendiera a ese precio (con comisión de venta), como informe_datos.py."""
    costo = (o["amount"] or 0) * (o["open_rate"] or 0)
    comision_compra = o["fee_open_cost"] if o["fee_open_cost"] is not None else costo * (o["fee_open"] or fee)
    return (o["amount"] or 0) * precio * (1 - fee) - costo - comision_compra


def equidad(ops, t, velas, billetera, fee, ahora):
    """Saldo simulado en el instante t: billetera + cerradas hasta t + abiertas en t valuadas a su precio en t.
    (None, faltantes) si falta el precio de alguna abierta."""
    total, falta = billetera, []
    for o in ops:
        if o["abre"] is None or o["abre"] > t:
            continue
        if o["cierra"] is not None and o["cierra"] <= t:
            total += o["close_profit_abs"] or 0
            continue
        p = precio_en(velas.get(o["pair"]), min(t, ahora))
        if p is None:
            falta.append(o["pair"])
        else:
            total += _valor_abierta(o, p, fee)
    return (None if falta else total), falta


def regla_por_moneda(df, rapida, filtro, limite_f1=None, desde=None, hasta=None):
    """Estado de la regla de compra con la última vela CERRADA, y cuántas velas de [desde, hasta) la cumplieron."""
    c = df.close.iloc[:-1]                         # sin la vela en curso
    if len(c) < filtro:
        return {"error": f"pocas velas ({len(c)})"}
    mr, mf = c.rolling(rapida).mean(), c.rolling(filtro).mean()
    cond = (c > mr) & (mr > mf)
    vol = c.pct_change().rolling(30, min_periods=30).std()
    if limite_f1 is not None:
        cond = cond & ~(vol > limite_f1)
    u = c.index[-1]
    fila = {"ultima_vela_cerrada": _fecha_txt(u), "precio": num(c.iloc[-1], 4 if c.iloc[-1] < 100 else 2),
            f"precio_vs_media_{rapida}": pct(c.iloc[-1] / mr.iloc[-1] - 1, 1),
            f"media_{rapida}_vs_media_{filtro}": pct(mr.iloc[-1] / mf.iloc[-1] - 1, 1),
            "cumple_precio_arriba_de_media": bool(c.iloc[-1] > mr.iloc[-1]),
            "cumple_media_rapida_arriba_de_lenta": bool(mr.iloc[-1] > mf.iloc[-1])}
    if limite_f1 is not None:
        fila["volatilidad_30_dias"] = pct(vol.iloc[-1], 1, False)
        fila["cumple_volatilidad_baja_f1"] = bool(not vol.iloc[-1] > limite_f1)
    fila["compraria_con_la_ultima_vela"] = bool(cond.iloc[-1])
    if desde is not None:
        # la vela del día d da la señal; el bot compra al abrir d+1. Cuento señales cuya compra caería en [desde, hasta)
        sen = cond[(cond.index + timedelta(days=1) >= desde) & (cond.index + timedelta(days=1) < hasta)]
        fila["velas_con_senal_en_la_semana"] = int(sen.sum())
    # cercanía a la regla: lo que más le falta (para "qué mirar")
    faltas = [c.iloc[-1] / mr.iloc[-1] - 1, mr.iloc[-1] / mf.iloc[-1] - 1]
    fila["_distancia"] = float(-min(0.0, min(faltas)))
    return fila


def bloque_bot(b, g, desde, hasta, ahora, velas_cache):
    """Datos de un bot. desde/hasta: instantes UTC de la semana. Nunca levanta excepción: anota problemas."""
    out = {"nombre": b["nombre"], "estrategia": b["estrategia"], "problemas": []}
    P = out["problemas"]
    fee = g.get("comision", 0.001)

    estado, detalle = contenedor(b["contenedor"])
    if estado is None:
        P.append(f"no pude ver el contenedor {b['contenedor']}: {detalle}")
    elif estado != "running":
        P.append(f"el contenedor {b['contenedor']} está {estado} (no está corriendo)")
    out["contenedor"] = estado or "desconocido"

    whitelist = None
    try:
        edad, whitelist = info_log(b["log"])
        if edad > g.get("horas_log_viejo", 3):
            P.append(f"el log no se mueve hace {num(edad, 1)} horas (el bot puede estar colgado)")
    except OSError as e:
        P.append(f"no pude leer el log ({type(e).__name__})")

    try:
        c = leer_config(b["configs"])
        billetera, fee = c["billetera"], (c["fee"] if c["fee"] is not None else fee)
        out["simulacion"] = bool(c["dry_run"])
        if not c["dry_run"]:
            P.append("⚠️ el config dice PLATA REAL (dry_run = false)")
        out["maximo_operaciones_a_la_vez"] = c["max_operaciones"]
        if not whitelist:
            negra = [re.compile(x) for x in c["lista_negra"]]
            whitelist = [p for p in c["pares"] if not any(n.fullmatch(p) for n in negra)]
            if whitelist:
                P.append("no encontré la lista de monedas en el log; uso la del config")
    except Exception as e:                                           # noqa: BLE001
        billetera = 1000.0
        P.append(f"no pude leer el config ({type(e).__name__}); supongo 1.000 USDT iniciales")
    out["saldo_inicial_simulado"] = num(billetera) + " USDT"
    out["comision"] = pct(fee, 1, False) + " al comprar y al vender"
    whitelist = whitelist or b["monedas_desde_fecha"]
    out["monedas_que_usa_hoy"] = [p.split("/")[0] for p in whitelist]

    try:
        ops, arranque = leer_base(b["base"])
    except Exception as e:                                           # noqa: BLE001
        P.append(f"no pude abrir la base de operaciones ({type(e).__name__}: {str(e)[:80]})")
        return out
    out["arranco"] = _fecha_txt(arranque) if arranque is not None else "desconocido"
    out["operaciones_totales"] = len(ops)

    pares = sorted(set(whitelist) | set(b["monedas_desde_fecha"]) | {o["pair"] for o in ops})
    faltan = [p for p in pares if p not in velas_cache]
    if faltan:
        nuevas, fallas = bajar_velas(faltan)
        velas_cache.update(nuevas)
        if fallas:
            P.append("no pude bajar precios de " + ", ".join(sorted(fallas)))
    velas = velas_cache

    abiertas = [o for o in ops if o["is_open"]]
    sem = {"abiertas_en_la_semana": [], "cerradas_en_la_semana": []}
    for o in ops:
        if o["abre"] is not None and desde <= o["abre"] < hasta:
            sem["abiertas_en_la_semana"].append({"moneda": o["pair"].split("/")[0], "dia": _fecha_txt(o["abre"]),
                                                 "precio_compra": num(o["open_rate"], 4)})
        if o["cierra"] is not None and desde <= o["cierra"] < hasta:
            sem["cerradas_en_la_semana"].append({"moneda": o["pair"].split("/")[0], "dia": _fecha_txt(o["cierra"]),
                                                 "resultado": pct(o["close_profit"] or 0, 2),
                                                 "resultado_usdt": num(o["close_profit_abs"] or 0) + " USDT",
                                                 "motivo": o["exit_reason"] or "—"})
    out["semana"] = sem

    detalle_ab, expuesto = [], 0.0
    for o in abiertas:
        p = precio_en(velas.get(o["pair"]), ahora)
        if p is None:
            detalle_ab.append({"moneda": o["pair"].split("/")[0], "desde": _fecha_txt(o["abre"]), "ganancia_aprox": "sin precio"})
            continue
        expuesto += (o["amount"] or 0) * p
        detalle_ab.append({"moneda": o["pair"].split("/")[0], "desde": _fecha_txt(o["abre"]),
                           "ganancia_aprox": pct(p / o["open_rate"] - 1, 1)})
    out["abiertas_ahora"] = detalle_ab
    if out.get("maximo_operaciones_a_la_vez"):
        out["lugares_libres_para_comprar"] = max(0, int(out["maximo_operaciones_a_la_vez"]) - len(abiertas))

    e_ahora, f1 = equidad(ops, ahora, velas, billetera, fee, ahora)
    e_ini, f2 = equidad(ops, desde, velas, billetera, fee, ahora)
    if e_ahora is None or e_ini is None:
        P.append("faltan precios de operaciones abiertas: no calculo saldo ni resultados (" + ", ".join(set(f1 + f2)) + ")")
    else:
        out["saldo_simulado_ahora"] = num(e_ahora) + " USDT"
        out["resultado_de_la_semana"] = f"{pct(e_ahora / e_ini - 1)} ({num(e_ahora - e_ini)} USDT)"
        out["resultado_desde_que_arranco"] = f"{pct(e_ahora / billetera - 1)} ({num(e_ahora - billetera)} USDT)"
        out["exposicion"] = pct(expuesto / e_ahora, 0, False) + " del saldo invertido en monedas"

    # regla de compra por moneda (por qué no compró)
    regla = []
    for par in whitelist:
        if par not in velas:
            regla.append({"moneda": par.split("/")[0], "error": "sin precios"})
            continue
        f = regla_por_moneda(velas[par], b["media_rapida"], b["media_filtro"], b.get("limite_f1"), desde, hasta)
        regla.append({"moneda": par.split("/")[0], **f})
    out["regla_de_compra"] = (f"precio arriba de la media de {b['media_rapida']} días y media de {b['media_rapida']} "
                              f"arriba de la de {b['media_filtro']}"
                              + (f"; y NO compra si la volatilidad de 30 días supera {pct(b['limite_f1'], 2, False)}"
                                 if b.get("limite_f1") else ""))
    out["monedas_frente_a_la_regla"] = regla
    senales = sum(r.get("velas_con_senal_en_la_semana", 0) for r in regla)
    out["senales_de_compra_en_la_semana"] = senales
    if senales and not sem["abiertas_en_la_semana"]:
        P.append(f"hubo {senales} señales de compra en la semana y el bot no compró (sin lugar, sin saldo o no estaba corriendo)")
    return out


def comparacion(b, g, ops_bot, t0, ahora, velas):
    """Bot vs comprar y mantener sus monedas (partes iguales), los dos desde t0."""
    fee = g.get("comision", 0.001)
    rets, falta = [], []
    for par in b["monedas_desde_fecha"]:
        p0, p1 = precio_en(velas.get(par), t0), precio_en(velas.get(par), ahora)
        if p0 is None or p1 is None:
            falta.append(par.split("/")[0])
        else:
            rets.append(p1 / p0 * (1 - fee) ** 2 - 1)
    out = {"monedas_comprar_y_mantener": [p.split("/")[0] for p in b["monedas_desde_fecha"]]}
    out["comprar_y_mantener"] = pct(sum(rets) / len(rets)) if rets else "sin datos"
    if falta:
        out["monedas_sin_precio"] = falta
    if ops_bot is not None:
        billetera, ops = ops_bot
        e0, _ = equidad(ops, t0, velas, billetera, fee, ahora)
        e1, _ = equidad(ops, ahora, velas, billetera, fee, ahora)
        out["resultado_del_bot"] = pct(e1 / e0 - 1) if e0 and e1 is not None else "sin datos"
    else:
        out["resultado_del_bot"] = "sin datos"
    return out


def datos_bots(hasta_dia=None, ahora=None):
    """JSON de los bots para la semana [hasta_dia-6, hasta_dia] (días en hora argentina).
    Los instantes se pasan a UTC; si la semana todavía no terminó, se mide hasta ahora."""
    G = cfg()
    g = G.get("general", {})
    ahora = pd.Timestamp(ahora or datetime.now(timezone.utc)).tz_convert("UTC")
    hasta_dia = pd.Timestamp(hasta_dia or datetime.now(ARG).date())
    desde = pd.Timestamp(hasta_dia - pd.Timedelta(days=6)).tz_localize(ARG).tz_convert("UTC")
    hasta = min(ahora, pd.Timestamp(hasta_dia + pd.Timedelta(days=1)).tz_localize(ARG).tz_convert("UTC"))
    t0 = pd.Timestamp(g.get("fecha_comparacion", "2026-12-01")).tz_localize("UTC")
    cache = {}
    bots, comp = [], []
    for b in G.get("bot", []):
        try:
            blk = bloque_bot(b, g, desde, hasta, ahora, cache)
        except Exception as e:                                       # noqa: BLE001
            blk = {"nombre": b["nombre"], "problemas": [f"no pude armar sus datos ({type(e).__name__}: {str(e)[:100]})"]}
        bots.append(blk)
        try:
            ops = leer_base(b["base"])[0]
            bill = leer_config(b["configs"])["billetera"]
            datos_ops = (bill, ops)
        except Exception:                                            # noqa: BLE001
            datos_ops = None
        try:
            faltan = [p for p in b["monedas_desde_fecha"] if p not in cache]
            if faltan:
                cache.update(bajar_velas(faltan)[0])
            comp.append({"bot": b["nombre"], **comparacion(b, g, datos_ops, t0, ahora, cache)})
        except Exception as e:                                       # noqa: BLE001
            comp.append({"bot": b["nombre"], "error": f"{type(e).__name__}"})
    citas = {}
    if G.get("gerente"):                   # tercer bot: el Freqtrade autónomo (solo lectura, ver gerente.py)
        import gerente
        try:
            blk, fila, citas = gerente.bloque(G, g, desde, hasta, ahora, cache, t0)
        except Exception as e:                                       # noqa: BLE001
            blk = {"nombre": G["gerente"].get("nombre", "Freqtrade autónomo"), "es_el_gerente": True,
                   "problemas": [f"no pude armar sus datos ({type(e).__name__}: {str(e)[:100]})"]}
            fila = {"bot": blk["nombre"], "error": type(e).__name__}
        bots.append(blk)
        comp.append(fila)
    dias = (ahora - t0).total_seconds() / 86400
    return {"_citas_gerente": citas,
            "semana": {"desde": _fecha_txt(desde.tz_convert(ARG)), "hasta": _fecha_txt(hasta.tz_convert(ARG)),
                       "medido_hasta": ahora.tz_convert(ARG).strftime("%d/%m/%Y %H:%M") + " (hora argentina)"},
            "bots": bots,
            "comparacion_justa": {"desde": _fecha_txt(t0),
                                  "desde_la_hora": "apertura del día en Binance (00:00 UTC = 21:00 del día anterior en Argentina)",
                                  "dias_transcurridos": num(max(dias, 0), 1),
                                  "nota": ("mismo período para los bots y para comprar y mantener sus monedas en partes "
                                           "iguales, con la misma comisión al comprar y al vender; el gerente arranca con "
                                           "100 USDT y se compara con comprar y mantener BTC"),
                                  "filas": comp}}


def para_mirar(d, n=3):
    """Monedas más cerca de cumplir la regla de compra (sin cumplirla), de los dos bots (el gerente no tiene regla fija)."""
    cerca = []
    for b in d.get("bots", []):
        for m in b.get("monedas_frente_a_la_regla", []):
            if "error" in m or m.get("compraria_con_la_ultima_vela"):
                continue
            cerca.append((m["_distancia"], m["moneda"], b["nombre"]))
    vistos, out = set(), []
    for dist, mon, bot in sorted(cerca):
        if mon in vistos:
            continue
        vistos.add(mon)
        out.append({"moneda": mon, "le_falta": pct(dist, 1, False)})
        if len(out) >= n:
            break
    return out


def limpiar(d):
    """Saca los campos internos (empiezan con "_") antes de pasarle los datos a Claude."""
    if isinstance(d, dict):
        return {k: limpiar(v) for k, v in d.items() if not str(k).startswith("_")}
    if isinstance(d, list):
        return [limpiar(x) for x in d]
    return d


if __name__ == "__main__":
    print(json.dumps(datos_bots(sys.argv[1] if len(sys.argv) > 1 else None), ensure_ascii=False, indent=1, default=str))
