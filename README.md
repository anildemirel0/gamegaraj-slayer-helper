# Slayer Helper

**English** | [Türkçe](README.tr.md)

**A lightweight, open-source control app for the GameGaraj Slayer X7T-5060 laptop.** It manages fans, performance modes, the charge limit and the keyboard backlight from one small window. Runs on Windows and Linux.

**[Download for Windows](https://github.com/anildemirel0/gamegaraj-slayer-helper/releases)** · **[Install on Linux](#installing-on-linux)** · **[Features](#features)**

<p align="center">
  <img src="docs/slayer-linux.png" alt="Slayer Helper: main window and Fans and Power (Linux version)" width="820">
</p>

> [!WARNING]
> This software writes to your computer's embedded controller (EC). **It has only been tested on the Slayer X7T-5060**; do not use it on other models. The program does not block this itself, and it changes hardware settings. You use it at your own risk, with no warranty of any kind.

## Why Slayer Helper?

On my own computer, GameGaraj Control Center put more load on the system than it should and used a lot of resources in the background. Setting a fan speed or a charge limit should not cost that much. So I took [G-Helper](https://github.com/seerge/g-helper) as a base and adapted it to this laptop. The result does the same basic jobs and is barely noticeable in the background. I am sharing it as open source so that anyone can use it.

- **Light:** Keeping resource use as low as possible is the first goal of this app. Measurements are below.
- **Simple:** No setup wizard on Windows and no account. Modes, fans and the charge limit are in one window.
- **You are in control:** Adjust the fan curve, power limits and modes to suit yourself.
- **Safe fan control:** If the app crashes, the fans return to the computer's own control. With a custom curve on, the fans go to full speed if the temperature reaches 95 °C, whatever the curve says.
- **Open source:** All of the code is here. You can read it, change it and contribute.

### Resource use

| Version | CPU | Memory |
|---|---|---|
| **Windows** | About 0.5% of one core (about 0.02% of the whole CPU) | About 46 MB |
| **Linux** | About 0.05% of one core | Not measured |

<sub>Measured on a Slayer X7T-5060. Windows: 50-second average with a custom fan curve running, including the fan guard process. Linux: window closed, custom fan curve off. The conditions differ, so the two rows should not be compared with each other; results vary with use.</sub>

## Features

| | |
|---|---|
| **Performance** | Silent, Balanced, Turbo and your own modes; automatic switching on AC and battery |
| **Fans** | 8-point fan curve, fan speed and temperature monitoring |
| **Power** | CPU power limits (PL1/PL2), CPU boost, GPU clock tuning |
| **Graphics** | Eco, Standard, Ultimate and Optimized modes |
| **Battery** | Charge limit |
| **Keyboard** | Color, brightness, FN-Lock; toggle the touchpad with **Fn+F5** or **Win+F5** |
| **Display** | 60 / 180 Hz switching |
| **Monitoring** | Overlay, thermal log and report |

## Installing on Windows

1. Download `Slayer-Helper-Windows-x64.zip` from the [Releases](https://github.com/anildemirel0/gamegaraj-slayer-helper/releases) page. **Code > Download ZIP** and the "Source code" files contain only the source, not the program.
2. Extract the zip to a permanent folder.
3. Open `SlayerHelper.exe` and choose **Yes** when Windows asks for administrator permission. Fan control and automatic startup need it.
4. On first run, **Run on Startup** and **Apply Fan Curve** are already on. Clear them if you do not want them.

You need Windows 11 (64-bit), the [.NET 10 Desktop Runtime (x64)](https://dotnet.microsoft.com/download/dotnet/10.0) and GameGaraj's own drivers. The program is not signed, so Windows may show a warning.

To keep two programs from managing the same hardware, Slayer Helper stops GameGaraj Control Center's background service when it opens and turns off its automatic start. Control Center is not removed.

## Installing on Linux

> [!NOTE]
> The Linux app and its installer are currently in Turkish only.

There is also support for ASUS laptops and AMD processors, but it has not been tested on a real computer yet. Details: [linux/README.md](linux/README.md#asus)

**It has only been run and tested on Linux Mint 22.3 (Cinnamon, X11).** Other distributions and desktops are untested, so it is not known whether it works there.

```bash
git clone https://github.com/anildemirel0/gamegaraj-slayer-helper.git
cd gamegaraj-slayer-helper/linux
sudo ./install.sh
```

For Secure Boot, feature details, the command line and uninstalling, see [linux/README.md](linux/README.md).

## Versions

| Version | Folder | Technology |
|---|---|---|
| **Windows** | [`app/`](app/) | C#, .NET 10, Windows Forms |
| **Linux** | [`linux/`](linux/) | Python, GTK 3, kernel module |

## Building the Windows version

On Windows, with the .NET 10 SDK:

```powershell
dotnet publish app/GHelper.sln -c Release -r win-x64 -p:PublishSingleFile=true --no-self-contained
```

The program is written to `app/bin/x64/Release/net10.0-windows/win-x64/publish/SlayerHelper.exe`. Settings and logs are kept in `%AppData%\GHelper`.

It needs the vendor's **UWACPIDriver** driver to be installed. On Windows it comes with GameGaraj's own drivers; it is closed source, so it is not in this repository.

Automatic updates are turned off on this model: the original G-Helper releases do not include Slayer support and would overwrite this port.

## Known limits

- On Linux, switching to Eco or Ultimate requires a restart.
- The overlay does not show FPS.
- On Linux, the shortcut and the keyboard backlight timeout depend on Cinnamon, and the refresh rate setting depends on X11.

## Not tested yet

- **Windows:** charging actually stopping at 80%, Fn+F5 with the charge limit at 100%, fans under long sustained load.
- **Linux:** ASUS laptops, AMD processors, distributions other than Linux Mint, switching to Eco and Ultimate, charging actually stopping at 80%.

## Credits and license

The original app is [seerge/g-helper](https://github.com/seerge/g-helper), by Serge and contributors. If you like the original project, [support its developer](https://g-helper.com/support).

This repository is not affiliated with the official G-Helper project, GameGaraj or ASUS; the names are used only to describe compatibility. Please do not report Slayer issues to G-Helper. The original documentation is in the [`docs/`](docs/) folder.

Licensed under [GPL-3.0](LICENSE). The kernel module in `linux/kernel/` is GPL-2.0.

<sub>Slayer X7T-5060 port: Anıl Demirel</sub>
