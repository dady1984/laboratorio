"""Pruebas del sistema diario (no tocan el registro real, no bajan datos, no mandan nada).

  pruebas.py            30 fechas históricas al azar: la detección diaria (cortando la serie en esa fecha)
                        tiene que dar exactamente los mismos eventos que informes/2026-11-30_base/eventos.parquet
  pruebas.py --rapido   lo mínimo para /actualizar: compila todo, revisa el libro y 3 fechas al azar

Ojo: compara contra los precios de datos/ tal como están. Si Yahoo re-escaló la historia de un activo
(dividendo/split) después de la investigación, un evento en el borde de la condición puede cambiar.
"""
import os
import py_compile
import sys

import numpy as np
import pandas as pd

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)

from comun import BASE, CODIGOS, INFORME_BASE, LIBRO_JSON, leer_json  # noqa: E402
import datos_diarios as D  # noqa: E402
import registro as R  # noqa: E402


def compilar():
    for carpeta in (AQUI, os.path.join(BASE, "investigacion")):
        for f in sorted(os.listdir(carpeta)):
            if f.endswith(".py"):
                py_compile.compile(os.path.join(carpeta, f), doraise=True)
    print("compila: OK")


def libro_ok():
    lib = leer_json(LIBRO_JSON)
    assert lib and set(lib["patrones"]) == set(CODIGOS), "libro.json incompleto"
    for cod in CODIGOS:
        for g in ("acciones", "cripto"):
            e = R.esperado(g, cod)
            assert e["estado_oficial"] in ("prometedor", "dudoso", "descartado"), (g, cod)
    print("libro: OK (18 patrones × 2 grupos)")


def noticias_ok():
    """Reglas de activos/categorías, validación, línea del mensaje y mismo hecho (sin red, sin Claude, sin tocar la base)."""
    import noticias as N
    casos = [("Apple beats estimates as iPhone sales jump", {"AAPL"}, set()),
             ("El S&P Merval cayó 3% y el riesgo país subió", set(), {"ARGENTINA"}),
             ("Meta de inflación: el BCRA", set(), {"ARGENTINA"}),
             ("Meta shares jump after earnings", {"META"}, set()),
             ("Shares of $NVDA rally (NASDAQ: AMD)", {"NVDA", "AMD"}, set()),
             ("Bitcoin cae 5% y el dólar blue sube", {"BTC"}, {"CRIPTO_GENERAL", "DOLAR_CCL"}),
             ("Fed holds rates steady; Powell signals cuts", set(), {"FED_TASAS"})]
    for titulo, act, cat in casos:
        a, c = N.detectar(titulo)
        assert (set(a), set(c)) == (act, cat), (titulo, a, c)
    assert N.validar({"tono": 1, "tema": "inflación", "importancia": 2}) == (1, "inflacion", 2)
    assert N.validar({"tono": 2, "tema": "tasas", "importancia": 2}) is None
    assert N.validar({"tono": 0, "tema": "deportes", "importancia": 1}) is None
    assert N.resolver_clave("brk.b") == "BRK-B" and N.resolver_clave("cripto") == "CRIPTO_GENERAL"
    hasta = N.cierre_senal("acciones", pd.Timestamp("2026-12-01"))
    assert N.fmt_utc(hasta) == "2026-12-01 21:00:00", hasta          # 16:00 de Nueva York
    assert N.fmt_utc(N.cierre_senal("cripto", pd.Timestamp("2026-12-01"))) == "2026-12-02 00:00:00"
    # línea del mensaje: nunca "sin noticias" si no se puede saber
    base = {"activo": "AAPL", "noticias_24h_n": 0, "noticias_7d_n": 0, "noticias_7d_clasif": 0, "noticias_7d_tono": None,
            "noticias_7d_temas": "", "noticias_cobertura": "completa"}
    assert N.linea_mensaje([base], clasificacion_activa=False) == ""
    assert "sin datos" in N.linea_mensaje([{**base, "noticias_cobertura": "sin_datos"}])
    assert "ningún titular" in N.linea_mensaje([base])
    assert "sin clasificar todavía" in N.linea_mensaje([{**base, "noticias_24h_n": 1, "noticias_7d_n": 3}])
    assert "tono +0,5" in N.linea_mensaje([{**base, "noticias_24h_n": 1, "noticias_7d_n": 2, "noticias_7d_clasif": 2,
                                            "noticias_7d_tono": 0.5, "noticias_7d_temas": "empresa 2"}])
    # mismo hecho
    a = {"tok": N._tokens("YPF, ENI y XRG firmaron el acuerdo de inversión de Argentina LNG por US$50.750 millones"), "act": ",YPF,"}
    b = {"tok": N._tokens("Argentina LNG: YPF, Eni y XRG firmaron la inversión de US$ 50.750 millones"), "act": ",YPF,"}
    c = {"tok": N._tokens("6 Big Funds Bought PepsiCo Last Quarter, While 9 Sold. Who's Right?"), "act": ",PEP,"}
    d = {"tok": N._tokens("7 Big Funds Bought McDonald's Last Quarter, While 8 Sold. Who's Right?"), "act": ",MCD,"}
    assert N.mismo_hecho(a, b) and not N.mismo_hecho(c, d)
    # "Revisá vos" del semanal: 5 titulares, mismos con la misma semilla
    import sqlite3
    mem = sqlite3.connect(":memory:")
    mem.row_factory = sqlite3.Row
    mem.executescript(N.ESQUEMA_SQL)
    for i in range(1, 9):
        mem.execute("INSERT INTO noticias(id,titulo,fuente,link,titulo_norm,capturado_utc) VALUES(?,?,?,?,?,?)",
                    (i, f"Titular {i}", "Fuente", f"l{i}", f"t{i}", "2026-11-30 12:00:00"))
        mem.execute("INSERT INTO clasif(noticia_id,activos,estado,tono,tema,importancia,modelo) VALUES(?,?,?,?,?,?,?)",
                    (i, ",AAPL,", "ok", 1, "empresa", 2, "haiku"))
    rv = N.revisa_vos(mem, "2026-11-24 00:00:00", "2026-12-01 00:00:00", semilla="2026-11-30")
    assert len(rv) == 6 and rv == N.revisa_vos(mem, "2026-11-24 00:00:00", "2026-12-01 00:00:00", semilla="2026-11-30")
    print(f"noticias: OK ({len(casos)} titulares de reglas, validación, horas de cierre, línea del mensaje y mismo hecho)")


