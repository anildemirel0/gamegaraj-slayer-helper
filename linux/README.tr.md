# Slayer Helper (Linux)

[English](README.md) | **Türkçe**

G-Helper'ın GameGaraj Slayer X7T-5060 uyarlamasının Linux sürümü. Linux Mint 22.3 (Cinnamon, X11) için hazırlandı.

> [!WARNING]
> **Dikkat:** Yalnızca Slayer X7T-5060 modelinde denendi. Başka modelde çalıştırmayın; program bunu kendisi engellemez ve donanım ayarlarını değiştirir. Garanti yoktur.

Fan, klavye ışığı ve şarj sınırı Uniwill/Tongfang tabanlı bilgisayarlarda ve ASUS dizüstülerde çalışabilir. **ASUS ve AMD desteği gerçek bir bilgisayarda henüz denenmedi.** Kurulum `apt` kullanan dağıtımlar (Linux Mint, Ubuntu, Debian) için yazıldı.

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
| Fan eğrisi, fan devri, sıcaklık | `slayer_ec` modülü (EC); eğri fareyle ya da ok tuşlarıyla ayarlanır |
| CPU güç sınırı (PL1/PL2) | Intel RAPL |
| Şarj sınırı, klavye rengi ve parlaklığı | `slayer_ec` modülü (EC) |
| Eco / Standart / Ultimate ekran kartı | `prime-select`, yeniden başlatma gerekir |
| dGPU boşta uyusun (İyileştirilmiş) / hep açık (Standart) | PCI runtime PM |
| GPU frekans ayarı | NVML |
| CPU Artışı | `intel_pstate/no_turbo`, AMD'de `cpufreq/boost` |
| FN-Lock, klavye ışığı zaman aşımı | `slayer_ec` modülü (EC) |
| Ekran yenileme hızı | `xrandr` |
| Fn+F5 (touchpad ya da seçilen eylem) | `slayer_ec` modülü ve Cinnamon kısayolu; Win+F5 de çalışır |
| Yer paylaşımı | GTK penceresi, dört köşeden biri; FPS göstermez |
| Mod komutu | Moda geçince kendi komutun, senin yetkinle çalışır (uygulama açıkken) |
| Termal kayıt ve rapor | CSV dosyası |

Komut satırı: `slayer-helper --mode turbo`, `slayer-helper --cycle-mode`, `slayer-helper --status`. Mod değiştirme tuşu için Klavye > Kısayollar bölümüne `slayer-helper --cycle-mode` ekle.

Windows'a özgü olduğu için taşınmayanlar: Hazırda Bekleme süresi (bu sistemde takas alanı yok), Eko'ya geçerken uygulama kapatma (geçiş zaten yeniden başlatma ister), GameGaraj servisini durdurma.

Anime Matrix, Aura, ASUS fare/klavye, Ally ve Ryzen bölümleri bu bilgisayarda bulunmayan donanımlar için olduğundan taşınmadı.

## ASUS

ASUS'ta kendi modülümüz yerine Linux çekirdeğinin `asus-wmi` sürücüsü kullanılır; Secure Boot için ek adım gerekmez.

- **Fan eğrisi:** ROG/TUF gibi özel eğriyi destekleyen modellerde. Eğriyi bilgisayarın kendisi yürütür ve son nokta her zaman en geç 95 °C'de %100'dür. Histerezis ayarı burada kullanılmaz.
- **Klavye parlaklığı ve şarj sınırı:** sürücünün desteklediği modellerde. Bazı modeller yalnızca %60, %80 ve %100 sınırını kabul eder.
- **Klavye rengi:** yalnızca `kbd_rgb_mode` sunan modellerde (çoğunlukla TUF). USB üzerinden yönetilen ROG Aura klavyelerin rengi değişmez.
- `asusctl` ya da ROG Control Center kuruluysa ikisi aynı ayarları yönetir; yalnızca birini kullan.

Bilgisayarın desteklemediği özellikler pencerede soluk görünür ve altta yazılır.

## AMD işlemciler

Sıcaklık (`k10temp`), performans modları ve CPU Artışı desteklenir. CPU güç sınırı (PL1/PL2) yalnızca Intel'de çalışır.

## Arka plan kullanımı

Pencere kapalıyken arayüz ve servis birlikte bir çekirdeğin yaklaşık %0,05'ini kullanır. Özel fan eğrisi ya da yer paylaşımı açıkken biraz artar.

## Güvenlik

- Modül yalnızca Slayer X7T-5060'ta doğrulanmış EC adreslerine, sınırlı değerler yazar. Başka modelde bu adreslerin anlamı farklı olabilir.
- Servis kapanır, çöker ya da 10 saniye yanıt vermezse ve uykuya geçerken modül fanı fabrika kontrolüne döndürür.
- 95 °C ve üzerinde özel eğri ne olursa olsun fan %100 çalışır.

## Yapı

- `kernel/`: `/dev/slayer_ec` çekirdek modülü (DKMS)
- `slayer_helper/daemon.py`: root servis, Unix soketi üzerinden JSON
- `slayer_helper/gui.py`, `fans.py`, `extra.py`: ana pencere, Fanlar ve Güç, Ek Ayarlar
- `slayer_helper/widgets.py`: orijinal G-Helper görünümü (renk, düğme, kaydırıcı)
- `tests/`: `python3 -m unittest discover -s tests`

Günlük: `journalctl -u slayer-helper`
