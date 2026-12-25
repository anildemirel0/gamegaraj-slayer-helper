"""X11 xrandr ile dahili eDP panelinin yenileme hızı denetimi."""

import re

from . import system

MODE_RE = re.compile(r"^\d+x\d+")
RATE_RE = re.compile(r"^(\d+(?:\.\d+)?)([*+]*)$")


def parse(text):
    """xrandr çıktısından etkin dahili panel bilgisini döndürür ya da None."""
    output = None
    for line in text.splitlines():
        if not line:
            continue
        if not line[0].isspace():
            parts = line.split()
            if len(parts) >= 2 and parts[0].startswith("eDP") and parts[1] == "connected":
                output = parts[0]
            else:
                output = None
            continue
        if output is None:
            continue
        parts = line.split()
        if not parts or not MODE_RE.match(parts[0]):
            continue
        current = None
        rates = set()
        for token in parts[1:]:
            match = RATE_RE.match(token)
            if not match:
                continue
            rate = float(match.group(1))
            rates.add(rate)
            if "*" in match.group(2):
                current = rate
        if current is not None:
            return {
                "output": output,
                "mode": parts[0],
                "current": current,
                "rates": sorted(rates, reverse=True),
            }
    return None


def query():
    """Geçerli dahili panel bilgisini okur; xrandr yoksa/hatalıysa None."""
    try:
        output = system.run(["xrandr"], timeout=5)
    except RuntimeError:
        return None
    return parse(output)


def set_rate(info, rate):
    """Verilen panel ve çözünürlük için yenileme hızını ayarlar."""
    system.run(
        [
            "xrandr",
            "--output", info["output"],
            "--mode", info["mode"],
            "--rate", f"{rate:.2f}",
        ],
        timeout=10,
    )