def grupos_ok():
    """IBIT: datos de bolsa, análisis cripto (no avisa como acción)."""
    from comun import grupo_analisis
    assert grupo_analisis("acciones", "IBIT") == "cripto" and grupo_analisis("acciones", "GLD") == "acciones"
    f = R.fila_evento(pd.Timestamp("2026-11-30"), "acciones", "IBIT", "P13", D.cargar("acciones", "IBIT"))
    assert f["grupo"] == "cripto" and f["datos"] == "acciones" and not f["avisa"] and f["id"] == "2026-11-30|cripto|IBIT|P13"
    assert R.grupo_datos({"grupo": "cripto", "datos": "acciones"}) == "acciones"
    assert R.grupo_datos({"grupo": "acciones", "datos": float("nan")}) == "acciones"      # eventos viejos sin 'datos'
    print("grupos: OK (IBIT con datos de bolsa y análisis cripto)")


def fechas_al_azar(n, semilla=2026):
    ev = pd.read_parquet(os.path.join(INFORME_BASE, "eventos.parquet"))
    m = D.manifiesto()
    series = {f"{g}/{tk}": D.cargar(g, tk) for g in ("acciones", "cripto") for tk in m.get(g, {})}
    limite = min(df.index[-1] for df in series.values()) - pd.Timedelta(days=10)   # sin la última vela (pudo ser parcial)
    candidatas = sorted({d for df in series.values() for d in df.index if pd.Timestamp("2006-06-01") <= d <= limite})
    rng = np.random.default_rng(semilla)
    fechas = sorted(rng.choice(np.array(candidatas, dtype="datetime64[ns]"), size=n, replace=False))
    fallas, total = 0, 0
    for f in fechas:
        f = pd.Timestamp(f)
        esperado = set(map(tuple, ev[ev.fecha_senal == f][["grupo", "activo", "patron"]].values))
        obtenido = set()
        for clave, df in series.items():
            grupo, tk = clave.split("/")
            corto = df[df.index <= f]
            if len(corto) < 2 or corto.index[-1] != f:
                continue
            for fecha, cod in R.detectar_desde(corto, grupo, corto.index[-2]):
                obtenido.add((grupo, tk, cod))
        total += len(esperado)
        if obtenido == esperado:
            print(f"{f.date()}: OK ({len(esperado)} eventos)")
        else:
            fallas += 1
            print(f"{f.date()}: DISTINTO  faltan {sorted(esperado - obtenido)}  sobran {sorted(obtenido - esperado)}")
    print(f"{n} fechas, {total} eventos esperados, {fallas} fechas con diferencias")
    return fallas


def main():
    rapido = "--rapido" in sys.argv
    compilar()
    libro_ok()
    noticias_ok()
    grupos_ok()
    fallas = fechas_al_azar(3 if rapido else 30)
    print("OK: todas las pruebas pasaron" if not fallas else "FALLARON pruebas")
    return 1 if fallas else 0


if __name__ == "__main__":
    sys.exit(main())
