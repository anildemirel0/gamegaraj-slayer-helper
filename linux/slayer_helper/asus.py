"""ASUS bilgisayarlar: çekirdeğin asus-wmi sürücüsü üzerinden, ec.EC ile aynı arayüz.

Fan eğrisini servis değil bilgisayarın kendisi yürütür (native_curve): eğri bir kez
yazılır, servis kapansa da sıcaklığa göre çalışmayı sürdürür.
"""

import glob
import os

from .ec import SECOND_FAN_RPM
from .system import read_int, read_text, write

CRITICAL_TEMP = 95


def is_asus(root="/"):
    vendor = read_text(os.path.join(root, "sys/class/dmi/id/sys_vendor")) or ""
    return vendor.upper().startswith("ASUS")


def safe_curve(points):
    """Eğriyi en geç 95 derecede %100'e ulaşacak biçimde sınırlar."""
    last = len(points) - 1
    result = [[min(temp, CRITICAL_TEMP - (last - i)), duty]
              for i, (temp, duty) in enumerate(points)]
    result[-1][1] = 100
    return result


class Asus:
    native_curve = True

    def __init__(self, root="/"):
        self.root = root

    def _find(self, pattern):
        return sorted(glob.glob(os.path.join(self.root, pattern)))

    def _hwmon(self, name):
        for path in self._find("sys/class/hwmon/hwmon*/name"):
            if read_text(path) == name:
                return os.path.dirname(path)
        return None

    @property
    def available(self):
        return bool(self._find("sys/devices/platform/asus-nb-wmi"))

    @property
    def caps(self):
        led = self._led()
        return {
            "fan_curve": bool(self._curve_enables()),
            "hysteresis": False,
            "keyboard": led is not None,
            "keyboard_color": led is not None and os.path.exists(led + "/kbd_rgb_mode"),
            "charge": bool(self._thresholds()),
            "fn_lock": False,
        }

    def close(self):
        pass

    # --- sensörler ---

    def temperature(self, _addr):
        return None  # servis işlemcinin kendi sensörünü okur

    def fan_rpm(self, addr):
        base = self._hwmon("asus")
        number = 2 if addr == SECOND_FAN_RPM else 1
        return None if base is None else read_int(f"{base}/fan{number}_input")

    # --- fan eğrisi ---

    def _curve_enables(self):
        base = self._hwmon("asus_custom_fan_curve")
        return [] if base is None else sorted(glob.glob(base + "/pwm[1-3]_enable"))

    def curve_active(self):
        """Mod değişince sürücü eğriyi kapatır; servis bunu izleyip yeniden yazar."""
        enables = self._curve_enables()
        return bool(enables) and all(read_int(path) == 1 for path in enables)

    def set_curve(self, points):
        enables = self._curve_enables()
        if not enables:
            raise OSError("Bu ASUS modelinde özel fan eğrisi yok")
        try:
            for enable in enables:
                base = enable.removesuffix("_enable")
                for i, (temp, duty) in enumerate(safe_curve(points), 1):
                    write(f"{base}_auto_point{i}_temp", str(temp))
                    # Sürücü 0..255'i yüzdeye aşağı yuvarlayarak çevirir.
                    write(f"{base}_auto_point{i}_pwm", str(-(-duty * 255 // 100)))
                write(enable, "1")
        except OSError:
            self.release_fan()  # fanların yarısı özel eğride kalmasın
            raise

    def release_fan(self):
        for enable in self._curve_enables():
            write(enable, "2")

    # --- klavye ---

    def _led(self):
        return next(iter(self._find("sys/class/leds/asus::kbd_backlight*")), None)

    def set_keyboard(self, rgb, brightness):
        """rgb: 0..255 üçlüsü, brightness: 0..4 (0 = kapalı)."""
        led = self._led()
        if led is None:
            raise OSError("Klavye ışığı bulunamadı")
        if os.path.exists(led + "/kbd_rgb_mode"):
            write(led + "/kbd_rgb_mode", "1 0 {} {} {} 0".format(*rgb))  # kaydet, sabit renk
        top = read_int(led + "/max_brightness") or 3
        write(led + "/brightness", str(-(-brightness * top // 4)))

    def keyboard_off(self):
        led = self._led()
        before = read_int(led + "/brightness") if led else None
        if before is None:
            raise OSError("Klavye ışığı okunamadı")
        write(led + "/brightness", "0")
        return before

    def keyboard_restore(self, before):
        write(self._led() + "/brightness", str(before))

    def fn_lock(self):
        return None

    # --- şarj sınırı ---

    def _thresholds(self):
        return self._find("sys/class/power_supply/*/charge_control_end_threshold")

    def charge_gate_open(self):
        return True  # sınır açılışta ve uykudan dönünce zaten yeniden yazılıyor

    def set_charge_limit(self, limit):
        paths = self._thresholds()
        if not paths:
            raise OSError("Bu ASUS modelinde şarj sınırı yok")
        for path in paths:
            write(path, str(min(limit, 100)))
