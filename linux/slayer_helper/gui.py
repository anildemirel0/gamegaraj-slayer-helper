"""Slayer Helper GTK 3 ana pencere ve uygulama yaşam döngüsü."""

import copy
import os
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango

try:
    gi.require_version("XApp", "1.0")
    from gi.repository import XApp
except (ImportError, ValueError):
    XApp = None

if XApp is None:
    try:
        gi.require_version("AyatanaAppIndicator3", "0.1")
        from gi.repository import AyatanaAppIndicator3 as AppIndicator
    except (ImportError, ValueError):
        AppIndicator = None
else:
    AppIndicator = None

from . import VERSION, client, config, desktop, display, widgets
from .i18n import _

APP_ID = "io.github.slayerhelper"
ICON_NAME = "slayer-helper"
WIN_WIDTH = 425
WIN_PAD = 14
NOTE_CHARS = 45
AUTOSTART_PATH = os.path.expanduser("~/.config/autostart/slayer-helper.desktop")
AUTOSTART_CONTENT = (
    "[Desktop Entry]\n"
    "Type=Application\n"
    "Name=Slayer Helper\n"
    "Comment=Performance, fan, graphics and keyboard control\n"
    "Comment[tr]=Performans, fan, ekran kartı ve klavye denetimi\n"
    "Exec=slayer-helper --hidden\n"
    "Icon=slayer-helper\n"
    "Terminal=false\n"
    "X-GNOME-Autostart-enabled=true\n"
)

POLL_VISIBLE_MS = 1500
POLL_HIDDEN_MS = 15000
POLL_RECORD_MS = 4000  # gizliyken termal kayıt sürüyorsa
DEBOUNCE_MS = 350
GPU_TIMEOUT = 650

GPU_TITLES = {
    "intel": _("Sadece iGPU"),
    "on-demand": "iGPU + dGPU",
    "nvidia": _("Ayrıcalıklı dGPU"),
}
GPU_BUTTON_LABELS = {
    "eco": _("Eko"),
    "standard": _("Standart"),
    "ultimate": "Ultimate",
    "optimized": _("İyileştirilmiş"),
}
GPU_TIPS = {
    "eco": _("Pil tasarrufu için dGPU devre dışı bırakılır"),
    "standard": _("dGPU her zaman açık kalır"),
    "ultimate": _("Dizüstü ekranı doğrudan dGPU üstünden çalışır FPS artar"),
    "optimized": _("dGPU kullanılmadığında uyur, gerekince açılır"),
}
SCREEN_TIPS = {
    "auto": _("Pil tasarrufu için 60Hz kullanılır, şarja takıldığında eski haline gelir"),
    "low": _("Pil tasarrufu için 60Hz yenileme hızı"),
    "high": _("En düşük gecikme için en yüksek yenileme hızı"),
}
ERROR_LABELS = {
    "gpu": _("Ekran kartı"),
    "gpu_auto": _("Ekran kartı"),
    "gpu_tuning": _("GPU ayarı"),
    "profile": _("Güç profili"),
    "boost": _("CPU Artışı"),
    "power": _("Güç sınırı"),
    "fan": "Fan",
    "fan_release": "Fan",
    "keyboard": _("Klavye"),
    "fn_lock": "FN-Lock",
    "charge": _("Şarj sınırı"),
    "sensors": _("Sensörler"),
    "aspm": "PCIe ASPM",
    "net_sleep": _("Ağ uyandırma"),
    "nv_services": _("NVIDIA hizmeti"),
    "config": _("Ayarlar"),
}


def _fmt_hz(rate):
    return f"{int(round(rate))}Hz"


def _format_tray_tooltip(status):
    if status is None:
        return "Slayer Helper"
    cfg = status["config"]
    mode_name = cfg["modes"][cfg["mode"]]["name"]
    sensors = status.get("sensors") or {}
    parts = [mode_name]

    cpu_bits = []
    if sensors.get("cpu_temp") is not None:
        cpu_bits.append(f"{sensors['cpu_temp']}°C")
    if sensors.get("cpu_watts") is not None:
        cpu_bits.append(f"{sensors['cpu_watts']:.0f}W")
    if cpu_bits:
        parts.append(f"CPU {' '.join(cpu_bits)}")

    if sensors.get("gpu_temp") is not None:
        parts.append(f"GPU {sensors['gpu_temp']}°C")

    fan1, fan2 = sensors.get("fan1"), sensors.get("fan2")
    if fan1 is not None and fan2 is not None:
        parts.append(f"Fan {fan1}/{fan2} RPM")
    elif fan1 is not None:
        parts.append(f"Fan {fan1} RPM")
    elif fan2 is not None:
        parts.append(f"Fan {fan2} RPM")

    return " · ".join(parts)


def _is_autostart_enabled():
    try:
        with open(AUTOSTART_PATH, encoding="utf-8") as f:
            content = f.read()
    except OSError:
        return False
    enabled = True
    for line in content.splitlines():
        key, sep, val = line.strip().partition("=")
        if not sep:
            continue
        if key.strip() == "X-GNOME-Autostart-enabled" and val.strip().lower() == "false":
            enabled = False
        elif key.strip() == "Hidden" and val.strip().lower() == "true":
            enabled = False
    return enabled


def _bind_hover(widget, on_enter, on_leave):
    widget.add_events(Gdk.EventMask.ENTER_NOTIFY_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK)
    widget.connect("enter-notify-event", lambda *_: on_enter() or False)
    widget.connect("leave-notify-event", lambda *_: on_leave() or False)


def model_name():
    """Bilgisayarın kendi bildirdiği model adı."""
    try:
        with open("/sys/class/dmi/id/product_name", encoding="utf-8") as f:
            return f.read().strip().title() or "Slayer Helper"
    except OSError:
        return "Slayer Helper"


