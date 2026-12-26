# G-Helper: Slayer X7T-5060

[G-Helper](https://github.com/seerge/g-helper)'ın **GameGaraj Slayer X7T-5060** (Uniwill / Tongfang) dizüstü bilgisayarına uyarlanmış hâli. İki sürümü var:

| Sürüm | Klasör | Teknoloji |
|---|---|---|
| **Linux** (Slayer Helper) | [`linux/`](linux/) | Python, GTK 3, çekirdek modülü |
| **Windows** | [`app/`](app/) | C#, .NET 10, Windows Forms |

*English: an unofficial port of G-Helper to the GameGaraj Slayer X7T-5060 (Uniwill/Tongfang) laptop, for Windows and Linux. The Linux app is a rewrite with the same look; its interface is in Turkish.*

<p align="center">
  <img src="docs/slayer-linux.png" alt="Linux sürümü: ana pencere ile Fanlar ve Güç" width="820">
</p>

> [!WARNING]
> Bu yazılım bilgisayarın gömülü denetleyicisine (EC) yazar. **Yalnızca Slayer X7T-5060'ta denendi**, başka modelde kullanma. Linux kurulumu başka modelde çalışmayı reddeder. Kullanım sorumluluğu sana aittir, hiçbir garanti verilmez.

## Özellikler

- Sessiz / Dengeli / Turbo ve kendi modların; prizde ve pilde otomatik geçiş
- 8 noktalı fan eğrisi, CPU güç sınırı (PL1/PL2), CPU artışı, GPU frekans ayarı
- Eko / Standart / Ultimate / İyileştirilmiş ekran kartı modları
- Pil şarj sınırı, klavye rengi ve parlaklığı, FN-Lock
- 60 / 180 Hz geçişi, yer paylaşımı, termal kayıt ve rapor
- Arka planda çok hafif: pencere kapalıyken bir çekirdeğin yaklaşık %0,05'i

## Linux kurulumu

Linux Mint 22.3 (Cinnamon, X11) için hazırlandı.

```bash
git clone <depo adresi>
cd <depo klasörü>/linux
sudo ./install.sh
```

Secure Boot, özellik ayrıntıları, komut satırı ve kaldırma için: [linux/README.md](linux/README.md)

## Windows sürümünü derleme

.NET 10 SDK ile Windows'ta:

```powershell
dotnet publish app/GHelper.sln -c Release -r win-x64 -p:PublishSingleFile=true --no-self-contained
```

Bu modelde otomatik güncelleme kapalıdır: orijinal G-Helper sürümleri Slayer desteği içermez ve bu uyarlamanın üzerine yazardı.

## Bilinen sınırlar

- Windows sürümünde **Fn+F5** yerine **Win+F5** kullanılıyor; Linux'ta ikisi de çalışır.
- Linux'ta Eko ve Ultimate geçişi yeniden başlatma ister.
- Yer paylaşımı FPS göstermez.
- Linux'ta kısayol ve klavye ışığı zaman aşımı Cinnamon'a, ekran hızı X11'e bağlıdır.

## Teşekkür ve lisans

Özgün uygulama [seerge/g-helper](https://github.com/seerge/g-helper), geliştiricisi Serge ve katkıda bulunanlar. Bu depo resmî G-Helper projesiyle bağlantılı değildir; Slayer ile ilgili sorunları lütfen oraya bildirme. Özgün belgeler [`docs/`](docs/) klasöründe.

[GPL-3.0](LICENSE) ile lisanslıdır. `linux/kernel/` içindeki çekirdek modülü GPL-2.0'dır.
