# OZD Server

[Turkish](README.md) · **English**

**Version 1.1.1** · **Developer Sadık Özdoğan**

OZD Server installs your choice of WordPress or Joomla with HTTPS on a clean Ubuntu server with one
command. It supports Nginx, Apache, and Nginx in front of Apache. It also
configures MySQL, MariaDB, or PostgreSQL and PHP-FPM. No hosting panel is required.

## Before installation

- Use a clean Ubuntu 22.04, 24.04, or 26.04 LTS server with administrative SSH access.
- Point your domain's `A` record to the server's public IPv4 address at your
  DNS provider. For a default installation, add a `www` CNAME pointing to
  the main domain or point `www` to the same IP address. If you publish an
  `AAAA` record, its IPv6 address must also reach this server.
- Allow inbound TCP port 80 for certificate validation and TCP port 443 for
  HTTPS. Keep your existing SSH access open. The installer leaves the
  firewall configuration untouched by default.

## 1. Upload and verify the ZIP

Download `ozd-server-1.1.1.zip` and `ozd-server-1.1.1.zip.sha256` from GitHub
**Releases**. If the files are in your Windows Downloads folder, run these
commands in CMD. Replace the example SSH user `ubuntu` and server IP
`203.0.113.10` with your own values.

```cmd
scp "%USERPROFILE%\Downloads\ozd-server-1.1.1.zip" ubuntu@203.0.113.10:~/
scp "%USERPROFILE%\Downloads\ozd-server-1.1.1.zip.sha256" ubuntu@203.0.113.10:~/
ssh ubuntu@203.0.113.10
```

In the SSH session, open the directory containing both files, verify the ZIP,
and extract it. If `unzip` is unavailable, first run
`sudo apt-get update && sudo apt-get install -y unzip`.

```bash
cd ~
sha256sum -c ozd-server-1.1.1.zip.sha256 &&
unzip -t ozd-server-1.1.1.zip &&
unzip ozd-server-1.1.1.zip &&
cd ozd-server
```

## 2. Install WordPress or Joomla with HTTPS

Run the following command from the extracted `ozd-server` directory. Replace
`example.com` with your main domain. If your SSH session is already running
as root, omit `sudo`.

If you extracted the ZIP elsewhere, pass the full path to `install.sh`
to run it from your current directory.

```bash
sudo bash /path/to/ozd-server/install.sh example.com --app joomla
```

### WordPress

```bash
sudo bash install.sh example.com
```

The WordPress administration page is `https://www.example.com/wp-admin/`.

### Joomla

```bash
sudo bash install.sh example.com --app joomla
```

The Joomla administration page is `https://www.example.com/administrator/`.
OZD Server selects Joomla 6.2.1 for PHP 8.3 and newer, or Joomla 5.4.11 for
Ubuntu 22.04's default PHP 8.1. It verifies the SHA-256 digest of the official
package and runs its CLI installer. Joomla initially uses English. You can
install additional languages from the administration panel.

The installer prompts for the selected application's username, email address,
and administrator password. Use at least 12 characters for a Joomla password.
Password input is hidden. If you leave the password
blank, the installer generates one and shows the path to its root-only file.
The same email address is used for Let's Encrypt registration.

The default stack uses Nginx, MySQL, and Ubuntu's default PHP version. The
certificate covers the main domain and `www`. The site's primary address is
`https://www.example.com/`. The Certbot timer handles renewal.

If you want to use the main domain without `www`, run the following command
from the start. Only the main domain needs a DNS record.

```bash
sudo bash install.sh example.com --app joomla --no-www
```

If setup stops partway through, use `sudo ozd-server status` to see the last
stage. After resolving the issue, rerun the same command with the same
profile. The installer reuses the site and administrator account once the
application has been installed.

To upgrade from 1.1.0, run `install.sh` from the 1.1.1 package using your
current server profile and omit the domain. You can then run
`ozd-server joomla install` to add Joomla on an empty domain.

## Installation options and management

