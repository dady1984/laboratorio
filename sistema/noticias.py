"""Noticias del laboratorio: recolección (RSS), activos por reglas, clasificación con Claude Haiku y consultas.

Corre con el timer laboratorio-noticias (cada 2 horas, Persistent=true):
  1. Recolección: lee las fuentes de config/noticias_fuentes.toml y guarda en noticias/noticias.db SOLO título,
     bajada, fuente, link, hora de publicación y hora de captura (nunca el artículo). Sin duplicados (por link y
     por título normalizado). Si una fuente falla, se anota en la corrida y se sigue.
  2. Activos por REGLAS (config/noticias_activos.toml): tickers/nombres del universo + categorías MERCADO_USA,
     ARGENTINA, DOLAR_CCL, DOLAR_BLUE, FED_TASAS, CRIPTO_GENERAL. Lo que no toca ningún activo ni categoría se guarda sin clasificar.
  3. Mismo hecho: los titulares de distintas fuentes que cuentan lo mismo se agrupan; se clasifica uno solo.
  4. Claude Haiku (claude -p --model haiku), una llamada por corrida con todo lo nuevo (lotes de 80): tono (-1/0/+1
     para los activos detectados), tema e importancia (1-3), JSON validado. Si Claude falla o no responde, todo queda
     en cola para la próxima corrida. La IA local NO se usa (se descartó el 2026-11-30: ver pruebas/modelos/).
     Cada llamada queda en la tabla llamadas_ia (para el informe semanal).

Uso:
  noticias.py                     recolección + clasificación (lo que corre el timer)
  noticias.py --solo-recolectar   sin clasificar
  noticias.py --reclasificar      vuelve a la cola todo lo que tiene activo y lo clasifica de nuevo (copia previa)
  noticias.py --prueba-telegram   corrida real + mensaje marcado PRUEBA con el resumen y 10 ejemplos
  noticias.py --ver TICKER        imprime los últimos titulares clasificados de un activo
  noticias.py --redetectar        vuelve a aplicar las reglas de activos a todo lo guardado (sin Claude; copia previa)
  noticias.py --redetectar --simular   lo mismo sin escribir nada: muestra qué cambiaría (activos y categorías)
"""
import email.utils
import fcntl
import html
import json
import os
import random
import re
import sqlite3
import sys
import threading
import time
import tomllib
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
from comun import BASE, DATOS, ESTADO_DIR, claude_redactar, guardar_json, log, num, telegram  # noqa: E402

CARPETA = os.path.join(BASE, "noticias")
DB = os.path.join(CARPETA, "noticias.db")
AUDITORIAS = os.path.join(CARPETA, "auditorias")
RESPALDOS = os.path.join(CARPETA, "respaldos")   # copias con fecha, antes de cada cambio masivo
RESPALDOS_MAX = 10                               # quedan las últimas 10; las más viejas se borran
CFG_FUENTES = os.path.join(BASE, "config", "noticias_fuentes.toml")
CFG_ACTIVOS = os.path.join(BASE, "config", "noticias_activos.toml")
LOCK = os.path.join(ESTADO_DIR, ".noticias.lock")
UA = "Mozilla/5.0 (compatible; laboratorio-noticias/1.0)"
NY = ZoneInfo("America/New_York")
ARG = ZoneInfo("America/Buenos_Aires")

TEMAS = ["tasas", "inflacion", "resultados", "regulacion", "politica", "geopolitica", "commodities", "cripto",
         "empresa", "otro"]
CATEGORIAS = ["MERCADO_USA", "ARGENTINA", "DOLAR_CCL", "DOLAR_BLUE", "FED_TASAS", "CRIPTO_GENERAL"]
HORAS_SALUD = 6          # si la recolección no corrió en este tiempo, el mensaje diario lo dice
AUDITORIA_N = 60

# ================================================================== utilidades
def ahora_utc():
    return datetime.now(timezone.utc)


def fmt_utc(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S") if dt else None


def sin_acentos(s):
    s = unicodedata.normalize("NFKD", s)
    return "".join(c for c in s if not unicodedata.combining(c))


def normalizar(s):
    return sin_acentos((s or "").replace("’", "'").replace("‘", "'")).lower()


def titulo_norm(t):
    return re.sub(r"[^a-z0-9]+", " ", normalizar(t)).strip()[:200]


_SCRIPT_STYLE = re.compile(r"<(script|style)\b.*?(?:</\1\s*>|$)", re.I | re.S)   # con su contenido (aunque no cierre)


def limpiar(s):
    """Texto plano: saca los bloques <script> y <style> enteros (iProfesional mete el código de Google Analytics en la
    bajada), después las demás etiquetas y las entidades HTML."""
    s = html.unescape(re.sub(r"<[^>]+>", " ", _SCRIPT_STYLE.sub(" ", s or "")))
    return re.sub(r"\s+", " ", s).strip()


def cargar_fuentes():
    with open(CFG_FUENTES, "rb") as f:
        return tomllib.load(f)


def universo():
    """Tickers del laboratorio: {'acciones': [...], 'cripto': [...]}."""
    try:
        m = json.load(open(os.path.join(DATOS, "manifiesto.json"), encoding="utf-8"))
        return {g: sorted(m.get(g, {})) for g in ("acciones", "cripto")}
    except (OSError, ValueError):
        return {"acciones": [], "cripto": []}


# ================================================================== base de datos
ESQUEMA_SQL = """
CREATE TABLE IF NOT EXISTS noticias (
  id INTEGER PRIMARY KEY,
  titulo TEXT NOT NULL,
  bajada TEXT,
  fuente TEXT NOT NULL,          -- nombre de la fuente en config (Yahoo: "Yahoo Finance")
  medio TEXT,                    -- medio original cuando la fuente es un agregador (Google News, Yahoo)
  consulta TEXT,                 -- ticker o búsqueda que la trajo (Yahoo / Google News)
  link TEXT NOT NULL UNIQUE,
  titulo_norm TEXT NOT NULL UNIQUE,
  publicado_utc TEXT,            -- 'AAAA-MM-DD HH:MM:SS' UTC (NULL si la fuente no lo trae)
  capturado_utc TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS i_noticias_capt ON noticias(capturado_utc);
CREATE TABLE IF NOT EXISTS clasif (
  noticia_id INTEGER PRIMARY KEY REFERENCES noticias(id),
  activos TEXT NOT NULL DEFAULT '',      -- ',AAPL,BTC,'  (reglas)
  categorias TEXT NOT NULL DEFAULT '',   -- ',ARGENTINA,DOLAR_CCL,'  (reglas)
  estado TEXT NOT NULL,                  -- pendiente | ok | sin_clasificar | sin_activo
  tono INTEGER, tema TEXT, importancia INTEGER,
  modelo TEXT, segundos REAL, intentos INTEGER DEFAULT 0, error TEXT, clasificado_utc TEXT,
  grupo INTEGER                          -- id del titular que representa al mismo hecho (él mismo si es el representante)
);
CREATE INDEX IF NOT EXISTS i_clasif_estado ON clasif(estado);
CREATE TABLE IF NOT EXISTS corridas (
  id INTEGER PRIMARY KEY,
  inicio_utc TEXT, fin_utc TEXT,
  nuevas INTEGER, leidas INTEGER, por_fuente TEXT, fallas TEXT,
  con_activo INTEGER, clasificadas INTEGER, sin_clasificar INTEGER, pendientes INTEGER,
  seg_ia REAL, nota TEXT
);
CREATE TABLE IF NOT EXISTS llamadas_ia (
  id INTEGER PRIMARY KEY,
  utc TEXT, uso TEXT,                    -- uso: clasificacion | auditoria
  modelo TEXT, titulares INTEGER, validos INTEGER, segundos REAL, ok INTEGER, error TEXT
);
"""


def conectar(solo_lectura=False):
    if solo_lectura:
        if not os.path.exists(DB):
            return None
        con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=30)
    else:
        os.makedirs(CARPETA, exist_ok=True)
        con = sqlite3.connect(DB, timeout=60)
        con.execute("PRAGMA journal_mode=WAL")
        con.executescript(ESQUEMA_SQL)
        if "grupo" not in {r[1] for r in con.execute("PRAGMA table_info(clasif)")}:     # base creada antes del 2026-11-30 22 h
            con.execute("ALTER TABLE clasif ADD COLUMN grupo INTEGER")
        con.execute("CREATE INDEX IF NOT EXISTS i_clasif_grupo ON clasif(grupo)")
    con.row_factory = sqlite3.Row
    return con


def respaldo(motivo):
    """Copia con fecha de la base ANTES de un cambio masivo (redetectar, reclasificar). Usa la API de backup de SQLite
    (copia consistente aunque la base esté en uso) y verifica la copia. Si algo falla, levanta la excepción: sin copia
    no hay cambio masivo. Con la copia nueva ya verificada, deja solo las últimas RESPALDOS_MAX (borra las más viejas;
    solo archivos noticias_*.db de RESPALDOS). Devuelve la ruta de la copia."""
    os.makedirs(RESPALDOS, exist_ok=True)
    ruta = os.path.join(RESPALDOS, f"noticias_{datetime.now(ARG):%Y-%m-%d_%H%M%S}_{motivo}.db")
    if os.path.exists(ruta):
        raise FileExistsError(ruta)
    origen = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=60)
    copia = sqlite3.connect(ruta)
    try:
        origen.backup(copia)
        if copia.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise sqlite3.DatabaseError(f"la copia {ruta} no pasó quick_check")
        for t in ("noticias", "clasif"):
            a, b = (c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for c in (origen, copia))
            if a != b:
                raise sqlite3.DatabaseError(f"la copia de {t} tiene {b} filas y la base {a}")
    finally:
        origen.close()
        copia.close()
    log(f"[noticias] copia antes de {motivo}: {ruta}")
    copias = sorted(f for f in os.listdir(RESPALDOS) if re.fullmatch(r"noticias_\d{4}-\d\d-\d\d_\d{6}_[\w-]+\.db", f))
    for f in copias[:-RESPALDOS_MAX]:                      # el nombre empieza con la fecha: orden = antigüedad
        os.remove(os.path.join(RESPALDOS, f))
        log(f"[noticias] copia vieja borrada: {f}")
    return ruta


