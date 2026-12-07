"""Informe semanal UNIFICADO (domingos, desde diario.py): los bots de Freqtrade + el laboratorio + noticias.

Reemplaza al semanal del laboratorio y al de ~/trading (informe_semanal.py, que queda intacto y se puede correr a mano).
- Bots: sistema/bots.py (solo lectura), con el Freqtrade autónomo del gerente (sistema/gerente.py): su bitácora y
  sus lecciones NO pasan por Claude; van citadas por código (solo las entradas de la semana). Laboratorio: datos_semana() de diario.py. Noticias: noticias.datos_semanales().
- Claude (el mismo de los otros informes, sin herramientas) redacta el resumen con control de números inventados;
  si falla, va el resumen armado por código. "Revisá vos" y la línea de la auditoría van tal cual, por código.
- Cada parte se arma por separado: si un bot no responde o falta un dato, el informe lo dice y sigue.
- Los detalles largos (moneda por moneda, el semanal del laboratorio completo y noticias con la auditoría) se guardan
  en <fecha>_detalle.json y se piden con /semanal [bots|lab|noticias] en el bot del laboratorio.
"""
import json
import os

import pandas as pd

from comun import guardar_json, log
import bots as B
import gerente as GE
import mensajes as M
import noticias as N
import universo as U

PARTES = {"bots": "🤖 Bots en detalle", "lab": "🧪 Laboratorio en detalle", "noticias": "📰 Noticias en detalle"}


def _lab_resumido(ds):
    ev = ds["eventos_semana"]
    return {"acumulado_desde": ds["acumulado_desde"],
            "eventos_semana": {"total": ev["total"], "por_patron": ev["por_patron"],
                               "importantes": [{k: e[k] for k in ("fecha", "activo", "patron", "nombre", "tipo",
                                                                  "estado_oficial_libro")} for e in ev["importantes"][:25]]},
            "cripto_nuevas_fuera_de_la_base": ds.get("cripto_nuevas_fuera_de_la_base"),
            "verificadas_semana": {"total": ds["verificadas_semana"]["total"],
                                   "aciertos": ds["verificadas_semana"]["aciertos"]},
            "tabla_acumulada": ds["tabla_acumulada"],
            "pocos_casos_significa": ds["pocos_casos_significa"],
            "dias_de_muchas_senales": ds["dias_de_muchas_senales"]}


def _patrones_cerca(tabla, n=3):
    mejor = {}
    for t in tabla:
        if t["pocos_casos"]:
            k = (t["grupo"], t["patron"])
            mejor[k] = max(mejor.get(k, 0), t["casos_verificados"])
    return [{"grupo": g, "patron": p, "casos": c}
            for (g, p), c in sorted(mejor.items(), key=lambda x: -x[1])[:n]]


def texto_bots_detalle(db):
    L = [PARTES["bots"], f"Semana {db.get('semana', {}).get('desde')} a {db.get('semana', {}).get('hasta')}; "
                         f"precios hasta {db.get('semana', {}).get('medido_hasta')}"]
    if db.get("error"):
        return "\n".join(L + [f"⚠️ No pude armar los datos de los bots: {db['error']}"])
    for b in db.get("bots", []):
        L += ["", f"🤖 {b.get('nombre')} · {b.get('estrategia', '')}"
                  + ("" if b.get("es_el_gerente") else f" · contenedor: {b.get('contenedor', '?')}")]
        L += [f"⚠️ {p}" for p in b.get("problemas", [])]
        for k in ("arranco", "saldo_inicial_simulado", "saldo_simulado_ahora", "resultado_de_la_semana",
                  "resultado_desde_que_arranco", "exposicion", "lugares_libres_para_comprar", "comision",
                  "estrategia_aplicada", "copia_de_sus_datos"):
            if k in b:
                L.append(f"- {k.replace('_', ' ')}: {b[k]}")
        q = b.get("que_probo_en_la_semana")
        if q:
            L.append(f"- revisó los días {', '.join(q['dias_que_reviso']) or 'ninguno'}; backtests: {q['backtests']}"
                     + (f" ({'; '.join(q['periodos_de_los_backtests'])})" if q["periodos_de_los_backtests"] else ""))
        for x in b.get("intentos_de_aplicar_en_la_semana", []):
            L.append(f"- intentó aplicar el {x['dia']}: {x['resultado']} ({x['motivo']})")
        s = b.get("semana", {})
        for o in s.get("abiertas_en_la_semana", []):
            L.append(f"- compró {o['moneda']} el {o['dia']} a {o['precio_compra']}")
        for o in s.get("cerradas_en_la_semana", []):
            L.append(f"- vendió {o['moneda']} el {o['dia']}: {o['resultado']} ({o['resultado_usdt']}, {o['motivo']})")
        for o in b.get("abiertas_ahora", []):
            L.append(f"- abierta {o['moneda']} desde {o['desde']}: {o['ganancia_aprox']}")
        if b.get("regla_de_compra"):
            L.append(f"Regla: {b['regla_de_compra']}. Señales en la semana: {b.get('senales_de_compra_en_la_semana', 0)}")
        for m in b.get("monedas_frente_a_la_regla", []):
            if "error" in m:
                L.append(f"  {m['moneda']}: {m['error']}")
                continue
            r = [k for k in m if k.startswith("precio_vs_media_")][0]
            mm = [k for k in m if k.startswith("media_") and "_vs_media_" in k][0]
            L.append(f"  {'✅' if m['compraria_con_la_ultima_vela'] else '·'} {m['moneda']} {m['precio']}: "
                     f"precio vs media {m[r]}, media rápida vs lenta {m[mm]}"
                     + (f", volatilidad 30 d {m['volatilidad_30_dias']}" if "volatilidad_30_dias" in m else ""))
    citas = GE.lineas_citas(db.get("_citas_gerente"), detalle=True)
    if citas:
        L += [""] + citas
    c = db.get("comparacion_justa", {})
    if c:
        L += ["", f"⚖️ Comparación desde el {c.get('desde')} ({c.get('dias_transcurridos')} días)"]
        for f in c.get("filas", []):
            L.append(f"- {f.get('bot')}: bot {f.get('resultado_del_bot', f.get('error', '?'))}, comprar y mantener "
                     f"{f.get('comprar_y_mantener', '?')} ({', '.join(f.get('monedas_comprar_y_mantener', []))})")
    return "\n".join(L)


