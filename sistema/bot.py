"""Bot de Telegram del laboratorio (servicio laboratorio-bot). Mismo estilo que partes-bot.

Comandos: /hoy /libro /registro /noticias /semanal /probar /estado /actualizar /revertir /reiniciar /ayuda
Solo responde al chat de TELEGRAM_CHAT_ID (y a ALLOWED_IDS si está definido). Credenciales en ~/laboratorio/.env.
No corre la corrida diaria: eso lo hace el timer laboratorio-diario. /probar lanza diario.py --prueba aparte.
"""
import asyncio
import getpass
import html
import logging
import os
import sys
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from telegram import BotCommand, InlineKeyboardButton as B, InlineKeyboardMarkup as M, Update
from telegram.constants import ParseMode
from telegram.error import BadRequest
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
import actualizador  # noqa: E402
import estado_bot  # noqa: E402
from comun import (AVISAN, AVISO_SIMULACION, BASE, CODIGOS, COMPRA, LIBRO_JSON, MIN_CASOS, NOMBRES,  # noqa: E402
                   REGISTRO, SIMULACION, UMBRAL_MUCHAS, leer_json, pct)

logging.basicConfig(format='%(asctime)s %(levelname)s %(message)s', level=logging.INFO)
logging.getLogger('httpx').setLevel(logging.WARNING)       # si no, loguea las URLs de getUpdates (con el token)
log = logging.getLogger('bot')
TZ = ZoneInfo('America/Buenos_Aires')
INICIO = time.time()
HTML = ParseMode.HTML
PY = sys.executable
TOKEN = os.environ.get('TELEGRAM_TOKEN', '')
ALLOWED = {int(x) for x in (os.environ.get('ALLOWED_IDS', '') + ',' + os.environ.get('TELEGRAM_CHAT_ID', '')).replace(' ', '').split(',')
           if x.lstrip('-').isdigit()}
VOLVER = [B('🏠 Menú', callback_data='m:menu')]
_probando = {'activo': False}

AYUDA = """🧪 <b>Laboratorio de patrones</b>

📅 /hoy  último resumen diario
📚 /libro  resumen del libro de patrones
📏 /registro  aciertos acumulados hacia adelante
📰 /noticias TICKER  últimos titulares clasificados (p. ej. <code>/noticias GGAL</code>, <code>/noticias cripto</code>)
🗓 /semanal  detalle del último informe semanal: <code>/semanal bots</code>, <code>/semanal lab</code>, <code>/semanal noticias</code>
🧪 /probar  corre el día actual en modo prueba (manda el mensaje marcado PRUEBA). <code>/probar domingo</code> agrega el informe semanal unificado
📊 /estado  versión, última corrida y Pi
🔄 /actualizar  baja la última versión desde GitHub
↩️ /revertir  vuelve a la versión anterior
🔁 /reiniciar  reinicia el bot o la Pi

La corrida diaria es a las 21:30 (hora argentina). Solo avisa si en acciones aparece P2, P10 o P13
(candidatos de compra según el libro), P6, P11 o P12 ("no comprar todavía"), o si vencen predicciones de esos
patrones. Los domingos manda el informe semanal unificado (bots de Freqtrade + laboratorio + noticias).
Es un laboratorio de estadística, no una recomendación."""

COMANDOS = [BotCommand('hoy', 'Último resumen diario'), BotCommand('libro', 'Resumen del libro'),
            BotCommand('registro', 'Aciertos acumulados'), BotCommand('noticias', 'Titulares de un activo: /noticias GGAL'),
            BotCommand('semanal', 'Detalle del último informe semanal'),
            BotCommand('probar', 'Correr hoy en modo prueba'),
            BotCommand('estado', 'Estado del laboratorio'), BotCommand('actualizar', 'Actualizar desde GitHub'),
            BotCommand('revertir', 'Volver a la versión anterior'), BotCommand('reiniciar', 'Reiniciar el bot o la Pi'),
            BotCommand('ayuda', 'Ayuda')]


def esc(x):
    return html.escape(str(x), quote=False)


def autorizado(update: Update) -> bool:
    u, c = update.effective_user, update.effective_chat
    return bool((u and u.id in ALLOWED) or (c and c.id in ALLOWED))


