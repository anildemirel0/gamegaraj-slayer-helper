import csv
import os
import tempfile
import unittest

from slayer_helper import thermal


def _status(cpu=62, gpu=55, fan1=2100, fan2=2200, duty=40, mode="turbo", name="Turbo"):
    return {
        "sensors": {"cpu_temp": cpu, "gpu_temp": gpu, "fan1": fan1, "fan2": fan2},
        "duty": duty,
        "config": {"mode": mode, "modes": {mode: {"name": name}}},
    }


class ThermalLogTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.log = thermal.ThermalLog(self.tmp.name)

    def tearDown(self):
        self.log.stop()
        self.tmp.cleanup()

    def test_no_gtk_imported(self):
        self.assertNotIn("gi", thermal.__dict__)
        self.assertNotIn("Gtk", thermal.__dict__)

    def test_record_sample_event_and_load(self):
        self.assertFalse(self.log.recording)
        self.assertEqual(self.log.elapsed(), 0.0)
        self.assertTrue(self.log.start())
        self.assertTrue(self.log.recording)
        path = self.log.current_file
        self.assertTrue(os.path.isfile(path))

        self.log.sample(_status(cpu=65, gpu=58, fan1=2400, fan2=2500, duty=42))
        self.log.sample(_status(cpu=None, gpu=50, fan1=0, fan2=None, duty=0))
        self.log.event(_status(mode="silent", name="Sessiz"), "Mod, değişti\nhemen")
        self.log.stop()
        self.assertFalse(self.log.recording)
        self.assertEqual(self.log.current_file, "")

        with open(path, encoding="utf-8", newline="") as f:
            header = next(csv.reader(f))
        self.assertEqual(header, thermal.HEADER)

        rows = self.log.load(path)
        self.assertEqual(len(rows), 4)
        self.assertEqual(rows[0]["event"], "start")
        self.assertEqual(rows[1]["cpu"], 65.0)
        self.assertEqual(rows[1]["gpu"], 58.0)
        self.assertEqual(rows[1]["cpu_rpm"], 2400)
        self.assertEqual(rows[1]["gpu_rpm"], 2500)
        self.assertEqual(rows[1]["duty"], 42)
        self.assertEqual(rows[1]["pwm"], 84)
        self.assertEqual(rows[1]["mode"], "Turbo")
        self.assertIsNone(rows[2]["cpu"])
        self.assertEqual(rows[2]["cpu_rpm"], 0)
        self.assertEqual(rows[2]["pwm"], 30)  # servis eğri %0 olsa da en az 30 yazar
        self.assertEqual(rows[3]["mode"], "Sessiz")
        self.assertEqual(rows[3]["event"], "Mod, değişti hemen")

    def test_keep_30_sessions_and_preserve_unrelated_files(self):
        unrelated = [
            os.path.join(self.tmp.name, "notes.txt"),
            os.path.join(self.tmp.name, "other.csv"),
        ]
        for path in unrelated:
            with open(path, "w", encoding="utf-8") as f:
                f.write("sakla")

        created = []
        for i in range(35):
            path = os.path.join(self.tmp.name, f"thermal_20260101_{i:06d}.csv")
            with open(path, "w", encoding="utf-8", newline="") as f:
                csv.writer(f).writerow(thermal.HEADER)
            os.utime(path, (1000 + i, 1000 + i))
            created.append(path)

        self.assertTrue(self.log.start())
        self.log.stop()

        sessions = self.log.sessions()
        self.assertEqual(len(sessions), thermal.KEEP_SESSIONS)
        for old in created[:6]:
            self.assertFalse(os.path.exists(old))
        for kept in created[6:]:
            self.assertTrue(os.path.exists(kept))
        for path in unrelated:
            self.assertTrue(os.path.exists(path))

    def test_corrupt_rows_skipped(self):
        path = os.path.join(self.tmp.name, "thermal_bad.csv")
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(",".join(thermal.HEADER) + "\n")
            f.write("12:00:00,5,60,55,2000,2100,80,40,Dengeli,\n")
            f.write("eksik,satir,123\n")
            f.write("\n")
            f.write("12:00:10,bozuk,61,56,2000,2100,80,40,Dengeli,\n")
            f.write("12:00:15,15,63,57,2200,2300,90,45,Turbo,olay\n")

        rows = self.log.load(path)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["elapsed"], 5)
        self.assertEqual(rows[1]["elapsed"], 15)
        self.assertEqual(rows[1]["event"], "olay")

    def test_missing_folder_and_file(self):
        missing = thermal.ThermalLog(os.path.join(self.tmp.name, "yok"))
        self.assertEqual(missing.sessions(), [])
        self.assertEqual(missing.load(os.path.join(self.tmp.name, "yok.csv")), [])


if __name__ == "__main__":
    unittest.main()
