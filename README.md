# OZD Server

**Türkçe** · [English](README.en.md)

**Sürüm 1.1.1** · **Geliştirici Sadık Özdoğan**

OZD Server, temiz bir Ubuntu sunucusunda seçtiğin WordPress veya Joomla sitesini
HTTPS ile tek komutla kurar. Nginx, Apache veya Nginx + Apache ile çalışır. MySQL veya
MariaDB veya PostgreSQL ve PHP-FPM yapılandırmasını da kurar. Hosting paneli gerektirmez.

## Kurulumdan önce

- Temiz bir Ubuntu 22.04, 24.04 veya 26.04 LTS sunucusu ve yönetici yetkili SSH erişimi gerekir.
- DNS sağlayıcında alan adının `A` kaydını sunucunun genel IPv4 adresine
  yönlendir. Varsayılan kurulum için `www` kaydını da ana alan adına bir
  `CNAME` ile bağla veya aynı IP adresine yönlendir. Bir `AAAA` kaydı
  yayımlıyorsan IPv6 adresi de bu sunucuya ulaşmalı.
- Sertifika doğrulaması için 80/TCP, HTTPS erişimi için 443/TCP açık olmalı.
  Mevcut SSH erişimini koru. Güvenlik duvarı varsayılan olarak değiştirilmez.

## 1. ZIP'i sunucuya aktar ve doğrula

GitHub **Releases** bölümünden `ozd-server-1.1.1.zip` ve
`ozd-server-1.1.1.zip.sha256` dosyalarını indir. Dosyalar Windows'ta
**İndirilenler** klasöründeyse şu komutları CMD'de çalıştır. `ubuntu` ve
`203.0.113.10` örnek değerlerdir. Kendi SSH kullanıcını ve IP adresini yaz.

```cmd
scp "%USERPROFILE%\Downloads\ozd-server-1.1.1.zip" ubuntu@203.0.113.10:~/
scp "%USERPROFILE%\Downloads\ozd-server-1.1.1.zip.sha256" ubuntu@203.0.113.10:~/
ssh ubuntu@203.0.113.10
```

SSH oturumunda iki dosyanın bulunduğu dizine geç ve ZIP'i doğrulayıp aç.
Sunucunda `unzip` yoksa önce `sudo apt-get update && sudo apt-get install -y unzip` çalıştır.

```bash
cd ~
sha256sum -c ozd-server-1.1.1.zip.sha256 &&
unzip -t ozd-server-1.1.1.zip &&
unzip ozd-server-1.1.1.zip &&
cd ozd-server
```

## 2. WordPress veya Joomla'yı HTTPS ile kur

Bu komutu ZIP'ten çıkan `ozd-server` dizininde çalıştır. `example.com`
yerine kendi ana alan adını yaz. Root olarak bağlıysan `sudo` gerekmez.

ZIP'i başka bir dizine açtıysan `install.sh` dosyasının tam yolunu
vererek dizin değiştirmeden çalıştırabilirsin.

```bash
sudo bash /path/to/ozd-server/install.sh example.com --app joomla
```

### WordPress

```bash
sudo bash install.sh example.com
```

WordPress yönetim paneli `https://www.example.com/wp-admin/` adresinde açılır.

### Joomla

```bash
sudo bash install.sh example.com --app joomla
```

Joomla yönetim paneli `https://www.example.com/administrator/` adresinde açılır.
OZD Server, PHP 8.3 ve üzeri için Joomla 6.2.1 paketini, Ubuntu 22.04'ün
varsayılan PHP 8.1'i için Joomla 5.4.11 paketini seçer. Resmî paketin SHA-256
değerini doğrular ve paketteki kurulum komutunu çalıştırır. Joomla başlangıçta
İngilizce kurulur. Türkçe dil paketini yönetim panelinden ekleyebilirsin.

Kurulum, seçtiğin uygulamanın kullanıcı adını, e-posta adresini ve yönetici
parolasını sorar. Joomla için girdiğin parola en az 12 karakter olmalı.
Parola yazarken terminalde karakter görünmez. Boş bırakırsan kurulum
güçlü bir parola üretir ve yalnızca root'un erişebildiği dosyanın yolunu
gösterir. E-posta adresi Let’s Encrypt kaydında da kullanılır.

