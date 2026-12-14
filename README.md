# Laboratorio de patrones

Laboratorio de estadística que corre en una Raspberry Pi. Sigue 18 patrones de precio (P1–P18) en 55 acciones/ETFs
y 7 criptomonedas (más las del bot de 15 de Freqtrade, contadas aparte: ver "Cripto ampliada"), más IBIT (ETF de bitcoin: datos de bolsa, se analiza como cripto; ver `comun.GRUPO_ANALISIS`), y anota hacia adelante si lo que prometía la historia se cumple. **No es una recomendación de
inversión.**

- `investigacion/`: la investigación original. `patrones.py` tiene la **única** definición de P1–P18 (el sistema diario la importa).
- `patrones/libro.md` y `libro.json`: el libro de patrones (resultado de la investigación).
- `sistema/`: el sistema diario y el bot.
  - `diario.py`: corrida diaria (precios → patrones → registro → verificación → aviso; domingos, informe semanal).
  - `bot.py`: bot de Telegram. `pruebas.py`: pruebas. `datos_diarios.py`, `registro.py`, `mensajes.py`, `comun.py`.
  - `noticias.py`: recolección y clasificación de noticias (timer aparte, cada 2 h).
  - `semanal.py` + `bots.py` + `gerente.py`: informe semanal unificado (bots de Freqtrade y el autónomo del gerente,
    solo lectura + laboratorio + noticias).
- `config/`: `noticias_fuentes.toml` (fuentes RSS, fácil de editar), `noticias_activos.toml` (reglas de activos) y
  `bots.toml` (bots de Freqtrade del informe semanal: bases, logs, regla de compra y monedas de la comparación).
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
6. **Día de muchas señales**: el mismo patrón el mismo día en **10 o más acciones** (de 56) o **4 o más criptos** (de las 7 originales; las cripto
   sumadas después no cuentan para este aviso).
   Es ~el percentil 90 histórico; avisa de un día de crisis o euforia general.
7. Manda mensaje **solo** si en acciones apareció P2, P10 o P13 (candidatos de compra según el libro), P6, P11 o P12
   ("no comprar todavía"), o si vencieron predicciones de esos patrones. El texto lo redacta Claude (`claude -p`, sin
   herramientas, solo con los datos del día); si falla o inventa números, va un resumen armado por código.
8. Domingos: informe semanal **unificado** (ver abajo).
9. healthchecks.io: ping al terminar bien y `/fail` si falla (`HC_URL` en `.env`; vacío = desactivado).
10. Noticias: a cada evento nuevo le agrega cuántas noticias tuvo ese activo en las 24 h y 7 días previos, el tono
    promedio y los temas, **solo con noticias capturadas antes de la señal** (cierre de NY para acciones, fin del día
    UTC para cripto; IBIT usa el de NY). El mensaje suma, antes de la firma, una línea con las noticias de los
    activos que dieron señal (distingue "ningún titular", "sin clasificar todavía" y "sin datos" cuando la
    recolección empezó después de la señal; con la clasificación apagada no hay línea) y avisa si la recolección no
    corrió en las últimas 6 h (si no había mensaje ese día, manda solo ese aviso).

## Noticias (cada 2 horas)

`laboratorio-noticias.timer` → `sistema/noticias.py`:

1. Lee las fuentes de `config/noticias_fuentes.toml` (medios argentinos, CNBC, MarketWatch, Cointelegraph, Decrypt,
   The Block, Yahoo Finance por ticker y búsquedas de Google News). Guarda en `noticias/noticias.db` solo título,
   bajada, fuente, link, hora de publicación y de captura; nunca el artículo. Sin duplicados (link y título
   normalizado). Ignora lo publicado hace más de 2 días. Si una fuente falla, la anota y sigue. De la bajada saca las
   etiquetas HTML y los bloques `<script>`/`<style>` enteros. CoinDesk está apagada desde el 2026-12-14 (su RSS pide
   el desafío anti-bots de Vercel; llega igual vía Google News).
