"""Kullanıcı oturumuna ait ayarlar ve Fn+F5 eylemleri (root gerekmez)."""

import json
import os
import shutil
import subprocess

from gi.repository import Gio, GLib

from .i18n import _

PATH = os.path.join(GLib.get_user_config_dir(), "slayer-helper", "settings.json")
DEFAULTS = {
    "topmost": False,
    "auto_screen": False,      # pilde en düşük, prizde en yüksek yenileme hızı
    "screen_rate": "",         # elle seçilen hız: "low" / "high"
    "kbd_timeout_ac": 0,       # sn; 0 = kapanmaz
    "kbd_timeout_battery": 60,
    "overlay": False,
    "overlay_corner": "top-left",
    "fnf5": "touchpad",
    "fnf5_command": "",
    "mode_commands": {},       # {mod kimliği: komut}
}
OVERLAY_CORNERS = ("top-left", "top-right", "bottom-left", "bottom-right")

# Orijinaldeki listeden bu bilgisayarda karşılığı olan eylemler
ACTIONS = {
    "touchpad": _("Touchpad'i Aç/Kapat"),
    "volume_down": _("Ses Azalt"),
    "volume_up": _("Ses Arttır"),
    "mute": _("Sesi Kapat"),
    "micmute": _("Mikrofonu Sustur"),
    "backlight_down": _("Klavye Işığını Azalt"),
    "backlight_up": _("Klavye Işığını Arttır"),
    "aura": _("Klavye Rengini Değiştir"),
    "performance": _("Performans Modu"),
    "screenshot": _("Ekran Görüntüsü"),
    "play": _("Oynat / Duraklat"),
    "screen": _("Ekranı Kapat"),
    "lock": _("Ekranı Kilitle"),
    "brightness_down": _("Ekran Parlaklığını Azalt"),
    "brightness_up": _("Ekran Parlaklığını Arttır"),
    "fnlock": _("FN-Lock'u Aç/Kapat"),
    "ghelper": _("G-Helper'ı Aç"),
    "overlay": _("Yer Paylaşımı"),
    "custom": _("Özel"),
}
AURA_COLORS = ([255, 255, 255], [255, 0, 0], [255, 128, 0], [255, 255, 0],
               [0, 255, 0], [0, 255, 255], [0, 0, 255], [255, 0, 255])

_KEYS = "org.cinnamon.desktop.keybindings"
_MEDIA = _KEYS + ".media-keys"
_CUSTOM = _KEYS + ".custom-keybinding"
_CUSTOM_ID = "slayer-fnf5"
_CUSTOM_PATH = f"/org/cinnamon/desktop/keybindings/custom-keybindings/{_CUSTOM_ID}/"
# Fn+F5'i slayer_ec modülü XF86TouchpadToggle olarak iletir; Win+F5 yedek kısayoldur.
_BINDINGS = ["XF86TouchpadToggle", "<Super>F5"]
_POWER = "org.cinnamon.settings-daemon.plugins.power"
_LID = "lid-close-suspend-with-external-monitor"


def load():
    prefs = dict(DEFAULTS)
    prefs["mode_commands"] = {}
    try:
        with open(PATH, encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError):
        return prefs
    if isinstance(raw, dict):
        for key, default in DEFAULTS.items():
            val = raw.get(key)
            if type(val) is type(default):
                if key == "mode_commands":
                    prefs[key] = {
                        k: v for k, v in val.items()
                        if type(k) is str and type(v) is str
                    }
                else:
                    prefs[key] = val
    if prefs["fnf5"] not in ACTIONS:
        prefs["fnf5"] = "touchpad"
    if prefs["screen_rate"] not in ("", "low", "high"):
        prefs["screen_rate"] = ""
    if prefs["overlay_corner"] not in OVERLAY_CORNERS:
        prefs["overlay_corner"] = "top-left"
    return prefs


def save(prefs):
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    tmp = PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(prefs, f, ensure_ascii=False, indent=2)
    os.replace(tmp, PATH)


def _settings(schema, path=None):
    source = Gio.SettingsSchemaSource.get_default()
    if source is None or source.lookup(schema, True) is None:
        return None
    return Gio.Settings.new_with_path(schema, path) if path else Gio.Settings.new(schema)


