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
    fallas = fechas_al_azar(3 if rapido else 30)
    print("OK: todas las pruebas pasaron" if not fallas else "FALLARON pruebas")
    return 1 if fallas else 0


if __name__ == "__main__":
    sys.exit(main())
