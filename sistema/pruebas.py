"""Pruebas del sistema diario (no tocan el registro real, no bajan datos, no mandan nada).

  pruebas.py            30 fechas históricas al azar: la detección diaria (cortando la serie en esa fecha)
                        tiene que dar exactamente los mismos eventos que informes/2026-11-30_base/eventos.parquet
  pruebas.py --rapido   lo mínimo para /actualizar: compila todo, revisa el libro y 3 fechas al azar

Ojo: compara contra los precios de datos/ tal como están. Si Yahoo re-escaló la historia de un activo
(dividendo/split) después de la investigación, un evento en el borde de la condición puede cambiar.
"""
import json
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
             ("Bitcoin cae 5% y el dólar blue sube", {"BTC"}, {"CRIPTO_GENERAL", "DOLAR_BLUE"}),
             ("Dólar hoy y dólar blue hoy: a cuánto opera este lunes", set(), {"DOLAR_BLUE"}),
             ("El dólar oficial sube y el blue se queda quieto", set(), {"DOLAR_CCL"}),
             ("Qué pasa con el dólar después de las elecciones", set(), {"DOLAR_CCL"}),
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


def semanal_ok():
    """Informe unificado: saldo de los bots, regla de compra, comparación y corte de mensajes (datos inventados)."""
    import bots as B
    import numpy as np
    from comun import trozos
    t = lambda x: pd.Timestamp(x, tz="UTC")                       # noqa: E731
    dias = pd.date_range("2026-10-01", periods=70, freq="D", tz="UTC")
    velas = {"AAA/USDT": pd.DataFrame({"open": np.linspace(100, 169, 70), "close": np.linspace(101, 170, 70),
                                       "volume": 1.0}, index=dias)}
    ahora = dias[-1] + pd.Timedelta(hours=12)                    # vela en curso: close = 170 es el precio de ahora
    ab = {"pair": "AAA/USDT", "abre": t("2026-12-05"), "cierra": None, "amount": 1.0, "open_rate": 165.0,
          "fee_open_cost": 0.165, "fee_open": 0.001, "close_profit_abs": None}
    ce = {"pair": "AAA/USDT", "abre": t("2026-11-01"), "cierra": t("2026-11-10"), "amount": 1.0, "open_rate": 131.0,
          "fee_open_cost": 0.131, "fee_open": 0.001, "close_profit_abs": 7.5}
    e, falta = B.equidad([ab, ce], ahora, velas, 1000.0, 0.001, ahora)
    assert not falta and abs(e - (1000 + 7.5 + (170 * 0.999 - 165 - 0.165))) < 1e-9
    e0, _ = B.equidad([ab, ce], t("2026-11-05"), velas, 1000.0, 0.001, ahora)
    p = B.precio_en(velas["AAA/USDT"], t("2026-11-05"))          # apertura de la vela del 05/11
    assert abs(p - velas["AAA/USDT"].loc[t("2026-11-05"), "open"]) < 1e-9
    assert abs(e0 - (1000 + 1.0 * p * 0.999 - 131 - 0.131)) < 1e-9          # la cerrada todavía estaba abierta
    r = B.regla_por_moneda(velas["AAA/USDT"], 20, 50, 0.0623, t("2026-12-01"), t("2026-12-08"))
    assert r["compraria_con_la_ultima_vela"] and r["velas_con_senal_en_la_semana"] == 7 and r["_distancia"] == 0
    baja = {"AAA/USDT": velas["AAA/USDT"].iloc[::-1].set_axis(dias)}            # tendencia bajista: no compra
    assert not B.regla_por_moneda(baja["AAA/USDT"], 20, 50)["compraria_con_la_ultima_vela"]
    b = {"monedas_desde_fecha": ["AAA/USDT", "ZZZ/USDT"]}
    c = B.comparacion(b, {"comision": 0.001}, (1000.0, []), t("2026-12-01"), ahora, velas)
    esperado = 170 / velas["AAA/USDT"].loc[t("2026-12-01"), "open"] * 0.999 ** 2 - 1
    assert c["comprar_y_mantener"] == B.pct(esperado) and c["monedas_sin_precio"] == ["ZZZ"]
    assert c["resultado_del_bot"] == "+0,00%"
    assert B.limpiar({"a": [{"_x": 1, "y": 2}]}) == {"a": [{"y": 2}]}
    texto = "\n".join(f"línea {i} " + "x" * 90 for i in range(200))
    partes = trozos(texto)
    assert len(partes) > 1 and all(len(x) <= 3900 for x in partes) and "\n".join(partes) == texto
    assert trozos("y" * 9000)[0] == "y" * 3900
    # alerta de tono: mismo método, < 75% dos semanas seguidas y el intervalo de las dos juntas debajo de 75%
    import datetime as dt
    import tempfile
    import noticias as N
    guardada = N.AUDITORIAS
    M = N.METODO_AUDITORIA

    def anterior(**a):
        with open(os.path.join(tmp, "2026-12-13.json"), "w") as f:
            json.dump(a, f)

    with tempfile.TemporaryDirectory() as tmp:
        N.AUDITORIAS = tmp
        try:
            dom = dt.date(2026, 12, 20)
            esta = {"metodo": M, "tono": 0.65, "n": 60}
            assert N.alerta_tono(esta, dom) == ""                                  # sin semana anterior
            anterior(metodo=M, tono=0.80, n=60)
            assert N.alerta_tono(esta, dom) == ""                                  # la anterior estuvo bien
            anterior(metodo=M, tono=0.65, n=60)
            al = N.alerta_tono(esta, dom)
            assert al.startswith("⚠️") and "65%" in al and "120 titulares" in al   # 78/120: 56–73%
            anterior(metodo=M, tono=0.72, n=60)
            assert N.alerta_tono({**esta, "tono": 0.72}, dom) == ""                # 86/120: 63–79%, puede ser ruido
            anterior(tono=0.65, n=60, tono_intervalo=[0.52, 0.76])                 # sin "metodo": mismas-instrucciones
            assert N.alerta_tono(esta, dom) == ""                                  # método distinto
            assert N.alerta_tono({**esta, "metodo": "mismas-instrucciones"}, dom).startswith("⚠️")
            anterior(tono=0.63, n=30)                                              # la vieja del 06/12
            assert N.metodo_de({"tono": 0.63, "n": 30}) == "viejo"
            assert N.alerta_tono({**esta, "metodo": "mismas-instrucciones", "tono": 0.72}, dom) == ""
            assert N.alerta_tono({**esta, "tono": 0.75}, dom) == ""                # 75% justo no alerta
            assert N.alerta_tono({"error": "x"}, dom) == ""
        finally:
            N.AUDITORIAS = guardada
    assert N.SISTEMA_CLASIFICAR_AUDITOR.startswith(N.SISTEMA_CLASIFICAR.split("Respondé SOLO")[0])
    assert N.SISTEMA_CLASIFICAR_AUDITOR.endswith(N.SISTEMA_CLASIFICAR.split("\n- importancia")[1].split("\n", 1)[1])
    # limpiar: saca <script> y <style> con su contenido; detectar: el banco que solo aparece como analista no es el activo
    assert N.limpiar("Sube el dólar <iframe><script>(function(i){i['GoogleAnalyticsObject']=1})</script></iframe>") \
        == "Sube el dólar"
    assert N.limpiar("a <STYLE>p{x:1}</style>b <script>sin cierre") == "a b"
    assert N.detectar("JPMorgan Just Cut Its Hims & Hers Target From $24 to $16")[0] == []
    assert N.detectar("JPMorgan raises Apple price target to $300")[0] == ["AAPL"]
    assert N.detectar("Apple price target raised by JPMorgan")[0] == ["AAPL"]
    assert N.detectar("JPMorgan Downgrades UPS Stock")[0] == []
    assert N.detectar("J.P. Morgan eleva el precio objetivo de YPF a $62")[0] == ["YPF"]
    assert N.detectar("JPMorgan Cuts 500 Jobs")[0] == ["JPM"]
    assert N.detectar("JPMorgan earnings beat estimates as Dimon warns on rates")[0] == ["JPM"]
    assert N.detectar("JPMorgan cuts Tesla target; JPMorgan shares fall 3%")[0] == ["JPM", "TSLA"]
    # auditoría: intervalo y opuestos
    lo, hi = N.intervalo(52, 60)
    assert 0.75 < lo < 0.77 and 0.92 < hi < 0.94
    r = N.comparar_tono([(1, 1), (1, -1), (0, 1), (-1, -1)])
    assert r["tono"] == 0.5 and r["opuestos"] == 0.25 and r["n"] == 4
    # fuentes que fallaron: al resumen solo si > 5 % de las corridas o en las últimas 24 h
    from collections import Counter
    fin = dt.datetime(2026, 12, 7, 2, 0, tzinfo=dt.timezone.utc)
    imp, men = N.fuentes_con_falla(Counter({"G": 2, "Y": 1, "Z": 5}), {"G": "2026-12-01 13:06:00",
                                   "Y": "2026-12-06 20:00:00", "Z": "2026-12-01 13:06:00"}, 77, fin)
    assert [x["fuente"] for x in imp] == ["Z", "Y"] and [x["fuente"] for x in men] == ["G"]
    assert men[0]["veces"] == "2 de 77 corridas, la última el 01/12 10:06"
    # gerente: solo entradas con fecha dentro de la semana, sin caracteres de control
    import gerente as GE
    bit = ("# Bitácora\n\n## 2026-12-06\nHoy no cambié nada.\x1b[31m\n\n## 05/12 aplicar\n- Probé X; rechazado.\n\n"
           "## 2026-11-28\nVieja.\n")
    e = GE.entradas_de_la_semana(bit, dt.date(2026, 11, 30), dt.date(2026, 12, 6))
    assert [x[0] for x in e] == [dt.date(2026, 12, 5), dt.date(2026, 12, 6)]
    assert e[0][1] == "Probé X; rechazado." and "\x1b" not in e[1][2] and "Vieja" not in "".join(x[2] for x in e)
    assert GE.entradas_de_la_semana("texto sin fechas", dt.date(2026, 11, 30), dt.date(2026, 12, 6)) is None
    assert GE.entradas_de_la_semana("# Lecciones\n\n", dt.date(2026, 11, 30), dt.date(2026, 12, 6)) == []
    assert GE.lineas_citas({"bitacora": [], "lecciones": []}) == []
    print("semanal: OK (saldo, regla de compra, comparación, corte de mensajes, alerta de tono, auditoría, fuentes, "
          "gerente)")


