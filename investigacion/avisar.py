"""Manda un mensaje a Telegram con las credenciales de ~/laboratorio/.env (sin mostrarlas)."""
import json
import os
import sys
import urllib.parse
import urllib.request

ENV = os.path.expanduser("~/laboratorio/.env")


def _cred():
    vals = {}
    with open(ENV, encoding="utf-8") as f:
        for linea in f:
            linea = linea.strip()
            if "=" in linea and not linea.startswith("#"):
                k, v = linea.split("=", 1)
                vals[k.strip()] = v.strip().strip('"').strip("'")
    return vals.get("TELEGRAM_TOKEN", ""), vals.get("TELEGRAM_CHAT_ID", "")


def avisar(texto: str) -> bool:
    token, chat = _cred()
    if not token or not chat:
        print("[avisar] faltan credenciales en .env")
        return False
    datos = urllib.parse.urlencode({"chat_id": chat, "text": texto}).encode()
    try:
        with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", datos, timeout=20) as r:
            ok = json.load(r).get("ok", False)
    except Exception as e:  # no imprimir la URL (tiene el token)
        print(f"[avisar] error: {type(e).__name__}")
        return False
    print("[avisar] enviado" if ok else "[avisar] Telegram respondió error")
    return ok


if __name__ == "__main__":
    avisar(" ".join(sys.argv[1:]) or "prueba")
