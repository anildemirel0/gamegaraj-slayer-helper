# Slayer Helper

**GameGaraj Slayer X7T-5060 için hafif, açık kaynaklı kontrol uygulaması.** Fanları, performans modlarını, şarj sınırını ve klavye ışığını tek küçük pencereden yönetir. Windows ve Linux'ta çalışır.

**[Windows için indir](https://github.com/anildemirel0/gamegaraj-slayer-helper/releases)** · **[Linux kurulumu](#linux-kurulumu)** · **[Özellikler](#özellikler)**

<p align="center">
  <img src="docs/slayer-linux.png" alt="Slayer Helper: ana pencere ile Fanlar ve Güç (Linux sürümü)" width="820">
</p>

> [!WARNING]
> Bu yazılım bilgisayarın gömülü denetleyicisine (EC) yazar. **Yalnızca Slayer X7T-5060'ta denendi**, başka modelde kullanma. Program bunu kendisi engellemez ve donanım ayarlarını değiştirir. Kullanım sorumluluğu sana aittir, hiçbir garanti verilmez.

## Neden Slayer Helper?

GameGaraj Control Center kendi bilgisayarımda sistemi gereğinden fazla yoruyor, arka planda çok kaynak kullanıyordu. Fan hızını ya da şarj sınırını ayarlamak için bu kadar yük gerekmemeli. Bu yüzden [G-Helper](https://github.com/seerge/g-helper)'ı temel alıp bu bilgisayara uyarladım; aynı temel işleri yapan, arka planda neredeyse fark edilmeyen bir uygulama ortaya çıktı. Herkes kullanabilsin diye açık kaynak olarak paylaşıyorum.

- **Hafif:** Kaynak kullanımını olabildiğince düşük tutmak bu uygulamanın ilk hedefi. Ölçümler aşağıda.
- **Sade:** Windows'ta kurulum sihirbazı ve hesap açma yok. Modlar, fanlar ve şarj sınırı tek pencerede.
- **Kontrol sende:** Fan eğrisini, güç sınırlarını ve modları kendine göre ayarlarsın.
- **Güvenli fan kontrolü:** Uygulama çökerse fanlar bilgisayarın kendi kontrolüne döner. Özel eğri açıkken sıcaklık 95 °C'ye ulaşırsa eğri ne olursa olsun fanlar tam hıza çıkar.
- **Açık kaynak:** Kodun tamamı burada. İnceleyebilir, değiştirebilir ve katkıda bulunabilirsin.

### Kaynak kullanımı

| Sürüm | İşlemci | Bellek |
|---|---|---|
| **Windows** | Bir çekirdeğin yaklaşık %0,5'i (toplam işlemcinin yaklaşık %0,02'si) | Yaklaşık 46 MB |
| **Linux** | Bir çekirdeğin yaklaşık %0,05'i | Ölçülmedi |

<sub>Slayer X7T-5060'ta ölçüldü. Windows: özel fan eğrisi çalışırken 50 saniyelik ortalama, fan koruma süreci dahil. Linux: pencere kapalı, özel fan eğrisi kapalı. Koşullar farklı olduğu için iki satır birbiriyle karşılaştırılmamalı; sonuç kullanıma göre değişir.</sub>

## Özellikler

| | |
|---|---|
| **Performans** | Sessiz, Dengeli, Turbo ve kendi modların; prizde ve pilde otomatik geçiş |
| **Fanlar** | 8 noktalı fan eğrisi, fan devri ve sıcaklık takibi |
| **Güç** | CPU güç sınırı (PL1/PL2), CPU artışı, GPU frekans ayarı |
| **Ekran kartı** | Eko, Standart, Ultimate ve İyileştirilmiş modlar |
| **Pil** | Şarj sınırı |
| **Klavye** | Renk, parlaklık, FN-Lock; **Fn+F5** ve **Win+F5** ile touchpad'i açıp kapatma |
| **Ekran** | 60 / 180 Hz geçişi |
| **İzleme** | Yer paylaşımı, termal kayıt ve rapor |

## Windows kurulumu

1. [Releases](https://github.com/anildemirel0/gamegaraj-slayer-helper/releases) sayfasından `Slayer-Helper-Windows-x64.zip` dosyasını indir. **Code > Download ZIP** ve "Source code" dosyaları yalnızca kaynak koddur, içlerinde program yoktur.
2. Zip'i kalıcı bir klasöre çıkar.
3. `SlayerHelper.exe` dosyasını aç ve Windows'un yönetici izni penceresinde **Evet**'i seç. Fan kontrolü ve otomatik başlatma için bu izin gerekir.
4. İlk kurulumda **Başlangıçta Çalıştır** ve **Fan Eğrisini Uygula** açık gelir. İstemezsen işaretlerini kaldırabilirsin.

Windows 11 (64 bit), [.NET 10 Desktop Runtime (x64)](https://dotnet.microsoft.com/download/dotnet/10.0) ve GameGaraj'ın kendi sürücüleri gerekir. Program imzalı olmadığı için Windows uyarı gösterebilir.

İki program aynı donanımı yönetmeye çalışmasın diye Slayer Helper açılırken GameGaraj Control Center'ın arka plan servisini durdurur ve otomatik başlamasını kapatır. Control Center silinmez.

## Linux kurulumu

Slayer dışında ASUS dizüstüler ve AMD işlemciler için de destek vardır, ama bunlar gerçek bilgisayarda henüz denenmedi. Ayrıntılar: [linux/README.md](linux/README.md#asus)

**Yalnızca Linux Mint 22.3'te (Cinnamon, X11) çalıştırıldı ve denendi.** Diğer Linux dağıtımlarında ve masaüstlerinde denenmedi, çalışıp çalışmayacağı bilinmiyor.

```bash
git clone https://github.com/anildemirel0/gamegaraj-slayer-helper.git
cd gamegaraj-slayer-helper/linux
sudo ./install.sh
```

Secure Boot, özellik ayrıntıları, komut satırı ve kaldırma için: [linux/README.md](linux/README.md)

## Sürümler

| Sürüm | Klasör | Teknoloji |
|---|---|---|
| **Windows** | [`app/`](app/) | C#, .NET 10, Windows Forms |
| **Linux** | [`linux/`](linux/) | Python, GTK 3, çekirdek modülü |

*English: Slayer Helper is a lightweight, open-source control app for the GameGaraj Slayer X7T-5060 (Uniwill/Tongfang) laptop, for Windows and Linux. It is an unofficial port of [G-Helper](https://github.com/seerge/g-helper), made as a lighter alternative to the vendor's control center. The Linux interface is in Turkish.*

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

- **Windows:** şarjın %80'de durması, şarj sınırı %100 iken Fn+F5, uzun süreli yük altında fanlar.
- **Linux:** ASUS dizüstüler, AMD işlemciler, Linux Mint dışındaki dağıtımlar, Eko ve Ultimate geçişi, şarjın %80'de durması.

## Teşekkür ve lisans

Özgün uygulama [seerge/g-helper](https://github.com/seerge/g-helper), geliştiricisi Serge ve katkıda bulunanlar. Özgün projeyi beğendiysen [geliştiricisini destekle](https://g-helper.com/support).

Bu depo resmî G-Helper projesiyle, GameGaraj ile ya da ASUS ile bağlantılı değildir; adlar yalnızca uyumluluğu belirtmek için geçer. Slayer ile ilgili sorunları lütfen G-Helper'a bildirme. Özgün belgeler [`docs/`](docs/) klasöründe.

[GPL-3.0](LICENSE) ile lisanslıdır. `linux/kernel/` içindeki çekirdek modülü GPL-2.0'dır.

<sub>Slayer X7T-5060 uyarlaması: Anıl Demirel</sub>
