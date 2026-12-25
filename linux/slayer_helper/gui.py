"""Slayer Helper GTK 3 kullanıcı arayüzü."""

import copy
import math
import os
from concurrent.futures import ThreadPoolExecutor

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk

try:
    gi.require_version("AyatanaAppIndicator3", "0.1")
    from gi.repository import AyatanaAppIndicator3 as AppIndicator
except (ImportError, ValueError):
    AppIndicator = None

from . import client, config, curve, display

APP_ID = "io.github.slayerhelper"
ICON_NAME = "slayer-helper"
AUTOSTART_PATH = os.path.expanduser("~/.config/autostart/slayer-helper.desktop")
AUTOSTART_CONTENT = (
    "[Desktop Entry]\n"
    "Type=Application\n"
    "Name=Slayer Helper\n"
    "Comment=Performans, fan, ekran kartı ve klavye denetimi\n"
    "Exec=slayer-helper --hidden\n"
    "Icon=slayer-helper\n"
    "Terminal=false\n"
    "X-GNOME-Autostart-enabled=true\n"
)

MODE_LABELS = {"silent": "Sessiz", "balanced": "Dengeli", "turbo": "Turbo"}
MODE_RGB = {
    "silent": (0.23, 0.51, 0.96),
    "balanced": (0.18, 0.65, 0.35),
    "turbo": (0.90, 0.28, 0.30),
}
GPU_LABELS = {"intel": "Eco", "on-demand": "Standart", "nvidia": "Ultimate"}
BATTERY_LABELS = {
    "Charging": "Şarj oluyor",
    "Discharging": "Pilde",
    "Full": "Dolu",
    "Not charging": "Şarj olmuyor",
    "Unknown": "Bilinmiyor",
}
ERROR_LABELS = {
    "gpu": "Ekran kartı",
    "profile": "Güç profili",
    "power": "Güç sınırı",
    "fan": "Fan",
    "keyboard": "Klavye",
    "charge": "Şarj sınırı",
    "sensors": "Sensörler",
    "config": "Ayarlar",
}

POLL_VISIBLE_MS = 1000
POLL_HIDDEN_MS = 5000
DEBOUNCE_MS = 400
GPU_TIMEOUT = 650

CSS = """
window, .main-bg, scrolledwindow, viewport {
    background-color: #111318;
    color: #e6e9ef;
}
scrolledwindow {
    border: none;
}
.card {
    background-color: #1a1d24;
    border: 1px solid #282d38;
    border-radius: 10px;
    padding: 12px;
}
.app-title {
    font-size: 16px;
    font-weight: 700;
    color: #f0f3f9;
}
.section-title {
    font-size: 13px;
    font-weight: 700;
    color: #e6e9ef;
}
.muted {
    font-size: 11px;
    color: #8b94a5;
}
.metric-box {
    background-color: #13161c;
    border: 1px solid #232833;
    border-radius: 7px;
    padding: 6px 4px;
}
.metric-value {
    font-size: 13px;
    font-weight: 700;
    color: #f0f3f9;
}
.metric-label {
    font-size: 10px;
    color: #8b94a5;
}
.warning-banner {
    background-color: #3a1d20;
    border: 1px solid #8c3137;
    border-radius: 8px;
    padding: 8px 10px;
    color: #ffd7d9;
}
.warning-text {
    font-size: 12px;
    color: #ffd7d9;
}
button {
    background-color: #252a34;
    background-image: none;
    border: 1px solid #343b49;
    border-radius: 7px;
    color: #e6e9ef;
    box-shadow: none;
    padding: 6px 10px;
}
button:hover {
    background-color: #2f3542;
    border-color: #464f61;
}
button:active {
    background-color: #20252e;
}
button:disabled {
    opacity: 0.45;
}
button.big-btn {
    padding: 10px 8px;
    font-size: 13px;
    font-weight: 600;
}
button.flat-dismiss {
    background-color: transparent;
    border: none;
    padding: 2px 6px;
    color: #ffd7d9;
    font-weight: 700;
}
button.flat-dismiss:hover {
    background-color: #54282c;
}
button.mode-silent-active {
    background-color: #1f6feb;
    border-color: #3d8bfd;
    color: #ffffff;
}
button.mode-balanced-active {
    background-color: #238636;
    border-color: #34a853;
    color: #ffffff;
}
button.mode-turbo-active {
    background-color: #cf383d;
    border-color: #e55358;
    color: #ffffff;
}
button.accent-active {
    background-color: #2d6cdf;
    border-color: #4b87f5;
    color: #ffffff;
}
switch {
    background-color: #2c3240;
    background-image: none;
    border: 1px solid #3a4152;
    border-radius: 999px;
}
switch:checked {
    background-color: #2d6cdf;
    border-color: #4b87f5;
}
switch slider {
    background-color: #e6e9ef;
    background-image: none;
    border-radius: 999px;
}
scale trough {
    background-color: #2c3240;
    border-radius: 4px;
    min-height: 6px;
}
scale highlight {
    background-color: #3b82f6;
    border-radius: 4px;
    min-height: 6px;
}
scale slider {
    background-color: #e6e9ef;
    background-image: none;
    border: 1px solid #3b82f6;
    border-radius: 999px;
    min-width: 16px;
    min-height: 16px;
    margin: -5px 0;
}
scale:disabled {
    opacity: 0.45;
}
"""


def _format_rate(rate):
    if abs(rate - round(rate)) < 0.01:
        return f"{int(round(rate))} Hz"
    return f"{rate:.2f} Hz"


def _make_card(title, right_widget=None):
    card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    card.get_style_context().add_class("card")
    header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    label = Gtk.Label(label=title, xalign=0)
    label.get_style_context().add_class("section-title")
    header.pack_start(label, True, True, 0)
    if right_widget is not None:
        header.pack_end(right_widget, False, False, 0)
    card.pack_start(header, False, False, 0)
    return card, label