def dur(seg):
    seg = int(seg)
    d, r = divmod(seg, 86400)
    h, r = divmod(r, 3600)
    m = r // 60
    return ' '.join(x for x in (f'{d} d' if d else '', f'{h} h' if h else '', f'{m} min') if x)


def uptime_pi():
    try:
        return float(open('/proc/uptime').read().split()[0])
    except (OSError, ValueError):
        return None


def temp_pi():
    try:
        return int(open('/sys/class/thermal/thermal_zone0/temp').read()) / 1000
    except (OSError, ValueError):
        return None


def hora_arg():
    return datetime.now(TZ).strftime('%d/%m %H:%M')


def trozos(texto, largo=3900):
    out, actual = [], ''
    for linea in texto.split('\n'):
        if len(actual) + len(linea) + 1 > largo:
            out.append(actual)
            actual = ''
        actual += linea + '\n'
    return out + ([actual] if actual.strip() else [])


async def enviar(update, texto, html_ok=True, **kw):
    for p in trozos(texto):
        await update.effective_message.reply_text(p, parse_mode=HTML if html_ok else None,
                                                  disable_web_page_preview=True, **kw)


# ------------------------------------------------------------------ textos
def texto_hoy():
    u = leer_json(os.path.join(REGISTRO, 'ultimo.json'))
    if not u:
        return 'Todavía no hubo ninguna corrida diaria. La primera es a las 21:30.'
    cab = f"📅 Última corrida: {u['fecha']} ({u['hora'][11:16]})\n"
    if u.get('mensaje'):
        return cab + '\n' + u['mensaje']
    d = u.get('datos', {})
    extra = d.get('otros_eventos_registrados_sin_aviso', 0)
    errores = d.get('activos_con_error_de_datos') or []
    return (cab + '\nNo pasó nada relevante: no hubo mensaje.\n'
            f"Eventos registrados en silencio: {u.get('eventos_hoy', 0)} (de patrones que no avisan: {extra}).\n"
            f"Predicciones vencidas de otros patrones: {d.get('predicciones_vencidas_de_otros_patrones', 0)}."
            + (f"\n⚠️ Activos con error de datos: {', '.join(errores)}" if errores else ''))


def texto_libro():
    lib = leer_json(LIBRO_JSON)
    if not lib:
        return '⚠️ No encontré patrones/libro.json.'
    ic = {'prometedor': '🟢', 'dudoso': '🟡', 'descartado': '⚪'}
    L = [f"📚 <b>Libro de patrones</b> ({esc(lib['version'])})", '',
         'Estado oficial (regla a 20 ruedas, fijada antes de ver los datos): 🟢 prometedor · 🟡 dudoso · ⚪ descartado',
         'Columnas: acciones · solo ETFs · cripto. Exceso = acciones a 20 ruedas vs un día cualquiera.', '']
    for cod in CODIGOS:
        g = lib['patrones'][cod]['grupos']
        a, c = g['acciones'], g['cripto']
        x = a['plazos'].get('20', {})
        marca = ' 🔔 compra' if cod in COMPRA else (' 🔔 no comprar todavía' if cod in AVISAN else '')
        L.append(f"{ic[a['estado_oficial']]}{ic.get(a.get('estado_oficial_solo_etf'), '·')}{ic[c['estado_oficial']]} "
                 f"<b>{cod}</b> {esc(NOMBRES[cod])}: {pct(x.get('exceso_periodo'))}{marca}")
    L += ['', '🔔 = genera mensaje cuando aparece en acciones.',
          'Prometedores: ' + (', '.join(f"{c} ({g})" for c in CODIGOS for g, v in lib['patrones'][c]['grupos'].items()
                                         if v['estado_oficial'] == 'prometedor') or 'ninguno') + '. Dudosos: '
          + (', '.join(f"{c} ({g})" for c in CODIGOS for g, v in lib['patrones'][c]['grupos'].items()
                       if v['estado_oficial'] == 'dudoso') or 'ninguno') + '.',
          'Detalle completo: ~/laboratorio/patrones/libro.md']
    return '\n'.join(L)


