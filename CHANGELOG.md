# Changelog

[Turkish](CHANGELOG.tr.md) · **English**

## 1.1.1

- Add optional setup settings, day-to-day management, and native CLI access for WordPress and Joomla.
- Add a PostgreSQL profile for Joomla and empty sites, a PostgreSQL add-on, and SQL backups.
- Add web and PHP-FPM validation and reload commands, and optional Composer libraries.

- Add one-command Joomla, server stack, and HTTPS setup with `install.sh DOMAIN --app joomla`.
- Add Joomla to an existing OZD Server installation with `ozd-server joomla install`.
- Verify the official Joomla package for the active PHP branch with SHA-256 and use the site's PHP-FPM pool and database.
- Add Joomla to the Ubuntu VM installation test.

## 1.1.0

- Prepare the GitHub distribution with Turkish and English installation guides, real test screenshots, and bilingual release notes.
- Align the CLI, ZIP filename, and Git tag version.

## 1.1.0-rc.4

- Install the server stack, WordPress and SSL from one command with a domain.
- Prompt for WordPress account details and protect credentials from command output.
- Use www as the default primary hostname and support `--no-www`.
- Package versioned GitHub release drafts with ZIP checksums.

## 1.1.0-rc.3

- Use the versioned Ubuntu PHP-FPM binary for configuration checks during site setup and extension installation.

## 1.1.0-rc.2

- OZD Server setup and CLI branding, with GPL-2.0-or-later licensing.
- Optional www alias with a shared certificate and web configuration.
- PHP 8.3, 8.4 and 8.5 selection, site PHP-FPM settings and an extension menu.
- Ubuntu package maintenance and per-site Python virtual environments.

## 1.1.0-rc.1

- Read-only host preflight, rootless dry run and JSON installation profiles.
- Installation stage tracking and service health reporting.
- Checked configuration rollback for PHP-FPM, vhosts and DNS changes.
- WordPress backup command and optional daily systemd timer examples.
- Verified hash required when fetching the pinned WP-CLI release.
- Root-owned ACME webroot, safer configuration writes and explicit release checks.
- Whole-system rollback, automatic restore and real Ubuntu deployment validation
  are outside the claims of this release candidate.
