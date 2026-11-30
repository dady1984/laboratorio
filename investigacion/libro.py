"""Genera ~/laboratorio/patrones/libro.json y libro.md a partir de los resultados de la revisión."""
import json
import math
import os
import sys
from datetime import datetime

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import analisis as A  # noqa: E402
from patrones import CODIGOS, NOMBRES  # noqa: E402

SALIDA = os.path.expanduser("~/laboratorio/informes/2026-11-30_base")
LIBRO = os.path.expanduser("~/laboratorio/patrones")

# Definiciones exactas, iguales a patrones.py (c = cierre, r = retorno diario c_t/c_{t-1}-1, todo hasta el cierre de t)
DEF = {
    "P1": ("5 días seguidos de cierre en baja (de cualquier tamaño).",
           "racha de días con r<0 que termina en t llega exactamente a 5", "el día en que la racha llega a 5 (una vez por racha)"),
    "P2": ("La caída de los últimos 5 días es mayor a 2 desvíos de 5 días.",
           "c_t/c_{t-5}-1 < -2 × sigma60_{t-5} × √5", "primer día de cada racha en que se cumple"),
    "P3": ("Se dio P2 ayer y hoy cerró en suba (el rebote ya empezó).",
           "condición P2 verdadera en t-1 y r_t > 0", "primer día de cada racha en que se cumple"),
    "P4": ("Caída de un día mayor a 3 desvíos.", "r_t < -3 × sigma60_{t-1}", "primer día de cada racha en que se cumple"),
    "P5": ("Suba de un día mayor a 3 desvíos.", "r_t > +3 × sigma60_{t-1}", "primer día de cada racha en que se cumple"),
    "P6": ("5 días seguidos de cierre en suba.",
           "racha de días con r>0 que termina en t llega exactamente a 5", "el día en que la racha llega a 5 (una vez por racha)"),
    "P7": ("El precio cruza hacia arriba la media de 50.", "c_t > SMA50_t y c_{t-1} ≤ SMA50_{t-1}", "el día del cruce"),
    "P8": ("Cruce dorado: la media de 50 cruza arriba de la de 200.", "SMA50_t > SMA200_t y SMA50_{t-1} ≤ SMA200_{t-1}", "el día del cruce"),
    "P9": ("Cruce de la muerte: la media de 50 cruza abajo de la de 200.", "SMA200_t > SMA50_t y SMA200_{t-1} ≤ SMA50_{t-1}", "el día del cruce"),
    "P10": ("RSI de 14 por debajo de 30.", "RSI14_t < 30 (RSI de Wilder, media exponencial alfa=1/14)", "primer día de cada racha bajo 30"),
    "P11": ("RSI de 14 por encima de 70.", "RSI14_t > 70 (RSI de Wilder)", "primer día de cada racha sobre 70"),
    "P12": ("Nuevo máximo de 1 año (cierre).", "c_t > máx(c_{t-A} … c_{t-1})", "primer día de cada racha de nuevos máximos"),
    "P13": ("Nuevo mínimo de 1 año (cierre).", "c_t < mín(c_{t-A} … c_{t-1})", "primer día de cada racha de nuevos mínimos"),
    "P14": ("Primera vez que cae más de 20% desde su máximo de 1 año.",
            "c_t / máx(c_{t-A+1} … c_t) - 1 < -0,20, con el episodio 'armado'",
            "una vez por episodio; se rearma recién cuando el cierre hace un nuevo máximo de 1 año"),
    "P15": ("Después de un P14, la primera vez que cierra arriba de la media de 20.",
            "c_t > SMA20_t, en un día posterior al P14 y antes de un nuevo máximo de 1 año", "una vez por episodio de P14"),
    "P16": ("Volumen mayor a 3 veces el promedio de 20 días, en un día de suba.",
            "v_t > 3 × promedio(v_{t-20} … v_{t-1}) y r_t > 0", "primer día de cada racha en que se cumple"),
    "P17": ("Volumen mayor a 3 veces el promedio de 20 días, en un día de baja.",
            "v_t > 3 × promedio(v_{t-20} … v_{t-1}) y r_t < 0", "primer día de cada racha en que se cumple"),
    "P18": ("Compresión: el rango de los últimos 20 días es el más chico del último año.",
            "R_t = (máx(high, 20) - mín(low, 20)) / c_t ; R_t ≤ mín(R_{t-A+1} … R_t)", "primer día de cada racha en que se cumple"),
}

