"""Pequeño estado persistente del bot (latido, motivo del último reinicio, versión anterior).

Se guarda en registro/estado_bot.json (registro/ no se sube a GitHub). Igual que en partes-bot.
"""
import json
import os
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUTA = os.path.join(BASE, 'registro', 'estado_bot.json')


def leer():
    try:
        with open(RUTA, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def guardar(**cambios):
    """Actualiza claves del estado. Un valor None borra la clave."""
    est = leer()
    for k, v in cambios.items():
        if v is None:
            est.pop(k, None)
        else:
            est[k] = v
    os.makedirs(os.path.dirname(RUTA), exist_ok=True)
    tmp = RUTA + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(est, f)
    os.replace(tmp, RUTA)


def latido():
    guardar(last_alive=time.time())


def motivo_reinicio(que, **extra):
    """Anota por qué se va a reiniciar: 'update' | 'revert' | 'bot' | 'pi'."""
    guardar(motivo={'what': que, 'ts': time.time(), **extra})


def tomar_motivo(max_edad=900):
    """Devuelve (y borra) el motivo del último reinicio si es reciente."""
    m = leer().get('motivo')
    guardar(motivo=None)
    if m and time.time() - m.get('ts', 0) < max_edad:
        return m
    return None
