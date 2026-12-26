import json
import os
import tempfile
import unittest
from unittest import mock

from slayer_helper import desktop


class PrefsTest(unittest.TestCase):
    def _load(self, raw):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "settings.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(raw, f)
            with mock.patch.object(desktop, "PATH", path):
                return desktop.load()

    def test_invalid_values_fall_back(self):
        prefs = self._load({"overlay_corner": "orta", "fnf5": "yok", "topmost": "evet",
                            "mode_commands": {"turbo": "echo 1", "silent": 5}})
        self.assertEqual(prefs["overlay_corner"], "top-left")
        self.assertEqual(prefs["fnf5"], "touchpad")
        self.assertIs(prefs["topmost"], False)
        self.assertEqual(prefs["mode_commands"], {"turbo": "echo 1"})

    def test_defaults_are_not_shared(self):
        self._load({})["mode_commands"]["turbo"] = "echo"
        self.assertEqual(desktop.DEFAULTS["mode_commands"], {})

    def test_blank_command_is_ignored(self):
        with mock.patch.object(desktop.subprocess, "Popen") as popen:
            desktop.run_command("  ")
            popen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
