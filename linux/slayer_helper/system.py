"""EC dışındaki sistem arayüzleri: güç profili, RAPL, pil, hwmon ve prime-select."""

import glob
import os
import re
import shutil
import subprocess

RAPL = "/sys/class/powercap/intel-rapl:0"
NO_TURBO = "/sys/devices/system/cpu/intel_pstate/no_turbo"
CPUFREQ = "/sys/devices/system/cpu/cpufreq"
ASPM = "/sys/module/pcie_aspm/parameters/policy"
NV_SERVICE = "nvidia-persistenced.service"
NVIDIA_PCI_VENDOR = "0x10de"
POWER_SUPPLY = "/sys/class/power_supply"
EC_ACPI = "/sys/bus/acpi/devices/INOU0000:*"
CPU_SENSORS = ("coretemp", "k10temp", "zenpower")


def read_text(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return None


def read_int(path):
    text = read_text(path)
    try:
        return int(text) if text is not None else None
    except ValueError:
        return None


def run(args, timeout=30):
    """Komutu çalıştırır; başarısızlıkta anlaşılır mesajlı RuntimeError."""
    try:
        done = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise RuntimeError(f"{args[0]}: {e}") from e
    if done.returncode:
        raise RuntimeError(f"{args[0]}: {(done.stderr or done.stdout).strip()}")
    return done.stdout.strip()


def ec_present():
    """Uniwill denetleyicisi bu bilgisayarda var mı (modül yüklenmemiş olsa da)."""
    return bool(glob.glob(EC_ACPI))


def power_profiles():
    """Bu bilgisayarın desteklediği güç profilleri."""
    return re.findall(r"^[* ] (\S+):$", run(["powerprofilesctl", "list"]), re.M)


def power_profile():
    return run(["powerprofilesctl", "get"])


def set_power_profile(profile):
    run(["powerprofilesctl", "set", profile])


def write(path, value):
    with open(path, "w", encoding="ascii") as f:
        f.write(value)


def set_boost(enabled):
    """Intel'de no_turbo, AMD'de cpufreq/boost (eski sürücülerde çekirdek başına)."""
    if os.path.exists(NO_TURBO):
        paths, value = [NO_TURBO], "0" if enabled else "1"
    else:
        paths = glob.glob(CPUFREQ + "/boost") or glob.glob(CPUFREQ + "/policy*/boost")
        value = "1" if enabled else "0"
    if not paths:
        raise RuntimeError("bu işlemcide açılıp kapatılamıyor")
    for path in paths:
        if read_text(path) != value:
            write(path, value)


def set_aspm(policy):
    write(ASPM, policy)


def set_net_wakeup(paths, enabled):
    """Verilen ağ aygıtlarının (None: hepsi) uyandırma iznini değiştirir."""
    if paths is None:
        paths = glob.glob("/sys/class/net/*/device/power/wakeup")
    changed = []
    value = "enabled" if enabled else "disabled"
    for path in paths:
        if read_text(path) not in (None, value):
            write(path, value)
            changed.append(path)
    return changed


def set_nvidia_service(running):
    try:
        run(["systemctl", "start" if running else "stop", NV_SERVICE])
    except RuntimeError as e:
        if "not loaded" not in str(e) and "not found" not in str(e):
            raise  # hizmet kurulu değilse yapılacak bir şey yok


def energy():
    """İşlemci paketinin toplam enerji sayacı (mikrojul)."""
    return read_int(f"{RAPL}/energy_uj") or None  # sanal makinede hep 0


def get_power_limits():
    """(PL1, PL2) mikrowatt ya da RAPL yoksa None."""
    limits = tuple(read_int(f"{RAPL}/constraint_{i}_power_limit_uw") for i in (0, 1))
    return None if None in limits else limits


def set_power_limits(limits):
    for i, value in enumerate(limits):
        write(f"{RAPL}/constraint_{i}_power_limit_uw", str(value))


def on_ac():
    online = [read_int(path + "online") for path in _supplies("Mains")]
    if online:
        return 1 in online
    base = _battery_path()  # adaptör bildirilmiyorsa pilden anla; pil yoksa hep prizde
    return base is None or read_text(base + "status") != "Discharging"


def _supplies(kind):
    return [path for path in sorted(glob.glob(f"{POWER_SUPPLY}/*/"))
            if read_text(path + "type") == kind]


def _battery_path():
    # scope=Device: fare, kulaklık gibi aygıtların pili
    return next((path for path in _supplies("Battery")
                 if read_text(path + "scope") != "Device"), None)


def battery():
    base = _battery_path()
    if base is None:
        return {"percent": None, "status": None, "watts": None, "health": None}
    full = read_int(base + "charge_full") or read_int(base + "energy_full")
    design = read_int(base + "charge_full_design") or read_int(base + "energy_full_design")
    power = read_int(base + "power_now")
    if power is None:
        current, voltage = read_int(base + "current_now"), read_int(base + "voltage_now")
        if current is not None and voltage is not None:
            power = current * voltage // 1_000_000
    return {
        "percent": read_int(base + "capacity"),
        "status": read_text(base + "status"),
        "watts": None if power is None else round(abs(power) / 1e6, 1),
        "health": round(100 * full / design) if full and design else None,
    }


def cpu_temp():
    """EC yoksa kullanılan işlemci sıcaklığı (Intel ya da AMD)."""
    for path in glob.glob("/sys/class/hwmon/hwmon*/name"):
        if read_text(path) in CPU_SENSORS:
            value = read_int(os.path.join(os.path.dirname(path), "temp1_input"))
            return None if value is None else value // 1000
    return None


def set_gpu_runtime(auto):
    """auto: dGPU boştayken kapanabilir; değilse hep açık kalır."""
    for path in glob.glob("/sys/bus/pci/devices/*/vendor"):
        if read_text(path) == NVIDIA_PCI_VENDOR:
            write(os.path.join(os.path.dirname(path), "power/control"), "auto" if auto else "on")


_nvidia_dev = None


def nvidia():
    """dGPU durumu; ekran kartını uykudan uyandırmadan yalnızca sysfs okur."""
    global _nvidia_dev  # her istekte bütün PCI aygıtlarını taramayalım
    if _nvidia_dev is None or not os.path.exists(_nvidia_dev):
        _nvidia_dev = next(
            (dev for dev in glob.glob("/sys/bus/pci/devices/*")
             if read_text(dev + "/vendor") == NVIDIA_PCI_VENDOR
             and (read_text(dev + "/class") or "").startswith("0x03")), None)
    dev = _nvidia_dev
    if dev is not None:
        return {
            "present": True,
            "driver": os.path.exists("/proc/driver/nvidia/version"),
            "power": read_text(dev + "/power/runtime_status"),
        }
    return {"present": False, "driver": False, "power": None}


def gpu_switchable():
    """prime-select yalnızca Ubuntu tabanlı NVIDIA kurulumlarında bulunur."""
    return shutil.which("prime-select") is not None


def gpu_mode():
    if not gpu_switchable():
        return None
    mode = run(["prime-select", "query"])
    return mode if mode in ("intel", "on-demand", "nvidia") else None


def set_gpu_mode(mode):
    # initramfs yeniden üretildiği için dakikalar sürebilir.
    run(["prime-select", mode], timeout=600)
