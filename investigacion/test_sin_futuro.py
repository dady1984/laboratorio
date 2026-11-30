"""Test: las señales del día t no cambian si se borran los datos posteriores a t (sin mirar al futuro).
Uso: ~/laboratorio/.venv/bin/python test_sin_futuro.py"""
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from patrones import detectar  # noqa: E402

DATOS = os.path.expanduser("~/laboratorio/datos")
CASOS = [("cripto", "BTC", 365), ("cripto", "DOGE", 365), ("acciones", "SPY", 252), ("acciones", "TSLA", 252)]


def main():
    rng = np.random.default_rng(0)
    fallas = 0
    for carpeta, tk, anio in CASOS:
        df = pd.read_parquet(os.path.join(DATOS, carpeta, f"{tk}.parquet"))
        full = detectar(df, anio)
        cortes = rng.integers(anio + 210, len(df) - 1, size=25)
        for k in cortes:
            corto = detectar(df.iloc[: k + 1], anio)
            if not corto.iloc[-1].equals(full.iloc[k]):
                fallas += 1
                print(f"FALLA {tk} {df.index[k].date()}")
        print(f"{tk}: 25 cortes revisados; eventos totales {int(full.values.sum())}")
    print("OK sin mirar al futuro" if fallas == 0 else f"{fallas} FALLAS")
    sys.exit(1 if fallas else 0)


if __name__ == "__main__":
    main()
