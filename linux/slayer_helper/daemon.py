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

from . import VERSION, config, curve, system
from .ec import CPU_TEMP, DEVICE, EC, GPU_TEMP, MAIN_FAN_RPM, PWM_MAX, SECOND_FAN_RPM

SOCKET = "/run/slayer-helper/daemon.sock"
STATE = "/var/lib/slayer-helper/config.json"
MAX_REQUEST = 8192
CHARGE_CHECK_SECONDS = 20
MAX_FAN_FAILURES = 5

log = logging.getLogger("slayer-helper")


class Service:
    def __init__(self, ec, state_path, sysif=system):
        self.ec = ec
        self.sys = sysif
        self.path = state_path
        self.lock = threading.RLock()
        self.gpu_lock = threading.Lock()
        self.errors = {}
        self.runner = None
        self.fan_failures = 0
        self.duty = None
        self.sensors = {"cpu_temp": None, "gpu_temp": None, "fan1": None, "fan2": None}
        self.stock_limits = self.sys.get_power_limits()
        self.limits_changed = False
        self.ac = self.sys.on_ac()
        self.ec_ready = False
        self.gpu_reboot = False
        self.gpu_busy = False
        self.gpu_mode = self._guard("gpu", self.sys.gpu_mode)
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
            for mode, name in system.PROFILES.items():
                if name == profile:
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

    def apply_mode(self):
        self._guard("profile", self.sys.set_power_profile, self.cfg["mode"])
        self.apply_power()
        self.apply_fan()

    def apply_power(self):
        item = self.cfg["modes"][self.cfg["mode"]]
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
        item = self.cfg["modes"][self.cfg["mode"]]
        self.fan_failures = 0
        self.duty = None
        self.errors.pop("fan", None)
        if item["fan_enabled"]:
            self.runner = curve.CurveRunner(item["curve"])  # tick() uygular
        elif self.runner is not None:
            self.runner = None
            self.release_ec_fan()

    def release_ec_fan(self):
        """Fan yönetimini EC'nin fabrika eğrisine geri verir."""
        self.duty = None
        if self.ec_ready:
            self._guard("fan_release", self.ec.release_fan)

    def apply_keyboard(self):
        kbd = self.cfg["keyboard"]
        if kbd["managed"] and self.ec_ready:
            self._guard("keyboard", self.ec.set_keyboard, kbd["color"], kbd["brightness"])

    def check_charge(self, force=False):
        """Şarj kapısı uçucu bellekte; EC sıfırlanınca yeniden yazılır."""
        if not self.ec_ready:
            return
        limited = self.cfg["charge_limit"] < 100

        def sync():
            if force or self.ec.charge_gate_open() != limited:
                self.ec.set_charge_limit(self.cfg["charge_limit"])

        self._guard("charge", sync)

    # --- saniyelik döngü ---

    def tick(self):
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
            if appeared or resumed:
                self.apply_keyboard()
                self.check_charge(force=self.cfg["charge_limit"] < 100)

            now = time.monotonic()
            if now >= self.next_charge_check:
                self.next_charge_check = now + CHARGE_CHECK_SECONDS
                self.check_charge()

            ac = self.sys.on_ac()
            if ac != self.ac:
                self.ac = ac
                auto = self.cfg["auto_mode"]
                if auto["enabled"]:
                    self.cfg["mode"] = auto["ac" if ac else "battery"]
                    self.apply_mode()
                    self.save()

            self.read_sensors()
            self.drive_fan()

    def read_sensors(self):
        values = {"cpu_temp": None, "gpu_temp": None, "fan1": None, "fan2": None}
        if self.ec_ready:
            def read():
                values["cpu_temp"] = self.ec.temperature(CPU_TEMP)
                values["gpu_temp"] = self.ec.temperature(GPU_TEMP)
                values["fan1"] = self.ec.fan_rpm(MAIN_FAN_RPM)
                values["fan2"] = self.ec.fan_rpm(SECOND_FAN_RPM)
            self._guard("sensors", read)
        if values["cpu_temp"] is None:
            values["cpu_temp"] = self.sys.cpu_temp()
        self.sensors = values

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
            if self.runner is not None:
                self.runner = None
                self.release_ec_fan()
            self.restore_power()

    # --- istekler ---

    def save(self):
        self._guard("config", config.save, self.path, self.cfg)

    def status(self):
        with self.lock:
            return {
                "version": VERSION,
                "ec": self.ec_ready,
                "ac": self.ac,
                "sensors": dict(self.sensors),
                "fan_active": self.runner is not None and self.duty is not None,
                "duty": self.duty,
                "battery": self.sys.battery(),
                "gpu": {**self.sys.nvidia(), "mode": self.gpu_mode, "busy": self.gpu_busy,
                        "reboot_required": self.gpu_reboot},
                "power_supported": self.stock_limits is not None,
                "errors": dict(self.errors),
                "config": copy.deepcopy(self.cfg),
            }

    def handle(self, req):
        cmd = req.get("cmd")
        if cmd == "status":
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
            "set_keyboard": self.set_keyboard,
        }.get(cmd)
        if action is None:
            raise ValueError("Bilinmeyen komut")
        with self.lock:
            action(req)
            self.save()
        return self.status()

    def set_mode(self, req):
        self.cfg["mode"] = config.mode_name(req.get("mode"))
        self.apply_mode()

    def cycle_mode(self, _req):
        modes = config.MODES
        self.cfg["mode"] = modes[(modes.index(self.cfg["mode"]) + 1) % len(modes)]
        self.apply_mode()

    def set_auto_mode(self, req):
        auto = {
            "enabled": config.boolean(req.get("enabled"), "Otomatik mod"),
            "ac": config.mode_name(req.get("ac")),
            "battery": config.mode_name(req.get("battery")),
        }
        self.cfg["auto_mode"] = auto
        if auto["enabled"]:
            target = auto["ac" if self.ac else "battery"]
            if target != self.cfg["mode"]:
                self.cfg["mode"] = target
                self.apply_mode()

    def set_fan(self, req):
        mode = config.mode_name(req.get("mode"))
        enabled = config.boolean(req.get("enabled"), "Fan eğrisi")
        points = curve.validate(req.get("curve"))
        self.cfg["modes"][mode].update(fan_enabled=enabled, curve=points)
        if mode == self.cfg["mode"]:
            self.apply_fan()

    def set_power(self, req):
        mode = config.mode_name(req.get("mode"))
        enabled = config.boolean(req.get("enabled"), "Güç sınırı")
        pl1, pl2 = config.power(req.get("pl1"), req.get("pl2"))
        self.cfg["modes"][mode].update(power_enabled=enabled, pl1=pl1, pl2=pl2)
        if mode == self.cfg["mode"]:
            self.apply_power()

    def set_charge_limit(self, req):
        self.cfg["charge_limit"] = config.charge_limit(req.get("limit"))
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
                self.gpu_reboot = True
                self.errors.pop("gpu", None)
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


def main():
    parser = argparse.ArgumentParser(description="Slayer Helper donanım servisi")
    parser.add_argument("--socket", default=SOCKET)
    parser.add_argument("--state", default=STATE)
    parser.add_argument("--device", default=DEVICE)
    parser.add_argument("--group", default="", help="sokete erişebilecek grup")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    service = Service(EC(args.device), args.state)
    service.start()
    server = Server(args.socket, args.group, service)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    done = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: done.set())
    log.info("Slayer Helper %s hazır (EC: %s)", VERSION, "var" if service.ec.available else "yok")

    while not done.is_set():
        try:
            service.tick()
        except Exception:
            log.exception("Döngü hatası")
        done.wait(1)

    server.shutdown()
    server.server_close()
    service.stop()


if __name__ == "__main__":
    main()
