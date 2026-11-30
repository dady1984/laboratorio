# Laboratorio de patrones

Laboratorio de estadística que corre en una Raspberry Pi. Sigue 18 patrones de precio (P1–P18) en 56 acciones/ETFs
y 7 criptomonedas, y anota hacia adelante si lo que prometía la historia se cumple. **No es una recomendación de
inversión.**

- `investigacion/`: la investigación original. `patrones.py` tiene la **única** definición de P1–P18 (el sistema diario la importa).
- `patrones/libro.md` y `libro.json`: el libro de patrones (resultado de la investigación).
- `sistema/`: el sistema diario y el bot.
  - `diario.py`: corrida diaria (precios → patrones → registro → verificación → aviso; domingos, informe semanal).
  - `bot.py`: bot de Telegram. `pruebas.py`: pruebas. `datos_diarios.py`, `registro.py`, `mensajes.py`, `comun.py`.
- `systemd/`: timer y servicios.
- Fuera de git: `.env`, `datos/`, `informes/`, `estado/` (lock, estado del bot, update.log), y:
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

## Instalación

```bash
cd ~/laboratorio
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
# .env (no se sube): TELEGRAM_TOKEN=…  TELEGRAM_CHAT_ID=…  HC_URL=https://hc-ping.com/…
.venv/bin/python sistema/pruebas.py          # 30 fechas al azar contra la investigación
sudo cp systemd/laboratorio-diario.service systemd/laboratorio-diario.timer systemd/laboratorio-bot.service /etc/systemd/system/
sudo install -m 440 systemd/sudoers-laboratorio /etc/sudoers.d/laboratorio
sudo systemctl daemon-reload
sudo systemctl enable --now laboratorio-diario.timer laboratorio-bot.service
```

## Comandos

Telegram: `/hoy` último resumen · `/libro` resumen del libro · `/registro` aciertos acumulados · `/probar` corre el día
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
