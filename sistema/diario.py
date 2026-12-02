"""Corrida diaria del laboratorio (la lanza el timer de systemd a las 21:30, hora argentina).

1. Actualiza precios (cripto: velas cerradas; acciones: solo si hubo rueda). Si un activo falla, se anota y se sigue.
   La primera corrida de cada mes suma las monedas nuevas de la whitelist del bot de 15 (universo.py; nunca saca).
   Las cripto sumadas después del libro registran desde su alta, marcadas "fuera_base", y se cuentan aparte.
2. Detecta P1..P18 en los días cerrados nuevos de cada activo (si la Pi estuvo apagada, se pone al día),
   con investigacion/patrones.py → detectar() sobre toda la historia (regla "una vez por episodio" idéntica).
3. Registra cada evento con lo que espera el libro (5/10/20/60 ruedas). La entrada es el cierre de t+1.
4. Verifica predicciones vencidas: retorno real, exceso contra la base del activo y si acertó el signo.
5. Marca "día de muchas señales" (umbral fijo en comun.UMBRAL_MUCHAS).
6. Manda mensaje solo si pasó algo relevante (ver comun.AVISAN). Los domingos, informe semanal.
   Noticias (sistema/noticias.py): a cada evento nuevo le agrega el resumen de noticias de ese activo (24 h y 7 días,
   solo noticias capturadas ANTES de la señal); el mensaje suma una línea con las de los activos que dieron señal y
   avisa si la recolección no corrió en 6 h.
   Los domingos el informe es el UNIFICADO (semanal.py): los dos bots de Freqtrade (solo lectura) + laboratorio +
   noticias ("Revisá vos" y auditoría). Los detalles largos quedan para /semanal en el bot.
7. healthchecks: ping al terminar bien, /fail si falla (HC_URL en .env; vacío = desactivado).

Uso:
  diario.py                     corrida real
  diario.py --prueba            corre el día actual SIN tocar el registro y manda el mensaje marcado PRUEBA
  diario.py --prueba --domingo  además arma el informe semanal unificado marcado PRUEBA
  opciones: --sin-datos (no baja precios)  --sin-claude  --no-enviar (solo imprime)  --solo-semanal
  diario.py --simular N         con LAB_REGISTRO=<carpeta nueva en ~/laboratorio/pruebas/> recorre los últimos N días
                                como si corriera cada día. Son datos históricos (dentro de la muestra): todo lo que sale
                                de ahí va marcado como SIMULACIÓN y no cuenta como resultado.

Carpetas: registro/ = solo el registro real (desde 2026-11-30). pruebas/ = salidas de --prueba y simulaciones.
"""
import fcntl
import os
import sys
import time
import traceback
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd

from comun import (AVISAN, AVISO_SIMULACION, ESTADO_DIR, GRUPOS, PLAZOS, PRUEBAS, REGISTRO, SIMULACION,
                   guardar_json, leer_json, log, ping_salud, telegram)
import datos_diarios as D
import mensajes as M
import noticias as N
import registro as R
import semanal as S
import universo as U

ARG = ZoneInfo("America/Buenos_Aires")
DIAS = os.path.join(REGISTRO, "dias")
SEMANAL = os.path.join(REGISTRO, "semanal")
ULTIMO = os.path.join(REGISTRO, "ultimo.json")


def hoy_arg():
    return pd.Timestamp(datetime.now(ARG).date())


def cargar_series():
    m = D.manifiesto()
    out = {}
    for grupo in GRUPOS:
        for tk in sorted(m.get(grupo, {})):
            try:
                out[f"{grupo}/{tk}"] = D.cargar(grupo, tk)
            except Exception as e:                                   # noqa: BLE001
                log(f"no pude leer {grupo}/{tk}: {e}")
    return out