# ================================================================== reglas (activos y categorías)
_reglas = None


def _patron(frases, sensible):
    frases = [f for f in frases if f]
    if not frases:
        return None
    alt = "|".join(re.escape(f if sensible else normalizar(f)) for f in sorted(frases, key=len, reverse=True))
    return re.compile(r"(?<![\w$])(?:" + alt + r")(?![\w])")


def reglas():
    global _reglas
    if _reglas is None:
        with open(CFG_ACTIVOS, "rb") as f:
            cfg = tomllib.load(f)
        u = universo()
        tickers = set(u["acciones"]) | set(u["cripto"])
        act = {}
        for tk, x in cfg.get("activos", {}).items():
            act[tk] = {"nombre": x.get("nombre", tk), "p": _patron(x.get("palabras", []), False),
                       "e": _patron(x.get("exactas", []), True),
                       "r": re.compile("|".join(x["regex"])) if x.get("regex") else None,
                       "analista": bool(x.get("analista"))}
        for tk in tickers - set(act):
            act[tk] = {"nombre": tk, "p": None, "e": None, "r": None, "analista": False}
        cat = {c: {"nombre": x.get("nombre", c), "p": _patron(x.get("palabras", []), False),
                   "e": _patron(x.get("exactas", []), True),
                   "r": re.compile("|".join(x["regex"])) if x.get("regex") else None}
               for c, x in cfg.get("categorias", {}).items()}
        _reglas = {"activos": act, "categorias": cat, "tickers": tickers}
    return _reglas


_CASHTAG = re.compile(r"\$([A-Z]{1,5}(?:[.\-][A-Z])?)\b")
_BOLSA = re.compile(r"\((?:NYSE|NASDAQ|Nasdaq|NYSEARCA|NYSE American|BATS|BYMA)\s*:\s*([A-Z]{1,5}(?:[.\-][A-Z])?)\)")


# Bancos que además son analistas (analista = true en noticias_activos.toml): en "JPMorgan cuts its Hims target"
# el activo es Hims, no JPMorgan. Se mira lo que viene DESPUÉS del nombre (voz activa) y lo que viene ANTES (pasiva).
_VERBO_OBJETIVO = (r"(?:cut|cuts|raise[sd]?|lower(?:s|ed)?|lift(?:s|ed)?|boost(?:s|ed)?|trim(?:s|med)?|hike[sd]?|"
                   r"slash(?:es|ed)?|ups|upped|reduce[sd]?|increase[sd]?|bump(?:s|ed)?|sets?|"
                   r"recorta|recorto|eleva|elevo|sube|subio|baja|bajo|reduce|redujo|fija|fijo|mejora|mejoro)")
_VERBO_CALIFICA = (r"(?:upgrade[sd]?|downgrade[sd]?|reiterate[sd]?|initiate[sd]?|starts?\s+coverage|"
                   r"mantiene|mantuvo|rebaja|rebajo)")
_OBJETIVO = r"(?:price\s+target|target|price\s+objective|precio\s+objetivo|objetivo\s+de\s+precio)"
_CALIFICACION = (r"(?:rating|overweight|underweight|neutral|equal[\s-]weight|outperform|underperform|buy|sell|hold|"
                 r"top\s+pick|coverage|compra|venta|sobreponderar|infraponderar|mantener)")
_ANALISTA_DESPUES = re.compile(
    r"^(?:'s)?\s+(?:[\w&.'-]+\s+){0,4}?(?:" + _VERBO_OBJETIVO + r"\b[^.;:!?]{0,80}?\b" + _OBJETIVO + r"|"
    + r"(?:upgrade[sd]?|downgrade[sd]?)\b|" + _VERBO_CALIFICA + r"\b[^.;:!?]{0,80}?\b" + _CALIFICACION + r")\b", re.I)
_ANALISTA_ANTES = re.compile(
    r"\b(?:" + _OBJETIVO + r"|rating|upgraded|downgraded|initiated|coverage)\b[^.;:!?]{0,40}?\b(?:by|at|por)\s+$", re.I)


def _solo_como_analista(x, texto, norm):
    """True si TODAS las menciones del activo x son como analista (corta/sube el precio objetivo de otro, lo
    recomienda o le cambia la calificación). Si alguna mención no lo es, el titular sí habla de x."""
    menciones = ([(m, texto) for m in x["e"].finditer(texto)] if x["e"] else []) + \
                ([(m, norm) for m in x["p"].finditer(norm)] if x["p"] else [])
    if not menciones or (x["r"] and x["r"].search(texto)):
        return False
    return all(_ANALISTA_DESPUES.match(t[m.end():]) or _ANALISTA_ANTES.search(t[:m.start()]) for m, t in menciones)


def detectar(titulo, bajada="", categorias_fuente=()):
    """(activos, categorías) de un titular, por reglas fijas. Mira el título y el comienzo de la bajada."""
    r = reglas()
    crudo = f"{titulo} . {(bajada or '')[:200]}"
    activos = set()
    for m in _CASHTAG.findall(crudo) + _BOLSA.findall(crudo):
        tk = m.replace(".", "-")
        if tk in r["tickers"]:
            activos.add(tk)
    texto = _BOLSA.sub(" ", crudo)              # "(NASDAQ: AMD)" no es una noticia del Nasdaq
    norm = normalizar(texto)

    def coincide(x):
        return bool((x["p"] and x["p"].search(norm)) or (x["e"] and x["e"].search(texto)) or (x["r"] and x["r"].search(texto)))

    activos |= {tk for tk, x in r["activos"].items()
                if coincide(x) and not (x["analista"] and tk not in activos and _solo_como_analista(x, texto, norm))}
    cats = set(categorias_fuente) | {c for c, x in r["categorias"].items() if coincide(x)}
    if activos & set(universo()["cripto"]):
        cats.add("CRIPTO_GENERAL")
    return sorted(activos), sorted(cats)


def nombre_activo(tk):
    x = reglas()["activos"].get(tk) or reglas()["categorias"].get(tk)
    return x["nombre"] if x else tk


# ================================================================== recolección
def _fecha(it):
    for tag in ("pubDate", "{http://purl.org/dc/elements/1.1/}date", "{http://www.w3.org/2005/Atom}published",
                "{http://www.w3.org/2005/Atom}updated"):
        v = (it.findtext(tag) or "").strip()
        if not v:
            continue
        try:
            dt = email.utils.parsedate_to_datetime(v)
        except (TypeError, ValueError):
            try:
                dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
            except ValueError:
                continue
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return None


REINTENTOS = 2                 # reintentos por fuente si responde 429 (demasiados pedidos), 5xx o se corta
ESPERA_REINTENTO_S = 15        # 15 s, después 30 s (o lo que pida el sitio con Retry-After, hasta 60 s)
PAUSA_GOOGLE_S = 2             # Google News limita pedidos seguidos (429): sus consultas van de a una, con pausa
_google = threading.Lock()


