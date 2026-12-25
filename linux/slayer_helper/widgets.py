"""G-Helper görünümü: renkler, düğme, kaydırıcı ve ortak yardımcılar (GTK 3)."""

import math
import os

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gdk, GdkPixbuf, GLib, GObject, Gtk, Pango, PangoCairo  # noqa: E402

ICONS = os.path.join(os.path.dirname(__file__), "icons")

ECO = "#06B48A"
STANDARD = "#3AAEEF"
TURBO = "#FF2020"
CUSTOM = "#FF8000"
GRAY = "#A8A8A8"
MODE_COLORS = {"silent": ECO, "balanced": STANDARD, "turbo": TURBO}

DARK = {
    "main": "#2E2E2E", "second": "#242424", "form": "#1C1C1C", "fore": "#F0F0F0",
    "border": "#373737", "border2": "#2A2A2A", "chart": "#232323", "grid": "#464646",
}
LIGHT = {
    "main": "#FFFFFF", "second": "#E3E3E3", "form": "#F0F0F0", "fore": "#000000",
    "border": "#DCDCDC", "border2": "#D7D7D7", "chart": "#FFFFFF", "grid": "#D3D3D3",
}
theme = dict(DARK)

CSS = """
.gh-window, .gh-window viewport {{ background: {form}; color: {fore}; }}
.gh-window label {{ color: {fore}; }}
.gh-window label.gh-title {{ font-weight: bold; }}
.gh-window label.gh-muted {{ color: #8C8C8C; }}
.gh-window label.gh-link {{ color: #8C8C8C; text-decoration-line: underline; }}
.gh-window label.gh-error {{ color: {turbo}; }}
.gh-window .gh-strip {{ background: {second}; }}
.gh-window combobox button, .gh-window entry, .gh-window spinbutton {{
  background: {main}; color: {fore}; border: 1px solid {border};
  border-radius: 3px; box-shadow: none; min-height: 24px; padding: 0 6px; }}
.gh-window spinbutton entry, .gh-window spinbutton button {{
  background: transparent; border: none; box-shadow: none; min-width: 20px; padding: 0 4px; }}
.gh-window check {{ border-radius: 3px; min-width: 15px; min-height: 15px;
  background: {main}; background-image: none; border: 1px solid #8C8C8C; box-shadow: none; }}
.gh-window checkbutton label {{ padding-left: 6px; }}
.gh-window check:checked {{ background: {standard}; border-color: {standard}; color: #FFFFFF;
  background-image: none; -gtk-icon-source: -gtk-icontheme("object-select-symbolic"); }}
"""


_theme_provider = None


def init_theme():
    """Sistem temasını (açık/koyu) izleyerek renkleri ve CSS'i yükler. Bir kez çağrılır."""
    global _theme_provider
    settings = Gtk.Settings.get_default()
    if _theme_provider is None:
        _theme_provider = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), _theme_provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        settings.connect("notify::gtk-theme-name", _apply_theme)
        settings.connect("notify::gtk-application-prefer-dark-theme", _apply_theme)
    _apply_theme(settings)


def _apply_theme(settings, _param=None):
    name = (settings.get_property("gtk-theme-name") or "").lower()
    dark = "dark" in name or settings.get_property("gtk-application-prefer-dark-theme")
    theme.update(DARK if dark else LIGHT)
    _theme_provider.load_from_data(CSS.format(turbo=TURBO, standard=STANDARD, **theme).encode())
    for win in Gtk.Window.list_toplevels():
        win.queue_draw()


def rgb(color):
    c = Gdk.RGBA()
    c.parse(color)
    return c.red, c.green, c.blue


def _pixbuf(name, size):
    """Beyaz simgeyi temanın yazı rengine boyar."""
    pix = GdkPixbuf.Pixbuf.new_from_file(os.path.join(ICONS, name + ".png"))
    return pix.scale_simple(size, size, GdkPixbuf.InterpType.HYPER)


def draw_icon(cr, widget, name, x, y, size, color, alpha=1.0):
    scale = widget.get_scale_factor()
    surface = Gdk.cairo_surface_create_from_pixbuf(
        _pixbuf(name, size * scale), scale, widget.get_window())
    cr.set_source_rgba(*rgb(color), alpha)
    cr.mask_surface(surface, x, y)


