"""Slayer Helper komut satırı ve arayüz başlatıcısı."""

import argparse
import json
import shutil
import subprocess
import sys

from . import client, config

MODE_LABELS = {"silent": "Sessiz", "balanced": "Dengeli", "turbo": "Turbo"}


def _notify(mode):
    if not shutil.which("notify-send"):
        return
    label = MODE_LABELS.get(mode, mode)
    try:
        subprocess.run(
            [
                "notify-send",
                "-a", "Slayer Helper",
                "-i", "slayer-helper",
                "Performans modu",
                f"{label} moduna geçildi",
            ],
            check=False,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        pass


def main(argv=None):
    parser = argparse.ArgumentParser(prog="slayer-helper", description="Slayer Helper")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--hidden", action="store_true", help="yalnızca tepsi simgesiyle başlat")
    group.add_argument("--mode", choices=config.MODES, help="performans modunu değiştir")
    group.add_argument("--cycle-mode", action="store_true", help="sonraki performans moduna geç")
    group.add_argument("--status", action="store_true", help="durumu JSON olarak yazdır")
    args = parser.parse_args(argv)

    if args.status or args.mode or args.cycle_mode:
        try:
            if args.status:
                data = client.request("status")
                print(json.dumps(data, ensure_ascii=False, indent=2))
            elif args.mode:
                data = client.request("set_mode", mode=args.mode)
                print(MODE_LABELS.get(data["config"]["mode"], data["config"]["mode"]))
            else:
                data = client.request("cycle_mode")
                mode = data["config"]["mode"]
                print(MODE_LABELS.get(mode, mode))
                _notify(mode)
        except client.ServiceError as e:
            print(e, file=sys.stderr)
            return 1
        return 0

    from . import gui
    return gui.run(hidden=args.hidden)


if __name__ == "__main__":
    raise SystemExit(main())
