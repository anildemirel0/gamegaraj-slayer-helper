import ast
import os
import re
import unittest

from slayer_helper import client, config, i18n

ROOT = os.path.dirname(i18n.__file__)
LETTERS = re.compile("[çğıöşüÇĞİÖŞÜ]")
UI = ("gui", "fans", "extra", "desktop", "report", "overlay", "client", "__main__")


class I18nTests(unittest.TestCase):
    def test_every_entry_is_english(self):
        for key, value in i18n.EN.items():
            self.assertNotRegex(value, LETTERS, key)
            self.assertEqual(key.count("{}"), value.count("{}"), key)

    def test_templates_and_nested_names(self):
        self.assertEqual(i18n.english("Şarj sınırı 40 ile 100 arasında olmalı"),
                         "Charge limit must be between 40 and 100")
        self.assertEqual(i18n.english("Pil Sağlığı: %77"), "Battery Health: 77%")
        self.assertEqual(i18n.english("bilinmeyen metin"), "bilinmeyen metin")

    def test_localize_keeps_custom_names(self):
        modes = {m: {"name": n} for m, n in config.MODES.items()}
        modes["custom1"] = {"name": "Sessiz"}
        status = {"config": {"modes": modes}, "errors": {"ec": "EC aygıtı yok"}}
        old, client._ = client._, i18n.english
        self.addCleanup(setattr, client, "_", old)
        client.localize(status)
        self.assertEqual(modes["silent"]["name"], "Silent")
        self.assertEqual(modes["custom1"]["name"], "Sessiz")
        self.assertEqual(status["errors"]["ec"], "EC device not found")

    def test_no_untranslated_interface_text(self):
        """Türkçe harfli her arayüz metni `_()` içinde ve sözlükte olmalı."""
        for name in UI:
            with open(os.path.join(ROOT, name + ".py"), encoding="utf-8") as f:
                tree = ast.parse(f.read())
            done = set()
            for node in ast.walk(tree):
                if (isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef)) and node.body
                        and isinstance(node.body[0], ast.Expr)):
                    done.add(id(node.body[0].value))
                if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "_":
                    done |= {id(n) for n in ast.walk(node)}
            for node in ast.walk(tree):
                if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                        and id(node) not in done and LETTERS.search(node.value)):
                    known = node.value in i18n.EN or "Comment[tr]=" in node.value
                    self.assertTrue(known, f"{name}.py:{node.lineno}: {node.value}")


if __name__ == "__main__":
    unittest.main()
