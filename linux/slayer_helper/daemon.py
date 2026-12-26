"""Root servis: donanımı yönetir ve Unix soketi üzerinden arayüze hizmet verir.

Protokol: bağlantı başına tek satır JSON istek ve tek satır JSON yanıt.
  istek : {"cmd": "status"} ya da {"cmd": "set_mode", "mode": "turbo"} ...
  yanıt : {"ok": true, "status": {...}} ya da {"ok": false, "error": "..."}
"""

import argparse
import copy
import grp
import json
import logging
import os
import signal
import socketserver
import threading
import time

from . import VERSION, asus, config, curve, nvidia, system
from .ec import CPU_TEMP, DEVICE, EC, GPU_TEMP, MAIN_FAN_RPM, PWM_MAX, SECOND_FAN_RPM

SOCKET = "/run/slayer-helper/daemon.sock"
STATE = "/var/lib/slayer-helper/config.json"
RUNTIME = "/run/slayer-helper/runtime.json"
MAX_REQUEST = 8192
CHARGE_CHECK_SECONDS = 20
MAX_FAN_FAILURES = 5
FAN_TICK = 1        # fan eğrisi etkinken döngü aralığı (sn)
IDLE_TICK = 3       # fanı EC yönetirken: yalnızca güç kaynağı ve uyku izlenir
SENSOR_MAX_AGE = 1.2  # durum istenince bundan eski ölçüm yenilenir
WATTS_MAX_GAP = 10  # daha uzun aranın ortalaması anlık güç sayılmaz

log = logging.getLogger("slayer-helper")