| Task | Command |
| --- | --- |
| Preview the installation plan | `bash install.sh example.com --dry-run` |
| Preview the Joomla installation plan | `bash install.sh example.com --app joomla --dry-run` |
| Add a Joomla site to an existing OZD Server | `sudo ozd-server joomla install example.com --email admin@example.com --ssl --www` |
| Check the host without changing it | `sudo bash install.sh example.com --check-host` |
| Install with Apache and MariaDB | `sudo bash install.sh example.com --web apache --db mariadb` |
| Install with Nginx + Apache and PHP 8.4 | `sudo bash install.sh example.com --web proxy --php 8.4 --php-sury` |
| Install only the server components | `sudo bash install.sh --config config.example.json` |
| Show service and site status | `sudo ozd-server status` |
| Add SSL, including `www`, to an existing site | `sudo ozd-server ssl install example.com --email admin@example.com --www` |
| List or install PHP extensions | `sudo ozd-server php list` / `sudo ozd-server php install` |
| Set the PHP-FPM process limit | `sudo ozd-server fpm example.com --max-children 10` |
| Create a Python virtual environment and install dependencies | `sudo ozd-server python install example.com --requirements /srv/ozd/example.com/requirements.txt` |
| Manage Ubuntu package updates | `sudo ozd-server update` / `sudo ozd-server update --apply` |
| Back up the site and database | `sudo ozd-server backup example.com` |

Use `--php` to select PHP 8.3, 8.4, or 8.5 during a fresh installation.
If the version is unavailable in your configured APT sources, `--php-sury`
permits a third-party package source. WordPress defaults to Turkish. Add
`--locale en_US` to install WordPress in English.

The installer verifies the pinned WP-CLI version against its bundled SHA-256
digest, or it can reuse an existing trusted `/usr/local/bin/wp` installation.
When Joomla is selected, OZD Server uses Joomla's bundled CLI.
Use `--unattended --email admin@example.com --admin siteadmin` for automation.
The installer generates a password and saves it to a root-only file.

When using external DNS, the new server does not need inbound TCP or UDP
port 53. OZD Server can create a basic BIND zone. Domain delegation and
secondary nameserver synchronization are managed separately. Site backups
are local, root-only files. Restore and remote storage are separate tasks.

## Optional site settings

Add `--configure` to be prompted for a site title, description, and time
zone during installation. Press Enter to use a default. The domain is
used as the title when no title is supplied. You can also pass values
directly. Omit `--app joomla` in the first example to install WordPress.

```bash
sudo bash install.sh example.com --app joomla --configure
sudo bash install.sh example.com --app joomla --title "Örnek Site" --description "Site açıklaması" --timezone Europe/Istanbul
```

## Day-to-day WordPress and Joomla administration

Run these commands from any directory on the server. OZD Server resolves
the domain to the site and its PHP version, then runs the CMS command as the
site account. Run `settings` with no options to view the title, description,
and time zone. Only the supplied settings are updated.

| Task | Command |
| --- | --- |
| View WordPress settings | `sudo ozd-server wordpress settings example.com` |
| Change the WordPress title and time zone | `sudo ozd-server wordpress settings example.com --title "Yeni Başlık" --timezone Europe/Istanbul` |
| List WordPress themes | `sudo ozd-server wordpress cli example.com theme list` |
| Install and activate a WordPress theme | `sudo ozd-server wordpress cli example.com theme install twentytwentyfive --activate` |
| Install and activate a WordPress plugin | `sudo ozd-server wordpress cli example.com plugin install wordpress-seo --activate` |
| List WordPress plugins | `sudo ozd-server wordpress cli example.com plugin list` |
| View Joomla settings | `sudo ozd-server joomla settings example.com` |
| Change the Joomla title and description | `sudo ozd-server joomla settings example.com --title "Yeni Başlık" --description "Site açıklaması"` |
| List Joomla templates | `sudo ozd-server joomla cli example.com extension:list --type=template` |
| List Joomla extensions | `sudo ozd-server joomla cli example.com extension:list` |
| Install a Joomla template or extension from a ZIP | `sudo ozd-server joomla cli example.com extension:install --path=/srv/ozd/example.com/paket.zip` |
| Enable a Joomla extension by ID | `sudo ozd-server joomla cli example.com extension:enable 123` |

WordPress installation commands also accept local ZIP paths. Put a local
package somewhere the site user can read. Replace the example Joomla
extension ID `123` with an ID from `extension:list`. To make an installed
Joomla template the default, use **Site Template Styles** in the
administration panel. The Joomla CLI's setting format does not support
`=`, or the literal values `true` and `false`, in `settings` values.

## PostgreSQL and database profiles

Select `--db mysql`, `--db mariadb`, or `--db postgresql` during a fresh
installation. Joomla supports all three. Use MySQL or MariaDB for WordPress.

