#!/bin/bash
# Lanza (o retoma) la investigación en segundo plano; sobrevive al cierre de la terminal.
# Uso: ~/laboratorio/investigacion/lanzar.sh            (a mano)
#      ~/laboratorio/investigacion/lanzar.sh --reboot   (lo usa el @reboot del crontab)
LAB=/home/david/laboratorio
LOG=$LAB/informes/2026-11-30_base/avance.log
mkdir -p "$(dirname "$LOG")"
cd "$LAB/investigacion" || exit 1
nohup "$LAB/.venv/bin/python" -u correr.py "$@" >> "$LOG" 2>&1 < /dev/null &
echo "Corriendo en segundo plano (pid $!). Avance: tail -f $LOG"
