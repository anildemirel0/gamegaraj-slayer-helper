"""Servis istemcisi."""

import json
import os
import socket

from . import config
from .daemon import SOCKET
from .i18n import _


class ServiceError(Exception):
    """Servise ulaşılamadı ya da servis isteği reddetti."""


def localize(status):
    """Servis Türkçe konuşur; hazır mod adlarını ve hataları arayüz diline çevirir."""
    modes = status["config"]["modes"]
    for mode in config.MODES:
        modes[mode]["name"] = _(modes[mode]["name"])
    status["errors"] = {key: _(text) for key, text in status["errors"].items()}
    return status


def request(cmd, timeout=10, **params):
    """Komutu gönderir, güncel durum sözlüğünü döndürür."""
    path = os.environ.get("SLAYER_HELPER_SOCKET", SOCKET)
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(timeout)
            s.connect(path)
            s.sendall(json.dumps({"cmd": cmd, **params}).encode() + b"\n")
            with s.makefile("rb") as f:
                reply = json.loads(f.readline())
    except PermissionError as e:
        raise ServiceError(_("Servise erişim izni yok (sudo grubunda olmalısın)")) from e
    except (FileNotFoundError, ConnectionRefusedError) as e:
        raise ServiceError(_("Slayer Helper servisi çalışmıyor")) from e
    except (OSError, ValueError) as e:
        raise ServiceError(_(f"Servisle iletişim kurulamadı: {e}")) from e
    if not reply.get("ok"):
        raise ServiceError(_(reply.get("error", "Bilinmeyen hata")))
    return localize(reply["status"])