REGLAS = {
    "datos": "velas diarias; acciones con precios ajustados (yfinance), cripto Binance spot /USDT",
    "sigma60": "desvío estándar de r en los últimos 60 días (incluye el día indicado)",
    "A_un_anio": {"acciones": 252, "cripto": 365},
    "medias": "SMA20/50/200 y RSI14 en ruedas (barras), igual en acciones y cripto",
    "sin_futuro": "la señal del día t usa solo datos hasta el cierre de t",
    "entrada": "cierre de t+1", "salida": "cierre de t+1+h, con h = 5, 10, 20, 60 ruedas",
    "codigo_referencia": "~/laboratorio/investigacion/patrones.py → detectar(df, A)",
}

CRITERIOS = {
    "exceso": "retorno del evento - retorno medio a h ruedas del mismo activo comprando cualquier día",
    "exceso_periodo": ("exceso promedio por período de calendario (semana 5d, mes 10/20d, trimestre 60d) y luego "
                       "promedio de esos períodos; es el que mide el t y el que se usa para decidir"),
    "t": "test t de una muestra sobre los excesos promedio por período",
    "q": "p corregido por Benjamini-Hochberg sobre las 144 pruebas (familia 'ETFs': sus 72 pruebas)",
    "estado_oficial": ("regla original a 20d. Descubrir: acciones 2005-2017, cripto 2018-2022. Confirmar: acciones "
                       "2018-2026, cripto 2023-2026. prometedor = N>=30 en cada período, mismo signo, t>2 al descubrir "
                       "y t>1,5 al confirmar; dudoso = cumple en uno solo; descartado = el resto. t con signo: "
                       "solo cuentan efectos a favor de comprar"),
    "filtro_q_mitades": "q<0,10 y mismo signo del exceso por período antes y después de la fecha mediana (informativo)",
    "supera_costos": "exceso por período > costo ida y vuelta (acciones/CEDEARs 1%, cripto 0,2%)",
    "sostiene_etf": ("solo acciones: con solo los 11 ETFs el exceso por período tiene el mismo signo y |t|>=1,5 → sí; "
                     "mismo signo con |t| bajo 1,5 → débil; signo opuesto → no"),
}


def _limpio(x):
    if isinstance(x, (float,)) and (math.isnan(x) or math.isinf(x)):
        return None
    if hasattr(x, "item"):
        x = x.item()
        if isinstance(x, float) and math.isnan(x):
            return None
    return round(x, 6) if isinstance(x, float) else x


