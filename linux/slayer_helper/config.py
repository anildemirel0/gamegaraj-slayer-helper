"""Servis ayarları: doğrulama ve JSON dosyasına atomik kayıt."""

import copy
import json
import os
import re

from . import curve, nvidia

MODES = {"silent": "Sessiz", "balanced": "Dengeli", "turbo": "Turbo"}
CUSTOM_ID = re.compile(r"custom[1-9]\d?")
CUSTOM_MAX = 10
PROFILES = ("power-saver", "balanced", "performance")
GPU_MODES = ("intel", "on-demand", "nvidia")
POWER_MIN, POWER_MAX = 15, 157  # W; üst sınır i7-14650HX'in azami turbo gücü
HYST_MAX = 5

# Açık/kapalı seçenekler ("set_option" komutu)
OPTIONS = {
    "gpu_auto": True,       # dGPU boştayken uyusun (İyileştirilmiş)
    "aspm_off": False,      # şarjdayken PCIe güç tasarrufu kapalı
    "net_sleep_off": False,  # ağ kartları bilgisayarı uykudan uyandıramaz
    "nv_services": False,   # NVIDIA hizmeti dGPU durumunu izlesin
}


def mode_defaults(base):
    return {
        "name": MODES[base],
        "base": base,
        "fan_enabled": False,
        "curve": copy.deepcopy(curve.DEFAULT_CURVES[base]),
        "hyst_up": 3,
        "hyst_down": 3,
        "power_enabled": False,
        "pl1": 55,
        "pl2": 100,
        "boost": True,
        "profile": PROFILES[list(MODES).index(base)],
        "gpu": {"enabled": False, "core": 0, "memory": 0, "clock": nvidia.CLOCK_MAX},
    }


def defaults():
    return {
        "mode": "balanced",
        "auto_mode": {"enabled": False, "ac": "balanced", "battery": "silent"},
        "charge_limit": 100,
        "keyboard": {"color": [255, 255, 255], "brightness": 2, "managed": False},
        "fn_lock": None,  # None: kullanıcı değiştirmediyse EC'deki değere dokunma
        **OPTIONS,
        "modes": {name: mode_defaults(name) for name in MODES},
    }


def integer(value, low, high, name):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{name} {low} ile {high} arasında olmalı")
    return value


def boolean(value, name):
    if type(value) is not bool:
        raise ValueError(f"{name} doğru/yanlış olmalı")
    return value


def mode_name(value, cfg):
    if not isinstance(value, str) or value not in cfg["modes"]:
        raise ValueError("Geçersiz performans modu")
    return value


def profile(value):
    if value not in PROFILES:
        raise ValueError("Geçersiz güç profili")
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


def text(value, name, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"{name} geçersiz")
    return value.strip()


def gpu_tuning(raw):
    return {
        "enabled": boolean(raw["enabled"], "GPU ayarı"),
        "core": integer(raw["core"], nvidia.CORE_MIN, nvidia.CORE_MAX, "Çekirdek ofseti"),
        "memory": integer(raw["memory"], nvidia.MEMORY_MIN, nvidia.MEMORY_MAX, "Bellek ofseti"),
        "clock": integer(raw["clock"], nvidia.CLOCK_MIN, nvidia.CLOCK_MAX, "Çekirdek sınırı"),
    }


def _mode(raw, base, builtin):
    # Eski sürümün dosyasında olmayan alanlar varsayılanla dolar.
    raw = {**mode_defaults(base), **raw}
    pl1, pl2 = power(raw["pl1"], raw["pl2"])
    return {
        "name": MODES[base] if builtin else text(raw["name"], "Mod adı", 24),
        "base": base,
        "fan_enabled": boolean(raw["fan_enabled"], "Fan eğrisi"),
        "curve": curve.validate(raw["curve"]),
        "hyst_up": integer(raw["hyst_up"], 1, HYST_MAX, "Histerezis"),
        "hyst_down": integer(raw["hyst_down"], 1, HYST_MAX, "Histerezis"),
        "power_enabled": boolean(raw["power_enabled"], "Güç sınırı"),
        "pl1": pl1,
        "pl2": pl2,
        "boost": boolean(raw["boost"], "CPU Boost"),
        "profile": profile(raw["profile"]),
        "gpu": gpu_tuning(raw["gpu"]),
    }


def _merge(raw):
    """Kayıtlı ayarları doğrulayarak varsayılanların üstüne koyar."""
    cfg = defaults()
    modes = raw["modes"]
    for name in MODES:
        cfg["modes"][name] = _mode(modes[name], name, True)
    for name, item in modes.items():
        if name not in MODES:
            if not CUSTOM_ID.fullmatch(name) or item["base"] not in MODES:
                raise ValueError("Geçersiz özel mod")
            cfg["modes"][name] = _mode(item, item["base"], False)

    cfg["mode"] = mode_name(raw["mode"], cfg)
    auto = raw["auto_mode"]
    cfg["auto_mode"] = {
        "enabled": boolean(auto["enabled"], "Otomatik mod"),
        "ac": mode_name(auto["ac"], cfg),
        "battery": mode_name(auto["battery"], cfg),
    }
    cfg["charge_limit"] = charge_limit(raw["charge_limit"])
    kbd = raw["keyboard"]
    cfg["keyboard"] = {
        "color": color(kbd["color"]),
        "brightness": integer(kbd["brightness"], 0, 4, "Parlaklık"),
        "managed": boolean(kbd["managed"], "Klavye"),
    }
    for name in OPTIONS:
        cfg[name] = boolean(raw.get(name, cfg[name]), name)
    if raw.get("fn_lock") is not None:
        cfg["fn_lock"] = boolean(raw["fn_lock"], "FN-Lock")
    return cfg


def load(path):
    """Ayarları okur. Dosya yoksa None, bozuksa ValueError."""
    try:
        with open(path, encoding="utf-8") as f:
            return _merge(json.load(f))
    except FileNotFoundError:
        return None
    except (KeyError, TypeError, AttributeError, json.JSONDecodeError) as e:
        raise ValueError(f"Ayar dosyası bozuk: {e}") from e


def save(path, cfg):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