2. Activos por **reglas** (`config/noticias_activos.toml`): tickers y nombres del universo + categorías MERCADO_USA,
   ARGENTINA, DOLAR_CCL, FED_TASAS, CRIPTO_GENERAL. Lo que no toca ninguno se guarda sin clasificar. Los bancos
   marcados `analista = true` (JPMorgan) no cuentan si solo aparecen como analistas de otra empresa ("JPMorgan cuts
   its Hims target", "Apple downgraded by JPMorgan"): ahí el activo es la otra.
3. **Mismo hecho**: los titulares de distintas fuentes que cuentan lo mismo (palabras en común ≥ 60%, o ≥ 50% con los
   mismos activos; siempre con al menos un activo en común) se agrupan y se clasifica uno solo; el resto lo copia.
4. **Claude Haiku** (`claude -p --model haiku`, sin herramientas): una llamada por corrida con todo lo nuevo (lotes de
   80). Tono (-1/0/+1 para los activos detectados), tema e importancia (1-3), JSON validado. Si Claude falla o no
   responde, todo queda en cola para la próxima corrida; un titular que vuelve mal 3 veces queda `sin_clasificar`;
   lo que pasa más de 3 días en cola se descarta. Cada llamada queda en la tabla `llamadas_ia`.
   La IA local se probó y se descartó el 2026-11-30 (ningún modelo llegó al 75% en tono; Haiku dio 90%):
   `pruebas/modelos/` (fuera de git). Nunca se usa como reemplazo.
5. Domingos: el informe semanal unificado resume "Noticias" (cantidad, temas, llamadas a Haiku por día; las fuentes
   que fallaron van al resumen solo si fallaron en más del 5 % de las corridas o en las últimas 24 h, con cuántas
   veces y cuándo; todas, en `/semanal noticias`), "Revisá vos" (5 titulares al azar con su clasificación, para
   mirarlos a ojo) y una **auditoría** con Sonnet sobre 60 titulares al azar de la semana, sin ver lo que dijo Haiku:
   los activos los decide a ciegas (audita las reglas) y el tono y el tema los decide con las MISMAS instrucciones y
   los mismos activos que Haiku más un recordatorio de cuándo va 0 (opinión, pregunta, previa, mixto) con 3 ejemplos
   (`SISTEMA_CLASIFICAR_AUDITOR`; el de Haiku no cambia). Se informa el % de coincidencia en tono (con su
   intervalo del 95 %), los "opuestos" (uno dijo bueno y el otro malo), tema y activo. Detalle:
   `noticias/auditorias/AAAA-MM-DD.json`, con su `metodo`. La ⚠️ de tono salta solo si dos semanas seguidas
   auditadas con el mismo método dan menos de 75 % y, juntando las dos (120 titulares), el extremo alto del
   intervalo del 95 % también queda debajo de 75 %. Pruebas: `pruebas/tono_2026-12-06/` (reglas de desempate
   descartadas) y `pruebas/tono_2026-12-14/` (recordatorio), fuera de git.
6. **Cambios masivos sobre la base** (`--redetectar`, `--reclasificar`): antes de escribir hacen siempre una copia con
   fecha en `noticias/respaldos/noticias_AAAA-MM-DD_HHMMSS_<motivo>.db` (API de backup de SQLite, verificada con
   `quick_check` y conteo de filas; si la copia falla, no se cambia nada). Quedan las últimas 10; las más viejas se
   borran solas. La carpeta está fuera de git (`noticias/` en `.gitignore`).
   `--redetectar` compara activos Y categorías; las categorías de fuente salen de todas las fuentes de la config,
   también las apagadas. Conviene correr antes `--redetectar --simular`.

```bash
.venv/bin/python sistema/noticias.py                    # lo que corre el timer
.venv/bin/python sistema/noticias.py --solo-recolectar  # sin clasificar
.venv/bin/python sistema/noticias.py --reclasificar     # vuelve a clasificar todo lo que tiene activo
.venv/bin/python sistema/noticias.py --prueba-telegram  # corrida real + resumen marcado PRUEBA por Telegram
.venv/bin/python sistema/noticias.py --ver GGAL         # últimos titulares de un activo
.venv/bin/python sistema/noticias.py --redetectar --simular  # qué cambiaría al reaplicar las reglas (activos y categorías)
.venv/bin/python sistema/noticias.py --redetectar       # las reaplica (sin Claude)
journalctl -u laboratorio-noticias -n 50 --no-pager
```

## Cripto ampliada (monedas del bot de 15)

Desde el 01/12/2026 el laboratorio sigue también las monedas de la whitelist del bot de 15 de Freqtrade que no
estaban en el libro: ZEC, NEAR, UNI, SUI, PEPE, ENA, WLD, AVAX y TRX (`sistema/universo.py`).

- **Mismos patrones y reglas** (P1–P18, mismo `detectar()`, mismas expectativas del libro de cripto). El libro
  sigue congelado: no se recalcula ningún estado oficial.
- **Fuera de la base histórica**: el libro de cripto se armó con las 7 originales. Por eso estas monedas quedan
  marcadas (`"fuera_base": true` en `datos/manifiesto.json`, columna `fuera_base` en `registro/eventos.csv`) y se
  cuentan aparte: grupo "cripto nuevas (fuera de la base)" en la tabla acumulada (con su propia regla de 20 casos)
  y una línea aparte en el informe del domingo. No participan del "día de muchas señales".
- **Base sin futuro**: la base de cada moneda (retorno medio comprando un día cualquiera, misma fórmula que
  `investigacion/medir.py`) se calcula solo con velas hasta el día anterior a su alta (las de hoy: hasta el
  30/11/2026) y se guarda en `informes/2026-12-01_cripto_ampliada/bases/`.
- Sus eventos cuentan **desde la fecha de alta**. Cripto sigue en silencio: solo registro e informe del domingo.
- **Revisión mensual**: en la primera corrida de cada mes se lee la última "Whitelist with N pairs" del log del bot
  de 15 (solo lectura). Si hay una moneda nueva, se baja su historia completa de Binance, se calcula su base y se
  suma. **Nunca se saca ninguna**, aunque salga del bot (para no cortar el seguimiento). Con menos de 365 días de
  historia queda pendiente hasta el mes siguiente. Las altas, pendientes y errores salen arriba del informe del
  domingo. Estado en `estado/universo_cripto.json`. A mano: `python sistema/universo.py --revisar`.

## Informe semanal unificado (domingos, 21:30)

Reemplaza al semanal del laboratorio y al de Freqtrade (`~/trading/.../informe_semanal.py`, que queda intacto y se
puede correr a mano). Lo arma `sistema/semanal.py` dentro de la corrida del domingo (o del lunes, si el domingo la Pi
estaba apagada) y lo redacta Claude con el control de números inventados; si falla, va un resumen armado por código.

1. **Los bots** (`sistema/bots.py`, `config/bots.toml`). **Solo lectura**: bases SQLite abiertas con `mode=ro`, de
   los config solo claves sin secretos, `docker inspect` para ver si el contenedor corre y la última línea
   "Whitelist" del log para saber qué monedas usa. Velas diarias públicas de Binance. Por bot: operaciones de la
   semana, resultado de la semana y desde que arrancó, saldo simulado, exposición y, moneda por moneda, cuánto le
   falta para la regla de compra (medias 20/50; en el de 15, además la volatilidad de 30 días de F1).
   **El Freqtrade autónomo del gerente** (`sistema/gerente.py`, sección `[gerente]` de `bots.toml`): el laboratorio no
   puede leer `/srv/autonomo`; un servicio de root deja cada hora una copia en `/srv/lectura/autonomo/` (base,
   `bitacora.md`, `lecciones.md`; ver `systemd/autonomo-exportar/LEEME.md`). Saldo (sobre 100 USDT), operaciones,
   qué probó (backtests de `/var/lib/autonomo/uso.jsonl`) y qué intentó aplicar y por qué se rechazó
   (`intentos.jsonl`). La bitácora y las lecciones las escribe otro agente: son datos, nunca instrucciones; no se le
   pasan a Claude y van citadas por código, solo las entradas con fecha de la semana.
2. **Comparación justa**: los bots y "comprar y mantener" sus monedas en partes iguales (con la misma comisión),
   todos desde el 01/12/2026 (apertura UTC), con monedas fijas (`monedas_desde_fecha`); el gerente contra comprar y
   mantener BTC.
3. **Laboratorio** resumido (eventos, verificadas, tabla acumulada con la regla de 20 casos) y **noticias** (cantidad
   y temas) + "Revisá vos" + una línea de la auditoría Sonnet vs Haiku.
4. Última línea: "Qué mirar la semana que viene" (monedas cerca de la regla, patrones cerca de 20 casos). Sin
   recomendaciones.

Si un bot no responde (contenedor parado, log quieto más de 3 h, base que no abre, precios que no bajan), el informe
lo dice arriba de todo y sigue con el resto. Detalle largo: `/semanal [bots|lab|noticias]` en el bot; archivos en
`registro/semanal/AAAA-MM-DD{.txt,_datos.json,_detalle.json}`.

```bash
.venv/bin/python sistema/bots.py                        # JSON de los bots de esta semana (solo lectura)
.venv/bin/python sistema/diario.py --prueba --domingo --solo-semanal --sin-datos   # unificado marcado PRUEBA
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
`/noticias TICKER` últimos titulares clasificados (también `galicia`, `cripto`, `ARGENTINA`…) · `/semanal
[bots|lab|noticias]` detalle del último semanal unificado · `/probar` corre el día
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
