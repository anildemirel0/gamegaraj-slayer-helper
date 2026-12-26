# Slayer Helper: GameGaraj Slayer X7T-5060

[G-Helper](https://github.com/seerge/g-helper)'ın **GameGaraj Slayer X7T-5060** (Uniwill / Tongfang) dizüstü bilgisayarı için gayriresmî uyarlaması. İki sürümü var:

| Sürüm | Klasör | Teknoloji |
|---|---|---|
| **Linux** (Slayer Helper) | [`linux/`](linux/) | Python, GTK 3, çekirdek modülü |
| **Windows** (Slayer Helper) | [`app/`](app/) | C#, .NET 10, Windows Forms |

**Windows için indir:** [Releases](https://github.com/anildemirel0/gamegaraj-slayer-helper/releases) sayfasındaki `Slayer-Helper-Windows-x64.zip` · **Linux için:** [kurulum komutları](#linux-kurulumu)

*English: an unofficial port of G-Helper to the GameGaraj Slayer X7T-5060 (Uniwill/Tongfang) laptop, for Windows and Linux. The Linux app is a rewrite with the same look; its interface is in Turkish.*

<p align="center">
  <img src="docs/slayer-linux.png" alt="Linux sürümü: ana pencere ile Fanlar ve Güç" width="820">
</p>

> [!WARNING]
> Bu yazılım bilgisayarın gömülü denetleyicisine (EC) yazar. **Yalnızca Slayer X7T-5060'ta denendi**, başka modelde kullanma. Linux kurulumu başka modelde çalışmayı reddeder. Kullanım sorumluluğu sana aittir, hiçbir garanti verilmez.

## Özellikler

- Sessiz / Dengeli / Turbo ve kendi modların; prizde ve pilde otomatik geçiş
- 8 noktalı fan eğrisi (uygulama çökerse fanlar bilgisayara geri verilir), CPU güç sınırı (PL1/PL2), CPU artışı, GPU frekans ayarı
- Eko / Standart / Ultimate / İyileştirilmiş ekran kartı modları
- Pil şarj sınırı, klavye rengi ve parlaklığı, FN-Lock
- **Fn+F5** ve **Win+F5** ile touchpad'i açıp kapatma
- 60 / 180 Hz geçişi, yer paylaşımı, termal kayıt ve rapor
- Arka planda çok hafif: pencere kapalıyken bir çekirdeğin yaklaşık %0,05'i

## Linux kurulumu

Linux Mint 22.3 (Cinnamon, X11) için hazırlandı.

```bash
git clone https://github.com/anildemirel0/gamegaraj-slayer-helper.git
cd gamegaraj-slayer-helper/linux
sudo ./install.sh
```

Secure Boot, özellik ayrıntıları, komut satırı ve kaldırma için: [linux/README.md](linux/README.md)

## Windows kurulumu

1. [Releases](https://github.com/anildemirel0/gamegaraj-slayer-helper/releases) sayfasından `Slayer-Helper-Windows-x64.zip` dosyasını indir. **Code > Download ZIP** ve "Source code" dosyaları yalnızca kaynak koddur, içlerinde program yoktur.
2. Zip'i kalıcı bir klasöre çıkar.
3. `SlayerHelper.exe` dosyasına sağ tıklayıp **Yönetici olarak çalıştır**'ı seç.
4. Windows ile açılması için **Başlangıçta Çalıştır** kutusunu işaretle.

Windows 11 (64 bit), [.NET 10 Desktop Runtime (x64)](https://dotnet.microsoft.com/download/dotnet/10.0) ve GameGaraj'ın kendi sürücüleri gerekir. Program imzalı olmadığı için Windows uyarı gösterebilir.

## Windows sürümünü derleme

.NET 10 SDK ile Windows'ta:

```powershell
dotnet publish app/GHelper.sln -c Release -r win-x64 -p:PublishSingleFile=true --no-self-contained
```

Çıkan program: `app/bin/x64/Release/net10.0-windows/win-x64/publish/SlayerHelper.exe`. Ayarlar ve günlük `%AppData%\GHelper` klasöründe kalır.

Çalışması için üreticinin **UWACPIDriver** sürücüsü kurulu olmalıdır. Windows'ta GameGaraj'ın kendi sürücüleriyle gelir; kapalı kaynaklı olduğu için bu depoda yoktur.

Bu modelde otomatik güncelleme kapalıdır: orijinal G-Helper sürümleri Slayer desteği içermez ve bu uyarlamanın üzerine yazardı.

## Bilinen sınırlar

- Linux'ta Eko ve Ultimate geçişi yeniden başlatma ister.
- Yer paylaşımı FPS göstermez.
- Linux'ta kısayol ve klavye ışığı zaman aşımı Cinnamon'a, ekran hızı X11'e bağlıdır.

## Henüz denenmeyenler

- **Windows:** şarj sınırı %100 iken Fn+F5, uzun süreli yük altında fanlar.
- **Linux:** Eko ve Ultimate geçişi, şarjın %80'de durması.

## Teşekkür ve lisans

Özgün uygulama [seerge/g-helper](https://github.com/seerge/g-helper), geliştiricisi Serge ve katkıda bulunanlar. Özgün projeyi beğendiysen [geliştiricisini destekle](https://g-helper.com/support).

Bu depo resmî G-Helper projesiyle, GameGaraj ile ya da ASUS ile bağlantılı değildir; adlar yalnızca uyumluluğu belirtmek için geçer. Slayer ile ilgili sorunları lütfen G-Helper'a bildirme. Özgün belgeler [`docs/`](docs/) klasöründe.

[GPL-3.0](LICENSE) ile lisanslıdır. `linux/kernel/` içindeki çekirdek modülü GPL-2.0'dır.

<sub>Slayer X7T-5060 uyarlaması: Anıl Demirel</sub>
