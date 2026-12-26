"""Fanlar ve Güç yan penceresi."""

import copy
import math

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango

from . import config, curve, nvidia, widgets
from .i18n import _
from .report import ReportWindow
from .thermal import ThermalLog, format_elapsed

HYST_LABELS = (_("Çok düşük"), _("Düşük"), _("Orta"), _("Yüksek"), _("Çok yüksek"))
PROFILES = [
    ("power-saver", _("En İyi Güç Verimliliği")),
    ("balanced", _("Dengeli")),
    ("performance", _("En İyi Performans")),
]
BOOST_ITEMS = [("off", _("Devre dışı")), ("on", _("Etkin"))]

# app/Fans.cs 58-60. satır: ilk 8 bayt sıcaklık, son 8 bayt fan yüzdesi
PRESETS = [
    (_("Sessiz"), [[30, 2], [45, 6], [55, 10], [65, 16], [73, 24], [80, 32], [90, 45], [100, 70]]),
    (_("Dengeli"), [[30, 8], [45, 16], [55, 24], [65, 32], [73, 42], [80, 52], [90, 68], [100, 85]]),
    (_("Serin"), [[30, 10], [45, 22], [55, 34], [65, 48], [73, 60], [80, 72], [90, 90], [100, 100]]),
]


class FanCurveChart(Gtk.DrawingArea):
    """8 noktalı fan eğrisi grafiği; SHIFT ile tüm noktalar dikey kaydırılır."""

    LEFT, RIGHT, TOP, BOTTOM = 38, 12, 24, 24
    TEMP_MIN_X, TEMP_MAX_X = 20, 100

    def __init__(self, on_commit, on_drag_start=None):
        super().__init__()
        self._on_commit = on_commit
        self._on_drag_start = on_drag_start
        self._points = copy.deepcopy(curve.DEFAULT_CURVES["balanced"])
        self._enabled = False
        self._current_temp = None
        self._dragging = None
        self._hovered = None
        self._changed = False
        self._kb_index = 0
        self._kb_changed = False

        self.set_can_focus(True)
        self.set_size_request(420, 300)
        self.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.BUTTON_RELEASE_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
            | Gdk.EventMask.LEAVE_NOTIFY_MASK
            | Gdk.EventMask.KEY_PRESS_MASK
            | Gdk.EventMask.KEY_RELEASE_MASK
            | Gdk.EventMask.FOCUS_CHANGE_MASK
        )
        self.connect("draw", self._draw)
        self.connect("button-press-event", self._on_press)
        self.connect("motion-notify-event", self._on_motion)
        self.connect("button-release-event", self._on_release)
        self.connect("leave-notify-event", self._on_leave)
        self.connect("key-press-event", self._on_key_press)
        self.connect("key-release-event", self._on_key_release)
        self.connect("focus-in-event", self._on_focus_in)
        self.connect("focus-out-event", self._on_focus_out)
        self.connect("unmap", self._cancel_drag)
        self.connect("state-flags-changed", self._on_state_changed)

    def _cancel_drag(self, *_):
        self._dragging = None
        self._changed = False
        self._kb_changed = False

    def _on_state_changed(self, *_):
        if not self.is_sensitive():
            self._cancel_drag()

    @property
    def dragging(self):
        return self._dragging is not None or self._kb_changed

    def set_curve(self, points, enabled):
        if not self.dragging:
            self._points = copy.deepcopy(points)
        self._enabled = bool(enabled)
        self.queue_draw()

    def set_temp(self, temp):
        if temp != self._current_temp:
            self._current_temp = temp
            self.queue_draw()

    def _plot_rect(self):
        w = max(1, self.get_allocated_width() - self.LEFT - self.RIGHT)
        h = max(1, self.get_allocated_height() - self.TOP - self.BOTTOM)
        return self.LEFT, self.TOP, w, h

    def _to_xy(self, temp, duty, x0, y0, w, h):
        x = x0 + (temp - self.TEMP_MIN_X) / (self.TEMP_MAX_X - self.TEMP_MIN_X) * w
        y = y0 + (1.0 - duty / 100.0) * h
        return x, y

    def _from_xy(self, px, py, x0, y0, w, h):
        temp = self.TEMP_MIN_X + (px - x0) / w * (self.TEMP_MAX_X - self.TEMP_MIN_X)
        duty = (1.0 - (py - y0) / h) * 100.0
        return temp, duty

    def _hit(self, px, py):
        x0, y0, w, h = self._plot_rect()
        best, dist_min = None, 14.0
        for i, (t, d) in enumerate(self._points):
            cx, cy = self._to_xy(t, d, x0, y0, w, h)
            dist = math.hypot(px - cx, py - cy)
            if dist <= dist_min:
                best, dist_min = i, dist
        return best

    def _move_point(self, idx, raw_t, raw_d, shift):
        pts = self._points
        n = len(pts)
        new_d = max(0, min(100, int(round(raw_d))))

        if shift:
            delta = new_d - pts[idx][1]
            if delta == 0:
                return False
            for point in pts:
                point[1] = max(0, min(100, point[1] + delta))
            return True

        min_t = curve.TEMP_MIN + idx
        max_t = curve.TEMP_MAX - (n - 1 - idx)
        new_t = max(min_t, min(max_t, int(round(raw_t))))
        if pts[idx] == [new_t, new_d]:
            return False

        pts[idx] = [new_t, new_d]
        for j in range(idx + 1, n):
            if pts[j][0] <= pts[j - 1][0]:
                pts[j][0] = pts[j - 1][0] + 1
            if pts[j][1] < pts[j - 1][1]:
                pts[j][1] = pts[j - 1][1]
        for j in range(idx - 1, -1, -1):
            if pts[j][0] >= pts[j + 1][0]:
                pts[j][0] = pts[j + 1][0] - 1
            if pts[j][1] > pts[j + 1][1]:
                pts[j][1] = pts[j + 1][1]
        return True

    def _on_press(self, _w, event):
        if event.button != 1 or not self.is_sensitive():
            return False
        self.grab_focus()
        idx = self._hit(event.x, event.y)
        if idx is None:
            return False
        self._kb_index = idx
        self._dragging = idx
        self._changed = False
        if self._on_drag_start:
            self._on_drag_start()
        self.queue_draw()
        return True

    def _on_motion(self, _w, event):
        if not self.is_sensitive():
            return False
        if self._dragging is None:
            hovered = self._hit(event.x, event.y)
            if hovered != self._hovered:
                self._hovered = hovered
                self.queue_draw()
            return False
        x0, y0, w, h = self._plot_rect()
        raw_t, raw_d = self._from_xy(event.x, event.y, x0, y0, w, h)
        shift = bool(event.state & Gdk.ModifierType.SHIFT_MASK)
        if self._move_point(self._dragging, raw_t, raw_d, shift):
            self._changed = True
            self.queue_draw()
        return True

    def _on_release(self, _w, event):
        if event.button != 1 or self._dragging is None:
            return False
        self._dragging = None
        changed = self._changed or self._kb_changed
        self._changed = False
        self._kb_changed = False
        self.queue_draw()
        if changed:
            self._on_commit(copy.deepcopy(self._points))
        return True

    def _commit_kb(self):
        if not self._kb_changed:
            return
        self._kb_changed = False
        self.queue_draw()
        self._on_commit(copy.deepcopy(self._points))

    def _on_key_press(self, _w, event):
        if not self.is_sensitive():
            return False
        keyval = event.keyval
        shift = bool(event.state & Gdk.ModifierType.SHIFT_MASK)
        n = len(self._points)

        if keyval == Gdk.KEY_ISO_Left_Tab or (keyval == Gdk.KEY_Tab and shift):
            if self._kb_index > 0:
                self._kb_index -= 1
                self.queue_draw()
                return True
            return False
        if keyval == Gdk.KEY_Tab:
            if self._kb_index < n - 1:
                self._kb_index += 1
                self.queue_draw()
                return True
            return False
        if keyval == Gdk.KEY_Home:
            self._kb_index = 0
            self.queue_draw()
            return True
        if keyval == Gdk.KEY_End:
            self._kb_index = n - 1
            self.queue_draw()
            return True

        step = 5 if shift else 1
        delta = {
            Gdk.KEY_Left: (-step, 0),
            Gdk.KEY_Right: (step, 0),
            Gdk.KEY_Up: (0, step),
            Gdk.KEY_Down: (0, -step),
        }.get(keyval)
        if delta is None:
            return False
        t, d = self._points[self._kb_index]
        if self._move_point(self._kb_index, t + delta[0], d + delta[1], False):
            if not self._kb_changed:
                self._kb_changed = True
                if self._on_drag_start:
                    self._on_drag_start()
            self.queue_draw()
        return True

    def _on_key_release(self, _w, event):
        if not self.is_sensitive():
            return False
        if event.keyval in (Gdk.KEY_Left, Gdk.KEY_Right, Gdk.KEY_Up, Gdk.KEY_Down):
            self._commit_kb()
            return True
        return False

    def _on_focus_in(self, *_):
        self.queue_draw()
        return False

    def _on_focus_out(self, *_):
        if self.is_sensitive():
            self._commit_kb()
        self.queue_draw()
        return False

    def _on_leave(self, _w, _event):
        if self._hovered is not None:
            self._hovered = None
            self.queue_draw()
        return False

    def _draw(self, _w, cr):
        alloc_w = self.get_allocated_width()
        alloc_h = self.get_allocated_height()
        x0, y0, w, h = self._plot_rect()

        cr.set_source_rgb(*widgets.rgb(widgets.theme["chart"]))
        cr.rectangle(0, 0, alloc_w, alloc_h)
        cr.fill()

        fore = widgets.rgb(widgets.theme["fore"])
        grid = widgets.rgb(widgets.theme["grid"])
        cr.select_font_face("sans-serif", 0, 0)

        cr.set_font_size(11)
        cr.set_source_rgb(*fore)
        title = "CPU + GPU"
        ext = cr.text_extents(title)
        cr.move_to(x0 + (w - ext.width) / 2, 16)
        cr.show_text(title)

        cr.set_font_size(10)
        for duty in (0, 20, 40, 60, 80, 100):
            _w, y = self._to_xy(self.TEMP_MIN_X, duty, x0, y0, w, h)
            cr.set_source_rgb(*grid)
            cr.set_line_width(1)
            cr.move_to(x0, y)
            cr.line_to(x0 + w, y)
            cr.stroke()
            cr.set_source_rgb(*fore)
            txt = f"{duty}%"
            ext = cr.text_extents(txt)
            cr.move_to(x0 - ext.width - 5, y + ext.height / 2)
            cr.show_text(txt)

        for temp in range(20, 101, 10):
            x, _w = self._to_xy(temp, 0, x0, y0, w, h)
            cr.set_source_rgb(*grid)
            cr.set_line_width(1)
            cr.move_to(x, y0)
            cr.line_to(x, y0 + h)
            cr.stroke()
            cr.set_source_rgb(*fore)
            txt = f"{temp}°"
            ext = cr.text_extents(txt)
            cr.move_to(x - ext.width / 2, y0 + h + 15)
            cr.show_text(txt)

        cr.set_source_rgb(*grid)
        cr.rectangle(x0, y0, w, h)
        cr.stroke()

        # Anlık sıcaklık çizgisi
        if self._current_temp is not None:
            ct = max(self.TEMP_MIN_X, min(self.TEMP_MAX_X, self._current_temp))
            tx, _w = self._to_xy(ct, 0, x0, y0, w, h)
            cr.save()
            cr.set_source_rgba(*fore, 0.55)
            cr.set_dash([3, 3])
            cr.set_line_width(1)
            cr.move_to(tx, y0)
            cr.line_to(tx, y0 + h)
            cr.stroke()
            cr.restore()

        color = widgets.rgb(widgets.STANDARD if self._enabled else widgets.GRAY)
        coords = [self._to_xy(t, d, x0, y0, w, h) for t, d in self._points]
        cr.set_source_rgb(*color)
        cr.set_line_width(2)
        cr.move_to(*coords[0])
        for cx, cy in coords[1:]:
            cr.line_to(cx, cy)
        cr.stroke()

        if self._dragging is not None:
            active = self._dragging
        elif self._kb_changed:
            active = self._kb_index
        elif self._hovered is not None:
            active = self._hovered
        elif self.has_focus():
            active = self._kb_index
        else:
            active = None
        for i, (cx, cy) in enumerate(coords):
            cr.arc(cx, cy, 6.5 if i == active else 5, 0, math.tau)
            cr.set_source_rgb(*color)
            cr.fill()

        if active is not None:
            t, d = self._points[active]
            tip = _(f"{t}°C  %{d}")
            ext = cr.text_extents(tip)
            cx, cy = coords[active]
            tx = max(x0 + 4, min(x0 + w - ext.width - 4, cx - ext.width / 2))
            ty = cy - 12 if cy - 22 > y0 else cy + 20
            cr.set_source_rgb(*fore)
            cr.move_to(tx, ty)
            cr.show_text(tip)
        return False


