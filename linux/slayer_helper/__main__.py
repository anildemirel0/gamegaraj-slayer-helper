"""Slayer Helper komut satırı ve arayüz başlatıcısı."""

import argparse
import json
import sys

from . import client
from .i18n import _


def _label(data):
    cfg = data["config"]
    return cfg["modes"][cfg["mode"]]["name"]


def main(argv=None):
    parser = argparse.ArgumentParser(prog="slayer-helper", description="Slayer Helper")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--hidden", action="store_true", help=_("yalnızca tepsi simgesiyle başlat"))
    group.add_argument("--mode", metavar=_("MOD"), help=_("performans modunu değiştir"))
    group.add_argument("--cycle-mode", action="store_true", help=_("sonraki performans moduna geç"))
    group.add_argument("--status", action="store_true", help=_("durumu JSON olarak yazdır"))
    group.add_argument("--key", action="store_true", help=_("Fn+F5'e atanmış eylemi çalıştır"))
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
            desktop.notify(str(e))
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
                from . import desktop
                data = client.request("cycle_mode")
                label = _label(data)
                print(label)
                desktop.notify(label)
        except client.ServiceError as e:
            print(e, file=sys.stderr)
            return 1
        return 0

    from . import gui
    return gui.run(hidden=args.hidden)


if __name__ == "__main__":
    raise SystemExit(main())