# ---------------------------------------------------------------- un día
def paso(series, ev, estado, hoy, solo_ultimo=False, desde_inicio=None):
    """Detecta, registra y verifica. Devuelve (ev, estado, ids_nuevos, verificaciones).
    solo_ultimo=True (modo prueba): toma solo el último día cerrado de cada activo, aunque ya esté registrado."""
    filas, ids_dia = [], []
    existentes = set(ev["id"]) if "id" in ev else set()
    man = D.manifiesto()
    for clave, df in series.items():
        grupo, tk = clave.split("/")
        if len(df) < 2:
            continue
        ultimo = estado.get(clave)
        alta = U.alta_de(tk, man) if grupo == "cripto" else None     # cripto sumada después: cuenta desde su alta
        if solo_ultimo:
            desde = df.index[-2]
        elif ultimo is not None:
            desde = pd.Timestamp(ultimo)
        else:
            desde = alta - pd.Timedelta(days=1) if alta is not None else df.index[-2]
        for fecha, cod in R.detectar_desde(df, grupo, desde):
            if desde_inicio is not None and fecha < desde_inicio:
                continue                    # antes del inicio del registro: no cuenta
            if alta is not None and not solo_ultimo and fecha < alta:
                continue                    # antes de que la moneda entrara al laboratorio: no cuenta
            f = R.fila_evento(fecha, grupo, tk, cod, df)
            ids_dia.append(f["id"])
            if f["id"] not in existentes:
                filas.append(f)
        estado[clave] = str(df.index[-1].date())
    if filas:
        nuevo = pd.DataFrame(filas)
        ev = nuevo if ev.empty else pd.concat([ev, nuevo], ignore_index=True)
    ev = R.marcar_muchas(ev.reset_index(drop=True))
    ev, verifs = R.completar(ev, series, hoy)
    return ev, estado, ids_dia, verifs


def datos_del_dia(ev, ids, verifs, hoy, errores):
    por_id = ev.set_index("id")
    dia = por_id.loc[[i for i in ids if i in por_id.index]].reset_index() if ids else ev.iloc[0:0]
    acc = dia[dia.grupo == "acciones"] if len(dia) else dia
    compra = [M.evento_json(r) for _, r in acc.iterrows() if r["patron"] in M.COMPRA]
    nocomp = [M.evento_json(r) for _, r in acc.iterrows() if r["patron"] in M.NO_COMPRAR]
    vencidas, vencidas_avisan = [], []
    for v in verifs:
        r = por_id.loc[v["id"]].copy()
        r["id"] = v["id"]
        j = M.vencida_json(r, v["plazo"])
        vencidas.append(j)
        if r["grupo"] == "acciones" and r["patron"] in AVISAN:
            vencidas_avisan.append(j)
    muchas = []
    if len(dia):
        for (g, p, f), x in dia[dia.muchas_senales.astype(bool)].groupby(["grupo", "patron", "fecha_senal"]):
            muchas.append({"grupo": g, "patron": p, "nombre": M.NOMBRES[p], "fecha": str(pd.Timestamp(f).date()),
                           "activos": int(x.n_mismo_dia.iloc[0]), "umbral": M.UMBRAL_MUCHAS[g]})
    otros = (dia[~dia.index.isin(acc[acc.patron.isin(AVISAN)].index)] if len(dia) else dia)
    return {
        "fecha": str(hoy.date()),
        "candidatos_de_compra": compra,
        "no_comprar_todavia": nocomp,
        "predicciones_vencidas": vencidas_avisan,
        "dias_de_muchas_senales": muchas,
        "otros_eventos_registrados_sin_aviso": int(len(otros)),
        "predicciones_vencidas_de_otros_patrones": len(vencidas) - len(vencidas_avisan),
        "activos_con_error_de_datos": sorted(errores),
        "aclaracion": M.AVISO_FIJO,
        "como_leer": {"exceso_esperado": "cuánto más (o menos) que comprar ese activo un día cualquiera, según la historia",
                      "entrada": "se compra al cierre del día siguiente a la señal; los plazos se cuentan en ruedas",
                      "estado_oficial_libro": "regla fijada antes de ver los datos (prometedor / dudoso / descartado)"},
        "_todas_las_vencidas": vencidas,
    }


# ---------------------------------------------------------------- noticias
COLS_NOTICIAS = ["noticias_24h_n", "noticias_24h_clasif", "noticias_24h_tono", "noticias_24h_temas",
                 "noticias_7d_n", "noticias_7d_clasif", "noticias_7d_tono", "noticias_7d_temas", "noticias_cobertura"]