def texto_registro():
    import pandas as pd                         # se carga solo cuando se pide
    import registro as R
    ev = R.leer_eventos()
    desde = pd.Timestamp(R.inicio()['inicio']).strftime('%d/%m/%Y')
    cab = ([f'⚠️ {AVISO_SIMULACION}', ''] if SIMULACION else []) + [f'📏 <b>Registro hacia adelante desde el {desde}</b>', '']
    if ev.empty or 'patron' not in ev:
        return '\n'.join(cab + ['Todavía no hay eventos registrados.'])
    ac = R.acumulado(ev)
    ver = ac[ac.verificados > 0]
    L = cab + [f'Eventos registrados: {len(ev)} (con entrada ya fijada: {int(ev.fecha_entrada.notna().sum())})', '']
    if ver.empty:
        L.append('Todavía no venció ninguna predicción (la primera vence 6 ruedas después del primer evento).')
    else:
        L.append('Aciertos de signo hacia adelante vs lo que prometía la historia (casos):')
        for g in ('acciones', 'cripto'):
            for p in CODIGOS:
                x = ver[(ver.grupo == g) & (ver.patron == p)]
                if x.empty:
                    continue
                partes = [(f"{int(r.plazo)}r {int(r.verificados)} casos⚠" if r.verificados < MIN_CASOS else
                           f"{int(r.plazo)}r {int(r.aciertos)}/{int(r.verificados)} ({pct(r.pct_aciertos, 0, False)} vs "
                           f"{pct(r.pct_historia, 0, False)})") for r in x.itertuples()]
                L.append(f"{'🔔' if g == 'acciones' and p in AVISAN else '·'} {g[:3]} <b>{p}</b>: " + ' · '.join(partes))
    L += ['', f'r = ruedas. ⚠ = menos de {MIN_CASOS} casos: todavía no se compara contra lo prometido.']
    return '\n'.join(L)


def texto_estado():
    est = leer_json(os.path.join(REGISTRO, 'estado.json'), {}) or {}
    u = leer_json(os.path.join(REGISTRO, 'ultimo.json')) or {}
    L = ['📊 <b>Estado del laboratorio</b>', '', f'Versión: {esc(actualizador.version())}',
         f'Bot activo hace: {dur(time.time() - INICIO)}']
    up, temp = uptime_pi(), temp_pi()
    if up is not None:
        L.append(f'Pi encendida hace: {dur(up)}' + (f' · CPU {temp:.0f} °C' if temp else ''))
    L.append(f"Última corrida diaria: {esc(est.get('actualizado', 'ninguna todavía'))}")
    if u.get('errores_datos'):
        L.append(f"⚠️ Activos con error en la última corrida: {esc(', '.join(u['errores_datos']))}")
    L.append(f"Umbral de 'día de muchas señales': " + ', '.join(f'{g} {n}' for g, n in UMBRAL_MUCHAS.items()))
    ant = actualizador.version_anterior()
    if ant:
        L.append(f'Versión anterior disponible: {esc(ant[0])} · {esc(ant[1])}')
    ult = actualizador.ultima_actualizacion()
    if ult:
        L.append(f'Último cambio de versión: {esc(ult)}')
    return '\n'.join(L)


TONO = {1: '🟢 +1', 0: '⚪ 0', -1: '🔴 −1'}


def texto_noticias(arg):
    import noticias as N                        # se carga solo cuando se pide
    if not arg:
        return ('📰 Uso: <code>/noticias TICKER</code> (p. ej. <code>/noticias AAPL</code>, <code>/noticias galicia</code>) '
                'o una categoría: ' + ', '.join(f'<code>{c}</code>' for c in N.CATEGORIAS))
    clave = N.resolver_clave(arg)
    if not clave:
        return f'No conozco «{esc(arg)}». Usá un ticker del laboratorio (AAPL, GGAL, BTC…) o una categoría: ' + ', '.join(N.CATEGORIAS)
    filas = N.ultimos(clave, 10)
    if filas is None:
        return '📰 Todavía no hay base de noticias (la recolección no corrió nunca).'
    cab = f'📰 <b>{esc(clave)}</b> · {esc(N.nombre_activo(clave))} — últimos titulares'
    if not filas:
        return cab + '\n\nNo hay titulares guardados de este activo.'
    L = [cab, '']
    for f in filas:
        t = f['publicado_utc'] or f['capturado_utc']
        hora = datetime.strptime(t, '%Y-%m-%d %H:%M:%S').replace(tzinfo=ZoneInfo('UTC')).astimezone(TZ).strftime('%d/%m %H:%M')
        cl = (f"{TONO.get(f['tono'], f['tono'])} · {esc(f['tema'])} · imp {f['importancia']}" if f['estado'] == 'ok'
              else ('⏳ en cola' if f['estado'] == 'pendiente' else '❔ sin clasificar'))
        L.append(f"• {hora} <a href=\"{html.escape(f['link'], quote=True)}\">{esc(f['titulo'][:180])}</a>\n"
                 f"   {esc(f['medio'] or f['fuente'])} · {cl}")
    L += ['', 'Tono = efecto probable según Claude Haiku. Es un laboratorio, no una recomendación.']
    return '\n'.join(L)