class Service:
    def __init__(self, ec, state_path, sysif=system, runtime_path=None):
        self.ec = ec
        self.sys = sysif
        self.path = state_path
        self.runtime_path = runtime_path
        self.lock = threading.RLock()
        self.gpu_lock = threading.Lock()
        self.errors = {}
        self.runner = None
        self.fan_failures = 0
        self.native_fan = False
        self.duty = None
        self.sensors = {"cpu_temp": None, "gpu_temp": None, "fan1": None, "fan2": None,
                        "cpu_watts": None}
        self.sensors_at = float("-inf")
        self.energy = None
        self.stock_limits = self.sys.get_power_limits()
        self.limits_changed = False
        self.boost_changed = False
        self.aspm_changed = False
        self.wakeup_changed = []
        self.nv_stopped = False
        self.gpu_tuned = False
        self.charge_full = False
        self.kbd_saved = None
        self.fn_lock = None
        self.ac = self.sys.on_ac()
        self.ec_ready = False
        self.gpu_busy = False
        self.gpu_mode = self._guard("gpu", self.sys.gpu_mode)
        self.profiles = self._guard("profile", self.sys.power_profiles) or []
        self.boot_gpu = self.gpu_mode
        self.runtime_saved = None
        self.load_runtime()
        self.next_charge_check = 0.0
        self.clock_gap = self._clock_gap()

        try:
            self.cfg = config.load(state_path)
        except ValueError as e:
            log.error("%s; varsayılanlar kullanılıyor", e)
            os.replace(state_path, state_path + ".bozuk")
            self.cfg = None
        if self.cfg is None:
            self.cfg = config.defaults()
            # İlk açılışta kullanıcının o anki güç profilini değiştirme.
            profile = self._guard("profile", self.sys.power_profile)
            for mode in config.MODES:
                if self.cfg["modes"][mode]["profile"] == profile:
                    self.cfg["mode"] = mode

    def _guard(self, key, func, *args):
        """Hata servisi düşürmesin: kaydet, arayüzde göster, devam et."""
        try:
            result = func(*args)
        except (OSError, RuntimeError) as e:
            if self.errors.get(key) != str(e):
                log.warning("%s: %s", key, e)
            self.errors[key] = str(e)
            return None
        self.errors.pop(key, None)
        return result

    # --- açılıştan beri değiştirdiklerimiz ---

    RUNTIME_KEYS = ("limits_changed", "stock_limits", "boost_changed", "aspm_changed",
                    "wakeup_changed", "nv_stopped", "boot_gpu")

    def load_runtime(self):
        """Servis çökmüşse sistemin asıl değerlerini geri kazanır; /run açılışta boşalır."""
        try:
            with open(self.runtime_path, encoding="utf-8") as f:
                saved = json.load(f)
            values = {key: saved[key] for key in self.RUNTIME_KEYS}
        except (OSError, ValueError, KeyError, TypeError):
            return
        if not values["limits_changed"]:
            del values["stock_limits"]  # değiştirmediysek az önce okunan geçerli
        for key, value in values.items():
            setattr(self, key, value)

    def save_runtime(self):
        if self.runtime_path is None:
            return
        text = json.dumps({key: getattr(self, key) for key in self.RUNTIME_KEYS})
        if text == self.runtime_saved:
            return

        def write():
            temp = self.runtime_path + ".tmp"
            with open(temp, "w", encoding="utf-8") as f:
                f.write(text)
            os.replace(temp, self.runtime_path)
            self.runtime_saved = text

        self._guard("runtime", write)

    @property
    def gpu_reboot(self):
        return self.gpu_mode != self.boot_gpu

    @staticmethod
    def _clock_gap():
        # BOOTTIME uykuda da ilerler, MONOTONIC ilerlemez: fark artarsa uyku olmuştur.
        return time.clock_gettime(time.CLOCK_BOOTTIME) - time.monotonic()

    # --- donanıma uygulama ---

    def start(self):
        with self.lock:
            if self.cfg["auto_mode"]["enabled"]:
                self.cfg["mode"] = self.cfg["auto_mode"]["ac" if self.ac else "battery"]
            self.apply_mode()
            self.apply_options()
            self.save_runtime()

    def current(self):
        return self.cfg["modes"][self.cfg["mode"]]

    def apply_mode(self):
        self.apply_cpu()
        self.apply_power()
        self.apply_fan()
        self.apply_gpu_tuning()

    def apply_cpu(self):
        item = self.current()
        profile = item["profile"]
        if self.profiles and profile not in self.profiles:
            profile = "balanced"  # her bilgisayarda bulunan tek profil
        self._guard("profile", self.sys.set_power_profile, profile)
        if not item["boost"] or self.boost_changed:
            self.boost_changed = not item["boost"]
            self._guard("boost", self.sys.set_boost, item["boost"])

    def apply_gpu_tuning(self):
        if self.gpu_mode == "intel":  # Eko'da NVIDIA kartı yok
            self.errors.pop("gpu_tuning", None)
            return
        gpu = self.current()["gpu"]
        if gpu["enabled"]:
            self.gpu_tuned = True
            self._guard("gpu_tuning", nvidia.apply, gpu["core"], gpu["memory"], gpu["clock"])
        elif self.gpu_tuned:
            self._guard("gpu_tuning", nvidia.apply, 0, 0, nvidia.CLOCK_MAX)
            self.gpu_tuned = "gpu_tuning" in self.errors
        else:
            self.errors.pop("gpu_tuning", None)

    def apply_options(self):
        """Mod dışındaki sistem seçenekleri; yalnızca değiştirdiklerimizi geri alır."""
        self._guard("gpu_auto", self.sys.set_gpu_runtime, self.cfg["gpu_auto"])
        self.apply_aspm()
        if self.cfg["net_sleep_off"]:
            changed = self._guard("net_sleep", self.sys.set_net_wakeup, None, False)
            self.wakeup_changed += changed or []
        elif self.wakeup_changed:
            self._guard("net_sleep", self.sys.set_net_wakeup, self.wakeup_changed, True)
            self.wakeup_changed = []
        if self.cfg["nv_services"]:
            running = self.gpu_mode == "nvidia" or (
                self.gpu_mode != "intel" and not self.cfg["gpu_auto"])
            self.nv_stopped = not running
            self._guard("nv_services", self.sys.set_nvidia_service, running)
        else:
            self.errors.pop("nv_services", None)
            if self.nv_stopped and self.gpu_mode != "intel":
                self._guard("nv_services", self.sys.set_nvidia_service, True)
            self.nv_stopped = False

    def apply_aspm(self):
        off = self.cfg["aspm_off"] and self.ac
        if off or self.aspm_changed:
            self.aspm_changed = off
            self._guard("aspm", self.sys.set_aspm, "performance" if off else "default")

    def apply_power(self):
        item = self.current()
        if item["power_enabled"]:
            if self.stock_limits is None:
                self.errors["power"] = "RAPL güç sınırı bu sistemde yok"
                return
            self.limits_changed = True
            self._guard("power", self.sys.set_power_limits,
                        (item["pl1"] * 1_000_000, item["pl2"] * 1_000_000))
        else:
            self.errors.pop("power", None)
            self.restore_power()

    def restore_power(self):
        """Yalnızca kendi değiştirdiğimiz sınırı geri al; thermald'ninkine dokunma."""
        if self.limits_changed:
            self._guard("power", self.sys.set_power_limits, self.stock_limits)
            self.limits_changed = "power" in self.errors

    def apply_fan(self):
        item = self.current()
        self.fan_failures = 0
        self.duty = None
        self.errors.pop("fan", None)
        if self.ec.native_curve:
            if item["fan_enabled"]:
                self.sync_native_fan(force=True)
            elif self.native_fan:
                self.native_fan = False
                self.release_ec_fan()
        elif item["fan_enabled"]:
            self.runner = curve.CurveRunner(  # tick() uygular
                item["curve"], item["hyst_up"], item["hyst_down"])
        elif self.runner is not None:
            self.runner = None
            self.release_ec_fan()

    def sync_native_fan(self, force=False):
        """Eğriyi bilgisayarın kendisi yürütür; Fn tuşuyla mod değişince silinir, geri yaz."""
        item = self.current()
        if (not self.ec.native_curve or not self.has("fan_curve") or not item["fan_enabled"]
                or self.fan_failures >= MAX_FAN_FAILURES):
            return

        def sync():
            if force or not self.ec.curve_active():
                self.ec.set_curve(item["curve"])

        self._guard("fan", sync)
        self.native_fan = "fan" not in self.errors
        self.fan_failures = 0 if self.native_fan else self.fan_failures + 1

    def has(self, name):
        return self.ec_ready and self.ec.caps[name]

    def release_ec_fan(self):
        """Fan yönetimini EC'nin fabrika eğrisine geri verir."""
        self.duty = None
        if self.ec_ready:
            self._guard("fan_release", self.ec.release_fan)

    def apply_keyboard(self):
        kbd = self.cfg["keyboard"]
        self.kbd_saved = None
        if kbd["managed"] and self.has("keyboard"):
            self._guard("keyboard", self.ec.set_keyboard, kbd["color"], kbd["brightness"])

    def apply_fn_lock(self):
        if self.has("fn_lock") and self.cfg["fn_lock"] is not None:
            self._guard("fn_lock", self.ec.set_fn_lock, self.cfg["fn_lock"])

    def effective_charge_limit(self):
        return 100 if self.charge_full else self.cfg["charge_limit"]

    def check_charge(self, force=False):
        """Şarj kapısı uçucu bellekte; EC sıfırlanınca yeniden yazılır."""
        if not self.has("charge"):
            return
        limit = self.effective_charge_limit()

        def sync():
            if force or not self.ec.charge_gate_open():
                self.ec.set_charge_limit(limit)

        self._guard("charge", sync)

    # --- saniyelik döngü ---

    def tick(self, sensors=True):
        """sensors=False: kimse bakmıyorsa EC'yi boşuna okuma (fan eğrisi hep okur)."""
        with self.lock:
            ready = self.ec.available
            appeared = ready and not self.ec_ready
            self.ec_ready = ready

            gap = self._clock_gap()
            resumed = gap - self.clock_gap > 2
            self.clock_gap = gap
            if resumed:
                log.info("Uykudan dönüldü, ayarlar yeniden uygulanıyor")
                self.apply_mode()
                self.apply_options()
            if appeared or resumed:
                self.apply_keyboard()
                self.apply_fn_lock()
                self.check_charge(force=self.cfg["charge_limit"] < 100)

            now = time.monotonic()
            if now >= self.next_charge_check:
                self.next_charge_check = now + CHARGE_CHECK_SECONDS
                if self.charge_full and self.sys.battery()["percent"] == 100:
                    self.set_charge_full(False)
                self.check_charge()

            ac = self.sys.on_ac()
            if ac != self.ac:
                self.ac = ac
                self.apply_aspm()
                if not ac and self.charge_full:
                    self.set_charge_full(False)  # tek seferlik: fiş çekilince biter
                auto = self.cfg["auto_mode"]
                if auto["enabled"]:
                    self.cfg["mode"] = auto["ac" if ac else "battery"]
                    self.apply_mode()
                    self.save()

            self.sync_native_fan()
            if sensors or self.runner is not None:
                self.read_sensors()
                self.sync_fn_lock()
                self.drive_fan()
            self.save_runtime()

    def sync_fn_lock(self):
        """Kilit klavyeden değiştirildiyse uykudan dönüşte eskisine çevirme."""
        saved = self.cfg["fn_lock"]
        if (saved is not None and self.fn_lock is not None and saved != self.fn_lock
                and not {"fn_lock", "sensors"} & self.errors.keys()):
            self.cfg["fn_lock"] = self.fn_lock
            self.save()

    def read_sensors(self):
        values = {"cpu_temp": None, "gpu_temp": None, "fan1": None, "fan2": None,
                  "cpu_watts": self.read_cpu_watts()}
        if self.ec_ready:
            def read():
                values["cpu_temp"] = self.ec.temperature(CPU_TEMP)
                values["gpu_temp"] = self.ec.temperature(GPU_TEMP)
                values["fan1"] = self.ec.fan_rpm(MAIN_FAN_RPM)
                values["fan2"] = self.ec.fan_rpm(SECOND_FAN_RPM)
                self.fn_lock = self.ec.fn_lock()
            self._guard("sensors", read)
        if values["cpu_temp"] is None:
            values["cpu_temp"] = self.sys.cpu_temp()
        self.sensors = values
        self.sensors_at = time.monotonic()

    def read_cpu_watts(self):
        energy, now = self.sys.energy(), time.monotonic()
        last, self.energy = self.energy, (energy, now)
        if energy is None or last is None or last[0] is None or energy < last[0]:
            return None  # ilk okuma ya da sayaç başa döndü
        if now - last[1] > WATTS_MAX_GAP:
            return None
        return round((energy - last[0]) / 1e6 / max(now - last[1], 0.1), 1)

    def drive_fan(self):
        if self.runner is None:
            return
        if not self.ec_ready:
            self.duty = None
            return
        temps = [t for t in (self.sensors["cpu_temp"], self.sensors["gpu_temp"]) if t is not None]
        if not temps:
            if self.duty is not None:  # sıcaklık bilinmiyorsa kontrol EC'de kalsın
                self.release_ec_fan()
            return
        try:
            if self.ec.fan_fault():
                self.release_fan("EC fan arızası bildirdi, kontrol EC'ye bırakıldı")
                return
            # İki fan tek PWM'e bağlı: sıcak olan çip belirler.
            duty = self.runner.duty(max(temps))
            self.ec.set_pwm(duty * PWM_MAX // 100)
            self.duty = duty
            self.fan_failures = 0
        except OSError as e:
            self.duty = None
            self.fan_failures += 1
            if self.fan_failures >= MAX_FAN_FAILURES:
                self.release_fan(f"Fan yazılamıyor, kontrol EC'ye bırakıldı: {e}")

    def release_fan(self, reason):
        log.error(reason)
        self.runner = None
        self.release_ec_fan()
        self.errors["fan"] = reason

    def stop(self):
        """Çıkışta güç sınırını ve fan yönetimini sisteme geri ver."""
        with self.lock:
            if self.runner is not None or self.native_fan:
                self.runner = None
                self.native_fan = False
                self.release_ec_fan()
            self.restore_power()
            if self.boost_changed:
                self._guard("boost", self.sys.set_boost, True)
            if self.aspm_changed:
                self._guard("aspm", self.sys.set_aspm, "default")
            self.boost_changed = self.aspm_changed = False
            self.save_runtime()

    # --- istekler ---

    def save(self):
        self._guard("config", config.save, self.path, self.cfg)

    def status(self):
        with self.lock:
            return {
                "version": VERSION,
                "ec": self.ec_ready,
                "ec_present": self.ec_ready or self.sys.ec_present(),
                "caps": self.ec.caps if self.ec_ready else {},
                "profiles": self.profiles,
                "ac": self.ac,
                "sensors": dict(self.sensors),
                "fan_active": self.native_fan or (self.runner is not None and self.duty is not None),
                "duty": self.duty,
                "fn_lock": self.fn_lock,
                "charge_full": self.charge_full,
                "battery": self.sys.battery(),
                "gpu": {**self.sys.nvidia(), "mode": self.gpu_mode, "busy": self.gpu_busy,
                        "switchable": self.sys.gpu_switchable(),
                        "reboot_required": self.gpu_reboot},
                "power_supported": self.stock_limits is not None,
                "errors": dict(self.errors),
                "config": copy.deepcopy(self.cfg),
            }

    def handle(self, req):
        cmd = req.get("cmd")
        if not isinstance(cmd, str):
            raise ValueError("Bilinmeyen komut")
        if cmd == "status":
            with self.lock:
                if time.monotonic() - self.sensors_at > SENSOR_MAX_AGE:
                    self.tick()
                return self.status()
        if cmd == "set_gpu_mode":
            self.set_gpu_mode(req.get("mode"))
            return self.status()
        action = {
            "set_mode": self.set_mode,
            "cycle_mode": self.cycle_mode,
            "set_auto_mode": self.set_auto_mode,
            "set_fan": self.set_fan,
            "set_power": self.set_power,
            "set_charge_limit": self.set_charge_limit,
            "set_charge_full": lambda r: self.set_charge_full(
                config.boolean(r.get("enabled"), "Tam şarj")),
            "set_keyboard": self.set_keyboard,
            "set_keyboard_idle": self.set_keyboard_idle,
            "set_fn_lock": self.set_fn_lock,
            "set_cpu": self.set_cpu,
            "set_gpu_tuning": self.set_gpu_tuning,
            "set_option": self.set_option,
            "add_mode": self.add_mode,
            "rename_mode": self.rename_mode,
            "remove_mode": self.remove_mode,
        }.get(cmd)
        if action is None:
            raise ValueError("Bilinmeyen komut")
        with self.lock:
            action(req)
            self.save()
            self.save_runtime()
        return self.status()

    def set_mode(self, req):
        self.cfg["mode"] = config.mode_name(req.get("mode"), self.cfg)
        self.apply_mode()

    def cycle_mode(self, _req):
        modes = list(self.cfg["modes"])
        self.cfg["mode"] = modes[(modes.index(self.cfg["mode"]) + 1) % len(modes)]
        self.apply_mode()

    def set_auto_mode(self, req):
        auto = {
            "enabled": config.boolean(req.get("enabled"), "Otomatik mod"),
            "ac": config.mode_name(req.get("ac"), self.cfg),
            "battery": config.mode_name(req.get("battery"), self.cfg),
        }
        self.cfg["auto_mode"] = auto
        if auto["enabled"]:
            target = auto["ac" if self.ac else "battery"]
            if target != self.cfg["mode"]:
                self.cfg["mode"] = target
                self.apply_mode()

    def set_fan(self, req):
        mode = config.mode_name(req.get("mode"), self.cfg)
        enabled = config.boolean(req.get("enabled"), "Fan eğrisi")
        points = curve.validate(req.get("curve"))
        item = self.cfg["modes"][mode]
        up = config.integer(req.get("hyst_up", item["hyst_up"]), 1, config.HYST_MAX, "Histerezis")
        down = config.integer(
            req.get("hyst_down", item["hyst_down"]), 1, config.HYST_MAX, "Histerezis")
        item.update(fan_enabled=enabled, curve=points, hyst_up=up, hyst_down=down)
        if mode == self.cfg["mode"]:
            self.apply_fan()

    def set_power(self, req):
        mode = config.mode_name(req.get("mode"), self.cfg)
        enabled = config.boolean(req.get("enabled"), "Güç sınırı")
        pl1, pl2 = config.power(req.get("pl1"), req.get("pl2"))
        self.cfg["modes"][mode].update(power_enabled=enabled, pl1=pl1, pl2=pl2)
        if mode == self.cfg["mode"]:
            self.apply_power()

    def set_cpu(self, req):
        mode = config.mode_name(req.get("mode"), self.cfg)
        boost = config.boolean(req.get("boost"), "CPU Boost")
        profile = config.profile(req.get("profile"))
        self.cfg["modes"][mode].update(boost=boost, profile=profile)
        if mode == self.cfg["mode"]:
            self.apply_cpu()

    def set_gpu_tuning(self, req):
        mode = config.mode_name(req.get("mode"), self.cfg)
        try:
            self.cfg["modes"][mode]["gpu"] = config.gpu_tuning(req)
        except KeyError as e:
            raise ValueError(f"Eksik değer: {e}") from e
        if mode == self.cfg["mode"]:
            self.apply_gpu_tuning()

    def add_mode(self, req):
        """Etkin modu kopyalayıp yeni bir özel mod yapar ve ona geçer."""
        modes = self.cfg["modes"]
        free = [f"custom{i}" for i in range(1, config.CUSTOM_MAX + 1) if f"custom{i}" not in modes]
        if not free:
            raise ValueError("Daha fazla özel mod eklenemez")
        name = config.text(req.get("name"), "Mod adı", 24)
        modes[free[0]] = {**copy.deepcopy(self.current()), "name": name}
        self.cfg["mode"] = free[0]
        self.apply_mode()

    def rename_mode(self, req):
        self.cfg["modes"][self._custom(req)]["name"] = config.text(req.get("name"), "Mod adı", 24)

    def remove_mode(self, req):
        mode = self._custom(req)
        base = self.cfg["modes"].pop(mode)["base"]
        auto = self.cfg["auto_mode"]
        for key in ("ac", "battery"):
            if auto[key] == mode:
                auto[key] = base
        if self.cfg["mode"] == mode:
            self.cfg["mode"] = base
            self.apply_mode()

    def _custom(self, req):
        mode = config.mode_name(req.get("mode"), self.cfg)
        if mode in config.MODES:
            raise ValueError("Hazır modlar değiştirilemez")
        return mode

    def set_option(self, req):
        name = req.get("name")
        if name not in config.OPTIONS:
            raise ValueError("Bilinmeyen seçenek")
        self.cfg[name] = config.boolean(req.get("enabled"), "Seçenek")
        self.apply_options()

    def set_fn_lock(self, req):
        self.cfg["fn_lock"] = config.boolean(req.get("enabled"), "FN-Lock")
        self.apply_fn_lock()
        if self.ec_ready and "fn_lock" not in self.errors:
            self.fn_lock = self.cfg["fn_lock"]

    def set_keyboard_idle(self, req):
        """Boşta kalınca klavye ışığını ayarlara dokunmadan kapatır, dönünce açar."""
        idle = config.boolean(req.get("idle"), "Klavye")
        if not self.has("keyboard"):
            return
        if idle and self.kbd_saved is None:
            self.kbd_saved = self._guard("keyboard", self.ec.keyboard_off)
        elif not idle and self.kbd_saved is not None:
            saved, self.kbd_saved = self.kbd_saved, None
            self._guard("keyboard", self.ec.keyboard_restore, saved)

    def set_charge_full(self, enabled):
        """Kayıtlı sınıra dokunmadan bir kez %100'e kadar şarj eder."""
        self.charge_full = enabled
        self.check_charge(force=True)

    def set_charge_limit(self, req):
        self.cfg["charge_limit"] = config.charge_limit(req.get("limit"))
        self.charge_full = False
        self.check_charge(force=True)

    def set_keyboard(self, req):
        self.cfg["keyboard"] = {
            "color": config.color(req.get("color")),
            "brightness": config.integer(req.get("brightness"), 0, 4, "Parlaklık"),
            "managed": True,
        }
        self.apply_keyboard()

    def set_gpu_mode(self, mode):
        """Uzun sürdüğü için ana kilidin dışında çalışır; fan döngüsü durmaz."""
        if mode not in config.GPU_MODES:
            raise ValueError("Geçersiz ekran kartı modu")
        if not self.gpu_lock.acquire(blocking=False):
            raise ValueError("Ekran kartı modu zaten değiştiriliyor")
        try:
            if mode == self.gpu_mode:
                return
            self.gpu_busy = True
            self.sys.set_gpu_mode(mode)
            with self.lock:
                self.gpu_mode = mode
                self.errors.pop("gpu", None)
                self.apply_options()
                self.apply_gpu_tuning()
                self.save_runtime()
        finally:
            self.gpu_busy = False
            self.gpu_lock.release()


class Handler(socketserver.StreamRequestHandler):
    timeout = 10

    def handle(self):
        try:
            line = self.rfile.readline(MAX_REQUEST + 1)
            if len(line) > MAX_REQUEST:
                raise ValueError("İstek çok büyük")
            req = json.loads(line)
            if not isinstance(req, dict):
                raise ValueError("İstek bir JSON nesnesi olmalı")
            reply = {"ok": True, "status": self.server.service.handle(req)}
        except (ValueError, RuntimeError, OSError) as e:
            reply = {"ok": False, "error": str(e)}
        try:
            self.wfile.write(json.dumps(reply, ensure_ascii=False).encode() + b"\n")
        except OSError:
            pass  # istemci beklemeden ayrılmış


class Server(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True

    def __init__(self, path, group, service):
        self.service = service
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
        old = os.umask(0o177)
        try:
            super().__init__(path, Handler)
        finally:
            os.umask(old)
        if group:
            os.chown(path, -1, grp.getgrnam(group).gr_gid)
            os.chmod(path, 0o660)


def pick_device(path):
    """Uniwill için kendi modülümüz, ASUS için çekirdeğin asus-wmi sürücüsü."""
    return asus.Asus() if asus.is_asus() and not system.ec_present() else EC(path)


def main():
    parser = argparse.ArgumentParser(description="Slayer Helper donanım servisi")
    parser.add_argument("--socket", default=SOCKET)
    parser.add_argument("--state", default=STATE)
    parser.add_argument("--runtime", default=RUNTIME)
    parser.add_argument("--device", default=DEVICE)
    parser.add_argument("--group", default="", help="sokete erişebilecek grup")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    service = Service(pick_device(args.device), args.state, runtime_path=args.runtime)
    service.start()
    server = Server(args.socket, args.group, service)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    done = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: done.set())
    log.info("Slayer Helper %s hazır (EC: %s)", VERSION, "var" if service.ec.available else "yok")

    while not done.is_set():
        try:
            service.tick(sensors=False)
        except Exception:
            log.exception("Döngü hatası")
        done.wait(IDLE_TICK if service.runner is None else FAN_TICK)

    server.shutdown()
    server.server_close()
    service.stop()


if __name__ == "__main__":
    main()