Varsayılan yapı Nginx, MySQL ve Ubuntu'nun varsayılan PHP sürümünü kullanır.
Sertifika ana alan adını ve `www` adresini kapsar. Sitenin ana adresi
`https://www.example.com/` olur. Sertifika yenilemesini Certbot zamanlayıcısı yürütür.

`www` kullanmayacaksan başlangıçta şu seçeneği ver. Ana alan adının DNS
kaydı yeterlidir.

```bash
sudo bash install.sh example.com --app joomla --no-www
```

Kurulum yarıda kalırsa `sudo ozd-server status` ile son aşamaya bak. Sorunu
giderdikten sonra aynı kurulum komutunu aynı profille çalıştır. Kurulum
tamamlanmışsa mevcut site ve yönetici hesabı kullanılır.

1.1.0'dan geçerken 1.1.1 paketindeki `install.sh` dosyasını mevcut sunucu
profilinle ve alan adı vermeden çalıştır. Ardından boş bir alan adına
`ozd-server joomla install` komutuyla Joomla ekleyebilirsin.

## Kurulum seçenekleri ve yönetim

| İşlem | Komut |
| --- | --- |
| Kurulum planını göster | `bash install.sh example.com --dry-run` |
| Joomla kurulum planını göster | `bash install.sh example.com --app joomla --dry-run` |
| Hazır OZD Server'a Joomla sitesi ekle | `sudo ozd-server joomla install example.com --email admin@example.com --ssl --www` |
| Sunucuyu değişiklik yapmadan kontrol et | `sudo bash install.sh example.com --check-host` |
| Apache ve MariaDB ile kur | `sudo bash install.sh example.com --web apache --db mariadb` |
| Nginx + Apache ve PHP 8.4 ile kur | `sudo bash install.sh example.com --web proxy --php 8.4 --php-sury` |
| Yalnızca sunucu bileşenlerini kur | `sudo bash install.sh --config config.example.json` |
| Servis ve site durumunu göster | `sudo ozd-server status` |
| Mevcut siteye `www` dahil SSL ekle | `sudo ozd-server ssl install example.com --email admin@example.com --www` |
| PHP eklentilerini listele veya kur | `sudo ozd-server php list` / `sudo ozd-server php install` |
| PHP-FPM süreç sınırını ayarla | `sudo ozd-server fpm example.com --max-children 10` |
| Python sanal ortamı oluştur ve bağımlılıkları kur | `sudo ozd-server python install example.com --requirements /srv/ozd/example.com/requirements.txt` |
| Ubuntu paket güncellemelerini yönet | `sudo ozd-server update` / `sudo ozd-server update --apply` |
| Siteyi ve veritabanını yedekle | `sudo ozd-server backup example.com` |

PHP 8.3, 8.4 ve 8.5 yeni kurulumda `--php` ile seçilebilir. Seçtiğin sürüm
mevcut APT kaynaklarında yoksa `--php-sury` üçüncü taraf paket kaynağına izin
verir. WordPress dili varsayılan olarak Türkçedir. İngilizce kurulum için
`--locale en_US` kullanabilirsin.

WP-CLI, pakette sabitlenen sürüm ve SHA-256 değeriyle doğrulanır. WordPress kurulumu
`/usr/local/bin/wp` yolunda güvenilir bir kurulum varsa onu kullanabilir.
Joomla seçildiğinde OZD Server Joomla'nın kendi CLI aracını kullanır.
Otomasyon için `--unattended --email admin@example.com --admin siteadmin`
seçenekleri kullanılabilir. Bu durumda parola oluşturulur ve root'a özel
dosyaya yazılır.

Harici DNS kullanıyorsan yeni sunucuda 53/TCP ve 53/UDP'yi açman gerekmez.
OZD Server temel BIND bölgesi oluşturabilir. Alan adı delegasyonu ve ikinci
nameserver eşitlemesi ayrıca yönetilir. Site yedekleri yerel, root'a özel
dosyalardır. Geri yükleme ve uzak depolama ayrıca yönetilir.

## İsteğe bağlı site ayarları

Kurulum sırasında site başlığı, açıklama ve saat dilimi sorulsun istiyorsan
`--configure` ekle. Bir soruyu Enter ile geçersen varsayılan değer kullanılır.
Başlık verilmezse alan adı kullanılır. Değerleri komut satırından da verebilirsin.
Aşağıdaki ilk komutta `--app joomla` seçeneğini kaldırarak WordPress kurabilirsin.