class Icon(Gtk.DrawingArea):
    def __init__(self, name, size=16):
        super().__init__(valign=Gtk.Align.CENTER)
        self._name, self._size = name, size
        self.set_size_request(size, size)
        self.connect("draw", self._draw)

    def _draw(self, _w, cr):
        y = (self.get_allocated_height() - self._size) / 2
        draw_icon(cr, self, self._name, 0, y, self._size, theme["fore"])


def rounded(cr, x, y, w, h, r):
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 1.5 * math.pi)
    cr.close_path()


class RButton(Gtk.Button):
    """Orijinaldeki RButton: simge üstte, metin altta, etkinken renkli kalın kenarlık.

    accent: etkin kenarlık rengi. secondary: ikincil (koyu) zemin.
    fill: verilirse zemin tamamen bu renk olur. swatch: sağda renk karesi (hex)."""

    def __init__(self, label="", icon=None, accent=GRAY, secondary=False, height=36, icon_size=24):
        super().__init__()
        self._label, self._icon, self._icon_size = label, icon, icon_size
        self._accent, self._secondary = accent, secondary
        self._active, self._fill, self._swatch = False, None, None
        self.set_size_request(-1, height)
        self.set_relief(Gtk.ReliefStyle.NONE)
        self.get_accessible().set_name(label)
        self.connect("state-flags-changed", lambda *_: self.queue_draw())

    def _update(self, attr, value):
        if getattr(self, attr) != value:
            setattr(self, attr, value)
            self.queue_draw()

    def set_text(self, label):
        if label != self._label:
            self._label = label
            self.get_accessible().set_name(label)
            self.queue_resize()

    def set_active(self, active):
        self._update("_active", bool(active))

    def get_active(self):
        return self._active

    def set_accent(self, color):
        self._update("_accent", color)

    def set_fill(self, color):
        self._update("_fill", color)

    def set_swatch(self, color):
        self._update("_swatch", color)

    def _layout(self):
        layout = self.create_pango_layout(self._label)
        layout.set_alignment(Pango.Alignment.CENTER)
        return layout

    def do_get_preferred_width(self):
        width = self._layout().get_pixel_size()[0] + 16
        if self._icon and self.get_size_request()[1] < 50:
            width += 20
        return width, width

    def do_draw(self, cr):
        w, h = self.get_allocated_width(), self.get_allocated_height()
        flags = self.get_state_flags()
        enabled = not flags & Gtk.StateFlags.INSENSITIVE
        base = rgb(self._fill or theme["second" if self._secondary else "main"])
        if enabled and flags & Gtk.StateFlags.PRELIGHT:
            shade = -0.04 if theme["fore"] == LIGHT["fore"] else 0.04
            base = tuple(min(1, max(0, c + shade)) for c in base)
        alpha = 1 if enabled else 0.4

        rounded(cr, 1.5, 1.5, w - 3, h - 3, 4)
        cr.set_source_rgb(*base)
        cr.fill_preserve()
        if self._active:
            r, g, b = rgb(self._accent)
            grad = cairo.LinearGradient(0, 0, 0, h)
            grad.add_color_stop_rgba(0, r, g, b, 0.16)
            grad.add_color_stop_rgba(0.6, r, g, b, 0)
            cr.set_source(grad)
            cr.fill_preserve()
            cr.set_source_rgba(r, g, b, alpha)
            cr.set_line_width(2.5)
        else:
            cr.set_source_rgb(*rgb(theme["border2" if self._secondary else "border"]))
            cr.set_line_width(1)
        cr.stroke()

        fore = "#FFFFFF" if self._fill else theme["fore"]
        layout = self._layout()
        tw, th = layout.get_pixel_size()
        if tw > w - 10:
            layout.set_width((w - 10) * Pango.SCALE)
            layout.set_ellipsize(Pango.EllipsizeMode.END)
            tw = w - 10
        if self._icon and h >= 50:
            top = (h - self._icon_size - th - 2) / 2
            draw_icon(cr, self, self._icon, (w - self._icon_size) / 2, top,
                      self._icon_size, fore, alpha)
            tx, ty = (w - tw) / 2, top + self._icon_size + 2
            layout_x = 5 if tw == w - 10 else tx
        elif self._icon:
            left = (w - tw - 20) / 2
            draw_icon(cr, self, self._icon, left, (h - 16) / 2, 16, fore, alpha)
            layout_x, ty = left + 20, (h - th) / 2
        else:
            layout_x, ty = (w - tw) / 2, (h - th) / 2
        cr.set_source_rgba(*rgb(fore), alpha)
        cr.move_to(layout_x, ty)
        PangoCairo.show_layout(cr, layout)

        if self._swatch:
            sx, sy = w - 20, (h - 10) / 2
            cr.set_source_rgba(*rgb(self._swatch), alpha)
            cr.rectangle(sx, sy, 10, 10)
            cr.fill()
            cr.set_source_rgba(*rgb(theme["border"]), alpha)
            cr.set_line_width(1)
            cr.rectangle(sx - 0.5, sy - 0.5, 11, 11)
            cr.stroke()
        if self.has_visible_focus():
            rounded(cr, 4, 4, w - 8, h - 8, 3)
            cr.set_source_rgba(*rgb(theme["fore"]), 0.5)
            cr.set_line_width(1)
            cr.set_dash([2, 2])
            cr.stroke()
        return True