def agregar_noticias(ev, ids):
    """Completa las columnas de noticias de los eventos de hoy que todavía no las tienen. Solo cuentan noticias
    capturadas antes del cierre de la señal (así un evento registrado tarde no 've' noticias posteriores).
    Si no hay base de noticias, deja las columnas vacías y sigue."""
    if not len(ev) or not ids:
        return ev
    for c in COLS_NOTICIAS:
        if c not in ev:
            ev[c] = None
    ev[COLS_NOTICIAS] = ev[COLS_NOTICIAS].astype(object)
    try:
        con = N.conectar(solo_lectura=True)
    except Exception as e:                                           # noqa: BLE001
        log(f"noticias: no pude abrir la base ({e})")
        return ev
    if con is None:
        return ev
    try:
        quiero = set(ids)
        for i, r in ev.iterrows():
            # también si falta la cobertura (eventos registrados antes de que existiera esa columna). Recalcular es
            # seguro: solo cuentan titulares capturados antes de la señal, así que el conteo no cambia con el tiempo.
            if r["id"] in quiero and (pd.isna(r.get("noticias_7d_n")) or pd.isna(r.get("noticias_cobertura"))):
                for k, v in N.resumen_evento(con, R.grupo_datos(r), r["activo"], pd.Timestamp(r["fecha_senal"])).items():
                    ev.at[i, k] = v
    except Exception as e:                                           # noqa: BLE001
        log(f"noticias: no pude resumir ({type(e).__name__}: {e})")
    finally:
        con.close()
    return ev


def noticias_de_senales(ev, ids):
    """Resumen de noticias de los eventos que van en el mensaje (acciones con P2/P10/P13/P6/P11/P12)."""
    if not len(ev) or not ids or "noticias_7d_n" not in ev:
        return []
    x = ev[ev["id"].isin(ids) & (ev["grupo"] == "acciones") & ev["patron"].isin(AVISAN)]
    out = []
    for _, r in x.iterrows():
        e = {"activo": r["activo"], "grupo": r["grupo"], "patron": r["patron"], "fecha": str(pd.Timestamp(r["fecha_senal"]).date())}
        for c in COLS_NOTICIAS:
            v = r.get(c)
            e[c] = None if (v is None or (isinstance(v, float) and v != v)) else v
        for c in ("noticias_7d_n", "noticias_24h_n", "noticias_7d_clasif", "noticias_24h_clasif"):
            e[c] = None if e[c] is None else int(e[c])
        out.append(e)
    return out


def relevante(d):
    return bool(d["candidatos_de_compra"] or d["no_comprar_todavia"] or d["predicciones_vencidas"])


def para_claude(d):
    return {k: v for k, v in d.items() if not k.startswith("_")}


# ---------------------------------------------------------------- semana
def domingo_pendiente(hoy, ultima_corrida):
    """Fecha del domingo cuyo informe toca hoy, o None. El lunes solo si el domingo no hubo corrida
    (Pi apagada) pero sí hubo corridas antes (en la primera corrida de todas no se manda un semanal vacío)."""
    if hoy.day_of_week == 6:
        dom = hoy
    elif hoy.day_of_week == 0 and ultima_corrida and pd.Timestamp(ultima_corrida[:10]) < hoy - pd.Timedelta(days=1):
        dom = hoy - pd.Timedelta(days=1)
    else:
        return None
    return None if os.path.exists(os.path.join(SEMANAL, f"{dom.date()}.txt")) else dom


