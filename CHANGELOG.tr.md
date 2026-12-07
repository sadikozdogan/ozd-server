# Değişiklikler

**Türkçe** · [English](CHANGELOG.md)

## 1.1.1

- WordPress ve Joomla için isteğe bağlı kurulum ayarları, günlük yönetim ve yerleşik CLI erişimi eklendi.
- Joomla ve boş siteler için PostgreSQL profili, mevcut sunucuya PostgreSQL ekleme ve SQL yedekleme desteği eklendi.
- Web sunucusu ve PHP-FPM doğrulama ve yeniden yükleme komutları ile isteğe bağlı Composer kütüphaneleri eklendi.

- `install.sh ALAN_ADI --app joomla` ile sunucu bileşenlerini, Joomla'yı ve HTTPS'i tek komutla kurma desteği eklendi.
- Hazır bir OZD Server sunucusuna `ozd-server joomla install` ile Joomla sitesi eklenebilir.
- PHP sürümüne uygun resmî Joomla paketi SHA-256 ile doğrulanır. Uygulama, siteye ait PHP-FPM havuzu ve veritabanıyla çalışır.
- Ubuntu VM testine Joomla seçeneği eklendi.

## 1.1.0

- GitHub dağıtımı için Türkçe ve İngilizce kurulum kılavuzları, gerçek test ekranları ve iki dilli sürüm notları.
- Sürüm numarası CLI, ZIP adı ve Git etiketiyle eşleştirildi.

## 1.1.0-rc.4

- Sunucu bileşenleri, WordPress ve SSL tek komutta kurulur.
- Kurulum WordPress hesap bilgilerini sorar ve kimlik bilgilerini çıktıda gizler.
- Varsayılan ana adres `www` kullanır. `--no-www` seçeneği eklendi.
- GitHub Release taslağına ZIP ve SHA-256 dosyası eklenir.

## 1.1.0-rc.3

- Site kurulumunda ve eklenti kurulumunda PHP-FPM yapılandırması, Ubuntu'daki sürüme özel çalıştırılabilir dosyayla denetlenir.

## 1.1.0-rc.2

- OZD Server kurulum ve CLI markası ile GPL-2.0-or-later lisansı eklendi.
- `www` adresi aynı sertifikaya ve web yapılandırmasına eklenebilir.
- PHP 8.3, 8.4 ve 8.5 seçimi, siteye özel PHP-FPM ayarları ve eklenti menüsü eklendi.
- Ubuntu paket bakımı ve siteye özel Python sanal ortamı eklendi.

## 1.1.0-rc.1

- Salt okunur sunucu kontrolü, yönetici yetkisi gerektirmeyen kurulum planı ve JSON profilleri eklendi.
- Kurulum aşaması ve servis sağlığı gösteriliyor.
- PHP-FPM, sanal site ve DNS yapılandırmaları denetleniyor. Yükleme başarısız olursa önceki yapılandırma geri konuyor.
- WordPress yedekleme komutu ve isteğe bağlı günlük yedekleme zamanlayıcısı örnekleri eklendi.
- Sabitlenen WP-CLI indirmesi için doğrulanmış SHA-256 değeri gerekiyor.
- Root'a ait ACME dizini, doğrulanan yapılandırma yazımı ve sürüm testleri eklendi.
- Tüm sistemin geri alınması, otomatik geri yükleme ve gerçek Ubuntu yayını bu sürüm adayının doğrulama kapsamı dışındaydı.