class FanCurveWidget(Gtk.DrawingArea):
    """8 noktalı, cairo ile çizilen ve fareyle sürüklenen fan eğrisi."""

    LEFT = 40
    RIGHT = 14
    TOP = 16
    BOTTOM = 26

    def __init__(self, on_commit):
        super().__init__()
        self._on_commit = on_commit
        self.points = copy.deepcopy(curve.DEFAULT_CURVES["balanced"])
        self.accent = MODE_RGB["balanced"]
        self.enabled = False
        self.current_temp = None
        self._dragging = None
        self._hovered = None
        self._drag_changed = False

        self.set_size_request(-1, 200)
        self.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.BUTTON_RELEASE_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
            | Gdk.EventMask.LEAVE_NOTIFY_MASK
        )
        self.connect("draw", self._on_draw)
        self.connect("button-press-event", self._on_press)
        self.connect("motion-notify-event", self._on_motion)
        self.connect("button-release-event", self._on_release)
        self.connect("leave-notify-event", self._on_leave)

    @property
    def is_dragging(self):
        return self._dragging is not None

    def set_data(self, points, accent, enabled, current_temp):
        self.points = copy.deepcopy(points)
        self.accent = accent
        self.enabled = enabled
        self.current_temp = current_temp
        self.queue_draw()

    def _plot_rect(self):
        w = self.get_allocated_width() - self.LEFT - self.RIGHT
        h = self.get_allocated_height() - self.TOP - self.BOTTOM
        return self.LEFT, self.TOP, w, h

    def _to_xy(self, temp, duty, x0, y0, w, h):
        x = x0 + (temp - curve.TEMP_MIN) / (curve.TEMP_MAX - curve.TEMP_MIN) * w
        y = y0 + (1.0 - duty / 100.0) * h
        return x, y

    def _from_xy(self, x, y, x0, y0, w, h):
        temp = curve.TEMP_MIN + (x - x0) / w * (curve.TEMP_MAX - curve.TEMP_MIN)
        duty = (1.0 - (y - y0) / h) * 100.0
        return temp, duty

    def _hit_test(self, px, py):
        x0, y0, w, h = self._plot_rect()
        if w <= 0 or h <= 0:
            return None
        best_idx = None
        best_dist = 16.0
        for i, (t, d) in enumerate(self.points):
            cx, cy = self._to_xy(t, d, x0, y0, w, h)
            dist = math.hypot(px - cx, py - cy)
            if dist <= best_dist:
                best_dist = dist
                best_idx = i
        return best_idx

    def _clamp_point(self, idx, temp, duty):
        t_min = curve.TEMP_MIN if idx == 0 else self.points[idx - 1][0] + 1
        t_max = curve.TEMP_MAX if idx == len(self.points) - 1 else self.points[idx + 1][0] - 1
        d_min = 0 if idx == 0 else self.points[idx - 1][1]
        d_max = 100 if idx == len(self.points) - 1 else self.points[idx + 1][1]
        new_t = max(t_min, min(t_max, int(round(temp))))
        new_d = max(d_min, min(d_max, int(round(duty))))
        return new_t, new_d

    def _on_press(self, _widget, event):
        if event.button != 1 or not self.get_sensitive():
            return False
        idx = self._hit_test(event.x, event.y)
        if idx is not None:
            self._dragging = idx
            self._drag_changed = False
            self.queue_draw()
            return True
        return False

    def _on_motion(self, _widget, event):
        if not self.get_sensitive():
            return False
        if self._dragging is None:
            hovered = self._hit_test(event.x, event.y)
            if hovered != self._hovered:
                self._hovered = hovered
                self.queue_draw()
            return False
        x0, y0, w, h = self._plot_rect()
        if w <= 0 or h <= 0:
            return False
        raw_t, raw_d = self._from_xy(event.x, event.y, x0, y0, w, h)
        new_t, new_d = self._clamp_point(self._dragging, raw_t, raw_d)
        if [new_t, new_d] != self.points[self._dragging]:
            self.points[self._dragging] = [new_t, new_d]
            self._drag_changed = True
            self.queue_draw()
        return True

    def _on_release(self, _widget, event):
        if event.button != 1 or self._dragging is None:
            return False
        self._dragging = None
        changed = self._drag_changed
        self._drag_changed = False
        self.queue_draw()
        if changed:
            self._on_commit(copy.deepcopy(self.points))
        return True

    def _on_leave(self, _widget, _event):
        if self._hovered is not None:
            self._hovered = None
            self.queue_draw()
        return False

    def _on_draw(self, _widget, cr):
        alloc_w = self.get_allocated_width()
        alloc_h = self.get_allocated_height()
        x0, y0, w, h = self._plot_rect()
        if w <= 0 or h <= 0:
            return False

        # Arka plan ve çerçeve
        cr.set_source_rgb(0.086, 0.098, 0.125)
        cr.rectangle(0, 0, alloc_w, alloc_h)
        cr.fill()
        cr.set_source_rgb(0.165, 0.188, 0.235)
        cr.set_line_width(1)
        cr.rectangle(x0, y0, w, h)
        cr.stroke()

        cr.select_font_face("sans-serif", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        cr.set_font_size(10)

        # Izgara ve eksen etiketleri
        for duty in (0, 25, 50, 75, 100):
            _, y = self._to_xy(curve.TEMP_MIN, duty, x0, y0, w, h)
            cr.set_source_rgba(1, 1, 1, 0.08)
            cr.move_to(x0, y)
            cr.line_to(x0 + w, y)
            cr.stroke()
            cr.set_source_rgb(0.55, 0.58, 0.65)
            label = f"%{duty}"
            ext = cr.text_extents(label)
            cr.move_to(x0 - ext.width - 6, y + ext.height / 2)
            cr.show_text(label)

        for temp in range(curve.TEMP_MIN, curve.TEMP_MAX + 1, 10):
            x, _ = self._to_xy(temp, 0, x0, y0, w, h)
            cr.set_source_rgba(1, 1, 1, 0.08)
            cr.move_to(x, y0)
            cr.line_to(x, y0 + h)
            cr.stroke()
            cr.set_source_rgb(0.55, 0.58, 0.65)
            label = f"{temp}°"
            ext = cr.text_extents(label)
            cr.move_to(x - ext.width / 2, y0 + h + 16)
            cr.show_text(label)

        # Kritik sıcaklık çizgisi (95 C)
        crit_x, _ = self._to_xy(curve.CRITICAL_TEMP, 0, x0, y0, w, h)
        cr.save()
        cr.set_source_rgba(0.90, 0.28, 0.30, 0.55)
        cr.set_dash([4, 4])
        cr.set_line_width(1)
        cr.move_to(crit_x, y0)
        cr.line_to(crit_x, y0 + h)
        cr.stroke()
        cr.restore()

        # Anlık sıcaklık çizgisi
        if self.current_temp is not None:
            clamped = max(curve.TEMP_MIN, min(curve.TEMP_MAX, self.current_temp))
            tx, _ = self._to_xy(clamped, 0, x0, y0, w, h)
            cr.set_source_rgba(0.98, 0.78, 0.25, 0.85)
            cr.set_line_width(1.5)
            cr.move_to(tx, y0)
            cr.line_to(tx, y0 + h)
            cr.stroke()
            label = f"{self.current_temp}°C"
            ext = cr.text_extents(label)
            lx = max(x0 + 2, min(x0 + w - ext.width - 2, tx - ext.width / 2))
            cr.move_to(lx, y0 - 4)
            cr.show_text(label)

        # Eğri dolgusu ve çizgisi
        r, g, b = self.accent if (self.enabled and self.get_sensitive()) else (0.50, 0.54, 0.62)
        coords = [self._to_xy(t, d, x0, y0, w, h) for t, d in self.points]
        cr.move_to(coords[0][0], y0 + h)
        for cx, cy in coords:
            cr.line_to(cx, cy)
        cr.line_to(coords[-1][0], y0 + h)
        cr.close_path()
        cr.set_source_rgba(r, g, b, 0.16)
        cr.fill()

        cr.set_line_width(2.2)
        cr.set_source_rgba(r, g, b, 0.95)
        cr.move_to(*coords[0])
        for cx, cy in coords[1:]:
            cr.line_to(cx, cy)
        cr.stroke()

        # Noktalar
        active_idx = self._dragging if self._dragging is not None else self._hovered
        for i, (cx, cy) in enumerate(coords):
            radius = 7.0 if i == active_idx else 5.2
            cr.arc(cx, cy, radius, 0, math.tau)
            cr.set_source_rgb(0.086, 0.098, 0.125)
            cr.fill_preserve()
            cr.set_line_width(2.2)
            cr.set_source_rgba(r, g, b, 1.0)
            cr.stroke()

        # Etkin nokta bilgisi
        if active_idx is not None:
            t, d = self.points[active_idx]
            cr.set_source_rgba(0.95, 0.96, 0.98, 0.92)
            cr.move_to(x0 + 8, y0 + 16)
            cr.show_text(f"{t} °C → %{d}")

        return False


class SlayerApp(Gtk.Application):
    def __init__(self, hidden=False):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.FLAGS_NONE)
        self._start_hidden = hidden
        self._window = None
        self._indicator = None
        self._has_tray = AppIndicator is not None
        self._tray_mode_items = {}

        self._req_pool = ThreadPoolExecutor(max_workers=1)
        self._gpu_pool = ThreadPoolExecutor(max_workers=1)
        self._display_pool = ThreadPoolExecutor(max_workers=1)

        self._updating = False
        self._poll_source = None
        self._poll_in_flight = False
        self._debounce_sources = {}
        self._in_flight_cmds = {}

        self._last_status = None
        self._current_mode = "balanced"
        self._status_error = None
        self._cmd_error = None
        self._gpu_local_busy = False
        self._display_info = None
        self._display_rates = ()

    def do_startup(self):
        Gtk.Application.do_startup(self)
        GLib.set_application_name("Slayer Helper")
        GLib.set_prgname(ICON_NAME)
        settings = Gtk.Settings.get_default()
        if settings is not None:
            settings.set_property("gtk-application-prefer-dark-theme", True)

        provider = Gtk.CssProvider()
        provider.load_from_data(CSS.encode("utf-8"))
        screen = Gdk.Screen.get_default()
        if screen is not None:
            Gtk.StyleContext.add_provider_for_screen(
                screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )

        self._build_window()
        if self._has_tray:
            self._build_tray()
        self._refresh_autostart()
        self._poll_status()
        self._query_display()

    def do_activate(self):
        if self._start_hidden and self._has_tray:
            self._start_hidden = False
            self._schedule_poll(POLL_HIDDEN_MS)
            return
        self._start_hidden = False
        self._show_window()

    def do_shutdown(self):
        if self._poll_source is not None:
            GLib.source_remove(self._poll_source)
            self._poll_source = None
        for source_id in self._debounce_sources.values():
            GLib.source_remove(source_id)
        self._debounce_sources.clear()
        self._req_pool.shutdown(wait=False, cancel_futures=True)
        self._gpu_pool.shutdown(wait=False, cancel_futures=True)
        self._display_pool.shutdown(wait=False, cancel_futures=True)
        Gtk.Application.do_shutdown(self)

    # --- pencere ve tepsi ---

    def _build_window(self):
        win = Gtk.ApplicationWindow(application=self, title="Slayer Helper")
        win.set_icon_name(ICON_NAME)
        win.set_default_size(520, 740)
        win.set_size_request(480, 420)
        win.get_style_context().add_class("main-bg")
        win.connect("delete-event", self._on_delete_event)
        self._window = win

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scrolled.set_propagate_natural_height(True)
        scrolled.set_max_content_height(760)
        win.add(scrolled)
        self._scrolled = scrolled

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        body.set_margin_top(12)
        body.set_margin_bottom(12)
        body.set_margin_start(12)
        body.set_margin_end(12)
        scrolled.add(body)

        # Başlık
        title_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        title = Gtk.Label(label="Slayer Helper", xalign=0)
        title.get_style_context().add_class("app-title")
        self._version_label = Gtk.Label(label="", xalign=1)
        self._version_label.get_style_context().add_class("muted")
        title_box.pack_start(title, True, True, 0)
        title_box.pack_end(self._version_label, False, False, 0)
        body.pack_start(title_box, False, False, 0)

        # 1. Uyarı şeridi
        self._warning_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._warning_box.get_style_context().add_class("warning-banner")
        self._warning_box.set_no_show_all(True)
        self._warning_label = Gtk.Label(label="", xalign=0)
        self._warning_label.set_line_wrap(True)
        self._warning_label.get_style_context().add_class("warning-text")
        self._warning_label.show()
        self._warning_dismiss = Gtk.Button(label="×")
        self._warning_dismiss.get_style_context().add_class("flat-dismiss")
        self._warning_dismiss.set_valign(Gtk.Align.START)
        self._warning_dismiss.set_no_show_all(True)
        self._warning_dismiss.connect("clicked", self._on_dismiss_error)
        self._warning_box.pack_start(self._warning_label, True, True, 0)
        self._warning_box.pack_end(self._warning_dismiss, False, False, 0)
        body.pack_start(self._warning_box, False, False, 0)

        body.pack_start(self._build_mode_section(), False, False, 0)
        body.pack_start(self._build_fan_power_section(), False, False, 0)
        body.pack_start(self._build_gpu_section(), False, False, 0)
        body.pack_start(self._build_display_section(), False, False, 0)
        body.pack_start(self._build_keyboard_section(), False, False, 0)
        body.pack_start(self._build_battery_section(), False, False, 0)
        body.pack_start(self._build_autostart_section(), False, False, 0)

        scrolled.show_all()
        self._set_controls_enabled(False)

    def _build_mode_section(self):
        card, _ = _make_card("Performans modu")

        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        btn_row.set_homogeneous(True)
        self._mode_buttons = {}
        for mode in config.MODES:
            btn = Gtk.Button(label=MODE_LABELS[mode])
            btn.get_style_context().add_class("big-btn")
            btn.connect("clicked", self._on_mode_clicked, mode)
            btn_row.pack_start(btn, True, True, 0)
            self._mode_buttons[mode] = btn
        card.pack_start(btn_row, False, False, 0)

        metrics = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        metrics.set_homogeneous(True)
        self._metric_labels = {}
        for key, caption in (
            ("cpu_temp", "CPU"),
            ("gpu_temp", "GPU"),
            ("fan1", "Fan 1"),
            ("fan2", "Fan 2"),
            ("watts", "Pil"),
        ):
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            box.get_style_context().add_class("metric-box")
            val = Gtk.Label(label="—")
            val.get_style_context().add_class("metric-value")
            cap = Gtk.Label(label=caption)
            cap.get_style_context().add_class("metric-label")
            box.pack_start(val, False, False, 0)
            box.pack_start(cap, False, False, 0)
            metrics.pack_start(box, True, True, 0)
            self._metric_labels[key] = val
        card.pack_start(metrics, False, False, 0)

        auto_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        auto_lbl = Gtk.Label(label="Prizde/pilde otomatik geç", xalign=0)
        self._auto_switch = Gtk.Switch()
        self._auto_switch.set_valign(Gtk.Align.CENTER)
        self._auto_switch.connect("state-set", self._on_auto_switch)
        auto_row.pack_start(auto_lbl, True, True, 0)
        auto_row.pack_end(self._auto_switch, False, False, 0)
        card.pack_start(auto_row, False, False, 0)

        combo_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        combo_row.set_homogeneous(True)
        self._auto_ac_combo = self._make_mode_combo("Prizde", combo_row)
        self._auto_bat_combo = self._make_mode_combo("Pilde", combo_row)
        card.pack_start(combo_row, False, False, 0)

        return card

    def _make_mode_combo(self, caption, parent):
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        lbl = Gtk.Label(label=caption, xalign=0)
        lbl.get_style_context().add_class("muted")
        combo = Gtk.ComboBoxText()
        for mode in config.MODES:
            combo.append(mode, MODE_LABELS[mode])
        combo.connect("changed", self._on_auto_combo_changed)
        combo.connect("scroll-event", self._on_scroll_forward)
        box.pack_start(lbl, False, False, 0)
        box.pack_start(combo, True, True, 0)
        parent.pack_start(box, True, True, 0)
        return combo

    def _build_fan_power_section(self):
        card, self._fan_section_title = _make_card("Fan ve güç")

        # Fan satırı
        fan_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        fan_lbl = Gtk.Label(label="Özel fan eğrisi", xalign=0)
        self._fan_switch = Gtk.Switch()
        self._fan_switch.set_valign(Gtk.Align.CENTER)
        self._fan_switch.connect("state-set", self._on_fan_switch)
        fan_row.pack_start(fan_lbl, True, True, 0)
        fan_row.pack_end(self._fan_switch, False, False, 0)
        card.pack_start(fan_row, False, False, 0)

        self._curve_widget = FanCurveWidget(self._on_curve_commit)
        card.pack_start(self._curve_widget, False, False, 0)

        reset_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        fan_hint = Gtk.Label(label="Noktaları sürükleyip bırakın (95 °C'de %100)", xalign=0)
        fan_hint.get_style_context().add_class("muted")
        self._fan_reset_btn = Gtk.Button(label="Varsayılana dön")
        self._fan_reset_btn.connect("clicked", self._on_fan_reset)
        reset_row.pack_start(fan_hint, True, True, 0)
        reset_row.pack_end(self._fan_reset_btn, False, False, 0)
        card.pack_start(reset_row, False, False, 0)

        # Güç sınırı satırı
        power_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        power_row.set_margin_top(6)
        power_lbl = Gtk.Label(label="CPU güç sınırı", xalign=0)
        self._power_switch = Gtk.Switch()
        self._power_switch.set_valign(Gtk.Align.CENTER)
        self._power_switch.connect("state-set", self._on_power_switch)
        power_row.pack_start(power_lbl, True, True, 0)
        power_row.pack_end(self._power_switch, False, False, 0)
        card.pack_start(power_row, False, False, 0)

        grid = Gtk.Grid(column_spacing=8, row_spacing=4)
        self._pl1_scale, self._pl1_label = self._add_power_slider(grid, 0, "PL1", self._on_pl1_changed)
        self._pl2_scale, self._pl2_label = self._add_power_slider(grid, 1, "PL2", self._on_pl2_changed)
        card.pack_start(grid, False, False, 0)

        return card

    def _add_power_slider(self, grid, row, caption, handler):
        cap = Gtk.Label(label=caption, xalign=0)
        cap.get_style_context().add_class("muted")
        cap.set_size_request(34, -1)
        scale = Gtk.Scale.new_with_range(
            Gtk.Orientation.HORIZONTAL, config.POWER_MIN, config.POWER_MAX, 1
        )
        scale.set_digits(0)
        scale.set_draw_value(False)
        scale.set_hexpand(True)
        scale.connect("value-changed", handler)
        scale.connect("scroll-event", self._on_scroll_forward)
        val = Gtk.Label(label="—", xalign=1)
        val.set_size_request(52, -1)
        grid.attach(cap, 0, row, 1, 1)
        grid.attach(scale, 1, row, 1, 1)
        grid.attach(val, 2, row, 1, 1)
        return scale, val

    def _build_gpu_section(self):
        right = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self._gpu_spinner = Gtk.Spinner()
        self._gpu_spinner.set_no_show_all(True)
        self._gpu_hint = Gtk.Label(label="", xalign=1)
        self._gpu_hint.get_style_context().add_class("muted")
        right.pack_start(self._gpu_spinner, False, False, 0)
        right.pack_end(self._gpu_hint, False, False, 0)

        card, _ = _make_card("Ekran kartı", right)
        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        btn_row.set_homogeneous(True)
        self._gpu_buttons = {}
        for mode in config.GPU_MODES:
            btn = Gtk.Button(label=GPU_LABELS[mode])
            btn.connect("clicked", self._on_gpu_clicked, mode)
            btn_row.pack_start(btn, True, True, 0)
            self._gpu_buttons[mode] = btn
        card.pack_start(btn_row, False, False, 0)
        return card

    def _build_display_section(self):
        self._display_hint = Gtk.Label(label="", xalign=1)
        self._display_hint.get_style_context().add_class("muted")
        card, _ = _make_card("Ekran", self._display_hint)
        self._display_btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._display_btn_row.set_homogeneous(True)
        card.pack_start(self._display_btn_row, False, False, 0)
        card.show_all()
        card.set_visible(False)
        card.set_no_show_all(True)
        self._display_buttons = {}
        self._display_card = card
        return card

    def _build_keyboard_section(self):
        card, _ = _make_card("Klavye")
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)

        color_lbl = Gtk.Label(label="Renk", xalign=0)
        color_lbl.get_style_context().add_class("muted")
        self._kbd_color = Gtk.ColorButton()
        self._kbd_color.set_use_alpha(False)
        self._kbd_color.set_title("Klavye rengi")
        self._kbd_color.connect("color-set", self._on_keyboard_changed)

        bright_lbl = Gtk.Label(label="Parlaklık", xalign=0)
        bright_lbl.get_style_context().add_class("muted")
        bright_lbl.set_margin_start(8)
        self._kbd_bright = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 4, 1)
        self._kbd_bright.set_digits(0)
        self._kbd_bright.set_draw_value(False)
        self._kbd_bright.connect("value-changed", self._on_keyboard_changed)
        self._kbd_bright.connect("scroll-event", self._on_scroll_forward)
        self._kbd_bright_label = Gtk.Label(label="—", xalign=1)
        self._kbd_bright_label.set_size_request(46, -1)

        row.pack_start(color_lbl, False, False, 0)
        row.pack_start(self._kbd_color, False, False, 0)
        row.pack_start(bright_lbl, False, False, 0)
        row.pack_start(self._kbd_bright, True, True, 0)
        row.pack_end(self._kbd_bright_label, False, False, 0)
        card.pack_start(row, False, False, 0)
        return card

    def _build_battery_section(self):
        self._bat_info = Gtk.Label(label="—", xalign=1)
        self._bat_info.get_style_context().add_class("muted")
        card, _ = _make_card("Pil", self._bat_info)

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        lbl = Gtk.Label(label="Şarj sınırı", xalign=0)
        self._charge_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 40, 100, 5)
        self._charge_scale.set_digits(0)
        self._charge_scale.set_draw_value(False)
        self._charge_scale.connect("value-changed", self._on_charge_changed)
        self._charge_scale.connect("scroll-event", self._on_scroll_forward)
        self._charge_label = Gtk.Label(label="—", xalign=1)
        self._charge_label.set_size_request(64, -1)

        row.pack_start(lbl, False, False, 0)
        row.pack_start(self._charge_scale, True, True, 0)
        row.pack_end(self._charge_label, False, False, 0)
        card.pack_start(row, False, False, 0)
        return card

    def _build_autostart_section(self):
        card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        card.get_style_context().add_class("card")
        lbl = Gtk.Label(label="Açılışta başlat", xalign=0)
        lbl.get_style_context().add_class("section-title")
        self._autostart_switch = Gtk.Switch()
        self._autostart_switch.set_valign(Gtk.Align.CENTER)
        self._autostart_switch.connect("state-set", self._on_autostart_switch)
        card.pack_start(lbl, True, True, 0)
        card.pack_end(self._autostart_switch, False, False, 0)
        return card

    def _build_tray(self):
        indicator = AppIndicator.Indicator.new(
            APP_ID, ICON_NAME, AppIndicator.IndicatorCategory.APPLICATION_STATUS
        )
        indicator.set_status(AppIndicator.IndicatorStatus.ACTIVE)

        menu = Gtk.Menu()
        show_item = Gtk.MenuItem(label="Göster")
        show_item.connect("activate", lambda *_: self._show_window())
        menu.append(show_item)
        menu.append(Gtk.SeparatorMenuItem())

        first = None
        for mode in config.MODES:
            if first is None:
                item = Gtk.RadioMenuItem.new_with_label(None, MODE_LABELS[mode])
                first = item
            else:
                item = Gtk.RadioMenuItem.new_with_label_from_widget(first, MODE_LABELS[mode])
            item.connect("toggled", self._on_tray_mode_toggled, mode)
            self._tray_mode_items[mode] = item
            menu.append(item)

        menu.append(Gtk.SeparatorMenuItem())
        quit_item = Gtk.MenuItem(label="Çık")
        quit_item.connect("activate", lambda *_: self.quit())
        menu.append(quit_item)

        menu.show_all()
        indicator.set_menu(menu)
        self._indicator = indicator

    def _show_window(self):
        if not self._window.get_visible():
            # Odak ilk etkin denetime gidip sayfayı aşağı kaydırmasın.
            self._window.set_focus(None)
            GLib.idle_add(self._scrolled.get_vadjustment().set_value, 0)
        self._window.show()
        self._window.present()
        self._schedule_poll(POLL_VISIBLE_MS)
        self._poll_status()
        self._query_display()

    def _on_delete_event(self, _window, _event):
        if self._has_tray:
            self._window.hide()
            self._schedule_poll(POLL_HIDDEN_MS)
            return True
        return False

    # --- yardımcı yöntemler ---

    def _on_scroll_forward(self, _widget, event):
        adj = self._scrolled.get_vadjustment()
        if adj is None:
            return True
        step = adj.get_step_increment() or 40.0
        delta = 0.0
        if event.direction == Gdk.ScrollDirection.UP:
            delta = -step
        elif event.direction == Gdk.ScrollDirection.DOWN:
            delta = step
        elif event.direction == Gdk.ScrollDirection.SMOOTH:
            ok, _dx, dy = event.get_scroll_deltas()
            if ok:
                delta = dy * step
        if delta:
            upper = max(adj.get_lower(), adj.get_upper() - adj.get_page_size())
            adj.set_value(max(adj.get_lower(), min(upper, adj.get_value() + delta)))
        return True

    def _is_locked(self, key):
        return key in self._debounce_sources or self._in_flight_cmds.get(key, 0) > 0

    def _cancel_debounce(self, key):
        source_id = self._debounce_sources.pop(key, None)
        if source_id is not None:
            GLib.source_remove(source_id)

    def _debounce(self, key, callback):
        self._cancel_debounce(key)

        def fire():
            self._debounce_sources.pop(key, None)
            callback()
            return False

        self._debounce_sources[key] = GLib.timeout_add(DEBOUNCE_MS, fire)

    def _set_controls_enabled(self, enabled):
        for btn in self._mode_buttons.values():
            btn.set_sensitive(enabled)
        self._auto_switch.set_sensitive(enabled)
        self._auto_ac_combo.set_sensitive(enabled)
        self._auto_bat_combo.set_sensitive(enabled)
        self._fan_switch.set_sensitive(enabled)
        self._curve_widget.set_sensitive(enabled)
        self._fan_reset_btn.set_sensitive(enabled)
        self._power_switch.set_sensitive(enabled)
        self._pl1_scale.set_sensitive(enabled)
        self._pl2_scale.set_sensitive(enabled)
        for btn in self._gpu_buttons.values():
            btn.set_sensitive(enabled)
        self._kbd_color.set_sensitive(enabled)
        self._kbd_bright.set_sensitive(enabled)
        self._charge_scale.set_sensitive(enabled)

    # --- servis iletişimi ---

    def _schedule_poll(self, interval_ms):
        if self._poll_source is not None:
            GLib.source_remove(self._poll_source)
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
            self._update_banner()
            return False
        self._status_error = None
        self._last_status = status
        self._apply_status(status)
        return False

    def _send_cmd(self, key, cmd, **params):
        self._in_flight_cmds[key] = self._in_flight_cmds.get(key, 0) + 1

        def work():
            try:
                status = client.request(cmd, **params)
                err = None
            except client.ServiceError as e:
                status = None
                err = str(e)
            GLib.idle_add(self._on_cmd_done, key, status, err)

        self._req_pool.submit(work)

    def _on_cmd_done(self, key, status, err):
        remaining = self._in_flight_cmds.get(key, 1) - 1
        if remaining > 0:
            self._in_flight_cmds[key] = remaining
        else:
            self._in_flight_cmds.pop(key, None)

        if err is not None:
            self._cmd_error = err
            if self._last_status is not None:
                self._apply_status(self._last_status)
            else:
                self._update_banner()
            return False

        self._cmd_error = None
        self._status_error = None
        self._last_status = status
        self._apply_status(status)
        return False

    # --- arayüz güncelleme ---

    def _update_banner(self):
        messages = []
        if self._status_error:
            messages.append(self._status_error)
        if self._cmd_error and self._cmd_error not in messages:
            messages.append(self._cmd_error)

        if self._last_status is not None:
            if not self._last_status.get("ec"):
                messages.append("EC modülü yüklü değil: fan, klavye ve şarj sınırı kullanılamıyor")
            gpu = self._last_status.get("gpu") or {}
            if gpu.get("present") and not gpu.get("driver") and gpu.get("mode") != "intel":
                messages.append("NVIDIA sürücüsü yüklü değil (Secure Boot anahtarı kayıtlı olmayabilir)")
            if gpu.get("reboot_required"):
                messages.append("Ekran kartı modu için yeniden başlat")
            for key, text in (self._last_status.get("errors") or {}).items():
                label = ERROR_LABELS.get(key, key)
                messages.append(f"{label}: {text}")

        if messages:
            self._warning_label.set_text("\n".join(messages))
            self._warning_dismiss.set_visible(bool(self._cmd_error))
            self._warning_box.set_visible(True)
        else:
            self._warning_box.set_visible(False)

    def _set_mode_styles(self, active_mode):
        for mode, btn in self._mode_buttons.items():
            ctx = btn.get_style_context()
            for name in config.MODES:
                ctx.remove_class(f"mode-{name}-active")
            if mode == active_mode:
                ctx.add_class(f"mode-{mode}-active")

    def _apply_status(self, status):
        ec_ok = bool(status.get("ec"))
        cfg = status["config"]
        mode = cfg["mode"]
        mode_cfg = cfg["modes"][mode]
        sensors = status.get("sensors") or {}
        battery = status.get("battery") or {}
        gpu = status.get("gpu") or {}
        power_supported = bool(status.get("power_supported"))

        self._version_label.set_text(f"v{status.get('version', '')}")

        # Sensörler (salt okunur)
        self._metric_labels["cpu_temp"].set_text(
            "—" if sensors.get("cpu_temp") is None else f"{sensors['cpu_temp']} °C"
        )
        self._metric_labels["gpu_temp"].set_text(
            "—" if sensors.get("gpu_temp") is None else f"{sensors['gpu_temp']} °C"
        )
        self._metric_labels["fan1"].set_text(
            "—" if sensors.get("fan1") is None else f"{sensors['fan1']} RPM"
        )
        self._metric_labels["fan2"].set_text(
            "—" if sensors.get("fan2") is None else f"{sensors['fan2']} RPM"
        )
        self._metric_labels["watts"].set_text(
            "—" if battery.get("watts") is None else f"{battery['watts']} W"
        )

        # Pil metni
        bat_parts = []
        bat_parts.append("—" if battery.get("percent") is None else f"%{battery['percent']}")
        raw_status = battery.get("status")
        bat_parts.append("—" if raw_status is None else BATTERY_LABELS.get(raw_status, raw_status))
        if battery.get("health") is not None:
            bat_parts.append(f"Sağlık %{battery['health']}")
        else:
            bat_parts.append("Sağlık —")
        self._bat_info.set_text(" · ".join(bat_parts))

        temps = [t for t in (sensors.get("cpu_temp"), sensors.get("gpu_temp")) if t is not None]
        live_temp = max(temps) if temps else None

        self._updating = True
        try:
            # Mod ve tepsi
            if not self._is_locked("mode") and not self._curve_widget.is_dragging:
                self._current_mode = mode
                self._set_mode_styles(mode)
                for m, btn in self._mode_buttons.items():
                    btn.set_sensitive(True)
                self._fan_section_title.set_text(f"Fan ve güç ({MODE_LABELS[mode]})")
                tray_item = self._tray_mode_items.get(mode)
                if tray_item is not None and not tray_item.get_active():
                    tray_item.set_active(True)

            # Otomatik mod
            if not self._is_locked("auto_mode"):
                auto = cfg["auto_mode"]
                self._auto_switch.set_sensitive(True)
                self._auto_ac_combo.set_sensitive(True)
                self._auto_bat_combo.set_sensitive(True)
                self._auto_switch.set_active(auto["enabled"])
                self._auto_ac_combo.set_active_id(auto["ac"])
                self._auto_bat_combo.set_active_id(auto["battery"])

            # Fan eğrisi
            self._fan_switch.set_sensitive(ec_ok)
            self._curve_widget.set_sensitive(ec_ok)
            self._fan_reset_btn.set_sensitive(ec_ok)
            if (
                not self._is_locked("mode")
                and not self._is_locked("fan")
                and not self._curve_widget.is_dragging
            ):
                self._fan_switch.set_active(mode_cfg["fan_enabled"])
                self._curve_widget.set_data(
                    mode_cfg["curve"],
                    MODE_RGB[mode],
                    mode_cfg["fan_enabled"],
                    live_temp,
                )
            else:
                self._curve_widget.current_temp = live_temp
                self._curve_widget.queue_draw()

            # Güç sınırı
            self._power_switch.set_sensitive(power_supported)
            self._pl1_scale.set_sensitive(power_supported)
            self._pl2_scale.set_sensitive(power_supported)
            if not self._is_locked("mode") and not self._is_locked("power"):
                self._power_switch.set_active(mode_cfg["power_enabled"])
                self._pl1_scale.set_value(mode_cfg["pl1"])
                self._pl2_scale.set_value(mode_cfg["pl2"])
                self._pl1_label.set_text(f"{mode_cfg['pl1']} W")
                self._pl2_label.set_text(f"{mode_cfg['pl2']} W")

            # Ekran kartı
            gpu_busy = self._gpu_local_busy or bool(gpu.get("busy"))
            gpu_mode = gpu.get("mode")
            if gpu_busy:
                self._gpu_spinner.set_visible(True)
                self._gpu_spinner.start()
                self._gpu_hint.set_text("Değiştiriliyor…")
            else:
                self._gpu_spinner.stop()
                self._gpu_spinner.set_visible(False)
                if gpu.get("reboot_required"):
                    self._gpu_hint.set_text("Yeniden başlatma gerekli")
                elif gpu.get("present") and not gpu.get("driver") and gpu_mode != "intel":
                    self._gpu_hint.set_text("Sürücü yok")
                elif gpu_mode in GPU_LABELS:
                    self._gpu_hint.set_text(GPU_LABELS[gpu_mode])
                else:
                    self._gpu_hint.set_text("—")
            for m, btn in self._gpu_buttons.items():
                btn.set_sensitive(not gpu_busy)
                ctx = btn.get_style_context()
                if m == gpu_mode:
                    ctx.add_class("accent-active")
                else:
                    ctx.remove_class("accent-active")

            # Klavye
            self._kbd_color.set_sensitive(ec_ok)
            self._kbd_bright.set_sensitive(ec_ok)
            if not self._is_locked("keyboard"):
                kbd = cfg["keyboard"]
                rgba = Gdk.RGBA()
                rgba.red = kbd["color"][0] / 255.0
                rgba.green = kbd["color"][1] / 255.0
                rgba.blue = kbd["color"][2] / 255.0
                rgba.alpha = 1.0
                self._kbd_color.set_rgba(rgba)
                self._kbd_bright.set_value(kbd["brightness"])
                self._kbd_bright_label.set_text(
                    "Kapalı" if kbd["brightness"] == 0 else f"{kbd['brightness']}/4"
                )

            # Şarj sınırı
            self._charge_scale.set_sensitive(ec_ok)
            if not self._is_locked("charge"):
                limit = cfg["charge_limit"]
                self._charge_scale.set_value(limit)
                self._charge_label.set_text("Sınırsız" if limit >= 100 else f"%{limit}")
        finally:
            self._updating = False

        self._update_banner()

    # --- kullanıcı etkileşimleri ---

    def _on_dismiss_error(self, _btn):
        self._cmd_error = None
        self._update_banner()

    def _on_mode_clicked(self, _btn, mode):
        if self._updating:
            return
        self._change_mode(mode)

    def _on_tray_mode_toggled(self, item, mode):
        if self._updating or not item.get_active():
            return
        self._change_mode(mode)

    def _change_mode(self, mode):
        # Yanıt gelene kadar eski modun eğrisi yeni moda kaydedilemesin diye
        # yeni modun ayarları hemen gösterilir.
        if self._last_status is not None:
            preview = copy.deepcopy(self._last_status)
            preview["config"]["mode"] = mode
            self._apply_status(preview)
        self._send_cmd("mode", "set_mode", mode=mode)

    def _send_auto_mode(self, enabled=None):
        ac_mode = self._auto_ac_combo.get_active_id() or "balanced"
        bat_mode = self._auto_bat_combo.get_active_id() or "silent"
        if enabled is None:
            enabled = self._auto_switch.get_active()
        self._send_cmd("auto_mode", "set_auto_mode", enabled=enabled, ac=ac_mode, battery=bat_mode)

    def _on_auto_switch(self, switch, state):
        if self._updating:
            return False
        switch.set_state(state)
        self._send_auto_mode(state)
        return True

    def _on_auto_combo_changed(self, _combo):
        if self._updating:
            return
        self._send_auto_mode()

    def _on_fan_switch(self, switch, state):
        if self._updating:
            return False
        switch.set_state(state)
        mode = self._current_mode
        points = copy.deepcopy(self._curve_widget.points)
        self._curve_widget.enabled = state
        self._curve_widget.queue_draw()
        self._send_cmd("fan", "set_fan", mode=mode, enabled=state, curve=points)
        return True

    def _on_curve_commit(self, points):
        mode = self._current_mode
        enabled = self._fan_switch.get_active()
        self._send_cmd("fan", "set_fan", mode=mode, enabled=enabled, curve=points)

    def _on_fan_reset(self, _btn):
        if self._updating:
            return
        mode = self._current_mode
        points = copy.deepcopy(curve.DEFAULT_CURVES[mode])
        enabled = self._fan_switch.get_active()
        self._curve_widget.set_data(points, MODE_RGB[mode], enabled, self._curve_widget.current_temp)
        self._send_cmd("fan", "set_fan", mode=mode, enabled=enabled, curve=points)

    def _schedule_power(self):
        mode = self._current_mode
        pl1 = int(round(self._pl1_scale.get_value()))
        pl2 = int(round(self._pl2_scale.get_value()))
        enabled = self._power_switch.get_active()

        def send():
            self._send_cmd("power", "set_power", mode=mode, enabled=enabled, pl1=pl1, pl2=pl2)

        self._debounce("power", send)

    def _on_power_switch(self, switch, state):
        if self._updating:
            return False
        switch.set_state(state)
        self._cancel_debounce("power")
        mode = self._current_mode
        pl1 = int(round(self._pl1_scale.get_value()))
        pl2 = int(round(self._pl2_scale.get_value()))
        self._send_cmd("power", "set_power", mode=mode, enabled=state, pl1=pl1, pl2=pl2)
        return True

    def _on_pl1_changed(self, _scale):
        if self._updating:
            return
        pl1 = int(round(self._pl1_scale.get_value()))
        pl2 = int(round(self._pl2_scale.get_value()))
        self._updating = True
        try:
            if pl2 < pl1:
                pl2 = pl1
                self._pl2_scale.set_value(pl2)
            self._pl1_label.set_text(f"{pl1} W")
            self._pl2_label.set_text(f"{pl2} W")
        finally:
            self._updating = False
        self._schedule_power()

    def _on_pl2_changed(self, _scale):
        if self._updating:
            return
        pl1 = int(round(self._pl1_scale.get_value()))
        pl2 = int(round(self._pl2_scale.get_value()))
        self._updating = True
        try:
            if pl2 < pl1:
                pl1 = pl2
                self._pl1_scale.set_value(pl1)
            self._pl1_label.set_text(f"{pl1} W")
            self._pl2_label.set_text(f"{pl2} W")
        finally:
            self._updating = False
        self._schedule_power()

    def _on_gpu_clicked(self, _btn, mode):
        if self._updating or self._gpu_local_busy:
            return
        current = (self._last_status or {}).get("gpu", {}).get("mode")
        if mode == current:
            return
        label = GPU_LABELS[mode]
        text = "Bu değişiklik için bilgisayarı yeniden başlatmanız gerekir."
        if mode == "intel":
            text += "\nEco modunda harici ekran çıkışı ve NVIDIA kullanılamaz."
        dialog = Gtk.MessageDialog(
            transient_for=self._window,
            modal=True,
            message_type=Gtk.MessageType.WARNING,
            buttons=Gtk.ButtonsType.NONE,
            text=f"Ekran kartı modu {label} olarak değiştirilsin mi?",
        )
        dialog.format_secondary_text(text)
        dialog.add_button("Vazgeç", Gtk.ResponseType.CANCEL)
        dialog.add_button("Değiştir", Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.CANCEL)
        response = dialog.run()
        dialog.destroy()
        if response != Gtk.ResponseType.OK:
            return

        self._gpu_local_busy = True
        for btn in self._gpu_buttons.values():
            btn.set_sensitive(False)
        self._gpu_spinner.set_visible(True)
        self._gpu_spinner.start()
        self._gpu_hint.set_text("Değiştiriliyor…")

        def work():
            try:
                status = client.request("set_gpu_mode", timeout=GPU_TIMEOUT, mode=mode)
                err = None
            except client.ServiceError as e:
                status = None
                err = str(e)
            GLib.idle_add(self._on_gpu_done, status, err)

        self._gpu_pool.submit(work)

    def _on_gpu_done(self, status, err):
        self._gpu_local_busy = False
        self._gpu_spinner.stop()
        self._gpu_spinner.set_visible(False)
        if err is not None:
            self._cmd_error = err
            if self._last_status is not None:
                self._apply_status(self._last_status)
            else:
                self._update_banner()
            return False
        self._cmd_error = None
        self._last_status = status
        self._apply_status(status)
        return False

    def _on_keyboard_changed(self, _widget):
        if self._updating:
            return
        rgba = self._kbd_color.get_rgba()
        rgb = [
            max(0, min(255, int(round(rgba.red * 255)))),
            max(0, min(255, int(round(rgba.green * 255)))),
            max(0, min(255, int(round(rgba.blue * 255)))),
        ]
        brightness = int(round(self._kbd_bright.get_value()))
        self._kbd_bright_label.set_text("Kapalı" if brightness == 0 else f"{brightness}/4")

        def send():
            self._send_cmd("keyboard", "set_keyboard", color=rgb, brightness=brightness)

        self._debounce("keyboard", send)

    def _on_charge_changed(self, _scale):
        if self._updating:
            return
        raw = self._charge_scale.get_value()
        limit = max(40, min(100, int(round(raw / 5.0)) * 5))
        if abs(raw - limit) > 0.01:
            self._updating = True
            try:
                self._charge_scale.set_value(limit)
            finally:
                self._updating = False
        self._charge_label.set_text("Sınırsız" if limit >= 100 else f"%{limit}")

        def send():
            self._send_cmd("charge", "set_charge_limit", limit=limit)

        self._debounce("charge", send)

    # --- ekran yenileme hızı ---

    def _query_display(self):
        def work():
            info = display.query()
            GLib.idle_add(self._apply_display, info)

        self._display_pool.submit(work)

    def _apply_display(self, info):
        self._display_info = info
        if info is None or not info["rates"]:
            self._display_card.set_visible(False)
            return False

        self._display_hint.set_text(info["mode"].replace("x", "×"))
        rates = tuple(info["rates"])
        if rates != self._display_rates:
            for child in self._display_btn_row.get_children():
                self._display_btn_row.remove(child)
            self._display_buttons = {}
            for rate in rates:
                btn = Gtk.Button(label=_format_rate(rate))
                btn.connect("clicked", self._on_display_rate_clicked, rate)
                btn.show()
                self._display_btn_row.pack_start(btn, True, True, 0)
                self._display_buttons[rate] = btn
            self._display_rates = rates

        current = info["current"]
        for rate, btn in self._display_buttons.items():
            ctx = btn.get_style_context()
            if abs(rate - current) < 0.01:
                ctx.add_class("accent-active")
            else:
                ctx.remove_class("accent-active")
        self._display_card.set_visible(True)
        return False

    def _on_display_rate_clicked(self, _btn, rate):
        info = self._display_info
        if info is None or abs(rate - info["current"]) < 0.01:
            return
        for btn in self._display_buttons.values():
            btn.set_sensitive(False)

        def work():
            try:
                display.set_rate(info, rate)
                err = None
            except RuntimeError as e:
                err = str(e)
            updated = display.query()
            GLib.idle_add(self._on_display_done, updated, err)

        self._display_pool.submit(work)

    def _on_display_done(self, updated, err):
        if err is not None:
            self._cmd_error = f"Ekran: {err}"
            self._update_banner()
        self._apply_display(updated)
        for btn in self._display_buttons.values():
            btn.set_sensitive(True)
        return False

    # --- açılışta başlat ---

    def _refresh_autostart(self):
        self._updating = True
        try:
            self._autostart_switch.set_active(os.path.exists(AUTOSTART_PATH))
        finally:
            self._updating = False

    def _on_autostart_switch(self, switch, state):
        if self._updating:
            return False
        try:
            if state:
                os.makedirs(os.path.dirname(AUTOSTART_PATH), exist_ok=True)
                with open(AUTOSTART_PATH, "w", encoding="utf-8") as f:
                    f.write(AUTOSTART_CONTENT)
            else:
                try:
                    os.unlink(AUTOSTART_PATH)
                except FileNotFoundError:
                    pass
        except OSError as e:
            self._cmd_error = f"Açılışta başlat: {e}"
            self._update_banner()
            switch.set_state(not state)
            return True
        switch.set_state(state)
        return True


def run(hidden=False):
    # Görev çubuğu pencereyi .desktop dosyasıyla bu sınıf adından eşleştirir.
    GLib.set_prgname(ICON_NAME)
    Gdk.set_program_class(ICON_NAME)
    app = SlayerApp(hidden=hidden)
    return app.run([])
