"""Servis istemcisi."""

import json
import os
import socket

from .daemon import SOCKET


class ServiceError(Exception):
    """Servise ulaşılamadı ya da servis isteği reddetti."""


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
        raise ServiceError("Servise erişim izni yok (sudo grubunda olmalısın)") from e
    except (FileNotFoundError, ConnectionRefusedError) as e:
        raise ServiceError("Slayer Helper servisi çalışmıyor") from e
    except (OSError, ValueError) as e:
        raise ServiceError(f"Servisle iletişim kurulamadı: {e}") from e
    if not reply.get("ok"):
        raise ServiceError(reply.get("error", "Bilinmeyen hata"))
    return reply["status"]