def main(log=print):
    os.makedirs(LIBRO, exist_ok=True)
    res = pd.read_csv(os.path.join(SALIDA, "resumen.csv"))
    clas = pd.read_csv(os.path.join(SALIDA, "clasificacion.csv"))
    libro = {"version": "2026-11-30 revisión 1", "generado": datetime.now().isoformat(timespec="seconds"),
             "fuente": SALIDA, "reglas_generales": REGLAS, "criterios": CRITERIOS, "patrones": {}}
    for cod in CODIGOS:
        d = DEF[cod]
        p = {"nombre": NOMBRES[cod], "definicion": d[0], "regla_exacta": d[1], "cuenta_como_evento": d[2], "grupos": {}}
        for grupo in ("acciones", "cripto"):
            c = clas[(clas.grupo == grupo) & (clas.patron == cod)]
            if c.empty:
                continue
            c = c.iloc[0]
            g = {"estado_oficial": c.estado_oficial,
                 "estado_lectura_simetrica_info": c.estado_simetrico_info,
                 "clasificacion_20d": {k: _limpio(c[k]) for k in
                                       ["desc_n", "desc_exceso_periodo", "desc_t", "conf_n", "conf_exceso_periodo", "conf_t", "mismo_signo"]},
                 "pasa_filtro_q_mitades_algun_plazo": bool(c.filtro_q_mitades_algun_plazo),
                 "plazos": {}}
            if grupo == "acciones":
                g["estado_oficial_solo_etf"] = c.estado_oficial_solo_etf
            for _, r in res[(res.grupo == grupo) & (res.patron == cod)].iterrows():
                g["plazos"][str(int(r.plazo))] = {
                    "n": int(r.n_eventos), "n_periodos": int(r.n_periodos),
                    "exceso_periodo": _limpio(r.exceso_periodo), "exceso_evento": _limpio(r.exceso_evento),
                    "exceso_mediana": _limpio(r.exceso_mediana),
                    "pct_pos": _limpio(r.pct_pos), "base_pct_pos": _limpio(r.base_pct_pos),
                    "t": _limpio(r.t_cluster), "q": _limpio(r.q_bh),
                    "filtro_q_mitades": bool(r.filtro_q_mitades),
                    "sostiene_etf": r.sostiene_etf, "supera_costos": r.supera_costos}
            p["grupos"][grupo] = g
        libro["patrones"][cod] = p
    with open(os.path.join(LIBRO, "libro.json"), "w", encoding="utf-8") as f:
        json.dump(libro, f, ensure_ascii=False, indent=1)

    # ---------- libro.md en castellano simple ----------
    VEREDICTO = {"prometedor": "🟢 **Prometedor**: se vio en 2005-2017 (2018-2022 en cripto) y se confirmó después.",
                 "dudoso": "🟡 **Dudoso**: se vio claro en uno solo de los dos períodos.",
                 "descartado": "⚪ **Descartado**: no se vio de forma clara."}

    def pc(x, d=1):
        return "—" if pd.isna(x) else f"{x * 100:+.{d}f}%"

    md = ["# Libro de patrones", "",
          f"Versión {libro['version']}. Sale de `{SALIDA}`. Solo estadística, sin opiniones.", "",
          "## Cómo leerlo", "",
          "- **Exceso**: cuánto más (o menos) ganaste comprando al día siguiente de la señal, comparado con comprar ese mismo activo un día cualquiera. Es un promedio de los meses (o semanas/trimestres) en que hubo señal, y cada período pesa igual.",
          "- **Sube**: % de veces que terminó arriba, y entre paréntesis lo normal para ese activo.",
          "- **¿Real?**: ✔ si es difícil que sea casualidad (q < 0,10 y se repite en las dos mitades del período). t mide qué tan lejos de cero está el exceso.",
          "- **ETFs** (solo acciones): si el efecto también aparece usando solo ETFs (SPY, QQQ, etc.), que no tienen el sesgo de elegir acciones que ya sabemos que ganaron.",
          "- **Costos**: si el exceso alcanza para pagar ida y vuelta (1% en acciones/CEDEARs, 0,2% en cripto). Ojo: solo mira el tamaño. Un \"sí\" sin ✔ en ¿Real? puede ser pura casualidad (en cripto, sobre todo).",
          "- **Estado oficial**: regla fijada antes de ver los datos, a 20 días. Descubrir: 2005-2017 en acciones y 2018-2022 en cripto. Confirmar: 2018-2026 y 2023-2026.",
          "",
          "## Resumen", ""]
    tabla = ["| Patrón | Acciones | Acciones (solo ETFs) | Cripto |", "|---|---|---|---|"]
    for cod in CODIGOS:
        ga = libro["patrones"][cod]["grupos"]
        tabla.append(f"| {cod} {NOMBRES[cod]} | {ga['acciones']['estado_oficial']} | {ga['acciones'].get('estado_oficial_solo_etf', '—')} | {ga['cripto']['estado_oficial']} |")
    md += tabla + [""]
    for cod in CODIGOS:
        p = libro["patrones"][cod]
        md += [f"## {cod} · {p['nombre']}", "", p["definicion"], "",
               f"- Regla exacta: `{p['regla_exacta']}` ({p['cuenta_como_evento']}).", ""]
        for grupo in ("acciones", "cripto"):
            g = p["grupos"][grupo]
            md += [f"**{grupo.capitalize()}** — {VEREDICTO[g['estado_oficial']]}", ""]
            cab = "| Plazo | Veces | Exceso | Sube (normal) | t | ¿Real? |" + (" ETFs |" if grupo == "acciones" else "") + " Costos |"
            md += [cab, "|" + "---|" * (cab.count("|") - 1)]
            for h, x in g["plazos"].items():
                fila = (f"| {h} días | {x['n']} | {pc(x['exceso_periodo'], 2)} | {x['pct_pos'] * 100:.0f}% ({x['base_pct_pos'] * 100:.0f}%) | "
                        f"{'—' if x['t'] is None else f'{x[chr(116)]:.1f}'} | {'✔' if x['filtro_q_mitades'] else '—'} |")
                if grupo == "acciones":
                    fila += f" {x['sostiene_etf']} |"
                fila += f" {x['supera_costos']} |"
                md.append(fila)
            md.append("")
    with open(os.path.join(LIBRO, "libro.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    log(f"libro: {os.path.join(LIBRO, 'libro.json')} y libro.md")
    return libro


if __name__ == "__main__":
    main()
