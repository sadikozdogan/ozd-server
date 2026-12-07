# Release checklist

[Turkish](RELEASE-CHECKLIST.md) · **English** · [OZD Server](../README.en.md)

The 1.1.0 one-command WordPress and Let's Encrypt setup was verified on a real test
VPS running Ubuntu 24.04 with Nginx, MySQL, and PHP 8.3. Other profile
combinations, automatic certificate renewal, and backup restoration require
separate verification.

1. Run the local unit tests.

   ```bash
   python3 -m unittest discover -s tests -v
   ```

2. Use clean test VMs for Ubuntu 22.04, 24.04, and 26.04. Test Nginx,
   Apache, and Nginx + Apache with MySQL and MariaDB separately. Take a
   VM snapshot for each test so it can be rolled back.
3. Manually start the **Ubuntu 24.04 kurulumu / Ubuntu 24.04 installation**
   workflow in GitHub Actions. You can also run the same test directly
   in a dedicated Ubuntu VM. It uses a local certificate to check the
   web stack, the selected application, TLS, PHP-FPM, BIND, Python, and backup output.

   ```bash
   sudo OZD_DISPOSABLE_VM=yes bash tests/smoke-ubuntu.sh nginx mysql
   sudo OZD_DISPOSABLE_VM=yes OZD_APP=joomla bash tests/smoke-ubuntu.sh nginx mysql
   sudo OZD_DISPOSABLE_VM=yes OZD_APP=joomla OZD_NO_WWW=true bash tests/smoke-ubuntu.sh apache mariadb
   sudo OZD_DISPOSABLE_VM=yes OZD_APP=joomla bash tests/smoke-ubuntu.sh nginx postgresql
   ```

   Use a separate clean VM for each example.
4. Verify that running the same command resumes setup after a package
   download interruption or a web server configuration reload failure.
   Check the configuration of the site that was already running.
5. Use a test domain you control to check live HTTPS, `www`, `--no-www`,
   and a Certbot renewal dry run. Test over IPv6 if you publish an `AAAA` record.
6. Restore a backup in a separate VM. Import the SQL and check file
   permissions, the application administration page, permalinks, and the home page.
7. Test the UFW option on a test VM with console access and verify that
   SSH stays available.
8. Verify that `VERSION`, `ozd-server --version`, and the Git tag agree.
   Check that the release draft contains the ZIP and its SHA-256 file.

   ```bash
   bash scripts/build-release.sh
   cd dist
   sha256sum -c ozd-server-1.1.1.zip.sha256
   unzip -t ozd-server-1.1.1.zip
   ```
