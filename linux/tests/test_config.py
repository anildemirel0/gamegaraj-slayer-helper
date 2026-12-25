import json
import os
import tempfile
import unittest

from slayer_helper import config


class ConfigTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "config.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_save_and_load_round_trip(self):
        cfg = config.defaults()
        cfg["mode"] = "turbo"
        cfg["charge_limit"] = 80
        cfg["keyboard"] = {"color": [12, 34, 56], "brightness": 4, "managed": True}
        cfg["auto_mode"] = {"enabled": True, "ac": "turbo", "battery": "silent"}
        cfg["modes"]["turbo"]["power_enabled"] = True
        cfg["modes"]["turbo"]["pl1"] = 65
        cfg["modes"]["turbo"]["pl2"] = 120

        config.save(self.path, cfg)
        self.assertFalse(os.path.exists(self.path + ".tmp"))
        loaded = config.load(self.path)
        self.assertEqual(loaded, cfg)

    def test_load_missing_returns_none(self):
        self.assertIsNone(config.load(os.path.join(self.tmp.name, "yok.json")))

    def test_load_corrupt_json_raises(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("{bozuk json")
        with self.assertRaises(ValueError):
            config.load(self.path)

    def test_load_missing_key_raises(self):
        cfg = config.defaults()
        del cfg["charge_limit"]
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(cfg, f)
        with self.assertRaises(ValueError):
            config.load(self.path)

    def test_load_wrong_root_type_raises(self):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(["liste"], f)
        with self.assertRaises(ValueError):
            config.load(self.path)

    def test_bool_is_not_int(self):
        with self.assertRaises(ValueError):
            config.integer(True, 0, 10, "test")
        with self.assertRaises(ValueError):
            config.integer(False, 0, 10, "test")
        with self.assertRaises(ValueError):
            config.charge_limit(True)
        with self.assertRaises(ValueError):
            config.color([True, 0, 0])
        with self.assertRaises(ValueError):
            config.power(True, 50)
        with self.assertRaises(ValueError):
            config.power(30, True)

        cfg = config.defaults()
        cfg["keyboard"]["brightness"] = True
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(cfg, f)
        with self.assertRaises(ValueError):
            config.load(self.path)

    def test_int_is_not_bool(self):
        with self.assertRaises(ValueError):
            config.boolean(1, "bayrak")
        with self.assertRaises(ValueError):
            config.boolean(0, "bayrak")

    def test_first_version_file_still_loads(self):
        cfg = config.defaults()
        old = {k: cfg[k] for k in ("mode", "auto_mode", "keyboard")}
        old["charge_limit"] = 80
        old["modes"] = {
            name: {k: item[k] for k in ("fan_enabled", "curve", "power_enabled", "pl1", "pl2")}
            for name, item in cfg["modes"].items()}
        merged = config._merge(old)
        self.assertEqual(merged, {**cfg, "charge_limit": 80})

    def test_out_of_range_values(self):
        with self.assertRaises(ValueError):
            config.charge_limit(39)
        with self.assertRaises(ValueError):
            config.charge_limit(101)
        with self.assertRaises(ValueError):
            config.color([-1, 0, 0])
        with self.assertRaises(ValueError):
            config.color([0, 256, 0])
        with self.assertRaises(ValueError):
            config.color([0, 0])
        with self.assertRaises(ValueError):
            config.power(config.POWER_MIN - 1, 50)
        with self.assertRaises(ValueError):
            config.power(50, config.POWER_MAX + 1)
        with self.assertRaises(ValueError):
            config.power(80, 60)
        with self.assertRaises(ValueError):
            config.mode_name("extreme", config.defaults())

        cfg = config.defaults()
        cfg["charge_limit"] = 30
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(cfg, f)
        with self.assertRaises(ValueError):
            config.load(self.path)


if __name__ == "__main__":
    unittest.main()
