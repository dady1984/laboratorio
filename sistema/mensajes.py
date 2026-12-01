"""Mensaje diario e informe semanal: datos en JSON -> texto de Claude (claude -p sin herramientas) o respaldo por código.

Todos los números van ya formateados como texto en castellano ("+1,23%"), así Claude los copia tal cual y el
control de números inventados funciona igual que en ~/trading/.../informe_semanal.py.
"""
import pandas as pd

from comun import (AVISO_SIMULACION, COMPRA, MIN_CASOS, NO_COMPRAR, NOMBRES, PLAZOS, UMBRAL_MUCHAS, claude_redactar,
                   numeros_inventados, pct)

AVISO_FIJO = "Esto es un laboratorio de estadística, no una recomendación de compra o venta."
ESTADO_TXT = {"prometedor": "prometedor", "dudoso": "dudoso (se vio en uno solo de los dos períodos)",
              "descartado": "descartado (no se vio de forma clara)"}
POCOS_CASOS = MIN_CASOS

SISTEMA_DIARIO = """Sos el asistente de un laboratorio de estadística de patrones de precios que corre en una Raspberry Pi.
Le escribís el aviso del día a David, que NO es experto en bolsa. Castellano rioplatense, simple y amable.
Recibís SOLO los datos del día en JSON. Escribí en texto plano para Telegram (sin Markdown, sin asteriscos,
sin tablas; guiones para listas y algún emoji para los títulos), de 120 a 280 palabras:
1. Qué patrones aparecieron hoy en acciones y en cuáles. Separá "candidatos de compra según el libro"
   (P2, P10, P13) de "no comprar todavía" (P6, P11, P12). Explicá cada patrón con palabras simples una vez.
2. Para cada uno, qué dice el libro: el exceso esperado (cuánto más o menos que un día cualquiera), el % de veces
   que subió contra lo normal, el estado oficial y si se sostiene en ETFs. Si es "descartado" o "dudoso", decí
   claramente que la evidencia es débil.
3. Si hay "dia_de_muchas_senales", avisá que el mismo patrón salió en muchos activos a la vez y que en la
   investigación los meses de crisis fueron justo donde comprar caídas salió mal.
4. Si hay predicciones vencidas, contá cuántas acertaron el signo esperado y cuáles no.
5. Cerrá con una frase: es un laboratorio, no una recomendación.
Reglas: usá SOLO los datos. No busques ni inventes noticias, causas, precios ni predicciones nuevas. No opines más
allá de las estadísticas. No recomiendes comprar ni vender. No pongas firma."""

SISTEMA_SEMANAL = """Sos el asistente de un laboratorio de estadística de patrones de precios que corre en una Raspberry Pi.
Le escribís el informe semanal a David, que NO es experto en bolsa. Castellano rioplatense, simple y amable.
Recibís SOLO los datos en JSON. Texto plano para Telegram (sin Markdown, sin asteriscos, sin tablas; guiones
y algún emoji para títulos), de 180 a 380 palabras.
Si en los datos existe el campo "simulacion", la PRIMERA línea del informe tiene que ser exactamente ese texto,
en mayúsculas, y tenés que repetir al final que no cuenta como resultado.
1. Eventos de la semana: cuántos hubo y cuáles importan (los de acciones P2, P10, P13, P6, P11, P12).
2. Predicciones verificadas en la semana: cuántas acertaron el signo esperado.
3. El acumulado: decí desde qué fecha cuenta (campo "acumulado_desde", por ejemplo "hacia adelante desde el
   30/11/2026"). Para cada patrón decí SIEMPRE cuántos casos lleva. Solo las filas que traen porcentajes se
   comparan contra lo que prometía la historia; las que tienen "pocos_casos" no traen porcentajes: decí solo
   cuántos casos lleva y que con menos de 20 todavía no se compara. Si "tabla_acumulada" está vacía, decí que
   todavía no venció ninguna predicción.
4. Si hubo días de muchas señales, mencionarlo.
5. Cerrá con una frase: es un laboratorio, no una recomendación.
Reglas: usá SOLO los datos. Nada de noticias, causas ni predicciones nuevas. No recomiendes comprar ni vender.
No pongas firma."""

FORMATO = ("\n- Cada número que uses, copialo exactamente como aparece en los datos, con el mismo formato "
           "(mismos puntos, comas, signos y %). No lo conviertas, no lo redondees y no hagas cuentas nuevas.")


