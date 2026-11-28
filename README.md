# OZD Server

**Türkçe** · [English](README.en.md)

**Sürüm 1.1.0** · **Geliştirici Sadık Özdoğan**

OZD Server, temiz bir Ubuntu sunucusunda WordPress ve HTTPS kurulumunu tek
komutla yapar. Nginx, Apache veya Nginx + Apache ile çalışır. MySQL veya
MariaDB ve PHP-FPM yapılandırmasını da kurar. Hosting paneli gerektirmez.

## Kurulumdan önce

- Temiz bir Ubuntu 22.04, 24.04 veya 26.04 LTS sunucusu ve yönetici yetkili SSH erişimi gerekir.
- DNS sağlayıcında alan adının `A` kaydını sunucunun genel IPv4 adresine
  yönlendir. Varsayılan kurulum için `www` kaydını da ana alan adına bir
  `CNAME` ile bağla veya aynı IP adresine yönlendir. Bir `AAAA` kaydı
  yayımlıyorsan IPv6 adresi de bu sunucuya ulaşmalı.
- Sertifika doğrulaması için 80/TCP, HTTPS erişimi için 443/TCP açık olmalı.
  Mevcut SSH erişimini koru. Güvenlik duvarı varsayılan olarak değiştirilmez.

## 1. ZIP'i sunucuya aktar ve doğrula

GitHub **Releases** bölümünden `ozd-server-1.1.0.zip` ve
`ozd-server-1.1.0.zip.sha256` dosyalarını indir. Dosyalar Windows'ta
**İndirilenler** klasöründeyse şu komutları CMD'de çalıştır. `ubuntu` ve
`203.0.113.10` örnek değerlerdir. Kendi SSH kullanıcını ve IP adresini yaz.

```cmd
scp "%USERPROFILE%\Downloads\ozd-server-1.1.0.zip" ubuntu@203.0.113.10:~/
scp "%USERPROFILE%\Downloads\ozd-server-1.1.0.zip.sha256" ubuntu@203.0.113.10:~/
ssh ubuntu@203.0.113.10
```

SSH oturumunda iki dosyanın bulunduğu dizine geç ve ZIP'i doğrulayıp aç.
Sunucunda `unzip` yoksa önce `sudo apt-get update && sudo apt-get install -y unzip` çalıştır.

```bash
cd ~
sha256sum -c ozd-server-1.1.0.zip.sha256 &&
unzip -t ozd-server-1.1.0.zip &&
unzip ozd-server-1.1.0.zip &&
cd ozd-server
```

## 2. WordPress ve HTTPS kurulumunu başlat

Bu komutu ZIP'ten çıkan `ozd-server` dizininde çalıştır. `example.com`
yerine kendi ana alan adını yaz. Root olarak bağlıysan `sudo` gerekmez.

```bash
sudo bash install.sh example.com
```

Kurulum, WordPress kullanıcı adını, e-posta adresini ve yönetici parolasını
sorar. Parola yazarken terminalde karakter görünmez. Boş bırakırsan kurulum
güçlü bir parola üretir ve yalnızca root'un erişebildiği dosyanın yolunu
gösterir. E-posta adresi Let’s Encrypt kaydında da kullanılır.

Varsayılan yapı Nginx, MySQL ve Ubuntu'nun varsayılan PHP sürümünü kullanır.
Sertifika ana alan adını ve `www` adresini kapsar. WordPress'in ana adresi
`https://www.example.com/`, yönetim adresi `https://www.example.com/wp-admin/`
olur. Sertifika yenilemesini Certbot zamanlayıcısı yürütür.

`www` kullanmayacaksan başlangıçta şu seçeneği ver. Ana alan adının DNS
kaydı yeterlidir.

```bash
sudo bash install.sh example.com --no-www
```

Kurulum yarıda kalırsa `sudo ozd-server status` ile son aşamaya bak. Sorunu
giderdikten sonra aynı kurulum komutunu aynı profille çalıştır. Kurulmuş bir
WordPress sitesi bu işlemde yeniden oluşturulmaz.

## Kurulum seçenekleri ve yönetim

| İşlem | Komut |
| --- | --- |
| Kurulum planını göster | `bash install.sh example.com --dry-run` |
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

WP-CLI, pakette sabitlenen sürüm ve SHA-256 değeriyle doğrulanır. Kurulum
`/usr/local/bin/wp` yolunda güvenilir bir kurulum varsa onu kullanabilir.
Otomasyon için `--unattended --email admin@example.com --admin siteadmin`
seçenekleri kullanılabilir. Bu durumda parola oluşturulur ve root'a özel
dosyaya yazılır.

Harici DNS kullanıyorsan yeni sunucuda 53/TCP ve 53/UDP'yi açman gerekmez.
OZD Server temel BIND bölgesi oluşturabilir. Alan adı delegasyonu ve ikinci
nameserver eşitlemesi ayrıca yönetilir. Site yedekleri yerel, root'a özel
dosyalardır. Geri yükleme ve uzak depolama ayrıca yönetilir.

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
içerir. VM testi yerel sertifika kullanır.

Git deposunda `bash scripts/build-release.sh` bir ZIP ve SHA-256 dosyası
üretir. GitHub'a gönderilen `v1.1.0` etiketi bu dosyalarla bir Release taslağı
oluşturur. [Değişiklikler](CHANGELOG.tr.md) · [Sürüm notları](docs/releases/1.1.0.md)

## İletişim

- Geliştirici **Sadık Özdoğan** · [WordPress.org profili](https://profiles.wordpress.org/sadikozdogan/)
- [E-posta ile iletişim](mailto:sadikefsane.06@gmail.com) · `sadikefsane.06@gmail.com`
- [WordPress teknik rehberleri](https://www.sadikozdogan.com.tr)
- [Programlama Evi — programlama yazıları ve kod örnekleri](https://www.programlamaevi.com.tr)

## Lisans

OZD Server, GNU Genel Kamu Lisansı sürüm 2 veya sonraki bir sürümü
(GPL-2.0-or-later) kapsamında dağıtılır. [Lisans metni](COPYING)