def informe(dom, ds, usar_claude=True, guardar_auditoria=None):
    """(texto para Telegram, datos que vio Claude, detalle {bots, lab, noticias}, detalle de la redacción).
    dom: último día de la semana (pd.Timestamp). ds: datos_semana() del laboratorio (o None si falló)."""
    desde_dia, hasta_dia = (dom - pd.Timedelta(days=6)).date(), dom.date()
    datos = {}
    if ds and ds.get("simulacion"):
        datos["simulacion"] = ds["simulacion"]

    try:
        db = B.datos_bots(hasta_dia)
    except Exception as e:                                           # noqa: BLE001
        log(f"semanal: bots falló: {type(e).__name__}: {e}")
        db = {"error": f"{type(e).__name__}: {str(e)[:120]}", "bots": []}
    datos["semana"] = db.get("semana") or {"desde": desde_dia.strftime("%d/%m/%Y"), "hasta": hasta_dia.strftime("%d/%m/%Y")}
    datos["bots"] = db.get("bots") or [{"nombre": "Bots de Freqtrade", "problemas": [f"no pude leerlos ({db.get('error')})"]}]
    datos["comparacion_justa"] = db.get("comparacion_justa", {"error": "sin datos de los bots"})

    datos["laboratorio"] = _lab_resumido(ds) if ds else {"error": "no pude armar los datos del laboratorio"}
    try:                                   # monedas sumadas esta semana (revisión mensual de la whitelist del bot de 15)
        nov = U.novedades(desde_dia, hasta_dia)
    except Exception as e:                                           # noqa: BLE001
        nov = {"altas": [], "pendientes": {}, "error": f"no pude leer el estado ({type(e).__name__})"}
    if nov["altas"]:
        datos["laboratorio"]["monedas_sumadas_esta_semana"] = [a["moneda"] for a in nov["altas"]]

    try:
        nt = N.datos_semanales(desde_dia, hasta_dia, auditar_con_claude=usar_claude, guardar_en=guardar_auditoria)
    except Exception as e:                                           # noqa: BLE001
        log(f"semanal: noticias falló: {type(e).__name__}: {e}")
        nt = {"resumen": {"error": f"{type(e).__name__}"}, "revisa_vos": [], "auditoria": "",
              "texto_completo": f"📰 Noticias: no pude armar la sección ({type(e).__name__})"}
    datos["noticias"] = nt["resumen"]

    datos["para_mirar"] = {"monedas_cerca_de_la_regla": B.para_mirar(db) if not db.get("error") else [],
                           "patrones_cerca_de_20_casos": _patrones_cerca(ds["tabla_acumulada"]) if ds else [],
                           "aclaracion": "es para mirar, no una recomendación de compra"}
    datos = B.limpiar(datos)

    citas = GE.lineas_citas(db.get("_citas_gerente"))
    extra = "\n".join([*citas, *([""] if citas else []), *nt["revisa_vos"], nt["auditoria"],
                       "", "Detalles: /semanal bots · /semanal lab · /semanal noticias"]).strip()
    texto, det = M.redactar("unificado", datos, usar_claude, extra=extra)
    problemas = [f"⚠️ {b.get('nombre')}: {p}" for b in datos["bots"] for p in b.get("problemas", [])]
    if nt.get("alerta"):
        problemas.append(nt["alerta"])
    problemas += U.lineas_informe(nov)
    if problemas:                          # se garantizan arriba de todo, diga lo que diga Claude
        texto = "\n".join(problemas) + "\n\n" + texto

    detalle = {"bots": texto_bots_detalle(db),
               "lab": (M.respaldo_semanal(ds) if ds else "🧪 Laboratorio: no pude armar los datos."),
               "noticias": nt["texto_completo"]}
    detalle["lab"] = PARTES["lab"] + "\n" + detalle["lab"]
    detalle["noticias"] = PARTES["noticias"] + "\n" + detalle["noticias"]
    return texto, datos, detalle, det


def guardar(carpeta, nombre, texto, datos, detalle):
    os.makedirs(carpeta, exist_ok=True)
    with open(os.path.join(carpeta, nombre + ".txt"), "w", encoding="utf-8") as f:
        f.write(texto + "\n")
    guardar_json(os.path.join(carpeta, nombre + "_datos.json"), datos)
    guardar_json(os.path.join(carpeta, nombre + "_detalle.json"), detalle)


def ultimo_detalle(carpetas):
    """(ruta, detalle) del _detalle.json más reciente entre las carpetas, o (None, None)."""
    rutas = []
    for c in carpetas:
        if os.path.isdir(c):
            rutas += [os.path.join(c, f) for f in os.listdir(c) if f.endswith("_detalle.json")]
    if not rutas:
        return None, None
    r = max(rutas, key=os.path.getmtime)
    with open(r, encoding="utf-8") as f:
        return r, json.load(f)
