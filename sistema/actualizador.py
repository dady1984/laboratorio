"""Actualización del laboratorio desde GitHub (la usa /actualizar de Telegram). Igual que en partes-bot, salvo:
- /actualizar hace `git pull --ff-only origin main` (no pisa cambios locales: si hay, falla y avisa).
- /revertir vuelve a la versión guardada antes del último /actualizar o, si no hay, al commit anterior (HEAD~1).
Después de aplicar se corren las pruebas rápidas; si fallan, se vuelve a la versión anterior.
"""
import os
import subprocess
import sys
from datetime import datetime

import estado_bot

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))     # ~/laboratorio (raíz del repo)
LOG = os.path.join(BASE, 'registro', 'update.log')
SERVICIO = 'laboratorio-bot'


def _git(*args, timeout=90):
    return subprocess.run(['git', '-C', BASE, *args], capture_output=True, text=True, timeout=timeout)


def version():
    h = _git('rev-parse', '--short', 'HEAD', timeout=10).stdout.strip()
    s = _git('log', '-1', '--format=%s', timeout=10).stdout.strip()
    return f'{h} · {s}' if h else 'desconocida'


def revisar():
    """(version_actual, [commits nuevos]) o lanza RuntimeError si no se pudo consultar GitHub."""
    r = _git('fetch', '-q', 'origin', 'main')
    if r.returncode != 0:
        raise RuntimeError('No pude conectar con GitHub: ' + (r.stderr or '').strip()[-150:])
    nuevos = _git('log', 'HEAD..origin/main', '--format=%h %s', '-n', '8').stdout.strip().splitlines()
    return version(), nuevos


def _registrar(texto):
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG, 'a', encoding='utf-8') as f:
        f.write(f'{datetime.now().strftime("%a %d %b %H:%M:%S %Y")} {texto}\n')


def _requisitos():
    subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', '-r', 'requirements.txt'],
                   cwd=BASE, capture_output=True, text=True, timeout=900)


def _pruebas():
    return subprocess.run([sys.executable, os.path.join(BASE, 'sistema', 'pruebas.py'), '--rapido'],
                          cwd=BASE, capture_output=True, text=True, timeout=600)


def aplicar():
    """git pull --ff-only, requisitos y pruebas. Devuelve (ok, mensaje)."""
    viejo = _git('rev-parse', 'HEAD', timeout=10).stdout.strip()
    r = _git('pull', '--ff-only', '-q', 'origin', 'main', timeout=120)
    if r.returncode != 0:
        return False, 'No pude actualizar (git pull --ff-only): ' + (r.stderr or '').strip()[-200:]
    nuevo = _git('rev-parse', 'HEAD', timeout=10).stdout.strip()
    if viejo == nuevo:
        return True, 'Ya estaba al día.'
    _requisitos()
    t = _pruebas()
    if t.returncode != 0:
        _git('reset', '-q', '--hard', viejo)
        _registrar(f'las pruebas fallaron; se mantiene {viejo[:7]}')
        return False, 'Las pruebas automáticas fallaron con la versión nueva. Se mantiene la anterior.'
    estado_bot.guardar(version_anterior=viejo)
    _registrar(f'actualizado a {nuevo[:7]}')
    return True, f'Actualizado a {version()}'


def reiniciar():
    """Reinicia el servicio. Si funciona, este proceso muere y la función no vuelve."""
    r = subprocess.run(['sudo', '-n', '/usr/bin/systemctl', 'restart', SERVICIO],
                       capture_output=True, text=True, timeout=30)
    return r.returncode == 0, (r.stderr or r.stdout or '').strip()[-200:]


def ultima_actualizacion():
    try:
        with open(LOG, encoding='utf-8') as f:
            lineas = [x.strip() for x in f if x.strip()]
        return lineas[-1] if lineas else None
    except OSError:
        return None


def _objetivo_revertir():
    h = estado_bot.leer().get('version_anterior')
    if h and _git('cat-file', '-e', h, timeout=10).returncode == 0:
        return h
    r = _git('rev-parse', 'HEAD~1', timeout=10)
    return r.stdout.strip() if r.returncode == 0 else None


def version_anterior():
    """(hash corto, mensaje) de la versión a la que se puede volver, o None."""
    h = _objetivo_revertir()
    if not h:
        return None
    return h[:7], _git('log', '-1', '--format=%s', h, timeout=10).stdout.strip()


def revertir():
    """Vuelve a la versión anterior (y deja la actual como 'anterior', para poder volver a avanzar)."""
    ant = _objetivo_revertir()
    if not ant:
        return False, 'No hay una versión anterior.'
    actual = _git('rev-parse', 'HEAD', timeout=10).stdout.strip()
    r = _git('reset', '-q', '--hard', ant)
    if r.returncode != 0:
        return False, 'No pude volver atrás: ' + (r.stderr or '').strip()[-150:]
    _requisitos()
    estado_bot.guardar(version_anterior=actual)
    _registrar(f'revertido a {ant[:7]}')
    return True, f'Restauré la versión {version()}'


def puede_reiniciar_pi():
    r = subprocess.run(['sudo', '-n', '-l', '/usr/bin/systemctl', 'reboot'], capture_output=True, text=True, timeout=10)
    return r.returncode == 0


def reiniciar_pi():
    r = subprocess.run(['sudo', '-n', '/usr/bin/systemctl', 'reboot'], capture_output=True, text=True, timeout=30)
    return r.returncode == 0, (r.stderr or r.stdout or '').strip()[-200:]