def _bajar_url(url, timeout):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/rss+xml, application/xml, */*"})
    for intento in range(REINTENTOS + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read(6_000_000)
        except urllib.error.HTTPError as e:
            if intento == REINTENTOS or not (e.code == 429 or e.code >= 500):
                raise
            pedida = e.headers.get("Retry-After", "")
            espera = min(int(pedida), 60) if pedida.isdigit() else ESPERA_REINTENTO_S * (intento + 1)
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if intento == REINTENTOS:
                raise
            espera = ESPERA_REINTENTO_S * (intento + 1)
        time.sleep(espera)


def leer_feed(url, timeout=20):
    """Lista de titulares de un RSS/Atom: {titulo, bajada, link, publicado (datetime|None), medio}."""
    if "news.google.com" in url:
        with _google:                                  # de a una consulta por vez
            try:
                crudo = _bajar_url(url, timeout)
            finally:
                time.sleep(PAUSA_GOOGLE_S)
    else:
        crudo = _bajar_url(url, timeout)
    raiz = ET.fromstring(crudo)
    atom = "{http://www.w3.org/2005/Atom}"
    items = list(raiz.iter("item")) or list(raiz.iter(atom + "entry"))
    out = []
    for it in items:
        titulo = limpiar(it.findtext("title") or it.findtext(atom + "title") or "")
        link = (it.findtext("link") or "").strip()
        if not link:
            el = it.find(atom + "link")
            link = (el.get("href") if el is not None else "") or ""
        if not titulo or not link:
            continue
        medio = limpiar(it.findtext("source") or "")
        if medio and titulo.endswith(" - " + medio):          # Google News agrega " - Medio" al título
            titulo = titulo[: -len(medio) - 3].strip()
        bajada = limpiar(it.findtext("description") or it.findtext(atom + "summary") or "")
        if "news.google.com" in url:
            bajada = ""                                       # en Google News la "bajada" es solo el link
        elif bajada.startswith(titulo):
            bajada = bajada[len(titulo):].strip(" .-–:")
        out.append({"titulo": titulo, "bajada": bajada, "link": link, "publicado": _fecha(it), "medio": medio})
    return out


def lista_fuentes(cfg):
    """[(clave_estadistica, nombre, url, categorías, consulta)]"""
    out = []
    for f in cfg.get("fuente", []):
        if f.get("activa", True):
            out.append((f["nombre"], f["nombre"], f["url"], tuple(f.get("categorias", [])), None))
    y = cfg.get("yahoo", {})
    if y.get("activa", False):
        for tk in universo()["acciones"]:
            out.append(("Yahoo Finance", "Yahoo Finance", y["url"].replace("{ticker}", urllib.parse.quote(tk)), (), tk))
    for g in cfg.get("google", []):
        if not g.get("activa", True):
            continue
        reg = {"es": "hl=es-419&gl=AR&ceid=AR:es-419", "en": "hl=en-US&gl=US&ceid=US:en"}[g.get("idioma", "es")]
        url = "https://news.google.com/rss/search?q=" + urllib.parse.quote(g["consulta"]) + "&" + reg
        out.append((g["nombre"], g["nombre"], url, tuple(g.get("categorias", [])), g["consulta"]))
    return out


def recolectar(con):
    cfg = cargar_fuentes()
    gen = cfg.get("general", {})
    limite = ahora_utc() - timedelta(days=float(gen.get("dias_atras", 2)))
    max_baj = int(gen.get("max_bajada", 400))
    fuentes = lista_fuentes(cfg)

    def bajar(f):
        clave, nombre, url, cats, consulta = f
        try:
            return f, leer_feed(url, gen.get("timeout_s", 20)), None
        except Exception as e:                                       # noqa: BLE001
            codigo = f" {e.code}" if isinstance(e, urllib.error.HTTPError) else ""
            return f, [], f"{type(e).__name__}{codigo}: {str(e)[:100]}"

    with ThreadPoolExecutor(6) as ex:
        resultados = list(ex.map(bajar, fuentes))

    capt = fmt_utc(ahora_utc())
    por_fuente, fallas, leidas, nuevas = Counter(), {}, 0, 0
    yahoo_mal = []
    for (clave, nombre, url, cats, consulta), items, err in resultados:
        if err:
            if clave == "Yahoo Finance":
                yahoo_mal.append(f"{consulta} ({err.split(':')[0]})")
            else:
                fallas[clave] = err
            continue
        por_fuente.setdefault(clave, 0)
        for it in items:
            if it["publicado"] and it["publicado"] < limite:
                continue
            leidas += 1
            tn = titulo_norm(it["titulo"])
            if not tn:
                continue
            bajada = it["bajada"][:max_baj]
            cur = con.execute(
                "INSERT OR IGNORE INTO noticias(titulo,bajada,fuente,medio,consulta,link,titulo_norm,publicado_utc,capturado_utc)"
                " VALUES(?,?,?,?,?,?,?,?,?)",
                (it["titulo"], bajada, nombre, it["medio"] or None, consulta, it["link"], tn, fmt_utc(it["publicado"]), capt))
            if cur.rowcount:
                nid = cur.lastrowid
                activos, categorias = detectar(it["titulo"], bajada, cats)
                estado = "pendiente" if (activos or categorias) else "sin_activo"
                con.execute("INSERT INTO clasif(noticia_id,activos,categorias,estado) VALUES(?,?,?,?)",
                            (nid, _lista(activos), _lista(categorias), estado))
                por_fuente[clave] += 1
                nuevas += 1
    if yahoo_mal:
        n_y = sum(1 for f in fuentes if f[0] == "Yahoo Finance")
        if len(yahoo_mal) == n_y:
            fallas["Yahoo Finance"] = f"fallaron los {n_y} tickers ({yahoo_mal[0]})"
        else:
            fallas["Yahoo Finance (algunos tickers)"] = ", ".join(yahoo_mal[:12]) + (" …" if len(yahoo_mal) > 12 else "")
    con.commit()
    for k, v in fallas.items():
        log(f"[noticias] fuente con falla: {k}: {v}")
    return {"nuevas": nuevas, "leidas": leidas, "por_fuente": dict(por_fuente), "fallas": fallas,
            "fuentes": len({f[0] for f in fuentes}), "pedidos": len(fuentes), "capturado": capt}


def _lista(xs):
    return ("," + ",".join(xs) + ",") if xs else ""


def _de_lista(s):
    return [x for x in (s or "").split(",") if x]


# ================================================================== clasificación con Claude Haiku, en lotes
# Solo se clasifican los titulares que las reglas asignaron a algún activo o categoría. Los que cuentan el mismo
# hecho (de distintas fuentes) se agrupan y se clasifica uno solo: el resto copia su clasificación.
# Si Claude falla o no responde, los titulares quedan en cola para la próxima corrida. Nunca se usa la IA local.
MAX_INTENTOS = 3            # veces que un titular puede volver mal en una respuesta que SÍ llegó; después: sin_clasificar
SIM_FUERTE, SIM_MEDIA = 0.6, 0.5   # similitud (Jaccard de palabras) para "mismo hecho"; media solo con mismos activos
VENTANA_HECHO_H = 48
_STOP = set("el la los las de del y en a por con para que se un una su sus al lo es como mas the of to and in on for "
            "with at by from is are as its it be this that after over vs hoy".split())

# Instrucciones de tono y tema: las MISMAS para Haiku (clasifica) y para Sonnet (audita). Cambiar acá cambia las dos.
# (2026-12-06: se probaron reglas de desempate con ejemplos y bajaron la coincidencia de 87 % a 75 % en 60 titulares
#  nuevos; quedaron afuera. Ver pruebas/tono_2026-12-06/.)
TONO_TEMA = """- tono: efecto probable del hecho sobre el precio de ESOS activos. 1 bueno (sube, gana, supera lo esperado, aprueban, baja de tasas, baja el riesgo país, acuerdo favorable); -1 malo (cae, pierde, no alcanza lo esperado, demanda, multa, suba de tasas, más inflación, salida de capitales, sube el riesgo país); 0 neutro, mixto, pregunta, opinión, cotización del día sin dirección clara o no se sabe.
- tema (uno): tasas (Fed, BCRA, bancos centrales, bonos, rendimientos, riesgo país), inflacion, resultados (balances, ganancias, ventas del trimestre), regulacion (leyes, multas, juicios, SEC, CNV), politica (gobierno, elecciones, impuestos, gasto), geopolitica (guerras, aranceles, sanciones, China), commodities (petróleo, oro, granos, energía), cripto, empresa (productos, fusiones, directivos, inversiones), otro."""

SISTEMA_CLASIFICAR = """Clasificás titulares de noticias financieras (en castellano o inglés) para un laboratorio de estadística.
Recibís un JSON con una lista de titulares. Cada uno trae "n", "activos" (a qué activos o categorías se refiere, ya decidido por reglas: NO lo cambies), "titular" y a veces "bajada".
Para cada titular decidí:
""" + TONO_TEMA + """
- importancia: 1 menor, nota de color, opinión o consejo de inversión; 2 noticia concreta y relevante; 3 hecho grande que puede mover fuerte el precio (resultados sorpresivos, decisión de tasas, default, crisis, fusión grande).
""" + (_FORMATO_CLASIFICAR := """Respondé SOLO un arreglo JSON, sin texto antes ni después, con un objeto por titular y todos los "n":
[{"n": 1, "tono": 0, "tema": "empresa", "importancia": 2}, ...]""")

# Solo para el auditor (Sonnet): las mismas instrucciones que Haiku más un recordatorio de la regla del 0, que Sonnet
# tendía a no aplicar (auditoría del 13/12: de 17 desacuerdos, en unos 7 Haiku tenía razón por esto y Sonnet en 3).
# No agrega reglas nuevas: repite la de "0 neutro, mixto, pregunta, opinión" con ejemplos de esa auditoría.
RECORDATORIO_TONO_AUDITOR = """Recordatorio sobre el tono, aplicá la regla tal cual: va 0 si el titular es una opinión o predicción, una pregunta, una previa de algo que todavía no pasó (agenda de una reunión) o trae señales mixtas (algo bueno y algo malo para esos activos). Ejemplos de 0:
- "Cierre semanal con señales mixtas: el Riesgo País subió a 940 puntos, repuntaron las acciones líderes y el dólar extendió su avance" (mixto)
- "Prediction: This Will Be Nvidia's Stock Price by Year-End 2027 (Hint: It Implies a Big Move)" (predicción, opinión)
- "December FOMC Meeting 2026: Date, Time, Rate Hike & Impact" (previa)
"""
SISTEMA_CLASIFICAR_AUDITOR = SISTEMA_CLASIFICAR[:-len(_FORMATO_CLASIFICAR)] + RECORDATORIO_TONO_AUDITOR + _FORMATO_CLASIFICAR


def cfg_clasificacion():
    g = cargar_fuentes().get("general", {})
    return {"activa": bool(g.get("clasificar", True)), "modelo": str(g.get("modelo_clasificacion", "haiku")),
            "lote": int(g.get("lote", 80)), "timeout_s": int(g.get("timeout_claude_s", 420))}


def validar(d):
    """dict -> (tono, tema, importancia) o None si no cumple el esquema."""
    if not isinstance(d, dict):
        return None
    try:
        tono = int(d.get("tono"))
        imp = int(d.get("importancia"))
    except (TypeError, ValueError):
        return None
    tema = normalizar(str(d.get("tema", ""))).strip()
    if tono not in (-1, 0, 1) or imp not in (1, 2, 3) or tema not in TEMAS:
        return None
    return tono, tema, imp


def quienes(activos, categorias):
    return ", ".join([f"{nombre_activo(t)} ({t})" for t in activos] + [f"{nombre_activo(c)} ({c})" for c in categorias])


def _parsear_json_lista(txt):
    m = re.search(r"\[.*\]", txt or "", re.S)
    if not m:
        return None
    try:
        d = json.loads(m.group(0))
    except ValueError:
        return None
    return d if isinstance(d, list) else None


def registrar_llamada(con, uso, modelo, titulares, validos, seg, error=None):
    con.execute("INSERT INTO llamadas_ia(utc,uso,modelo,titulares,validos,segundos,ok,error) VALUES(?,?,?,?,?,?,?,?)",
                (fmt_utc(ahora_utc()), uso, modelo, titulares, validos, round(seg, 1), int(error is None), error))
    con.commit()


def clasificar_lote(items, modelo="haiku", timeout=420, sistema=None):
    """items: [{'titulo','bajada','activos':[...],'categorias':[...]}]. Una llamada a Claude.
    Devuelve (resultados {índice: (tono, tema, imp)}, segundos, error | None). error = la llamada entera falló."""
    datos = {"titulares": [{"n": i + 1, "activos": quienes(x["activos"], x["categorias"]), "titular": x["titulo"],
                            **({"bajada": x["bajada"][:200]} if x.get("bajada") else {})} for i, x in enumerate(items)]}
    t0 = time.time()
    txt, det = claude_redactar(sistema or SISTEMA_CLASIFICAR, datos, timeout=timeout, modelo=modelo)
    seg = time.time() - t0
    if txt is None:
        return {}, seg, det
    lista = _parsear_json_lista(txt)
    if lista is None:
        return {}, seg, f"la respuesta no es un arreglo JSON ({det})"
    out = {}
    for x in lista:
        if not isinstance(x, dict):
            continue
        try:
            n = int(x.get("n"))
        except (TypeError, ValueError):
            continue
        v = validar(x)
        if v and 1 <= n <= len(items):
            out[n - 1] = v
    return out, seg, None


# ------------------------------------------------------------------ mismo hecho
def _tokens(t):
    return {w for w in re.findall(r"[a-z0-9]+", normalizar(t)) if (len(w) >= 3 or w.isdigit()) and w not in _STOP}


def mismo_hecho(a, b):
    """a, b: dicts con 'tok' (palabras) y 'act' (activos+categorías). True si cuentan el mismo hecho."""
    if not a["tok"] or not b["tok"]:
        return False
    if not set(_de_lista(a["act"])) & set(_de_lista(b["act"])):     # tienen que compartir al menos un activo/categoría
        return False                                                 # ("6 Big Funds Bought PepsiCo…" ≠ "…McDonald's…")
    j = len(a["tok"] & b["tok"]) / len(a["tok"] | b["tok"])
    return j >= SIM_FUERTE or (j >= SIM_MEDIA and a["act"] == b["act"])


def _hora(f):
    return f["publicado_utc"] or f["capturado_utc"]


def agrupar(con):
    """Asigna `grupo` a los pendientes sin grupo: el id del titular que representa al hecho. Si el representante ya
    está clasificado, el pendiente copia su clasificación en el acto. Devuelve cuántos se agruparon."""
    pend = con.execute("SELECT n.id, n.titulo, n.publicado_utc, n.capturado_utc, c.activos, c.categorias FROM noticias n "
                       "JOIN clasif c ON c.noticia_id=n.id WHERE c.estado='pendiente' AND c.grupo IS NULL "
                       "ORDER BY COALESCE(n.publicado_utc, n.capturado_utc)").fetchall()
    if not pend:
        return 0
    desde = fmt_utc(datetime.strptime(_hora(pend[0]), "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
                    - timedelta(hours=VENTANA_HECHO_H))
    reps = [dict(r) for r in con.execute(
        "SELECT n.id, n.titulo, n.publicado_utc, n.capturado_utc, c.activos, c.categorias, c.estado, c.tono, c.tema, "
        "c.importancia FROM noticias n JOIN clasif c ON c.noticia_id=n.id WHERE c.grupo=n.id "
        "AND c.estado IN ('ok','pendiente') AND COALESCE(n.publicado_utc, n.capturado_utc) >= ?", (desde,))]
    for r in reps:
        r["tok"], r["act"] = _tokens(r["titulo"]), r["activos"] + r["categorias"]
    agrupados = 0
    for p in pend:
        x = {"tok": _tokens(p["titulo"]), "act": p["activos"] + p["categorias"]}
        lim = fmt_utc(datetime.strptime(_hora(p), "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
                      - timedelta(hours=VENTANA_HECHO_H))
        rep = next((r for r in reps if _hora(r) >= lim and mismo_hecho(r, x)), None)
        if rep is None:
            con.execute("UPDATE clasif SET grupo=? WHERE noticia_id=?", (p["id"], p["id"]))
            reps.append({**dict(p), **x, "estado": "pendiente"})
            continue
        agrupados += 1
        if rep["estado"] == "ok":
            con.execute("UPDATE clasif SET grupo=?, estado='ok', tono=?, tema=?, importancia=?, modelo=?, "
                        "clasificado_utc=? WHERE noticia_id=?",
                        (rep["id"], rep["tono"], rep["tema"], rep["importancia"], f"copia de #{rep['id']}",
                         fmt_utc(ahora_utc()), p["id"]))
        else:
            con.execute("UPDATE clasif SET grupo=? WHERE noticia_id=?", (rep["id"], p["id"]))
    con.commit()
    return agrupados


def propagar(con):
    """Los titulares agrupados copian la clasificación (o el 'sin_clasificar') de su representante."""
    con.execute("""UPDATE clasif SET estado='ok', tono=r.tono, tema=r.tema, importancia=r.importancia,
                   modelo='copia de #' || r.noticia_id, clasificado_utc=r.clasificado_utc
                   FROM clasif r WHERE clasif.grupo=r.noticia_id AND clasif.noticia_id!=r.noticia_id
                   AND clasif.estado='pendiente' AND r.estado='ok'""")
    con.execute("""UPDATE clasif SET estado='sin_clasificar', error='su representante quedó sin clasificar'
                   FROM clasif r WHERE clasif.grupo=r.noticia_id AND clasif.noticia_id!=r.noticia_id
                   AND clasif.estado='pendiente' AND r.estado='sin_clasificar'""")
    con.commit()


def clasificar_pendientes(con, modelo="haiku", lote=80, timeout=420, ignorar_atraso=False):
    st = {"llamadas": 0, "fallidas": 0, "ok": 0, "sin_clasificar": 0, "copias": 0, "seg": 0.0, "enviados": 0, "nota": ""}
    if not ignorar_atraso:       # lo que pasó más de 3 días en cola ya no sirve para el registro
        viejo = fmt_utc(ahora_utc() - timedelta(days=3))
        con.execute("UPDATE clasif SET estado='sin_clasificar', error='atrasada (más de 3 días en cola)' "
                    "WHERE estado='pendiente' AND noticia_id IN (SELECT id FROM noticias WHERE capturado_utc < ?)", (viejo,))
        con.commit()
    st["copias"] = agrupar(con)
    reps = [dict(r) for r in con.execute(
        "SELECT n.id, n.titulo, n.bajada, c.activos, c.categorias, c.intentos FROM noticias n "
        "JOIN clasif c ON c.noticia_id=n.id WHERE c.estado='pendiente' AND c.grupo=n.id "
        "ORDER BY COALESCE(n.publicado_utc, n.capturado_utc) DESC")]
    for i in range(0, len(reps), lote):
        parte = reps[i:i + lote]
        items = [{"titulo": r["titulo"], "bajada": r["bajada"], "activos": _de_lista(r["activos"]),
                  "categorias": _de_lista(r["categorias"])} for r in parte]
        res, seg, err = clasificar_lote(items, modelo, timeout)
        st["llamadas"] += 1
        st["seg"] += seg
        st["enviados"] += len(parte)
        registrar_llamada(con, "clasificacion", modelo, len(parte), len(res), seg, err)
        if err:                  # la llamada entera falló: todo queda en cola para la próxima corrida
            st["fallidas"] += 1
            st["nota"] = f"Claude {modelo} falló ({err[:120]}); {len(reps) - i} titulares quedan en cola"
            log(f"[noticias] {st['nota']}")
            break
        ahora = fmt_utc(ahora_utc())
        for k, r in enumerate(parte):
            v = res.get(k)
            if v:
                con.execute("UPDATE clasif SET estado='ok', tono=?, tema=?, importancia=?, modelo=?, segundos=?, "
                            "intentos=intentos+1, error=NULL, clasificado_utc=? WHERE noticia_id=?",
                            (v[0], v[1], v[2], modelo, round(seg / len(parte), 2), ahora, r["id"]))
                st["ok"] += 1
            elif r["intentos"] + 1 >= MAX_INTENTOS:
                con.execute("UPDATE clasif SET estado='sin_clasificar', intentos=intentos+1, modelo=?, "
                            "error='respuesta inválida en 3 intentos', clasificado_utc=? WHERE noticia_id=?",
                            (modelo, ahora, r["id"]))
                st["sin_clasificar"] += 1
            else:                # vino mal en esta respuesta: queda en cola para la próxima
                con.execute("UPDATE clasif SET intentos=intentos+1, error='respuesta inválida' WHERE noticia_id=?",
                            (r["id"],))
        con.commit()
    propagar(con)
    st["pendientes"] = con.execute("SELECT COUNT(*) FROM clasif WHERE estado='pendiente'").fetchone()[0]
    return st


def reclasificar_todo(con):
    """Vuelve a la cola todo lo que tiene activo (y le borra la clasificación y el grupo). Antes hace una copia con fecha."""
    respaldo("reclasificar")
    n = con.execute("UPDATE clasif SET estado='pendiente', tono=NULL, tema=NULL, importancia=NULL, modelo=NULL, "
                    "segundos=NULL, intentos=0, error=NULL, clasificado_utc=NULL, grupo=NULL "
                    "WHERE estado!='sin_activo'").rowcount
    con.commit()
    return n


# ================================================================== corrida
def correr(clasificar=True, reclasificar=False):
    os.makedirs(ESTADO_DIR, exist_ok=True)
    lock = open(LOCK, "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        log("[noticias] ya hay una corrida de noticias en marcha; salgo")
        return None
    inicio = ahora_utc()
    con = conectar()
    rec = recolectar(con)
    log(f"[noticias] {rec['nuevas']} nuevas de {rec['leidas']} leídas; fallas: {len(rec['fallas'])}")
    cc = cfg_clasificacion()
    st = {"llamadas": 0, "fallidas": 0, "ok": 0, "sin_clasificar": 0, "copias": 0, "seg": 0.0, "enviados": 0,
          "nota": "sin clasificar (--solo-recolectar)",
          "pendientes": con.execute("SELECT COUNT(*) FROM clasif WHERE estado='pendiente'").fetchone()[0]}
    if clasificar and not cc["activa"]:
        clasificar = False
        st["nota"] = "clasificación apagada en config (clasificar = false): los titulares quedan en cola"
    if clasificar:
        if reclasificar:
            log(f"[noticias] reclasificar: {reclasificar_todo(con)} titulares vuelven a la cola")
        st = clasificar_pendientes(con, cc["modelo"], cc["lote"], cc["timeout_s"], ignorar_atraso=reclasificar)
    con_activo = con.execute(
        "SELECT COUNT(*) FROM clasif c JOIN noticias n ON n.id=c.noticia_id WHERE n.capturado_utc=? AND c.estado!='sin_activo'",
        (rec["capturado"],)).fetchone()[0]
    con.execute("INSERT INTO corridas(inicio_utc,fin_utc,nuevas,leidas,por_fuente,fallas,con_activo,clasificadas,"
                "sin_clasificar,pendientes,seg_ia,nota) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (fmt_utc(inicio), fmt_utc(ahora_utc()), rec["nuevas"], rec["leidas"],
                 json.dumps(rec["por_fuente"], ensure_ascii=False), json.dumps(rec["fallas"], ensure_ascii=False),
                 con_activo, st["ok"], st["sin_clasificar"], st["pendientes"], round(st["seg"], 1), st["nota"]))
    con.commit()
    if st["llamadas"]:
        log(f"[noticias] Claude {cc['modelo']}: {st['llamadas']} llamadas ({st['fallidas']} fallidas), {st['ok']} clasificados, "
            f"{st['copias']} copiados de un mismo hecho, {st['sin_clasificar']} sin clasificar, {st['seg']:.0f} s; "
            f"en cola {st['pendientes']}")
    if st["nota"]:
        log(f"[noticias] {st['nota']}")
    return {"inicio": inicio, "rec": rec, "ia": st, "con_activo": con_activo, "con": con, "modelo": cc["modelo"]}


# ================================================================== consultas (registro, mensaje diario, bot, semanal)
def cierre_senal(grupo, fecha):
    """Momento (UTC) en que se conoce la señal del día `fecha`: cierre de NY (16:00) para acciones,
    fin del día UTC para cripto (vela diaria cerrada)."""
    d = fecha.date() if hasattr(fecha, "date") else fecha
    if grupo == "cripto":
        return datetime(d.year, d.month, d.day, tzinfo=timezone.utc) + timedelta(days=1)
    return datetime(d.year, d.month, d.day, 16, 0, tzinfo=NY).astimezone(timezone.utc)


def _temas_txt(c, n=3):
    return ", ".join(f"{t} {k}" for t, k in c.most_common(n))


def resumen_activo(con, tk, hasta, horas):
    """Noticias (hechos distintos) de un activo CAPTURADAS antes de `hasta` (UTC) y publicadas en las `horas` previas."""
    h = fmt_utc(hasta)
    desde = fmt_utc(hasta - timedelta(hours=horas))
    filas = con.execute(
        "SELECT COALESCE(c.grupo, n.id) hecho, c.estado, c.tono, c.tema FROM noticias n JOIN clasif c ON c.noticia_id=n.id "
        "WHERE c.activos LIKE ? AND n.capturado_utc < ? AND COALESCE(n.publicado_utc, n.capturado_utc) >= ? "
        "AND COALESCE(n.publicado_utc, n.capturado_utc) < ?", (f"%,{tk},%", h, desde, h)).fetchall()
    unicos = {}
    for f in filas:                       # el mismo hecho contado por varias fuentes vale una vez
        if f["hecho"] not in unicos or f["estado"] == "ok":
            unicos[f["hecho"]] = f
    filas = list(unicos.values())
    ok = [f for f in filas if f["estado"] == "ok"]
    return {"n": len(filas), "clasificadas": len(ok),
            "tono": round(sum(f["tono"] for f in ok) / len(ok), 2) if ok else None,
            "temas": _temas_txt(Counter(f["tema"] for f in ok))}


def recoleccion_desde(con):
    """Inicio (UTC, texto) de la primera corrida de recolección, o None."""
    return con.execute("SELECT MIN(inicio_utc) FROM corridas").fetchone()[0]


def resumen_evento(con, grupo_datos, tk, fecha_senal):
    """Columnas para el registro: noticias del activo antes de la señal, últimas 24 h y 7 días.
    grupo_datos decide la hora de la señal (acciones e IBIT: cierre de NY; cripto: fin del día UTC).
    noticias_cobertura: 'completa' | 'parcial' (la recolección empezó dentro de los 7 días) | 'sin_datos'
    (empezó después de la señal: no se puede saber si hubo noticias)."""
    hasta = cierre_senal(grupo_datos, fecha_senal)
    a, b = resumen_activo(con, tk, hasta, 24), resumen_activo(con, tk, hasta, 24 * 7)
    ini = recoleccion_desde(con)
    if not ini or ini >= fmt_utc(hasta):
        cob = "sin_datos"
    elif ini > fmt_utc(hasta - timedelta(days=7)):
        cob = "parcial"
    else:
        cob = "completa"
    return {"noticias_24h_n": a["n"], "noticias_24h_clasif": a["clasificadas"], "noticias_24h_tono": a["tono"],
            "noticias_24h_temas": a["temas"],
            "noticias_7d_n": b["n"], "noticias_7d_clasif": b["clasificadas"], "noticias_7d_tono": b["tono"],
            "noticias_7d_temas": b["temas"], "noticias_cobertura": cob}


def _tono_txt(x):
    if x is None or x != x:
        return "sin clasificar"
    return f"tono {num(x, 1) if x < 0 else '+' + num(x, 1)}"


def linea_mensaje(eventos, clasificacion_activa=True):
    """eventos: [{activo, noticias_24h_n, noticias_7d_n, noticias_7d_clasif, noticias_cobertura, ...}] de los activos
    que dieron señal. Texto de una línea o ''. Nunca dice "sin noticias" si no se puede saber:
    - clasificación apagada en config -> no hay línea
    - la recolección empezó después de la señal -> "sin datos (la recolección empezó después)"
    - hubo titulares pero ninguno clasificado -> "N titulares, sin clasificar todavía"
    - no hubo titulares (con recolección andando) -> "ningún titular" (+ "en lo que se recolectó" si la cobertura es parcial)"""
    if not clasificacion_activa:
        return ""
    vistos, partes, juntos = set(), [], {}
    for e in eventos:
        if e["activo"] in vistos or e.get("noticias_7d_n") is None:
            continue
        vistos.add(e["activo"])
        tk, n24, n7 = e["activo"], e.get("noticias_24h_n") or 0, e.get("noticias_7d_n") or 0
        cl7 = e.get("noticias_7d_clasif")
        cob = e.get("noticias_cobertura") or "completa"
        parcial = " (recolección desde hace menos de 7 días)" if cob == "parcial" else ""
        if cob == "sin_datos":
            juntos.setdefault("sin datos: la recolección de noticias empezó después de la señal", []).append(tk)
        elif not n7:
            juntos.setdefault(f"ningún titular{parcial}", []).append(tk)
        elif not cl7:
            partes.append(f"{tk} {n24} en 24 h / {n7} en 7 d, sin clasificar todavía{parcial}")
        else:
            p = f"{tk} {n24} en 24 h / {n7} en 7 d ({_tono_txt(e['noticias_7d_tono'])}"
            p += f"; {e['noticias_7d_temas']}" if e.get("noticias_7d_temas") else ""
            p += f"; {cl7} de {n7} clasificadas" if cl7 < n7 else ""
            partes.append(p + ")" + parcial)
    partes += [f"{', '.join(tks)}: {que}" for que, tks in juntos.items()]
    return ("📰 Noticias antes de la señal: " + " · ".join(partes)) if partes else ""


def salud():
    """(ok, texto). Avisa si la recolección no corrió (bien) en las últimas HORAS_SALUD horas."""
    con = conectar(solo_lectura=True)
    if con is None:
        return False, "⚠️ Noticias: la recolección nunca corrió (no existe noticias/noticias.db). ¿Está instalado el timer laboratorio-noticias?"
    try:
        f = con.execute("SELECT MAX(fin_utc) FROM corridas").fetchone()[0]
    except sqlite3.Error:
        f = None
    finally:
        con.close()
    if not f:
        return False, "⚠️ Noticias: no hay ninguna corrida de recolección registrada."
    ult = datetime.strptime(f, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    horas = (ahora_utc() - ult).total_seconds() / 3600
    if horas > HORAS_SALUD:
        return False, (f"⚠️ Noticias: la recolección no corre hace {num(horas, 0)} h (última: "
                       f"{ult.astimezone(ARG):%d/%m %H:%M}). Revisá: systemctl list-timers laboratorio-noticias.timer")
    return True, ""


def ultimos(clave, n=10):
    """Últimos titulares clasificados de un ticker o categoría."""
    con = conectar(solo_lectura=True)
    if con is None:
        return None
    col = "categorias" if clave in CATEGORIAS else "activos"
    try:
        return [dict(r) for r in con.execute(
            f"SELECT n.titulo, n.fuente, n.medio, n.link, n.publicado_utc, n.capturado_utc, c.estado, c.tono, c.tema, "
            f"c.importancia FROM noticias n JOIN clasif c ON c.noticia_id=n.id WHERE c.{col} LIKE ? "
            f"ORDER BY COALESCE(n.publicado_utc, n.capturado_utc) DESC LIMIT ?", (f"%,{clave},%", n))]
    finally:
        con.close()


def resolver_clave(txt):
    """'aapl' -> 'AAPL', 'brk.b' -> 'BRK-B', 'cripto' -> 'CRIPTO_GENERAL', 'galicia' -> 'GGAL'. None si no existe."""
    t = (txt or "").strip()
    up = t.upper().replace(".", "-")
    r = reglas()
    if up in r["activos"]:
        return up
    for c in CATEGORIAS:
        if up == c or up.replace(" ", "_") == c or (len(up) >= 4 and c.startswith(up)) or up == c.split("_")[-1]:
            return c
    n = normalizar(t)
    for tk, x in r["activos"].items():
        if normalizar(x["nombre"]) == n or (x["p"] and x["p"].fullmatch(n)):
            return tk
    return None


# ------------------------------------------------------------------ semanal: resumen + auditoría con Claude
# La auditoría tiene dos partes, las dos con Sonnet y SIN ver lo que dijo Haiku:
#  1. activos: Sonnet decide a ciegas de qué activos habla cada titular (audita las reglas; no ve lo que dijeron).
#  2. tono y tema: Sonnet recibe lo mismo que Haiku (las instrucciones de SISTEMA_CLASIFICAR y los mismos activos de las
#     reglas) más un recordatorio de cuándo va 0 (SISTEMA_CLASIFICAR_AUDITOR), así lo que se mide son errores y no
#     diferencias de instrucciones ni de lectura de opiniones, preguntas y previas.
# Cada auditoría guarda su "metodo": la alerta de tono solo compara semanas con el mismo método.
METODOS_AUDITORIA = {
    "viejo": "hasta el 06/12/2026: 30 titulares, Sonnet con instrucciones propias",
    "mismas-instrucciones": "13/12/2026: 60 titulares, Sonnet con las instrucciones de Haiku",
    "recordatorio-0": "desde el 20/12/2026: 60 titulares, instrucciones de Haiku + recordatorio de cuándo va 0",
}
METODO_AUDITORIA = "recordatorio-0"
SISTEMA_AUDITORIA = """Sos un auditor de un clasificador de titulares financieros. Para cada titular de la lista decidí:
- activos: tickers de la lista UNIVERSO de los que el titular habla directamente, más las categorías que correspondan
  (MERCADO_USA, ARGENTINA, DOLAR_CCL, DOLAR_BLUE, FED_TASAS, CRIPTO_GENERAL; DOLAR_BLUE es el dólar informal,
  DOLAR_CCL el MEP, CCL, oficial y tipo de cambio en general). Lista vacía si no habla de ninguno.
Respondé SOLO un arreglo JSON, sin texto antes ni después, con un objeto por titular en el mismo orden:
[{"n": 1, "activos": ["AAPL", "MERCADO_USA"]}, ...]"""
MODELO_AUDITOR = "sonnet"


def intervalo(k, n, z=1.96):
    """Intervalo de Wilson del 95 % para k aciertos en n: (bajo, alto)."""
    if not n:
        return 0.0, 0.0
    p = k / n
    c = (p + z * z / (2 * n)) / (1 + z * z / n)
    m = z * ((p * (1 - p) + z * z / (4 * n)) / n) ** 0.5 / (1 + z * z / n)
    return max(0.0, c - m), min(1.0, c + m)


def comparar_tono(pares):
    """pares: [(tono_a, tono_b)] -> {n, tono, tono_intervalo, opuestos, sin_opuestos}. Opuestos: uno 1 y el otro -1."""
    n = len(pares)
    k = sum(a == b for a, b in pares)
    op = sum(a is not None and b is not None and a * b == -1 for a, b in pares)
    lo, hi = intervalo(k, n)
    return {"n": n, "tono": k / n if n else None, "tono_intervalo": [lo, hi],
            "opuestos": op / n if n else None, "sin_opuestos": 1 - op / n if n else None}


def muestra_auditoria(con, desde_utc, hasta_utc, n=AUDITORIA_N, semilla=None, excluir=()):
    filas = [dict(r) for r in con.execute(
        "SELECT n.id, n.titulo, n.bajada, c.activos, c.categorias, c.tono, c.tema, c.modelo FROM noticias n "
        "JOIN clasif c ON c.noticia_id=n.id WHERE c.estado='ok' AND (c.grupo IS NULL OR c.grupo=n.id) "
        "AND c.modelo NOT LIKE 'copia%' AND n.capturado_utc >= ? AND n.capturado_utc < ? ORDER BY n.id",
        (fmt_utc(desde_utc), fmt_utc(hasta_utc)))]
    filas = [f for f in filas if f["id"] not in set(excluir)]
    return random.Random(semilla).sample(filas, min(n, len(filas)))


def auditar(con, desde_utc, hasta_utc, n=AUDITORIA_N, semilla=None, registrar=True, muestra=None,
            sistema_tono=None, metodo=None):
    """Sonnet clasifica n titulares al azar de la semana (clasificados por Haiku; solo representantes, no copias)
    SIN ver esa clasificación. Devuelve % de coincidencia en activo (reglas), tono (con intervalo y opuestos) y tema
    (Haiku), o {'error': ...}."""
    sistema_tono = sistema_tono or SISTEMA_CLASIFICAR_AUDITOR
    metodo = metodo or METODO_AUDITORIA
    if muestra is None:
        muestra = muestra_auditoria(con, desde_utc, hasta_utc, n, semilla)
    if not muestra:
        return {"error": "no hay titulares clasificados en la semana"}

    def anotar(total, validos, seg, err):
        if registrar:
            try:
                registrar_llamada(con, "auditoria", MODELO_AUDITOR, total, validos, seg, err)
            except sqlite3.Error:
                pass                         # con una conexión de solo lectura no se registra

    # 1. activos, a ciegas
    u = universo()
    datos = {"UNIVERSO": {tk: nombre_activo(tk) for tk in u["acciones"] + u["cripto"]},
             "titulares": [{"n": i + 1, "titular": f["titulo"], "bajada": (f["bajada"] or "")[:200]}
                           for i, f in enumerate(muestra)]}
    t0 = time.time()
    txt, det = claude_redactar(SISTEMA_AUDITORIA, datos, timeout=600, modelo=MODELO_AUDITOR)
    lista = _parsear_json_lista(txt)
    anotar(len(muestra), len(lista or []), time.time() - t0, None if lista else det)
    if not lista:
        return {"error": f"Sonnet no devolvió una lista JSON ({det})", "n": len(muestra)}
    por_n = {int(x.get("n", 0)): x for x in lista if isinstance(x, dict) and str(x.get("n", "")).lstrip("-").isdigit()}

    # 2. tono y tema, con las mismas instrucciones y los mismos activos que vio Haiku
    items = [{"titulo": f["titulo"], "bajada": f["bajada"] or "", "activos": _de_lista(f["activos"]),
              "categorias": _de_lista(f["categorias"])} for f in muestra]
    res, seg, err = clasificar_lote(items, MODELO_AUDITOR, timeout=600, sistema=sistema_tono)
    anotar(len(muestra), len(res), seg, err)
    if err:
        return {"error": f"Sonnet no clasificó el tono ({err})", "n": len(muestra)}

    detalle, c_act, c_alguno, c_tema, pares, validos = [], 0, 0, 0, [], 0
    for i, f in enumerate(muestra):
        x, v = por_n.get(i + 1), res.get(i)
        if not x or not v:
            continue
        validos += 1
        local = set(_de_lista(f["activos"])) | set(_de_lista(f["categorias"]))
        cl = {str(a).upper().replace(".", "-") for a in (x.get("activos") or [])}
        c_act += local == cl
        c_alguno += bool(local & cl) or (not local and not cl)
        pares.append((f["tono"], v[0]))
        c_tema += v[1] == f["tema"]
        detalle.append({"titular": f["titulo"],
                        "haiku": {"activos_reglas": sorted(local), "tono": f["tono"], "tema": f["tema"], "modelo": f["modelo"]},
                        "sonnet": {"activos": sorted(cl), "tono": v[0], "tema": v[1]}})
    if not validos:
        return {"error": "la respuesta de Sonnet no tenía titulares numerados", "n": len(muestra)}
    return {"metodo": metodo, "n": validos, "activo_exacto": c_act / validos, "activo_alguno": c_alguno / validos,
            **comparar_tono(pares), "tema": c_tema / validos, "detalle": detalle, "auditor": f"{det}; tono {seg:.0f} s"}


def llamadas_por_dia(con, d, h):
    """[(día ARG 'dd/mm', llamadas, titulares, fallidas)] de clasificación entre d y h (UTC)."""
    por = {}
    for r in con.execute("SELECT utc, titulares, ok FROM llamadas_ia WHERE uso='clasificacion' AND utc>=? AND utc<?", (d, h)):
        dia = datetime.strptime(r["utc"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).astimezone(ARG).strftime("%d/%m")
        x = por.setdefault(dia, [0, 0, 0])
        x[0] += 1
        x[1] += r["titulares"] or 0
        x[2] += 0 if r["ok"] else 1
    return [(k, *v) for k, v in sorted(por.items(), key=lambda kv: kv[0][3:] + kv[0][:2])]


REVISA_VOS_N = 5


def revisa_vos(con, d, h, n=REVISA_VOS_N, semilla=None):
    """Líneas de "Revisá vos": n titulares al azar de la semana (clasificados por Haiku, sin copias) con su
    clasificación, para que una persona los mire. La semilla es la fecha: el mismo informe da los mismos titulares."""
    filas = [dict(r) for r in con.execute(
        "SELECT n.id, n.titulo, n.fuente, n.medio, c.activos, c.categorias, c.tono, c.tema, c.importancia FROM noticias n "
        "JOIN clasif c ON c.noticia_id=n.id WHERE c.estado='ok' AND c.modelo NOT LIKE 'copia%' "
        "AND n.capturado_utc>=? AND n.capturado_utc<? ORDER BY n.id", (d, h))]
    if not filas:
        return ["🔎 Revisá vos: no hay titulares clasificados esta semana."]
    L = [f"🔎 Revisá vos ({min(n, len(filas))} titulares al azar; ¿estás de acuerdo con el activo, el tono y el tema?)"]
    for f in random.Random(semilla).sample(filas, min(n, len(filas))):
        quien = ", ".join(_de_lista(f["activos"]) + _de_lista(f["categorias"]))
        L.append(f"- {f['titulo'][:160]} ({f['medio'] or f['fuente']})\n"
                 f"   → activo: {quien} · tono {_t(f['tono'])} · {f['tema']} · importancia {f['importancia']}")
    return L


TONO_MINIMO = 0.75        # la alerta de tono salta si dos semanas seguidas, con el mismo método, quedan debajo de esto


def metodo_de(a):
    """Método de una auditoría guardada. Las anteriores al campo "metodo" se reconocen por lo que guardaban."""
    if a.get("metodo"):
        return a["metodo"]
    return "mismas-instrucciones" if "tono_intervalo" in a else "viejo"


def auditoria_anterior(hasta_dia):
    """La auditoría real de la semana anterior (archivo de noticias/auditorias/ con fecha entre 4 y 10 días antes), o None."""
    if not os.path.isdir(AUDITORIAS):
        return None
    candidatas = []
    for f in os.listdir(AUDITORIAS):
        try:
            d = datetime.strptime(f[:10], "%Y-%m-%d").date()
        except ValueError:
            continue
        if f.endswith(".json") and timedelta(days=4) <= hasta_dia - d <= timedelta(days=10):
            candidatas.append((d, f))
    if not candidatas:
        return None
    d, f = max(candidatas)
    with open(os.path.join(AUDITORIAS, f), encoding="utf-8") as x:
        a = json.load(x)
    return None if a.get("error") or a.get("tono") is None or not a.get("n") else {**a, "_fecha": d}


def alerta_tono(a, hasta_dia):
    """Texto de la alerta de tono, o "". Salta solo si (1) la semana anterior se auditó con el mismo método, (2) las dos
    dieron menos de TONO_MINIMO y (3) juntando las dos semanas, hasta el extremo alto del intervalo del 95 % queda
    debajo de TONO_MINIMO: con 60 titulares por semana el intervalo es de ±11 puntos y una semana sola es casi ruido."""
    if not a or a.get("error") or a.get("tono") is None or not a.get("n") or a["tono"] >= TONO_MINIMO:
        return ""
    prev = auditoria_anterior(hasta_dia)
    if not prev or metodo_de(prev) != metodo_de(a) or prev["tono"] >= TONO_MINIMO:
        return ""
    k = round(a["tono"] * a["n"]) + round(prev["tono"] * prev["n"])
    n = a["n"] + prev["n"]
    lo, hi = intervalo(k, n)
    if hi >= TONO_MINIMO:
        return ""
    return (f"⚠️ Clasificación de noticias: la coincidencia en tono entre Sonnet y Haiku quedó debajo de "
            f"{_pct0(TONO_MINIMO)} dos semanas seguidas con el mismo método ({_pct0(prev['tono'])} la semana del "
            f"{prev['_fecha']:%d/%m} y {_pct0(a['tono'])} esta; juntas, {_pct0(k / n)} de {n} titulares, entre "
            f"{_pct0(lo)} y {_pct0(hi)}). Conviene revisar cómo clasifica Haiku.")


FALLAS_MINIMO = 0.05      # una fuente va al resumen del informe si falló en más de esta parte de las corridas...
FALLAS_RECIENTES_H = 24   # ...o si falló en las últimas 24 h


def fuentes_con_falla(fallas, ultima, n_corridas, fin):
    """(importantes, menores): [{fuente, veces: "2 de 77 corridas, la última el 01/12 10:06"}]. Importantes: fallaron en
    más del 5 % de las corridas o en las últimas 24 h antes de `fin`. Las menores solo van al detalle."""
    reciente = fmt_utc(fin - timedelta(hours=FALLAS_RECIENTES_H))
    importantes, menores = [], []
    for k, v in fallas.most_common():
        u = datetime.strptime(ultima[k], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).astimezone(ARG)
        x = {"fuente": k, "veces": f"{v} de {n_corridas} corridas, la última el {u:%d/%m %H:%M}"}
        (importantes if v > FALLAS_MINIMO * n_corridas or ultima[k] >= reciente else menores).append(x)
    return importantes, menores


def seccion_semanal(desde_dia, hasta_dia, auditar_con_claude=True, guardar_en=None):
    """Texto completo de la sección "Noticias" del informe semanal (desde/hasta: fechas, semana en hora argentina)."""
    return datos_semanales(desde_dia, hasta_dia, auditar_con_claude, guardar_en)["texto_completo"]


def datos_semanales(desde_dia, hasta_dia, auditar_con_claude=True, guardar_en=None):
    """Sección "Noticias" de la semana en partes: "resumen" (números y temas, para que Claude los cuente en el
    informe unificado), "revisa_vos" y "auditoria" (líneas que van tal cual, armadas por código) y "texto_completo"
    (la sección entera, para /semanal noticias)."""
    desde = datetime(desde_dia.year, desde_dia.month, desde_dia.day, tzinfo=ARG).astimezone(timezone.utc)
    hasta = (datetime(hasta_dia.year, hasta_dia.month, hasta_dia.day, tzinfo=ARG) + timedelta(days=1)).astimezone(timezone.utc)
    if not os.path.exists(DB):
        t = "📰 Noticias\n- Todavía no hay base de noticias (la recolección no corrió nunca)."
        return {"resumen": {"error": "todavía no hay base de noticias"}, "revisa_vos": [], "auditoria": "",
                "texto_completo": t}
    con = conectar()                          # escritura: la auditoría registra su llamada
    try:
        d, h = fmt_utc(desde), fmt_utc(hasta)
        total = con.execute("SELECT COUNT(*) FROM noticias WHERE capturado_utc>=? AND capturado_utc<?", (d, h)).fetchone()[0]
        estados = dict(con.execute("SELECT c.estado, COUNT(*) FROM noticias n JOIN clasif c ON c.noticia_id=n.id "
                                   "WHERE n.capturado_utc>=? AND n.capturado_utc<? GROUP BY c.estado", (d, h)).fetchall())
        copias = con.execute("SELECT COUNT(*) FROM noticias n JOIN clasif c ON c.noticia_id=n.id WHERE c.estado='ok' "
                             "AND c.modelo LIKE 'copia%' AND n.capturado_utc>=? AND n.capturado_utc<?", (d, h)).fetchone()[0]
        fuentes = con.execute("SELECT fuente, COUNT(*) k FROM noticias WHERE capturado_utc>=? AND capturado_utc<? "
                              "GROUP BY fuente ORDER BY k DESC", (d, h)).fetchall()
        temas = Counter(dict(con.execute("SELECT c.tema, COUNT(*) FROM noticias n JOIN clasif c ON c.noticia_id=n.id "
                                         "WHERE c.estado='ok' AND n.capturado_utc>=? AND n.capturado_utc<? GROUP BY c.tema",
                                         (d, h)).fetchall()))
        corr = con.execute("SELECT inicio_utc, fallas FROM corridas WHERE inicio_utc>=? AND inicio_utc<?", (d, h)).fetchall()
        fallas, ultima_falla = Counter(), {}
        for c in corr:
            for k in json.loads(c["fallas"] or "{}"):
                fallas[k] += 1
                ultima_falla[k] = max(ultima_falla.get(k, ""), c["inicio_utc"])
        # corridas posibles (una cada 2 h) entre el comienzo de la semana (o la primera corrida de todas) y el final
        # de la semana (o ahora, si todavía no terminó)
        primera = con.execute("SELECT MIN(inicio_utc) FROM corridas").fetchone()[0]
        ini = max(desde, datetime.strptime(primera, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)) if primera else hasta
        fin = min(hasta, datetime.now(timezone.utc))
        posibles = max(len(corr), int((fin - ini).total_seconds() // 7200) + 1) if fin > ini else len(corr)
        desde_txt = "" if ini <= desde else f", la recolección empezó el {ini.astimezone(ARG):%d/%m %H:%M}"
        importantes, menores = fuentes_con_falla(fallas, ultima_falla, len(corr), fin)
        dias = llamadas_por_dia(con, d, h)
        n_ll, n_tit, n_fall = sum(x[1] for x in dias), sum(x[2] for x in dias), sum(x[3] for x in dias)
        L = ["📰 Noticias de la semana",
             f"- Titulares guardados: {total} (con activo o categoría: {total - estados.get('sin_activo', 0)}; "
             f"clasificados: {estados.get('ok', 0)}, de los cuales {copias} copiados de otro titular del mismo hecho; "
             f"sin clasificar: {estados.get('sin_clasificar', 0)}; en cola: {estados.get('pendiente', 0)})",
             f"- Corridas de recolección: {len(corr)} de {posibles} posibles (cada 2 h{desde_txt})",
             f"- Llamadas a Claude Haiku: {n_ll} ({n_tit} titulares; fallidas: {n_fall}). Por día: "
             + (", ".join(f"{dia} {ll} ({t})" for dia, ll, t, _ in dias) or "ninguna"),
             "- Por fuente: " + (", ".join(f"{f['fuente']} {f['k']}" for f in fuentes[:12]) or "ninguna"),
             "- Fuentes que fallaron: " + ("; ".join(f"{x['fuente']}: {x['veces']}" for x in importantes + menores)
                                           or "ninguna")
             + (f" (en el resumen van solo las que fallaron en más del {_pct0(FALLAS_MINIMO)} de las corridas o en "
                f"las últimas 24 h)" if menores else ""),
             "- Temas principales: " + (_temas_txt(temas, 5) or "—")]
        rv = revisa_vos(con, d, h, semilla=str(hasta_dia))
        alerta = ""
        if auditar_con_claude:
            a = auditar(con, desde, hasta)
            if guardar_en:
                guardar_json(guardar_en, a)
            if a.get("error"):
                aud = f"- Auditoría (Sonnet vs Haiku): no se pudo ({a['error']})"
            else:
                aud = (f"- Auditoría: Sonnet clasificó {a['n']} titulares al azar sin ver lo que dijo Haiku (tono y tema "
                       f"con las mismas instrucciones, más un recordatorio de cuándo va 0). Coincidencia: tono {_pct0(a['tono'])} "
                       f"(con {a['n']} titulares, entre {_pct0(a['tono_intervalo'][0])} y {_pct0(a['tono_intervalo'][1])}); "
                       f"opuestos, uno bueno y el otro malo: {_pct0(a['opuestos'])}; tema {_pct0(a['tema'])}; "
                       f"activo {_pct0(a['activo_exacto'])} "
                       f"(al menos uno en común {_pct0(a['activo_alguno'])}; el activo lo deciden las reglas).")
                alerta = alerta_tono(a, hasta_dia)
                if alerta:
                    aud = "⚠️" + aud[1:]
        else:
            aud = "- Auditoría (Sonnet vs Haiku): omitida (corrida sin Claude)"
        resumen = {"titulares_guardados": total, "con_activo_o_categoria": total - estados.get("sin_activo", 0),
                   "clasificados": estados.get("ok", 0), "sin_clasificar": estados.get("sin_clasificar", 0),
                   "en_cola": estados.get("pendiente", 0),
                   "corridas_de_recoleccion": f"{len(corr)} de {posibles} posibles{desde_txt}",
                   "fuentes_que_fallaron": [f"{x['fuente']}: {x['veces']}" for x in importantes[:5]],
                   "temas_principales": [{"tema": t, "titulares": n} for t, n in temas.most_common(5)]}
        return {"resumen": resumen, "revisa_vos": rv, "auditoria": aud, "alerta": alerta,
                "texto_completo": "\n".join(L + rv + [aud] + ([alerta] if alerta else []))}
    finally:
        con.close()


def _t(x):
    return f"{x:+d}" if x else "0"


def _pct0(x):
    return f"{x * 100:.0f}%"


# ================================================================== mensaje de prueba
def mensaje_prueba(res):
    rec, ia, con = res["rec"], res["ia"], res["con"]
    L = ["🧪 PRUEBA — noticias (recolección y clasificación reales)", "",
         f"📥 Titulares nuevos: {rec['nuevas']} (leídos {rec['leidas']} de {rec['pedidos']} pedidos a {rec['fuentes']} fuentes)",
         f"🎯 Con activo o categoría (se clasifican): {res['con_activo']}"]
    L += ["", "❌ Fuentes que fallaron: " + ("; ".join(f"{k} ({v})" for k, v in rec["fallas"].items()) or "ninguna")]
    if ia["llamadas"]:
        L += ["", f"🤖 Claude {res['modelo']}: {ia['llamadas']} llamadas ({ia['fallidas']} fallidas) con {ia['enviados']} titulares; "
                  f"{num(ia['seg'], 0)} s en total ({num(ia['seg'] / max(ia['enviados'], 1), 1)} s por titular)",
              f"   {ia['ok']} clasificados + {ia['copias']} copiados de otro titular del mismo hecho; "
              f"{ia['sin_clasificar']} sin clasificar; {ia['pendientes']} en cola"]
    if ia.get("nota"):
        L.append(f"   Nota: {ia['nota']}")
    ej = [dict(r) for r in con.execute(
        "SELECT n.titulo, n.fuente, c.activos, c.categorias, c.tono, c.tema, c.importancia FROM noticias n "
        "JOIN clasif c ON c.noticia_id=n.id WHERE c.estado='ok' AND c.modelo NOT LIKE 'copia%' AND c.clasificado_utc >= ?",
        (fmt_utc(res["inicio"]),))]
    random.Random(7).shuffle(ej)
    if ej:
        L += ["", "10 ejemplos clasificados:"]
        for e in ej[:10]:
            quien = ", ".join(_de_lista(e["activos"]) + _de_lista(e["categorias"]))
            L.append(f"- [{quien}] {e['titulo'][:140]} ({e['fuente']})\n   → tono {_t(e['tono'])}, {e['tema']}, "
                     f"importancia {e['importancia']}")
    return "\n".join(L)


def texto_ver(clave, n=10):
    filas = ultimos(clave, n)
    if filas is None:
        return "No hay base de noticias todavía."
    if not filas:
        return f"No hay titulares de {clave}."
    L = []
    for f in filas:
        t = f["publicado_utc"] or f["capturado_utc"]
        hora = datetime.strptime(t, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).astimezone(ARG).strftime("%d/%m %H:%M")
        cl = (f"tono {_t(f['tono'])} · {f['tema']} · imp {f['importancia']}" if f["estado"] == "ok" else f["estado"])
        L.append(f"{hora} [{cl}] {f['titulo']} ({f['medio'] or f['fuente']})")
    return "\n".join(L)


def redetectar(simular=False):
    """Vuelve a aplicar las reglas (config/noticias_activos.toml) a TODOS los titulares guardados, después de cambiarlas.
    Compara activos Y categorías (las de la fuente salen de todas las fuentes de la config, también las apagadas).
    No llama a Claude: tono y tema quedan. Si un titular sin activo ahora tiene uno, pasa a la cola (pendiente);
    si tenía y ya no, queda sin_activo. Si hay cambios, primero hace una copia con fecha (respaldo).
    simular=True: no escribe nada, solo dice qué cambiaría.
    Devuelve {cambiados, solo_activos, solo_categorias, activos_y_categorias, a_la_cola, a_sin_activo, por_fuente,
    respaldo, cambios: [{id, fuente, titulo, antes, despues}]}."""
    os.makedirs(ESTADO_DIR, exist_ok=True)
    lock = open(LOCK, "w")
    fcntl.flock(lock, fcntl.LOCK_EX)          # espera a que termine la corrida del timer, si hay una
    con = conectar(solo_lectura=simular)
    try:
        cfg = cargar_fuentes()
        # categorías de TODAS las fuentes de la config, también las apagadas: sus titulares viejos las siguen teniendo
        cats_fuente = {f[1]: f[3] for f in lista_fuentes(cfg)}
        cats_fuente.update({f["nombre"]: tuple(f.get("categorias", [])) for f in cfg.get("fuente", [])})
        res, por_fuente, cambios = Counter(), Counter(), []
        filas = con.execute("SELECT n.id, n.titulo, n.bajada, n.fuente, c.activos, c.categorias, c.estado "
                            "FROM noticias n JOIN clasif c ON c.noticia_id=n.id").fetchall()
        for f in filas:
            a, c = detectar(f["titulo"], f["bajada"], cats_fuente.get(f["fuente"], ()))
            a, c = _lista(a), _lista(c)
            cambia_a, cambia_c = a != (f["activos"] or ""), c != (f["categorias"] or "")
            if not (cambia_a or cambia_c):
                continue
            res["cambiados"] += 1
            res["activos_y_categorias" if cambia_a and cambia_c else "solo_activos" if cambia_a else "solo_categorias"] += 1
            por_fuente[f["fuente"]] += 1
            estado = f["estado"]
            if (a or c) and estado == "sin_activo":
                estado = "pendiente"
                res["a_la_cola"] += 1
            elif not (a or c) and estado != "sin_activo":
                estado = "sin_activo"
                res["a_sin_activo"] += 1
            cambios.append({"id": f["id"], "fuente": f["fuente"], "titulo": f["titulo"],
                            "antes": (f["activos"], f["categorias"], f["estado"]), "despues": (a, c, estado)})
        ruta = None
        if cambios and not simular:
            ruta = respaldo("redetectar")
            for x in cambios:
                con.execute("UPDATE clasif SET activos=?, categorias=?, estado=? WHERE noticia_id=?", (*x["despues"], x["id"]))
            con.commit()
        return {**{k: res[k] for k in ("cambiados", "solo_activos", "solo_categorias", "activos_y_categorias",
                                       "a_la_cola", "a_sin_activo")},
                "por_fuente": dict(por_fuente.most_common()), "respaldo": ruta, "cambios": cambios}
    finally:
        con.close()


def texto_redetectar(r, simular, max_lineas=60):
    L = [f"SIMULACIÓN, no se escribió nada. Cambiarían: {r['cambiados']}" if simular else f"Cambiados: {r['cambiados']}",
         f"  solo activos {r['solo_activos']}, solo categorías {r['solo_categorias']}, "
         f"activos y categorías {r['activos_y_categorias']}; a la cola {r['a_la_cola']}, a sin_activo {r['a_sin_activo']}",
         "  por fuente: " + (", ".join(f"{k} {v}" for k, v in r["por_fuente"].items()) or "—")]
    if r["respaldo"]:
        L.append(f"  copia previa: {r['respaldo']}")
    for x in r["cambios"][:max_lineas]:
        (a0, c0, e0), (a1, c1, e1) = x["antes"], x["despues"]
        L.append(f"- [{x['fuente']}] {x['titulo'][:90]}\n    activos {a0 or '∅'} → {a1 or '∅'} · categorías {c0 or '∅'} → "
                 f"{c1 or '∅'} · {e0} → {e1}")
    if len(r["cambios"]) > max_lineas:
        L.append(f"… y {len(r['cambios']) - max_lineas} más")
    return "\n".join(L)


def main(argv):
    if "--redetectar" in argv:
        simular = "--simular" in argv
        print(texto_redetectar(redetectar(simular=simular), simular))
        return 0
    if "--ver" in argv:
        clave = resolver_clave(argv[argv.index("--ver") + 1])
        print(texto_ver(clave) if clave else "No conozco ese activo.")
        return 0
    res = correr(clasificar="--solo-recolectar" not in argv, reclasificar="--reclasificar" in argv)
    if res is None:
        return 0
    if "--prueba-telegram" in argv:
        txt = mensaje_prueba(res)
        print(txt)
        telegram(txt)
    res["con"].close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
