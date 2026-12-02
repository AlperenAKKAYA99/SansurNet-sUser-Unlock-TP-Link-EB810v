# SansurNet sUser Unlock — GitHub Yükleme ve Paket Yayın Raporu (`Beta v0.9.0`)

Bu rapor, **SansurNet sUser Unlock** projesini resmi GitHub deposuna (`https://github.com/AlperenAKKAYA99/SansurNet-sUser-Unlock-TP-Link-EB810v`) temiz, güvenli ve eksiksiz yüklemeniz için hazırlanmış tam kontrol listesidir.

---

## 1. GitHub Depo Ayarları (Repository Setup)

- **Repository Name:** `SansurNet-sUser-Unlock-TP-Link-EB810v`
- **Repository URL:** `https://github.com/AlperenAKKAYA99/SansurNet-sUser-Unlock-TP-Link-EB810v`
- **About / Description (309 / 350 karakter):**

```text
TP-Link EB810v router'larda yerel TR-069/CWMP ACS üzerinden sUser (Süper Yönetici) erişimini açan, tarayıcısız saf Python masaüstü aracı. User/Admin yetki ayrımı, SSH/Telnet yönetimi, gizli-maskeli CWMP ayarları, canlı XML/log takibi ve otomatik ACS geri yükleme desteğiyle Windows, macOS ve Linux'ta çalışır.
```

- **Website:** `https://alperenakkaya.dev`
- **Topics (Etiketler):** `tplink`, `eb810v`, `tr-069`, `cwmp`, `suser`, `superadmin`, `python`, `tkinter`, `cross-platform`, `router`
- **Pre-release Kutucuğu:** Sürüm `Beta v0.9.0` (`0.9.0b1`) olduğu için GitHub Release oluştururken **"Set as a pre-release"** kutucuğunu işaretleyin.

---

## 2. Git Deposuna (`git push`) Yüklenecek Dosyaların Tam Listesi

Aşağıdaki dosyalar kaynak kod, çapraz platform başlatıcıları, CI otomasyonu ve `README.md` vitrin görselleri için **mutlaka Git'e yüklenmelidir**:

