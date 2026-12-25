"""NVIDIA frekans ayarı (NVML). Çağrılar ekran kartını uyandırdığı için yalnızca
ayar değişince kullanılır ve her seferinde kapatılır."""

import ctypes

CORE_MIN, CORE_MAX = -250, 250
MEMORY_MIN, MEMORY_MAX = -500, 500
CLOCK_MIN, CLOCK_MAX = 400, 3000  # CLOCK_MAX = sınır yok


def apply(core, memory, clock):
    """Çekirdek/bellek ofseti ve azami çekirdek frekansı (MHz) uygular."""
    try:
        nvml = ctypes.CDLL("libnvidia-ml.so.1")
    except OSError as e:
        raise RuntimeError(f"NVIDIA kütüphanesi yok: {e}") from e
    nvml.nvmlErrorString.restype = ctypes.c_char_p

    def call(name, *args):
        code = getattr(nvml, name)(*args)
        if code:
            raise RuntimeError(f"NVIDIA {name}: {nvml.nvmlErrorString(code).decode()}")

    call("nvmlInit_v2")
    try:
        dev = ctypes.c_void_p()
        call("nvmlDeviceGetHandleByIndex_v2", 0, ctypes.byref(dev))
        call("nvmlDeviceSetGpcClkVfOffset", dev, core)
        call("nvmlDeviceSetMemClkVfOffset", dev, memory)
        if clock >= CLOCK_MAX:
            call("nvmlDeviceResetGpuLockedClocks", dev)
        else:
            call("nvmlDeviceSetGpuLockedClocks", dev, 0, clock)
    finally:
        nvml.nvmlShutdown()
