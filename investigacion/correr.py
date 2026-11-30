"""Orquestador reanudable de la investigación de patrones.

Etapas: descarga (25%) -> test sin futuro + patrones por activo (50%) -> medición/resumen (75%) -> informe (100%).
Cada etapa guarda lo que termina y al volver a correr saltea lo hecho.
- Avance:  ~/laboratorio/informes/2026-11-30_base/avance.log
- Estado:  ~/laboratorio/informes/2026-11-30_base/estado.json (avisos ya mandados, si terminó)
- Con --reboot (lo usa el @reboot del crontab): avisa por Telegram que la Pi se reinició y retoma.
- Al terminar: borra del crontab la línea marcada con MARCA_CRON.
"""
import fcntl
import json
import os
import subprocess
import sys
import time
import traceback
from datetime import datetime

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)

BASE = os.path.expanduser("~/laboratorio")
SALIDA = os.path.join(BASE, "informes", "2026-11-30_base")
ESTADO = os.path.join(SALIDA, "estado.json")
LOCK = os.path.join(SALIDA, ".correr.lock")
PY = os.path.join(BASE, ".venv", "bin", "python")
MARCA_CRON = "# laboratorio-investigacion-temporal"


def log(msg):
    print(f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}", flush=True)


def leer_estado():
    if os.path.exists(ESTADO):
        return json.load(open(ESTADO, encoding="utf-8"))
    return {"avisos": [], "terminado": False}


def guardar_estado(e):
    with open(ESTADO + ".tmp", "w", encoding="utf-8") as f:
        json.dump(e, f, ensure_ascii=False, indent=1)
    os.replace(ESTADO + ".tmp", ESTADO)


def telegram(texto):
    from avisar import avisar
    for intento in range(5):           # tras un reinicio la red puede tardar
        if avisar(texto):
            return True
        time.sleep(30)
    log("no pude avisar por Telegram")
    return False


def aviso_hito(estado, pct, texto):
    if pct in estado["avisos"]:
        log(f"aviso {pct}% ya mandado antes, no lo repito")
        return
    if telegram(f"🧪 Laboratorio {pct}% — {texto}"):
        estado["avisos"].append(pct)
        guardar_estado(estado)


def sacar_cron():
    actual = subprocess.run(["crontab", "-l"], capture_output=True, text=True).stdout
    if MARCA_CRON not in actual:
        return
    nuevo = "".join(l + "\n" for l in actual.splitlines() if MARCA_CRON not in l)
    subprocess.run(["crontab", "-"], input=nuevo, text=True, check=True)
    log("quité el @reboot temporal del crontab")


def main():
    reboot = "--reboot" in sys.argv
    os.makedirs(SALIDA, exist_ok=True)
    lock = open(LOCK, "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        log("ya hay otra corrida en marcha; salgo")
        return 0

    estado = leer_estado()
    if estado.get("terminado"):
        log("la investigación ya está terminada; nada que hacer")
        sacar_cron()
        return 0

    log(f"=== inicio de corrida (pid {os.getpid()}{', tras reinicio' if reboot else ''}) ===")
    if reboot:
        telegram("🔁 Laboratorio — la Pi se reinició. Retomo la investigación de patrones desde donde quedó.")

    etapa = "inicio"
    try:
        etapa = "descarga"
        import descargar
        m = descargar.main(log=log)
        if m["errores"]:
            raise RuntimeError(f"{len(m['errores'])} activos con error de descarga: {', '.join(m['errores'])}")
        aviso_hito(estado, 25, f"datos listos: {len(m['cripto'])} cripto + {len(m['acciones'])} acciones/ETFs.")

        etapa = "test sin futuro"
        r = subprocess.run([PY, os.path.join(AQUI, "test_sin_futuro.py")], capture_output=True, text=True)
        for linea in r.stdout.strip().splitlines():
            log(f"test: {linea}")
        if r.returncode != 0:
            raise RuntimeError("el test sin-mirar-al-futuro falló")

        etapa = "patrones"
        import medir
        for grupo, tk, df in medir.cargar():
            medir._procesar_con_cache(grupo, tk, df, log)
        aviso_hito(estado, 50, "patrones calculados en todos los activos (test sin futuro OK).")

        etapa = "medición"
        ev, res = medir.main(log=log)
        aviso_hito(estado, 75, f"medición lista: {len(ev):,} eventos, {len(res)} pruebas.")

        etapa = "revisión"
        import revision
        revision.main(log=log)

        etapa = "libro"
        import libro
        libro.main(log=log)

        etapa = "informe"
        import informe
        out = informe.main(log=log)
        sig = out["filtro"]
        detalle = "; ".join(f"{r.grupo} {r.patron} {r.plazo}d exceso {r.exceso_periodo * 100:+.2f}%"
                            for _, r in sig.iterrows()) or "ninguno"
        estado["terminado"] = True
        estado["fin"] = datetime.now().isoformat(timespec="seconds")
        guardar_estado(estado)
        aviso_hito(estado, 100, f"investigación terminada. oficial: {len(out['prometedores'])} prometedores, "
                                f"{len(out['dudosos'])} dudosos. {len(sig)} de {len(res)} pruebas pasan q+mitades: {detalle}. Informe: {os.path.join(SALIDA, 'informe.md')}")
        sacar_cron()
        log("=== fin OK ===")
        return 0
    except Exception as e:
        log(f"ERROR en etapa '{etapa}': {type(e).__name__}: {e}")
        log(traceback.format_exc())
        telegram(f"⚠️ Laboratorio — error en la etapa '{etapa}' ({type(e).__name__}). "
                 "Lo hecho queda guardado; se retoma al volver a correr (o al reiniciar la Pi).")
        return 1


if __name__ == "__main__":
    sys.exit(main())
