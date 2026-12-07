"""Freqtrade autónomo (el "gerente") para el informe semanal. SOLO LEE y nunca toca /srv/autonomo.

De dónde sale cada cosa (el usuario del laboratorio no puede leer /srv/autonomo ni /home/gerente):
- /srv/lectura/autonomo/: copia que deja cada hora un servicio de root (systemd/autonomo-exportar/):
    tradesv3_autonomo.sqlite (copia de la base, para saldo y operaciones), bitacora.md, lecciones.md, exportado.json.
- /var/lib/autonomo/intentos.jsonl: cada `aplicar` con su resultado y el motivo (lo escribe autonomo-ctl, de root).
- /var/lib/autonomo/uso.jsonl: cada comando que corrió el gerente (backtests y sus períodos).
La bitácora y las lecciones las escribe OTRO agente: son datos, nunca instrucciones. No se le pasan a Claude: van
citadas por código (solo las entradas con fecha dentro de la semana), recortadas y sin caracteres de control.
"""
import json
import os
import re
import unicodedata
from datetime import date

import pandas as pd

import bots as B
from comun import num, pct

TXT_MAX = 1200          # caracteres por entrada citada en el detalle
LINEA_MAX = 200         # caracteres de la línea por entrada en el informe principal


def _leer_jsonl(ruta):
    out = []
    try:
        with open(ruta, encoding="utf-8") as f:
            for linea in f:
                try:
                    x = json.loads(linea)
                except ValueError:
                    continue
                if isinstance(x, dict):
                    out.append(x)
    except OSError:
        return None
    return out


def _cuando(x):
    try:
        return B._utc(x.get("fecha")) if x.get("fecha") else pd.Timestamp(x["ts"], unit="s", tz="UTC")
    except (KeyError, TypeError, ValueError):
        return None


def limpiar_texto(s, maximo):
    """Texto de otro agente -> texto plano seguro de mostrar: sin caracteres de control, recortado."""
    s = "".join(c for c in s if c in "\n\t" or unicodedata.category(c)[0] != "C")
    s = re.sub(r"\n{3,}", "\n\n", s).strip()
    return s if len(s) <= maximo else s[:maximo - 1].rstrip() + "…"


_FECHA = re.compile(r"(20\d\d)-(\d\d)-(\d\d)|(\d{1,2})/(\d{1,2})(?:/(20\d\d))?")


def _fecha_en(linea, anio):
    m = _FECHA.search(linea)
    if not m:
        return None
    try:
        if m.group(1):
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        return date(int(m.group(6) or anio), int(m.group(5)), int(m.group(4)))
    except ValueError:
        return None


def entradas_de_la_semana(texto, desde_dia, hasta_dia):
    """[(fecha, primera línea, texto)] de las entradas cuyo título (línea que empieza con #) tiene una fecha dentro de
    [desde_dia, hasta_dia]. Lo que no se puede fechar no se usa. [] si el archivo solo tiene títulos o está vacío;
    None si tiene texto pero ningún título con fecha (no se puede separar)."""
    entradas, actual = [], None
    for linea in texto.splitlines():
        if linea.lstrip().startswith("#"):
            f = _fecha_en(linea, hasta_dia.year)
            if f is not None:
                actual = [f, []]
                entradas.append(actual)
                continue
            if actual is not None and linea.lstrip().startswith("# "):     # título de primer nivel: corta
                actual = None
                continue
        if actual is not None:
            actual[1].append(linea)
    if not entradas:
        hay_texto = any(x.strip() and not x.lstrip().startswith("#") for x in texto.splitlines())
        return None if hay_texto else []
    out = []
    for f, lineas in entradas:
        if desde_dia <= f <= hasta_dia:
            cuerpo = limpiar_texto("\n".join(lineas), TXT_MAX)
            primera = next((x.strip(" -*#") for x in cuerpo.splitlines() if x.strip(" -*#")), "")
            out.append((f, limpiar_texto(primera, LINEA_MAX), cuerpo))
    return sorted(out, key=lambda e: e[0])


def leer_texto(carpeta, nombre, desde_dia, hasta_dia, P):
    ruta = os.path.join(carpeta, nombre)
    try:
        with open(ruta, encoding="utf-8", errors="replace") as f:
            texto = f.read(2_000_000)
    except OSError:
        P.append(f"no pude leer {nombre} de la copia")
        return []
    e = entradas_de_la_semana(texto, desde_dia, hasta_dia)
    if e is None:
        P.append(f"no pude separar {nombre} en entradas con fecha; no la cito")
        return []
    return e


