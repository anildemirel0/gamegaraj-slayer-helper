import json
import os
import socket
import tempfile
import threading
import unittest
from unittest import mock

from slayer_helper import client, config, daemon, display, ec


class FakeSys:
    def __init__(self, power_limits=(55_000_000, 100_000_000)):
        self.profile = "balanced"
        self.limits = power_limits
        self.limit_history = []
        self.ac = True
        self.temp = 45
        self.gpu = "on-demand"
        self.gpu_calls = []
        self.boost = True
        self.aspm = "default"
        self.runtime_auto = None
        self.wakeup = {"eth": True, "wifi": False}
        self.nv_service = None
        self.percent = 80

    def ec_present(self):
        return True

    def gpu_switchable(self):
        return True

    def power_profiles(self):
        return ["performance", "balanced", "power-saver"]

    def power_profile(self):
        return self.profile

    def set_power_profile(self, profile):
        self.profile = profile

    def set_boost(self, enabled):
        self.boost = enabled

    def set_aspm(self, policy):
        self.aspm = policy

    def set_gpu_runtime(self, auto):
        self.runtime_auto = auto

    def set_net_wakeup(self, paths, enabled):
        changed = [p for p in (paths or self.wakeup) if self.wakeup[p] != enabled]
        self.wakeup.update(dict.fromkeys(changed, enabled))
        return changed

    def set_nvidia_service(self, running):
        self.nv_service = running

    def energy(self):
        return None

    def get_power_limits(self):
        return self.limits

    def set_power_limits(self, limits):
        self.limits = tuple(limits)
        self.limit_history.append(self.limits)

    def on_ac(self):
        return self.ac

    def battery(self):
        return {"percent": self.percent, "status": "Charging", "watts": 20.0, "health": 95}

    def cpu_temp(self):
        return self.temp

    def nvidia(self):
        return {"present": True, "driver": True, "power": "suspended"}

    def gpu_mode(self):
        return self.gpu

    def set_gpu_mode(self, mode):
        self.gpu_calls.append(mode)
        self.gpu = mode


class FailingPWM(ec.EC):
    def __init__(self, path, fail_count=0):
        super().__init__(path)
        self.fail_count = fail_count
        self.pwm_calls = 0

    def set_pwm(self, pwm):
        self.pwm_calls += 1
        if self.fail_count > 0:
            self.fail_count -= 1
            raise OSError("yazma hatası")
        super().set_pwm(pwm)


class DaemonTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ec_path = os.path.join(self.tmp.name, "ec.bin")
        self.state_path = os.path.join(self.tmp.name, "config.json")
        self.sock_path = os.path.join(self.tmp.name, "daemon.sock")
        with open(self.ec_path, "wb") as f:
            f.write(b"\x00" * 0x2000)
        self.dev = ec.EC(self.ec_path)
        self.sys = FakeSys()

    def tearDown(self):
        self.dev.close()
        self.tmp.cleanup()

    def _service(self, dev=None, sysif=None):
        svc = daemon.Service(dev or self.dev, self.state_path, sysif=sysif or self.sys)
        svc.start()
        svc.tick()
        return svc

    def test_cpu_boost_and_profile(self):
        svc = self._service()
        svc.handle({"cmd": "set_cpu", "mode": "balanced", "boost": False, "profile": "power-saver"})
        self.assertFalse(self.sys.boost)
        self.assertEqual(self.sys.profile, "power-saver")
        svc.handle({"cmd": "set_mode", "mode": "turbo"})
        self.assertTrue(self.sys.boost)
        svc.handle({"cmd": "set_mode", "mode": "balanced"})
        svc.stop()
        self.assertTrue(self.sys.boost)

    def test_custom_modes(self):
        svc = self._service()
        st = svc.handle({"cmd": "add_mode", "name": "Oyun"})
        self.assertEqual(st["config"]["mode"], "custom1")
        svc.handle({"cmd": "rename_mode", "mode": "custom1", "name": "Film"})
        svc.handle({"cmd": "set_auto_mode", "enabled": True, "ac": "custom1", "battery": "silent"})
        saved = config.load(self.state_path)
        self.assertEqual(saved["modes"]["custom1"]["name"], "Film")
        st = svc.handle({"cmd": "remove_mode", "mode": "custom1"})
        self.assertEqual(st["config"]["mode"], "balanced")
        self.assertEqual(st["config"]["auto_mode"]["ac"], "balanced")
        for bad in ({"cmd": "remove_mode", "mode": "turbo"}, {"cmd": "add_mode", "name": " "},
                    {"cmd": "set_option", "name": "mode", "enabled": True},
                    {"cmd": ["set_mode"]}):
            with self.assertRaises(ValueError):
                svc.handle(bad)

    def _crashy(self):
        """stop() çağrılmadan yeniden kurulan servis: çökme sonrası durum."""
        svc = daemon.Service(self.dev, self.state_path, sysif=self.sys,
                             runtime_path=os.path.join(self.tmp.name, "runtime.json"))
        svc.start()
        svc.tick()
        return svc

    def test_crash_keeps_stock_values(self):
        svc = self._crashy()
        power = {"cmd": "set_power", "mode": "balanced", "pl1": 20, "pl2": 30}
        svc.handle({**power, "enabled": True})
        svc.handle({"cmd": "set_option", "name": "net_sleep_off", "enabled": True})
        svc.handle({"cmd": "set_gpu_mode", "mode": "intel"})
        svc = self._crashy()
        self.assertTrue(svc.status()["gpu"]["reboot_required"])
        svc.handle({**power, "enabled": False})
        svc.handle({"cmd": "set_option", "name": "net_sleep_off", "enabled": False})
        self.assertEqual(self.sys.limits, (55_000_000, 100_000_000))
        self.assertEqual(self.sys.wakeup, {"eth": True, "wifi": False})
        st = svc.handle({"cmd": "set_gpu_mode", "mode": "on-demand"})
        self.assertFalse(st["gpu"]["reboot_required"])
        # Temiz kapanıştan sonra dışarıdan değişen sınır yeni stok değerdir.
        svc.stop()
        self.sys.limits = (60_000_000, 110_000_000)
        self.assertEqual(self._crashy().stock_limits, (60_000_000, 110_000_000))

    def test_corrupt_runtime_is_ignored(self):
        for text in ("{", "[]", '{"nv_stopped": true}'):
            with open(os.path.join(self.tmp.name, "runtime.json"), "w") as f:
                f.write(text)
            self.assertFalse(self._crashy().nv_stopped)

    def test_nvidia_service_restored(self):
        svc = self._service()
        opt = {"cmd": "set_option", "name": "nv_services"}
        svc.handle({**opt, "enabled": True})
        self.assertFalse(self.sys.nv_service)
        svc.handle({**opt, "enabled": False})
        self.assertTrue(self.sys.nv_service)
        svc.handle({"cmd": "set_gpu_mode", "mode": "nvidia"})
        svc.handle({**opt, "enabled": True})
        self.assertTrue(self.sys.nv_service)

    def test_gpu_tuning_skipped_in_eco(self):
        svc = self._service()
        with mock.patch.object(daemon.nvidia, "apply", side_effect=OSError("NVML yok")) as apply:
            tune = {"cmd": "set_gpu_tuning", "mode": "turbo", "enabled": True,
                    "core": 50, "memory": 100, "clock": 2000}
            svc.handle(tune)
            st = svc.handle({"cmd": "set_mode", "mode": "turbo"})
            self.assertIn("gpu_tuning", st["errors"])
            calls = apply.call_count
            st = svc.handle({"cmd": "set_gpu_mode", "mode": "intel"})
            self.assertNotIn("gpu_tuning", st["errors"])
            self.assertEqual(apply.call_count, calls)

    def test_idle_tick_leaves_ec_alone(self):
        svc = self._service()
        with mock.patch.object(svc, "read_sensors", wraps=svc.read_sensors) as read:
            svc.tick(sensors=False)
            self.assertEqual(read.call_count, 0)
            svc.sensors_at -= 60  # eski ölçüm: durum istenince yenilenir
            svc.handle({"cmd": "status"})
            svc.handle({"cmd": "status"})
            self.assertEqual(read.call_count, 1)
            svc.handle({"cmd": "set_fan", "mode": svc.cfg["mode"], "enabled": True,
                        "curve": svc.current()["curve"]})
            svc.tick(sensors=False)  # fan eğrisi sıcaklıksız çalışamaz
            self.assertEqual(read.call_count, 2)
        self.assertIsNotNone(svc.duty)

    def test_idle_tick_follows_power_source(self):
        svc = self._service()
        svc.handle({"cmd": "set_auto_mode", "enabled": True, "ac": "turbo", "battery": "silent"})
        self.sys.ac = False
        svc.tick(sensors=False)
        self.assertEqual(svc.cfg["mode"], "silent")

    def test_fn_lock_follows_keyboard(self):
        svc = self._service()
        svc.handle({"cmd": "set_fn_lock", "enabled": True})
        self.dev.set_fn_lock(False)
        svc.tick()
        self.assertFalse(config.load(self.state_path)["fn_lock"])

    def test_options_restore_only_what_changed(self):
        svc = self._service()
        self.assertTrue(self.sys.runtime_auto)
        svc.handle({"cmd": "set_option", "name": "aspm_off", "enabled": True})
        self.assertEqual(self.sys.aspm, "performance")
        self.sys.ac = False
        svc.tick()
        self.assertEqual(self.sys.aspm, "default")
        svc.handle({"cmd": "set_option", "name": "net_sleep_off", "enabled": True})
        self.assertEqual(self.sys.wakeup, {"eth": False, "wifi": False})
        svc.handle({"cmd": "set_option", "name": "net_sleep_off", "enabled": False})
        self.assertEqual(self.sys.wakeup, {"eth": True, "wifi": False})
        self.assertIsNone(self.sys.nv_service)
        svc.handle({"cmd": "set_option", "name": "nv_services", "enabled": True})
        self.assertFalse(self.sys.nv_service)

    def test_charge_full_is_one_time(self):
        svc = self._service()
        svc.handle({"cmd": "set_charge_limit", "limit": 80})
        svc.handle({"cmd": "set_charge_full", "enabled": True})
        self.assertEqual(self.dev.read(ec.CHARGE_CTRL), 100)
        self.assertEqual(svc.cfg["charge_limit"], 80)
        self.sys.percent = 100
        svc.next_charge_check = 0.0
        svc.tick()
        self.assertFalse(svc.charge_full)
        self.assertTrue(self.dev.charge_gate_open())

    def test_fn_lock_and_keyboard_idle(self):
        self.dev.write(ec.FN_LOCK, 0x03)
        svc = self._service()
        self.assertEqual(self.dev.read(ec.FN_LOCK), 0x03)
        svc.handle({"cmd": "set_fn_lock", "enabled": True})
        self.assertEqual(self.dev.read(ec.FN_LOCK), 0x13)
        svc.handle({"cmd": "set_keyboard", "color": [1, 2, 3], "brightness": 3})
        before = self.dev.read(ec.KBD_STATUS)
        svc.handle({"cmd": "set_keyboard_idle", "idle": True})
        self.assertTrue(self.dev.read(ec.KBD_STATUS) & ec.KBD_POWER_OFF)
        svc.handle({"cmd": "set_keyboard_idle", "idle": False})
        self.assertEqual(self.dev.read(ec.KBD_STATUS) & 0xEF, before & 0xEF)
        self.assertEqual(svc.cfg["keyboard"]["brightness"], 3)

    def test_fresh_install_opens_gate_for_fn_f5(self):
        svc = self._service()
        svc.next_charge_check = 0.0
        svc.tick()
        self.assertTrue(self.dev.charge_gate_open())
        self.assertEqual(self.dev.read(ec.CHARGE_CTRL), 100)

    def test_charge_gate_lost_rewritten_by_tick(self):
        svc = self._service()
        svc.handle({"cmd": "set_charge_limit", "limit": 80})
        self.assertTrue(self.dev.charge_gate_open())

        # EC kapısı sıfırlansın
        self.dev.write(ec.CHARGE_GATE, 0)
        self.assertFalse(self.dev.charge_gate_open())

        svc.next_charge_check = 0.0
        svc.tick()
        self.assertTrue(self.dev.charge_gate_open())
        self.assertEqual(self.dev.read(ec.CHARGE_CTRL), 80)

    def test_fan_uses_max_of_cpu_and_gpu_temp(self):
        svc = self._service()
        pts = [[40, 20], [50, 30], [60, 40], [70, 60], [80, 80], [85, 85], [90, 90], [95, 100]]
        svc.handle({"cmd": "set_fan", "mode": "balanced", "enabled": True, "curve": pts})

        self.dev.write(ec.CPU_TEMP, 50)
        self.dev.write(ec.GPU_TEMP, 80)
        svc.tick()
        self.assertEqual(svc.duty, 80)
        self.assertEqual(self.dev.read(ec.PWM), 80 * ec.PWM_MAX // 100)

        self.dev.write(ec.CPU_TEMP, 90)
        self.dev.write(ec.GPU_TEMP, 40)
        svc.tick()
        self.assertEqual(svc.duty, 90)
        self.assertEqual(self.dev.read(ec.PWM), 90 * ec.PWM_MAX // 100)

    def test_fan_does_not_write_pwm_without_temps(self):
        self.sys.temp = None
        svc = self._service()
        pts = [[40, 20], [50, 30], [60, 40], [70, 60], [80, 80], [85, 85], [90, 90], [95, 100]]
        self.dev.write(ec.PWM, 77)
        self.dev.write(ec.CPU_TEMP, 0)
        self.dev.write(ec.GPU_TEMP, 0)

        svc.handle({"cmd": "set_fan", "mode": "balanced", "enabled": True, "curve": pts})
        svc.tick()
        self.assertIsNone(svc.duty)
        self.assertEqual(self.dev.read(ec.PWM), 77)

    def test_fan_released_when_disabled_temps_lost_or_stopped(self):
        svc = self._service()
        pts = [[40, 20], [50, 30], [60, 40], [70, 60], [80, 80], [85, 85], [90, 90], [95, 100]]

        def drive():
            self.dev.write(ec.CPU_TEMP, 70)
            svc.handle({"cmd": "set_fan", "mode": "balanced", "enabled": True, "curve": pts})
            svc.tick()
            self.assertEqual(self.dev.read(ec.PWM), 120)

        drive()
        svc.handle({"cmd": "set_fan", "mode": "balanced", "enabled": False, "curve": pts})
        self.assertEqual(self.dev.read(ec.PWM), 0)

        drive()
        self.sys.temp = None
        self.dev.write(ec.CPU_TEMP, 0)
        svc.tick()
        self.assertEqual(self.dev.read(ec.PWM), 0)
        self.assertIsNotNone(svc.runner)  # sıcaklık gelince sürdürür

        drive()
        svc.handle({"cmd": "set_mode", "mode": "turbo"})
        self.assertEqual(self.dev.read(ec.PWM), 0)

        svc.handle({"cmd": "set_mode", "mode": "balanced"})
        drive()
        svc.stop()
        self.assertEqual(self.dev.read(ec.PWM), 0)

    def test_fan_abnormal_releases_control(self):
        svc = self._service()
        pts = [[40, 20], [50, 30], [60, 40], [70, 60], [80, 80], [85, 85], [90, 90], [95, 100]]
        self.dev.write(ec.CPU_TEMP, 60)
        self.dev.write(ec.AP_OEM, ec.AP_OEM_FAN_ABNORMAL)

        svc.handle({"cmd": "set_fan", "mode": "balanced", "enabled": True, "curve": pts})
        svc.tick()
        self.assertIsNone(svc.runner)
        self.assertIsNone(svc.duty)
        self.assertEqual(self.dev.read(ec.PWM), 0)
        self.assertIn("fan", svc.errors)

    def test_fan_releases_after_five_consecutive_write_errors(self):
        flaky = FailingPWM(self.ec_path, fail_count=4)
        self.addCleanup(flaky.close)
        svc = self._service(dev=flaky)
        pts = [[40, 20], [50, 30], [60, 40], [70, 60], [80, 80], [85, 85], [90, 90], [95, 100]]
        flaky.write(ec.CPU_TEMP, 70)
        svc.handle({"cmd": "set_fan", "mode": "balanced", "enabled": True, "curve": pts})

        for _ in range(4):
            svc.tick()
        self.assertIsNotNone(svc.runner)
        # 5. deneme başarılı olunca sayaç sıfırlanır
        svc.tick()
        self.assertEqual(svc.fan_failures, 0)
        self.assertEqual(svc.duty, 60)

        # Ardışık 5 hata kontrolü bırakır
        flaky.fail_count = 5
        for _ in range(5):
            svc.tick()
        self.assertIsNone(svc.runner)
        self.assertIsNone(svc.duty)
        self.assertEqual(self.dev.read(ec.PWM), 0)
        self.assertIn("fan", svc.errors)

    def test_power_limits_restored_on_mode_change_and_stop(self):
        stock = (55_000_000, 100_000_000)
        sysif = FakeSys(power_limits=stock)
        svc = self._service(sysif=sysif)

        svc.handle({"cmd": "set_power", "mode": "balanced", "enabled": True, "pl1": 35, "pl2": 70})
        self.assertEqual(sysif.limits, (35_000_000, 70_000_000))

        # Güç sınırı kapalı moda geçince stok değer geri gelir
        svc.handle({"cmd": "set_mode", "mode": "silent"})
        self.assertEqual(sysif.limits, stock)

        # Tekrar özel güce geçip stop() çağırınca stok değer geri gelir
        svc.handle({"cmd": "set_mode", "mode": "balanced"})
        self.assertEqual(sysif.limits, (35_000_000, 70_000_000))
        svc.stop()
        self.assertEqual(sysif.limits, stock)

    def test_ac_change_switches_auto_mode(self):
        svc = self._service()
        svc.handle({"cmd": "set_auto_mode", "enabled": True, "ac": "turbo", "battery": "silent"})
        self.assertEqual(svc.cfg["mode"], "turbo")

        self.sys.ac = False
        svc.tick()
        self.assertEqual(svc.cfg["mode"], "silent")
        self.assertEqual(config.load(self.state_path)["mode"], "silent")

        self.sys.ac = True
        svc.tick()
        self.assertEqual(svc.cfg["mode"], "turbo")

    def test_service_works_without_ec(self):
        missing = ec.EC(os.path.join(self.tmp.name, "yok"))
        self.sys.temp = 58
        svc = self._service(dev=missing)
        st = svc.status()
        self.assertFalse(st["ec"])
        self.assertEqual(st["sensors"]["cpu_temp"], 58)
        self.assertIsNone(st["sensors"]["gpu_temp"])
        self.assertIsNone(st["sensors"]["fan1"])

    def test_corrupt_state_moved_to_bozuk(self):
        with open(self.state_path, "w", encoding="utf-8") as f:
            f.write("{bozuk")
        svc = self._service()
        self.assertTrue(os.path.exists(self.state_path + ".bozuk"))
        self.assertEqual(svc.cfg["mode"], "balanced")

    def test_set_gpu_mode_and_validation(self):
        svc = self._service()
        with self.assertRaises(ValueError):
            svc.handle({"cmd": "set_gpu_mode", "mode": "invalid"})
        svc.handle({"cmd": "set_gpu_mode", "mode": "on-demand"})
        self.assertEqual(self.sys.gpu_calls, [])
        self.assertFalse(svc.gpu_reboot)

        st = svc.handle({"cmd": "set_gpu_mode", "mode": "intel"})
        self.assertEqual(self.sys.gpu_calls, ["intel"])
        self.assertEqual(st["gpu"]["mode"], "intel")
        self.assertTrue(st["gpu"]["reboot_required"])

    def test_unix_socket_server_and_client(self):
        svc = self._service()
        server = daemon.Server(self.sock_path, "", svc)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with mock.patch.dict(os.environ, {"SLAYER_HELPER_SOCKET": self.sock_path}):
                st = client.request("status")
                self.assertEqual(st["config"]["mode"], "balanced")

                st = client.request("set_mode", mode="turbo")
                self.assertEqual(st["config"]["mode"], "turbo")

                with self.assertRaises(client.ServiceError):
                    client.request("bilinmeyen_komut")

            # Bozuk JSON gönderimi
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                s.settimeout(5)
                s.connect(self.sock_path)
                s.sendall(b"{bozuk json\n")
                with s.makefile("rb") as f:
                    reply = json.loads(f.readline())
            self.assertFalse(reply["ok"])
            self.assertIn("error", reply)
        finally:
            server.shutdown()
            server.server_close()

    def test_display_parse(self):
        sample = (
            "Screen 0: minimum 320 x 200, current 2560 x 1600, maximum 16384 x 16384\n"
            "HDMI-1 connected 1920x1080+0+0 (normal) 500mm x 300mm\n"
            "   1920x1080    144.00*+  60.00\n"
            "eDP-1 connected primary 2560x1600+0+0 (normal) 344mm x 215mm\n"
            "   2560x1600    180.00*+  60.00 +  60.00  \n"
            "   1920x1200    120.00    60.00\n"
        )
        self.assertEqual(
            display.parse(sample),
            {
                "output": "eDP-1",
                "mode": "2560x1600",
                "current": 180.0,
                "rates": [180.0, 60.0],
            },
        )
        self.assertIsNone(display.parse(""))
        self.assertIsNone(
            display.parse(
                "eDP-1 disconnected (normal)\n"
                "   2560x1600    180.00*+  60.00\n"
            )
        )
        self.assertIsNone(
            display.parse(
                "HDMI-1 connected 1920x1080+0+0\n"
                "   1920x1080    60.00*+\n"
            )
        )
        self.assertIsNone(
            display.parse(
                "eDP-1 connected 2560x1600+0+0\n"
                "   2560x1600    180.00+   60.00\n"
            )
        )


if __name__ == "__main__":
    unittest.main()
