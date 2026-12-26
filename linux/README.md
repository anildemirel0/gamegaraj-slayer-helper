# Slayer Helper (Linux)

**English** | [Türkçe](README.tr.md)

The Linux version of the G-Helper port for the GameGaraj Slayer X7T-5060. Made for Linux Mint 22.3 (Cinnamon, X11). The app and its installer are currently in Turkish only.

> [!WARNING]
> **Caution:** Only tested on the Slayer X7T-5060. Do not run it on other models; the program does not block this itself, and it changes hardware settings. There is no warranty.

Fan control, the keyboard backlight and the charge limit may work on Uniwill/Tongfang-based computers and on ASUS laptops. **ASUS and AMD support has not been tested on a real computer yet.** The installer is written for distributions that use `apt` (Linux Mint, Ubuntu, Debian).

## Installation

```bash
cd linux
sudo ./install.sh
```

If Secure Boot is on, the installer asks you to set a password. Restart the computer and, on the blue **MOK management** screen, choose `Enroll MOK -> Continue -> Yes -> password -> Reboot`. The NVIDIA driver also needs this step in order to load.

To uninstall: `sudo ./uninstall.sh`

## Features

| Feature | How it works on Linux |
|---|---|
| Silent / Balanced / Turbo | power-profiles-daemon |
| Fan curve, fan speed, temperature | `slayer_ec` module (EC); the curve is edited with the mouse or the arrow keys |
| CPU power limits (PL1/PL2) | Intel RAPL |
| Charge limit, keyboard color and brightness | `slayer_ec` module (EC) |
| Eco / Standard / Ultimate graphics | `prime-select`, requires a restart |
| dGPU sleeps when idle (Optimized) / always on (Standard) | PCI runtime PM |
| GPU clock tuning | NVML |
| CPU boost | `intel_pstate/no_turbo`, on AMD `cpufreq/boost` |
| FN-Lock, keyboard backlight timeout | `slayer_ec` module (EC) |
| Display refresh rate | `xrandr` |
| Fn+F5 (touchpad or an action you choose) | `slayer_ec` module and a Cinnamon shortcut; Win+F5 works too |
| Overlay | GTK window in any of the four corners; does not show FPS |
| Mode command | Your own command, run with your user's permissions when a mode is selected (while the app is open) |
| Thermal log and report | CSV file |

Command line: `slayer-helper --mode turbo`, `slayer-helper --cycle-mode`, `slayer-helper --status`. For a mode-switching key, add `slayer-helper --cycle-mode` under Keyboard > Shortcuts.

Not ported because they are specific to Windows: the hibernation timer (the test system has no swap space), closing apps when switching to Eco (the switch requires a restart anyway) and stopping the GameGaraj service.

The Anime Matrix, Aura, ASUS mouse/keyboard, Ally and Ryzen sections were not ported because they are for hardware this laptop does not have.

## ASUS

On ASUS, the Linux kernel's `asus-wmi` driver is used instead of our own module, so Secure Boot needs no extra step.

- **Fan curve:** on models that support custom curves, such as ROG/TUF. The computer itself runs the curve, and the last point is always 100% at 95 °C or below. The hysteresis setting is not used here.
- **Keyboard brightness and charge limit:** on models the driver supports. Some models only accept limits of 60%, 80% and 100%.
- **Keyboard color:** only on models that provide `kbd_rgb_mode` (mostly TUF). The color of ROG Aura keyboards controlled over USB does not change.
- If `asusctl` or ROG Control Center is installed, both manage the same settings; use only one of them.

Features the computer does not support appear dimmed and are listed at the bottom of the window.

## AMD processors

Temperature (`k10temp`), performance modes and CPU boost are supported. CPU power limits (PL1/PL2) only work on Intel.

## Background use

With the window closed, the interface and the service together use about 0.05% of one core. This rises slightly when a custom fan curve or the overlay is on.

## Safety

- The module only writes limited values to EC addresses verified on the Slayer X7T-5060. These addresses may mean something else on other models.
- If the service stops, crashes or does not respond for 10 seconds, and when the computer goes to sleep, the module returns the fans to factory control.
- At 95 °C and above, the fans run at 100% whatever the custom curve says.

## Layout

- `kernel/`: the `/dev/slayer_ec` kernel module (DKMS)
- `slayer_helper/daemon.py`: root service, JSON over a Unix socket
- `slayer_helper/gui.py`, `fans.py`, `extra.py`: main window, Fans and Power, Extra Settings
- `slayer_helper/widgets.py`: the original G-Helper look (colors, buttons, sliders)
- `tests/`: `python3 -m unittest discover -s tests`

Log: `journalctl -u slayer-helper`
