# Copia de solo lectura del Freqtrade autónomo (para el informe semanal)

El laboratorio (usuario `david`) no puede leer `/srv/autonomo` ni `/home/gerente`, y está bien que siga así. Este
servicio de root copia cada hora a `/srv/lectura/autonomo/` lo único que el informe necesita:

| Archivo | De dónde | Cómo |
|---|---|---|
| `tradesv3_autonomo.sqlite` | `/srv/autonomo/user_data/` | copia sin seguir enlaces + backup de sqlite (nunca abre la original) |
| `bitacora.md`, `lecciones.md` | `/home/gerente/autonomo/` | leídos **como el usuario gerente** (máx. 2 MB) |
| `exportado.json` | — | hora de la copia, tamaños, errores y `"base"`: `copiada`, `todavía no existe` o `error` |

Si la base todavía no existe (el gerente no aplicó ninguna estrategia), no es un error: queda `"base": "todavía no
existe"`, sale con 0 y el informe muestra "sin estrategia aplicada todavía". Cualquier otro error sale con 1.

No escribe nada en `/srv/autonomo` ni en `/home/gerente`; systemd solo le deja escribir en `/srv/lectura/autonomo` y
no tiene red. No se suma `david` al grupo `autonomo-lee`.

## Instalar (en este orden)

```bash
# 0. (mirar) que el gerente no pueda escribir en las carpetas de donde se copia la base
sudo stat -c '%U:%G %a %n' /srv/autonomo /srv/autonomo/user_data /srv/autonomo/user_data/tradesv3_autonomo.sqlite

# 1. el programa y las unidades (dueño root)
sudo install -o root -g root -m 0755 ~/laboratorio/systemd/autonomo-exportar/autonomo-exportar-lectura /usr/local/sbin/autonomo-exportar-lectura
sudo install -o root -g root -m 0644 ~/laboratorio/systemd/autonomo-exportar/autonomo-exportar.service /etc/systemd/system/
sudo install -o root -g root -m 0644 ~/laboratorio/systemd/autonomo-exportar/autonomo-exportar.timer /etc/systemd/system/

# 2. la carpeta de destino (tiene que existir antes de arrancar: ReadWritePaths)
sudo install -d -o root -g root -m 0755 /srv/lectura/autonomo

# 3. una corrida a mano y ver qué hizo
sudo systemctl daemon-reload
sudo systemctl start autonomo-exportar.service
systemctl status autonomo-exportar.service --no-pager
journalctl -u autonomo-exportar -n 20 --no-pager
ls -la /srv/lectura/autonomo && cat /srv/lectura/autonomo/exportado.json

# 4. si salió bien ("errores": []), dejarlo cada hora
sudo systemctl enable --now autonomo-exportar.timer
systemctl list-timers autonomo-exportar.timer --no-pager
```

En el paso 0, `/srv/autonomo` y `user_data` no tendrían que ser escribibles por `gerente` (dueño root, o un grupo
que no sea del gerente, sin permiso de escritura para él). Si lo fueran, avisame antes de seguir.

Probarlo desde el laboratorio: `.venv/bin/python sistema/bots.py | less` (bloque "Freqtrade autónomo").

## Sacarlo

```bash
sudo systemctl disable --now autonomo-exportar.timer
sudo rm /etc/systemd/system/autonomo-exportar.{service,timer} /usr/local/sbin/autonomo-exportar-lectura
sudo systemctl daemon-reload
sudo rm -r /srv/lectura/autonomo
```
