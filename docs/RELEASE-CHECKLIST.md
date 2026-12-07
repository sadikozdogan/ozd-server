# Sürüm kontrol listesi

**Türkçe** · [English](RELEASE-CHECKLIST.en.md) · [OZD Server](../README.md)

1.1.0 testinde Ubuntu 24.04, Nginx, MySQL ve PHP 8.3 ile tek komutlu WordPress ve Let's
Encrypt kurulumu gerçek bir test VPS'sinde doğrulandı. Diğer profil
kombinasyonları, otomatik sertifika yenilemesi ve yedekten geri yükleme
ayrı doğrulama gerektirir.

1. Yerel birim testlerini çalıştır.

   ```bash
   python3 -m unittest discover -s tests -v
   ```

2. Ubuntu 22.04, 24.04 ve 26.04 üzerinde temiz test VM'leri kullan. Nginx,
   Apache ve Nginx + Apache profillerini MySQL ve MariaDB ile ayrı ayrı
   dene. Her test için geri dönülebilir bir VM anlık görüntüsü al.
3. GitHub Actions'ta **Ubuntu 24.04 kurulumu / Ubuntu 24.04 installation**
   iş akışını elle başlat. Aynı testi ayrılmış bir Ubuntu VM'sinde
   doğrudan da çalıştırabilirsin. Bu test yerel bir sertifikayla web,
   seçilen uygulamayı, TLS'yi, PHP-FPM'i, BIND'i, Python'u ve yedek çıktısını denetler.

   ```bash
   sudo OZD_DISPOSABLE_VM=yes bash tests/smoke-ubuntu.sh nginx mysql
   sudo OZD_DISPOSABLE_VM=yes OZD_APP=joomla bash tests/smoke-ubuntu.sh nginx mysql
   sudo OZD_DISPOSABLE_VM=yes OZD_APP=joomla OZD_NO_WWW=true bash tests/smoke-ubuntu.sh apache mariadb
   sudo OZD_DISPOSABLE_VM=yes OZD_APP=joomla bash tests/smoke-ubuntu.sh nginx postgresql
   ```

   Her örnek için ayrı ve temiz bir VM kullan.
4. Paket indirme kesintisinden ve web sunucusunun yapılandırma yükleme
   hatasından sonra aynı komutla devam etmeyi doğrula. Önceden çalışan
   sitenin yapılandırmasını kontrol et.
5. Denetimindeki bir test alan adıyla canlı HTTPS, `www`, `--no-www` ve
   Certbot deneme yenilemesini doğrula. `AAAA` kaydı yayımlanıyorsa IPv6'dan da test et.
6. Yedeği ayrı bir VM'de aç, SQL'i içe aktar ve dosya izinlerini, uygulamanın
   yönetim panelini, kalıcı bağlantıları ve ana sayfayı doğrula.
7. UFW seçeneğini konsol erişimi olan bir test VM'sinde dene ve SSH
   bağlantısının açık kaldığını doğrula.
8. `VERSION`, `ozd-server --version` ve Git etiketinin eşleştiğini
   doğrula. Yayın taslağındaki ZIP ve SHA-256 dosyalarını kontrol et.

   ```bash
   bash scripts/build-release.sh
   cd dist
   sha256sum -c ozd-server-1.1.1.zip.sha256
   unzip -t ozd-server-1.1.1.zip
   ```