# ---------------------------------------------------------------- piezas de datos
def _expectativa(r):
    return {f"{h}_ruedas": {
        "exceso_esperado": pct(r.get(f"esp_exc_{h}")),
        "veces_que_subio": pct(r.get(f"esp_pos_{h}"), 0, False),
        "lo_normal_un_dia_cualquiera": pct(r.get(f"base_pos_{h}"), 0, False),
        "se_sostiene_en_etfs": r.get(f"etf_{h}"),
    } for h in PLAZOS}


def evento_json(r):
    return {"fecha": str(pd.Timestamp(r["fecha_senal"]).date()), "activo": r["activo"], "grupo": r["grupo"],
            "patron": r["patron"], "nombre": NOMBRES[r["patron"]],
            "tipo": ("candidato de compra" if r["patron"] in COMPRA else
                     "no comprar todavía" if r["patron"] in NO_COMPRAR else "solo se registra"),
            "estado_oficial_libro": ESTADO_TXT.get(r["estado_oficial"], r["estado_oficial"]),
            "mismo_patron_hoy_en_activos": int(r.get("n_mismo_dia", 1)),
            "dia_de_muchas_senales": bool(r.get("muchas_senales", False)),
            "lo_que_espera_el_libro": _expectativa(r)}


def vencida_json(r, h):
    sg = r.get(f"signo_{h}")
    return {"activo": r["activo"], "grupo": r["grupo"], "patron": r["patron"], "nombre": NOMBRES[r["patron"]],
            "fecha_senal": str(pd.Timestamp(r["fecha_senal"]).date()), "plazo_ruedas": h,
            "entrada": str(pd.Timestamp(r["fecha_entrada"]).date()) if pd.notna(r["fecha_entrada"]) else "—",
            "salida": str(pd.Timestamp(r[f"fecha_salida_{h}"]).date()),
            "retorno_real": pct(r[f"ret_{h}"]), "exceso_real_vs_base": pct(r[f"exc_{h}"]),
            "esperaba": "exceso positivo" if sg > 0 else "exceso negativo" if sg < 0 else "sin signo",
            "exceso_esperado": pct(r.get(f"esp_exc_{h}")),
            "acerto_el_signo": ("sí" if r[f"acierto_{h}"] == 1 else "no") if pd.notna(r[f"acierto_{h}"]) else "—"}


def tabla_json(acum):
    out = []
    if acum is None or acum.empty:
        return out
    for _, a in acum[acum.verificados > 0].iterrows():
        fila = {"grupo": a.grupo, "patron": a.patron, "nombre": NOMBRES[a.patron], "plazo_ruedas": int(a.plazo),
                "casos_verificados": int(a.verificados), "pocos_casos": bool(a.verificados < POCOS_CASOS)}
        if not fila["pocos_casos"]:        # con menos de 20 casos no se muestra ninguna comparación
            fila.update({"aciertos": int(a.aciertos),
                         "pct_aciertos_hacia_adelante": pct(a.pct_aciertos, 0, False),
                         "pct_aciertos_que_prometia_la_historia": pct(a.pct_historia, 0, False),
                         "exceso_real_medio": pct(a.exceso_real_medio), "exceso_del_libro": pct(a.exceso_libro)})
        out.append(fila)
    return out


# ---------------------------------------------------------------- textos de respaldo (sin IA)
def _linea_evento(e):
    x = e["lo_que_espera_el_libro"]["20_ruedas"]
    return (f"- {e['activo']} · {e['patron']} {e['nombre']} ({e['fecha']}). Libro a 20 ruedas: exceso {x['exceso_esperado']}, "
            f"subió {x['veces_que_subio']} (normal {x['lo_normal_un_dia_cualquiera']}), ETFs: {x['se_sostiene_en_etfs']}. "
            f"Estado: {e['estado_oficial_libro']}." + (" ⚠️ día de muchas señales" if e["dia_de_muchas_senales"] else ""))