def texto_semanal(arg):
    import semanal as S                         # se carga solo cuando se pide
    real = os.path.join(REGISTRO, 'semanal')
    ruta, det = S.ultimo_detalle([real])
    prueba = False
    if det is None:
        ruta, det = S.ultimo_detalle([os.path.join(BASE, 'pruebas', 'salidas')])
        prueba = det is not None
    if det is None:
        return 'Todavía no hay ningún informe semanal unificado. El primero sale el domingo a las 21:30.'
    arg = (arg or '').strip().lower()
    alias = {'bot': 'bots', 'bots': 'bots', 'freqtrade': 'bots', 'lab': 'lab', 'laboratorio': 'lab',
             'patrones': 'lab', 'noticias': 'noticias', 'news': 'noticias'}
    if arg and arg not in alias:
        return 'Uso: /semanal, /semanal bots, /semanal lab o /semanal noticias'
    partes = [alias[arg]] if arg else ['bots', 'lab', 'noticias']
    cab = (f"🗓 Informe semanal ({os.path.basename(ruta).replace('_detalle.json', '')})"
           + (' — 🧪 PRUEBA (todavía no hubo uno real)' if prueba else ''))
    return '\n\n'.join([cab] + [det.get(p, '') for p in partes])


# ------------------------------------------------------------------ vistas con botones (igual que partes-bot)
def vista_menu():
    return AYUDA, M([[B('📅 Hoy', callback_data='m:hoy'), B('📚 Libro', callback_data='m:libro'),
                      B('📏 Registro', callback_data='m:registro')],
                     [B('📊 Estado', callback_data='m:estado'), B('🧪 Probar', callback_data='m:probar')]])


async def vista_actualizar():
    try:
        actual, nuevos = await asyncio.to_thread(actualizador.revisar)
    except Exception as e:                                           # noqa: BLE001
        return f'⚠️ {esc(e)}', M([VOLVER])
    ant = await asyncio.to_thread(actualizador.version_anterior)
    extra = [B('↩️ Revertir', callback_data='m:revertir')] if ant else []
    if not nuevos:
        return f'✅ Estás al día.\nVersión: {esc(actual)}', M([extra, VOLVER] if extra else [VOLVER])
    txt = (f'🔄 <b>Hay una versión nueva en GitHub</b>\nActual: {esc(actual)}\n\nCambios:\n'
           + '\n'.join(f'• {esc(n)}' for n in nuevos)
           + '\n\nSe aplica con git pull --ff-only y después corro las pruebas; si fallan, vuelvo a la versión actual.')
    return txt, M([[B('⬇ Actualizar ahora', callback_data='act:go')]] + ([extra] if extra else []) + [VOLVER])


async def vista_revertir():
    ant = await asyncio.to_thread(actualizador.version_anterior)
    if not ant:
        return '↩️ No hay una versión anterior.', M([VOLVER])
    txt = (f'↩️ <b>¿Volver a la versión anterior?</b>\nActual: {esc(actualizador.version())}\n'
           f'Anterior: {esc(ant[0])} · {esc(ant[1])}\n\nEl bot se reinicia. Después podés volver a actualizar con /actualizar.')
    return txt, M([[B('✅ Sí, volver', callback_data='rev:go'), B('✖ Cancelar', callback_data='m:menu')]])


def vista_reiniciar():
    return '🔁 <b>¿Qué querés reiniciar?</b>', M([
        [B('🔁 Solo el bot', callback_data='rei:bot')], [B('🖥 La Raspberry Pi', callback_data='rei:pi')], VOLVER])


