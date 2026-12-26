"""Termal rapor penceresi: kayıtlı oturumların sıcaklık grafiği ve özeti."""

import math
import os
from datetime import datetime

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk

from . import widgets
from .i18n import _
from .thermal import format_elapsed

TEMP_MIN = 20
TEMP_MAX = 105


def _percent_over(values, threshold):
    if not values:
        return 0.0
    return sum(1 for v in values if v > threshold) * 100.0 / len(values)


def build_summary(rows):
    samples = [r for r in rows if r["cpu"] is not None or r["gpu"] is not None]
    if not samples:
        return "—"

    cpu_vals = [r["cpu"] for r in samples if r["cpu"] is not None]
    gpu_vals = [r["gpu"] for r in samples if r["gpu"] is not None]
    lines = []

    if cpu_vals:
        lines.append(
            _(f"CPU   Maks {max(cpu_vals):.0f}°C   Ort {sum(cpu_vals) / len(cpu_vals):.0f}°C"
            f"   >90°C %{_percent_over(cpu_vals, 90):.0f}")
        )
    if gpu_vals:
        lines.append(
            _(f"GPU   Maks {max(gpu_vals):.0f}°C   Ort {sum(gpu_vals) / len(gpu_vals):.0f}°C"
            f"   >85°C %{_percent_over(gpu_vals, 85):.0f}")
        )

    max_rpm = max(max(r["cpu_rpm"], r["gpu_rpm"]) for r in samples)
    max_pwm = max(r["pwm"] for r in samples)
    if max_rpm > 0:
        lines.append(_(f"Fan   Maks {max_rpm} RPM"))
    if max_pwm > 0:
        lines.append(_(f"PWM   Maks {max_pwm}/200  (%{max_pwm * 100 // 200})"))

    seconds = max((r["elapsed"] for r in rows), default=0)
    lines.append(_(f"Süre  {format_elapsed(seconds)}   Örnek {len(samples)}"))

    events = [r for r in rows if r["event"]]
    if events:
        shown = ", ".join(f"{e['time'][:5]} {e['event']}" for e in events[:4])
        lines.append(_(f"Olaylar  {shown}"))
    return "\n".join(lines)


class _ReportChart(Gtk.DrawingArea):
    LEFT, RIGHT, TOP, BOTTOM = 44, 16, 26, 28

    def __init__(self):
        super().__init__()
        self._rows = []
        self.set_size_request(580, 260)
        self.connect("draw", self._draw)

    def set_rows(self, rows):
        self._rows = rows
        self.queue_draw()

    def _draw(self, _w, cr):
        alloc_w = self.get_allocated_width()
        alloc_h = self.get_allocated_height()
        x0, y0 = self.LEFT, self.TOP
        w = max(1, alloc_w - self.LEFT - self.RIGHT)
        h = max(1, alloc_h - self.TOP - self.BOTTOM)

        cr.set_source_rgb(*widgets.rgb(widgets.theme["chart"]))
        cr.rectangle(0, 0, alloc_w, alloc_h)
        cr.fill()

        cr.select_font_face("sans-serif", 0, 0)
        cr.set_font_size(11)
        cr.set_source_rgb(*widgets.rgb(widgets.theme["fore"]))
        title = "CPU / GPU"
        ext = cr.text_extents(title)
        cr.move_to(x0 + (w - ext.width) / 2, 17)
        cr.show_text(title)

        samples = [r for r in self._rows if r["cpu"] is not None or r["gpu"] is not None]
        max_min = max(1, math.ceil(max((r["elapsed"] for r in samples), default=0) / 60.0))

        cr.set_font_size(10)
        grid = widgets.rgb(widgets.theme["grid"])
        fore = widgets.rgb(widgets.theme["fore"])

        # Y ızgarası (sıcaklık)
        for temp in range(20, 101, 20):
            y = y0 + (1.0 - (temp - TEMP_MIN) / (TEMP_MAX - TEMP_MIN)) * h
            cr.set_source_rgb(*grid)
            cr.set_line_width(1)
            cr.move_to(x0, y)
            cr.line_to(x0 + w, y)
            cr.stroke()
            cr.set_source_rgb(*fore)
            txt = f"{temp}°C"
            ext = cr.text_extents(txt)
            cr.move_to(x0 - ext.width - 6, y + ext.height / 2)
            cr.show_text(txt)

        # X ızgarası (dakika)
        steps = min(max_min, 10)
        for i in range(steps + 1):
            minute = max_min * i / steps
            x = x0 + (minute / max_min) * w
            cr.set_source_rgb(*grid)
            cr.set_line_width(1)
            cr.move_to(x, y0)
            cr.line_to(x, y0 + h)
            cr.stroke()
            cr.set_source_rgb(*fore)
            txt = f"{minute:g} dk" if i == steps else f"{minute:g}"
            ext = cr.text_extents(txt)
            cr.move_to(x - ext.width / 2, y0 + h + 16)
            cr.show_text(txt)

        # Çerçeve
        cr.set_source_rgb(*grid)
        cr.rectangle(x0, y0, w, h)
        cr.stroke()

        def draw_series(key, color):
            pts = [(r["elapsed"] / 60.0, r[key]) for r in samples if r[key] is not None]
            if not pts:
                return
            cr.set_source_rgb(*widgets.rgb(color))
            cr.set_line_width(2)
            for idx, (minute, temp) in enumerate(pts):
                px = x0 + (minute / max_min) * w
                clamped = min(TEMP_MAX, max(TEMP_MIN, temp))
                py = y0 + (1.0 - (clamped - TEMP_MIN) / (TEMP_MAX - TEMP_MIN)) * h
                if idx == 0:
                    cr.move_to(px, py)
                else:
                    cr.line_to(px, py)
            if len(pts) == 1:
                px = x0 + (pts[0][0] / max_min) * w
                clamped = min(TEMP_MAX, max(TEMP_MIN, pts[0][1]))
                py = y0 + (1.0 - (clamped - TEMP_MIN) / (TEMP_MAX - TEMP_MIN)) * h
                cr.arc(px, py, 2.5, 0, math.tau)
                cr.fill()
            else:
                cr.stroke()

        draw_series("cpu", widgets.STANDARD)
        draw_series("gpu", widgets.TURBO)

        # Kısa gösterge
        lx = x0 + w - 92
        for offset, name, color in ((0, "CPU", widgets.STANDARD), (48, "GPU", widgets.TURBO)):
            cr.set_source_rgb(*widgets.rgb(color))
            cr.rectangle(lx + offset, 9, 10, 8)
            cr.fill()
            cr.set_source_rgb(*fore)
            cr.move_to(lx + offset + 14, 17)
            cr.show_text(name)
        return False