def respaldo_diario(d):
    L = [f"🧪 Laboratorio · {d['fecha']}"]
    for titulo, clave in (("🟢 Candidatos de compra según el libro", "candidatos_de_compra"),
                          ("🟠 No comprar todavía", "no_comprar_todavia")):
        if d[clave]:
            L += ["", titulo] + [_linea_evento(e) for e in d[clave]]
    if d["dias_de_muchas_senales"]:
        L += ["", "⚠️ Día de muchas señales: " + "; ".join(
            f"{m['patron']} en {m['activos']} {m['grupo']}" for m in d["dias_de_muchas_senales"]),
              "En la investigación, los meses de crisis fueron justo donde comprar caídas salió mal."]
    if d["predicciones_vencidas"]:
        ok = sum(1 for v in d["predicciones_vencidas"] if v["acerto_el_signo"] == "sí")
        L += ["", f"📏 Predicciones vencidas: {len(d['predicciones_vencidas'])} ({ok} acertaron el signo)"]
        L += [f"- {v['activo']} {v['patron']} a {v['plazo_ruedas']} ruedas: retorno {v['retorno_real']}, exceso "
              f"{v['exceso_real_vs_base']} (esperaba {v['esperaba']}) → {v['acerto_el_signo']}" for v in d["predicciones_vencidas"]]
    L += ["", AVISO_FIJO]
    return "\n".join(L)


def respaldo_semanal(d):
    L = ([f"⚠️ {d['simulacion']}", ""] if d.get("simulacion") else []) + [
         f"📊 Laboratorio · informe semanal ({d['desde']} a {d['hasta']})", "",
         f"Eventos registrados: {d['eventos_semana']['total']} (en acciones que importan: {len(d['eventos_semana']['importantes'])})"]
    L += [f"- {e['activo']} {e['patron']} {e['nombre']} ({e['fecha']})" for e in d["eventos_semana"]["importantes"][:25]]
    v = d["verificadas_semana"]
    L += ["", f"📏 Verificadas esta semana: {v['total']} ({v['aciertos']} acertaron el signo)"]
    L += ["", f"📚 Acumulado {d['acumulado_desde']}"]
    if not d["tabla_acumulada"]:
        L.append("- Todavía no venció ninguna predicción.")
    for t in d["tabla_acumulada"]:
        if t["pocos_casos"]:
            L.append(f"- {t['grupo']} {t['patron']} {t['plazo_ruedas']}r: {t['casos_verificados']} casos "
                     f"(menos de {POCOS_CASOS}: todavía no se compara)")
        else:
            L.append(f"- {t['grupo']} {t['patron']} {t['plazo_ruedas']}r: {t['aciertos']}/{t['casos_verificados']} "
                     f"({t['pct_aciertos_hacia_adelante']}) vs historia {t['pct_aciertos_que_prometia_la_historia']}")
    if d["dias_de_muchas_senales"]:
        L += ["", "⚠️ Días de muchas señales: " + "; ".join(
            f"{m['fecha']} {m['patron']} en {m['activos']} {m['grupo']}" for m in d["dias_de_muchas_senales"])]
    L += ["", AVISO_FIJO] + ([f"⚠️ {d['simulacion']}"] if d.get("simulacion") else [])
    return "\n".join(L)


# ---------------------------------------------------------------- redacción
FIRMA = "— Redactado por Claude con los datos del laboratorio."


def redactar(tipo, datos, usar_claude=True, extra=""):
    """(texto, detalle). tipo = 'diario' | 'semanal'. extra: líneas armadas por código (p. ej. noticias) que van
    al final del cuerpo, ANTES de la firma o de la nota de resumen automático. No pasan por Claude."""
    sistema = (SISTEMA_DIARIO if tipo == "diario" else SISTEMA_SEMANAL) + FORMATO
    texto, detalle = (None, "pedido sin Claude") if not usar_claude else claude_redactar(sistema, datos)
    if texto:
        malos = numeros_inventados(texto, datos)
        if malos:
            detalle = f"descarté el texto de Claude: números que no están en los datos ({', '.join(malos[:5])})"
            texto = None
    if texto and datos.get("simulacion") and AVISO_SIMULACION.lower() not in texto.lower()[:300]:
        detalle, texto = "descarté el texto de Claude: no dijo al principio que es una simulación", None
    if texto:
        if AVISO_FIJO.lower()[:30] not in texto.lower():
            texto += "\n\n" + AVISO_FIJO
        texto += ("\n\n" + extra if extra else "") + "\n\n" + FIRMA
    else:
        texto = ((respaldo_diario(datos) if tipo == "diario" else respaldo_semanal(datos))
                 + ("\n\n" + extra if extra else "") + f"\n\n(Resumen automático sin IA: {detalle})")
    return texto, detalle


def umbral_txt():
    return ", ".join(f"{g}: {n} activos" for g, n in UMBRAL_MUCHAS.items())
