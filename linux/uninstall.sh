#!/bin/bash
# Slayer Helper'ı kaldırır: sudo ./uninstall.sh  (ayarlar /var/lib/slayer-helper içinde kalır)
set -euo pipefail

[[ $EUID -eq 0 ]] || { echo "Root gerekli: sudo ./uninstall.sh" >&2; exit 1; }

# Şarj sınırını servis çalışırken kaldır; EC'de etkin kalmasın.
SLAYER_HELPER_SOCKET=/run/slayer-helper/daemon.sock PYTHONPATH=/usr/local/lib/slayer-helper \
    python3 -c 'from slayer_helper.client import request; request("set_charge_limit", limit=100)' \
    2>/dev/null || echo "Uyarı: şarj sınırı sıfırlanamadı (servis çalışmıyor olabilir)."

systemctl disable --now slayer-helper.service 2>/dev/null || true
modprobe -r slayer_ec 2>/dev/null || true
dkms remove -m slayer-ec -v 1.0.0 --all 2>/dev/null || true
rm -rf /usr/src/slayer-ec-1.0.0 /usr/local/lib/slayer-helper
rm -f /etc/modules-load.d/slayer-ec.conf /etc/systemd/system/slayer-helper.service \
      /usr/local/bin/slayer-helper /usr/share/applications/slayer-helper.desktop \
      /usr/share/icons/hicolor/scalable/apps/slayer-helper.svg /etc/udev/hwdb.d/90-slayer-x7t.hwdb
systemd-hwdb update
systemctl daemon-reload
echo "Kaldırıldı. Secure Boot anahtarı (NVIDIA da kullanıyor) yerinde bırakıldı."