| Task | Command |
| --- | --- |
| Install Joomla and PostgreSQL on a new server | `sudo bash install.sh example.com --app joomla --db postgresql` |
| Provision a PostgreSQL-based stack only | `sudo bash install.sh --db postgresql` |
| Add PostgreSQL and its PHP driver to an existing OZD Server | `sudo ozd-server postgresql install` |
| Add a Joomla site using the supplementary PostgreSQL service | `sudo ozd-server joomla install joomla.example.com --database postgresql --email admin@example.com --ssl` |
| Create an empty PHP site with a PostgreSQL database | `sudo ozd-server site create app.example.com --database postgresql` |

After adding PostgreSQL to an existing server, you can select the engine
for a new site. Run `ozd-server status` to see each site’s database engine.
Moving an existing database is a separate operation.
`ozd-server backup` produces a SQL dump for Joomla on PostgreSQL.

## Web services, PHP, and Composer

| Task | Command |
| --- | --- |
| Show the active web services | `sudo ozd-server service status web` |
| Validate the web configuration | `sudo ozd-server service check web` |
| Validate and reload all active web services | `sudo ozd-server service reload web` |
| Validate Nginx configuration | `sudo ozd-server service check nginx` |
| Validate Apache configuration | `sudo ozd-server service check apache` |
| Validate and reload PHP-FPM | `sudo ozd-server service reload php` |
| View a site's PHP-FPM settings | `sudo ozd-server fpm example.com` |
| List optional PHP extensions | `sudo ozd-server php list` |
| Install optional PHP extensions | `sudo ozd-server php install imagick redis` |
| Add Composer during first installation | `sudo bash install.sh example.com --app joomla --with-composer` |
| Install Composer on an existing server | `sudo ozd-server composer install` |
| Add a Composer library for a site | `sudo ozd-server composer require example.com psr/log` |
| Install a site's Composer dependencies | `sudo ozd-server composer install example.com` |

Nginx site configuration is in `/etc/nginx/sites-enabled/DOMAIN.conf` and
Apache site configuration is in `/etc/apache2/sites-enabled/DOMAIN.conf`.
PHP-FPM pools are in `/etc/php/VERSION/fpm/pool.d/`. Operations that
regenerate site configuration replace the files managed by OZD Server.
Use `ozd-server fpm` to persist PHP-FPM process settings.

Composer is optional and installed from the Ubuntu package. Library
commands run with the site's PHP version and user. They keep
`composer.json`, `composer.lock`, and `vendor/` outside the web root in
`/srv/ozd/example.com/php-libraries/`. Application code can load
`vendor/autoload.php` from that directory. Library commands disable
Composer plugins and installation scripts.

## Live installation screenshots

These terminal captures show a release-candidate test on Ubuntu 24.04 with
Nginx, MySQL, and PHP 8.3. The [release checklist](docs/RELEASE-CHECKLIST.en.md)
describes live testing for the other profiles.

![Terminal output showing a successful WordPress installation, a certificate for the main and www hostnames, and the primary www HTTPS address.](docs/images/installation-complete.png)

**DNS verification.** Both authoritative nameservers returned the same IPv4
address.

![Two authoritative nameservers return the same IPv4 address for the ozdwp.com.tr A record.](docs/images/dns-verification.png)

## Testing and releases

Run local tests with `python3 -m unittest discover -s tests -v`. GitHub
Actions also includes a manually triggered Ubuntu 24.04 VM installation test
with a choice of WordPress or Joomla. The VM test uses a local certificate.

Run `bash scripts/build-release.sh` from a Git checkout to build the ZIP
and its SHA-256 file. Pushing the `v1.1.1` tag prepares a GitHub Release
draft with those assets. [Changelog](CHANGELOG.md) · [Release notes](docs/releases/1.1.1.md)

## Contact

- Developer **Sadık Özdoğan** · [WordPress.org profile](https://profiles.wordpress.org/sadikozdogan/)
- [Contact by email](mailto:sadikefsane.06@gmail.com) · `sadikefsane.06@gmail.com`
- [WordPress technical guides](https://www.sadikozdogan.com.tr)
- [Programlama Evi — programming articles and code examples](https://www.programlamaevi.com.tr)

## License

OZD Server is distributed under the GNU General Public License, version 2
or later (GPL-2.0-or-later). [License text](COPYING)