class FansWindow(Gtk.Window):
    def __init__(self, app):
        super().__init__(title=_("Fanlar ve Güç"))
        self._app = app
        self._updating = False
        self._mode = "balanced"
        self._cmd_mode = None
        self._mode_keys = []
        self._log = ThermalLog()
        self._report = None
        self._log_timer = None
        self._log_ticks = 0
        self._last_logged_mode = None
        self._drag_modes = {}
        self._chart_drag_mode = None

        self.set_transient_for(app.window)
        self.set_resizable(False)
        self.get_style_context().add_class("gh-window")
        self.connect("delete-event", self._on_delete)
        self.connect("unmap", self._on_unmap)
        self.connect("destroy", self._on_destroy)

        root = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        root.set_border_width(14)
        self.add(root)

        left = self._build_left()
        left.set_size_request(265, -1)
        right = self._build_right()
        right.set_size_request(420, -1)
        root.pack_start(left, False, False, 0)
        root.pack_start(right, True, True, 0)

        self._cpu_panel.show_all()
        self._gpu_panel.show_all()
        self._cpu_panel.set_no_show_all(True)
        self._gpu_panel.set_no_show_all(True)
        self._select_tab("cpu")

    def _on_delete(self, *_):
        self._save_mode_command()
        self.hide()
        return True

    def _on_unmap(self, *_):
        self._save_mode_command()
        self._drag_modes.clear()
        self._chart_drag_mode = None

    def _on_drag_start(self, slider):
        self._drag_modes[slider] = self._mode

    def _on_slider_state(self, slider, *_):
        if not slider.is_sensitive():
            self._drag_modes.pop(slider, None)

    def _on_slider_commit(self, slider, value, on_commit):
        drag_mode = self._drag_modes.pop(slider, None)
        if drag_mode is not None and drag_mode != self._mode:
            self.update(self._app.status)
            return
        on_commit(value)

    def _on_chart_drag_start(self):
        self._chart_drag_mode = self._mode

    def _on_chart_state(self, chart, *_):
        if not chart.is_sensitive():
            self._chart_drag_mode = None

    def _on_destroy(self, *_):
        if self._log_timer is not None:
            GLib.source_remove(self._log_timer)
            self._log_timer = None

    # --- sol sütun ---

    def _build_left(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        tabs = Gtk.Box(spacing=6)
        tabs.set_homogeneous(True)
        self._tab_cpu = widgets.RButton("CPU", icon="cpu", accent=widgets.GRAY, height=32)
        self._tab_gpu = widgets.RButton("GPU", icon="gpu", accent=widgets.GRAY, height=32)
        self._tab_cpu.connect("clicked", lambda *_: self._select_tab("cpu"))
        self._tab_gpu.connect("clicked", lambda *_: self._select_tab("gpu"))
        tabs.pack_start(self._tab_cpu, True, True, 0)
        tabs.pack_start(self._tab_gpu, True, True, 0)
        box.pack_start(tabs, False, False, 0)

        self._cpu_panel = self._build_cpu_panel()
        self._gpu_panel = self._build_gpu_panel()
        box.pack_start(self._cpu_panel, True, True, 0)
        box.pack_start(self._gpu_panel, True, True, 0)
        return box

    def _select_tab(self, name):
        is_cpu = name == "cpu"
        self._tab_cpu.set_active(is_cpu)
        self._tab_gpu.set_active(not is_cpu)
        self._cpu_panel.set_visible(is_cpu)
        self._gpu_panel.set_visible(not is_cpu)

    def _build_cpu_panel(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)

        hdr, _w = widgets.header("gauge", _("Güç Modu"))
        box.pack_start(hdr, False, False, 0)
        self._profile_combo = widgets.combo(PROFILES, lambda *_: self._send_cpu())
        box.pack_start(self._profile_combo, False, False, 0)

        hdr, _w = widgets.header("boost", _("CPU Artışı"))
        hdr.set_margin_top(4)
        box.pack_start(hdr, False, False, 0)
        self._boost_combo = widgets.combo(BOOST_ITEMS, lambda *_: self._send_cpu())
        box.pack_start(self._boost_combo, False, False, 0)

        self._power_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self._power_box.set_margin_top(6)
        hdr, _w = widgets.header("cpu", _("Güç Sınırları (PPT)"))
        self._power_box.pack_start(hdr, False, False, 0)

        self._pl1_val, self._pl1 = self._add_slider(
            self._power_box, _("Sürekli (PL1)"), config.POWER_MIN, config.POWER_MAX, 1,
            self._on_pl1_changed, lambda *_: self._send_power())
        self._pl2_val, self._pl2 = self._add_slider(
            self._power_box, "Turbo (PL2)", config.POWER_MIN, config.POWER_MAX, 1,
            self._on_pl2_changed, lambda *_: self._send_power())

        self._power_check = Gtk.CheckButton(label=_("Güç Sınırlarını Uygula"))
        self._power_check.set_margin_top(4)
        self._power_check.connect("toggled", lambda *_: self._send_power())
        self._power_box.pack_start(self._power_check, False, False, 0)
        box.pack_start(self._power_box, False, False, 0)

        box.pack_start(widgets.label(_("Mod Komutu"), "gh-title"), False, False, 0)
        self._cmd_entry = Gtk.Entry(placeholder_text=_("Bu moda geçince çalışacak komut"))
        self._cmd_entry.set_width_chars(1)
        self._cmd_entry.connect("activate", lambda *_: self._save_mode_command())
        self._cmd_entry.connect("focus-out-event", self._on_cmd_focus_out)
        box.pack_start(self._cmd_entry, False, False, 0)
        return box

    def _build_gpu_panel(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self._gpu_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        hdr, _w = widgets.header("gpu", _("GPU Ayarları"))
        self._gpu_box.pack_start(hdr, False, False, 0)

        self._core_val, self._core = self._add_slider(
            self._gpu_box, _("Çekirdek Frekans Dengesi"), nvidia.CORE_MIN, nvidia.CORE_MAX, 5,
            lambda v: self._core_val.set_text(f"{v:+d} MHz"),
            lambda *_: self._send_gpu_tuning())
        self._mem_val, self._mem = self._add_slider(
            self._gpu_box, _("Bellek Frekans Dengesi"), nvidia.MEMORY_MIN, nvidia.MEMORY_MAX, 10,
            lambda v: self._mem_val.set_text(f"{v:+d} MHz"),
            lambda *_: self._send_gpu_tuning())
        self._clock_val, self._clock = self._add_slider(
            self._gpu_box, _("Çekirdek Frekans Sınırı"), nvidia.CLOCK_MIN, nvidia.CLOCK_MAX, 50,
            self._set_clock_label,
            lambda *_: self._send_gpu_tuning())

        self._gpu_check = Gtk.CheckButton(label=_("GPU Ayarlarını Uygula"))
        self._gpu_check.set_margin_top(4)
        self._gpu_check.connect("toggled", lambda *_: self._send_gpu_tuning())
        self._gpu_box.pack_start(self._gpu_check, False, False, 0)
        box.pack_start(self._gpu_box, False, False, 0)

        warn = widgets.label(_("Aşırı değerler sürücünün çökmesine yol açabilir."),
                             "gh-muted", wrap=True)
        warn.set_margin_top(4)
        box.pack_start(warn, False, False, 0)
        return box

    def _add_slider(self, parent, caption, low, high, step, on_changed, on_commit):
        row = Gtk.Box(spacing=6)
        row.pack_start(widgets.label(caption), True, True, 0)
        val_label = widgets.label("", "gh-title", xalign=1.0)
        row.pack_end(val_label, False, False, 0)
        slider = widgets.Slider(low, high, step)
        slider.connect("changed", lambda _s, v: on_changed(v))
        slider.connect("drag-started", self._on_drag_start)
        slider.connect("state-flags-changed", self._on_slider_state)
        slider.connect("committed", lambda s, v: self._on_slider_commit(s, v, on_commit))
        parent.pack_start(row, False, False, 0)
        parent.pack_start(slider, False, False, 0)
        return val_label, slider

    def _set_clock_label(self, value):
        self._clock_val.set_text(_("Varsayılan") if value >= nvidia.CLOCK_MAX else f"{value} MHz")

    # --- sağ sütun ---

    def _build_right(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)

        mode_tools = Gtk.Box(spacing=4)
        self._mode_combo = widgets.combo([], self._on_mode_changed)
        for cell in self._mode_combo.get_cells():
            cell.set_property("ellipsize", Pango.EllipsizeMode.END)
            cell.set_property("max-width-chars", 12)
        self._btn_add = widgets.RButton("+", secondary=True, height=28)
        self._btn_rename = widgets.RButton("✎", secondary=True, height=28)
        self._btn_remove = widgets.RButton("−", secondary=True, height=28)
        for btn, tip, cb in (
            (self._btn_add, _("Yeni özel mod ekle"), self._on_add_mode),
            (self._btn_rename, _("Modu yeniden adlandır"), self._on_rename_mode),
            (self._btn_remove, _("Özel modu sil"), self._on_remove_mode),
        ):
            btn.set_size_request(30, 28)
            btn.set_tooltip_text(tip)
            btn.connect("clicked", lambda _b, fn=cb: fn())
        mode_tools.pack_start(self._mode_combo, False, False, 0)
        mode_tools.pack_start(self._btn_add, False, False, 0)
        mode_tools.pack_start(self._btn_rename, False, False, 0)
        mode_tools.pack_start(self._btn_remove, False, False, 0)

        hdr, self._fan_title = widgets.header("fan", _("Fan Eğrileri: Dengeli"), mode_tools)
        self._fan_title.set_ellipsize(Pango.EllipsizeMode.END)
        self._fan_title.set_max_width_chars(18)
        box.pack_start(hdr, False, False, 0)

        self._chart = FanCurveChart(self._on_curve_commit, self._on_chart_drag_start)
        self._chart.connect("state-flags-changed", self._on_chart_state)
        box.pack_start(self._chart, False, False, 0)

        self._hyst_up, self._hyst_up_val = self._add_hyst(box, _("Histerezis Artış"))
        self._hyst_down, self._hyst_down_val = self._add_hyst(box, _("Histerezis Azalış"))

        preset_row = Gtk.Box(spacing=6)
        self._preset_buttons = []
        for name, pts in PRESETS:
            btn = widgets.RButton(name, secondary=True, accent=widgets.STANDARD, height=32)
            btn.connect("clicked", lambda _b, n=name, p=pts: self._apply_preset(n, p))
            preset_row.pack_start(btn, True, True, 0)
            self._preset_buttons.append((btn, pts))

        self._btn_record = widgets.RButton(
            _("Termal Kayıt"), secondary=True, accent=widgets.TURBO, height=32)
        self._btn_record.connect("clicked", lambda *_: self._toggle_recording())
        self._btn_report = widgets.RButton(_("Rapor"), secondary=True, height=32)
        self._btn_report.connect("clicked", lambda *_: self._open_report())
        preset_row.pack_start(self._btn_record, True, True, 0)
        preset_row.pack_start(self._btn_report, True, True, 0)
        box.pack_start(preset_row, False, False, 0)

        footer = Gtk.Box(spacing=8)
        self._btn_reset = widgets.RButton(_("Fabrika Ayarları"), secondary=True, height=32)
        self._btn_reset.connect("clicked", lambda *_: self._on_reset())
        self._fan_check = Gtk.CheckButton(label=_("Fan Eğrisini Uygula"))
        self._fan_check.connect("toggled", lambda *_: self._send_fan())
        footer.pack_start(self._btn_reset, False, False, 0)
        footer.pack_end(self._fan_check, False, False, 0)
        box.pack_start(footer, False, False, 0)
        return box

    def _add_hyst(self, parent, caption):
        row = Gtk.Box(spacing=8)
        lbl = widgets.label(caption)
        lbl.set_size_request(115, -1)
        val_lbl = widgets.label(HYST_LABELS[2], xalign=1.0)
        val_lbl.set_size_request(82, -1)
        slider = widgets.Slider(1, config.HYST_MAX, 1)
        slider.connect("changed", lambda _s, v: val_lbl.set_text(HYST_LABELS[v - 1]))
        slider.connect("drag-started", self._on_drag_start)
        slider.connect("state-flags-changed", self._on_slider_state)
        slider.connect(
            "committed",
            lambda s, v: self._on_slider_commit(s, v, lambda _v: self._send_fan()),
        )
        row.pack_start(lbl, False, False, 0)
        row.pack_start(slider, True, True, 0)
        row.pack_end(val_lbl, False, False, 0)
        parent.pack_start(row, False, False, 0)
        return slider, val_lbl

    # --- olaylar ---

    def _on_pl1_changed(self, value):
        self._pl1_val.set_text(f"{value}W")
        if value > self._pl2.get_value():
            self._pl2.set_value(value)
            self._pl2_val.set_text(f"{value}W")

    def _on_pl2_changed(self, value):
        self._pl2_val.set_text(f"{value}W")
        if value < self._pl1.get_value():
            self._pl1.set_value(value)
            self._pl1_val.set_text(f"{value}W")

    def _on_cmd_focus_out(self, _entry, _event):
        self._save_mode_command()
        return False

    def _save_mode_command(self, mode=None):
        if self._updating:
            return
        target = self._cmd_mode if mode is None else mode
        status = self._app.status
        if not target or (status and target not in status["config"]["modes"]):
            return
        text = self._cmd_entry.get_text()
        cmds = dict(self._app.prefs.get("mode_commands") or {})
        if text == cmds.get(target, ""):
            return
        if text:
            cmds[target] = text
        else:
            cmds.pop(target, None)
        self._app.set_pref("mode_commands", cmds)

    def _send_cpu(self):
        if self._updating:
            return
        profile = self._profile_combo.get_active_id()
        boost = self._boost_combo.get_active_id() == "on"
        if profile:
            self._app.send("cpu", "set_cpu", mode=self._mode, boost=boost, profile=profile)

    def _send_power(self):
        if self._updating:
            return
        self._app.send(
            "power", "set_power", mode=self._mode,
            enabled=self._power_check.get_active(),
            pl1=self._pl1.get_value(), pl2=self._pl2.get_value(),
        )

    def _send_gpu_tuning(self):
        if self._updating:
            return
        self._app.send(
            "gpu_tuning", "set_gpu_tuning", mode=self._mode,
            enabled=self._gpu_check.get_active(),
            core=self._core.get_value(),
            memory=self._mem.get_value(),
            clock=self._clock.get_value(),
        )

    def _send_fan(self, points=None, enabled=None, hyst_up=None, hyst_down=None):
        if self._updating:
            return
        pts = self._chart._points if points is None else points
        on = self._fan_check.get_active() if enabled is None else enabled
        up = self._hyst_up.get_value() if hyst_up is None else hyst_up
        down = self._hyst_down.get_value() if hyst_down is None else hyst_down
        self._chart.set_curve(pts, on)
        self._sync_presets(pts)
        self._app.send(
            "fan", "set_fan", mode=self._mode, enabled=on,
            curve=copy.deepcopy(pts), hyst_up=up, hyst_down=down,
        )

    def _on_curve_commit(self, points):
        drag_mode, self._chart_drag_mode = self._chart_drag_mode, None
        if drag_mode is not None and drag_mode != self._mode:
            self.update(self._app.status)
            return
        self._send_fan(points=points)

    def _apply_preset(self, name, points):
        self._updating = True
        try:
            self._fan_check.set_active(True)
        finally:
            self._updating = False
        self._send_fan(points=points, enabled=True)
        self._log.event(self._app.status, _(f"Ön ayar: {name}"))

    def _on_reset(self):
        status = self._app.status
        if not status:
            return
        mode = self._mode
        base = status["config"]["modes"][mode]["base"]
        if not self._app.confirm(
            self,
            _("Fabrika Ayarları"),
            _("Bu modun fan, güç ve GPU ayarları varsayılana dönecek."),
            _("Sıfırla"),
        ):
            return
        defaults = config.mode_defaults(base)
        if mode == self._mode:
            self._updating = True
            try:
                self._fan_check.set_active(defaults["fan_enabled"])
                self._hyst_up.set_value(defaults["hyst_up"])
                self._hyst_up_val.set_text(HYST_LABELS[defaults["hyst_up"] - 1])
                self._hyst_down.set_value(defaults["hyst_down"])
                self._hyst_down_val.set_text(HYST_LABELS[defaults["hyst_down"] - 1])
                self._chart.set_curve(defaults["curve"], defaults["fan_enabled"])
                self._sync_presets(defaults["curve"])
            finally:
                self._updating = False
        self._app.send(
            "fan", "set_fan", mode=mode, enabled=defaults["fan_enabled"],
            curve=copy.deepcopy(defaults["curve"]),
            hyst_up=defaults["hyst_up"], hyst_down=defaults["hyst_down"],
        )
        self._app.send(
            "cpu", "set_cpu", mode=mode,
            boost=defaults["boost"], profile=defaults["profile"],
        )
        self._app.send(
            "power", "set_power", mode=mode,
            enabled=defaults["power_enabled"],
            pl1=defaults["pl1"], pl2=defaults["pl2"],
        )
        gpu = defaults["gpu"]
        self._app.send(
            "gpu_tuning", "set_gpu_tuning", mode=mode,
            enabled=gpu["enabled"], core=gpu["core"],
            memory=gpu["memory"], clock=gpu["clock"],
        )

    def _on_mode_changed(self, mode_id):
        if self._updating or not mode_id or mode_id == self._mode:
            return
        self._app.send("mode", "set_mode", mode=mode_id)

    def _prompt_name(self, title, initial=""):
        dialog = Gtk.Dialog(title=title, transient_for=self, modal=True)
        dialog.add_button(_("İptal"), Gtk.ResponseType.CANCEL)
        dialog.add_button(_("Tamam"), Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.OK)
        dialog.get_style_context().add_class("gh-window")
        entry = Gtk.Entry(text=initial, max_length=24, activates_default=True)
        entry.set_margin_top(10)
        entry.set_margin_bottom(10)
        entry.set_margin_start(12)
        entry.set_margin_end(12)
        dialog.get_content_area().add(entry)
        dialog.show_all()
        resp = dialog.run()
        text = entry.get_text().strip()
        dialog.destroy()
        return text if resp == Gtk.ResponseType.OK and text else None

    def _on_add_mode(self):
        name = self._prompt_name(_("Yeni Özel Mod"))
        if name:
            self._app.send("mode", "add_mode", name=name)

    def _on_rename_mode(self):
        status = self._app.status
        mode = self._mode
        if not status or not mode.startswith("custom"):
            return
        current = status["config"]["modes"][mode]["name"]
        name = self._prompt_name(_("Modu Yeniden Adlandır"), current)
        if name and name != current:
            self._app.send("mode", "rename_mode", mode=mode, name=name)

    def _on_remove_mode(self):
        status = self._app.status
        mode = self._mode
        if not status or not mode.startswith("custom"):
            return
        current = status["config"]["modes"][mode]["name"]
        if self._app.confirm(self, _("Modu Sil"), _(f'"{current}" modu silinsin mi?'), _("Sil")):
            self._app.send("mode", "remove_mode", mode=mode)

    # --- termal kayıt ---

    @property
    def recording(self):
        return self._log.recording

    def _toggle_recording(self):
        if self._log.recording:
            self._log.stop()
            if self._log_timer is not None:
                GLib.source_remove(self._log_timer)
                self._log_timer = None
            self._last_logged_mode = None
        else:
            if not self._log.start():
                self._app.show_error(_("Termal kayıt başlatılamadı"))
                return
            status = self._app.status
            self._log_ticks = 0
            self._last_logged_mode = status["config"]["mode"] if status else None
            self._log.sample(status)
            self._log_timer = GLib.timeout_add(1000, self._on_log_tick)
        self._update_record_button()
        self._app._sync_poll_interval()
        if self._report and self._report.get_visible():
            self._report.reload()

    def _on_log_tick(self):
        if not self._log.recording:
            self._log_timer = None
            return False
        status = self._app.status
        if status:
            cfg = status["config"]
            mode_id = cfg["mode"]
            if self._last_logged_mode != mode_id:
                self._last_logged_mode = mode_id
                self._log.event(status, _(f"Mod: {cfg['modes'][mode_id]['name']}"))
        self._log_ticks += 1
        if self._log_ticks % 5 == 0:
            self._log.sample(status)
        self._update_record_button()
        return True

    def _update_record_button(self):
        if self._log.recording:
            self._btn_record.set_active(True)
            self._btn_record.set_text(_(f"Durdur · {format_elapsed(self._log.elapsed())}"))
        else:
            self._btn_record.set_active(False)
            self._btn_record.set_text(_("Termal Kayıt"))

    def _open_report(self):
        if self._report is None:
            self._report = ReportWindow(self._app, self._log)
        self._report.reload()
        self._report.show_all()
        self._report.present()

    # --- durum güncelleme ---

    def _sync_presets(self, points):
        for btn, preset in self._preset_buttons:
            btn.set_active(points == preset)

    def _set_controls_sensitive(self, enabled):
        self._cpu_panel.set_sensitive(enabled)
        self._gpu_panel.set_sensitive(enabled)
        self._mode_combo.set_sensitive(enabled)
        self._btn_add.set_sensitive(enabled)
        self._btn_rename.set_sensitive(enabled)
        self._btn_remove.set_sensitive(enabled)
        self._chart.set_sensitive(enabled)
        self._hyst_up.set_sensitive(enabled)
        self._hyst_down.set_sensitive(enabled)
        for btn, _ in self._preset_buttons:
            btn.set_sensitive(enabled)
        self._btn_reset.set_sensitive(enabled)
        self._fan_check.set_sensitive(enabled)

    def update(self, status):
        self._update_record_button()
        if not status:
            self._set_controls_sensitive(False)
            return

        cfg = status["config"]
        modes = cfg["modes"]
        mode_id = cfg["mode"]
        item = modes[mode_id]
        self._mode = mode_id

        # Odaktayken mod değişirse yazılan metin önceki moda kaydedilsin.
        if (
            self._cmd_mode is not None
            and self._cmd_mode in modes
            and mode_id != self._cmd_mode
            and self._cmd_entry.has_focus()
        ):
            self._save_mode_command(self._cmd_mode)

        sensors = status.get("sensors") or {}
        temps = [t for t in (sensors.get("cpu_temp"), sensors.get("gpu_temp")) if t is not None]
        self._chart.set_temp(max(temps) if temps else None)

        self._updating = True
        try:
            self._set_controls_sensitive(True)
            for widget in (self._fan_check, self._chart, self._hyst_up, self._hyst_down,
                           *(b for b, _w in self._preset_buttons)):
                widget.set_sensitive(bool(status.get("ec")))

            cmd_mode_changed = mode_id != self._cmd_mode
            self._cmd_mode = mode_id
            if not self._cmd_entry.has_focus() or cmd_mode_changed:
                cmd = (self._app.prefs.get("mode_commands") or {}).get(mode_id, "")
                if self._cmd_entry.get_text() != cmd:
                    self._cmd_entry.set_text(cmd)

            self._fan_title.set_text(_(f"Fan Eğrileri: {item['name']}"))
            mode_pairs = [(k, v["name"]) for k, v in modes.items()]
            if not self._app.is_locked("mode"):
                if mode_pairs != self._mode_keys:
                    self._mode_keys = mode_pairs
                    self._mode_combo.remove_all()
                    for k, name in mode_pairs:
                        self._mode_combo.append(k, name)
                self._mode_combo.set_active_id(mode_id)
            is_custom = mode_id.startswith("custom")
            self._btn_rename.set_sensitive(is_custom)
            self._btn_remove.set_sensitive(is_custom)

            if not self._app.is_locked("cpu"):
                self._profile_combo.set_active_id(item["profile"])
                self._boost_combo.set_active_id("on" if item["boost"] else "off")

            power_ok = bool(status.get("power_supported"))
            self._power_box.set_sensitive(power_ok)
            if not self._app.is_locked("power"):
                self._power_check.set_active(item["power_enabled"])
                if not (self._pl1.dragging or self._pl2.dragging):
                    self._pl1.set_value(item["pl1"])
                    self._pl1_val.set_text(f"{item['pl1']}W")
                    self._pl2.set_value(item["pl2"])
                    self._pl2_val.set_text(f"{item['pl2']}W")

            gpu = status.get("gpu") or {}
            gpu_ok = bool(gpu.get("driver")) and gpu.get("mode") != "intel"
            self._gpu_box.set_sensitive(gpu_ok)
            if not self._app.is_locked("gpu_tuning"):
                tuning = item["gpu"]
                self._gpu_check.set_active(tuning["enabled"])
                if not self._core.dragging:
                    self._core.set_value(tuning["core"])
                    self._core_val.set_text(f"{tuning['core']:+d} MHz")
                if not self._mem.dragging:
                    self._mem.set_value(tuning["memory"])
                    self._mem_val.set_text(f"{tuning['memory']:+d} MHz")
                if not self._clock.dragging:
                    self._clock.set_value(tuning["clock"])
                    self._set_clock_label(tuning["clock"])

            if not self._app.is_locked("fan") and not self._chart.dragging:
                self._fan_check.set_active(item["fan_enabled"])
                self._chart.set_curve(item["curve"], item["fan_enabled"])
                if not self._hyst_up.dragging:
                    self._hyst_up.set_value(item["hyst_up"])
                    self._hyst_up_val.set_text(HYST_LABELS[item["hyst_up"] - 1])
                if not self._hyst_down.dragging:
                    self._hyst_down.set_value(item["hyst_down"])
                    self._hyst_down_val.set_text(HYST_LABELS[item["hyst_down"] - 1])
                self._sync_presets(item["curve"])
        finally:
            self._updating = False
