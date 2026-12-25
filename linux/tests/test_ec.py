import os
import tempfile
import unittest

from slayer_helper import ec


class RecordingEC(ec.EC):
    def __init__(self, path):
        super().__init__(path)
        self.writes = []

    def write(self, addr, value):
        self.writes.append((addr, value))
        super().write(addr, value)


class ECTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "ec.bin")
        with open(self.path, "wb") as f:
            f.write(b"\x00" * 0x2000)
        self.dev = RecordingEC(self.path)

    def tearDown(self):
        self.dev.close()
        self.tmp.cleanup()

    def test_missing_device(self):
        missing = ec.EC(os.path.join(self.tmp.name, "yok"))
        self.assertFalse(missing.available)
        with self.assertRaises(OSError):
            missing.read(ec.CPU_TEMP)
        with self.assertRaises(OSError):
            missing.write(ec.PWM_1, 100)

    def test_temperature_fan_rpm_and_fault(self):
        self.dev.write(ec.CPU_TEMP, 68)
        self.assertEqual(self.dev.temperature(ec.CPU_TEMP), 68)
        self.dev.write(ec.CPU_TEMP, 0)
        self.assertIsNone(self.dev.temperature(ec.CPU_TEMP))
        self.dev.write(ec.CPU_TEMP, 126)
        self.assertIsNone(self.dev.temperature(ec.CPU_TEMP))

        self.dev.write(ec.MAIN_FAN_RPM, 0x12)
        self.dev.write(ec.MAIN_FAN_RPM + 1, 0x34)
        self.assertEqual(self.dev.fan_rpm(ec.MAIN_FAN_RPM), 0x1234)

        self.assertFalse(self.dev.fan_fault())
        self.dev.write(ec.AP_OEM, ec.AP_OEM_FAN_ABNORMAL)
        self.assertTrue(self.dev.fan_fault())

    def test_set_pwm_clamps_and_writes_both(self):
        self.dev.set_pwm(5)
        self.assertEqual(self.dev.read(ec.PWM_1), ec.PWM_FLOOR)
        self.assertEqual(self.dev.read(ec.PWM_2), ec.PWM_FLOOR)

        self.dev.set_pwm(250)
        self.assertEqual(self.dev.read(ec.PWM_1), ec.PWM_MAX)
        self.assertEqual(self.dev.read(ec.PWM_2), ec.PWM_MAX)

        self.dev.set_pwm(123)
        self.assertEqual(self.dev.read(ec.PWM_1), 123)
        self.assertEqual(self.dev.read(ec.PWM_2), 123)

    def test_keyboard_brightness_zero_and_black(self):
        # Diğer bitlerin korunduğunu doğrula
        self.dev.write(ec.TRIGGER, 0x03)
        self.dev.write(ec.KBD_STATUS, 0x05 | ec.KBD_APPLY | (3 << ec.KBD_BRIGHTNESS_SHIFT))

        self.dev.set_keyboard([0, 0, 0], 0)
        self.assertEqual(self.dev.read(ec.KBD_RED), 1)
        self.assertEqual(self.dev.read(ec.KBD_RED + 1), 1)
        self.assertEqual(self.dev.read(ec.KBD_RED + 2), 1)
        self.assertEqual(self.dev.read(ec.TRIGGER), 0x03 | ec.TRIGGER_RGB_APPLY)

        status = self.dev.read(ec.KBD_STATUS)
        self.assertEqual(status & ec.KBD_BRIGHTNESS_MASK, 0)
        self.assertTrue(status & ec.KBD_POWER_OFF)
        self.assertFalse(status & ec.KBD_APPLY)
        self.assertEqual(status & 0x05, 0x05)

    def test_keyboard_scaling_and_brightness(self):
        self.dev.write(ec.KBD_STATUS, ec.KBD_POWER_OFF | 0x01)
        self.dev.set_keyboard([255, 128, 0], 4)

        self.assertEqual(self.dev.read(ec.KBD_RED), 50)
        self.assertEqual(self.dev.read(ec.KBD_RED + 1), round(128 * 50 / 255))
        self.assertEqual(self.dev.read(ec.KBD_RED + 2), 0)

        status = self.dev.read(ec.KBD_STATUS)
        self.assertEqual((status & ec.KBD_BRIGHTNESS_MASK) >> ec.KBD_BRIGHTNESS_SHIFT, 4)
        self.assertTrue(status & ec.KBD_APPLY)
        self.assertFalse(status & ec.KBD_POWER_OFF)
        self.assertEqual(status & 0x01, 0x01)

    def test_charge_limit_and_gate(self):
        self.dev.writes.clear()
        self.dev.set_charge_limit(80)
        self.assertEqual(self.dev.read(ec.CHARGE_CTRL), 80)
        self.assertEqual(self.dev.read(ec.CHARGE_GATE), ec.CHARGE_GATE_OPEN)
        self.assertEqual(self.dev.read(ec.CHARGE_STORED), 80)
        self.assertTrue(self.dev.charge_gate_open())
        # Önce eşik, sonra kapı yazılmalı
        addrs = [addr for addr, _ in self.dev.writes]
        self.assertLess(addrs.index(ec.CHARGE_CTRL), addrs.index(ec.CHARGE_GATE))

        self.dev.set_charge_limit(100)
        self.assertEqual(self.dev.read(ec.CHARGE_CTRL), 0)
        self.assertEqual(self.dev.read(ec.CHARGE_GATE), 0)
        self.assertEqual(self.dev.read(ec.CHARGE_STORED), 0)
        self.assertFalse(self.dev.charge_gate_open())


if __name__ == "__main__":
    unittest.main()