class ReportWindow(Gtk.Window):
    def __init__(self, app, log):
        super().__init__(title=_("Termal Rapor"))
        self._app = app
        self._log = log
        self._loading = False
        self._timer = None
        self._files = {}

        self.set_transient_for(app.window)
        self.set_resizable(False)
        self.get_style_context().add_class("gh-window")
        self.connect("delete-event", self._on_delete)
        self.connect("destroy", self._on_destroy)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        body.set_border_width(14)
        self.add(body)

        top = Gtk.Box(spacing=8)
        top.pack_start(widgets.label(_("Oturumlar")), False, False, 0)
        self._combo = widgets.combo([], self._on_session_changed)
        self._combo.set_hexpand(True)
        top.pack_start(self._combo, True, True, 0)
        folder_btn = widgets.RButton(_("Klasörü Aç"), secondary=True, height=30)
        folder_btn.connect("clicked", lambda *_: self._open_folder())
        top.pack_end(folder_btn, False, False, 0)
        body.pack_start(top, False, False, 0)

        self._chart = _ReportChart()
        body.pack_start(self._chart, False, False, 0)

        self._summary = widgets.label("—", xalign=0.0, wrap=True)
        self._summary.set_selectable(True)
        body.pack_start(self._summary, False, False, 0)

        self.reload()

    def _on_delete(self, *_):
        self.hide()
        return True

    def _on_destroy(self, *_):
        if self._timer is not None:
            GLib.source_remove(self._timer)
            self._timer = None

    def _ensure_timer(self):
        if self._log.recording and self._timer is None:
            self._timer = GLib.timeout_add(2000, self._on_tick)

    def _on_tick(self):
        if not self.get_visible() or not self._log.recording:
            self._timer = None
            return False
        selected = self._selected_path()
        if selected == self._log.current_file:
            self._refresh_view()
        return True

    def _selected_path(self):
        key = self._combo.get_active_id()
        return self._files.get(key)

    def _on_session_changed(self, _key):
        if not self._loading:
            self._refresh_view()

    def _open_folder(self):
        try:
            os.makedirs(self._log.folder, exist_ok=True)
            uri = GLib.filename_to_uri(self._log.folder, None)
            Gtk.show_uri_on_window(self, uri, Gdk.CURRENT_TIME)
        except (OSError, GLib.Error) as e:
            self._app.show_error(str(e))

    def reload(self):
        self._loading = True
        try:
            target = (self._log.current_file if self._log.recording and self._log.current_file
                      else self._selected_path())
            self._combo.remove_all()
            self._files.clear()
            paths = self._log.sessions()
            for idx, path in enumerate(paths):
                try:
                    stat = os.stat(path)
                except OSError:
                    continue
                key = str(idx)
                self._files[key] = path
                stamp = datetime.fromtimestamp(stat.st_mtime).strftime("%d.%m %H:%M")
                self._combo.append(key, f"{stamp} · {stat.st_size / 1024:.1f} KB")
            if not self._files:
                self._combo.append("none", "-")
                self._combo.set_active_id("none")
            else:
                match = next((k for k, p in self._files.items() if p == target), "0")
                self._combo.set_active_id(match)
        finally:
            self._loading = False
        self._refresh_view()
        self._ensure_timer()

    def _refresh_view(self):
        path = self._selected_path()
        rows = self._log.load(path) if path else []
        self._chart.set_rows(rows)
        self._summary.set_text(build_summary(rows))