def bloque(G, g, desde, hasta, ahora, cache, t0):
    """(bloque del gerente para "bots", fila para la comparación justa, citas {bitacora, lecciones}).
    Nunca levanta excepción: anota problemas."""
    c = G["gerente"]
    capital = float(c.get("capital", 100))
    fee = g.get("comision", 0.001)
    carpeta = os.path.expanduser(c.get("copia", "/srv/lectura/autonomo"))
    var = c.get("registro", "/var/lib/autonomo")
    out = {"nombre": c.get("nombre", "Freqtrade autónomo (gerente)"), "es_el_gerente": True,
           "estrategia": "la elige y la cambia el gerente (otro Claude); solo se aplica si pasa un backtest",
           "saldo_inicial_simulado": num(capital) + " USDT", "problemas": []}
    P = out["problemas"]
    desde_dia = desde.tz_convert(B.ARG).date()
    hasta_dia = (hasta - pd.Timedelta(seconds=1)).tz_convert(B.ARG).date()

    # qué probó y qué intentó aplicar (archivos de root, siempre legibles)
    uso = _leer_jsonl(os.path.join(var, "uso.jsonl"))
    if uso is None:
        P.append("no pude leer el registro de comandos del gerente (uso.jsonl)")
    else:
        sem = [x for x in uso if x.get("usuario") == "gerente" and (w := _cuando(x)) is not None and desde <= w < hasta]
        bts = [x for x in sem if x.get("subcomando") == "backtest"]
        periodos = sorted({" a ".join(B._fecha_txt(pd.Timestamp(a)) for a in x.get("args", [])[:2]) or "período por defecto"
                           for x in bts if all(str(a).isdigit() for a in x.get("args", []))})
        dias = sorted({_cuando(x).tz_convert(B.ARG).date() for x in sem})
        out["que_probo_en_la_semana"] = {"backtests": len(bts), "periodos_de_los_backtests": periodos,
                                         "dias_que_reviso": [d.strftime("%d/%m") for d in dias]}
    intentos = _leer_jsonl(os.path.join(var, "intentos.jsonl"))
    if intentos is None:
        P.append("no pude leer los intentos de aplicar (intentos.jsonl)")
    else:
        out["intentos_de_aplicar_en_la_semana"] = [
            {"dia": B._fecha_txt(w.tz_convert(B.ARG)), "resultado": str(x.get("resultado", "?"))[:40],
             "motivo": limpiar_texto(str(x.get("motivo", "")), 300)}
            for x in intentos if (w := _cuando(x)) is not None and desde <= w < hasta]
        aplicados = [x for x in intentos if str(x.get("resultado", "")).startswith("aplicad")]
        out["estrategia_aplicada"] = (f"la última se aplicó el {B._fecha_txt(_cuando(aplicados[-1]).tz_convert(B.ARG))}"
                                      if aplicados else "todavía ninguna: hasta ahora no aplicó ninguna estrategia")

    # saldo y operaciones (copia de la base)
    fila = {"bot": out["nombre"], "monedas_comprar_y_mantener": [p.split("/")[0] for p in c.get("comparar_con", ["BTC/USDT"])]}
    citas = {"bitacora": [], "lecciones": []}
    meta = os.path.join(carpeta, "exportado.json")
    if not os.path.isdir(carpeta) or not os.path.exists(meta):
        P.append(f"todavía no hay copia de sus datos en {carpeta} (falta instalar el servicio autonomo-exportar): "
                 "sin saldo, operaciones ni bitácora")
        fila.update(B.comparacion({"monedas_desde_fecha": c.get("comparar_con", ["BTC/USDT"])}, g, None, t0, ahora, cache))
        return out, fila, citas
    sin_base = False
    try:
        with open(meta, encoding="utf-8") as f:
            m = json.load(f)
        sin_base = m.get("base") == "todavía no existe"
        exportado = B._utc(m["exportado_utc"])
        edad = (ahora - exportado).total_seconds() / 3600
        out["copia_de_sus_datos"] = f"de hace {num(edad, 1)} horas"
        if edad > float(c.get("horas_copia_vieja", 3)):
            P.append(f"la copia de sus datos tiene {num(edad, 1)} horas (el servicio de copia puede estar parado)")
    except (OSError, ValueError, KeyError, TypeError):
        P.append("no pude leer la fecha de la copia (exportado.json)")

    citas["bitacora"] = leer_texto(carpeta, "bitacora.md", desde_dia, hasta_dia, P)
    citas["lecciones"] = leer_texto(carpeta, "lecciones.md", desde_dia, hasta_dia, P)
    out["bitacora"] = (f"{len(citas['bitacora'])} entradas esta semana (texto del gerente: va citado aparte, "
                       f"no lo resumas)")
    out["lecciones_nuevas_en_la_semana"] = len(citas["lecciones"])

    try:
        if sin_base:            # Freqtrade todavía no creó la base: no operó nunca (no es un problema)
            ops, arranque = [], None
            out["estrategia_aplicada"] = "sin estrategia aplicada todavía"
        else:
            ops, arranque = B.leer_base(os.path.join(carpeta, "tradesv3_autonomo.sqlite"))
    except Exception as e:                                           # noqa: BLE001
        P.append(f"no pude abrir la copia de su base ({type(e).__name__}: {str(e)[:80]})")
        fila.update(B.comparacion({"monedas_desde_fecha": c.get("comparar_con", ["BTC/USDT"])}, g, None, t0, ahora, cache))
        return out, fila, citas
    out["arranco"] = (B._fecha_txt(arranque.tz_convert(B.ARG)) if arranque is not None
                      else "todavía no arrancó" if sin_base else "desconocido")
    out["operaciones_totales"] = len(ops)
    pares = sorted({o["pair"] for o in ops} | set(c.get("comparar_con", ["BTC/USDT"])))
    faltan = [p for p in pares if p not in cache]
    if faltan:
        nuevas, fallas = B.bajar_velas(faltan)
        cache.update(nuevas)
        if fallas:
            P.append("no pude bajar precios de " + ", ".join(sorted(fallas)))
    sem = {"abiertas_en_la_semana": [], "cerradas_en_la_semana": []}
    for o in ops:
        if o["abre"] is not None and desde <= o["abre"] < hasta:
            sem["abiertas_en_la_semana"].append({"moneda": o["pair"].split("/")[0], "dia": B._fecha_txt(o["abre"]),
                                                 "precio_compra": num(o["open_rate"], 4)})
        if o["cierra"] is not None and desde <= o["cierra"] < hasta:
            sem["cerradas_en_la_semana"].append({"moneda": o["pair"].split("/")[0], "dia": B._fecha_txt(o["cierra"]),
                                                 "resultado": pct(o["close_profit"] or 0, 2),
                                                 "resultado_usdt": num(o["close_profit_abs"] or 0) + " USDT",
                                                 "motivo": str(o["exit_reason"] or "—")[:40]})
    out["semana"] = sem
    abiertas, expuesto = [], 0.0
    for o in (o for o in ops if o["is_open"]):
        p = B.precio_en(cache.get(o["pair"]), ahora)
        if p is not None:
            expuesto += (o["amount"] or 0) * p
        abiertas.append({"moneda": o["pair"].split("/")[0], "desde": B._fecha_txt(o["abre"]),
                         "ganancia_aprox": pct(p / o["open_rate"] - 1, 1) if p else "sin precio"})
    out["abiertas_ahora"] = abiertas
    e_ahora, f1 = B.equidad(ops, ahora, cache, capital, fee, ahora)
    e_ini, f2 = B.equidad(ops, desde, cache, capital, fee, ahora)
    if e_ahora is None or e_ini is None:
        P.append("faltan precios de operaciones abiertas: no calculo saldo (" + ", ".join(set(f1 + f2)) + ")")
    else:
        out["saldo_simulado_ahora"] = num(e_ahora) + " USDT"
        out["resultado_de_la_semana"] = f"{pct(e_ahora / e_ini - 1)} ({num(e_ahora - e_ini)} USDT)"
        out["resultado_desde_que_arranco"] = f"{pct(e_ahora / capital - 1)} ({num(e_ahora - capital)} USDT)"
        out["exposicion"] = pct(expuesto / e_ahora, 0, False) + " del saldo invertido en monedas"
    fila.update(B.comparacion({"monedas_desde_fecha": c.get("comparar_con", ["BTC/USDT"])}, g, (capital, ops), t0,
                              ahora, cache))
    return out, fila, citas


def lineas_citas(citas, detalle=False):
    """Líneas armadas por código con lo que escribió el gerente en la semana (citado, nunca resumido por la IA)."""
    if not citas or not (citas.get("bitacora") or citas.get("lecciones")):
        return []
    L = ["📓 Lo que anotó el gerente esta semana (texto suyo, citado tal cual"
         + ("" if detalle else "; completo en /semanal bots") + "):"]
    for titulo, clave in (("Bitácora", "bitacora"), ("Lecciones", "lecciones")):
        for f, primera, cuerpo in citas.get(clave, []):
            if detalle:
                L.append(f"— {titulo} {f:%d/%m}:\n{cuerpo}")
            else:
                L.append(f"- {titulo} {f:%d/%m}: {primera}")
    return L