async def mostrar(q, texto, tec):
    partes = trozos(texto)                       # cortes por renglón: no rompe etiquetas HTML
    try:
        await q.edit_message_text(partes[0], reply_markup=None if len(partes) > 1 else tec, parse_mode=HTML,
                                  disable_web_page_preview=True)
    except BadRequest as e:
        if 'not modified' not in str(e).lower():
            raise
    for i, p in enumerate(partes[1:], start=2):
        await q.message.reply_text(p, parse_mode=HTML, disable_web_page_preview=True,
                                   reply_markup=tec if i == len(partes) else None)


async def responder_vista(update, vista):
    texto, tec = vista
    await update.effective_message.reply_text(texto[:4000], reply_markup=tec, parse_mode=HTML)


# ------------------------------------------------------------------ /probar
async def correr_prueba(app, chat_id, domingo=False):
    if _probando['activo']:
        await app.bot.send_message(chat_id, '⏳ Ya hay una prueba corriendo.')
        return
    _probando['activo'] = True
    t0 = time.time()
    try:
        args = [PY, os.path.join(AQUI, 'diario.py'), '--prueba'] + (['--domingo'] if domingo else [])
        p = await asyncio.create_subprocess_exec(*args, cwd=BASE, stdout=asyncio.subprocess.PIPE,
                                                 stderr=asyncio.subprocess.STDOUT)
        out, _ = await asyncio.wait_for(p.communicate(), timeout=1800)
        lineas = [x for x in out.decode(errors='replace').splitlines() if x.strip()]
        if p.returncode == 0:
            await app.bot.send_message(chat_id, f'✅ Prueba terminada en {dur(time.time() - t0) or "menos de 1 min"}. '
                                                'El mensaje marcado PRUEBA llegó arriba. El registro real no se tocó.')
        else:
            await app.bot.send_message(chat_id, '❌ La prueba falló:\n' + '\n'.join(lineas[-6:])[-1500:])
    except asyncio.TimeoutError:
        await app.bot.send_message(chat_id, '❌ La prueba tardó más de 30 minutos; la corté.')
    finally:
        _probando['activo'] = False


# ------------------------------------------------------------------ comandos
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not autorizado(update):
        u = update.effective_user
        await update.effective_message.reply_text(f'No autorizado. Tu ID es {u.id if u else "?"}.')
        return
    await responder_vista(update, vista_menu())


async def cmd_ayuda(update, context):
    if autorizado(update): await responder_vista(update, vista_menu())


async def cmd_hoy(update, context):
    if autorizado(update): await enviar(update, texto_hoy(), html_ok=False)


async def cmd_libro(update, context):
    if autorizado(update): await enviar(update, texto_libro())


async def cmd_registro(update, context):
    if not autorizado(update): return
    await enviar(update, await asyncio.to_thread(texto_registro))


async def cmd_noticias(update, context):
    if not autorizado(update): return
    await enviar(update, await asyncio.to_thread(texto_noticias, ' '.join(context.args or [])))


async def cmd_semanal(update, context):
    if not autorizado(update): return
    await enviar(update, await asyncio.to_thread(texto_semanal, ' '.join(context.args or [])), html_ok=False)


async def cmd_estado(update, context):
    if autorizado(update): await enviar(update, await asyncio.to_thread(texto_estado))


async def cmd_probar(update, context):
    if not autorizado(update): return
    domingo = bool(context.args and context.args[0].lower().startswith('dom'))
    await update.effective_message.reply_text('🧪 Corriendo el día actual en modo PRUEBA'
                                              + (' + informe semanal' if domingo else '')
                                              + '… (actualiza precios y redacta con Claude: puede tardar unos minutos)')
    context.application.create_task(correr_prueba(context.application, update.effective_chat.id, domingo))


async def cmd_actualizar(update, context):
    if autorizado(update): await responder_vista(update, await vista_actualizar())


async def cmd_revertir(update, context):
    if autorizado(update): await responder_vista(update, await vista_revertir())


async def cmd_reiniciar(update, context):
    if not autorizado(update): return
    arg = (context.args[0].lower() if context.args else '')
    if arg == 'bot':
        await responder_vista(update, ('🔁 ¿Reiniciar solo el bot?', M([[B('Sí, reiniciar', callback_data='rei:bot'),
                                                                        B('✖ Cancelar', callback_data='m:menu')]])))
    else:
        await responder_vista(update, vista_reiniciar())


