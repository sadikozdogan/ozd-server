# OZD Server

[Turkish](README.md) · **English**

**Version 1.1.0** · **Developer Sadık Özdoğan**

OZD Server installs WordPress and HTTPS on a clean Ubuntu server with one
command. It supports Nginx, Apache, and Nginx in front of Apache. It also
configures MySQL or MariaDB and PHP-FPM. No hosting panel is required.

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

Download `ozd-server-1.1.0.zip` and `ozd-server-1.1.0.zip.sha256` from GitHub
**Releases**. If the files are in your Windows Downloads folder, run these
commands in CMD. Replace the example SSH user `ubuntu` and server IP
`203.0.113.10` with your own values.

```cmd
scp "%USERPROFILE%\Downloads\ozd-server-1.1.0.zip" ubuntu@203.0.113.10:~/
scp "%USERPROFILE%\Downloads\ozd-server-1.1.0.zip.sha256" ubuntu@203.0.113.10:~/
ssh ubuntu@203.0.113.10
```

In the SSH session, open the directory containing both files, verify the ZIP,
and extract it. If `unzip` is unavailable, first run
`sudo apt-get update && sudo apt-get install -y unzip`.

```bash
cd ~
sha256sum -c ozd-server-1.1.0.zip.sha256 &&
unzip -t ozd-server-1.1.0.zip &&
unzip ozd-server-1.1.0.zip &&
cd ozd-server
```

## 2. Install WordPress and HTTPS

Run the following command from the extracted `ozd-server` directory. Replace
`example.com` with your main domain. If your SSH session is already running
as root, omit `sudo`.

```bash
sudo bash install.sh example.com
```

The installer prompts for a WordPress username, email address, and
administrator password. Password input is hidden. If you leave the password
blank, the installer generates one and shows the path to its root-only file.
The same email address is used for Let's Encrypt registration.

The default stack uses Nginx, MySQL, and Ubuntu's default PHP version. The
certificate covers the main domain and `www`. WordPress uses
`https://www.example.com/` and the administration page is
`https://www.example.com/wp-admin/`. The Certbot timer handles renewal.

If you want to use the main domain without `www`, run the following command
from the start. Only the main domain needs a DNS record.

```bash
sudo bash install.sh example.com --no-www
```

If setup stops partway through, use `sudo ozd-server status` to see the last
stage. After resolving the issue, rerun the same command with the same
profile. The installer reuses a WordPress installation that already exists.

## Installation options and management

| Task | Command |
| --- | --- |
| Preview the installation plan | `bash install.sh example.com --dry-run` |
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
Use `--unattended --email admin@example.com --admin siteadmin` for automation.
The installer generates a password and saves it to a root-only file.

When using external DNS, the new server does not need inbound TCP or UDP
port 53. OZD Server can create a basic BIND zone. Domain delegation and
secondary nameserver synchronization are managed separately. Site backups
are local, root-only files. Restore and remote storage are separate tasks.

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
Actions also includes a manually triggered Ubuntu 24.04 VM installation test.
The VM test uses a local certificate.

Run `bash scripts/build-release.sh` from a Git checkout to build the ZIP
and its SHA-256 file. Pushing the `v1.1.0` tag prepares a GitHub Release
draft with those assets. [Changelog](CHANGELOG.md) · [Release notes](docs/releases/1.1.0.md)

## Contact

- Developer **Sadık Özdoğan** · [WordPress.org profile](https://profiles.wordpress.org/sadikozdogan/)
- [Contact by email](mailto:sadikefsane.06@gmail.com) · `sadikefsane.06@gmail.com`
- [WordPress technical guides](https://www.sadikozdogan.com.tr)
- [Programlama Evi — programming articles and code examples](https://www.programlamaevi.com.tr)

## License

OZD Server is distributed under the GNU General Public License, version 2
or later (GPL-2.0-or-later). [License text](COPYING)
