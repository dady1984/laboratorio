# Laboratorio de patrones

Laboratorio de estadística que corre en una Raspberry Pi. Sigue 18 patrones de precio (P1–P18) en 55 acciones/ETFs
y 7 criptomonedas, más IBIT (ETF de bitcoin: datos de bolsa, se analiza como cripto; ver `comun.GRUPO_ANALISIS`), y anota hacia adelante si lo que prometía la historia se cumple. **No es una recomendación de
inversión.**

- `investigacion/`: la investigación original. `patrones.py` tiene la **única** definición de P1–P18 (el sistema diario la importa).
- `patrones/libro.md` y `libro.json`: el libro de patrones (resultado de la investigación).
- `sistema/`: el sistema diario y el bot.
  - `diario.py`: corrida diaria (precios → patrones → registro → verificación → aviso; domingos, informe semanal).
  - `bot.py`: bot de Telegram. `pruebas.py`: pruebas. `datos_diarios.py`, `registro.py`, `mensajes.py`, `comun.py`.
  - `noticias.py`: recolección y clasificación de noticias (timer aparte, cada 2 h).
- `config/`: `noticias_fuentes.toml` (fuentes RSS, fácil de editar) y `noticias_activos.toml` (reglas de activos).
- `PENDIENTES.md`: lo que queda anotado para la revisión mensual.
- `systemd/`: timers y servicios.
- Fuera de git: `.env`, `datos/`, `informes/`, `estado/` (lock, estado del bot, update.log), `noticias/` (base SQLite
  y auditorías semanales), y:
  - `registro/`: **solo** el registro real hacia adelante, desde el **30/11/2026** (`registro/inicio.json`).
  - `pruebas/`: salidas de `--prueba` y simulaciones. Una simulación usa datos históricos (dentro de la muestra):
    va marcada "SIMULACIÓN… no cuenta como resultado" y nunca se mezcla con el registro real.

## Qué hace cada día (21:30, hora argentina)

1. Actualiza precios: cripto todos los días (solo velas cerradas), acciones solo si hubo rueda. Si un activo falla, lo anota y sigue.
2. Detecta P1–P18 en el último día cerrado de cada activo (si la Pi estuvo apagada, se pone al día), con la misma regla de "una vez por episodio".
3. Registra cada evento con lo que espera el libro a 5/10/20/60 ruedas. La entrada es el cierre del día siguiente.
4. Verifica las predicciones vencidas: retorno real, exceso contra la base del activo y si acertó el signo.
5. El acumulado cuenta hacia adelante desde el 30/11/2026 y no compara contra lo prometido hasta tener 20 casos verificados.
6. **Día de muchas señales**: el mismo patrón el mismo día en **10 o más acciones** (de 56) o **4 o más criptos** (de 7).
   Es ~el percentil 90 histórico; avisa de un día de crisis o euforia general.
7. Manda mensaje **solo** si en acciones apareció P2, P10 o P13 (candidatos de compra según el libro), P6, P11 o P12
   ("no comprar todavía"), o si vencieron predicciones de esos patrones. El texto lo redacta Claude (`claude -p`, sin
   herramientas, solo con los datos del día); si falla o inventa números, va un resumen armado por código.
8. Domingos: informe semanal con la tabla acumulada de aciertos (y cuántos casos lleva cada patrón).
9. healthchecks.io: ping al terminar bien y `/fail` si falla (`HC_URL` en `.env`; vacío = desactivado).
10. Noticias: a cada evento nuevo le agrega cuántas noticias tuvo ese activo en las 24 h y 7 días previos, el tono
    promedio y los temas, **solo con noticias capturadas antes de la señal** (cierre de NY para acciones, fin del día
    UTC para cripto; IBIT usa el de NY). El mensaje suma, antes de la firma, una línea con las noticias de los
    activos que dieron señal (distingue "ningún titular", "sin clasificar todavía" y "sin datos" cuando la
    recolección empezó después de la señal; con la clasificación apagada no hay línea) y avisa si la recolección no
    corrió en las últimas 6 h (si no había mensaje ese día, manda solo ese aviso).

## Noticias (cada 2 horas)

`laboratorio-noticias.timer` → `sistema/noticias.py`:

1. Lee las fuentes de `config/noticias_fuentes.toml` (medios argentinos, CNBC, MarketWatch, CoinDesk, Cointelegraph,
   Decrypt, Yahoo Finance por ticker y búsquedas de Google News). Guarda en `noticias/noticias.db` solo título,
   bajada, fuente, link, hora de publicación y de captura; nunca el artículo. Sin duplicados (link y título
   normalizado). Ignora lo publicado hace más de 2 días. Si una fuente falla, la anota y sigue.
2. Activos por **reglas** (`config/noticias_activos.toml`): tickers y nombres del universo + categorías MERCADO_USA,
   ARGENTINA, DOLAR_CCL, FED_TASAS, CRIPTO_GENERAL. Lo que no toca ninguno se guarda sin clasificar.
3. **Mismo hecho**: los titulares de distintas fuentes que cuentan lo mismo (palabras en común ≥ 60%, o ≥ 50% con los
   mismos activos; siempre con al menos un activo en común) se agrupan y se clasifica uno solo; el resto lo copia.
4. **Claude Haiku** (`claude -p --model haiku`, sin herramientas): una llamada por corrida con todo lo nuevo (lotes de
   80). Tono (-1/0/+1 para los activos detectados), tema e importancia (1-3), JSON validado. Si Claude falla o no
   responde, todo queda en cola para la próxima corrida; un titular que vuelve mal 3 veces queda `sin_clasificar`;
   lo que pasa más de 3 días en cola se descarta. Cada llamada queda en la tabla `llamadas_ia`.
   La IA local se probó y se descartó el 2026-11-30 (ningún modelo llegó al 75% en tono; Haiku dio 90%):
   `pruebas/modelos/` (fuera de git). Nunca se usa como reemplazo.
5. Domingos: el informe semanal suma "Noticias" (cantidad, fuentes que fallaron, temas, llamadas a Haiku por día),
   "Revisá vos" (5 titulares al azar con su clasificación, para mirarlos a ojo) y
   una **auditoría**: Sonnet clasifica 30 titulares al azar de la semana sin ver lo que dijo Haiku; se informa el %
   de coincidencia en tono, tema y activo (este lo deciden las reglas). Detalle: `noticias/auditorias/AAAA-MM-DD.json`.

```bash
.venv/bin/python sistema/noticias.py                    # lo que corre el timer
.venv/bin/python sistema/noticias.py --solo-recolectar  # sin clasificar
.venv/bin/python sistema/noticias.py --reclasificar     # vuelve a clasificar todo lo que tiene activo
.venv/bin/python sistema/noticias.py --prueba-telegram  # corrida real + resumen marcado PRUEBA por Telegram
.venv/bin/python sistema/noticias.py --ver GGAL         # últimos titulares de un activo
journalctl -u laboratorio-noticias -n 50 --no-pager
```

## Instalación

```bash
cd ~/laboratorio
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
# .env (no se sube): TELEGRAM_TOKEN=…  TELEGRAM_CHAT_ID=…  HC_URL=https://hc-ping.com/…
.venv/bin/python sistema/pruebas.py          # 30 fechas al azar contra la investigación
sudo cp systemd/laboratorio-diario.service systemd/laboratorio-diario.timer systemd/laboratorio-bot.service \
        systemd/laboratorio-noticias.service systemd/laboratorio-noticias.timer /etc/systemd/system/
sudo install -m 440 systemd/sudoers-laboratorio /etc/sudoers.d/laboratorio
sudo systemctl daemon-reload
sudo systemctl enable --now laboratorio-diario.timer laboratorio-noticias.timer laboratorio-bot.service
```

## Comandos

Telegram: `/hoy` último resumen · `/libro` resumen del libro · `/registro` aciertos acumulados ·
`/noticias TICKER` últimos titulares clasificados (también `galicia`, `cripto`, `ARGENTINA`…) · `/probar` corre el día
actual en modo prueba (mensaje marcado PRUEBA; `/probar domingo` agrega el semanal) · `/estado` · `/actualizar`
(`git pull --ff-only` de origin main + pruebas) · `/revertir` (vuelve a la versión anterior) · `/reiniciar`.

Terminal:

```bash
.venv/bin/python sistema/diario.py --prueba [--domingo] [--sin-claude] [--no-enviar]   # no toca el registro
systemctl list-timers laboratorio-diario.timer
journalctl -u laboratorio-diario -n 50 --no-pager
journalctl -u laboratorio-bot -n 50 --no-pager
sudo systemctl start laboratorio-diario.service      # correr la corrida real ahora
```