async def on_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if not autorizado(update):
        return
    data = q.data
    try:
        if data == 'm:menu': return await mostrar(q, *vista_menu())
        if data == 'm:hoy': return await mostrar(q, esc(texto_hoy()), M([VOLVER]))
        if data == 'm:libro': return await mostrar(q, texto_libro(), M([VOLVER]))
        if data == 'm:registro': return await mostrar(q, await asyncio.to_thread(texto_registro), M([VOLVER]))
        if data == 'm:estado': return await mostrar(q, await asyncio.to_thread(texto_estado), M([VOLVER]))
        if data == 'm:probar':
            await mostrar(q, '🧪 Corriendo el día actual en modo PRUEBA… te aviso al terminar.', None)
            context.application.create_task(correr_prueba(context.application, q.message.chat_id))
            return
        if data == 'm:actualizar': return await mostrar(q, *await vista_actualizar())
        if data == 'm:revertir': return await mostrar(q, *await vista_revertir())
        if data == 'act:go':
            await q.edit_message_text('⏳ Actualizando… (puede tardar un par de minutos)')
            ok, msg = await asyncio.to_thread(actualizador.aplicar)
            if not ok:
                return await mostrar(q, f'❌ {esc(msg)}', M([VOLVER]))
            estado_bot.motivo_reinicio('update', to=actualizador.version())
            await mostrar(q, f'✅ {esc(msg)}\n🔁 Reiniciando… te aviso cuando vuelva.', None)
            ok2, err = await asyncio.to_thread(actualizador.reiniciar)
            if not ok2:
                estado_bot.guardar(motivo=None)
                await mostrar(q, f'✅ {esc(msg)}\n⚠️ No pude reiniciar solo ({esc(err)}). '
                                 'Reiniciá con: sudo systemctl restart laboratorio-bot', None)
            return
        if data == 'rev:go':
            await q.edit_message_text('⏳ Volviendo a la versión anterior…')
            ok, msg = await asyncio.to_thread(actualizador.revertir)
            if not ok:
                return await mostrar(q, f'❌ {esc(msg)}', M([VOLVER]))
            estado_bot.motivo_reinicio('revert', to=actualizador.version())
            await mostrar(q, f'✅ {esc(msg)}\n🔁 Reiniciando… te aviso cuando vuelva.', None)
            ok2, err = await asyncio.to_thread(actualizador.reiniciar)
            if not ok2:
                estado_bot.guardar(motivo=None)
                await mostrar(q, f'✅ {esc(msg)}\n⚠️ No pude reiniciar solo ({esc(err)}).', None)
            return
        if data == 'rei:bot':
            estado_bot.motivo_reinicio('bot')
            await q.edit_message_text('🔁 Reiniciando el bot… te aviso cuando vuelva.')
            ok, err = await asyncio.to_thread(actualizador.reiniciar)
            if not ok:
                estado_bot.guardar(motivo=None)
                await mostrar(q, f'⚠️ No pude reiniciar ({esc(err)}).', M([VOLVER]))
            return
        if data == 'rei:pi':
            return await mostrar(q, ('🖥 <b>¿Reiniciar la Raspberry Pi?</b>\n⚠️ Se reinician también los otros bots que '
                                     'corren en ella. Tarda 1-2 minutos.'),
                                 M([[B('Sí, reiniciar la Pi', callback_data='rei:pi2'), B('✖ Cancelar', callback_data='m:menu')]]))
        if data == 'rei:pi2':
            if not await asyncio.to_thread(actualizador.puede_reiniciar_pi):
                return await mostrar(q, ('⚠️ Este usuario no tiene permiso para reiniciar la Pi. Habilitalo una vez con:\n\n'
                                         f'<code>echo "{esc(getpass.getuser())} ALL=(root) NOPASSWD: /usr/bin/systemctl reboot" '
                                         '| sudo tee -a /etc/sudoers.d/laboratorio</code>'), M([VOLVER]))
            estado_bot.motivo_reinicio('pi')
            await q.edit_message_text('🖥 Reiniciando la Raspberry Pi… tarda 1-2 minutos; te aviso cuando vuelva.')
            ok, err = await asyncio.to_thread(actualizador.reiniciar_pi)
            if not ok:
                estado_bot.guardar(motivo=None)
                await mostrar(q, f'⚠️ No pude reiniciar la Pi ({esc(err)}).', M([VOLVER]))
            return
    except Exception as e:                                          # noqa: BLE001
        log.exception('error en botón %s', data)
        await q.edit_message_text(f'❌ Error: {esc(e)}', reply_markup=M([VOLVER]))