def datos_semana(ev, hasta):
    ini = R.inicio()
    desde = hasta - pd.Timedelta(days=6)
    sem_todo = ev[(ev.fecha_senal >= desde) & (ev.fecha_senal <= hasta)] if len(ev) else ev
    nueva = R.fuera_base_col(sem_todo) if len(sem_todo) else pd.Series(dtype=bool)
    sem = sem_todo[~nueva] if len(sem_todo) else sem_todo       # las cripto nuevas se cuentan aparte (abajo)
    sem_n = sem_todo[nueva] if len(sem_todo) else sem_todo
    imp = sem[(sem.grupo == "acciones") & sem.patron.isin(AVISAN)] if len(sem) else sem
    ver, ok, ver_n, ok_n = [], 0, 0, 0
    for h in PLAZOS:
        if len(ev) == 0 or f"verificado_{h}" not in ev:
            continue
        x = ev[ev[f"verificado_{h}"].astype(str).between(str(desde.date()), str(hasta.date()))]
        nx = R.fuera_base_col(x)
        for (_, r), n in zip(x.iterrows(), nx):
            if n:                                       # cripto nuevas: aparte
                ver_n += 1
                ok_n += int(r[f"acierto_{h}"] == 1)
                continue
            ver.append(M.vencida_json(r, h))
            ok += int(r[f"acierto_{h}"] == 1)
    muchas = []
    if len(sem):
        for (g, p, f), x in sem[sem.muchas_senales.astype(bool)].groupby(["grupo", "patron", "fecha_senal"]):
            muchas.append({"grupo": g, "patron": p, "fecha": str(pd.Timestamp(f).date()), "activos": int(x.n_mismo_dia.iloc[0])})
    por_patron = sem.groupby(["grupo", "patron"]).size() if len(sem) else {}
    d = {} if not ini.get("simulacion") else {"simulacion": AVISO_SIMULACION}
    return {**d,
        "desde": str(desde.date()), "hasta": str(hasta.date()),
        "acumulado_desde": "hacia adelante desde el " + pd.Timestamp(ini["inicio"]).strftime("%d/%m/%Y"),
        "eventos_semana": {"total": int(len(sem)),
                           "por_patron": [{"grupo": g, "patron": p, "nombre": M.NOMBRES[p], "veces": int(n)}
                                          for (g, p), n in (por_patron.items() if len(sem) else [])],
                           "importantes": [M.evento_json(r) for _, r in imp.iterrows()]},
        "cripto_nuevas_fuera_de_la_base": {
            "que_es": "monedas del bot de 15 sumadas después del libro; mismos patrones y reglas, contadas aparte",
            "eventos_semana": int(len(sem_n)),
            "por_patron": [{"patron": p, "nombre": M.NOMBRES[p], "veces": int(n)}
                           for p, n in (sem_n.groupby("patron").size().items() if len(sem_n) else [])],
            "monedas_con_eventos": sorted(sem_n["activo"].unique().tolist()) if len(sem_n) else [],
            "verificadas_semana": ver_n, "aciertos": ok_n},
        "verificadas_semana": {"total": len(ver), "aciertos": ok,
                               "detalle_acciones_que_avisan": [v for v in ver if v["grupo"] == "acciones" and v["patron"] in AVISAN][:40]},
        "tabla_acumulada": M.tabla_json(R.acumulado(ev)),
        "pocos_casos_significa": f"menos de {M.POCOS_CASOS} casos verificados: todavía no se compara contra lo prometido",
        "dias_de_muchas_senales": muchas,
        "aclaracion": M.AVISO_FIJO,
    }


# ---------------------------------------------------------------- principal
def _enviar(texto, enviar):
    print(texto, flush=True)
    if enviar:
        if not telegram(texto):
            raise RuntimeError("no pude mandar el mensaje por Telegram")


