"""Cosas compartidas del sistema diario: rutas, .env, Telegram, healthchecks, Claude y formato de números.

Las definiciones de patrones NO están acá: se importan de investigacion/patrones.py (única fuente).
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))     # ~/laboratorio
INVESTIGACION = os.path.join(BASE, "investigacion")
sys.path.insert(0, INVESTIGACION)

from patrones import CODIGOS, NOMBRES, detectar  # noqa: E402,F401  (única definición de P1..P18)

DATOS = os.path.join(BASE, "datos")
# registro/ = SOLO el registro real hacia adelante. Pruebas y simulaciones van a pruebas/ (nunca se mezclan).
REGISTRO_REAL = os.path.join(BASE, "registro")
REGISTRO = os.environ.get("LAB_REGISTRO") or REGISTRO_REAL      # LAB_REGISTRO: carpeta de una simulación
SIMULACION = os.path.realpath(REGISTRO) != os.path.realpath(REGISTRO_REAL)
PRUEBAS = os.path.join(BASE, "pruebas")                         # salidas de --prueba y simulaciones
ESTADO_DIR = os.path.join(BASE, "estado")                       # lock, estado del bot, update.log
INICIO_REAL = "2026-11-30"                                      # el registro real cuenta desde acá
INFORME_BASE = os.path.join(BASE, "informes", "2026-11-30_base")
LIBRO_JSON = os.path.join(BASE, "patrones", "libro.json")
ENV = os.path.join(BASE, ".env")
LOCK = os.path.join(ESTADO_DIR, ".corrida.lock")
AVISO_SIMULACION = "SIMULACIÓN con datos históricos (dentro de la muestra), no cuenta como resultado"
MIN_CASOS = 20          # por debajo de esto no se compara contra lo prometido

PLAZOS = [5, 10, 20, 60]
ANIO = {"cripto": 365, "acciones": 252}            # igual que investigacion/medir.py
GRUPOS = ("acciones", "cripto")

# Grupo de DATOS (carpeta datos/<grupo>/, fuente y calendario: acciones = Yahoo y ruedas de bolsa, cripto = Binance
# todos los días) vs grupo de ANÁLISIS (qué parte del libro usa, con qué activos se cuenta el "día de muchas
# señales" y si genera aviso). Casi siempre coinciden. IBIT es el ETF de bitcoin: sus datos son de bolsa (Yahoo,
# 252 ruedas por año para los patrones) pero se analiza como cripto. Fijado el 2026-11-30. Sacar IBIT del libro de
# acciones no cambia ningún estado oficial ni filtro (máximo 0,06 pp de exceso): ver informes/2026-11-30_sin_ibit/.
GRUPO_ANALISIS = {"IBIT": "cripto"}


def grupo_analisis(grupo_datos, tk):
    return GRUPO_ANALISIS.get(tk, grupo_datos)

# Qué genera mensaje (solo acciones). El resto se registra igual, en silencio.
COMPRA = ["P2", "P10", "P13"]          # candidatos de compra según el libro
NO_COMPRAR = ["P6", "P11", "P12"]      # "no comprar todavía"
AVISAN = COMPRA + NO_COMPRAR

# "Día de muchas señales": mismo patrón, mismo día, en al menos este número de activos del grupo.
# Fijado el 2026-11-30 mirando eventos.parquet: ~percentil 90 de "cuántos activos comparten patrón y día"
# (acciones: 10 de 56, ≈18% del universo; cripto: 4 de 7, más de la mitad). Es un aviso de contexto
# (crisis/euforia general), no una predicción. Ver README.
UMBRAL_MUCHAS = {"acciones": 10, "cripto": 4}


def cargar_env():
    vals = {}
    try:
        with open(ENV, encoding="utf-8") as f:
            for linea in f:
                linea = linea.strip()
                if linea and not linea.startswith("#") and "=" in linea:
                    k, v = linea.split("=", 1)
                    vals[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    for k, v in vals.items():
        os.environ.setdefault(k, v)
    return vals


cargar_env()


def log(msg):
    print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}", flush=True)


def guardar_json(ruta, obj):
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    with open(ruta + ".tmp", "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1, default=str)
    os.replace(ruta + ".tmp", ruta)


def leer_json(ruta, defecto=None):
    try:
        with open(ruta, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return defecto


# ---------------------------------------------------------------- números en castellano
def pct(x, dec=2, signo=True):
    """0.0123 -> '+1,23%'. None/NaN -> '—'."""
    if x is None or x != x:
        return "—"
    s = f"{x * 100:+.{dec}f}" if signo else f"{x * 100:.{dec}f}"
    return s.replace(".", ",") + "%"


def num(x, dec=2):
    if x is None or x != x:
        return "—"
    return f"{x:,.{dec}f}".replace(",", "X").replace(".", ",").replace("X", ".")


# ---------------------------------------------------------------- Telegram
def trozos(texto, largo=3900):
    """Parte un texto largo para Telegram en saltos de línea (no a mitad de palabra)."""
    out, actual = [], ""
    for linea in texto.split("\n"):
        while len(linea) > largo:                    # línea sola más larga que el límite: se corta igual
            if actual:
                out.append(actual)
                actual = ""
            out.append(linea[:largo])
            linea = linea[largo:]
        if len(actual) + len(linea) + 1 > largo:
            out.append(actual)
            actual = ""
        actual += linea + "\n"
    out.append(actual)
    return [x.rstrip("\n") for x in out if x.strip()] or [""]


def telegram(texto, reintentos=3):
    token, chat = os.environ.get("TELEGRAM_TOKEN", ""), os.environ.get("TELEGRAM_CHAT_ID", "")
    if not token or not chat:
        log("[telegram] faltan TELEGRAM_TOKEN o TELEGRAM_CHAT_ID en .env")
        return False
    for p in trozos(texto):
        ok = False
        for intento in range(reintentos):
            cuerpo = urllib.parse.urlencode({"chat_id": chat, "text": p, "disable_web_page_preview": "true"}).encode()
            try:
                with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", cuerpo, timeout=30) as r:
                    ok = json.loads(r.read()).get("ok", False)
            except Exception as e:                                   # noqa: BLE001  (no imprimir la URL: tiene el token)
                log(f"[telegram] error {type(e).__name__}; reintento")
            if ok:
                break
            time.sleep(10 * (intento + 1))
        if not ok:
            return False
    return True


# ---------------------------------------------------------------- healthchecks
def ping_salud(sufijo="", cuerpo=""):
    """sufijo '' = terminó bien, '/fail' = falló, '/start' = empezó. Sin HC_URL no hace nada."""
    url = os.environ.get("HC_URL", "").strip().rstrip("/")
    if not url:
        return False
    try:
        req = urllib.request.Request(url + sufijo, data=cuerpo.encode()[:10000], method="POST")
        urllib.request.urlopen(req, timeout=15).close()
        return True
    except Exception as e:                                           # noqa: BLE001
        log(f"[salud] ping falló ({type(e).__name__})")
        return False


# ---------------------------------------------------------------- Claude (mismo método que ~/trading/.../informe_semanal.py)
def _claude_bin():
    b = os.environ.get("CLAUDE_BIN", "").strip() or os.path.expanduser("~/.local/bin/claude")
    return b if os.path.isfile(b) else (shutil.which("claude") or "")


def claude_redactar(sistema, datos, timeout=300, modelo=None):
    """(texto | None, detalle). Claude sin herramientas, sin conectores, en carpeta vacía y sin variables
    del sistema: solo ve el JSON que le pasamos (nunca tokens ni .env).
    modelo: None = CLAUDE_MODELO del .env (sonnet por defecto; lo usan la redacción diaria y semanal)."""
    binario = _claude_bin()
    if not binario:
        return None, "no encontré el programa claude"
    modelo = (modelo or os.environ.get("CLAUDE_MODELO", "sonnet")).strip()
    entorno = {"HOME": os.path.expanduser("~"), "USER": os.environ.get("USER", ""),
               "LANG": os.environ.get("LANG", "C.UTF-8"),
               "PATH": os.path.dirname(binario) + ":/usr/local/bin:/usr/bin:/bin",
               "ENABLE_CLAUDEAI_MCP_SERVERS": "false"}
    cmd = [binario, "-p", "--output-format", "json", "--system-prompt", sistema,
           "--tools", "", "--strict-mcp-config", "--model", modelo]
    t0 = time.time()
    try:
        with tempfile.TemporaryDirectory(prefix="laboratorio-claude-") as vacia:
            r = subprocess.run(cmd, input=json.dumps(datos, ensure_ascii=False, indent=1), capture_output=True,
                               text=True, timeout=timeout, cwd=vacia, env=entorno)
    except subprocess.TimeoutExpired:
        return None, f"Claude tardó más de {timeout} s"
    except Exception as e:                                           # noqa: BLE001
        return None, f"no pude ejecutar claude ({e})"
    try:
        d = json.loads(r.stdout)
    except ValueError:
        return None, "Claude falló (" + (r.stderr.strip() or r.stdout.strip() or "sin salida").splitlines()[-1][:200] + ")"
    salida = str(d.get("result") or "").strip()
    if d.get("is_error") or r.returncode != 0 or not salida:
        return None, f"Claude falló ({salida[:200] or r.returncode})"
    return salida, f"Claude {modelo}, {time.time() - t0:.0f} s"


_NUMERO = re.compile(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:,\d+)?")


def numeros_inventados(texto, datos):
    """Números del texto que no aparecen en los datos (mismo control que el informe de trading)."""
    crudo = json.dumps(datos, ensure_ascii=False)
    ok = set()
    for n in _NUMERO.findall(crudo):
        ok.add(n)
        ok.add(n.split(",")[0])
    ok.update(str(i) for i in range(0, 32))
    ok.update(str(a) for a in range(2005, 2031))
    ok.update({"5", "10", "20", "60", "14", "30", "50", "70", "200"})   # plazos y parámetros de los patrones
    return sorted({n for n in _NUMERO.findall(texto) if n not in ok})