```bash
sudo bash install.sh example.com --app joomla --configure
sudo bash install.sh example.com --app joomla --title "Örnek Site" --description "Site açıklaması" --timezone Europe/Istanbul
```

## WordPress ve Joomla günlük yönetimi

Komutları sunucudaki herhangi bir dizinden çalıştırabilirsin. OZD Server,
alan adından siteyi ve PHP sürümünü bulur ve CMS komutunu site kullanıcısıyla
çalıştırır. `settings` seçeneksiz çağrıldığında başlığı, açıklamayı ve saat
dilimini gösterir. Yalnızca verdiğin ayarlar değiştirilir.

| İşlem | Komut |
| --- | --- |
| WordPress ayarlarını göster | `sudo ozd-server wordpress settings example.com` |
| WordPress başlığını ve saat dilimini değiştir | `sudo ozd-server wordpress settings example.com --title "Yeni Başlık" --timezone Europe/Istanbul` |
| WordPress temalarını listele | `sudo ozd-server wordpress cli example.com theme list` |
| WordPress teması yükle ve etkinleştir | `sudo ozd-server wordpress cli example.com theme install twentytwentyfive --activate` |
| WordPress eklentisi yükle ve etkinleştir | `sudo ozd-server wordpress cli example.com plugin install wordpress-seo --activate` |
| WordPress eklentilerini listele | `sudo ozd-server wordpress cli example.com plugin list` |
| Joomla ayarlarını göster | `sudo ozd-server joomla settings example.com` |
| Joomla başlığını ve açıklamasını değiştir | `sudo ozd-server joomla settings example.com --title "Yeni Başlık" --description "Site açıklaması"` |
| Joomla şablonlarını listele | `sudo ozd-server joomla cli example.com extension:list --type=template` |
| Joomla eklentilerini listele | `sudo ozd-server joomla cli example.com extension:list` |
| Joomla şablonunu veya eklentisini ZIP’ten yükle | `sudo ozd-server joomla cli example.com extension:install --path=/srv/ozd/example.com/paket.zip` |
| Joomla eklentisini kimliğiyle etkinleştir | `sudo ozd-server joomla cli example.com extension:enable 123` |

WordPress'te kurulum komutları yerel ZIP yolu da kabul eder. Yerel paketi
site kullanıcısının okuyabileceği bir dizine koy. Örnek Joomla eklenti
kimliği olan `123` yerine `extension:list` çıktısındaki kimliği kullan.
Joomla'da yüklenen şablonu varsayılan yapmak için yönetim panelindeki
**Site Şablon Stilleri** ekranını kullan. Joomla CLI'nin ayar yazma
biçimi nedeniyle `settings` değerlerinde `=` veya tek başına `true`
ve `false` kullanılamaz.

## PostgreSQL ve veritabanı profilleri

Yeni kurulumda `--db mysql`, `--db mariadb` veya `--db postgresql` seçebilirsin.
Joomla üçüyle çalışır. WordPress için MySQL veya MariaDB seç.

| İşlem | Komut |
| --- | --- |
| Yeni sunucuda Joomla ve PostgreSQL kur | `sudo bash install.sh example.com --app joomla --db postgresql` |
| Yeni sunucuda yalnızca PostgreSQL profilli altyapıyı kur | `sudo bash install.sh --db postgresql` |
| Mevcut OZD Server’a PostgreSQL ve PHP sürücüsünü ekle | `sudo ozd-server postgresql install` |
| Ek PostgreSQL kullanan yeni Joomla sitesi aç | `sudo ozd-server joomla install joomla.example.com --database postgresql --email admin@example.com --ssl` |
| PostgreSQL veritabanıyla boş bir PHP sitesi aç | `sudo ozd-server site create app.example.com --database postgresql` |

Mevcut sunucuya PostgreSQL eklediğinde yeni site için motor seçebilirsin.
`ozd-server status` her sitenin veritabanı motorunu gösterir. Mevcut
veritabanlarının taşınması ayrı bir işlemdir. Joomla'nın
PostgreSQL yedeği `ozd-server backup` ile SQL olarak alınır.

## Web sunucusu, PHP ve Composer

