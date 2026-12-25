"""Servis ayarları: doğrulama ve JSON dosyasına atomik kayıt."""

import copy
import json
import os

from . import curve

MODES = ("silent", "balanced", "turbo")
GPU_MODES = ("intel", "on-demand", "nvidia")
POWER_MIN, POWER_MAX = 15, 157  # W; üst sınır i7-14650HX'in azami turbo gücü


def defaults():
    return {
        "mode": "balanced",
        "auto_mode": {"enabled": False, "ac": "balanced", "battery": "silent"},
        "charge_limit": 100,
        "keyboard": {"color": [255, 255, 255], "brightness": 2, "managed": False},
        "modes": {
            name: {
                "fan_enabled": False,
                "curve": copy.deepcopy(curve.DEFAULT_CURVES[name]),
                "power_enabled": False,
                "pl1": 55,
                "pl2": 100,
            }
            for name in MODES
        },
    }


def integer(value, low, high, name):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{name} {low} ile {high} arasında olmalı")
    return value


def boolean(value, name):
    if type(value) is not bool:
        raise ValueError(f"{name} doğru/yanlış olmalı")
    return value


def mode_name(value):
    if value not in MODES:
        raise ValueError("Geçersiz performans modu")
    return value


def charge_limit(value):
    return integer(value, 40, 100, "Şarj sınırı")


def color(value):
    if not isinstance(value, list) or len(value) != 3:
        raise ValueError("Renk [kırmızı, yeşil, mavi] olmalı")
    return [integer(c, 0, 255, "Renk") for c in value]


def power(pl1, pl2):
    integer(pl1, POWER_MIN, POWER_MAX, "PL1")
    integer(pl2, POWER_MIN, POWER_MAX, "PL2")
    if pl2 < pl1:
        raise ValueError("PL2, PL1'den küçük olamaz")
    return pl1, pl2


def _merge(raw):
    """Kayıtlı ayarları doğrulayarak varsayılanların üstüne koyar."""
    cfg = defaults()
    cfg["mode"] = mode_name(raw["mode"])
    auto = raw["auto_mode"]
    cfg["auto_mode"] = {
        "enabled": boolean(auto["enabled"], "Otomatik mod"),
        "ac": mode_name(auto["ac"]),
        "battery": mode_name(auto["battery"]),
    }
    cfg["charge_limit"] = charge_limit(raw["charge_limit"])
    kbd = raw["keyboard"]
    cfg["keyboard"] = {
        "color": color(kbd["color"]),
        "brightness": integer(kbd["brightness"], 0, 4, "Parlaklık"),
        "managed": boolean(kbd["managed"], "Klavye"),
    }
    for name in MODES:
        item = raw["modes"][name]
        pl1, pl2 = power(item["pl1"], item["pl2"])
        cfg["modes"][name] = {
            "fan_enabled": boolean(item["fan_enabled"], "Fan eğrisi"),
            "curve": curve.validate(item["curve"]),
            "power_enabled": boolean(item["power_enabled"], "Güç sınırı"),
            "pl1": pl1,
            "pl2": pl2,
        }
    return cfg


def load(path):
    """Ayarları okur. Dosya yoksa None, bozuksa ValueError."""
    try:
        with open(path, encoding="utf-8") as f:
            return _merge(json.load(f))
    except FileNotFoundError:
        return None
    except (KeyError, TypeError, json.JSONDecodeError) as e:
        raise ValueError(f"Ayar dosyası bozuk: {e}") from e


def save(path, cfg):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