def cripto_ampliada_ok():
    import tempfile
    import universo as U
    import diario as DI
    # 1) la base no usa velas posteriores al corte
    idx = pd.date_range("2024-01-01", periods=500, freq="D")
    df = pd.DataFrame({"close": np.linspace(1, 2, 500)}, index=idx)
    corte = idx[399]
    futuro = df.copy()
    futuro.iloc[400:, 0] = 1000.0                       # precios absurdos después del corte
    assert U.calcular_base(df, corte)["base"] == U.calcular_base(futuro, corte)["base"]
    assert U.calcular_base(futuro, corte)["hasta"] == str(corte.date())
    # 2) las monedas sumadas usan la base guardada en el alta (hasta el día anterior)
    m = D.manifiesto()
    nuevas = [tk for tk, x in m["cripto"].items() if x.get("fuera_base")]
    originales = [tk for tk, x in m["cripto"].items() if not x.get("fuera_base")]
    assert set(originales) >= {"BTC", "ETH", "SOL", "XRP", "BNB", "ADA", "DOGE"}
    for tk in nuevas:
        b = json.load(open(U.ruta_base(tk), encoding="utf-8"))
        assert b["hasta"] < m["cripto"][tk]["alta"], tk
        assert R.base_media("cripto", tk)[20] == [x["media"] for x in b["base"] if x["plazo"] == 20][0]
    # 3) muchas señales: las nuevas no cuentan ni marcan; acumulado aparte
    f = pd.Timestamp("2026-12-05")
    filas = [{"grupo": "cripto", "patron": "P3", "fecha_senal": f, "activo": a, "fuera_base": n}
             for a, n in [("BTC", False), ("ETH", False), ("SOL", False), ("ZEC", True), ("SUI", True),
                          ("PEPE", True), ("ENA", True), ("WLD", True)]]
    ev = R.marcar_muchas(pd.DataFrame(filas))
    assert not ev.muchas_senales.any() and list(ev.n_mismo_dia) == [3, 3, 3, 5, 5, 5, 5, 5]
    ev = R.marcar_muchas(pd.concat([ev, pd.DataFrame([{**filas[0], "activo": "XRP"}])], ignore_index=True))
    assert ev[~ev.fuera_base].muchas_senales.all() and not ev[ev.fuera_base].muchas_senales.any()
    assert set(R.etiqueta_grupo(ev)) == {"cripto", R.ETIQUETA_NUEVAS}
    # 4) una moneda nueva registra solo desde su alta (aunque la Pi no la haya procesado nunca)
    if nuevas:
        tk = nuevas[0]
        serie = D.cargar("cripto", tk)
        _, est, ids, _ = DI.paso({f"cripto/{tk}": serie}, pd.DataFrame(columns=["id"]), {}, pd.Timestamp("2026-12-01"),
                                 desde_inicio=pd.Timestamp("2026-11-30"))
        alta = m["cripto"][tk]["alta"]
        assert all(i.split("|")[0] >= alta for i in ids), ids
    # 5) revisión mensual: suma lo nuevo, nunca saca, una vez por mes; aviso en el informe
    with tempfile.TemporaryDirectory() as t:
        g_estado, g_wl, g_alta, g_man = U.ESTADO, U.whitelist_bot15, U.alta, U.D.manifiesto
        sumadas = []
        try:
            U.ESTADO = os.path.join(t, "u.json")
            U.whitelist_bot15 = lambda: (["BTC", "NUEVA", "CORTA"], None)      # sin ETH, SOL...: no se saca nada
            U.D.manifiesto = lambda: {"cripto": {"BTC": {}, "ETH": {}}}
            U.alta = lambda tk, hoy, ex=None: (sumadas.append(tk) or True, None) if tk == "NUEVA" else (False, "poca historia")
            r = U.revisar(pd.Timestamp("2027-01-01"))
            assert r["altas"] == ["NUEVA"] and "CORTA" in r["pendientes"] and sumadas == ["NUEVA"]
            assert U.revisar(pd.Timestamp("2027-01-15")) is None                 # ya se revisó este mes
            nov = U.novedades("2026-12-27", "2027-01-02")
            txt = "\n".join(U.lineas_informe(nov))
            assert "➕" in txt and "NUEVA" in txt and "CORTA" in txt
            U.whitelist_bot15 = lambda: (None, "no pude leer el log")
            r = U.revisar(pd.Timestamp("2027-02-01"))
            assert r["error"] and U.revisar(pd.Timestamp("2027-02-02")) is not None   # con error se reintenta
        finally:
            U.ESTADO, U.whitelist_bot15, U.alta, U.D.manifiesto = g_estado, g_wl, g_alta, g_man
    print(f"cripto ampliada: OK ({len(nuevas)} monedas fuera de la base; base sin futuro, conteo aparte, alta mensual)")