### Kök Dizin (Root)
- `README.md` — Ekran görüntülü ana tanıtım ve kullanım sayfası
- `LICENSE.txt` — Atıf ve yapılan değişikliklerin commit ile paylaşımı şartlı lisans dosyası
- `DISCLAIMER.md` — Kapsamlı eğitim amaçlı kullanım ve yasal sorumluluk reddi
- `build.py` — OS seçmeli paketleyici (`--os windows|macos|linux|all`, `--native`, `--clean`)
- `pyproject.toml` — Paket meta verileri (`0.9.0b1` ve resmi depo URL'leri)
- `requirements.txt` — Bağımlılık beyanı (saf stdlib / opsiyonel not)
- `run.py` — Ana uygulama giriş noktası
- `config.example.json` — Şifresiz örnek ayar şablonu
- `Baslat.bat` — Windows çift tık başlatıcı
- `Baslat-macOS.command` — macOS çift tık başlatıcı
- `baslat-linux.sh` — Linux başlatıcı betiği
- `.gitignore` — Hassas ve geçici dosyaları dışlama kuralları

### Çekirdek Uygulama (`suser_unlock/`)
- `suser_unlock/__init__.py` — Genel API ve sürüm sabitleri (`__version__ = "0.9.0b1"`, `__version_display__ = "Beta v0.9.0"`)
- `suser_unlock/__main__.py` — `python -m suser_unlock` çalıştırıcısı
- `suser_unlock/desktop_ui.py` — Varsayılan tarayıcısız saf Python masaüstü arayüzü
- `suser_unlock/ui_server.py` — Arka uç iş yöneticisi (`UiController`) ve yedek yerel web sunucusu
- `suser_unlock/workflow.py` — `probe`, `unlock`, `cwmp`, `services`, `restore`, `revert`, `verify` iş akışları
- `suser_unlock/acs.py` — HTTP/1.1 Keep-Alive TR-069 ACS sunucusu
- `suser_unlock/http_router.py` — Saf Python router HTTP/GDPR istemcisi
- `suser_unlock/tp_crypto.py` — Saf Python AES-128-CBC & RSA-512 kripto katmanı
- `suser_unlock/browser.py` — Router istemci soyutlaması / opsiyonel Playwright desteği
- `suser_unlock/net.py` — Windows / macOS / Linux ağ adaptörü, gateway ve port araçları
- `suser_unlock/cli.py` — Komut satırı arayüzü (`--version` dahil)
- `suser_unlock/config.py` — `Settings` yapılandırma doğrulaması
- `suser_unlock/logging_utils.py` — Günlükleme yardımcıları

### Arayüz Varlıkları (`suser_unlock/ui/`)
- `suser_unlock/ui/index.html`
- `suser_unlock/ui/app.css`
- `suser_unlock/ui/app.js`
- `suser_unlock/ui/logo_dark.png`
- `suser_unlock/ui/logo_light.png`
- `suser_unlock/ui/sansur_net.ico`
- `suser_unlock/ui/sansur_net.png`

### README Vitrin Görselleri (`docs/images/`)
- `docs/images/01-modem-girisi-dark.png`
- `docs/images/02-standart-user-yetki.png`
- `docs/images/03-superadmin-ozellikler.png`
- `docs/images/04-cwmp-gizli-gorunum.png`
- `docs/images/05-islem-ve-gunluk.png`
- `docs/images/06-ag-ayarlar-light.png`

### Paketleme, CI ve Testler
- `.github/workflows/build.yml` — `v*` etiketi veya elle tetikleme ile Windows/macOS/Linux derleme iş akışı
- `scripts/build_release.py` — Çoklu platform paket üreticisi
- `tests/__init__.py`
- `tests/test_core.py` — Birim ve masaüstü arayüzü doğrulama testleri

---

## 3. Git'e KESİNLİKLE Yüklenmemesi Gereken Dosya ve Klasörler

### `.gitignore` Tarafından Otomatik Engellenenler (Yerel Çalışma & Derleme Çıktıları)
- `.suser_data/` (`preferences.json`, `suser_unlock.log`) — Yerel arayüz tercihleri ve loglar
- `dist/` — Paket çıktıları (Git yerine **GitHub Releases** sekmesine yüklenir!)
- `suser_unlock/__pycache__/` ve `*.pyc` — Python derleme önbelleği
- `build/`, `*.egg-info/`, `*.spec` — Paketleme geçici klasörleri
- `config.json` — Modem şifresi içerebilen kişisel ayar dosyası
- `suser_unlock.restore.json`, `acs_requests/`, `*.log` — Router state, ham XML ve çalışma günlükleri

### Dikkat Edilmesi Gereken Ek Klasör/Dosyalar (`.gitignore`'da Olmayanlar)
- `.agent/` (`skills/`, `workflows/`) — Geliştirme ortamı yardımcı ajan şablonları; projeyle ilgisi olmadığından **Git'e eklemeyin** (veya `.gitignore` içine `.agent/` ekleyin).
- `github.md` (bu rapor dosyası) — Sadece size rehber olması için oluşturuldu; repoda kalmasını istemiyorsanız `git push` öncesi hariç tutabilir veya silebilirsiniz.

---

## 4. GitHub Releases (Paket Yayını) Altına Yüklenecek Dosyalar

GitHub'da **Releases → Draft a new release** (örnek tag: **`v0.9.0b1`** veya **`v0.9.0-beta`**) oluşturduğunuzda `dist/` klasöründeki şu **7 dosyanın tamamını** sürükleyip yayın varlıklarına (**Attach binaries**) ekleyin:

| Dosya Adı (`dist/`) | Boyut (Bayt) | Kullanım Amacı | SHA-256 Özeti |
| --- | ---: | --- | --- |
| `suser-unlock-windows.zip` | 245.153 | **Windows** son kullanıcı paketi (`.pyz` + `Baslat.bat` + kılavuz) | `755d72801c3fb81250bf2add11dde3bc8928fe81225dfa105391d063de31861e` |
| `suser-unlock-macos.tar.gz` | 244.472 | **macOS** son kullanıcı paketi (`.pyz` + `Baslat-macOS.command`) | `1104dba492c0d3f901b6a8bc905228ecadca68aba9dd76713dc1f3ad679dc36c` |
| `suser-unlock-linux.tar.gz` | 244.384 | **Linux** son kullanıcı paketi (`.pyz` + `baslat-linux.sh`) | `93dc696d2c93d1a39dfc707eaddf144f8a1915117f50a509d3084982cfb12b80` |
| `suser-unlock.pyz` | 235.783 | Evrensel tek dosya Python 3.10+ uygulaması | `2ef1ecc0623d1e270c2200deddb1f462cd997e0506426851e62f382c33b02739` |
| `suser_unlock-0.9.0b1-py3-none-any.whl` | 245.568 | `pip install` için Wheel paketi | `02f0d4d9cf165c5f6ad394c67a4eb31dda8e0862f7c4945d36182ccb0c155e0f` |
| `suser_unlock-0.9.0b1.tar.gz` | 257.357 | Kaynak dağıtım arşivi (`sdist`) | `9bf3ee90e0b86e6e5cc8d1ad5ebf5722f49fea18ed1dbbbc06b61a0b31831d39` |
| `SHA256SUMS.txt` | 562 | Tüm paketlerin doğrulama özet listesi | — |

### Python Kurulmamış Cihazlar İçin Native (`.exe` / macOS / Linux) İkililer
`.github/workflows/build.yml` iş akışı `v*` biçiminde bir tag push edildiğinde (örneğin `git tag v0.9.0b1` + `git push origin v0.9.0b1`) otomatik çalışır ve 3 işletim sistemi için tek dosyalık PyInstaller çıktılarını üretir:
- `native-windows` (`suser-unlock-windows-*.exe`)
- `native-macos` (`suser-unlock-macos-*`)
- `native-linux` (`suser-unlock-linux-*`)

İsterseniz GitHub Actions çalıştıktan sonra üretilen bu artifact'ları indirip `Release` sayfasına ekleyebilirsiniz.

---

## 5. Örnek GitHub Release Notu (Kopyala-Yapıştır)

```markdown
## SansurNet sUser Unlock — Beta v0.9.0

TP-Link EB810v için tarayıcısız, saf Python masaüstü uygulaması.

### Öne Çıkanlar
- Saf Python / Tkinter masaüstü arayüzü (Chrome/Edge/Playwright gerektirmez)
- **User / Admin Yetki Ayrımı:** Standart `User` ile `sUser` şifre sıfırlama; Süper Yönetici (`sUser`) ile SSH (22), Telnet (2323) ve CWMP yönetimi
- Gizlilik odaklı maskeli CWMP alanı + satır içi **Göster / Gizle** ve **Kopyala**
- Otomatik ACS yedeği (`suser_unlock.restore.json`) ve geri yükleme koruması
- Koyu Mod / Açık Mod desteği (`Windows`, `macOS`, `Linux`)

### Hangi Dosyayı İndirmeliyim?
- **Windows:** `suser-unlock-windows.zip` (İçindeki `Baslat.bat` dosyasına çift tıklayın)
- **macOS:** `suser-unlock-macos.tar.gz` (`Baslat-macOS.command`)
- **Linux:** `suser-unlock-linux.tar.gz` (`./baslat-linux.sh`)
- **Geliştiriciler / CLI:** `suser-unlock.pyz` veya `pip install suser_unlock-0.9.0b1-py3-none-any.whl`
```

---

## 6. Yükleme Komutları (PowerShell)

```powershell
# 1. Gereksiz yerel klasörlerin eklenmediğinden emin olun
git init
git add .gitignore README.md LICENSE.txt DISCLAIMER.md build.py pyproject.toml requirements.txt run.py config.example.json Baslat.bat Baslat-macOS.command baslat-linux.sh
git add .github/ scripts/ tests/ docs/ suser_unlock/

# 2. Yüklenecek dosyaları son kez gözden geçirin (.agent/, .suser_data/, dist/ olmamalı!)
git status

# 3. İlk commit ve GitHub'a gönderim
git commit -m "Release Beta v0.9.0: SansurNet sUser Unlock"
git branch -M main
git remote add origin https://github.com/AlperenAKKAYA99/SansurNet-sUser-Unlock-TP-Link-EB810v.git
git push -u origin main

# 4. GitHub Actions CI & Release tetiklemek için beta etiketi gönderin
git tag v0.9.0b1
git push origin v0.9.0b1
```
