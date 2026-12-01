# Pendientes para la revisión mensual

Cosas decididas que quedan para mirar con más datos. No cambian nada hasta que se revisen.

## Próxima revisión (anotado el 2026-11-30)

1. **GLD (ETF de oro) en el grupo acciones.** No es una acción, pero está en el universo de acciones y en el control
   de ETFs (supervivencia). Sacarlo solo cambia P3, que no genera avisos: en acciones pasaría de dudoso a
   descartado, y en el control de ETFs de descartado a dudoso. Decisión del 2026-11-30: **queda como está; el libro sigue
   congelado.** Revisar si conviene tratarlo como IBIT (`comun.GRUPO_ANALISIS`) o sacarlo del control de ETFs.
2. **Reglas de activos de las noticias** (`config/noticias_activos.toml`). En la primera auditoría (2026-11-30, 30
   titulares al azar) coincidían con Sonnet en el activo un **57% exacto** (80% con al menos uno en común). Con los 40
   de referencia daban 80% exacto. Mirar los desacuerdos en `noticias/auditorias/` y en la sección "Revisá vos" del
   informe semanal: palabras demasiado amplias ("stocks", "nasdaq", "galicia", "oro"), categorías que sobran y
   activos que faltan.
