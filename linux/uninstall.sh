#!/bin/bash
# Slayer Helper'ı kaldırır: sudo ./uninstall.sh  (ayarlar /var/lib/slayer-helper içinde kalır)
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

[[ $EUID -eq 0 ]] || { say "Root gerekli: sudo ./uninstall.sh" "Root required: sudo ./uninstall.sh" >&2; exit 1; }

# Şarj sınırını servis çalışırken kaldır; EC'de etkin kalmasın.
SLAYER_HELPER_SOCKET=/run/slayer-helper/daemon.sock PYTHONPATH=/usr/local/lib/slayer-helper \
    python3 -c 'from slayer_helper.client import request; request("set_charge_limit", limit=100)' \
    2>/dev/null || say "Uyarı: şarj sınırı sıfırlanamadı (servis çalışmıyor olabilir)." "Warning: could not reset charge limit (the service may not be running)."

systemctl disable --now slayer-helper.service 2>/dev/null || true
modprobe -r slayer_ec 2>/dev/null || true
dkms remove -m slayer-ec -v 1.0.0 --all 2>/dev/null || true
rm -rf /usr/src/slayer-ec-1.0.0 /usr/local/lib/slayer-helper
rm -f /etc/modules-load.d/slayer-ec.conf /etc/systemd/system/slayer-helper.service \
      /usr/local/bin/slayer-helper /usr/share/applications/slayer-helper.desktop \
      /usr/share/icons/hicolor/scalable/apps/slayer-helper.svg /etc/udev/hwdb.d/90-slayer-x7t.hwdb
systemd-hwdb update
systemctl daemon-reload
say "Kaldırıldı. Secure Boot anahtarı (NVIDIA da kullanıyor) yerinde bırakıldı." "Uninstalled. The Secure Boot key (also used by NVIDIA) was left in place."
