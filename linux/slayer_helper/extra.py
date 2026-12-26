"""Ek Ayarlar penceresi: tuş ataması, klavye aydınlatması ve diğer seçenekler."""

import subprocess
import threading

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

from . import desktop, widgets  # noqa: E402
from .i18n import _  # noqa: E402

WIDTH = 490
OVERLAY_CORNER_ITEMS = [
    ("top-left", _("Sol üst")),
    ("top-right", _("Sağ üst")),
    ("bottom-left", _("Sol alt")),
    ("bottom-right", _("Sağ alt")),
]


def _wrap_check(text, callback, tooltip=None):
    btn = Gtk.CheckButton(label=text)
    child = btn.get_child()
    if isinstance(child, Gtk.Label):
        child.set_line_wrap(True)
        child.set_xalign(0.0)
        child.set_max_width_chars(50)
    if tooltip:
        btn.set_tooltip_text(tooltip)
    btn.connect("toggled", callback)
    return btn


def _content_box(spacing=8):
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing)
    box.set_border_width(12)
    return box


class TimeoutSpin(Gtk.SpinButton):
    """Saniye alanı; 0 "Kapalı" olarak görünür."""

    def __init__(self, tooltip, callback):
        super().__init__(adjustment=Gtk.Adjustment(
            value=0, lower=0, upper=3600, step_increment=10, page_increment=60))
        self.set_width_chars(6)
        self.set_max_width_chars(6)
        self.set_tooltip_text(tooltip)
        self.connect("output", self._show_text)
        self.connect("value-changed", callback)
        self._show_text()

    def _show_text(self, *_args):
        value = self.get_value_as_int()
        text = str(value) if value else _("Kapalı")
        if self.get_text() != text:
            self.set_text(text)
        return True