def correr(prueba=False, domingo=False, sin_datos=False, usar_claude=True, enviar=True, solo_semanal=False):
    hoy = hoy_arg()
    errores = {}
    if not sin_datos:
        errores = D.actualizar()["errores"]
        if not prueba:
            try:                            # una vez por mes: monedas nuevas de la whitelist del bot de 15
                r = U.revisar(hoy)
                if r is not None:
                    log(f"universo: revisión mensual: altas {r['altas'] or 'ninguna'}"
                        + (f", pendientes {r['pendientes']}" if r["pendientes"] else "")
                        + (f", error: {r['error']}" if r["error"] else ""))
            except Exception as e:                                   # noqa: BLE001  (nunca frena la corrida)
                log(f"universo: la revisión mensual falló: {type(e).__name__}: {e}")
    series = cargar_series()
    if not series:
        raise RuntimeError("no hay series de precios para leer")
    ev = R.leer_eventos()
    est_json = leer_json(R.ESTADO, {}) or {}
    estado, ultima_corrida = est_json.get("ultimo_procesado", {}), est_json.get("actualizado")
    ini = R.inicio()
    ev, estado, ids, verifs = paso(series, ev, dict(estado), hoy, solo_ultimo=prueba,
                                   desde_inicio=None if prueba else pd.Timestamp(ini["inicio"]))
    ev = agregar_noticias(ev, ids)
    d = datos_del_dia(ev, ids, verifs, hoy, errores)
    d["_noticias"] = noticias_de_senales(ev, ids)          # va con "_": no se le pasa a Claude
    try:
        salud_ok, salud_txt = N.salud()
    except Exception as e:                                           # noqa: BLE001  (las noticias nunca frenan la corrida)
        salud_ok, salud_txt = False, f"⚠️ Noticias: no pude revisar la recolección ({type(e).__name__})"
    d["_salud_noticias"] = salud_txt
    hay = relevante(d)
    log(f"día {hoy.date()}: {len(ids)} eventos, {len(d['_todas_las_vencidas'])} verificaciones, relevante={hay}")

    texto, detalle = None, "sin mensaje (nada relevante)"
    if solo_semanal:
        detalle = "mensaje diario omitido (--solo-semanal)"
    elif hay or prueba:
        try:
            activa = N.cfg_clasificacion()["activa"]
        except Exception:                                            # noqa: BLE001
            activa = False
        extra = "\n".join(x for x in (N.linea_mensaje(d["_noticias"], activa), salud_txt) if x)
        texto, detalle = M.redactar("diario", para_claude(d), usar_claude, extra=extra)
        if prueba:
            texto = ((f"⚠️ {AVISO_SIMULACION}\n" if SIMULACION else "") + "🧪 PRUEBA — así se vería el mensaje de hoy" +
                     ("" if hay else " (en una corrida real NO se mandaría: no hubo nada relevante)") + "\n\n" + texto)
        _enviar(texto, enviar)
    elif not salud_ok:                       # sin mensaje del día, pero la recolección de noticias está caída: avisar igual
        texto, detalle = f"🧪 Laboratorio · {hoy.date()}\n{salud_txt}", "solo aviso de noticias (nada relevante en patrones)"
        _enviar(texto, enviar)
    log(f"mensaje: {detalle}")

    resumen = {"fecha": str(hoy.date()), "hora": datetime.now(ARG).isoformat(timespec="seconds"),
               "relevante": hay, "mensaje": texto, "detalle_redaccion": detalle, "datos": d,
               "eventos_hoy": len(ids), "errores_datos": errores}
    if prueba:
        guardar_json(os.path.join(PRUEBAS, "salidas", f"{hoy.date()}_{time.strftime('%H%M%S')}.json"), resumen)
    else:
        R.guardar_eventos(ev)
        guardar_json(R.ESTADO, {"ultimo_procesado": estado, "actualizado": resumen["hora"]})
        guardar_json(os.path.join(DIAS, f"{hoy.date()}.json"), resumen)
        guardar_json(ULTIMO, resumen)

    dom = hoy if domingo else (None if prueba else domingo_pendiente(hoy, ultima_corrida))
    if dom is not None:
        # informe semanal UNIFICADO (bots de Freqtrade + laboratorio + noticias): ver semanal.py
        # en prueba, el laboratorio se arma con lo guardado (no con los eventos del día que la prueba armó en memoria)
        try:
            ds = datos_semana(R.leer_eventos() if prueba else ev, dom)
        except Exception as e:                                       # noqa: BLE001
            log(f"semanal: laboratorio falló: {type(e).__name__}: {e}")
            ds = None
        carpeta = os.path.join(PRUEBAS, "salidas") if prueba else SEMANAL
        nombre = f"semanal_{dom.date()}_{time.strftime('%H%M%S')}" if prueba else str(dom.date())
        txt, datos_sem, detalle_sem, det = S.informe(
            dom, ds, usar_claude,
            guardar_auditoria=(os.path.join(carpeta, nombre + "_auditoria_noticias.json") if prueba
                               else os.path.join(N.AUDITORIAS, f"{dom.date()}.json")))
        if prueba:
            txt = ("🧪 PRUEBA — informe semanal unificado" + (" (laboratorio: simulación)" if SIMULACION else "")
                   + "\n\n" + txt)
        log(f"informe semanal: {det}")
        _enviar(txt, enviar)
        S.guardar(carpeta, nombre, txt, datos_sem, detalle_sem)
    return resumen, errores