# ------------------------------------------------------------------ arranque y apagado
async def avisar_inicio(app, ultimo_latido, motivo):
    lineas = ['🟢 <b>laboratorio-bot en línea</b>', '', f'🕐 {hora_arg()} (ARG)']
    lineas.append(f'🔄 Reinicio · estuvo fuera de línea {dur(time.time() - ultimo_latido)}' if ultimo_latido
                  else '🆕 Primer inicio')
    if motivo:
        que = motivo.get('what')
        lineas.append({'update': f'🛠 Actualizado con /actualizar a {esc(motivo.get("to", "?"))}',
                       'revert': f'↩️ Revertido con /revertir a {esc(motivo.get("to", "?"))}',
                       'pi': '🛠 Reinicio de la Raspberry Pi pedido con /reiniciar'}.get(que, '🛠 Reinicio del bot pedido con /reiniciar'))
    up = uptime_pi()
    if up is not None and up < 600 and not (motivo and motivo.get('what') in ('update', 'revert', 'bot')):
        lineas.append(f'🔁 La Pi se encendió hace {dur(up)}')
    lineas.append(f'Versión: {esc(actualizador.version())}')
    est = leer_json(os.path.join(REGISTRO, 'estado.json'), {}) or {}
    lineas.append(f"Última corrida diaria: {esc(est.get('actualizado', 'ninguna todavía'))}")
    texto = '\n'.join(lineas)
    for uid in ALLOWED:
        for _ in range(8):
            try:
                await app.bot.send_message(uid, texto, parse_mode=HTML)
                break
            except Exception as e:                                  # noqa: BLE001
                log.warning('aviso de inicio a %s falló (%s); reintento', uid, type(e).__name__)
                await asyncio.sleep(15)


async def latido_loop():
    while True:
        try:
            estado_bot.latido()
        except OSError:
            pass
        await asyncio.sleep(60)


async def post_init(app):
    try:
        await app.bot.set_my_commands(COMANDOS)
    except Exception as e:                                          # noqa: BLE001
        log.warning('no pude registrar los comandos: %s', type(e).__name__)
    ultimo = estado_bot.leer().get('last_alive')       # se lee ANTES de que el latido lo pise
    motivo = estado_bot.tomar_motivo()
    app.create_task(latido_loop())
    app.create_task(avisar_inicio(app, ultimo, motivo))


async def post_stop(app):
    try:
        estado_bot.latido()
    except OSError:
        pass
    texto = f'🔴 <b>laboratorio-bot se está deteniendo</b>\n\n🕐 {hora_arg()} (ARG)\n⏱ Estuvo activo {dur(time.time() - INICIO)}'
    for uid in ALLOWED:
        try:
            await asyncio.wait_for(app.bot.send_message(uid, texto, parse_mode=HTML), timeout=10)
        except Exception:                                           # noqa: BLE001
            log.warning('no pude avisar el apagado a %s', uid)


def main():
    if not TOKEN:
        raise SystemExit('Falta TELEGRAM_TOKEN en ~/laboratorio/.env')
    app = Application.builder().token(TOKEN).post_init(post_init).post_stop(post_stop).build()
    app.add_handler(CommandHandler(['start', 'menu'], cmd_start))
    app.add_handler(CommandHandler(['ayuda', 'help'], cmd_ayuda))
    app.add_handler(CommandHandler('hoy', cmd_hoy))
    app.add_handler(CommandHandler('libro', cmd_libro))
    app.add_handler(CommandHandler('registro', cmd_registro))
    app.add_handler(CommandHandler('noticias', cmd_noticias))
    app.add_handler(CommandHandler('semanal', cmd_semanal))
    app.add_handler(CommandHandler('probar', cmd_probar))
    app.add_handler(CommandHandler('estado', cmd_estado))
    app.add_handler(CommandHandler('actualizar', cmd_actualizar))
    app.add_handler(CommandHandler('revertir', cmd_revertir))
    app.add_handler(CommandHandler('reiniciar', cmd_reiniciar))
    app.add_handler(CallbackQueryHandler(on_button))
    log.info('Bot iniciado. Chats autorizados: %d', len(ALLOWED))
    app.run_polling()


if __name__ == '__main__':
    main()
