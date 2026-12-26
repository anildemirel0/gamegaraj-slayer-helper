"""Arayüz dili: sistem Türkçeyse Türkçe, değilse İngilizce.

Kaynak metinler Türkçedir ve sözlüğün anahtarıdır. Servis iletileri de Türkçe gelir,
`_` onları arayüzde çevirir; `{}` değişken yerini gösterir.
"""

import functools
import os
import re

EN = {
    # modlar
    "Sessiz": "Silent",
    "Dengeli": "Balanced",
    "Serin": "Cool",
    "Eko": "Eco",
    "Standart": "Standard",
    "İyileştirilmiş": "Optimized",
    "Sadece iGPU": "iGPU only",
    "Ayrıcalıklı dGPU": "dGPU exclusive",
    "Özel": "Custom",
    # ana pencere
    "Performans Modu": "Performance Mode",
    "Performans Modu: {}{}": "Performance Mode: {}{}",
    "GPU Modu": "GPU Mode",
    "GPU Modu: {}": "GPU Mode: {}",
    "Fanlar + Güç": "Fans + Power",
    "Laptop Ekranı": "Laptop Screen",
    "Laptop Ekranı: {}": "Laptop Screen: {}",
    "Otomatik": "Auto",
    "Yer Paylaşımı": "Overlay",
    "Laptop Klavyesi": "Laptop Keyboard",
    "Kapalı": "Off",
    "Sabit": "Static",
    "Renk": "Color",
    "Ek Özellikler": "Extra",
    "Pil Şarj Limiti": "Battery Charge Limit",
    "Pil Şarj Limiti: %{}": "Battery Charge Limit: {}%",
    "Tek seferlik %100'e kadar şarj": "One time charge to 100%",
    "Başlangıçta Çalıştır": "Run on Startup",
    "Güncellemeler": "Updates",
    "Çıkış": "Quit",
    "Göster": "Show",
    "Vazgeç": "Cancel",
    "Sürüm: {}": "Version: {}",
    "Deşarj: {}W": "Discharging: {}W",
    "Şarj: {}W": "Charging: {}W",
    "Şarj: %{}": "Charge: {}%",
    "Pil Sağlığı: %{}": "Battery Health: {}%",
    "Değiştiriliyor…": "Changing…",
    "Değişiklik yeniden başlatınca etkinleşir": "The change takes effect after a restart",
    "Klavye rengi": "Keyboard color",
    "G-Helper'ın GameGaraj Slayer için Linux uyarlaması":
        "Linux port of G-Helper for the GameGaraj Slayer",
    "Pil tasarrufu için dGPU devre dışı bırakılır": "Disables dGPU to save battery",
    "dGPU her zaman açık kalır": "Keeps dGPU always on",
    "Dizüstü ekranı doğrudan dGPU üstünden çalışır FPS artar":
        "Routes laptop screen to dGPU, maximizing FPS",
    "dGPU kullanılmadığında uyur, gerekince açılır": "dGPU sleeps when idle and wakes when needed",
    "Pil tasarrufu için 60Hz kullanılır, şarja takıldığında eski haline gelir":
        "Sets 60Hz to save battery, and back when plugged in",
    "Pil tasarrufu için 60Hz yenileme hızı": "60Hz refresh rate to save battery",
    "En düşük gecikme için en yüksek yenileme hızı": "Max refresh rate for lower latency",
    "Bu değişiklik için bilgisayarı yeniden başlatmanız gerekir.":
        "You need to restart the computer for this change.",
    "\nEko modunda harici ekran çıkışı ve NVIDIA kullanılamaz.":
        "\nExternal display output and NVIDIA are unavailable in Eco mode.",
    "GPU Modu {} olarak değiştirilsin mi?": "Change GPU Mode to {}?",
    "Değiştir": "Change",
    # desteklenmeyenler ve hatalar
    "EC modülü yüklenmedi": "EC module not loaded",
    "fan, klavye ışığı ve şarj sınırı": "fans, keyboard backlight and charge limit",
    "ekran kartı modu": "graphics mode",
    "Turbo güç profili (Dengeli kullanılır)": "Turbo power profile (Balanced is used)",
    "Bu bilgisayarda desteklenmiyor: ": "Not supported on this computer: ",
    "Ekran kartı": "Graphics",
    "GPU ayarı": "GPU tuning",
    "Güç profili": "Power profile",
    "CPU Artışı": "CPU Boost",
    "Güç sınırı": "Power limit",
    "Klavye": "Keyboard",
    "Şarj sınırı": "Charge limit",
    "Sensörler": "Sensors",
    "Ağ uyandırma": "Network wake",
    "NVIDIA hizmeti": "NVIDIA service",
    "Ayarlar": "Settings",
    "Ekran: {}": "Screen: {}",
    "Ayarlar kaydedilemedi: {}": "Could not save settings: {}",
    "Mod komutu çalıştırılamadı: {}": "Could not run the mode command: {}",
    "Güncellemeler açılamadı: {}": "Could not open updates: {}",
    "Başlangıçta çalıştır: {}": "Run on startup: {}",
    # Fanlar ve Güç
    "Fanlar ve Güç": "Fans and Power",
    "Düşük": "Low",
    "Orta": "Medium",
    "Yüksek": "High",
    "Çok düşük": "Very Low",
    "Çok yüksek": "Very High",
    "En İyi Güç Verimliliği": "Best Power Efficiency",
    "En İyi Performans": "Best Performance",
    "Devre dışı": "Disabled",
    "Etkin": "Enabled",
    "Güç Modu": "Power Mode",
    "Güç Sınırları (PPT)": "Power Limits (PPT)",
    "Sürekli (PL1)": "Sustained (PL1)",
    "Güç Sınırlarını Uygula": "Apply Power Limits",
    "Mod Komutu": "Mode Command",
    "Bu moda geçince çalışacak komut": "Command to run when switching to this mode",
    "GPU Ayarları": "GPU Settings",
    "Çekirdek Frekans Dengesi": "Core Clock Offset",
    "Bellek Frekans Dengesi": "Memory Clock Offset",
    "Çekirdek Frekans Sınırı": "Core Clock Limit",
    "GPU Ayarlarını Uygula": "Apply GPU Settings",
    "Aşırı değerler sürücünün çökmesine yol açabilir.": "Extreme values may crash the driver.",
    "Varsayılan": "Default",
    "Yeni özel mod ekle": "Add a custom mode",
    "Modu yeniden adlandır": "Rename mode",
    "Özel modu sil": "Delete custom mode",
    "Fan Eğrileri: {}": "Fan Curves: {}",
    "Fan Eğrileri: Dengeli": "Fan Curves: Balanced",
    "Histerezis Artış": "Hysteresis Up",
    "Histerezis Azalış": "Hysteresis Down",
    "Termal Kayıt": "Thermal Log",
    "Rapor": "Report",
    "Fabrika Ayarları": "Factory Defaults",
    "Fan Eğrisini Uygula": "Apply Fan Curve",
    "{}°C  %{}": "{}°C  {}%",
    "Ön ayar: {}": "Preset: {}",
    "Bu modun fan, güç ve GPU ayarları varsayılana dönecek.":
        "This mode's fan, power and GPU settings will return to defaults.",
    "Sıfırla": "Reset",
    "İptal": "Cancel",
    "Tamam": "OK",
    "Yeni Özel Mod": "New Custom Mode",
    "Modu Yeniden Adlandır": "Rename Mode",
    '"{}" modu silinsin mi?': 'Delete the "{}" mode?',
    "Modu Sil": "Delete Mode",
    "Sil": "Delete",
    "Termal kayıt başlatılamadı": "Could not start the thermal log",
    "Mod: {}": "Mode: {}",
    "Durdur · {}": "Stop · {}",
    # Ek Ayarlar
    "Ek Ayarlar": "Extra Settings",
    "Sol üst": "Top left",
    "Sağ üst": "Top right",
    "Sol alt": "Bottom left",
    "Sağ alt": "Bottom right",
    "Tuş Atamaları": "Key Bindings",
    "Komut": "Command",
    "Laptop Aydınlatması": "Laptop Backlight",
    "Parlaklık": "Brightness",
    "Arka ışığı kapanma süresi (Şarj / Pil, sn)": "Backlight timeout (plugged in / battery, s)",
    "Fişe takılıyken Arka Işık Zaman Aşımı": "Backlight timeout when plugged in",
    "Pildeyken Arka Işık Zaman Aşımı": "Backlight timeout when on battery",
    "Günlüğü aç": "Open log",
    "Diğer": "Other",
    "PCIe Bağlantı Durumu Yönetimini devre dışı bırak (şarjda)":
        "Disable PCIe Link State Management (plugged in)",
    "Uyku sırasında ağın bilgisayarı uyandırmasını devre dışı bırak":
        "Stop the network from waking the computer during sleep",
    "dGPU durumuna göre NVIDIA hizmetlerini durdur/başlat":
        "Stop/Start NVIDIA services based on dGPU state",
    "Uygulama penceresini her zaman en üstte tut": "Keep app window always on top",
    "Otomatik Clamshell Modunu Aç": "Auto Toggle Clamshell Mode",
    "Harici monitör bağlıyken kapak kapanınca uyumaz":
        "Does not sleep when the lid closes with an external monitor connected",
    "Güç kaynağına göre performans modu": "Performance mode by power source",
    "Şarj:": "Plugged in:",
    "Pil:": "Battery:",
    "Yer Paylaşımı Konumu": "Overlay Position",
    "Slayer Helper Günlüğü": "Slayer Helper Log",
    "Yükleniyor…": "Loading…",
    "Günlük okunamadı": "Could not read the log",
    "Günlük okunamadı: {}": "Could not read the log: {}",
    "Kayıt bulunamadı.": "No entries found.",
    # tuş eylemleri
    "Touchpad'i Aç/Kapat": "Toggle Touchpad",
    "Ses Azalt": "Volume Down",
    "Ses Arttır": "Volume Up",
    "Sesi Kapat": "Volume Mute",
    "Mikrofonu Sustur": "Mute Mic",
    "Klavye Işığını Azalt": "Keyboard Brightness Down",
    "Klavye Işığını Arttır": "Keyboard Brightness Up",
    "Klavye Rengini Değiştir": "Change Keyboard Color",
    "Ekran Görüntüsü": "Screenshot",
    "Oynat / Duraklat": "Play / Pause",
    "Ekranı Kapat": "Turn Off Screen",
    "Ekranı Kilitle": "Lock Screen",
    "Ekran Parlaklığını Azalt": "Screen Brightness Down",
    "Ekran Parlaklığını Arttır": "Screen Brightness Up",
    "FN-Lock'u Aç/Kapat": "Toggle FN-Lock",
    "G-Helper'ı Aç": "Open G-Helper",
    "Tuş ataması yalnızca Cinnamon masaüstünde çalışır":
        "Key binding only works on the Cinnamon desktop",
    "Mikrofon kapalı": "Microphone off",
    "Mikrofon açık": "Microphone on",
    "FN-Lock açık": "FN-Lock on",
    "FN-Lock kapalı": "FN-Lock off",
    # termal rapor
    "Termal Rapor": "Thermal Report",
    "Oturumlar": "Sessions",
    "Klasörü Aç": "Open Folder",
    "CPU   Maks {}°C   Ort {}°C   >90°C %{}": "CPU   Max {}°C   Avg {}°C   >90°C {}%",
    "GPU   Maks {}°C   Ort {}°C   >85°C %{}": "GPU   Max {}°C   Avg {}°C   >85°C {}%",
    "Fan   Maks {} RPM": "Fan   Max {} RPM",
    "PWM   Maks {}/200  (%{})": "PWM   Max {}/200  ({}%)",
    "Süre  {}   Örnek {}": "Time  {}   Samples {}",
    "Olaylar  {}": "Events  {}",
    # komut satırı
    "yalnızca tepsi simgesiyle başlat": "start with only the tray icon",
    "MOD": "MODE",
    "performans modunu değiştir": "change the performance mode",
    "sonraki performans moduna geç": "switch to the next performance mode",
    "durumu JSON olarak yazdır": "print the status as JSON",
    "Fn+F5'e atanmış eylemi çalıştır": "run the action assigned to Fn+F5",
    # servis iletileri
    "Servise erişim izni yok (sudo grubunda olmalısın)":
        "No permission to access the service (you must be in the sudo group)",
    "Slayer Helper servisi çalışmıyor": "The Slayer Helper service is not running",
    "Servisle iletişim kurulamadı: {}": "Could not communicate with the service: {}",
    "Bilinmeyen hata": "Unknown error",
    "{} {} ile {} arasında olmalı": "{} must be between {} and {}",
    "{} doğru/yanlış olmalı": "{} must be true/false",
    "{} geçersiz": "{} is invalid",
    "Geçersiz performans modu": "Invalid performance mode",
    "Geçersiz güç profili": "Invalid power profile",
    "Renk [kırmızı, yeşil, mavi] olmalı": "Color must be [red, green, blue]",
    "PL2, PL1'den küçük olamaz": "PL2 cannot be lower than PL1",
    "Çekirdek ofseti": "Core offset",
    "Bellek ofseti": "Memory offset",
    "Çekirdek sınırı": "Core limit",
    "Mod adı": "Mode name",
    "Fan eğrisi": "Fan curve",
    "Histerezis": "Hysteresis",
    "Otomatik mod": "Automatic mode",
    "Tam şarj": "Full charge",
    "Seçenek": "Option",
    "Geçersiz özel mod": "Invalid custom mode",
    "Ayar dosyası bozuk: {}": "Settings file is corrupt: {}",
    "Eğri {} noktadan oluşmalı": "The curve must have {} points",
    "Nokta [sıcaklık, hız] olmalı": "A point must be [temperature, speed]",
    "Eğri değerleri tam sayı olmalı": "Curve values must be integers",
    "Eğri değeri aralık dışında": "Curve value out of range",
    "Sıcaklık artmalı, hız azalmamalı": "Temperature must rise and speed must not fall",
    "RAPL güç sınırı bu sistemde yok": "RAPL power limits are not available on this system",
    "EC fan arızası bildirdi, kontrol EC'ye bırakıldı":
        "The EC reported a fan fault; control returned to the EC",
    "Fan yazılamıyor, kontrol EC'ye bırakıldı: {}":
        "Could not write the fan speed; control returned to the EC: {}",
    "Bilinmeyen komut": "Unknown command",
    "Eksik değer: {}": "Missing value: {}",
    "Daha fazla özel mod eklenemez": "No more custom modes can be added",
    "Hazır modlar değiştirilemez": "Built-in modes cannot be changed",
    "Bilinmeyen seçenek": "Unknown option",
    "Geçersiz ekran kartı modu": "Invalid graphics mode",
    "Ekran kartı modu zaten değiştiriliyor": "The graphics mode is already being changed",
    "İstek çok büyük": "Request is too large",
    "İstek bir JSON nesnesi olmalı": "Request must be a JSON object",
    "EC aygıtı yok": "EC device not found",
    "EC 0x{} okunamadı": "Could not read EC 0x{}",
    "NVIDIA kütüphanesi yok: {}": "NVIDIA library not found: {}",
    "bu işlemcide açılıp kapatılamıyor": "cannot be switched on this processor",
}


def _turkish():
    for name in ("SLAYER_HELPER_LANG", "LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"):
        value = os.environ.get(name)
        if value:
            return value.lower().startswith("tr")
    return False


TURKISH = _turkish()
_TEMPLATES = [
    (re.compile("(.*)".join(map(re.escape, key.split("{}"))), re.DOTALL), value)
    for key, value in EN.items() if "{}" in key
]


@functools.lru_cache(maxsize=512)
def english(text):
    """Metnin İngilizcesi; sözlükte yoksa kendisi."""
    if text in EN:
        return EN[text]
    for pattern, value in _TEMPLATES:
        match = pattern.fullmatch(text)
        if match:
            return value.format(*(EN.get(part, part) for part in match.groups()))
    return text


def _(text):
    return text if TURKISH else english(text)