def simular(n_dias, usar_claude=True, enviar=False):
    """Recorre los últimos n_dias (cortando las series a cada día) sobre LAB_REGISTRO. Solo para probar."""
    if not SIMULACION:
        raise SystemExit("--simular necesita LAB_REGISTRO apuntando a una carpeta de prueba (nunca registro/)")
    if os.path.exists(R.EVENTOS):
        raise SystemExit(f"{REGISTRO} ya tiene eventos: usá una carpeta nueva")
    completas = cargar_series()
    fin = max(df.index[-1] for df in completas.values())
    guardar_json(R.INICIO, {"inicio": str((fin - pd.Timedelta(days=n_dias)).date()), "simulacion": True,
                            "nota": AVISO_SIMULACION})
    ev, estado = R.leer_eventos(), {}
    for k in range(n_dias, -1, -1):
        dia = fin - pd.Timedelta(days=k)
        series = {c: df[df.index <= dia] for c, df in completas.items()}
        ev, estado, ids, verifs = paso(series, ev, estado, dia + pd.Timedelta(days=1))
    R.guardar_eventos(ev)
    guardar_json(R.INICIO, {"inicio": str(pd.Timestamp(ev.fecha_senal.min()).date()), "simulacion": True,
                            "nota": AVISO_SIMULACION})
    guardar_json(R.ESTADO, {"ultimo_procesado": estado})
    log(f"simulación: {len(ev)} eventos registrados en {n_dias} días")
    return ev


def main(argv):
    prueba = "--prueba" in argv
    opciones = dict(prueba=prueba, domingo="--domingo" in argv, sin_datos="--sin-datos" in argv,
                    usar_claude="--sin-claude" not in argv, enviar="--no-enviar" not in argv,
                    solo_semanal="--solo-semanal" in argv)
    if "--simular" in argv:
        simular(int(argv[argv.index("--simular") + 1]))
        return 0
    if SIMULACION and not prueba:
        raise SystemExit("con LAB_REGISTRO (simulación) solo se puede correr con --prueba")
    os.makedirs(REGISTRO, exist_ok=True)
    os.makedirs(ESTADO_DIR, exist_ok=True)
    lock = open(os.path.join(ESTADO_DIR, ".corrida.lock"), "w")
    t0 = time.time()
    while True:                                   # si hay otra corrida (p. ej. /probar), espero hasta 20 min
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError:
            if time.time() - t0 > 1200:
                log("otra corrida sigue en marcha hace 20 min; salgo")
                return 1
            time.sleep(10)

    if not prueba:
        ping_salud("/start")
    try:
        resumen, errores = correr(**opciones)
        if not prueba:
            n_total = len(D.manifiesto().get("cripto", {})) + len(D.manifiesto().get("acciones", {}))
            cuerpo = f"ok {resumen['fecha']}: {resumen['eventos_hoy']} eventos; errores de datos: {', '.join(errores) or 'ninguno'}"
            if len(errores) > n_total / 2:        # más de la mitad sin datos: es una falla, no un activo suelto
                ping_salud("/fail", cuerpo)
            else:
                ping_salud("", cuerpo)
        log("=== fin OK ===")
        return 0
    except Exception as e:                                           # noqa: BLE001
        log(f"ERROR: {type(e).__name__}: {e}")
        log(traceback.format_exc())
        if not prueba:
            ping_salud("/fail", f"{type(e).__name__}: {e}\n{traceback.format_exc()[-3000:]}")
        telegram(f"⚠️ Laboratorio — la corrida {'de PRUEBA ' if prueba else ''}diaria falló ({type(e).__name__}: {str(e)[:200]}). "
                 "Lo registrado queda guardado; se reintenta en la próxima corrida.")
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