def redetectar_ok():
    """redetectar sobre una base temporal: compara activos, categorías, estado y tono de TODAS las filas contra lo
    esperado (escrito a mano), con una fuente apagada cuyas categorías no se pueden perder (caso CoinDesk, 14/12/2026).
    También: --simular no escribe ni copia; con cambios, primero hay una copia con fecha idéntica a la base de antes."""
    import glob
    import sqlite3
    import tempfile
    import noticias as N
    guardar = {k: getattr(N, k) for k in ("DB", "CARPETA", "RESPALDOS", "LOCK", "CFG_FUENTES")}
    with tempfile.TemporaryDirectory() as tmp:
        try:
            N.CARPETA, N.DB = tmp, os.path.join(tmp, "noticias.db")
            N.RESPALDOS, N.LOCK = os.path.join(tmp, "respaldos"), os.path.join(tmp, ".lock")
            N.CFG_FUENTES = os.path.join(tmp, "fuentes.toml")
            with open(N.CFG_FUENTES, "w") as f:
                f.write('[[fuente]]\nnombre = "Activa"\nurl = "x"\ncategorias = ["MERCADO_USA"]\nactiva = true\n\n'
                        '[[fuente]]\nnombre = "SinCat"\nurl = "y"\nactiva = true\n\n'
                        '[[fuente]]\nnombre = "Apagada"\nurl = "z"\ncategorias = ["CRIPTO_GENERAL"]\nactiva = false\n')
            # (fuente, titulo, guardado (activos, categorías, estado), esperado después)
            filas = [
                ("Apagada", "U.S. Senate committee advances CFTC nominees to final vote",   # la categoría es SOLO
                 ("", ",CRIPTO_GENERAL,", "ok"), ("", ",CRIPTO_GENERAL,", "ok")),           # de la fuente
                ("Apagada", "DATs are attracting activist investors",
                 ("", ",CRIPTO_GENERAL,", "ok"), ("", ",CRIPTO_GENERAL,", "ok")),
                ("Apagada", "Bitcoin sube 3% en la semana",
                 (",BTC,", ",CRIPTO_GENERAL,", "ok"), (",BTC,", ",CRIPTO_GENERAL,", "ok")),
                ("Activa", "JPMorgan Just Cut Its Hims & Hers Target From $24 to $16",
                 (",JPM,", ",MERCADO_USA,", "ok"), ("", ",MERCADO_USA,", "ok")),
                ("Activa", "JPMorgan Cuts 500 Jobs",
                 (",JPM,", ",MERCADO_USA,", "ok"), (",JPM,", ",MERCADO_USA,", "ok")),
                ("SinCat", "JPMorgan Downgrades UPS Stock",
                 (",JPM,", "", "ok"), ("", "", "sin_activo")),
                ("SinCat", "Apple beats estimates as iPhone sales jump",
                 ("", "", "sin_activo"), (",AAPL,", "", "pendiente")),
                ("SinCat", "El riesgo país subió 20 puntos",
                 ("", ",ARGENTINA,", "ok"), ("", ",ARGENTINA,", "ok")),
                ("Vieja", "Ethereum cae 5%",                         # fuente que ya no está en la config
                 (",ETH,", ",CRIPTO_GENERAL,", "ok"), (",ETH,", ",CRIPTO_GENERAL,", "ok")),
            ]
            con = N.conectar()
            for i, (fu, t, (a, c, e), _) in enumerate(filas, 1):
                con.execute("INSERT INTO noticias(id,titulo,bajada,fuente,link,titulo_norm,capturado_utc) "
                            "VALUES(?,?,'',?,?,?,'2026-12-01 00:00:00')", (i, t, fu, f"l{i}", N.titulo_norm(t)))
                con.execute("INSERT INTO clasif(noticia_id,activos,categorias,estado,tono) VALUES(?,?,?,?,?)",
                            (i, a, c, e, 1 if e == "ok" else None))
            con.commit()
            con.close()

            def leer(ruta=None):
                c = sqlite3.connect(ruta or N.DB)
                out = {r[0]: r[1:] for r in c.execute("SELECT noticia_id, activos, categorias, estado, tono FROM clasif")}
                c.close()
                return out

            antes = leer()
            r = N.redetectar(simular=True)
            assert r["cambiados"] == 3 and r["respaldo"] is None, r
            assert (r["solo_activos"], r["solo_categorias"], r["a_sin_activo"], r["a_la_cola"]) == (3, 0, 1, 1), r
            assert leer() == antes and not os.path.exists(N.RESPALDOS)              # simular no escribe ni copia
            r = N.redetectar()
            ahora = leer()
            esperado = {i: (*x[3], antes[i][3]) for i, x in enumerate(filas, 1)}  # tono intacto
            assert ahora == esperado, {i: (ahora[i], esperado[i]) for i in ahora if ahora[i] != esperado[i]}
            copias = glob.glob(os.path.join(N.RESPALDOS, "noticias_*_redetectar.db"))
            assert copias == [r["respaldo"]] and leer(copias[0]) == antes            # copia con fecha, igual a antes
            r = N.redetectar()
            assert r["cambiados"] == 0 and r["respaldo"] is None and len(os.listdir(N.RESPALDOS)) == 1
            # respaldo() deja solo las últimas RESPALDOS_MAX: con 11 viejas + la de redetectar + una nueva, quedan 10
            viejas = [f"noticias_2026-11-{d:02d}_120000_prueba.db" for d in range(1, 12)]
            for f in viejas + ["otro_archivo.db"]:
                open(os.path.join(N.RESPALDOS, f), "w").close()
            nueva = N.respaldo("prueba")
            quedan = sorted(os.listdir(N.RESPALDOS))
            assert len([f for f in quedan if f.startswith("noticias_")]) == N.RESPALDOS_MAX == 10, quedan
            assert os.path.basename(nueva) in quedan and os.path.basename(copias[0]) in quedan
            assert "otro_archivo.db" in quedan and viejas[:3] == [f for f in viejas if f not in quedan]
        finally:
            for k, v in guardar.items():
                setattr(N, k, v)
    print("redetectar: OK (activos, categorías, estado y tono de toda la base; fuente apagada; simular; copia previa; últimas 10 copias)")


def fechas_al_azar(n, semilla=2026):
    ev = pd.read_parquet(os.path.join(INFORME_BASE, "eventos.parquet"))
    m = D.manifiesto()
    # solo los activos de la investigación: las cripto sumadas después (fuera_base) no están en eventos.parquet
    series = {f"{g}/{tk}": D.cargar(g, tk) for g in ("acciones", "cripto") for tk, x in m.get(g, {}).items()
              if not x.get("fuera_base")}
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
    semanal_ok()
    cripto_ampliada_ok()
    redetectar_ok()
    fallas = fechas_al_azar(3 if rapido else 30)
    print("OK: todas las pruebas pasaron" if not fallas else "FALLARON pruebas")
    return 1 if fallas else 0


if __name__ == "__main__":
    sys.exit(main())