class SlayerApp(Gtk.Application):
    def __init__(self, hidden=False, action=None):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.FLAGS_NONE)
        self._start_hidden = hidden
        self._pending_action = action
        self._has_tray = XApp is not None or AppIndicator is not None

        self.window = None
        self.status = None
        self.prefs = desktop.load()

        self._fans_win = None
        self._extra_win = None
        self._overlay = None

        self._xapp_icon = None
        self._indicator = None
        self._tray_tooltip = None
        self._tray_modes_key = None
        self._tray_mode_items = {}
        self._tray_gpu_items = {}
        self._tray_overlay_item = None

        self._req_pool = ThreadPoolExecutor(max_workers=1)
        self._gpu_pool = ThreadPoolExecutor(max_workers=1)
        self._display_pool = ThreadPoolExecutor(max_workers=1)
        self._idle_pool = ThreadPoolExecutor(max_workers=1)

        self._updating = False
        self._poll_source = None
        self._poll_interval_ms = None
        self._poll_in_flight = False
        self._iconified = False
        self._idle_watch = desktop.IdleWatch(self._on_idle_changed)
        self._kbd_idle = False
        self._kbd_idle_reset_sent = False
        self._debounce_sources = {}
        self._in_flight = {}

        self._status_error = None
        self._cmd_error = None
        self._dismissed_error = None
        self._current_error = ""

        self._gpu_local_busy = False
        self._gpu_base_hint = ""
        self._gpu_hover_hint = ""

        self._display_info = None
        self._last_ac = None
        self._last_mode = None
        self._last_kbd_brightness = 2

    def do_startup(self):
        Gtk.Application.do_startup(self)
        GLib.set_application_name("Slayer Helper")
        GLib.set_prgname(ICON_NAME)
        widgets.init_theme()

        for name, handler in (
            ("toggle-window", self._action_toggle_window),
            ("toggle-overlay", self._action_toggle_overlay),
        ):
            act = Gio.SimpleAction.new(name, None)
            act.connect("activate", handler)
            self.add_action(act)

        try:
            desktop.bind_key(self.prefs["fnf5"])
        except RuntimeError:
            pass  # Cinnamon değil; Ek Ayarlar'da seçilince hata gösterilir

        self._build_window()
        if self._has_tray:
            self._build_tray()
        self._refresh_autostart()
        if self.prefs.get("overlay"):
            self._ensure_overlay().update(self.status)
            self._overlay.show_all()
            self._update_overlay_ui(True)
        desktop.on_power_change(self._on_power_change)
        self._poll_status()
        self._query_display()

    def do_activate(self):
        if self._pending_action:
            action, self._pending_action = self._pending_action, None
            if action == "toggle-window":
                self._start_hidden = False
                self._show_window()
                return
            if action == "toggle-overlay":
                self._start_hidden = False
                if self._overlay is None or not self._overlay.get_visible():
                    self.toggle_overlay()
                self._sync_poll_interval()
                return
        if self._start_hidden and self._has_tray:
            self._start_hidden = False
            self._sync_poll_interval()
            return
        self._start_hidden = False
        self._show_window()

    def do_shutdown(self):
        if self._poll_source is not None:
            GLib.source_remove(self._poll_source)
            self._poll_source = None
            self._poll_interval_ms = None
        for source_id in self._debounce_sources.values():
            GLib.source_remove(source_id)
        self._debounce_sources.clear()
        if self._kbd_idle:
            self._kbd_idle = False
            try:
                client.request("set_keyboard_idle", timeout=2, idle=False)
            except client.ServiceError:
                pass
        self._req_pool.shutdown(wait=False, cancel_futures=True)
        self._gpu_pool.shutdown(wait=False, cancel_futures=True)
        self._display_pool.shutdown(wait=False, cancel_futures=True)
        self._idle_pool.shutdown(wait=False, cancel_futures=True)
        Gtk.Application.do_shutdown(self)

    # --- App sözleşmesi ---

    def send(self, key, cmd, **params):
        self._in_flight[key] = self._in_flight.get(key, 0) + 1

        def work():
            try:
                status = client.request(cmd, **params)
                err = None
            except client.ServiceError as e:
                status = None
                err = str(e)
            GLib.idle_add(self._on_cmd_done, key, status, err)

        self._req_pool.submit(work)

    def debounce(self, key, func):
        source_id = self._debounce_sources.pop(key, None)
        if source_id is not None:
            GLib.source_remove(source_id)

        def fire():
            self._debounce_sources.pop(key, None)
            func()
            return False

        self._debounce_sources[key] = GLib.timeout_add(DEBOUNCE_MS, fire)

    def is_locked(self, key):
        return key in self._debounce_sources or self._in_flight.get(key, 0) > 0

    def set_pref(self, name, value):
        self.prefs[name] = value
        try:
            desktop.save(self.prefs)
        except OSError as e:
            self.show_error(_(f"Ayarlar kaydedilemedi: {e}"))
        if name == "topmost" and self.window is not None:
            self.window.set_keep_above(bool(value))
        elif name in ("kbd_timeout_ac", "kbd_timeout_battery"):
            self._sync_idle_timer()
        elif name == "overlay_corner" and self._overlay is not None and self._overlay.get_visible():
            self._overlay._place()

    def show_error(self, text):
        self._cmd_error = text
        self._dismissed_error = None
        self._update_errors()

    def toggle_overlay(self):
        overlay = self._ensure_overlay()
        visible = not overlay.get_visible()
        if visible:
            overlay.update(self.status)
            overlay.show_all()
        else:
            overlay.hide()
        self.set_pref("overlay", visible)
        self._update_overlay_ui(visible)
        self._sync_poll_interval()

    def confirm(self, parent, title, text, ok_label):
        dialog = Gtk.MessageDialog(
            transient_for=parent or self.window,
            modal=True,
            message_type=Gtk.MessageType.WARNING,
            buttons=Gtk.ButtonsType.NONE,
            text=title,
        )
        dialog.format_secondary_text(text)
        dialog.add_button(_("Vazgeç"), Gtk.ResponseType.CANCEL)
        dialog.add_button(ok_label, Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.CANCEL)
        response = dialog.run()
        dialog.destroy()
        return response == Gtk.ResponseType.OK

    # --- yan pencereler ve eylemler ---

    def _ensure_overlay(self):
        if self._overlay is None:
            from .overlay import Overlay
            self._overlay = Overlay(self)
        return self._overlay

    def _toggle_fans(self):
        if self._fans_win is not None and self._fans_win.get_visible():
            self._fans_win._save_mode_command()
            self._fans_win.hide()
            self._sync_poll_interval()
            return
        if self._fans_win is None:
            from .fans import FansWindow
            self._fans_win = FansWindow(self)
            self._dock(self._fans_win)
        self._fans_win.update(self.status)
        self._fans_win.show_all()
        widgets.place_left_of(self._fans_win, self.window)
        self._sync_poll_interval()

    def _toggle_extra(self):
        if self._extra_win is not None and self._extra_win.get_visible():
            self._extra_win._save_fnf5_command()
            self._extra_win.hide()
            self._sync_poll_interval()
            return
        if self._extra_win is None:
            from .extra import ExtraWindow
            self._extra_win = ExtraWindow(self)
            self._dock(self._extra_win)
        self._extra_win.update(self.status)
        self._extra_win.show_all()
        widgets.place_left_of(self._extra_win, self.window)
        self._sync_poll_interval()

    def _dock(self, side):
        widgets.on_resize(side, lambda: widgets.place_left_of(side, self.window))

    def _update_overlay_ui(self, visible):
        self._overlay_btn.set_fill(widgets.ECO if visible else None)
        if self._tray_overlay_item is not None:
            prev, self._updating = self._updating, True
            try:
                self._tray_overlay_item.set_active(visible)
            finally:
                self._updating = prev

    def _action_toggle_window(self, _action, _param):
        if self.window.get_visible() and self.window.is_active():
            self._hide_window()
        else:
            self._show_window()

    def _action_toggle_overlay(self, _action, _param):
        self.toggle_overlay()

    # --- ana pencere kurulumu ---

    def _build_window(self):
        win = Gtk.ApplicationWindow(application=self, title=f"G-Helper - {model_name()}")
        win.set_icon_name(ICON_NAME)
        win.set_resizable(False)
        win.set_keep_above(bool(self.prefs.get("topmost")))
        win.get_style_context().add_class("gh-window")
        win.connect("delete-event", self._on_delete_event)
        win.connect("window-state-event", self._on_window_state)
        widgets.on_resize(win, self._place_bottom_right)
        self.window = win

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scrolled.set_shadow_type(Gtk.ShadowType.NONE)
        scrolled.set_propagate_natural_width(True)
        scrolled.set_propagate_natural_height(True)
        win.add(scrolled)
        self._scrolled = scrolled

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        body.set_margin_top(WIN_PAD)
        body.set_margin_bottom(WIN_PAD)
        body.set_margin_start(WIN_PAD)
        body.set_margin_end(WIN_PAD)
        body.set_size_request(WIN_WIDTH - 2 * WIN_PAD, -1)
        scrolled.add(body)

        # 0. Hata satırı
        self._error_box = Gtk.EventBox()
        self._error_box.set_no_show_all(True)
        self._error_box.connect("button-press-event", self._on_error_clicked)
        self._error_label = widgets.label("", "gh-error", wrap=True)
        self._error_label.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        self._error_label.set_width_chars(NOTE_CHARS)  # yoksa GTK yüksekliği tek harfe göre hesaplar
        self._error_label.set_max_width_chars(NOTE_CHARS)
        self._error_label.set_hexpand(True)
        self._error_label.show()
        self._error_box.add(self._error_label)
        body.pack_start(self._error_box, False, False, 0)

        body.pack_start(self._build_perf_section(), False, False, 0)
        body.pack_start(self._build_gpu_section(), False, False, 0)
        body.pack_start(self._build_screen_section(), False, False, 0)
        body.pack_start(self._build_keyboard_section(), False, False, 0)
        body.pack_start(self._build_battery_section(), False, False, 0)
        body.pack_start(self._build_startup_section(), False, False, 0)
        self._missing_label = widgets.label("", "gh-muted", wrap=True)
        self._missing_label.set_width_chars(NOTE_CHARS)  # yoksa GTK yüksekliği tek harfe göre hesaplar
        self._missing_label.set_max_width_chars(NOTE_CHARS)
        self._missing_label.set_hexpand(True)
        self._missing_label.set_no_show_all(True)
        body.pack_start(self._missing_label, False, False, 0)
        ver_box = Gtk.EventBox()
        ver_box.set_visible_window(False)
        ver_box.set_halign(Gtk.Align.START)
        ver_box.connect("button-press-event", self._on_about_clicked)
        ver_box.connect(
            "realize",
            lambda w: w.get_window() and w.get_window().set_cursor(
                Gdk.Cursor.new_from_name(w.get_display(), "pointer")
            ),
        )
        self._version_label = widgets.label(_(f"Sürüm: {VERSION}"), "gh-link")
        ver_box.add(self._version_label)
        body.pack_start(ver_box, False, False, 0)
        body.pack_start(self._build_footer(), False, False, 0)

        scrolled.show_all()
        self._set_controls_enabled(False)

    def _build_perf_section(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self._cpu_sensor_lbl = widgets.label("", xalign=1.0)
        head, self._perf_title = widgets.header("gauge", _("Performans Modu"), self._cpu_sensor_lbl)
        self._perf_title.set_ellipsize(Pango.EllipsizeMode.END)
        self._perf_title.set_max_width_chars(1)
        self._perf_title.set_xalign(0)
        head.set_child_packing(self._perf_title, True, True, 0, Gtk.PackType.START)
        box.pack_start(head, False, False, 0)

        row = Gtk.Box(spacing=6, homogeneous=True)
        self._mode_buttons = {}
        for mode, text in (("silent", _("Sessiz")), ("balanced", _("Dengeli")), ("turbo", "Turbo")):
            btn = widgets.RButton(text, icon=mode, accent=widgets.MODE_COLORS[mode], height=60)
            btn.connect("clicked", lambda _b, m=mode: self._on_mode_clicked(m))
            row.pack_start(btn, True, True, 0)
            self._mode_buttons[mode] = btn

        self._fans_btn = widgets.RButton(
            _("Fanlar + Güç"), icon="fans", accent=widgets.CUSTOM, secondary=True, height=60
        )
        self._fans_btn.connect("clicked", lambda *_: self._toggle_fans())
        row.pack_start(self._fans_btn, True, True, 0)
        box.pack_start(row, False, False, 0)
        return box

    def _build_gpu_section(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self._gpu_sensor_lbl = widgets.label("", xalign=1.0)
        head, self._gpu_title = widgets.header("gpu", _("GPU Modu"), self._gpu_sensor_lbl)
        box.pack_start(head, False, False, 0)

        row = Gtk.Box(spacing=6, homogeneous=True)
        self._gpu_buttons = {}
        specs = (
            ("eco", widgets.ECO),
            ("standard", widgets.STANDARD),
            ("ultimate", widgets.TURBO),
            ("optimized", widgets.STANDARD),
        )
        for key, accent in specs:
            btn = widgets.RButton(GPU_BUTTON_LABELS[key], icon=key, accent=accent, height=60)
            btn.connect("clicked", lambda _b, k=key: self._on_gpu_clicked(k))
            _bind_hover(
                btn,
                lambda k=key: self._set_gpu_hover(GPU_TIPS[k]),
                lambda: self._set_gpu_hover(""),
            )
            row.pack_start(btn, True, True, 0)
            self._gpu_buttons[key] = btn
        box.pack_start(row, False, False, 0)

        self._gpu_hint = widgets.label("", "gh-muted", wrap=True)
        self._gpu_hint.set_valign(Gtk.Align.START)
        self._gpu_hint.set_size_request(-1, 34)
        box.pack_start(self._gpu_hint, False, False, 0)
        return box

    def _build_screen_section(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_no_show_all(True)
        head, self._screen_title = widgets.header("screen", _("Laptop Ekranı"))
        head.show_all()
        box.pack_start(head, False, False, 0)

        row = Gtk.Box(spacing=6, homogeneous=True)
        self._screen_buttons = {}
        for key, text in (("auto", _("Otomatik")), ("low", "60Hz"), ("high", "180Hz")):
            btn = widgets.RButton(text, accent=widgets.GRAY, height=36)
            btn.connect("clicked", lambda _b, k=key: self._on_screen_clicked(k))
            _bind_hover(
                btn,
                lambda k=key: self._screen_hint.set_text(SCREEN_TIPS[k]),
                lambda: self._screen_hint.set_text(""),
            )
            row.pack_start(btn, True, True, 0)
            self._screen_buttons[key] = btn
        # 4 sütunluk ızgaranın ilk 3 sütununu doldur.
        row.pack_start(Gtk.Box(), True, True, 0)
        row.show_all()
        box.pack_start(row, False, False, 0)

        self._screen_hint = widgets.label("", "gh-muted", wrap=True)
        self._screen_hint.set_valign(Gtk.Align.START)
        self._screen_hint.set_size_request(-1, 34)
        self._screen_hint.show()
        box.pack_start(self._screen_hint, False, False, 0)
        self._screen_box = box
        return box

    def _build_keyboard_section(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        right = Gtk.Box(spacing=6)
        self._overlay_btn = widgets.RButton(_("Yer Paylaşımı"), secondary=True, height=24)
        self._overlay_btn.connect("clicked", lambda *_: self.toggle_overlay())
        self._fnlock_btn = widgets.RButton("FN-Lock", secondary=True, height=24)
        self._fnlock_btn.connect("clicked", lambda *_: self._on_fnlock_clicked())
        right.pack_start(self._overlay_btn, False, False, 0)
        right.pack_start(self._fnlock_btn, False, False, 0)
        head, _w = widgets.header("keyboard", _("Laptop Klavyesi"), right)
        box.pack_start(head, False, False, 0)

        row = Gtk.Box(spacing=6, homogeneous=True)
        self._kbd_combo = widgets.combo(
            [("on", _("Sabit")), ("off", _("Kapalı"))], self._on_kbd_mode_changed
        )
        self._kbd_combo.set_size_request(-1, 32)
        self._kbd_color_btn = widgets.RButton(_("Renk"), height=32)
        self._kbd_color_btn.connect("clicked", lambda *_: self._on_kbd_color_clicked())
        self._extra_btn = widgets.RButton(
            _("Ek Özellikler"), icon="settings", secondary=True, height=32
        )
        self._extra_btn.connect("clicked", lambda *_: self._toggle_extra())
        row.pack_start(self._kbd_combo, True, True, 0)
        row.pack_start(self._kbd_color_btn, True, True, 0)
        row.pack_start(self._extra_btn, True, True, 0)
        box.pack_start(row, False, False, 0)
        return box

    def _build_battery_section(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self._bat_watts_lbl = widgets.label("", xalign=1.0)
        head, self._bat_title = widgets.header("battery", _("Pil Şarj Limiti"), self._bat_watts_lbl)
        box.pack_start(head, False, False, 0)

        row = Gtk.Box(spacing=8)
        self._charge_slider = widgets.Slider(40, 100, 5)
        self._charge_slider.connect("changed", self._on_charge_changed)
        self._charge_slider.connect("committed", self._on_charge_committed)
        self._charge_full_btn = widgets.RButton("100%", accent=widgets.ECO, secondary=True, height=26)
        self._charge_full_btn.set_tooltip_text(_("Tek seferlik %100'e kadar şarj"))
        self._charge_full_btn.set_size_request(54, 26)
        self._charge_full_btn.connect("clicked", lambda *_: self._on_charge_full_clicked())
        row.pack_start(self._charge_slider, True, True, 0)
        row.pack_start(self._charge_full_btn, False, False, 0)
        box.pack_start(row, False, False, 0)
        return box

    def _build_startup_section(self):
        row = Gtk.Box(spacing=8)
        self._autostart_chk = Gtk.CheckButton(label=_("Başlangıçta Çalıştır"))
        self._autostart_chk.connect("toggled", self._on_autostart_toggled)
        self._bat_pct_lbl = widgets.label("", "gh-muted", xalign=1.0)
        row.pack_start(self._autostart_chk, False, False, 0)
        row.pack_end(self._bat_pct_lbl, False, False, 0)
        return row

    def _build_footer(self):
        row = Gtk.Box(spacing=6, homogeneous=True)
        self._updates_btn = widgets.RButton(
            _("Güncellemeler"), icon="updates", secondary=True, height=32
        )
        self._updates_btn.set_no_show_all(True)
        self._updates_btn.set_visible(shutil.which("mintupdate") is not None)
        self._updates_btn.connect("clicked", lambda *_: self._on_updates_clicked())
        quit_btn = widgets.RButton(_("Çıkış"), icon="quit", secondary=True, height=32)
        quit_btn.connect("clicked", lambda *_: self.quit())
        row.pack_start(self._updates_btn, True, True, 0)
        row.pack_start(quit_btn, True, True, 0)
        return row

    # --- tepsi ---

    def _build_tray(self):
        if XApp is not None:
            icon = XApp.StatusIcon()
            icon.set_name(APP_ID)
            icon.set_icon_name(ICON_NAME)
            icon.set_tooltip_text("Slayer Helper")
            icon.set_visible(True)
            icon.connect("activate", self._on_tray_activate)
            self._xapp_icon = icon
        elif AppIndicator is not None:
            indicator = AppIndicator.Indicator.new(
                APP_ID, ICON_NAME, AppIndicator.IndicatorCategory.APPLICATION_STATUS
            )
            indicator.set_status(AppIndicator.IndicatorStatus.ACTIVE)
            self._indicator = indicator
        modes = [(m, label) for m, label in config.MODES.items()]
        self._rebuild_tray_menu(modes, None)

    def _on_tray_activate(self, _icon, button, _time):
        if button == 1:
            self._action_toggle_window(None, None)

    def _update_tray_tooltip(self, status):
        if self._xapp_icon is None:
            return
        tip = _format_tray_tooltip(status)
        if tip != self._tray_tooltip:
            self._tray_tooltip = tip
            self._xapp_icon.set_tooltip_text(tip)

    def _rebuild_tray_menu(self, modes, active_mode):
        if self._xapp_icon is None and self._indicator is None:
            return
        self._tray_modes_key = tuple(modes)
        self._tray_mode_items = {}
        self._tray_gpu_items = {}

        menu = Gtk.Menu()
        show_item = Gtk.MenuItem(label=_("Göster"))
        show_item.connect("activate", lambda *_: self._show_window())
        menu.append(show_item)
        menu.append(Gtk.SeparatorMenuItem())

        has_status = self.status is not None
        first = None
        for mode_id, name in modes:
            if first is None:
                item = Gtk.RadioMenuItem.new_with_label(None, name)
                first = item
            else:
                item = Gtk.RadioMenuItem.new_with_label_from_widget(first, name)
            item.set_active(mode_id == active_mode)
            item.set_sensitive(has_status)
            item.connect("toggled", self._on_tray_mode_toggled, mode_id)
            self._tray_mode_items[mode_id] = item
            menu.append(item)

        menu.append(Gtk.SeparatorMenuItem())
        gpu_root = Gtk.MenuItem(label=_("GPU Modu"))
        gpu_menu = Gtk.Menu()
        first_gpu = None
        for key in ("eco", "standard", "ultimate", "optimized"):
            if first_gpu is None:
                item = Gtk.RadioMenuItem.new_with_label(None, GPU_BUTTON_LABELS[key])
                first_gpu = item
            else:
                item = Gtk.RadioMenuItem.new_with_label_from_widget(
                    first_gpu, GPU_BUTTON_LABELS[key]
                )
            item.set_sensitive(has_status)
            item.connect("toggled", self._on_tray_gpu_toggled, key)
            self._tray_gpu_items[key] = item
            gpu_menu.append(item)
        gpu_root.set_submenu(gpu_menu)
        menu.append(gpu_root)

        menu.append(Gtk.SeparatorMenuItem())
        overlay_item = Gtk.CheckMenuItem(label=_("Yer Paylaşımı"))
        overlay_item.set_active(self._overlay is not None and self._overlay.get_visible())
        overlay_item.connect("toggled", self._on_tray_overlay_toggled)
        self._tray_overlay_item = overlay_item
        menu.append(overlay_item)

        quit_item = Gtk.MenuItem(label=_("Çıkış"))
        quit_item.connect("activate", lambda *_: self.quit())
        menu.append(quit_item)

        menu.show_all()
        menu.connect("map", lambda *_: self._poll_status())  # gizliyken seyrek yokluyoruz
        if self._xapp_icon is not None:
            self._xapp_icon.set_secondary_menu(menu)
        elif self._indicator is not None:
            self._indicator.set_menu(menu)

    # --- pencere görünürlüğü ve konumlandırma ---

    def _update_max_height(self):
        display_obj = self.window.get_display()
        monitor = display_obj.get_primary_monitor() or display_obj.get_monitor(0)
        if monitor is not None:
            area = monitor.get_workarea()
            self._scrolled.set_max_content_height(max(300, area.height - 60))

    def _place_bottom_right(self):
        if not self.window.get_visible():
            return False
        display_obj = self.window.get_display()
        gdk_win = self.window.get_window()
        monitor = (
            display_obj.get_monitor_at_window(gdk_win)
            if gdk_win is not None
            else (display_obj.get_primary_monitor() or display_obj.get_monitor(0))
        )
        if monitor is None:
            return False
        area = monitor.get_workarea()
        w, h = self.window.get_size()
        if gdk_win is not None:
            frame = gdk_win.get_frame_extents()
            w, h = max(w, frame.width), max(h, frame.height)
        x = area.x + area.width - w - 10
        y = area.y + area.height - h - 10
        self.window.move(max(area.x, x), max(area.y, y))
        return False

    def _show_window(self):
        was_visible = self.window.get_visible()
        self._update_max_height()
        if not was_visible:
            self.window.set_focus(None)
            GLib.idle_add(self._scrolled.get_vadjustment().set_value, 0)
        self.window.deiconify()
        self.window.show()
        self.window.present()
        if not was_visible:
            GLib.idle_add(self._place_bottom_right)
        self._sync_poll_interval()
        self._poll_status()
        self._query_display()

    def _hide_window(self):
        if self._fans_win is not None and self._fans_win.get_visible():
            self._fans_win._save_mode_command()
            self._fans_win.hide()
        if self._extra_win is not None and self._extra_win.get_visible():
            self._extra_win._save_fnf5_command()
            self._extra_win.hide()
        self.window.hide()
        self._sync_poll_interval()

    def _on_delete_event(self, _window, _event):
        if self._has_tray:
            self._hide_window()
            return True
        return False

    # --- servis yoklama ---

    def _poll_interval(self):
        visible = (
            (self.window is not None and self.window.get_visible() and not self._iconified)
            or (self._fans_win is not None and self._fans_win.get_visible())
            or (self._extra_win is not None and self._extra_win.get_visible())
            or (self._overlay is not None and self._overlay.get_visible())
        )
        if visible:
            return POLL_VISIBLE_MS
        if self._fans_win is not None and self._fans_win.recording:
            return POLL_RECORD_MS
        return POLL_HIDDEN_MS

    def _on_window_state(self, _window, event):
        iconified = bool(event.new_window_state & Gdk.WindowState.ICONIFIED)
        if iconified != self._iconified:
            self._iconified = iconified
            self._sync_poll_interval()
            if not iconified:
                self._poll_status()
        return False

    def _on_power_change(self):
        # Servis güç kaynağına en geç 3 sn'de bir bakıyor; taze durum isteyelim.
        GLib.timeout_add(1300, lambda: self._poll_status() or False)

    def _sync_poll_interval(self):
        self._schedule_poll(self._poll_interval())

    def _schedule_poll(self, interval_ms):
        if self._poll_source is not None and self._poll_interval_ms == interval_ms:
            return
        if self._poll_source is not None:
            GLib.source_remove(self._poll_source)
        self._poll_interval_ms = interval_ms
        self._poll_source = GLib.timeout_add(interval_ms, self._on_poll_timer)

    def _on_poll_timer(self):
        self._poll_status()
        return True

    def _poll_status(self):
        if self._poll_in_flight:
            return
        self._poll_in_flight = True

        def work():
            try:
                status = client.request("status")
                err = None
            except client.ServiceError as e:
                status = None
                err = str(e)
            GLib.idle_add(self._on_poll_done, status, err)

        self._req_pool.submit(work)

    def _on_poll_done(self, status, err):
        self._poll_in_flight = False
        if err is not None:
            self._status_error = err
            self.status = None
            self._clear_status_ui()
            self._update_errors()
            return False
        self._status_error = None
        self.status = status
        self._apply_status(status)
        return False

    def _on_cmd_done(self, key, status, err):
        remaining = self._in_flight.get(key, 1) - 1
        if remaining > 0:
            self._in_flight[key] = remaining
        else:
            self._in_flight.pop(key, None)

        if err is not None:
            if key != "keyboard_idle":
                self._cmd_error = err
                self._dismissed_error = None
            if self.status is not None:
                self._apply_status(self.status)
            else:
                self._update_errors()
            return False

        if key != "keyboard_idle":
            self._cmd_error = None
        self._status_error = None
        self.status = status
        self._apply_status(status)
        return False

    # --- arayüz güncelleme ---

    def _set_controls_enabled(self, enabled):
        for btn in self._mode_buttons.values():
            btn.set_sensitive(enabled)
        for btn in self._gpu_buttons.values():
            btn.set_sensitive(enabled)
        for item in self._tray_mode_items.values():
            item.set_sensitive(enabled)
        for item in self._tray_gpu_items.values():
            item.set_sensitive(enabled)
        self._fnlock_btn.set_sensitive(enabled)
        self._kbd_combo.set_sensitive(enabled)
        self._kbd_color_btn.set_sensitive(enabled)
        self._charge_slider.set_sensitive(enabled)
        self._charge_full_btn.set_sensitive(enabled)

    def _clear_status_ui(self):
        self._cpu_sensor_lbl.set_text("")
        self._gpu_sensor_lbl.set_text("")
        self._bat_watts_lbl.set_text("")
        self._bat_pct_lbl.set_text("")
        self._bat_pct_lbl.set_tooltip_text(None)
        self._perf_title.set_text(_("Performans Modu"))
        self._gpu_title.set_text(_("GPU Modu"))
        self._gpu_base_hint = ""
        self._refresh_gpu_hint()
        self._set_controls_enabled(False)
        self._update_tray_tooltip(None)
        if self._fans_win is not None and self._fans_win.get_visible():
            self._fans_win.update(None)
        if self._extra_win is not None and self._extra_win.get_visible():
            self._extra_win.update(None)
        if self._overlay is not None and self._overlay.get_visible():
            self._overlay.update(None)

    def _update_errors(self):
        messages = []
        if self._status_error:
            messages.append(self._status_error)
        if self._cmd_error and self._cmd_error not in messages:
            messages.append(self._cmd_error)
        if self.status is not None:
            if not self.status.get("ec") and self.status.get("ec_present", True):
                messages.append(_("EC modülü yüklenmedi"))
            for key, text in (self.status.get("errors") or {}).items():
                messages.append(f"{ERROR_LABELS.get(key, key)}: {text}")

        joined = "\n".join(messages)
        if joined != self._current_error:
            self._current_error = joined
            if self._dismissed_error and self._dismissed_error != joined:
                self._dismissed_error = None
        if joined and joined != self._dismissed_error:
            self._error_label.set_text(joined)
            self._error_box.set_visible(True)
        else:
            self._error_box.set_visible(False)

    def _update_missing(self, status):
        """Bu bilgisayarda olmayan donanım hata değildir; altta sade bir not olur."""
        missing = []
        if not status.get("ec_present", True):
            missing.append(_("fan, klavye ışığı ve şarj sınırı"))
        if not (status.get("gpu") or {}).get("switchable", True):
            missing.append(_("ekran kartı modu"))
        profiles = status.get("profiles")
        if profiles and "performance" not in profiles:
            missing.append(_("Turbo güç profili (Dengeli kullanılır)"))
        self._missing_label.set_text(_("Bu bilgisayarda desteklenmiyor: ") + ", ".join(missing))
        self._missing_label.set_visible(bool(missing))

    def _refresh_gpu_hint(self):
        self._gpu_hint.set_text(self._gpu_hover_hint or self._gpu_base_hint)

    def _set_gpu_hover(self, text):
        self._gpu_hover_hint = text
        self._refresh_gpu_hint()

    def _apply_status(self, status):
        ec_ok = bool(status.get("ec"))
        cfg = status["config"]
        mode = cfg["mode"]
        mode_cfg = cfg["modes"][mode]
        sensors = status.get("sensors") or {}
        battery = status.get("battery") or {}
        gpu = status.get("gpu") or {}
        ac = bool(status.get("ac"))

        self._version_label.set_text(_(f"Sürüm: {status.get('version', VERSION)}"))
        self._update_missing(status)

        if not self._kbd_idle_reset_sent and ec_ok:
            self._kbd_idle_reset_sent = True
            self.send("keyboard_idle", "set_keyboard_idle", idle=False)

        ac_changed = self._last_ac is not None and ac != self._last_ac
        mode_changed = self._last_mode is not None and mode != self._last_mode
        self._last_mode = mode
        mode_cmds = self.prefs.get("mode_commands") or {}
        if any(k not in cfg["modes"] for k in mode_cmds):
            mode_cmds = {k: v for k, v in mode_cmds.items() if k in cfg["modes"]}
            self.set_pref("mode_commands", mode_cmds)
        if ac_changed and mode_changed:
            self._idle_pool.submit(desktop.notify, mode_cfg["name"])
        if mode_changed:
            cmd = mode_cmds.get(mode, "")
            if cmd.strip():
                try:
                    desktop.run_command(cmd)
                except OSError as e:
                    self.show_error(_(f"Mod komutu çalıştırılamadı: {e}"))

        # Güç kaynağı değişince otomatik ekran hızı uygula
        if self._last_ac is None or ac != self._last_ac:
            self._last_ac = ac
            if self.prefs.get("auto_screen") and self._display_info is not None:
                self._apply_auto_screen(ac)

        # Sensör metinleri
        cpu_parts = []
        if sensors.get("cpu_temp") is not None:
            cpu_parts.append(f"CPU: {sensors['cpu_temp']}°C")
        if sensors.get("fan1") is not None:
            cpu_parts.append(f"Fan: {sensors['fan1']}RPM")
        self._cpu_sensor_lbl.set_text("  ".join(cpu_parts))

        gpu_parts = []
        if sensors.get("gpu_temp") is not None:
            gpu_parts.append(f"GPU: {sensors['gpu_temp']}°C")
        if sensors.get("fan2") is not None:
            gpu_parts.append(f"Fan: {sensors['fan2']}RPM")
        self._gpu_sensor_lbl.set_text("  ".join(gpu_parts))

        # Pil metinleri
        bstatus = battery.get("status")
        watts = battery.get("watts")
        if bstatus == "Discharging" and watts is not None:
            self._bat_watts_lbl.set_text(_(f"Deşarj: {watts:.1f}W"))
        elif bstatus == "Charging" and watts is not None:
            self._bat_watts_lbl.set_text(_(f"Şarj: {watts:.1f}W"))
        else:
            self._bat_watts_lbl.set_text("")

        pct = battery.get("percent")
        self._bat_pct_lbl.set_text("" if pct is None else _(f"Şarj: %{pct}"))
        health = battery.get("health")
        self._bat_pct_lbl.set_tooltip_text(None if health is None else _(f"Pil Sağlığı: %{health}"))

        self._updating = True
        try:
            # Performans modu ve tepsi
            modes_list = [(k, v["name"]) for k, v in cfg["modes"].items()]
            if (self._xapp_icon is not None or self._indicator is not None) and (
                tuple(modes_list) != self._tray_modes_key
            ):
                self._rebuild_tray_menu(modes_list, mode)

            for btn in self._mode_buttons.values():
                btn.set_sensitive(True)
            for item in self._tray_mode_items.values():
                item.set_sensitive(True)
            if not self.is_locked("mode"):
                custom = mode not in config.MODES
                plus = "+" if mode_cfg.get("fan_enabled") or mode_cfg.get("power_enabled") else ""
                self._perf_title.set_text(_(f"Performans Modu: {mode_cfg['name']}{plus}"))
                for m, btn in self._mode_buttons.items():
                    btn.set_active(not custom and m == mode)
                self._fans_btn.set_active(custom)
                tray_item = self._tray_mode_items.get(mode)
                if tray_item is not None and not tray_item.get_active():
                    tray_item.set_active(True)

            # GPU modu
            gpu_mode = gpu.get("mode")
            gpu_busy = self._gpu_local_busy or bool(gpu.get("busy"))
            gpu_title = GPU_TITLES.get(gpu_mode)
            self._gpu_title.set_text(_(f"GPU Modu: {gpu_title}") if gpu_title else _("GPU Modu"))
            if gpu_busy:
                self._gpu_base_hint = _("Değiştiriliyor…")
            elif gpu.get("reboot_required"):
                self._gpu_base_hint = _("Değişiklik yeniden başlatınca etkinleşir")
            else:
                self._gpu_base_hint = ""
            self._refresh_gpu_hint()

            if not self.is_locked("gpu_auto"):
                active_key = None
                if gpu_mode == "intel":
                    active_key = "eco"
                elif gpu_mode == "nvidia":
                    active_key = "ultimate"
                elif gpu_mode == "on-demand":
                    active_key = "optimized" if cfg.get("gpu_auto") else "standard"
                for k, btn in self._gpu_buttons.items():
                    btn.set_active(k == active_key)
                for k, item in self._tray_gpu_items.items():
                    if item.get_active() != (k == active_key):
                        item.set_active(k == active_key)
            gpu_ok = not gpu_busy and gpu.get("switchable", True)
            for btn in self._gpu_buttons.values():
                btn.set_sensitive(gpu_ok)
            for item in self._tray_gpu_items.values():
                item.set_sensitive(gpu_ok)

            # Klavye ve FN-Lock
            fn_lock = status.get("fn_lock")
            self._fnlock_btn.set_sensitive(ec_ok and fn_lock is not None)
            if not self.is_locked("fn_lock"):
                self._fnlock_btn.set_fill(widgets.STANDARD if fn_lock else None)

            self._kbd_combo.set_sensitive(ec_ok)
            self._kbd_color_btn.set_sensitive(ec_ok)
            if not self.is_locked("keyboard"):
                kbd = cfg["keyboard"]
                brightness = kbd["brightness"]
                if brightness > 0:
                    self._last_kbd_brightness = brightness
                self._kbd_combo.set_active_id("off" if brightness == 0 else "on")
                r, g, b = kbd["color"]
                self._kbd_color_btn.set_swatch(f"#{r:02X}{g:02X}{b:02X}")

            # Pil şarj limiti
            self._charge_slider.set_sensitive(ec_ok)
            self._charge_full_btn.set_sensitive(ec_ok)
            if not self.is_locked("charge") and not self._charge_slider.dragging:
                limit = cfg["charge_limit"]
                self._charge_slider.set_value(limit)
                self._bat_title.set_text(_(f"Pil Şarj Limiti: %{limit}"))
            if not self.is_locked("charge_full"):
                self._charge_full_btn.set_active(bool(status.get("charge_full")))
        finally:
            self._updating = False

        self._update_errors()
        self._update_tray_tooltip(status)
        self._sync_idle_timer()

        # Açık yan pencereleri ve yer paylaşımını güncelle
        if self._fans_win is not None and self._fans_win.get_visible():
            self._fans_win.update(status)
        if self._extra_win is not None and self._extra_win.get_visible():
            self._extra_win.update(status)
        if self._overlay is not None and self._overlay.get_visible():
            self._overlay.update(status)

    # --- kullanıcı etkileşimleri ---

    def _on_error_clicked(self, _box, _event):
        self._dismissed_error = self._current_error
        self._error_box.set_visible(False)
        return True

    def _on_about_clicked(self, _box, event):
        if event.button != 1:
            return False
        dialog = Gtk.AboutDialog(transient_for=self.window, modal=True)
        dialog.set_program_name("Slayer Helper")
        dialog.set_version(self.status.get("version", VERSION) if self.status else VERSION)
        dialog.set_comments(_("G-Helper'ın GameGaraj Slayer için Linux uyarlaması"))
        dialog.set_website("https://github.com/seerge/g-helper")
        dialog.set_website_label("https://github.com/seerge/g-helper")
        dialog.set_logo_icon_name(ICON_NAME)
        dialog.run()
        dialog.destroy()
        return True

    def _on_mode_clicked(self, mode):
        if self._updating:
            return
        self._change_mode(mode)

    def _on_tray_mode_toggled(self, item, mode):
        if self._updating or not item.get_active():
            return
        self._change_mode(mode)

    def _on_tray_gpu_toggled(self, item, key):
        if self._updating or not item.get_active():
            return

        def run():
            self._on_gpu_clicked(key)
            if (
                self.status is not None
                and not self._gpu_local_busy
                and not self.is_locked("gpu_auto")
            ):
                self._apply_status(self.status)
            return False

        GLib.idle_add(run)

    def _on_tray_overlay_toggled(self, _item):
        if self._updating:
            return
        self.toggle_overlay()

    def _change_mode(self, mode):
        if self.status is not None and mode in self.status["config"]["modes"]:
            preview = copy.deepcopy(self.status)
            preview["config"]["mode"] = mode
            self._apply_status(preview)
        self.send("mode", "set_mode", mode=mode)

    def _on_gpu_clicked(self, key):
        if self._updating or self._gpu_local_busy or self.status is None:
            return
        gpu = self.status.get("gpu") or {}
        cfg = self.status["config"]
        current_mode = gpu.get("mode")
        current_auto = bool(cfg.get("gpu_auto"))

        if key == "eco":
            target_mode, target_auto = "intel", None
        elif key == "ultimate":
            target_mode, target_auto = "nvidia", None
        elif key == "standard":
            target_mode, target_auto = "on-demand", False
        else:
            target_mode, target_auto = "on-demand", True

        need_mode = target_mode != current_mode
        need_auto = target_auto is not None and target_auto != current_auto
        if not need_mode and not need_auto:
            return

        if not need_mode:
            self.send("gpu_auto", "set_option", name="gpu_auto", enabled=target_auto)
            return

        label = GPU_BUTTON_LABELS[key]
        text = _("Bu değişiklik için bilgisayarı yeniden başlatmanız gerekir.")
        if target_mode == "intel":
            text += _("\nEko modunda harici ekran çıkışı ve NVIDIA kullanılamaz.")
        if not self.confirm(
            self.window, _(f"GPU Modu {label} olarak değiştirilsin mi?"), text, _("Değiştir")
        ):
            return

        self._gpu_local_busy = True
        for btn in self._gpu_buttons.values():
            btn.set_sensitive(False)
        for item in self._tray_gpu_items.values():
            item.set_sensitive(False)
        self._gpu_base_hint = _("Değiştiriliyor…")
        self._refresh_gpu_hint()

        def work():
            err = None
            status = None
            try:
                if need_auto:
                    client.request("set_option", name="gpu_auto", enabled=target_auto)
                status = client.request("set_gpu_mode", timeout=GPU_TIMEOUT, mode=target_mode)
            except client.ServiceError as e:
                err = str(e)
            GLib.idle_add(self._on_gpu_done, status, err)

        self._gpu_pool.submit(work)

    def _on_gpu_done(self, status, err):
        self._gpu_local_busy = False
        if err is not None:
            self._cmd_error = err
            self._dismissed_error = None
            if self.status is not None:
                self._apply_status(self.status)
            else:
                self._update_errors()
            self._poll_status()
            return False
        self._cmd_error = None
        self.status = status
        self._apply_status(status)
        return False

    def _on_fnlock_clicked(self):
        if self.status is None or self.status.get("fn_lock") is None:
            return
        new_state = not bool(self.status["fn_lock"])
        self._fnlock_btn.set_fill(widgets.STANDARD if new_state else None)
        self.send("fn_lock", "set_fn_lock", enabled=new_state)

    def _on_kbd_mode_changed(self, mode_id):
        if self._updating or mode_id is None or self.status is None:
            return
        kbd = self.status["config"]["keyboard"]
        brightness = 0 if mode_id == "off" else (self._last_kbd_brightness or 2)
        self._kbd_idle = False
        self.send("keyboard", "set_keyboard", color=list(kbd["color"]), brightness=brightness)

    def _on_kbd_color_clicked(self):
        if self.status is None or not self.status.get("ec"):
            return
        kbd = self.status["config"]["keyboard"]
        dialog = Gtk.ColorChooserDialog(title=_("Klavye rengi"), transient_for=self.window)
        dialog.set_use_alpha(False)
        dialog.set_rgba(
            Gdk.RGBA(
                kbd["color"][0] / 255.0,
                kbd["color"][1] / 255.0,
                kbd["color"][2] / 255.0,
                1.0,
            )
        )
        ok = dialog.run() == Gtk.ResponseType.OK
        chosen = dialog.get_rgba() if ok else None
        dialog.destroy()
        if ok and chosen is not None:
            rgb = [
                max(0, min(255, int(round(chosen.red * 255)))),
                max(0, min(255, int(round(chosen.green * 255)))),
                max(0, min(255, int(round(chosen.blue * 255)))),
            ]
            self._kbd_color_btn.set_swatch(f"#{rgb[0]:02X}{rgb[1]:02X}{rgb[2]:02X}")
            self._kbd_idle = False
            self.send("keyboard", "set_keyboard", color=rgb, brightness=kbd["brightness"])

    def _on_charge_changed(self, _slider, value):
        if self._updating:
            return
        self._bat_title.set_text(_(f"Pil Şarj Limiti: %{value}"))

    def _on_charge_committed(self, _slider, value):
        if self._updating:
            return
        self.send("charge", "set_charge_limit", limit=value)

    def _on_charge_full_clicked(self):
        if self.status is None or not self.status.get("ec"):
            return
        enabled = not bool(self.status.get("charge_full"))
        self._charge_full_btn.set_active(enabled)
        self.send("charge_full", "set_charge_full", enabled=enabled)

    def _on_updates_clicked(self):
        try:
            subprocess.Popen(["mintupdate"], start_new_session=True)
        except OSError as e:
            self.show_error(_(f"Güncellemeler açılamadı: {e}"))

    # --- ekran yenileme hızı ---

    def _query_display(self):
        def work():
            info = display.query()
            GLib.idle_add(self._apply_display, info)

        self._display_pool.submit(work)

    def _apply_display(self, info):
        first = self._display_info is None and info is not None
        self._display_info = info
        if info is None or not info["rates"]:
            self._screen_box.set_visible(False)
            return False

        low, high = min(info["rates"]), max(info["rates"])
        self._screen_title.set_text(_(f"Laptop Ekranı: {_fmt_hz(info['current'])}"))
        self._screen_buttons["low"].set_text(_fmt_hz(low))
        self._screen_buttons["high"].set_text(_fmt_hz(high))

        auto = bool(self.prefs.get("auto_screen"))
        self._screen_buttons["auto"].set_active(auto)
        self._screen_buttons["low"].set_active(not auto and abs(info["current"] - low) < 1.0)
        self._screen_buttons["high"].set_active(not auto and abs(info["current"] - high) < 1.0)
        self._screen_box.set_visible(True)
        if first and self.window.get_visible():
            GLib.idle_add(self._place_bottom_right)

        if first:
            if auto and self._last_ac is not None:
                self._apply_auto_screen(self._last_ac)
            elif not auto and self.prefs.get("screen_rate") in ("low", "high"):
                self._set_display_rate(self.prefs["screen_rate"])
        return False

    def _apply_auto_screen(self, ac):
        self._set_display_rate("high" if ac else "low")

    def _on_screen_clicked(self, key):
        info = self._display_info
        if info is None or not info["rates"]:
            return
        if key == "auto":
            self.set_pref("auto_screen", True)
            self._screen_buttons["auto"].set_active(True)
            self._screen_buttons["low"].set_active(False)
            self._screen_buttons["high"].set_active(False)
            if self._last_ac is not None:
                self._apply_auto_screen(self._last_ac)
            return

        self.set_pref("auto_screen", False)
        self.set_pref("screen_rate", key)
        self._apply_display(info)
        self._set_display_rate(key)

    def _set_display_rate(self, target):
        for btn in self._screen_buttons.values():
            btn.set_sensitive(False)

        def work():
            info = display.query()
            err = None
            if info is not None and info["rates"]:
                rate = min(info["rates"]) if target == "low" else max(info["rates"])
                if abs(rate - info["current"]) >= 0.5:
                    try:
                        display.set_rate(info, rate)
                    except RuntimeError as e:
                        err = str(e)
                    info = display.query()
            GLib.idle_add(self._on_display_done, info, err)

        self._display_pool.submit(work)

    def _on_display_done(self, updated, err):
        if err is not None:
            self.show_error(_(f"Ekran: {err}"))
        self._apply_display(updated)
        for btn in self._screen_buttons.values():
            btn.set_sensitive(True)
        return False

    # --- klavye boşta zaman aşımı ---

    def _idle_timeout_setting(self):
        if self.status is None or not self.status.get("ec"):
            return 0
        if not self.status["config"]["keyboard"].get("managed"):
            return 0
        key = "kbd_timeout_ac" if self.status.get("ac") else "kbd_timeout_battery"
        return int(self.prefs.get(key, 0))

    def _sync_idle_timer(self):
        timeout = self._idle_timeout_setting()
        if self.status is not None:
            self._idle_watch.set_timeout(timeout)
        if timeout <= 0 and self._kbd_idle and self.status is not None:
            self._kbd_idle = False
            self.send("keyboard_idle", "set_keyboard_idle", idle=False)

    def _on_idle_changed(self, idle):
        if idle != self._kbd_idle and self._idle_timeout_setting() > 0:
            self._kbd_idle = idle
            self.send("keyboard_idle", "set_keyboard_idle", idle=idle)

    # --- açılışta başlat ---

    def _refresh_autostart(self):
        self._updating = True
        try:
            self._autostart_chk.set_active(_is_autostart_enabled())
        finally:
            self._updating = False

    def _on_autostart_toggled(self, chk):
        if self._updating:
            return
        enabled = chk.get_active()
        try:
            if enabled:
                os.makedirs(os.path.dirname(AUTOSTART_PATH), exist_ok=True)
                with open(AUTOSTART_PATH, "w", encoding="utf-8") as f:
                    f.write(AUTOSTART_CONTENT)
            else:
                try:
                    os.unlink(AUTOSTART_PATH)
                except FileNotFoundError:
                    pass
        except OSError as e:
            self.show_error(_(f"Başlangıçta çalıştır: {e}"))
            self._updating = True
            try:
                chk.set_active(not enabled)
            finally:
                self._updating = False


def run(hidden=False, action=None):
    # Görev çubuğu pencereyi .desktop dosyasıyla bu sınıf adından eşleştirir.
    GLib.set_prgname(ICON_NAME)
    Gdk.set_program_class(ICON_NAME)
    app = SlayerApp(hidden=hidden, action=action)
    if action in ("toggle-window", "toggle-overlay"):
        app.register(None)
        if app.get_is_remote():
            app.activate_action(action, None)
            bus = app.get_dbus_connection()
            if bus is not None:
                bus.flush_sync(None)
            return 0
    return app.run([])