def bind_key(action):
    """Fn+F5 ve Win+F5'i masaüstüne bağlar. touchpad: Cinnamon'un kendi işlevi."""
    media, keys = _settings(_MEDIA), _settings(_KEYS)
    if media is None or keys is None:
        raise RuntimeError(_("Tuş ataması yalnızca Cinnamon masaüstünde çalışır"))
    toggle = [k for k in media.get_strv("touchpad-toggle") if k not in _BINDINGS]
    custom = [k for k in keys.get_strv("custom-list") if k != _CUSTOM_ID]
    if action == "touchpad":
        media.set_strv("touchpad-toggle", _BINDINGS + toggle)
        if len(custom) != len(keys.get_strv("custom-list")):
            keys.set_strv("custom-list", custom)
            _settings(_CUSTOM, _CUSTOM_PATH).set_strv("binding", [])
    else:
        media.set_strv("touchpad-toggle", toggle)
        item = _settings(_CUSTOM, _CUSTOM_PATH)
        item.set_string("name", "Slayer Helper Fn+F5")
        item.set_string("command", "slayer-helper --key")
        item.set_strv("binding", _BINDINGS)
        keys.set_strv("custom-list", custom + [_CUSTOM_ID])
    Gio.Settings.sync()


def clamshell():
    """True: harici ekran bağlıyken kapak kapanınca uyumaz. None: desteklenmiyor."""
    power = _settings(_POWER)
    return None if power is None else not power.get_boolean(_LID)


def set_clamshell(enabled):
    _settings(_POWER).set_boolean(_LID, not enabled)
    Gio.Settings.sync()


class IdleWatch:
    """Boşta kalmayı Cinnamon'un kendisi bildirir; sürekli sormak gerekmez."""

    NAME = "org.cinnamon.Muffin.IdleMonitor"
    PATH = "/org/cinnamon/Muffin/IdleMonitor/Core"

    def __init__(self, on_change):
        self._on_change = on_change
        self._timeout = 0
        self._idle_id = self._active_id = None
        try:
            self._bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        except GLib.Error:
            self._bus = None
            return
        self._bus.signal_subscribe(self.NAME, self.NAME, "WatchFired", self.PATH, None,
                                   Gio.DBusSignalFlags.NONE, self._fired)
        # Cinnamon yeniden başlarsa eski kayıtlar silinir.
        Gio.bus_watch_name_on_connection(self._bus, self.NAME, Gio.BusNameWatcherFlags.NONE,
                                         lambda *_: self._arm(), self._vanished)

    def _call(self, method, args=None):
        try:
            reply = self._bus.call_sync(self.NAME, self.PATH, self.NAME, method, args, None,
                                        Gio.DBusCallFlags.NO_AUTO_START, 500, None)
        except GLib.Error:
            return None
        return reply.unpack()[0] if reply.n_children() else None

    def set_timeout(self, seconds):
        """0 = izleme."""
        if self._bus is None or seconds == self._timeout:
            return
        self._timeout = seconds
        self._arm()

    def _vanished(self, *_):
        self._forget()
        self._on_change(False)  # hareket bildirimi artık gelmez; ışık kapalı kalmasın

    def _forget(self):
        self._idle_id = self._active_id = None

    def _arm(self):
        for watch in (self._idle_id, self._active_id):
            if watch is not None:
                self._call("RemoveWatch", GLib.Variant("(u)", (watch,)))
        self._forget()
        if self._timeout > 0:
            self._idle_id = self._call(
                "AddIdleWatch", GLib.Variant("(t)", (self._timeout * 1000,)))

    def _fired(self, _bus, _sender, _path, _iface, _signal, params):
        watch = params.unpack()[0]
        if watch == self._idle_id:
            if self._active_id is None:  # tek seferlik: ilk harekette haber verir
                self._active_id = self._call("AddUserActiveWatch")
            self._on_change(True)
        elif watch == self._active_id:
            self._active_id = None
            self._on_change(False)


