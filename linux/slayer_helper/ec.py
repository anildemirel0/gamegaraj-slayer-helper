"""EC erişimi (/dev/slayer_ec) ve onun üzerindeki klavye, şarj ve sensör işlemleri."""

import os
import threading

DEVICE = "/dev/slayer_ec"

CPU_TEMP = 0x043E
GPU_TEMP = 0x044F
MAIN_FAN_RPM = 0x0464
SECOND_FAN_RPM = 0x046C
AP_OEM = 0x0741
AP_OEM_FAN_ABNORMAL = 1 << 5
TRIGGER = 0x0767
TRIGGER_RGB_APPLY = 1 << 5
KBD_RED = 0x0769
KBD_STATUS = 0x078C
KBD_BRIGHTNESS_MASK = 0xE0
KBD_BRIGHTNESS_SHIFT = 5
KBD_APPLY = 1 << 4
KBD_POWER_OFF = 1 << 1
KBD_MAX_INTENSITY = 50
FN_LOCK = 0x074E
FN_LOCK_STATUS = 1 << 4
CHARGE_CTRL = 0x07B9
CHARGE_GATE = 0x07C3
CHARGE_GATE_OPEN = 4
CHARGE_STORED = 0x087F
PWM = 0x1804  # modül iki fana birden yazar; 0 = fanı EC'ye geri ver
PWM_MAX = 200
PWM_FLOOR = 30


class EC:
    """Tek tek register okur/yazar. Donanım hatalarında OSError fırlatır."""

    native_curve = False  # eğriyi servis saniyede bir hesaplar
    caps = dict.fromkeys(
        ("fan_curve", "hysteresis", "keyboard", "keyboard_color", "charge", "fn_lock"), True)

    def __init__(self, path=DEVICE):
        self.path = path
        self._lock = threading.RLock()
        self._fd = None

    @property
    def available(self):
        with self._lock:
            if self._fd is None:
                try:
                    self._fd = os.open(self.path, os.O_RDWR | os.O_CLOEXEC)
                except OSError:
                    return False
            return True

    def read(self, addr):
        with self._lock:
            if not self.available:
                raise OSError("EC aygıtı yok")
            data = os.pread(self._fd, 1, addr)
        if len(data) != 1:
            raise OSError(f"EC 0x{addr:04X} okunamadı")
        return data[0]

    def write(self, addr, value):
        with self._lock:
            if not self.available:
                raise OSError("EC aygıtı yok")
            os.pwrite(self._fd, bytes([value]), addr)

    def close(self):
        with self._lock:
            if self._fd is not None:
                os.close(self._fd)
                self._fd = None

    # --- sensörler ---

    def temperature(self, addr):
        """Sıcaklık (C) ya da geçersiz okumada None."""
        value = self.read(addr)
        return value if 0 < value <= 125 else None

    def fan_rpm(self, addr):
        with self._lock:
            return (self.read(addr) << 8) | self.read(addr + 1)

    def fan_fault(self):
        return bool(self.read(AP_OEM) & AP_OEM_FAN_ABNORMAL)

    def set_pwm(self, pwm):
        """Fanı sürer. 10 sn yenilenmezse modül fanı EC'ye geri verir."""
        self.write(PWM, max(PWM_FLOOR, min(PWM_MAX, pwm)))

    def release_fan(self):
        self.write(PWM, 0)

    # --- klavye ---

    def set_keyboard(self, rgb, brightness):
        """rgb: 0..255 üçlüsü, brightness: 0..4 (0 = kapalı)."""
        with self._lock:
            channels = [round(c * KBD_MAX_INTENSITY / 255) for c in rgb]
            # 0,0,0 EC tarafından "varsayılan renge dön" olarak yorumlanıyor.
            if not any(channels):
                channels = [1, 1, 1]
            for i, channel in enumerate(channels):
                self.write(KBD_RED + i, channel)
            self.write(TRIGGER, self.read(TRIGGER) | TRIGGER_RGB_APPLY)

            status = self.read(KBD_STATUS)
            status &= ~(KBD_BRIGHTNESS_MASK | KBD_APPLY | KBD_POWER_OFF) & 0xFF
            status |= brightness << KBD_BRIGHTNESS_SHIFT
            status |= KBD_APPLY if brightness else KBD_POWER_OFF
            self.write(KBD_STATUS, status)

    def keyboard_off(self):
        """Işığı kapatır, geri açmak için önceki durumu döndürür."""
        with self._lock:
            status = self.read(KBD_STATUS)
            off = status & ~(KBD_BRIGHTNESS_MASK | KBD_APPLY) & 0xFF
            self.write(KBD_STATUS, off | KBD_POWER_OFF)
        return status

    def keyboard_restore(self, status):
        self.write(KBD_STATUS, status if status & KBD_POWER_OFF else status | KBD_APPLY)

    def fn_lock(self):
        return bool(self.read(FN_LOCK) & FN_LOCK_STATUS)

    def set_fn_lock(self, enabled):
        with self._lock:
            value = self.read(FN_LOCK) & ~FN_LOCK_STATUS & 0xFF
            self.write(FN_LOCK, value | (FN_LOCK_STATUS if enabled else 0))

    # --- şarj sınırı ---

    def charge_gate_open(self):
        return self.read(CHARGE_GATE) == CHARGE_GATE_OPEN

    def set_charge_limit(self, limit):
        """40..99 sınır koyar, 100 sınırı kaldırır.

        Kapı 100'de de açık kalır: EC, Fn+F5'i yalnızca kapı açıkken bildirir.
        """
        with self._lock:
            limit = min(limit, 100)
            # Önce eşik, sonra kapı: aksi halde eski eşik kısa süre etkin olur.
            self.write(CHARGE_CTRL, limit)
            self.write(CHARGE_GATE, CHARGE_GATE_OPEN)
            try:
                self.write(CHARGE_STORED, 0 if limit == 100 else limit)
            except OSError:
                pass  # kalıcı kopya yalnızca ek; sınır her açılışta yeniden yazılıyor
