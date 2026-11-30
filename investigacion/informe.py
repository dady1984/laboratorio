"""Escribe informe.md (revisión 1) a partir de resumen.csv, resumen_etf.csv, clasificacion*.csv y manifiesto.json.
El texto variable sale de los números con reglas fijas: no hay opinión ni IA.
La versión 1 quedó en informe_v1.md / resumen_v1.csv."""
import json
import os
import sys

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import analisis as A  # noqa: E402

BASE = os.path.expanduser("~/laboratorio")
SALIDA = os.path.join(BASE, "informes", "2026-11-30_base")
DATOS = os.path.join(BASE, "datos")


def pct(x, dec=1):
    return "—" if pd.isna(x) else f"{x * 100:+.{dec}f}%"


def pp(x):
    return "—" if pd.isna(x) else f"{x * 100:.0f}%"


def num(x, dec=2):
    return "—" if pd.isna(x) else f"{x:.{dec}f}"


def _orden(df):
    df = df.copy()
    df["_o"] = df.patron.str[1:].astype(int)
    return df.sort_values(["_o", "plazo"] if "plazo" in df else ["_o"]).drop(columns="_o")


def tabla_resumen(res, con_etf):
    cab = ("| Patrón | Plazo | N | Exceso por evento | **Exceso por período (testeado)** | Sube (base) | t | q | "
           "Mitades (testeado) | q+mitades |" + (" ETFs |" if con_etf else "") + " ¿Supera costos? |")
    lin = [cab, "|" + "---|" * (cab.count("|") - 1)]
    for _, r in _orden(res).iterrows():
        f = (f"| {r.patron} {r.nombre} | {r.plazo}d | {r.n_eventos} | {pct(r.exceso_evento, 2)} | **{pct(r.exceso_periodo, 2)}** | "
             f"{pp(r.pct_pos)} ({pp(r.base_pct_pos)}) | {num(r.t_cluster)} | {num(r.q_bh)} | "
             f"{pct(r.exc_periodo_1ra_mitad, 2)} / {pct(r.exc_periodo_2da_mitad, 2)} | {'✔' if r.filtro_q_mitades else '—'} |")
        if con_etf:
            f += f" {r.sostiene_etf} |"
        f += f" {r.supera_costos} |"
        lin.append(f)
    return "\n".join(lin)


def tabla_clasif(clas, con_etf):
    cab = ("| Patrón | Descubrir: N / exceso / t | Confirmar: N / exceso / t | **Oficial** | q+mitades 20d | "
           "q+mitades algún plazo | Difieren |" + (" Oficial solo ETFs |" if con_etf else "") + " Lectura simétrica (info) |")
    lin = [cab, "|" + "---|" * (cab.count("|") - 1)]
    for _, c in _orden(clas).iterrows():
        dif = "⚠️ sí" if c.difieren_algun_plazo else "no"
        f = (f"| {c.patron} {c.nombre} | {c.desc_n} / {pct(c.desc_exceso_periodo, 2)} / {num(c.desc_t)} | "
             f"{c.conf_n} / {pct(c.conf_exceso_periodo, 2)} / {num(c.conf_t)} | **{c.estado_oficial}** | "
             f"{'pasa' if c.filtro_q_mitades_20d else '—'} | {'pasa' if c.filtro_q_mitades_algun_plazo else '—'} | {dif} |")
        if con_etf:
            f += f" {c.estado_oficial_solo_etf} |"
        f += f" {c.estado_simetrico_info} |"
        lin.append(f)
    return "\n".join(lin)


