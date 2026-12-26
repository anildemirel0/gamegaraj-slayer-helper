"""Ekran üstü tek satırlık donanım bilgi yer paylaşımı (tıklama geçirir)."""

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gtk  # noqa: E402

from . import desktop, widgets  # noqa: E402


def _read_cpu_stat():
    try:
        with open("/proc/stat", encoding="utf-8") as f:
            line = f.readline()
    except OSError:
        return None
    parts = line.split()
    if len(parts) < 5 or parts[0] != "cpu":
        return None
    try:
        vals = [int(p) for p in parts[1:]]
    except ValueError:
        return None
    idle = vals[3] + (vals[4] if len(vals) > 4 else 0)
    return sum(vals[:8]), idle


class Overlay(Gtk.Window):
    def __init__(self, app):
        super().__init__(type=Gtk.WindowType.POPUP)
        self.app = app
        self._last_markup = None
        self._last_cpu = None
        self._last_pos = None

        self.set_decorated(False)
        self.set_app_paintable(True)
        self.set_keep_above(True)
        self.set_accept_focus(False)
        self.set_focus_on_map(False)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_resizable(False)
        self.set_type_hint(Gdk.WindowTypeHint.NOTIFICATION)

        screen = self.get_screen()
        visual = screen.get_rgba_visual()
        if visual is not None and screen.is_composited():
            self.set_visual(visual)

        self._label = Gtk.Label()
        self._label.set_use_markup(True)
        self._label.set_single_line_mode(True)
        self._label.set_margin_start(12)
        self._label.set_margin_end(12)
        self._label.set_margin_top(6)
        self._label.set_margin_bottom(6)
        self._label.show()
        self.add(self._label)

        self.connect("draw", self._on_draw)
        self.connect("realize", self._on_realize)
        self.connect("map", self._on_map)
        self.connect("size-allocate", self._on_size_allocate)

    def _on_realize(self, *_args):
        self._make_click_through()
        self._place()

    def _on_map(self, *_args):
        self._last_pos = None
        self._place()

    def _on_size_allocate(self, *_args):
        self._make_click_through()
        self._place()

    def _make_click_through(self, *_args):
        gdk_win = self.get_window()
        if gdk_win is not None:
            gdk_win.input_shape_combine_region(cairo.Region(), 0, 0)

    def _place(self):
        display = self.get_display()
        monitor = None
        if self.app.window is not None and self.app.window.get_window() is not None:
            monitor = display.get_monitor_at_window(self.app.window.get_window())
        if monitor is None:
            monitor = display.get_primary_monitor()
        if monitor is None and display.get_n_monitors() > 0:
            monitor = display.get_monitor(0)

        corner = self.app.prefs.get("overlay_corner", "top-left")
        if corner not in desktop.OVERLAY_CORNERS:
            corner = "top-left"

        if monitor is not None:
            area = monitor.get_workarea()
            w, h = self.get_allocated_width(), self.get_allocated_height()
            x = area.x + area.width - w - 10 if corner.endswith("right") else area.x + 10
            y = area.y + area.height - h - 10 if corner.startswith("bottom") else area.y + 10
            pos = (max(area.x, x), max(area.y, y))
        else:
            pos = (10, 10)

        if pos != self._last_pos:
            self._last_pos = pos
            self.move(*pos)

    def _on_draw(self, _widget, cr):
        w, h = self.get_allocated_width(), self.get_allocated_height()
        cr.save()
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0, 0, 0, 0)
        cr.paint()
        cr.restore()

        if not self._last_markup:
            return True

        widgets.rounded(cr, 0, 0, w, h, min(8, h / 2))
        cr.set_source_rgba(0, 0, 0, 0.72)
        cr.fill()
        return False

    def update(self, status):
        parts = []
        if status is None:
            self._last_cpu = None
        else:
            sensors = status.get("sensors") or {}
            battery = status.get("battery") or {}

            cpu_pct = None
            sample = _read_cpu_stat()
            if sample is not None:
                if self._last_cpu is not None:
                    dt = sample[0] - self._last_cpu[0]
                    di = sample[1] - self._last_cpu[1]
                    if dt > 0:
                        cpu_pct = max(0, min(100, int(round((dt - di) * 100.0 / dt))))
                self._last_cpu = sample
            else:
                self._last_cpu = None

            cpu_bits = []
            if cpu_pct is not None:
                cpu_bits.append(f"{cpu_pct}%")
            if sensors.get("cpu_temp") is not None:
                cpu_bits.append(f"{sensors['cpu_temp']}°C")
            if sensors.get("cpu_watts") is not None:
                cpu_bits.append(f"{sensors['cpu_watts']:.0f}W")
            if cpu_bits:
                parts.append(
                    f'<span foreground="{widgets.STANDARD}" weight="bold">'
                    f'CPU {" ".join(cpu_bits)}</span>'
                )

            if sensors.get("gpu_temp") is not None:
                parts.append(
                    f'<span foreground="{widgets.TURBO}" weight="bold">'
                    f'GPU {sensors["gpu_temp"]}°C</span>'
                )

            fan1, fan2 = sensors.get("fan1"), sensors.get("fan2")
            if fan1 is not None and fan2 is not None:
                fan_text = f"FAN {fan1} / {fan2} RPM"
            elif fan1 is not None:
                fan_text = f"FAN {fan1} RPM"
            elif fan2 is not None:
                fan_text = f"FAN {fan2} RPM"
            else:
                fan_text = None
            if fan_text:
                parts.append(f'<span foreground="#FFFFFF" weight="bold">{fan_text}</span>')

            on_battery = (status.get("ac") is False) or (battery.get("status") == "Discharging")
            if on_battery and battery.get("watts") is not None:
                parts.append(
                    f'<span foreground="{widgets.ECO}" weight="bold">'
                    f'{battery["watts"]:.0f}W</span>'
                )

        markup = "   ".join(parts)
        if markup != self._last_markup:
            self._last_markup = markup
            self._label.set_markup(markup)
            self.queue_draw()
