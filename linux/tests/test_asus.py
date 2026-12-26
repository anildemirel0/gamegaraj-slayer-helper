import os
import tempfile
import unittest
from unittest import mock

from slayer_helper import asus, config, curve, daemon, system
from slayer_helper.ec import CPU_TEMP, MAIN_FAN_RPM, SECOND_FAN_RPM
from tests.test_daemon import FakeSys

CURVE = "sys/class/hwmon/hwmon5/"
LED = "sys/class/leds/asus::kbd_backlight/"
LIMIT = "sys/class/power_supply/BAT0/charge_control_end_threshold"


class AsusTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        os.makedirs(os.path.join(self.root, "sys/devices/platform/asus-nb-wmi"))
        self.put("sys/class/hwmon/hwmon4/name", "asus")
        self.put("sys/class/hwmon/hwmon4/fan1_input", "2400")
        self.put("sys/class/hwmon/hwmon4/fan2_input", "2600")
        self.put(CURVE + "name", "asus_custom_fan_curve")
        for fan in (1, 2):
            self.put(f"{CURVE}pwm{fan}_enable", "2")
        self.put(LED + "brightness", "1")
        self.put(LED + "max_brightness", "3")
        self.put(LIMIT, "100")
        self.dev = asus.Asus(self.root)

    def put(self, path, text):
        path = os.path.join(self.root, path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="ascii") as f:
            f.write(text + "\n")

    def get(self, path):
        return system.read_text(os.path.join(self.root, path))

    def service(self):
        return daemon.Service(self.dev, os.path.join(self.root, "config.json"), FakeSys())

    def fan_request(self, enabled, mode="balanced"):
        return {"cmd": "set_fan", "mode": mode, "enabled": enabled,
                "curve": curve.DEFAULT_CURVES[mode]}

    def test_detects_vendor(self):
        self.put("sys/class/dmi/id/sys_vendor", "ASUSTeK COMPUTER INC.")
        self.assertTrue(asus.is_asus(self.root))
        self.put("sys/class/dmi/id/sys_vendor", "GAME GARAJ")
        self.assertFalse(asus.is_asus(self.root))

    def test_safe_curve_reaches_full_speed_by_95(self):
        curves = [*curve.DEFAULT_CURVES.values(), [[93 + i, 0] for i in range(8)]]
        for points in curves:
            safe = asus.safe_curve(points)
            self.assertLessEqual(safe[-1][0], 95)
            self.assertEqual(safe[-1][1], 100)
            curve.validate(safe)

    def test_percent_survives_driver_rounding(self):
        for duty in range(101):
            self.assertEqual(100 * -(-duty * 255 // 100) // 255, duty)

    def test_fan_curve_lifecycle(self):
        service = self.service()
        service.start()
        service.tick()
        self.assertEqual(self.get(CURVE + "pwm1_enable"), "2")

        service.handle(self.fan_request(True))
        for fan in (1, 2):
            self.assertEqual(self.get(f"{CURVE}pwm{fan}_enable"), "1")
            self.assertEqual(self.get(f"{CURVE}pwm{fan}_auto_point1_temp"), "48")
            self.assertEqual(self.get(f"{CURVE}pwm{fan}_auto_point8_pwm"), "255")
        self.assertTrue(service.status()["fan_active"])

        self.put(CURVE + "pwm1_enable", "2")  # Fn tuşuyla mod değişti
        service.tick(sensors=False)
        self.assertEqual(self.get(CURVE + "pwm1_enable"), "1")

        service.handle({"cmd": "set_mode", "mode": "silent"})
        self.assertEqual(self.get(CURVE + "pwm1_enable"), "2")
        self.assertFalse(service.status()["fan_active"])

    def test_curve_applied_at_boot_and_released_on_stop(self):
        cfg = config.defaults()
        cfg["modes"]["balanced"]["fan_enabled"] = True
        config.save(os.path.join(self.root, "config.json"), cfg)
        service = self.service()
        service.start()
        service.tick(sensors=False)
        self.assertEqual(self.get(CURVE + "pwm2_enable"), "1")
        service.stop()
        self.assertEqual(self.get(CURVE + "pwm2_enable"), "2")

    def test_failed_curve_releases_all_fans(self):
        real = asus.write

        def fail(path, value):
            if path.endswith("pwm2_enable") and value == "1":
                raise OSError("reddedildi")
            real(path, value)

        with mock.patch.object(asus, "write", fail):
            service = self.service()
            service.tick()
            service.handle(self.fan_request(True))
            for _ in range(10):
                service.tick(sensors=False)
        self.assertEqual(self.get(CURVE + "pwm1_enable"), "2")
        self.assertIn("fan", service.errors)
        self.assertEqual(service.fan_failures, daemon.MAX_FAN_FAILURES)

    def test_sensors_and_caps(self):
        service = self.service()
        service.tick()
        self.assertEqual(service.sensors["cpu_temp"], 45)  # FakeSys: işlemci sensörü
        self.assertEqual((service.sensors["fan1"], service.sensors["fan2"]), (2400, 2600))
        self.assertIsNone(self.dev.temperature(CPU_TEMP))
        self.assertEqual(self.dev.fan_rpm(MAIN_FAN_RPM), 2400)
        self.assertEqual(self.dev.fan_rpm(SECOND_FAN_RPM), 2600)
        caps = service.status()["caps"]
        self.assertTrue(caps["fan_curve"] and caps["keyboard"] and caps["charge"])
        self.assertFalse(caps["keyboard_color"] or caps["fn_lock"])
        self.assertEqual(service.status()["errors"], {})

    def test_keyboard(self):
        service = self.service()
        service.tick()
        request = {"cmd": "set_keyboard", "color": [255, 0, 10], "brightness": 4}
        service.handle(request)
        self.assertEqual(self.get(LED + "brightness"), "3")
        self.assertIsNone(self.get(LED + "kbd_rgb_mode"))
        self.put(LED + "kbd_rgb_mode", "")
        service.handle({**request, "brightness": 1})
        self.assertEqual(self.get(LED + "brightness"), "1")
        self.assertEqual(self.get(LED + "kbd_rgb_mode"), "1 0 255 0 10 0")
        service.handle({"cmd": "set_keyboard_idle", "idle": True})
        self.assertEqual(self.get(LED + "brightness"), "0")
        service.handle({"cmd": "set_keyboard_idle", "idle": False})
        self.assertEqual(self.get(LED + "brightness"), "1")

    def test_charge_limit(self):
        service = self.service()
        service.tick()
        service.handle({"cmd": "set_charge_limit", "limit": 80})
        self.assertEqual(self.get(LIMIT), "80")
        service.handle({"cmd": "set_charge_full", "enabled": True})
        self.assertEqual(self.get(LIMIT), "100")
        self.put(LIMIT, "100")
        restarted = self.service()
        restarted.tick()
        self.assertEqual(self.get(LIMIT), "80")

    def test_model_without_features(self):
        service = daemon.Service(asus.Asus(self.root + "/bos"), self.root + "/c.json", FakeSys())
        os.makedirs(self.root + "/bos/sys/devices/platform/asus-nb-wmi")
        service.start()
        service.tick()
        service.handle(self.fan_request(True))
        service.handle({"cmd": "set_charge_limit", "limit": 60})
        self.assertEqual(service.errors, {})
        self.assertFalse(any(service.status()["caps"].values()))

    def test_device_choice(self):
        with mock.patch.object(asus, "is_asus", return_value=True):
            with mock.patch.object(system, "ec_present", return_value=False):
                self.assertIsInstance(daemon.pick_device("/yok"), asus.Asus)
            with mock.patch.object(system, "ec_present", return_value=True):
                self.assertFalse(daemon.pick_device("/yok").native_curve)

    def test_amd_boost(self):
        self.put("cpufreq/boost", "1")
        with mock.patch.multiple(system, NO_TURBO=self.root + "/yok",
                                 CPUFREQ=self.root + "/cpufreq"):
            system.set_boost(False)
            self.assertEqual(self.get("cpufreq/boost"), "0")
            system.set_boost(True)
            self.assertEqual(self.get("cpufreq/boost"), "1")


if __name__ == "__main__":
    unittest.main()