def main(log=print):
    res = pd.read_csv(os.path.join(SALIDA, "resumen.csv"))
    res_etf = pd.read_csv(os.path.join(SALIDA, "resumen_etf.csv"))
    clas = pd.read_csv(os.path.join(SALIDA, "clasificacion.csv"))
    v1 = pd.read_csv(os.path.join(SALIDA, "resumen_v1.csv"))
    base = pd.read_csv(os.path.join(SALIDA, "base_incondicional.csv"))
    ev = pd.read_parquet(os.path.join(SALIDA, "eventos.parquet"))
    man = json.load(open(os.path.join(DATOS, "manifiesto.json"), encoding="utf-8"))
    corte = ev.groupby("grupo")["fecha_entrada"].median().dt.date.to_dict()

    def fila(g, p, h, df=res):
        return df[(df.grupo == g) & (df.patron == p) & (df.plazo == h)].iloc[0]

    # --- 1. t vs exceso
    ej1, ej2 = fila("acciones", "P2", 10), fila("cripto", "P12", 60)
    signo_distinto = res[(res.exceso_evento * res.exceso_periodo) < 0]
    s2 = ev[(ev.grupo == "acciones") & (ev.patron == "P2")].dropna(subset=["exc_10"])
    g2 = s2.groupby(s2.fecha_entrada.dt.to_period("M"))["exc_10"].agg(["size", "mean"])
    pocos, muchos = g2[g2["size"] <= 5], g2[g2["size"] > 20]
    peores = ", ".join(str(m) for m in muchos.sort_values("mean").head(3).index)
    s12 = ev[(ev.grupo == "cripto") & (ev.patron == "P12")].dropna(subset=["exc_60"])
    s12_2021 = s12[s12.fecha_entrada.dt.year.isin([2020, 2021])]
    s12_resto = s12[~s12.fecha_entrada.dt.year.isin([2020, 2021])]
    n_etf = int(((ev.grupo == "acciones") & ev.activo.isin(A.ETFS)).sum())
    negativos = ", ".join(c.patron for _, c in _orden(clas[clas.difieren_algun_plazo]).iterrows()
                          if (res[(res.grupo == c.grupo) & (res.patron == c.patron) & res.filtro_q_mitades].exceso_periodo < 0).all())
    cripto_real = res[(res.grupo == "cripto") & res.filtro_q_mitades]
    # --- filtro
    filtro = _orden(res[res.filtro_q_mitades])
    v1_ok = v1[v1.significativo]
    # --- 2. clasificación
    prom = clas[clas.estado_oficial == "prometedor"]
    dud = _orden(clas[clas.estado_oficial == "dudoso"])
    dif = _orden(clas[clas.difieren_algun_plazo])
    sim = _orden(clas[clas.estado_simetrico_info != clas.estado_oficial])

    def motivo(c):
        d = c.desc_n >= A.N_MIN and pd.notna(c.desc_t) and c.desc_t > A.T_DESC
        return ("cumple al descubrir (t " + num(c.desc_t) + "), no al confirmar (t " + num(c.conf_t) + ")") if d else \
               ("no llega al descubrir (t " + num(c.desc_t) + "), sí al confirmar (t " + num(c.conf_t) + ")")

    # --- 3. ETFs
    def etf_linea(p):
        filas = []
        for h in A.PLAZOS:
            a, e = fila("acciones", p, h), fila("acciones", p, h, res_etf)
            filas.append(f"{h}d: todas {pct(a.exceso_periodo, 2)} (t {num(a.t_cluster, 1)}) · ETFs {pct(e.exceso_periodo, 2)} "
                         f"(t {num(e.t_cluster, 1)}, q {num(e.q_bh)}) → {a.sostiene_etf}")
        return filas

    acc = res[res.grupo == "acciones"]
    sost = acc.groupby("patron")["sostiene_etf"].apply(lambda s: (s == "sí").sum())
    sost_todos = _orden(pd.DataFrame({"patron": sost.index, "n": sost.values}))
    sost_txt = ", ".join(f"{r.patron} ({r.n}/4)" for _, r in sost_todos.iterrows() if r.n >= 2) or "ninguno"
    etf_ok = _orden(res_etf[res_etf.filtro_q_mitades])
    etf_ok_txt = ", ".join(f"{r.patron} {r.plazo}d ({pct(r.exceso_periodo, 2)}, q {num(r.q_bh)})" for _, r in etf_ok.iterrows()) or "ninguno"

    # --- 4. costos
    costo_real = _orden(res[(res.supera_costos == "sí") & res.filtro_q_mitades])
    costo_estado = _orden(res[(res.supera_costos == "sí") & res.set_index(["grupo", "patron"]).index.isin(
        clas[clas.estado_oficial != "descartado"].set_index(["grupo", "patron"]).index)])

    def lista(df, fmt):
        return "\n".join(fmt(r) for _, r in df.iterrows()) or "- (ninguno)"

    cambios = f"""## Cambios en la revisión (30/11/2026)

La versión anterior quedó en `informe_v1.md` y `resumen_v1.csv`. No se cambiaron las definiciones de los patrones ni se volvieron a bajar datos: todo sale del mismo `eventos.parquet`.

### 1. Qué mide el t, y por qué no coincidía con el exceso

El t **no** testea el exceso promedio por evento. Hace esto:
1. Agrupa los eventos por período de calendario según la fecha de entrada (semana para 5 días, mes para 10 y 20, trimestre para 60).
2. Promedia el exceso dentro de cada período, juntando todos los activos del grupo.
3. Aplica un test t sobre esos promedios: t = media de los períodos / (desvío / √cantidad de períodos).

Así, cada **período** pesa lo mismo, tenga 1 evento o 200. El "exceso por evento" de la v1 pesaba igual a cada **evento**, así que lo dominaban los períodos con muchas señales juntas (2008, marzo 2020, 2022). Por eso no coincidían:
- **Acciones P2 a 10d**: exceso por evento {pct(ej1.exceso_evento, 2)}, pero el testeado (por período, {ej1.n_periodos} meses) es **{pct(ej1.exceso_periodo, 2)}**, con t = {num(ej1.t_cluster)}. En los {len(pocos)} meses con 1 a 5 señales, el exceso promedio fue {pct(pocos["mean"].mean(), 2)}. En los {len(muchos)} meses con más de 20 señales (los peores: {peores}), fue {pct(muchos["mean"].mean(), 2)}. Esos meses concentran {muchos["size"].sum()} de los {len(s2)} eventos, y por eso arrastraban el promedio por evento.
- **Cripto P12 a 60d**: exceso por evento {pct(ej2.exceso_evento, 1)}, pero por período ({ej2.n_periodos} trimestres) es **{pct(ej2.exceso_periodo, 2)}**, con t = {num(ej2.t_cluster)} y mediana por evento {pct(ej2.exceso_mediana, 1)}. Los {len(s12_2021)} eventos de 2020-21 promedian {pct(s12_2021.exc_60.mean(), 0)} (el mayor: {s12.loc[s12.exc_60.idxmax(), 'activo']} {s12.loc[s12.exc_60.idxmax(), 'fecha_entrada'].date()}, {pct(s12.exc_60.max(), 0)}). Los {len(s12_resto)} de los otros años promedian {pct(s12_resto.exc_60.mean(), 1)}. El t casi cero dice que eso no se repite de forma regular.
- En total, {len(signo_distinto)} de las {len(res)} filas tienen signos distintos entre las dos medidas.

**Desde esta revisión, todo se decide con el exceso por período** (el testeado): el t, las mitades, los costos y las clasificaciones. Las tablas muestran las dos columnas.

Hay que tener en cuenta que el exceso por período no es lo que ganarías operando todas las señales. Eso se parece más al exceso por evento, donde las crisis pesan mucho. El exceso por período mide si el efecto **se repite** período tras período.

Con el exceso testeado, el filtro q + mitades pasa **{len(filtro)}** filas (antes {len(v1_ok)}):
{lista(filtro, lambda r: f"- {r.grupo} · {r.patron} {r.nombre} · {r.plazo}d: exceso por período {pct(r.exceso_periodo, 2)} (por evento {pct(r.exceso_evento, 2)}), t {num(r.t_cluster)}, q {num(r.q_bh)}")}

### 2. Clasificación oficial (la regla original) frente al filtro q + mitades

Regla original a 20 días. Descubrir: acciones 2005-2017, cripto 2018-2022. Confirmar: acciones 2018-2026, cripto 2023-2026.
- **Prometedor**: N ≥ 30 en cada período, mismo signo, t > 2 al descubrir y t > 1,5 al confirmar.
- **Dudoso**: cumple en uno solo de los dos períodos.
- **Descartado**: el resto.

Se aplica literal: "t > 2" con signo, así que solo cuentan los efectos a favor de comprar.

- **Prometedores: {len(prom)}.**
- **Dudosos: {len(dud)}**:
{lista(dud, lambda c: f"  - {c.grupo} · {c.patron} {c.nombre}: {motivo(c)}; exceso por período {pct(c.desc_exceso_periodo, 2)} → {pct(c.conf_exceso_periodo, 2)}")}
- Descartados: el resto ({int((clas.estado_oficial == 'descartado').sum())}), incluidos **todos** los de cripto.

**Dónde difieren las dos clasificaciones** (la oficial es la original):
- A 20 días no difieren en nada: ninguna de las dos marca un patrón como bueno.
- Difieren si se miran todos los plazos, porque el filtro q + mitades aprueba estos patrones en algún plazo y la oficial no los da como prometedores:
{lista(dif, lambda c: f"  - {c.grupo} · {c.patron} {c.nombre}: oficial **{c.estado_oficial}**; el filtro aprueba en " + ", ".join(f"{int(r.plazo)}d ({pct(r.exceso_periodo, 2)})" for _, r in res[(res.grupo == c.grupo) & (res.patron == c.patron) & res.filtro_q_mitades].iterrows()))}

Las causas de la diferencia son dos. La regla oficial mira solo 20 días. Y con t > 2 con signo, los efectos negativos ({negativos}) no pueden ser prometedores aunque sean estables.

Lectura simétrica, solo informativa y no oficial: si se aceptaran también los efectos negativos (|t|), estos patrones cambiarían de estado como señal de "no comprar":
{lista(sim, lambda c: f"  - {c.grupo} · {c.patron} {c.nombre}: {c.estado_oficial} → {c.estado_simetrico_info}")}

### 3. Control de supervivencia: solo ETFs

Se repitió el análisis de acciones usando solo SPY, QQQ, DIA, IWM, EEM, EWZ, XLE, XLF, XLK, GLD y VIG ({n_etf:,} eventos), con su propia corrección de 72 pruebas. Los ETFs no tienen el sesgo de haber elegido hoy acciones que ya sabemos que ganaron.

- "Se sostiene" = en ETFs el exceso por período tiene el mismo signo que en todas las acciones, y |t| ≥ 1,5.
- Patrones que se sostienen en 2 o más de los 4 plazos: {sost_txt}.
- En ETFs, el filtro q + mitades lo pasan: {etf_ok_txt}.
- Clasificación oficial solo con ETFs: {', '.join(f"{r.patron} {r.estado_oficial_solo_etf}" for _, r in _orden(clas[(clas.grupo == 'acciones') & (clas.estado_oficial_solo_etf != 'descartado')]).iterrows()) or 'todos descartados'}.

**P2 (caída de 5 días < -2σ):**
{chr(10).join('- ' + x for x in etf_linea('P2'))}

**P10 (RSI < 30):**
{chr(10).join('- ' + x for x in etf_linea('P10'))}

**P13 (nuevo mínimo de 1 año):**
{chr(10).join('- ' + x for x in etf_linea('P13'))}

### 4. Costos

Columna "¿Supera costos?": compara el exceso por período con el costo de ida y vuelta (1% en acciones/CEDEARs, 0,2% en cripto). Solo mira el tamaño, no si es casualidad.
- Superan costos **y** pasan el filtro q + mitades:
{lista(costo_real, lambda r: f"  - {r.grupo} · {r.patron} {r.nombre} · {r.plazo}d: {pct(r.exceso_periodo, 2)} contra {pct(r.costo_ida_vuelta, 1)} de costo")}
- Superan costos y el patrón es dudoso o prometedor en la oficial:
{lista(costo_estado, lambda r: f"  - {r.grupo} · {r.patron} · {r.plazo}d: {pct(r.exceso_periodo, 2)} (t {num(r.t_cluster)}, q {num(r.q_bh)})")}
- En cripto, {int((res[res.grupo == 'cripto'].supera_costos == 'sí').sum())} filas dicen "sí", porque el costo es bajo (0,2%) y el ruido es enorme. Pasan el filtro q + mitades: {len(cripto_real)}.

### 5. Libro de patrones

`~/laboratorio/patrones/libro.json` (para máquinas) y `~/laboratorio/patrones/libro.md` (en castellano simple). Para cada patrón, grupo y plazo tienen: N, exceso, % positivos contra la base, t, q, estado oficial, si se sostiene en ETFs, si supera costos, y la definición exacta para detectarlo día a día.
"""

    b = base.groupby(["grupo", "plazo"])[["media", "mediana", "pct_pos"]].mean().reset_index()
    tabla_base = ["| Grupo | Plazo | Media | Mediana | % positivos |", "|---|---|---|---|---|"]
    tabla_base += [f"| {r.grupo} | {r.plazo}d | {pct(r.media)} | {pct(r.mediana)} | {pp(r.pct_pos)} |" for _, r in b.iterrows()]
    cripto = ", ".join(f"{k} (desde {v['desde']})" for k, v in man["cripto"].items())
    acciones = ", ".join(sorted(man["acciones"]))
    desc = ", ".join(f"{k} ({v})" for k, v in man["descartados"].items()) or "ninguno"

    md = f"""# Base histórica de patrones (30/11/2026, revisión 1)

Solo estadística: cada número sale de los datos, con reglas definidas **antes** de ver los resultados.
Archivos: `resumen.csv` ({len(res)} pruebas), `resumen_etf.csv`, `clasificacion.csv`, `clasificacion_etf.csv`, `por_activo.csv`,
`eventos.parquet`, `base_incondicional.csv`. Libro: `~/laboratorio/patrones/`. Código: `~/laboratorio/investigacion/`.

{cambios}
## Clasificación por patrón (oficial, 20 días)

### Acciones
{tabla_clasif(clas[clas.grupo == 'acciones'], True)}

### Cripto
{tabla_clasif(clas[clas.grupo == 'cripto'], False)}

## Cómo leer las tablas de resultados

- **Exceso por evento**: retorno del evento menos el retorno medio del activo a ese plazo (comprando cualquier día), promediado por evento.
- **Exceso por período (testeado)**: el mismo exceso, promediado primero dentro de cada período (semana/mes/trimestre) y después entre períodos. Es el que mide el t y el que decide.
- **Sube (base)**: % de eventos que terminaron arriba, y entre paréntesis lo mismo para cualquier día.
- **q**: p corregido por Benjamini-Hochberg sobre las {len(res)} pruebas.
- **Mitades**: exceso por período antes y después de la fecha mediana de los eventos (acciones {corte.get('acciones')}, cripto {corte.get('cripto')}).
- **q+mitades** ✔: q < 0,10 y mismo signo en las dos mitades.
- **ETFs**: si el efecto se sostiene usando solo ETFs.
- **¿Supera costos?**: exceso por período mayor al costo de ida y vuelta.

En cripto, la media por evento está inflada por las subas extremas de 2020-21. Mirá el exceso por período y la mediana.

## Base incondicional (promedio de los activos del grupo)

{chr(10).join(tabla_base)}

## Resultados: cripto

{tabla_resumen(res[res.grupo == 'cripto'], False)}

## Resultados: acciones y ETFs

{tabla_resumen(res[res.grupo == 'acciones'], True)}

## Resultados: solo ETFs (control de supervivencia)

{tabla_resumen(res_etf, False)}

## Metodología

- **Datos diarios.** Cripto: Binance spot /USDT vía ccxt, desde 2018 o desde que existe el par: {cripto}.
  Acciones: yfinance con precios ajustados, desde 2005 o desde que existen: {acciones}.
  Mínimo {man.get('min_anios', 2)} años de historia. Descartados: {desc}.
- **Lista de CEDEARs**: la que sigue `~/mercado`, solo leída. Se pasó a la acción original y se sumaron SPY, QQQ, GGAL e YPF (ADR).
- **Patrones**: `patrones.py` (definiciones exactas también en `~/laboratorio/patrones/libro.json`). Desvíos sobre 60 días; cada episodio cuenta una vez.
- **Sin mirar al futuro**: la señal usa datos hasta el cierre de t (verificado por `test_sin_futuro.py`). Entrada al cierre de t+1.
- **Períodos de descubrir/confirmar**: se asignan por fecha de entrada. Un evento de fines de 2017 a 20 días puede terminar en 2018.

## Limitaciones

- **Sesgo de supervivencia**: la lista de acciones es la de hoy. El control con ETFs ayuda, pero son solo 11 y están muy correlacionados entre sí.
- **Costos**: se usa un costo fijo. La brecha CCL y la liquidez real de cada CEDEAR pueden ser peores.
- **Las acciones están en USD** (subyacente/ADR), no en el precio en pesos del CEDEAR.
- **Cripto**: 7 monedas muy correlacionadas, con historia desde 2018 y colas muy gordas. Ningún resultado es concluyente.
- **Superposición**: el test por período corrige en parte la superposición entre eventos y activos, no del todo.
"""
    with open(os.path.join(SALIDA, "informe.md"), "w", encoding="utf-8") as f:
        f.write(md)
    log(f"informe: {os.path.join(SALIDA, 'informe.md')} (oficial: {len(prom)} prometedores, {len(dud)} dudosos)")
    return {"prometedores": prom, "dudosos": dud, "filtro": filtro, "costo_real": costo_real}


if __name__ == "__main__":
    main()