class Slider(Gtk.DrawingArea):
    """Mavi çubuklu kaydırıcı.

    "changed" sinyali kullanıcı sürüklerken, "committed" bırakınca (veya klavye/teker
    ile her adımda) gelir. set_value() sinyal göndermez; sürüklenirken yok sayılır."""

    __gsignals__ = {
        "changed": (GObject.SignalFlags.RUN_FIRST, None, (int,)),
        "committed": (GObject.SignalFlags.RUN_FIRST, None, (int,)),
        "drag-started": (GObject.SignalFlags.RUN_FIRST, None, ()),
    }

    def __init__(self, minimum, maximum, step=1, color=STANDARD):
        super().__init__(can_focus=True)
        self._min, self._max, self._step = minimum, maximum, step
        self._value, self._color, self._drag = minimum, color, False
        self.set_size_request(100, 26)
        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK
                        | Gdk.EventMask.BUTTON1_MOTION_MASK | Gdk.EventMask.KEY_PRESS_MASK)
        self.connect("draw", self._draw)
        self.connect("button-press-event", self._press)
        self.connect("motion-notify-event", self._motion)
        self.connect("button-release-event", self._release)
        self.connect("key-press-event", self._key)
        self.connect("unmap", self._cancel_drag)
        self.connect("state-flags-changed", self._on_state_changed)

    def _cancel_drag(self, *_):
        self._drag = False

    def _on_state_changed(self, *_):
        if not self.is_sensitive():
            self._drag = False
        self.queue_draw()

    @property
    def dragging(self):
        return self._drag

    def get_value(self):
        return self._value

    def set_value(self, value):
        if not self._drag:
            self._value = min(self._max, max(self._min, value))
            self.queue_draw()

    def _user_set(self, value):
        value = self._min + round((value - self._min) / self._step) * self._step
        value = min(self._max, max(self._min, value))
        if value == self._value:
            return False
        self._value = value
        self.queue_draw()
        self.emit("changed", value)
        return True

    def _from_x(self, x):
        width = self.get_allocated_width() - 20
        return self._min + (x - 10) / max(1, width) * (self._max - self._min)

    def _press(self, _w, event):
        if event.button == 1 and self.is_sensitive():
            self.grab_focus()
            self._drag = True
            self.emit("drag-started")
            self._user_set(self._from_x(event.x))
        return True

    def _motion(self, _w, event):
        if self._drag:
            self._user_set(self._from_x(event.x))
        return True

    def _release(self, _w, event):
        if event.button == 1 and self._drag:
            self._drag = False
            self.emit("committed", self._value)
        return True

    def _key(self, _w, event):
        delta = {Gdk.KEY_Left: -1, Gdk.KEY_Down: -1, Gdk.KEY_Right: 1, Gdk.KEY_Up: 1}.get(
            event.keyval)
        if delta is None:
            return False
        if self._user_set(self._value + delta * self._step):
            self.emit("committed", self._value)
        return True

    def _draw(self, _w, cr):
        w, mid = self.get_allocated_width(), self.get_allocated_height() / 2
        alpha = 1 if self.is_sensitive() else 0.4
        x = 10 + (w - 20) * (self._value - self._min) / max(1, self._max - self._min)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.set_line_width(4)
        cr.set_source_rgba(*rgb(GRAY), alpha * 0.6)
        cr.move_to(10, mid)
        cr.line_to(w - 10, mid)
        cr.stroke()
        cr.set_source_rgba(*rgb(self._color), alpha)
        cr.move_to(10, mid)
        cr.line_to(x, mid)
        cr.stroke()
        for radius, color in ((9, "#FFFFFF"), (6 if self._drag else 5, self._color)):
            cr.arc(x, mid, radius, 0, 2 * math.pi)
            cr.set_source_rgb(*rgb(color))
            cr.fill()
        if self.has_visible_focus():
            cr.arc(x, mid, 9.5, 0, 2 * math.pi)
            cr.set_source_rgb(*rgb(theme["fore"]))
            cr.set_line_width(1)
            cr.stroke()


