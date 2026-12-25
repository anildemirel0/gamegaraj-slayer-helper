"""Slayer Helper komut satırı ve arayüz başlatıcısı."""

import argparse
import json
import shutil
import subprocess
import sys

from . import client


def _label(data):
    cfg = data["config"]
    return cfg["modes"][cfg["mode"]]["name"]


def _notify(label):
    if not shutil.which("notify-send"):
        return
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
    group.add_argument("--mode", metavar="MOD", help="performans modunu değiştir")
    group.add_argument("--cycle-mode", action="store_true", help="sonraki performans moduna geç")
    group.add_argument("--status", action="store_true", help="durumu JSON olarak yazdır")
    group.add_argument("--key", action="store_true", help="Süper+F5'e atanmış eylemi çalıştır")
    args = parser.parse_args(argv)

    if args.key:
        from gi.repository import GLib

        from . import desktop
        prefs = desktop.load()
        if prefs["fnf5"] in ("ghelper", "overlay"):
            from . import gui
            return gui.run(action="toggle-" + ("window" if prefs["fnf5"] == "ghelper" else "overlay"))
        try:
            desktop.run_action(prefs["fnf5"], prefs["fnf5_command"])
        except (client.ServiceError, GLib.Error, OSError) as e:
            print(e, file=sys.stderr)
            return 1
        return 0

    if args.status or args.mode or args.cycle_mode:
        try:
            if args.status:
                data = client.request("status")
                print(json.dumps(data, ensure_ascii=False, indent=2))
            elif args.mode:
                data = client.request("set_mode", mode=args.mode)
                print(_label(data))
            else:
                data = client.request("cycle_mode")
                print(_label(data))
                _notify(_label(data))
        except client.ServiceError as e:
            print(e, file=sys.stderr)
            return 1
        return 0

    from . import gui
    return gui.run(hidden=args.hidden)


if __name__ == "__main__":
    raise SystemExit(main())