| İşlem | Komut |
| --- | --- |
| Etkin web servislerinin durumunu göster | `sudo ozd-server service status web` |
| Web yapılandırmasını doğrula | `sudo ozd-server service check web` |
| Web ayarlarını doğrula ve yeniden yükle | `sudo ozd-server service reload web` |
| Nginx ayarlarını doğrula | `sudo ozd-server service check nginx` |
| Apache ayarlarını doğrula | `sudo ozd-server service check apache` |
| PHP-FPM ayarlarını doğrula ve yeniden yükle | `sudo ozd-server service reload php` |
| Bir sitenin PHP-FPM ayarlarını göster | `sudo ozd-server fpm example.com` |
| İsteğe bağlı PHP uzantılarını listele | `sudo ozd-server php list` |
| İsteğe bağlı PHP uzantılarını kur | `sudo ozd-server php install imagick redis` |
| İlk kurulumda Composer’ı da kur | `sudo bash install.sh example.com --app joomla --with-composer` |
| Mevcut sunucuya Composer kur | `sudo ozd-server composer install` |
| Siteye Composer kütüphanesi ekle | `sudo ozd-server composer require example.com psr/log` |
| Sitenin Composer bağımlılıklarını kur | `sudo ozd-server composer install example.com` |

Nginx site ayarları `/etc/nginx/sites-enabled/ALAN_ADI.conf`, Apache
site ayarları `/etc/apache2/sites-enabled/ALAN_ADI.conf` altında bulunur.
PHP-FPM havuzları `/etc/php/SÜRÜM/fpm/pool.d/` altındadır. OZD Server,
site yapılandırmasını yeniden oluşturduğu işlemlerde yönettiği dosyaları
yeniler. PHP-FPM süreç ayarlarını kalıcı yapmak için `ozd-server fpm` kullan.

Composer isteğe bağlıdır ve Ubuntu paketinden kurulur. Kütüphane komutları
sitenin PHP sürümü ve kullanıcı hesabıyla çalışır. `composer.json`,
`composer.lock` ve `vendor/` dosyaları web kökü dışındaki
`/srv/ozd/example.com/php-libraries/` dizinindedir. Uygulama kendi kodundan
oradaki `vendor/autoload.php` dosyasını yükleyebilir. Kütüphane komutları
Composer eklentilerini ve kurulum betiklerini devre dışı bırakır.

## Canlı kurulum ekranları

Aşağıdaki gerçek terminal ekranları, sürüm adayının Ubuntu 24.04 üzerindeki
Nginx, MySQL ve PHP 8.3 testinden alınmıştır. Diğer profillerin canlı test
durumu [sürüm kontrol listesinde](docs/RELEASE-CHECKLIST.md) ele alınır.

![Terminal çıktısı WordPress kurulumunu, ana alan adı ile www için iki adı kapsayan sertifikayı ve www HTTPS ana adresini gösteriyor.](docs/images/installation-complete.png)

**DNS doğrulaması.** İki yetkili nameserver aynı IPv4 adresini döndürdü.

![İki yetkili nameserver, ozdwp.com.tr alan adının A kaydını aynı IPv4 adresiyle yanıtlıyor.](docs/images/dns-verification.png)

## Test ve yayın

Yerel testleri `python3 -m unittest discover -s tests -v` komutuyla çalıştır.
GitHub Actions ayrıca elle başlatılan bir Ubuntu 24.04 VM kurulum testi
içerir. İş akışında WordPress veya Joomla seçilebilir. VM testi yerel sertifika kullanır.

Git deposunda `bash scripts/build-release.sh` bir ZIP ve SHA-256 dosyası
üretir. GitHub'a gönderilen `v1.1.1` etiketi bu dosyalarla bir Release taslağı
oluşturur. [Değişiklikler](CHANGELOG.tr.md) · [Sürüm notları](docs/releases/1.1.1.md)

## İletişim

- Geliştirici **Sadık Özdoğan** · [WordPress.org profili](https://profiles.wordpress.org/sadikozdogan/)
- [E-posta ile iletişim](mailto:sadikefsane.06@gmail.com) · `sadikefsane.06@gmail.com`
- [WordPress teknik rehberleri](https://www.sadikozdogan.com.tr)
- [Programlama Evi — programlama yazıları ve kod örnekleri](https://www.programlamaevi.com.tr)

## Lisans

OZD Server, GNU Genel Kamu Lisansı sürüm 2 veya sonraki bir sürümü
(GPL-2.0-or-later) kapsamında dağıtılır. [Lisans metni](COPYING)