def label(text="", *classes, xalign=0.0, wrap=False):
    """classes: gh-title, gh-muted, gh-link, gh-error."""
    item = Gtk.Label(label=text, xalign=xalign)
    item.set_line_wrap(wrap)
    for name in classes:
        item.get_style_context().add_class(name)
    return item


def header(icon, title, right=None):
    """Simge + kalın başlık + (varsa) sağa yaslı bileşen. (kutu, başlık etiketi) döner."""
    box = Gtk.Box(spacing=6)
    title_label = label(title, "gh-title")
    box.pack_start(Icon(icon), False, False, 0)
    box.pack_start(title_label, False, False, 0)
    if right is not None:
        box.pack_end(right, False, False, 0)
    return box, title_label


def strip(icon, title, *right):
    """Ek Ayarlar penceresindeki koyu bölüm başlığı."""
    box = Gtk.Box(spacing=6)
    box.set_border_width(8)
    box.pack_start(Icon(icon), False, False, 0)
    box.pack_start(label(title, "gh-title"), False, False, 0)
    for item in reversed(right):
        box.pack_end(item, False, False, 0)
    outer = Gtk.EventBox()
    outer.get_style_context().add_class("gh-strip")
    outer.add(box)
    return outer


def icon_button(icon, tooltip, callback):
    button = Gtk.Button(relief=Gtk.ReliefStyle.NONE, tooltip_text=tooltip)
    button.add(Icon(icon))
    button.connect("clicked", lambda *_: callback())
    return button


def combo(items, callback=None):
    """items: [(id, metin)]. Tekerlek değeri yanlışlıkla değiştirmesin."""
    box = Gtk.ComboBoxText()
    for key, text in items:
        box.append(key, text)
    box.connect("scroll-event", lambda w, _e: w.stop_emission_by_name("scroll-event") or True)
    if callback:
        box.connect("changed", lambda w: callback(w.get_active_id()))
    return box


def on_resize(window, place):
    """Pencere her boyut değiştirdiğinde (orijinaldeki gibi) yeniden yerleştirir."""
    last = [None]

    def allocated(_w, _alloc):
        size = tuple(window.get_size())
        if size != last[0]:
            last[0] = size
            GLib.idle_add(lambda: place() and False if window.get_visible() else False)

    window.connect("size-allocate", allocated)


def place_left_of(window, main):
    """Yan pencereyi ana pencerenin soluna, alt kenarları hizalı yerleştirir."""
    x, y = main.get_position()
    mw, mh = main.get_size()
    w, h = window.get_size()
    area = main.get_display().get_monitor_at_window(main.get_window()).get_workarea()
    left = x - w - 10
    if left < area.x:
        left = min(x + mw + 10, area.x + area.width - w)
    window.move(max(area.x, left), max(area.y, y + mh - h))
