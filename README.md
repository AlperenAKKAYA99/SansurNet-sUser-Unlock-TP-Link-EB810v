<div align="center">

<img src="suser_unlock/ui/sansur_net.png" alt="SansurNet sUser Unlock Logo" width="88" />

# SansurNet sUser Unlock — TP-Link EB810v (`Beta v0.9.0`)

**TP-Link EB810v için tarayıcısız, saf Python masaüstü uygulaması ile TR-069 / CWMP tabanlı `sUser` (Süper Yönetici), SSH, Telnet ve CWMP yönetim aracı.**

[![Version](https://img.shields.io/badge/S%C3%BCr%C3%BCm-Beta%20v0.9.0-8b5cf6?style=for-the-badge)](https://github.com/AlperenAKKAYA99/SansurNet-sUser-Unlock-TP-Link-EB810v)
[![Python](<https://img.shields.io/badge/Python-3.10%2B%20(Saf%20Stdlib)-3776ab?style=for-the-badge&logo=python&logoColor=white>)](https://www.python.org/)
[![Platform](https://img.shields.io/badge/Platform-Windows%20%7C%20macOS%20%7C%20Linux-1e1c3a?style=for-the-badge)](#%C3%A7oklu-platform-ba%C5%9Flatma-ve-paketleme)
[![Web](https://img.shields.io/badge/Web-alperenakkaya.dev-ec4899?style=for-the-badge)](https://alperenakkaya.dev)

Projeyi faydalı bulduysanız GitHub'da **★ Star** vererek destek olabilirsiniz!

[alperenakkaya.dev](https://alperenakkaya.dev) · [GitHub Proje Sayfası](https://github.com/AlperenAKKAYA99/SansurNet-sUser-Unlock-TP-Link-EB810v) · [Lisans (LICENSE.txt)](LICENSE.txt) · [Sorumluluk Reddi (DISCLAIMER)](DISCLAIMER.md)

</div>

---

## Genel Bakış

**SansurNet sUser Unlock**, TP-Link EB810v router'ın kendi TR-069 (CWMP) istemcisini geçici olarak yerel bilgisayarınızdaki yerleşik ACS sunucusuna yönlendirip `SetParameterValues` ile `InternetGatewayDevice.User.<n>.Password` değerini güncelleyen modüler bir Python uygulamasıdır.

- **Tarayıcı Bağımlılığı Yok:** Chrome, Edge veya Playwright kurmadan doğrudan yerel pencere olarak açılır (`suser_unlock/desktop_ui.py`). Headless/CLI ortamlarda otomatik olarak yerel Web UI'a (`--web`) geçebilir.
- **Otomatik Geri Yükleme & Güvenlik:** İşlem öncesi mevcut `ManagementServer` (ACS) yapılandırması `suser_unlock.restore.json` olarak yedeklenir ve şifre değişikliği sonrası otomatik geri yazılır.
- **Rol Tabanlı Erişim Kontrolü (RBAC):** Standart `User` hesabıyla yalnızca `sUser` şifre sıfırlama açılır; SSH, Telnet ve `CWMP & Sistem` araçları gerçek Süper Yönetici (`Admin`) oturumu doğrulandığında kilitleri açar.
- **Gizlilik Odaklı CWMP Görünümü:** Tüm ACS/CR URL ve kimlik bilgileri varsayılan olarak maskelenir (`••••••`); her alanın içindeki **Göster / Gizle** veya tek tık **Kopyala** butonlarıyla güvenle yönetilir.

> [!CAUTION]
> **Eğitim Amaçlıdır — Kullanılması Tavsiye Edilmez:** Bu yazılım yalnızca eğitim ve yetkili teknik inceleme amacıyla paylaşılmıştır; aktif/üretim modemler üzerinde uygulanması tavsiye edilmez. Cihaz garantisi, İSS sözleşmesi, ağ kesintisi veya yapılandırma kaybı dahil tüm risk ve yasal sorumluluk kullanıcıya aittir. Ayrıntılar: [DISCLAIMER.md](DISCLAIMER.md)

### Doğrulandığı Cihaz

- **Model:** TP-Link EB810v (EU)
- **Firmware:** `EB810v-v1.0_260324_2525`
- **TR-069 Veri Modeli:** TR-098 (`InternetGatewayDevice:1.1`)
- **Süper Yönetici Hesabı:** `sUser` (`$.userType == "Admin"`, `loginRole = 3`)

---

## Arayüz ve Tasarım Vitrini

### 1. Modem Girişi & Canlı Ön Kontrol (`Koyu Tema`)

Program açıldığında modem erişimini (`80/443`), yerel ağ adaptörlerini ve ACS portunu (`7547`) otomatik denetler. Oturum açılmadan **Özellikler & Yama** ve **CWMP & Sistem** menüleri kilitli (`🔒`) kalır.

![Modem Girişi - Koyu Tema](docs/images/01-modem-girisi-dark.png)

### 2. Rol Bazlı Yetkilendirme: `Standart User` vs `Süper Yönetici`

|                           Standart Kullanıcı (`admin` girişi)                            |                                         Süper Yönetici (`sUser` girişi)                                          |
| :--------------------------------------------------------------------------------------: | :--------------------------------------------------------------------------------------------------------------: |
|         ![Standart User Yetki Görünümü](docs/images/02-standart-user-yetki.png)          |                     ![Süper Yönetici Tam Görünüm](docs/images/03-superadmin-ozellikler.png)                      |
| Yalnızca **`sUser` şifre kurtarma** aktiftir; SSH, Telnet ve `CWMP & Sistem` kilitlidir. | **Tüm menüler açılır:** `sUser` şifre güncelleme, **SSH (22)**, **Telnet (2323)** ve **CWMP** yönetimi aktiftir. |

### 3. CWMP & Sistem Araçları ve Canlı İşlem Günlüğü

|                                        CWMP Ayarları (Maskeli Güvenli Alanlar)                                        |                                Canlı İşlem Durumu & Teknik Günlük                                 |
| :-------------------------------------------------------------------------------------------------------------------: | :-----------------------------------------------------------------------------------------------: |
|                         ![CWMP Ayarları Gizli Görünüm](docs/images/04-cwmp-gizli-gorunum.png)                         |                   ![İşlem ve Teknik Günlük](docs/images/05-islem-ve-gunluk.png)                   |
| ACS / Connection Request alanları varsayılan olarak gizlidir; satır içi **Göster** veya **Tümünü Göster** ile açılır. | Giriş, ACS yedekleme, TR-069 yama, doğrulama ve yakalanan CWMP XML paketleri tek ekranda izlenir. |

### 4. Açık Tema, Ağ Adaptörü ve Güvenlik Duvarı (`Açık Mod`)

Tek tıkla **Koyu Mod / Açık Mod** geçişi yapılabilir; yerel ağ kartı seçimi, zaman aşımı/inform aralıkları ve işletim sistemine özel güvenlik duvarı izin komutu hazır sunulur.

![Ağ ve Ayarlar - Açık Tema](docs/images/06-ag-ayarlar-light.png)

---

## Hızlı Başlangıç

### Gereksinimler

- **Python 3.10+** (standart kütüphane dışı bağımlılık gerektirmez)
- Modem ile aynı yerel ağda (LAN) bulunan Windows, macOS veya Linux bilgisayar
- İlk kullanımda Windows Güvenlik Duvarı veya yerel güvenlik duvarında `TCP/7547` gelen bağlantısına izin verilmelidir

### Tek Tıkla Başlatma

- **Windows:** `Baslat.bat` dosyasına çift tıklayın
- **macOS:** `Baslat-macOS.command` dosyasına çift tıklayın
- **Linux:** `./baslat-linux.sh` komutunu çalıştırın

Veya doğrudan Python ile:

```powershell
python run.py
# Sadece yerel tarayıcı arayüzünü zorlamak için:
python run.py ui --web
# Sürüm bilgisi:
python run.py --version
```

İsteğe bağlı paket kurulumu:

```powershell
pip install -e .
suser-unlock --help
```

> Not: `--show-browser` hata ayıklama bayrağı yalnızca istenirse opsiyonel `playwright` (`pip install -e .[browser]`) kullanır; normal çalışmada saf Python HTTP/GDPR istemcisi yeterlidir.

---

## Komut Satırı (CLI) Kullanımı

### 1. Salt Okunur İnceleme (`probe`)

```powershell
python run.py probe --admin-user admin --admin-password "ModemWebSifreniz"
```

Giriş rolünü, maskelenmiş `DEV2_USER_CFG` bilgilerini, `ManagementServer` ayarlarını ve kritik sayfaların erişilebilirliğini raporlar.

### 2. `sUser` Şifre Sıfırlama / Açma (`unlock`)

```powershell
python run.py unlock `
  --admin-user admin `
  --admin-password "ModemWebSifreniz" `
  --target-user sUser `
  --new-password "YeniGucluSifre123"
```

- `--instance 2`: `InternetGatewayDevice.User.2` (`sUser`).
- `--new-password`: 8–32 karakter arası, boşluk içermemelidir.
- `--ssh-enable` / `--telnet-enable`: Süper Yönetici oturumu ile yerel SSH/Telnet servislerini açar.

Şifreleri komut geçmişine yazmamak için ortam değişkenlerini kullanabilirsiniz:

```powershell
$env:SUSER_ADMIN_PASSWORD = "ModemWebSifreniz"
$env:SUSER_NEW_PASSWORD   = "YeniGucluSifre123"
python run.py unlock
```

### 3. Tek Denemelik Giriş Testi (`verify`) & Geri Yükleme (`restore`)

EB810v, **5 hatalı girişten** sonra oturumu ~10 dakika kilitler. `verify` komutu bilinçli olarak yalnızca **1 deneme** yapar:

```powershell
python run.py verify --user sUser --password "YeniGucluSifre123"
```

Yarım kalan bir işlemden sonra önceki ACS ayarlarını elle geri yüklemek için:

```powershell
python run.py restore --admin-user admin --admin-password "ModemWebSifreniz"
```

### 4. JSON Ayar Dosyası ile Çalıştırma

```powershell
Copy-Item config.example.json config.json
# config.json içindeki alanları doldurun
python run.py unlock --config config.json
```

---

## Python Modülü Olarak Kullanım

```python
from suser_unlock import Settings, unlock_suser, verify_credentials

settings = Settings(
    router="192.168.0.1",
    admin_user="admin",
    admin_password="ModemWebSifreniz",
    target_user="sUser",
    new_password="YeniGucluSifre123",
    user_instance=2,
)

result = unlock_suser(settings)
print(result.ok, result.message)
print(result.acs.spv_status if result.acs else None)

check = verify_credentials(settings, user="sUser", password="YeniGucluSifre123")
print(check.ok, check.user_type)
```

---

## Nasıl Çalışır?

1. Saf Python GDPR + AES-128-CBC / RSA-512 istemcisi (`http_router.py`, `tp_crypto.py`) ile modem web arayüzüne giriş yapılır.
2. `DEV2_MANAGEMENT_SERVER` nesnesi okunur (`URL`, `periodicInformEnable`, `periodicInformInterval`, `X_TP_UrlSetByManual`) ve diske yedeklenir.
3. ACS URL geçici olarak yerel bilgisayardaki HTTP/1.1 keep-alive ACS sunucusuna (`http://<yerel-ip>:7547/`) yönlendirilir.
4. Modem `Inform` gönderdiğinde ACS `cwmp:ID` başlığını koruyarak yanıt verir, `GetParameterNames` ile `InternetGatewayDevice.User.` örneğini bulur ve `SetParameterValues` ile şifreyi günceller (`Status == 0`).
5. ACS durdurulmadan önce eski yönetim sunucusu ayarları otomatik olarak geri yüklenir.

### Root Hesabı Hakkında Not

Cihazdaki `DEV2_USER_CFG` altında `rootName` / `rootPwd` alanları görünse de firmware bu alanlara yazmayı **`9001`** koduyla reddeder. `SSH` ve `Telnet` erişimi `sUser` ile TP-Link'in cihaz yapılandırma CLI'sını açar; bu proje **Linux root kabuğu açtığını iddia etmez**, yalnızca `User` rolünden **`Superadmin` (`sUser`)** erişimini sağlar.

---

## Çoklu Platform Başlatma ve Paketleme

Windows, macOS ve Linux dağıtım paketlerini oluşturmak veya geçici kalıntıları temizlemek için:

```powershell
# Tüm işletim sistemleri + Python paketleri (Windows, macOS, Linux):
python -B build.py

# Tek işletim sistemine özel paket:
python -B build.py --os windows
python -B build.py --os macos
python -B build.py --os linux

# Önbellek, log ve yerel çalışma verilerini temizle:
python -B build.py --clean
```

Üretilen çıktılar (`dist/`):

- `suser-unlock.pyz` — Evrensel tek dosya Python 3.10+ uygulaması (`python3 suser-unlock.pyz`)
- `suser_unlock-0.9.0b1-py3-none-any.whl` ve `suser_unlock-0.9.0b1.tar.gz` — `pip` paketleri
- `suser-unlock-windows.zip`, `suser-unlock-macos.tar.gz`, `suser-unlock-linux.tar.gz` — Platforma hazır paketler
- `SHA256SUMS.txt` — Bütünlük doğrulama özetleri

---

## Sorun Giderme & Üretilen Dosyalar

| Belirti                       | Çözüm                                                                                                           |
| ----------------------------- | --------------------------------------------------------------------------------------------------------------- |
| `9001` hatası                 | Alan firmware tarafından korunuyor; ilgili işlem yalnızca yetkili rolde desteklenir.                            |
| `Inform alınmadı`             | Güvenlik duvarından `TCP/7547` portuna izin verin veya **Ağ & Ayarlar** sekmesinden doğru LAN adaptörünü seçin. |
| `port 7547 is already in use` | Portu kullanan uygulamayı kapatın veya `--acs-port 7548` seçin.                                                 |
| `406` yanıtı                  | Standart `User` rolü veya firmware kısıtlaması; `sUser` oturumu gerekebilir.                                    |
| Giriş kilidi                  | 5 hatalı deneme sonrası ~10 dk bekleyin; art arda `verify` denemeyin.                                           |

| Dosya / Klasör              | Açıklama                                                      |
| --------------------------- | ------------------------------------------------------------- |
| `suser_unlock.log`          | Zaman damgalı teknik işlem günlüğü                            |
| `suser_unlock.restore.json` | Yedeklenen eski ACS ayarları ve sonuç durumu (şifre saklamaz) |
| `acs_requests/req_*.xml`    | Yakalanan ham CWMP SOAP XML paketleri                         |

---

## Lisans (Atıf & Commit Paylaşım Şartı) ve Sorumluluk Reddi

- **Lisans ([LICENSE.txt](LICENSE.txt)):** Bu proje üzerindeki tüm kullanımlarda, fork veya türev çalışmalarda **SansurNet sUser Unlock**, geliştirici **Alperen AKKAYA (`alperenakkaya.dev`)** ve [resmi repo adresi](https://github.com/AlperenAKKAYA99/SansurNet-sUser-Unlock-TP-Link-EB810v) için **açık atıf** yapılması ve proje üzerinde yapılan **tüm değişikliklerin açık commit geçmişiyle (kamuya açık kaynak / Pull Request) paylaşılması** zorunludur.
- **Eğitim Amaçlıdır — Tavsiye Edilmez:** Yalnızca eğitim ve yetkili laboratuvar araştırması amacıyla sunulmuştur; aktif/üretim modemlerde uygulanması tavsiye edilmez.
- **Sorumluluk Reddi ([DISCLAIMER.md](DISCLAIMER.md)):** Yazılım `"OLDUĞU GİBİ"` (`AS IS`) verilir; garanti iptali, İSS sözleşme ihlali, bağlantı kesintisi, veri/yapılandırma kaybı ve doğabilecek her türlü hukuki sonuç tamamen kullanıcıya aittir.

---

<div align="center">

Geliştirici: **[alperenakkaya.dev](https://alperenakkaya.dev)** · **[SansurNet sUser Unlock (GitHub)](https://github.com/AlperenAKKAYA99/SansurNet-sUser-Unlock-TP-Link-EB810v)**

Projeyi beğendiyseniz **★ Star** bırakmayı unutmayın!

<sub>Yalnızca eğitim amaçlıdır · Atıf & Commit Paylaşım Şartlı Lisans (LICENSE.txt) · Tüm sorumluluk kullanıcıya aittir.</sub>

</div>
