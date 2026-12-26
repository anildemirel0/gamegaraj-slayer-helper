import os
import tempfile
import unittest
from unittest import mock

from slayer_helper import daemon, ec, system
from tests.test_daemon import FakeSys


class VirtualMachine(FakeSys):
    """Uniwill denetleyicisi, NVIDIA ve performans profili olmayan bilgisayar."""

    def __init__(self):
        super().__init__(power_limits=None)
        self.gpu = None

    def ec_present(self):
        return False

    def gpu_switchable(self):
        return False

    def power_profiles(self):
        return ["balanced", "power-saver"]

    def set_power_profile(self, profile):
        if profile not in self.power_profiles():
            raise RuntimeError(f"unavailable profile '{profile}'")
        super().set_power_profile(profile)


class SystemTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name

    def supply(self, name, **files):
        os.makedirs(os.path.join(self.dir, name))
        for key, value in files.items():
            with open(os.path.join(self.dir, name, key), "w", encoding="ascii") as f:
                f.write(value + "\n")

    def test_missing_hardware_is_not_an_error(self):
        fake = VirtualMachine()
        service = daemon.Service(ec.EC(self.dir + "/yok"), self.dir + "/config.json", fake)
        service.start()
        for mode in ("turbo", "silent", "balanced", "turbo"):
            service.handle({"cmd": "set_mode", "mode": mode})
        service.tick()
        status = service.status()
        self.assertEqual(status["errors"], {})
        self.assertEqual(fake.profile, "balanced")
        self.assertEqual(status["config"]["mode"], "turbo")
        self.assertFalse(status["ec_present"])
        self.assertFalse(status["gpu"]["switchable"])

    def test_power_supply_names(self):
        self.supply("ADP1", type="Mains", online="0")
        self.supply("hidpp_battery_0", type="Battery", scope="Device", capacity="10")
        self.supply("BAT1", type="Battery", status="Discharging", capacity="64")
        with mock.patch.object(system, "POWER_SUPPLY", self.dir):
            self.assertFalse(system.on_ac())
            self.assertEqual(system.battery()["percent"], 64)

    def test_no_battery_means_ac(self):
        with mock.patch.object(system, "POWER_SUPPLY", self.dir):
            self.assertTrue(system.on_ac())
            self.assertIsNone(system.battery()["percent"])

    def test_battery_without_adapter(self):
        self.supply("BAT0", type="Battery", status="Discharging")
        with mock.patch.object(system, "POWER_SUPPLY", self.dir):
            self.assertFalse(system.on_ac())

    def test_profile_list(self):
        text = "* performance:\n    CpuDriver:\tintel_pstate\n\n  power-saver:\n    PlatformDriver:\tx"
        with mock.patch.object(system, "run", return_value=text):
            self.assertEqual(system.power_profiles(), ["performance", "power-saver"])

    def test_nvidia_service_not_installed(self):
        error = RuntimeError("systemctl: Unit nvidia-persistenced.service not loaded.")
        with mock.patch.object(system, "run", side_effect=error):
            system.set_nvidia_service(False)
        with mock.patch.object(system, "run", side_effect=RuntimeError("denied")):
            with self.assertRaises(RuntimeError):
                system.set_nvidia_service(False)

    def test_amd_boost(self):
        os.makedirs(os.path.join(self.dir, "cpufreq"))
        path = os.path.join(self.dir, "cpufreq", "boost")
        with open(path, "w", encoding="ascii") as f:
            f.write("1\n")
        with mock.patch.multiple(system, NO_TURBO=self.dir + "/yok", CPUFREQ=self.dir + "/cpufreq"):
            system.set_boost(False)
            self.assertEqual(system.read_text(path), "0")
            system.set_boost(True)
            self.assertEqual(system.read_text(path), "1")


if __name__ == "__main__":
    unittest.main()
