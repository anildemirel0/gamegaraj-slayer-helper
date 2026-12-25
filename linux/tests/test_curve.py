import copy
import unittest

from slayer_helper import curve


class CurveTest(unittest.TestCase):
    def test_default_curves_valid(self):
        for name, points in curve.DEFAULT_CURVES.items():
            with self.subTest(mode=name):
                validated = curve.validate(points)
                self.assertEqual(validated, points)
                self.assertEqual(len(validated), curve.POINTS)

    def test_validate_rejects_bad_length_and_shape(self):
        base = copy.deepcopy(curve.DEFAULT_CURVES["balanced"])
        with self.assertRaises(ValueError):
            curve.validate(base[:-1])
        with self.assertRaises(ValueError):
            curve.validate(base + [[95, 100]])
        with self.assertRaises(ValueError):
            curve.validate("bozuk")
        bad = copy.deepcopy(base)
        bad[0] = [48]
        with self.assertRaises(ValueError):
            curve.validate(bad)

    def test_validate_rejects_non_int_including_bool_and_float(self):
        base = copy.deepcopy(curve.DEFAULT_CURVES["balanced"])
        for val in (True, False, 50.0, "50"):
            bad_temp = copy.deepcopy(base)
            bad_temp[1][0] = val
            with self.assertRaises(ValueError):
                curve.validate(bad_temp)

            bad_duty = copy.deepcopy(base)
            bad_duty[1][1] = val
            with self.assertRaises(ValueError):
                curve.validate(bad_duty)

    def test_validate_bounds_and_monotonicity(self):
        base = copy.deepcopy(curve.DEFAULT_CURVES["balanced"])
        # Aralık dışı sıcaklık ve hız
        for temp in (curve.TEMP_MIN - 1, curve.TEMP_MAX + 1):
            bad = copy.deepcopy(base)
            idx = 0 if temp < curve.TEMP_MIN else -1
            bad[idx][0] = temp
            with self.assertRaises(ValueError):
                curve.validate(bad)
        for duty in (-1, 101):
            bad = copy.deepcopy(base)
            idx = 0 if duty < 0 else -1
            bad[idx][1] = duty
            with self.assertRaises(ValueError):
                curve.validate(bad)

        # Eşit sıcaklık reddedilir
        eq_temp = copy.deepcopy(base)
        eq_temp[2][0] = eq_temp[1][0]
        with self.assertRaises(ValueError):
            curve.validate(eq_temp)

        # Azalan sıcaklık reddedilir
        dec_temp = copy.deepcopy(base)
        dec_temp[2][0] = dec_temp[1][0] - 1
        with self.assertRaises(ValueError):
            curve.validate(dec_temp)

        # Azalan hız reddedilir
        dec_duty = copy.deepcopy(base)
        dec_duty[2][1] = dec_duty[1][1] - 1
        with self.assertRaises(ValueError):
            curve.validate(dec_duty)

        # Eşit hız kabul edilir
        eq_duty = copy.deepcopy(base)
        eq_duty[2][1] = eq_duty[1][1]
        self.assertEqual(curve.validate(eq_duty), eq_duty)

    def test_validate_accepts_tuples_and_returns_lists(self):
        pts = [tuple(p) for p in curve.DEFAULT_CURVES["silent"]]
        result = curve.validate(pts)
        self.assertTrue(all(type(p) is list for p in result))

    def test_interpolate(self):
        pts = [[40, 10], [50, 30], [60, 50], [70, 70], [80, 80], [85, 85], [90, 90], [95, 100]]
        self.assertEqual(curve.interpolate(pts, 30), 10)
        self.assertEqual(curve.interpolate(pts, 40), 10)
        self.assertEqual(curve.interpolate(pts, 45), 20)
        self.assertEqual(curve.interpolate(pts, 95), 100)
        self.assertEqual(curve.interpolate(pts, 100), 100)

    def test_runner_hysteresis(self):
        pts = [[40, 0], [50, 20], [60, 40], [70, 60], [80, 80], [85, 85], [90, 90], [94, 95]]
        runner = curve.CurveRunner(pts, hysteresis=3)
        self.assertEqual(runner.duty(60), 40)
        # Histerezis eşiği (3 C) altındaki değişimler sabit kalır
        self.assertEqual(runner.duty(62), 40)
        self.assertEqual(runner.duty(58), 40)
        # Eşik ve üstü değişim yeni değere geçer
        self.assertEqual(runner.duty(63), 46)
        # Aşağı yönde eşik altı sabit, eşik üstü güncellenir
        self.assertEqual(runner.duty(61), 46)
        self.assertEqual(runner.duty(59), 38)

    def test_runner_critical_temp_forces_100(self):
        pts = [[40, 0], [50, 5], [60, 10], [70, 15], [80, 20], [85, 25], [90, 30], [94, 40]]
        runner = curve.CurveRunner(pts, hysteresis=5)
        self.assertEqual(runner.duty(94), 40)
        # 95 C'de histerezis 5 olsa bile doğrudan %100
        self.assertEqual(runner.duty(95), 100)
        self.assertEqual(runner.duty(99), 100)
        # Soğuduktan sonra histerezis aşıldığında eğriye döner
        self.assertEqual(runner.duty(90), 30)


if __name__ == "__main__":
    unittest.main()
