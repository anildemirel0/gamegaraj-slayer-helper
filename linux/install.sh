#!/bin/bash
# Slayer Helper kurulumu: sudo ./install.sh
set -euo pipefail

# Dil seçimi: ilk boş olmayan ortam değişkeni 'tr' ile başlıyorsa Türkçe
is_tr=0
for _v in "${SLAYER_HELPER_LANG:-}" "${LANGUAGE:-}" "${LC_ALL:-}" "${LC_MESSAGES:-}" "${LANG:-}"; do
    if [[ -n $_v ]]; then
        if [[ $_v == tr* ]]; then is_tr=1; fi
        break
    fi
done
unset _v
say() {
    if ((is_tr)); then printf '%s\n' "$1"; else printf '%s\n' "$2"; fi
}

[[ $EUID -eq 0 ]] || { say "Root gerekli: sudo ./install.sh" "Root required: sudo ./install.sh" >&2; exit 1; }
model="$(cat /sys/class/dmi/id/product_name 2>/dev/null || true)"
if [[ $model != "SLAYER X7T-5060" ]]; then
    say "
DİKKAT: Yalnızca Slayer X7T-5060 modelinde denendi. Bu bilgisayar: ${model:-bilinmiyor}
Program başka modelde çalışmayı engellemez ve donanım ayarlarını değiştirir.
Garanti yoktur. Vazgeçmek için şimdi Ctrl+C'ye bas (10 saniye).
" "
WARNING: Only tested on the Slayer X7T-5060. This computer: ${model:-unknown}
This program does not block running on other models and modifies hardware settings.
There is no warranty. Press Ctrl+C now to cancel (10 seconds).
" >&2
    sleep 10
fi

uniwill=0
if compgen -G '/sys/bus/acpi/devices/INOU0000:*' >/dev/null; then uniwill=1; fi

here="$(cd "$(dirname "$0")" && pwd)"
lib=/usr/local/lib/slayer-helper
version=1.0.0
src="/usr/src/slayer-ec-$version"
mok=/var/lib/shim-signed/mok/MOK.der

# Uniwill denetleyicisi için kendi çekirdek modülümüz
install_module() {
    install -d "$src"
    install -m 644 "$here"/kernel/{slayer_ec.c,Makefile,dkms.conf} "$src/"
    dkms add -m slayer-ec -v "$version"
    dkms install -m slayer-ec -v "$version" -k "$(uname -r)" --force
    echo slayer_ec > /etc/modules-load.d/slayer-ec.conf

    sb_state="$(mokutil --sb-state 2>&1 || true)"
    key_state="$(mokutil --test-key "$mok" 2>&1 || true)"
    if modprobe slayer_ec; then
        say "    modül yüklendi" "    module loaded"
    elif [[ $sb_state == *"SecureBoot enabled"* && $key_state == *"is not enrolled"* ]]; then
        reboot_needed=1
        say '
    Secure Boot açık ve modül imza anahtarı bilgisayara tanıtılmamış.
    (NVIDIA sürücüsü de aynı nedenle çalışmıyor olabilir.)
    Şimdi TEK KULLANIMLIK bir parola belirle; yeniden başlatınca sorulacak.
' '
    Secure Boot is enabled and the module signing key is not enrolled.
    (The NVIDIA driver may fail to load for the same reason.)
    Set a ONE-TIME password now; you will be asked for it after rebooting.
'
        mokutil --import "$mok" || say "    UYARI: anahtar isteği oluşturulamadı; 'sudo mokutil --import $mok' ile yinele." "    WARNING: could not create key enrollment request; retry with 'sudo mokutil --import $mok'." >&2
    else
        say "    UYARI: modül yüklenemedi. Ayrıntı: sudo dmesg | tail" "    WARNING: failed to load module. Details: sudo dmesg | tail" >&2
    fi
}

say "==> Bağımlılıklar" "==> Dependencies"
need=()
pkgs=(python3-gi python3-gi-cairo gir1.2-gtk-3.0 gir1.2-ayatanaappindicator3-0.1 \
      power-profiles-daemon x11-xserver-utils)
if ((uniwill)); then pkgs+=(dkms mokutil "linux-headers-$(uname -r)"); fi
for pkg in "${pkgs[@]}"; do
    dpkg-query -W -f='${Status}' "$pkg" 2>/dev/null | grep -q 'ok installed' || need+=("$pkg")
done
if ((${#need[@]})); then apt-get install -y "${need[@]}"; fi

say "==> Uygulama" "==> Application"
systemctl stop slayer-helper.service 2>/dev/null || true
rm -rf "$lib"
install -d "$lib/slayer_helper/icons"
install -m 644 "$here"/slayer_helper/*.py "$lib/slayer_helper/"
install -m 644 "$here"/slayer_helper/icons/*.png "$lib/slayer_helper/icons/"
install -m 755 "$here/data/slayer-helper" /usr/local/bin/slayer-helper
install -Dm 644 "$here/data/slayer-helper.desktop" /usr/share/applications/slayer-helper.desktop
install -Dm 644 "$here/data/slayer-helper.svg" /usr/share/icons/hicolor/scalable/apps/slayer-helper.svg
gtk-update-icon-cache -qtf /usr/share/icons/hicolor || true
install -m 644 "$here/data/slayer-helper.service" /etc/systemd/system/slayer-helper.service

say "==> Fn tuşu" "==> Fn key"
install -Dm 644 "$here/data/90-slayer-x7t.hwdb" /etc/udev/hwdb.d/90-slayer-x7t.hwdb
systemd-hwdb update
udevadm trigger --subsystem-match=input --action=change

say "==> Çekirdek modülü" "==> Kernel module"
modprobe -r slayer_ec 2>/dev/null || true
if [[ -n "$(dkms status -m slayer-ec -v "$version" 2>/dev/null)" ]]; then
    dkms remove -m slayer-ec -v "$version" --all
fi
rm -rf "$src" /etc/modules-load.d/slayer-ec.conf
reboot_needed=0
if ((uniwill)); then
    install_module
else
    say "    UYARI: Uniwill denetleyicisi yok; fan, klavye ve şarj sınırı çalışmaz." "    WARNING: Uniwill controller not found; fan, keyboard, and charge limit will not work." >&2
fi

systemctl daemon-reload
systemctl enable --now slayer-helper.service

echo
say "Kurulum bitti. Menüden 'Slayer Helper' uygulamasını aç." "Installation complete. Open 'Slayer Helper' from your application menu."
if ((reboot_needed)); then
    say '
SON ADIM: bilgisayarı yeniden başlat. Mavi "MOK management" ekranında:
  Enroll MOK -> Continue -> Yes -> belirlediğin parola -> Reboot
(Bu ekranı kaçırırsan kurulumu yeniden çalıştırman yeterli.)' '
FINAL STEP: reboot your computer. On the blue "MOK management" screen:
  Enroll MOK -> Continue -> Yes -> the password you set -> Reboot
(If you miss this screen, simply run the installer again.)'
fi