def on_power_change(callback):
    """Fiş takılıp çekilince haber verir (UPower)."""
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    except GLib.Error:
        return

    def changed(*args):
        if "OnBattery" in args[5].unpack()[1]:
            callback()

    bus.signal_subscribe("org.freedesktop.UPower", "org.freedesktop.DBus.Properties",
                         "PropertiesChanged", "/org/freedesktop/UPower", None,
                         Gio.DBusSignalFlags.NONE, changed)


def _player(command):
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    names = bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                          "ListNames", None, None, Gio.DBusCallFlags.NONE, 1000, None).unpack()[0]
    for name in names:
        if name.startswith("org.mpris.MediaPlayer2."):
            bus.call_sync(name, "/org/mpris/MediaPlayer2", "org.mpris.MediaPlayer2.Player",
                          command, None, None, Gio.DBusCallFlags.NONE, 1000, None)
            return


def _brightness(method):
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    bus.call_sync("org.cinnamon.SettingsDaemon.Power", "/org/cinnamon/SettingsDaemon/Power",
                  "org.cinnamon.SettingsDaemon.Power.Screen", method, None, None,
                  Gio.DBusCallFlags.NONE, 1000, None)


def notify(text):
    if not shutil.which("notify-send"):
        return
    try:
        subprocess.run(
            ["notify-send", "-a", "Slayer Helper", "-i", "slayer-helper",
             "Slayer Helper", text],
            check=False,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        pass


COMMANDS = {
    "volume_down": ["pactl", "set-sink-volume", "@DEFAULT_SINK@", "-5%"],
    "volume_up": ["pactl", "set-sink-volume", "@DEFAULT_SINK@", "+5%"],
    "mute": ["pactl", "set-sink-mute", "@DEFAULT_SINK@", "toggle"],
    "micmute": ["pactl", "set-source-mute", "@DEFAULT_SOURCE@", "toggle"],
    "screenshot": ["gnome-screenshot", "--interactive"],
    "screen": ["sh", "-c", "sleep 0.5 && exec xset dpms force off"],
    "lock": ["cinnamon-screensaver-command", "--lock"],
}


def run_command(command):
    """Kullanıcı komutunu oturum yetkisiyle arka planda çalıştırır."""
    if command and command.strip():
        subprocess.Popen(command, shell=True, start_new_session=True)


def run_action(action, command=""):
    """Eylemi çalıştırır. ghelper ve overlay arayüzde işlenir (__main__)."""
    from . import client
    if action == "micmute":
        subprocess.run(COMMANDS["micmute"], check=False, timeout=5)
        try:
            out = subprocess.run(
                ["pactl", "get-source-mute", "@DEFAULT_SOURCE@"],
                capture_output=True, text=True, timeout=5,
                env={**os.environ, "LC_ALL": "C"},
            ).stdout.lower()
        except (OSError, subprocess.TimeoutExpired):
            out = ""
        if "yes" in out:
            notify(_("Mikrofon kapalı"))
        elif "no" in out:
            notify(_("Mikrofon açık"))
    elif action in COMMANDS:
        subprocess.Popen(COMMANDS[action], start_new_session=True)
    elif action == "custom":
        run_command(command)
    elif action == "play":
        _player("PlayPause")
    elif action in ("brightness_down", "brightness_up"):
        _brightness("StepDown" if action.endswith("down") else "StepUp")
    elif action == "performance":
        data = client.request("cycle_mode")
        cfg = data["config"]
        notify(cfg["modes"][cfg["mode"]]["name"])
    elif action == "fnlock":
        new_state = not client.request("status")["fn_lock"]
        client.request("set_fn_lock", enabled=new_state)
        notify(_("FN-Lock açık") if new_state else _("FN-Lock kapalı"))
    elif action in ("backlight_down", "backlight_up", "aura"):
        kbd = client.request("status")["config"]["keyboard"]
        color, level = kbd["color"], kbd["brightness"]
        if action == "aura":
            i = AURA_COLORS.index(color) if color in AURA_COLORS else -1
            color = AURA_COLORS[(i + 1) % len(AURA_COLORS)]
        else:
            level = min(4, max(0, level + (1 if action.endswith("up") else -1)))
        client.request("set_keyboard", color=color, brightness=level)