class ExtraWindow(Gtk.Window):
    def __init__(self, app):
        super().__init__(title=_("Ek Ayarlar"), transient_for=app.window)
        self.app = app
        self._updating = False
        self._mode_items = []
        self._log_window = None

        self.set_resizable(False)
        self.set_default_size(WIDTH, -1)
        self.set_size_request(WIDTH, -1)
        self.set_keep_above(bool(app.prefs.get("topmost")))
        self.get_style_context().add_class("gh-window")
        self.connect("delete-event", self._on_delete)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.add(root)
        self._build_bindings(root)
        self._build_backlight(root)
        self._build_other(root)

    def _on_delete(self, _window, _event):
        self._save_fnf5_command()
        self.hide()
        return True

    def _build_bindings(self, root):
        reset_btn = widgets.RButton(_("Sıfırla"), secondary=True, height=24)
        reset_btn.connect("clicked", self._on_reset_bindings)
        root.pack_start(widgets.strip("keyboard", _("Tuş Atamaları"), reset_btn), False, False, 0)

        box = _content_box()
        row = Gtk.Box(spacing=8)
        row.pack_start(widgets.label("Fn+F5 / Win+F5:"), False, False, 0)

        self._fnf5_combo = widgets.combo(list(desktop.ACTIONS.items()), self._on_fnf5_changed)
        row.pack_start(self._fnf5_combo, True, True, 0)

        self._fnf5_entry = Gtk.Entry(placeholder_text=_("Komut"))
        self._fnf5_entry.set_no_show_all(True)
        self._fnf5_entry.connect("activate", lambda *_: self._save_fnf5_command())
        self._fnf5_entry.connect("focus-out-event", self._on_fnf5_focus_out)
        row.pack_start(self._fnf5_entry, True, True, 0)

        box.pack_start(row, False, False, 0)
        root.pack_start(box, False, False, 0)

    def _build_backlight(self, root):
        root.pack_start(widgets.strip("backlight", _("Laptop Aydınlatması")), False, False, 0)

        box = _content_box()
        bright_row = Gtk.Box(spacing=10)
        bright_row.pack_start(widgets.label(_("Parlaklık")), False, False, 0)
        self._bright_slider = widgets.Slider(0, 4, 1)
        self._bright_slider.connect("committed", self._on_brightness_committed)
        bright_row.pack_start(self._bright_slider, True, True, 0)
        box.pack_start(bright_row, False, False, 0)

        timeout_row = Gtk.Box(spacing=8)
        caption = widgets.label(_("Arka ışığı kapanma süresi (Şarj / Pil, sn)"), wrap=True)
        caption.set_max_width_chars(28)
        timeout_row.pack_start(
            caption, True, True, 0)
        self._timeout_ac = TimeoutSpin(
            _("Fişe takılıyken Arka Işık Zaman Aşımı"),
            lambda s: self._on_timeout_changed("kbd_timeout_ac", s),
        )
        self._timeout_bat = TimeoutSpin(
            _("Pildeyken Arka Işık Zaman Aşımı"),
            lambda s: self._on_timeout_changed("kbd_timeout_battery", s),
        )
        timeout_row.pack_start(self._timeout_ac, False, False, 0)
        timeout_row.pack_start(self._timeout_bat, False, False, 0)
        box.pack_start(timeout_row, False, False, 0)

        root.pack_start(box, False, False, 0)

    def _build_other(self, root):
        log_btn = widgets.icon_button("log", _("Günlüğü aç"), self._open_log)
        root.pack_start(widgets.strip("settings", _("Diğer"), log_btn), False, False, 0)

        box = _content_box(spacing=6)
        self._aspm_check = _wrap_check(
            _("PCIe Bağlantı Durumu Yönetimini devre dışı bırak (şarjda)"),
            lambda b: self._on_option_toggled("aspm_off", b),
        )
        self._net_sleep_check = _wrap_check(
            _("Uyku sırasında ağın bilgisayarı uyandırmasını devre dışı bırak"),
            lambda b: self._on_option_toggled("net_sleep_off", b),
        )
        self._nv_services_check = _wrap_check(
            _("dGPU durumuna göre NVIDIA hizmetlerini durdur/başlat"),
            lambda b: self._on_option_toggled("nv_services", b),
        )
        self._topmost_check = _wrap_check(
            _("Uygulama penceresini her zaman en üstte tut"),
            self._on_topmost_toggled,
        )
        self._clamshell_check = _wrap_check(
            _("Otomatik Clamshell Modunu Aç"),
            self._on_clamshell_toggled,
            tooltip=_("Harici monitör bağlıyken kapak kapanınca uyumaz"),
        )
        self._clamshell_check.set_no_show_all(True)

        self._auto_mode_check = _wrap_check(
            _("Güç kaynağına göre performans modu"),
            self._on_auto_mode_changed,
        )

        # show_all sonrası gizli kalabilmesi için çocukları önce gösterip no_show_all atanır.
        self._auto_mode_box = Gtk.Grid(column_spacing=8, row_spacing=6)
        self._auto_mode_box.set_margin_start(22)
        self._auto_ac_combo = widgets.combo([], lambda *_: self._on_auto_mode_changed())
        self._auto_ac_combo.set_hexpand(True)
        self._auto_bat_combo = widgets.combo([], lambda *_: self._on_auto_mode_changed())
        self._auto_bat_combo.set_hexpand(True)
        self._auto_mode_box.attach(widgets.label(_("Şarj:")), 0, 0, 1, 1)
        self._auto_mode_box.attach(self._auto_ac_combo, 1, 0, 1, 1)
        self._auto_mode_box.attach(widgets.label(_("Pil:")), 0, 1, 1, 1)
        self._auto_mode_box.attach(self._auto_bat_combo, 1, 1, 1, 1)
        self._auto_mode_box.show_all()
        self._auto_mode_box.set_no_show_all(True)
        self._auto_mode_box.set_visible(False)

        corner_row = Gtk.Box(spacing=8)
        corner_row.pack_start(widgets.label(_("Yer Paylaşımı Konumu")), False, False, 0)
        self._overlay_corner_combo = widgets.combo(
            OVERLAY_CORNER_ITEMS, self._on_overlay_corner_changed
        )
        corner_row.pack_start(self._overlay_corner_combo, True, True, 0)

        for widget in (
            self._aspm_check,
            self._net_sleep_check,
            self._nv_services_check,
            self._topmost_check,
            self._clamshell_check,
            self._auto_mode_check,
            self._auto_mode_box,
            corner_row,
        ):
            box.pack_start(widget, False, False, 0)
        root.pack_start(box, False, False, 0)

    # --- durum güncelleme ---

    def _sync_mode_combos(self, modes):
        items = [(mode_id, item["name"]) for mode_id, item in modes.items()]
        if items == self._mode_items:
            return
        self._mode_items = items
        for box in (self._auto_ac_combo, self._auto_bat_combo):
            box.remove_all()
            for mode_id, name in items:
                box.append(mode_id, name)

    def update(self, status):
        self._updating = True
        try:
            prefs = self.app.prefs
            fnf5 = prefs.get("fnf5", "touchpad")
            if fnf5 not in desktop.ACTIONS:
                fnf5 = "touchpad"
            self._fnf5_combo.set_active_id(fnf5)
            cmd = prefs.get("fnf5_command", "")
            if not self._fnf5_entry.has_focus() and self._fnf5_entry.get_text() != cmd:
                self._fnf5_entry.set_text(cmd)
            self._fnf5_entry.set_visible(fnf5 == "custom")

            if not self._timeout_ac.has_focus():
                self._timeout_ac.set_value(prefs.get("kbd_timeout_ac", 0))
            if not self._timeout_bat.has_focus():
                self._timeout_bat.set_value(prefs.get("kbd_timeout_battery", 60))

            topmost = bool(prefs.get("topmost", False))
            self._topmost_check.set_active(topmost)
            self.set_keep_above(topmost)

            corner = prefs.get("overlay_corner", "top-left")
            if corner not in desktop.OVERLAY_CORNERS:
                corner = "top-left"
            self._overlay_corner_combo.set_active_id(corner)

            clamshell_state = desktop.clamshell()
            self._clamshell_check.set_visible(clamshell_state is not None)
            if clamshell_state is not None:
                self._clamshell_check.set_active(clamshell_state)

            if status is None:
                for widget in (
                    self._bright_slider,
                    self._aspm_check,
                    self._net_sleep_check,
                    self._nv_services_check,
                    self._auto_mode_check,
                    self._auto_ac_combo,
                    self._auto_bat_combo,
                ):
                    widget.set_sensitive(False)
                return

            cfg = status["config"]
            ec_ok = bool(status.get("ec"))
            self._bright_slider.set_sensitive(ec_ok)
            if not self.app.is_locked("keyboard"):
                self._bright_slider.set_value(cfg["keyboard"]["brightness"])

            for name, widget in (
                ("aspm_off", self._aspm_check),
                ("net_sleep_off", self._net_sleep_check),
                ("nv_services", self._nv_services_check),
            ):
                widget.set_sensitive(name != "nv_services"
                                     or (status.get("gpu") or {}).get("present", True)
                                     or bool(cfg.get(name)))
                if not self.app.is_locked(name):
                    widget.set_active(bool(cfg.get(name, False)))

            self._auto_mode_check.set_sensitive(True)
            self._auto_ac_combo.set_sensitive(True)
            self._auto_bat_combo.set_sensitive(True)
            if not self.app.is_locked("auto_mode"):
                auto = cfg["auto_mode"]
                self._sync_mode_combos(cfg["modes"])
                self._auto_mode_check.set_active(auto["enabled"])
                self._auto_mode_box.set_visible(auto["enabled"])
                self._auto_ac_combo.set_active_id(auto["ac"])
                self._auto_bat_combo.set_active_id(auto["battery"])
        finally:
            self._updating = False

    # --- etkileşimler ---

    def _apply_fnf5(self, action):
        self.app.set_pref("fnf5", action)
        try:
            desktop.bind_key(action)
        except (RuntimeError, GLib.Error) as e:
            self.app.show_error(str(e))

    def _on_fnf5_changed(self, action):
        if self._updating or not action:
            return
        self._fnf5_entry.set_visible(action == "custom")
        self._apply_fnf5(action)

    def _on_fnf5_focus_out(self, _entry, _event):
        self._save_fnf5_command()
        return False

    def _save_fnf5_command(self):
        if self._updating:
            return
        text = self._fnf5_entry.get_text()
        if text != self.app.prefs.get("fnf5_command", ""):
            self.app.set_pref("fnf5_command", text)

    def _on_reset_bindings(self, _btn):
        self._updating = True
        try:
            self._fnf5_combo.set_active_id("touchpad")
            self._fnf5_entry.set_text("")
            self._fnf5_entry.set_visible(False)
        finally:
            self._updating = False
        self.app.set_pref("fnf5_command", "")
        self._apply_fnf5("touchpad")

    def _on_brightness_committed(self, _slider, value):
        if self._updating or not self.app.status:
            return
        color = list(self.app.status["config"]["keyboard"]["color"])
        self.app.send("keyboard", "set_keyboard", color=color, brightness=int(value))

    def _on_timeout_changed(self, pref_name, spin):
        if self._updating:
            return
        self.app.set_pref(pref_name, spin.get_value_as_int())

    def _on_option_toggled(self, name, btn):
        if self._updating:
            return
        self.app.send(name, "set_option", name=name, enabled=btn.get_active())

    def _on_topmost_toggled(self, btn):
        if self._updating:
            return
        active = btn.get_active()
        self.app.set_pref("topmost", active)
        self.app.window.set_keep_above(active)
        self.set_keep_above(active)

    def _on_overlay_corner_changed(self, corner):
        if self._updating or not corner:
            return
        self.app.set_pref("overlay_corner", corner)

    def _on_clamshell_toggled(self, btn):
        if self._updating:
            return
        active = btn.get_active()
        try:
            desktop.set_clamshell(active)
        except (RuntimeError, GLib.Error) as e:
            self.app.show_error(str(e))
            self._updating = True
            try:
                btn.set_active(not active)
            finally:
                self._updating = False

    def _on_auto_mode_changed(self, *_args):
        if self._updating or not self.app.status:
            return
        enabled = self._auto_mode_check.get_active()
        self._auto_mode_box.set_visible(enabled)
        modes = self.app.status["config"]["modes"]
        default_mode = self.app.status["config"]["mode"]
        ac = self._auto_ac_combo.get_active_id()
        bat = self._auto_bat_combo.get_active_id()
        if ac not in modes:
            ac = default_mode
        if bat not in modes:
            bat = default_mode
        self.app.send("auto_mode", "set_auto_mode", enabled=enabled, ac=ac, battery=bat)

    # --- günlük penceresi ---

    def _open_log(self):
        if self._log_window is not None:
            self._log_window.present()
            return
        win = Gtk.Window(title=_("Slayer Helper Günlüğü"), transient_for=self)
        win.set_default_size(720, 480)
        win.get_style_context().add_class("gh-window")
        win.connect("destroy", self._on_log_destroyed)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        view = Gtk.TextView(editable=False, cursor_visible=False, monospace=True)
        view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        view.set_left_margin(8)
        view.set_right_margin(8)
        view.set_top_margin(8)
        view.set_bottom_margin(8)
        buf = view.get_buffer()
        buf.set_text(_("Yükleniyor…"))
        scrolled.add(view)
        win.add(scrolled)
        win.show_all()
        self._log_window = win

        def work():
            try:
                done = subprocess.run(
                    ["journalctl", "-u", "slayer-helper", "-n", "500", "--no-pager"],
                    capture_output=True, text=True, timeout=10,
                )
                if done.returncode:
                    text = (done.stderr or done.stdout).strip() or _("Günlük okunamadı")
                else:
                    text = done.stdout.strip() or _("Kayıt bulunamadı.")
            except (OSError, subprocess.TimeoutExpired) as e:
                text = _(f"Günlük okunamadı: {e}")
            GLib.idle_add(self._set_log_text, win, buf, scrolled, text)

        threading.Thread(target=work, daemon=True).start()

    def _set_log_text(self, win, buf, scrolled, text):
        if self._log_window is not win:
            return False
        buf.set_text(text)

        def scroll_end():
            if self._log_window is win:
                adj = scrolled.get_vadjustment()
                adj.set_value(max(adj.get_lower(), adj.get_upper() - adj.get_page_size()))
            return False

        GLib.idle_add(scroll_end)
        return False

    def _on_log_destroyed(self, win):
        if self._log_window is win:
            self._log_window = None
