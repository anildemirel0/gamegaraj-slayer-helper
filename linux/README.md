# Slayer Helper (Linux)

G-Helper'ın GameGaraj Slayer X7T-5060 uyarlamasının Linux sürümü. Linux Mint 22.3 (Cinnamon, X11) için hazırlandı.

## Kurulum

```bash
cd linux
sudo ./install.sh
```

Secure Boot açıksa kurulum bir parola belirlemeni ister. Bilgisayarı yeniden başlat, mavi **MOK management** ekranında `Enroll MOK -> Continue -> Yes -> parola -> Reboot` seç. Bu adım NVIDIA sürücüsünün yüklenmesi için de gereklidir.

Kaldırmak için: `sudo ./uninstall.sh`

## Özellikler

| Özellik | Linux'ta nasıl çalışıyor |
|---|---|
| Sessiz / Dengeli / Turbo | power-profiles-daemon |
| Fan eğrisi, fan devri, sıcaklık | `slayer_ec` modülü (EC) |
| CPU güç sınırı (PL1/PL2) | Intel RAPL |
| Şarj sınırı, klavye rengi ve parlaklığı | `slayer_ec` modülü (EC) |
| Eco / Standart / Ultimate ekran kartı | `prime-select`, yeniden başlatma gerekir |
| Ekran yenileme hızı | `xrandr` |
| Fn+F5 touchpad | udev hwdb |

Komut satırı: `slayer-helper --mode turbo`, `slayer-helper --cycle-mode`, `slayer-helper --status`. Mod değiştirme tuşu için Klavye > Kısayollar bölümüne `slayer-helper --cycle-mode` ekle.

Anime Matrix, Aura, ASUS fare/klavye, Ally ve Ryzen bölümleri bu bilgisayarda bulunmayan donanımlar için olduğundan taşınmadı.

## Güvenlik

- Modül yalnızca bu modelde yüklenir ve yalnızca doğrulanmış EC adreslerine, sınırlı değerler yazar.
- Servis kapanır, çöker ya da 10 saniye yanıt vermezse ve uykuya geçerken modül fanı fabrika kontrolüne döndürür.
- 95 °C ve üzerinde özel eğri ne olursa olsun fan %100 çalışır.

## Yapı

- `kernel/`: `/dev/slayer_ec` çekirdek modülü (DKMS)
- `slayer_helper/daemon.py`: root servis, Unix soketi üzerinden JSON
- `slayer_helper/gui.py`: GTK arayüzü (kullanıcı yetkisiyle)
- `tests/`: `python3 -m unittest discover -s tests`

Günlük: `journalctl -u slayer-helper`
