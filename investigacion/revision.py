"""Revisión 1: clasificación original (descubrir/confirmar), control de supervivencia con ETFs y costos.
Lee eventos.parquet (no recalcula patrones ni baja datos) y escribe en el informe:
resumen.csv (con columnas nuevas), resumen_etf.csv, clasificacion.csv, clasificacion_etf.csv."""
import os
import sys

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import analisis as A  # noqa: E402

SALIDA = os.path.expanduser("~/laboratorio/informes/2026-11-30_base")


def main(log=print):
    ev = pd.read_parquet(os.path.join(SALIDA, "eventos.parquet"))
    res = A.resumir(ev)
    ev_etf = ev[(ev.grupo == "acciones") & ev.activo.isin(A.ETFS)]
    res_etf = A.resumir(ev_etf)              # familia BH propia (72 pruebas)
    clas = A.clasificar(ev)
    clas_etf = A.clasificar(ev_etf)

    # ¿se sostiene en ETFs? (solo acciones)
    idx_etf = res_etf.set_index(["patron", "plazo"])
    res["sostiene_etf"] = [
        A.sostiene_etf(r, idx_etf.loc[(r.patron, r.plazo)] if (r.patron, r.plazo) in idx_etf.index else None)
        if r.grupo == "acciones" else "n/a (cripto)" for _, r in res.iterrows()]

    # comparación de clasificaciones: oficial (20d) vs filtro q+mitades (20d y cualquier plazo)
    f20 = res[res.plazo == A.PLAZO_CLASIF].set_index(["grupo", "patron"])["filtro_q_mitades"]
    fany = res.groupby(["grupo", "patron"])["filtro_q_mitades"].any()
    clas["filtro_q_mitades_20d"] = [bool(f20.get((r.grupo, r.patron), False)) for r in clas.itertuples()]
    clas["filtro_q_mitades_algun_plazo"] = [bool(fany.get((r.grupo, r.patron), False)) for r in clas.itertuples()]
    clas["difieren_20d"] = (clas.estado_oficial == "prometedor") != clas.filtro_q_mitades_20d
    clas["difieren_algun_plazo"] = (clas.estado_oficial == "prometedor") != clas.filtro_q_mitades_algun_plazo
    est_etf = clas_etf.set_index("patron")["estado_oficial"]
    clas["estado_oficial_solo_etf"] = [est_etf.get(r.patron, "—") if r.grupo == "acciones" else "n/a"
                                       for r in clas.itertuples()]

    res.to_csv(os.path.join(SALIDA, "resumen.csv"), index=False, float_format="%.5f")
    res_etf.to_csv(os.path.join(SALIDA, "resumen_etf.csv"), index=False, float_format="%.5f")
    clas.to_csv(os.path.join(SALIDA, "clasificacion.csv"), index=False, float_format="%.5f")
    clas_etf.to_csv(os.path.join(SALIDA, "clasificacion_etf.csv"), index=False, float_format="%.5f")
    log(f"revisión: oficial {clas.estado_oficial.value_counts().to_dict()}, "
        f"filtro q+mitades {int(res.filtro_q_mitades.sum())} filas, ETFs {len(ev_etf)} eventos")
    return res, res_etf, clas, clas_etf


if __name__ == "__main__":
    main()
