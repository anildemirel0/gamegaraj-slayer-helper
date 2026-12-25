"""Termal kayıt: sıcaklık, fan devri ve PWM oranını CSV dosyasına yazar (GTK'sız)."""

import csv
import os
import threading
import time
from datetime import datetime

DEFAULT_FOLDER = os.path.expanduser("~/.local/share/slayer-helper/thermal")
KEEP_SESSIONS = 30
HEADER = ["time", "elapsed_s", "cpu_c", "gpu_c", "cpu_rpm", "gpu_rpm",
          "pwm", "duty_pct", "mode", "event"]


def _mode_name(status):
    if not status:
        return ""
    cfg = status.get("config") or {}
    mode_id = cfg.get("mode", "")
    return (cfg.get("modes") or {}).get(mode_id, {}).get("name", mode_id)


def _parse_float(value):
    text = (value or "").strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _parse_int(value):
    text = (value or "").strip()
    if not text:
        return 0
    try:
        return int(text)
    except ValueError:
        return 0


def _num_str(value):
    if value is None:
        return ""
    if isinstance(value, float):
        return f"{round(value, 1):g}"
    return str(value)


def _rpm_str(value):
    if value is None or value <= 0:
        return ""
    return str(int(value))


def format_elapsed(seconds):
    total = max(0, int(seconds))
    return f"{total // 60:02d}:{total % 60:02d}"


class ThermalLog:
    """Seçilen klasörde thermal_*.csv oturumlarını yönetir."""

    def __init__(self, folder=None):
        self.folder = folder or DEFAULT_FOLDER
        self._lock = threading.Lock()
        self._file = None
        self._writer = None
        self._current_file = ""
        self._started = None

    @property
    def recording(self):
        with self._lock:
            return self._file is not None

    @property
    def current_file(self):
        with self._lock:
            return self._current_file

    def elapsed(self):
        with self._lock:
            if self._started is None:
                return 0.0
            return max(0.0, time.monotonic() - self._started)

    def _new_path(self):
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        base = os.path.join(self.folder, f"thermal_{stamp}")
        path = base + ".csv"
        index = 1
        while os.path.exists(path):
            path = f"{base}_{index}.csv"
            index += 1
        return path

    def start(self):
        with self._lock:
            if self._file is not None:
                return True
            try:
                os.makedirs(self.folder, exist_ok=True)
                path = self._new_path()
                f = open(path, "w", encoding="utf-8", newline="")
                writer = csv.writer(f)
                writer.writerow(HEADER)
                writer.writerow([datetime.now().strftime("%H:%M:%S"), "0",
                                 "", "", "", "", "", "", "", "start"])
                f.flush()
                self._file = f
                self._writer = writer
                self._current_file = path
                self._started = time.monotonic()
            except OSError:
                self._close_unlocked()
                return False
            self._prune_unlocked()
            return True

    def stop(self):
        with self._lock:
            self._close_unlocked()

    def _close_unlocked(self):
        if self._file is not None:
            try:
                self._file.close()
            except OSError:
                pass
        self._file = None
        self._writer = None
        self._current_file = ""
        self._started = None

    def sample(self, status):
        if not status:
            return
        with self._lock:
            if self._file is None or self._writer is None:
                return
            sensors = status.get("sensors") or {}
            duty = status.get("duty")
            pwm = max(30, duty * 2) if duty is not None else None
            elapsed = int(max(0.0, time.monotonic() - self._started))
            row = [
                datetime.now().strftime("%H:%M:%S"),
                str(elapsed),
                _num_str(sensors.get("cpu_temp")),
                _num_str(sensors.get("gpu_temp")),
                _rpm_str(sensors.get("fan1")),
                _rpm_str(sensors.get("fan2")),
                "" if pwm is None else str(int(pwm)),
                "" if duty is None else str(int(duty)),
                _mode_name(status),
                "",
            ]
            try:
                self._writer.writerow(row)
                self._file.flush()
            except OSError:
                pass

    def event(self, status, text):
        clean = str(text).replace("\r", " ").replace("\n", " ").strip()
        with self._lock:
            if self._file is None or self._writer is None:
                return
            elapsed = int(max(0.0, time.monotonic() - self._started))
            row = [
                datetime.now().strftime("%H:%M:%S"),
                str(elapsed),
                "", "", "", "", "", "",
                _mode_name(status),
                clean,
            ]
            try:
                self._writer.writerow(row)
                self._file.flush()
            except OSError:
                pass

    def _session_files(self):
        if not os.path.isdir(self.folder):
            return []
        paths = []
        try:
            for name in os.listdir(self.folder):
                if name.startswith("thermal_") and name.endswith(".csv"):
                    full = os.path.join(self.folder, name)
                    if os.path.isfile(full):
                        paths.append(full)
        except OSError:
            return []
        paths.sort(key=lambda p: (os.path.getmtime(p), os.path.basename(p)), reverse=True)
        return paths

    def _prune_unlocked(self):
        for path in self._session_files()[KEEP_SESSIONS:]:
            if path == self._current_file:
                continue
            try:
                os.unlink(path)
            except OSError:
                pass

    def sessions(self):
        return self._session_files()

    def load(self, path):
        rows = []
        if not path or not os.path.isfile(path):
            return rows
        try:
            with open(path, "r", encoding="utf-8", newline="") as f:
                reader = csv.reader(f)
                header = next(reader, None)
                if header is None:
                    return rows
                for parts in reader:
                    if len(parts) < 9:
                        continue
                    try:
                        elapsed = int(parts[1].strip())
                    except ValueError:
                        continue
                    rows.append({
                        "time": parts[0].strip(),
                        "elapsed": elapsed,
                        "cpu": _parse_float(parts[2]),
                        "gpu": _parse_float(parts[3]),
                        "cpu_rpm": _parse_int(parts[4]),
                        "gpu_rpm": _parse_int(parts[5]),
                        "pwm": _parse_int(parts[6]),
                        "duty": _parse_int(parts[7]),
                        "mode": parts[8].strip(),
                        "event": parts[9].strip() if len(parts) > 9 else "",
                    })
        except (OSError, csv.Error):
            return rows
        return rows
