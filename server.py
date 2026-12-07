#!/usr/bin/python3
# SPDX-License-Identifier: GPL-2.0-or-later
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import getpass
import hashlib
import ipaddress
import json
import os
import pathlib
import pwd
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import warnings
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
P=pathlib.Path
ROOT=P('/var/lib/ozd-server')
SITE_ROOT = P('/srv/ozd')
ACME_ROOT = P('/var/www/ozd-acme')
VERSION = '1.1.1'
WP_CLI_VERSION = '2.12.0'
WP_CLI_SHA256 = 'ce34ddd838f7351d6759068d09793f26755463b4a4610a5a5c0a97b68220d85c'
JOOMLA_RELEASES = {
    5: ('5.4.11', 'e513205ed33e853673080830ce95b765243061b9b5d4b1c36b25c30a06c752ae'),
    6: ('6.2.1', '1587c4ec74131ac4cbcf44bce20af22f364486c4169d5c569fb53cf8029c169c'),
}
PHP_VERSIONS = ('8.3', '8.4', '8.5')
UBUNTU_RELEASES = {
    '22.04': ('jammy', '8.1'),
    '24.04': ('noble', '8.3'),
    '26.04': ('resolute', '8.5'),
}
PHP_CORE = ('fpm', 'cli', 'mysql', 'curl', 'xml', 'mbstring', 'zip', 'gd', 'intl', 'bcmath')
PHP_EXTENSIONS = {
    'apcu': 'Local application cache',
    'bz2': 'Bzip2 compression',
    'gmp': 'Arbitrary-precision integers',
    'imagick': 'ImageMagick bindings',
    'imap': 'IMAP mail client',
    'ldap': 'LDAP directory access',
    'memcached': 'Memcached client',
    'opcache': 'PHP bytecode cache',
    'pgsql': 'PostgreSQL support',
    'redis': 'Redis client',
    'soap': 'SOAP web services',
    'sqlite3': 'SQLite database support',
    'xdebug': 'Development debugger',
}
DATABASES = ('mysql', 'mariadb', 'postgresql')
FPM_DEFAULTS = {'max_children': 5, 'idle_seconds': 10, 'max_requests': 0}
APT_ENV = dict(os.environ, LC_ALL='C', DEBIAN_FRONTEND='noninteractive')

def run(*args, data=None, user=None, capture=False, env=None, private=False, cwd=None):
    cmd=list(map(str,args))
    if user:
        script = 'umask 077; exec "$@"' if private else 'umask 022; exec "$@"'
        cmd = ['runuser', '-u', user, '--', 'sh', '-c', script, 'ozd-server'] + cmd
    stdout = subprocess.DEVNULL if private else subprocess.PIPE if capture else None
    stderr = subprocess.DEVNULL if private else None
    return subprocess.run(cmd, input=data, text=True, check=True, stdout=stdout, stderr=stderr, env=env, cwd=cwd).stdout


def run_with_password(*args, data, operation, user=None, cwd=None):
    try:
        options = {'cwd': cwd} if cwd is not None else {}
        run(*args, data=data, user=user, private=True, **options)
    except subprocess.CalledProcessError as exc:
        raise ValueError(f'{operation} failed (exit {exc.returncode}). Output was hidden to protect credentials.') from None

def domain(s):
    s=s.lower().rstrip('.')
    if len(s)>253 or not re.fullmatch(r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?',s): raise ValueError('Invalid domain')
    return s

def write(path, content, mode=0o644):
    """Publish complete content and permissions together."""
    p = P(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.is_symlink():
        raise ValueError(f'Refusing to replace symlink: {p}')
    if p.is_file() and p.read_text() == content and stat.S_IMODE(p.stat().st_mode) == mode:
        return
    fd, tmp = tempfile.mkstemp(prefix=f'.{p.name}.', dir=p.parent)
    try:
        with os.fdopen(fd, 'w') as handle:
            os.fchmod(handle.fileno(), mode)
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, p)
    finally:
        P(tmp).unlink(missing_ok=True)


@contextmanager
def config_transaction():
    original = {}
    services = {}

    def stage(path, content, check, service):
        p = P(path)
        if p.is_symlink():
            raise ValueError(f'Refusing to replace symlink: {p}')
        if p not in original:
            original[p] = (p.read_text(), stat.S_IMODE(p.stat().st_mode)) if p.exists() else None
        write(p, content, original[p][1] if original[p] else 0o644)
        services[service] = check

    activated = []
    try:
        yield stage
        for check in services.values():
            run(*check)
        for service in services:
            activated.append(service)
            run('systemctl', 'reload', service)
    except Exception:
        for p, previous in reversed(list(original.items())):
            try:
                if previous is None:
                    p.unlink(missing_ok=True)
                else:
                    write(p, *previous)
            except (OSError, ValueError) as exc:
                print(f'Could not restore {p}: {exc}', file=sys.stderr)
        for service in reversed(activated):
            try:
                run('systemctl', 'reload', service)
            except (OSError, subprocess.CalledProcessError):
                print(f'Could not reload restored configuration for {service}', file=sys.stderr)
        raise


def config(path, content, check, service):
    with config_transaction() as stage:
        stage(path, content, check, service)


def state():
    path = ROOT / 'state.json'
    if not path.is_file():
        raise ValueError('Installation not found; run ozd-server install first')
    return json.loads(path.read_text())


def save(s):
    write(ROOT / 'state.json', json.dumps(s, indent=2) + '\n', 0o600)


def services_for(s):
    services = ['named', 'fail2ban', 'certbot.timer', s['db']]
    if s.get('postgresql') and s['db'] != 'postgresql':
        services.append('postgresql')
    if s.get('php'):
        services.append(f"php{s['php']}-fpm")
    if s['web'] in ('nginx', 'proxy'):
        services.append('nginx')
    if s['web'] in ('apache', 'proxy'):
        services.append('apache2')
    return services


def status(_args):
    s = state()
    checks = {}
    for service in services_for(s):
        result = subprocess.run(['systemctl', 'is-active', service],
                                capture_output=True, text=True, check=False)
        checks[service] = result.stdout.strip() or 'unknown'
    healthy = s['ready'] and all(value == 'active' for value in checks.values())
    report = {k: s.get(k) for k in ('web', 'db', 'php', 'ready', 'stage')}
    report.update(sites=sorted(s['sites']),
                  site_stages={name: e.get('stage', 'untracked') for name, e in s['sites'].items()},
                  site_databases={name: e.get('database', s['db']) for name, e in s['sites'].items()},
                  services=checks, services_healthy=healthy)
    print(json.dumps(report, indent=2))
    return 0 if healthy else 1


def packages_for(web, db, php=None):
    prefix = 'php' + (php or '')
    packages = [f'{prefix}-{component}' for component in PHP_CORE]
    if db == 'postgresql':
        packages.append(f'{prefix}-pgsql')
    packages += ['curl', 'ca-certificates', 'bind9', 'bind9-utils', 'certbot',
                 'ufw', 'fail2ban', 'unzip', 'postgresql' if db == 'postgresql' else db + '-server']
    if web in ('apache', 'proxy'):
        packages.append('apache2')
    if web in ('nginx', 'proxy'):
        packages.append('nginx')
    return packages


def apt(*args):
    run('apt-get', *args, env=APT_ENV)


def apt_update():
    apt('-o', 'APT::Update::Error-Mode=any', 'update')


def package_candidate(package):
    output = run('apt-cache', 'policy', package, capture=True, env=APT_ENV)
    match = re.search(r'^\s*Candidate:\s*(\S+)', output, re.MULTILINE)
    return bool(match and match[1] != '(none)')


def ubuntu_release():
    values = dict(line.split('=', 1) for line in P('/etc/os-release').read_text().splitlines()
                  if '=' in line)
    version = values.get('VERSION_ID', '').strip('"')
    if values.get('ID', '').strip('"') != 'ubuntu' or version not in UBUNTU_RELEASES:
        raise ValueError('Supported: Ubuntu 22.04/24.04/26.04')
    return UBUNTU_RELEASES[version]


def prepare_php_packages(a, version, suite):
    package = f'php{version}-fpm'
    if package_candidate(package):
        return
    if a.php_sury:
        apt('install', '-y', '--no-remove', 'ca-certificates', 'curl')
        with tempfile.TemporaryDirectory(prefix='ozd-php-keyring-') as directory:
            keyring = P(directory) / 'debsuryorg-archive-keyring.deb'
            run('curl', '--fail', '--silent', '--show-error', '--location',
                '--proto', '=https', '--proto-redir', '=https', '--output', keyring,
                'https://packages.sury.org/debsuryorg-archive-keyring.deb')
            run('dpkg', '-i', keyring, env=APT_ENV)
        write('/etc/apt/sources.list.d/ozd-php.sources',
              'Types: deb\nURIs: https://packages.sury.org/php/\n'
              f'Suites: {suite}\nComponents: main\n'
              'Signed-By: /usr/share/keyrings/debsuryorg-archive-keyring.gpg\n')
        apt_update()
    if not package_candidate(package):
        raise ValueError(f'PHP {version} FPM is unavailable from the configured APT sources. '
                         'Use Ubuntu packages or opt into the third-party source with --php-sury.')


def install_options(a):
    settings = {'web': 'nginx', 'db': 'mysql', 'firewall': False, 'ssh_port': 22,
                'php': None, 'php_sury': False}
    if a.config:
        config = json.loads(P(a.config).read_text())
        if not isinstance(config, dict) or config.keys() - settings.keys():
            raise ValueError('Unknown installation settings; use web, db, firewall, ssh_port, php, php_sury')
        settings.update(config)
    for key in settings:
        if getattr(a, key) is not None:
            settings[key] = getattr(a, key)
    if settings['web'] not in ('nginx', 'apache', 'proxy') or settings['db'] not in DATABASES:
        raise ValueError('Invalid web or database profile')
    if settings['php'] is not None and settings['php'] not in PHP_VERSIONS:
        raise ValueError('PHP version must be 8.3, 8.4 or 8.5')
    if type(settings['php_sury']) is not bool or (settings['php_sury'] and not settings['php']):
        raise ValueError('php_sury must be boolean and requires an explicit PHP version')
    if type(settings['firewall']) is not bool:
        raise ValueError('firewall must be a boolean')
    if type(settings['ssh_port']) is not int or not 1 <= settings['ssh_port'] <= 65535:
        raise ValueError('ssh_port must be an integer from 1 through 65535')
    if not re.fullmatch(r'[a-fA-F0-9]{64}', a.wp_cli_sha256):
        raise ValueError('WP-CLI SHA-256 must contain 64 hex characters')
    for key, value in settings.items():
        setattr(a, key, value)


def install_plan(a):
    plan = {'product': 'OZD Server', 'version': VERSION, 'web': a.web, 'db': a.db,
            'php': a.php or 'Ubuntu default', 'php_sury_allowed': a.php_sury,
            'packages': packages_for(a.web, a.db, a.php),
            'firewall': a.firewall, 'ssh_port': a.ssh_port,
            'writes': ['/opt/ozd-server', '/usr/local/bin', str(ROOT),
                       '/etc', '/var/lib', '/var/cache'],
            'checks': ['Ubuntu version', 'existing stack', 'web/DNS configuration',
                       'system services'],
            'changes_applied': False, 'preflight_run': False}
    if getattr(a, 'with_composer', False):
        plan['packages'].append('composer')
    if a.domain:
        plan[a.app] = {
            'domain': a.domain, 'https': True, 'www': a.www,
            'canonical_host': f'www.{a.domain}' if a.www else a.domain,
            'external_dns_required': True,
        }
    print(json.dumps(plan, indent=2))


def checkpoint(s, name):
    s['stage'] = name
    save(s)
    print(f'OZD Server installation: {name}', flush=True)


def install_wp_cli(a, version):
    target = P('/usr/local/bin/wp')
    if target.is_file() and os.access(target, os.X_OK):
        return
    with tempfile.TemporaryDirectory(prefix='ozd-wp-cli-', dir=target.parent) as directory:
        candidate = P(directory) / 'wp-cli.phar'
        run('curl', '--fail', '--location', '--proto', '=https', '--proto-redir',
            '=https', '-o', candidate,
            f'https://github.com/wp-cli/wp-cli/releases/download/v{WP_CLI_VERSION}/wp-cli-{WP_CLI_VERSION}.phar')
        if hashlib.sha256(candidate.read_bytes()).hexdigest() != getattr(a, 'wp_cli_sha256', WP_CLI_SHA256).lower():
            raise ValueError('WP-CLI checksum mismatch')
        candidate.chmod(0o755)
        run(f'/usr/bin/php{version}', candidate, '--info')
        candidate.replace(target)


def inspect_host(a):
    ubuntu_release()
    if (ROOT/'state.json').exists():
        s=state()
        if s['web'] != a.web or s['db'] != a.db:
            raise ValueError('Cannot change installation profile')
        installed_php = s.get('php') or s.get('php_requested')
        if a.php and installed_php and a.php != installed_php:
            raise ValueError('PHP version differs from the existing installation. '
                             'Choose this version on a clean server.')
    else:
        for p in ['/etc/nginx', '/etc/apache2', '/var/lib/mysql', '/etc/bind', '/etc/postgresql']:
            if P(p).exists(): raise ValueError('Existing stack detected: '+p)
        s={'web':a.web,'db':a.db,'sites':{},'ready':False}
    return s


def install(a):
    s = inspect_host(a)
    s['ready'] = False
    suite, native_php = ubuntu_release()
    version = a.php or s.get('php') or s.get('php_requested') or native_php
    s['php_requested'] = version
    checkpoint(s, 'packages')
    apt_update()
    prepare_php_packages(a, version, suite)
    packages = packages_for(a.web, a.db, version)
    if getattr(a, 'with_composer', False):
        packages.append('composer')
    if a.web == 'proxy':
        packages.remove('nginx')  # Configure Apache's alternate port before Nginx starts.
    apt('install', '-y', '--no-remove', *packages)
    checkpoint(s, 'web')
    if not re.fullmatch(r'8\.[0-9]+', version) or not P(f'/etc/php/{version}/fpm/php-fpm.conf').is_file():
        raise ValueError('PHP-FPM configuration not found for the selected PHP version')
    v = version
    s['php'] = v
    if a.web in ('apache','proxy'):
        run('a2enmod','proxy_fcgi','setenvif','rewrite','headers','ssl')
        if a.web=='proxy': write('/etc/apache2/conf-enabled/ozd-proxy.conf','SetEnvIf X-Forwarded-Proto https HTTPS=on\n')
        if a.web=='proxy':
            write('/etc/apache2/ports.conf','Listen 127.0.0.1:8080\n'); run('a2dissite','000-default'); run('apache2ctl','configtest'); run('systemctl','restart','apache2')
    if a.web == 'proxy': apt('install', '-y', '--no-remove', 'nginx')
    if a.web in ('nginx','proxy'):
        P('/etc/nginx/sites-enabled/default').unlink(missing_ok=True); run('nginx','-t'); run('systemctl','enable','--now','nginx'); run('systemctl','reload','nginx')
    checkpoint(s, 'services')
    run('systemctl', 'enable', '--now', 'named')
    config('/etc/bind/named.conf.options','options { directory "/var/cache/bind"; recursion no; allow-query { any; }; allow-transfer { none; }; listen-on { any; }; listen-on-v6 { any; }; };\n',['named-checkconf'],'named')
    run('systemctl','enable','--now','named',f'php{v}-fpm',a.db,'fail2ban')
    if a.db == 'postgresql':
        psql('postgres', 'SELECT 1;')
    if a.db != 'postgresql' and getattr(a, 'app', 'wordpress') == 'wordpress':
        checkpoint(s, 'wp-cli')
        install_wp_cli(a, v)
    write('/etc/letsencrypt/renewal-hooks/deploy/ozd-reload', '#!/bin/sh\nset -e\n' + ('systemctl reload apache2\n' if a.web in ('apache','proxy') else '') + ('systemctl reload nginx\n' if a.web in ('nginx','proxy') else ''),0o755)
    run('systemctl','enable','--now','certbot.timer')
    if a.firewall:
        ssh_connection = os.environ.get('SSH_CONNECTION', '').split()
        if len(ssh_connection) == 4 and ssh_connection[3] != str(a.ssh_port):
            raise ValueError('Configured SSH port differs from the current SSH connection')
        checkpoint(s, 'firewall')
        for port in [a.ssh_port, 80, 443, 53]:
            run('ufw', 'allow', f'{port}/tcp')
        run('ufw', 'allow', '53/udp')
        run('ufw', '--force', 'enable')
    s['ready']=True; checkpoint(s, 'complete')

def managed_site(settings, name):
    try:
        return settings['sites'][name]
    except KeyError:
        raise ValueError(f'Site not managed: {name}') from None


def stage_fpm(settings, name, stage):
    version = settings['php']
    site_entry = managed_site(settings, name)
    user = site_entry['user']
    options = FPM_DEFAULTS | site_entry.get('fpm', {})
    pool = f"""[{user}]
user = {user}
group = {user}
listen = /run/php/{user}.sock
listen.owner = www-data
listen.group = www-data
listen.mode = 0660
pm = ondemand
pm.max_children = {options['max_children']}
pm.process_idle_timeout = {options['idle_seconds']}s
pm.max_requests = {options['max_requests']}
"""
    service = f'php{version}-fpm'
    stage(f'/etc/php/{version}/fpm/pool.d/{user}.conf', pool,
          [f'/usr/sbin/php-fpm{version}', '-t'], service)


def configure_fpm(a):
    settings = state()
    name = domain(a.domain)
    entry = managed_site(settings, name)
    options = FPM_DEFAULTS | entry.get('fpm', {})
    updates = {key: getattr(a, key) for key in FPM_DEFAULTS if getattr(a, key) is not None}
    if not updates:
        print(json.dumps(options, indent=2))
        return
    options.update(updates)
    entry['fpm'] = options
    with config_transaction() as stage:
        stage_fpm(settings, name, stage)
    save(settings)


def postgresql_install(_a):
    s = state()
    apt_update()
    apt('install', '-y', '--no-remove', 'postgresql', f"php{s['php']}-pgsql")
    run('systemctl', 'enable', '--now', 'postgresql')
    psql('postgres', 'SELECT 1;')
    run(f"/usr/sbin/php-fpm{s['php']}", '-t')
    run('systemctl', 'reload', f"php{s['php']}-fpm")
    s['postgresql'] = True
    save(s)


def psql(database, sql, private=False):
    command = ('/usr/bin/psql', '-X', '--set=ON_ERROR_STOP=1', '-At', '--dbname', database)
    if private:
        return run_with_password(*command, data=sql, operation='Site PostgreSQL setup',
                                 user='postgres', cwd='/')
    return run(*command, data=sql, user='postgres', cwd='/', capture=True)


def site_database(s, a, d, application=None):
    entry = s['sites'].get(d, {})
    selected = getattr(a, 'database', None)
    active = entry.get('database', s['db'])
    if d in s['sites'] and selected and selected != active:
        raise ValueError('Changing an existing site database requires a separate migration')
    database = selected or active
    if database != s['db']:
        if database != 'postgresql':
            raise ValueError(f'The server has no {database} profile available')
        if not s.get('postgresql'):
            raise ValueError('PostgreSQL is unavailable. Run ozd-server postgresql install first')
    if application == 'wordpress' and database == 'postgresql':
        raise ValueError('WordPress requires a MySQL or MariaDB profile')
    return database


def create_site_database(database, key, password):
    if not re.fullmatch(r'ozd_[a-f0-9]{16}', key) or not re.fullmatch(r'[a-f0-9]{48}', password):
        raise ValueError('Invalid managed database credentials')
    if database == 'postgresql':
        # CREATE DATABASE runs outside a transaction via psql's gexec.
        sql = rf"""SELECT format('CREATE ROLE %I LOGIN PASSWORD %L', '{key}', '{password}')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{key}') \gexec
SELECT format('CREATE DATABASE %I OWNER %I', '{key}', '{key}')
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = '{key}') \gexec
REVOKE CONNECT, TEMPORARY ON DATABASE "{key}" FROM PUBLIC;
"""
        psql('postgres', sql, private=True)
        return

    sql = (f"CREATE DATABASE IF NOT EXISTS `{key}` CHARACTER SET utf8mb4; "
           f"CREATE USER IF NOT EXISTS '{key}'@'localhost' IDENTIFIED BY '{password}'; "
           f"GRANT ALL ON `{key}`.* TO '{key}'@'localhost';\n")
    run_with_password('mariadb' if database == 'mariadb' else 'mysql',
                      data=sql, operation='Site database setup')


def site(a, configure_web=True, application=None):
    s = state()
    d = domain(a.domain)
    key = 'ozd_' + hashlib.sha256(d.encode()).hexdigest()[:16]
    home = str(SITE_ROOT / d)
    web = home + '/public'
    if d.startswith('www.') and s['sites'].get(d[4:], {}).get('www'):
        raise ValueError(f'{d} is already a www alias of {d[4:]}')
    database = site_database(s, a, d, application)
    if d not in s['sites']:
        if P(home).exists(): raise ValueError('Existing directory')
        s['sites'][d]={'user':key,'password':secrets.token_hex(24),'ssl':False}
        if database != s['db']:
            s['sites'][d]['database'] = database
    entry = s['sites'][d]
    if application == 'joomla' and not entry.get('application'):
        if P(web).is_dir() and any(P(web).iterdir()):
            raise ValueError(f'{d} already contains site files. Use an empty domain for Joomla.')
        entry['application'] = application
    entry['stage'] = 'site-setup'
    save(s)
    try: pwd.getpwnam(key)
    except KeyError: run('useradd','--system','--user-group','--home-dir',home,'--shell','/usr/sbin/nologin',key)
    SITE_ROOT.mkdir(mode=0o755, exist_ok=True)
    P(home).mkdir(mode=0o755, exist_ok=True)
    P(web).mkdir(mode=0o755, exist_ok=True)
    run('chown', f'{key}:{key}', web)
    P(home).chmod(0o755)
    P(web).chmod(0o755)
    ACME_ROOT.mkdir(mode=0o755, parents=True, exist_ok=True)
    create_site_database(database, key, entry['password'])
    with config_transaction() as stage:
        stage_fpm(s, d, stage)
        if configure_web or application == 'joomla':
            render_configs(s, d, stage)
    entry['stage'] = 'site-ready' if configure_web else f'{application or "wordpress"}-install'
    save(s)

def render(s, d, pending_www=False):
    with config_transaction() as stage:
        render_configs(s, d, stage, pending_www=pending_www)


def render_configs(s, d, stage, pending_www=False):
    entry = s['sites'][d]
    key = entry['user']
    web = SITE_ROOT / d / 'public'
    sock = f'/run/php/{key}.sock'
    cert = f'/etc/letsencrypt/live/{d}'
    alias = f'www.{d}' if entry.get('www') else ''
    http_alias = f'www.{d}' if pending_www else alias
    mode = s['web']
    is_joomla = entry.get('application') == 'joomla'
    canonical = entry.get('canonical_host', d)

    if mode in ('apache', 'proxy'):
        body = f"""DocumentRoot {web}
<Directory {web}>
AllowOverride All
Require all granted
Options -Indexes +SymLinksIfOwnerMatch
</Directory>
<FilesMatch "^(wp-config\\.php|\\.ht.*)$">
Require all denied
</FilesMatch>
<FilesMatch \\.php$>
SetHandler "proxy:unix:{sock}|fcgi://localhost/"
</FilesMatch>
Alias /.well-known/acme-challenge/ "{ACME_ROOT}/.well-known/acme-challenge/"
<Directory "{ACME_ROOT}/.well-known/acme-challenge/">
    AllowOverride None
    Options -Indexes
    Require all granted
</Directory>
"""
        if is_joomla:
            body += f"""<Files "configuration.php">
Require all denied
</Files>
<DirectoryMatch "^{re.escape(str(web))}/(installation|administrator/logs|tmp)(/|$)">
Require all denied
</DirectoryMatch>
"""
            if entry['ssl'] and mode == 'apache':
                body += f"""RewriteEngine On
RewriteCond %{{HTTPS}} !=on [OR]
RewriteCond %{{HTTP_HOST}} !^{re.escape(canonical)}(?::443)?$ [NC]
RewriteCond %{{REQUEST_URI}} !^/\\.well-known/acme-challenge/
RewriteRule ^ https://{canonical}%{{REQUEST_URI}} [R=301,L,NE]
"""

        def apache_vhost(port, name_alias, tls_config=''):
            alias_line = f'ServerAlias {name_alias}\n' if name_alias else ''
            return f'<VirtualHost {port}>\nServerName {d}\n{alias_line}{body}{tls_config}</VirtualHost>\n'

        port = '127.0.0.1:8080' if mode == 'proxy' else '*:80'
        content = apache_vhost(port, http_alias)
        if entry['ssl'] and mode == 'apache':
            tls = f'SSLEngine on\nSSLCertificateFile {cert}/fullchain.pem\nSSLCertificateKeyFile {cert}/privkey.pem\n'
            content += apache_vhost('*:443', alias, tls)
        stage(f'/etc/apache2/sites-enabled/{d}.conf', content, ['apache2ctl', 'configtest'], 'apache2')

    if mode in ('nginx', 'proxy'):
        if mode == 'proxy':
            body = """location / {
    proxy_pass http://127.0.0.1:8080;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Real-IP $remote_addr;
}"""
        else:
            body = f"""location / {{ try_files $uri $uri/ /index.php?$args; }}
location ~ \\.php$ {{
    try_files $uri =404;
    include fastcgi_params;
    fastcgi_param SCRIPT_FILENAME $document_root$fastcgi_script_name;
    fastcgi_pass unix:{sock};
}}"""

        if is_joomla:
            body = """location = /configuration.php { deny all; }
    location ~ ^/(?:installation|administrator/logs|tmp)(?:/|$) { deny all; }
    """ + body

        def nginx_vhost(listen, names, redirect=False):
            location = f'location / {{ return 301 https://{canonical}$request_uri; }}' if redirect else body
            return f"""server {{
    {listen}
    server_name {names};
    root {web};
    index index.php index.html;
    location ^~ /.well-known/acme-challenge/ {{
        root {ACME_ROOT};
        try_files $uri =404;
    }}
    location = /wp-config.php {{ deny all; }}
    location ~ /\\. {{ deny all; }}
    {location}
}}
"""

        http_names = f'{d} {http_alias}' if http_alias else d
        content = nginx_vhost('listen 80;', http_names, redirect=is_joomla and entry['ssl'])
        if entry['ssl']:
            tls = ('listen 443 ssl;\n'
                   f'    ssl_certificate {cert}/fullchain.pem;\n'
                   f'    ssl_certificate_key {cert}/privkey.pem;')
            if is_joomla and alias:
                content += nginx_vhost(tls, canonical)
                alternate = d if canonical == alias else alias
                content += nginx_vhost(tls, alternate, redirect=True)
            else:
                content += nginx_vhost(tls, f'{d} {alias}' if alias else d)
        stage(f'/etc/nginx/sites-enabled/{d}.conf', content, ['nginx', '-t'], 'nginx')


def wp_cli(settings, web):
    path = P('/usr/local/bin/wp')
    with path.open('rb') as handle:
        first_line = handle.readline(256).strip()
    if first_line.startswith(b'<?php') or re.fullmatch(rb'#!.*[ /]php(?:8\.\d+)?', first_line):
        return (f"/usr/bin/php{settings['php']}", str(path), f'--path={web}')
    return (str(path), f'--path={web}')


def prompt_application_identity(a, application):
    if not a.unattended and not sys.stdin.isatty():
        raise ValueError('Run setup in a terminal or provide --unattended and --email')
    if a.admin is None:
        a.admin = 'siteadmin' if a.unattended else input(f'{application} username [siteadmin]: ').strip() or 'siteadmin'
    if a.email is None:
        if a.unattended:
            raise ValueError('--unattended requires --email')
        a.email = input(f'{application} and SSL email: ').strip()
    pattern = r'[A-Za-z0-9_.@-]{2,60}' if application == 'Joomla' else r'[A-Za-z0-9_.@-]{1,60}'
    if not re.fullmatch(pattern, a.admin):
        raise ValueError(f'Invalid {application} username')
    if not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', a.email):
        raise ValueError('Enter a valid email address')


def install_project(a):
    if not a.domain:
        return install(a)
    is_joomla = getattr(a, 'app', 'wordpress') == 'joomla'
    cms, admin_path = ('Joomla', 'administrator') if is_joomla else ('WordPress', 'wp-admin')
    prompt_application_identity(a, cms)
    prompt_site_settings(a)
    validate_site_settings(cms.lower(), setting_values(a, ('description', 'timezone')))
    print('OZD Server: point the necessary DNS records at this server before SSL validation.', flush=True)
    current = inspect_host(a)
    if not current['ready']:
        install(a)
    elif getattr(a, 'with_composer', False) and not P('/usr/bin/composer').is_file():
        install_composer(current['php'])
    a.ssl = True
    (joomla if is_joomla else wordpress)(a)
    host = f'www.{a.domain}' if a.www else a.domain
    print(f'OZD Server installation complete: https://{host}/')
    print(f'{cms} administration: https://{host}/{admin_path}/')


def prompt_site_settings(a):
    if not getattr(a, 'configure', False):
        return
    if not sys.stdin.isatty():
        raise ValueError('--configure requires an interactive terminal')
    for field, prompt in (
        ('title', 'Site title'), ('description', 'Site description'),
        ('timezone', 'Time zone, e.g. Europe/Istanbul'),
    ):
        if getattr(a, field) is None:
            value = input(f'{prompt} [Enter = default]: ').strip()
            setattr(a, field, value or None)


def cms_runtime(s, d, application=None):
    entry = managed_site(s, d)
    web = SITE_ROOT / d / 'public'
    if entry.get('application') == 'joomla' and (web / 'configuration.php').is_file():
        detected = 'joomla'
    elif (web / 'wp-config.php').is_file() and (web / 'wp-includes/version.php').is_file():
        detected = 'wordpress'
    else:
        raise ValueError(f'{d} has no managed WordPress or Joomla installation')
    if application and application != detected:
        raise ValueError(f'{d} is managed as a {detected} site')

    if detected == 'wordpress':
        command = wp_cli(s, web)
    else:
        command = (f"/usr/bin/php{s['php']}", web / 'cli/joomla.php')
    return detected, command, web, entry['user']


def cms_cli(a):
    _, command, web, user = cms_runtime(state(), domain(a.domain), a.cmd)
    if not a.arguments:
        a.arguments = ['help' if a.cmd == 'wordpress' else 'list']
    if a.cmd == 'wordpress':
        reserved = {'--path', '--ssh', '--http', '--exec', '--require', '--allow-root'}
        if any(arg.split('=', 1)[0] in reserved for arg in a.arguments):
            raise ValueError('WP-CLI site, transport and bootstrap overrides are unavailable through OZD Server')
    run(*command, *a.arguments, user=user, cwd=web)


def validate_site_settings(application, values):
    if 'timezone' in values:
        try:
            ZoneInfo(values['timezone'])
        except (ValueError, ZoneInfoNotFoundError):
            raise ValueError('Use a valid IANA time zone, such as Europe/Istanbul or UTC') from None
    if application == 'joomla':
        # The bundled Joomla CLI splits assignments on "=" and coerces literal booleans.
        if any('=' in value or value in ('true', 'false') for value in values.values()):
            raise ValueError('Joomla CLI setting values cannot include "=" or be the literal true or false')


def general_settings(s, d, values):
    application, command, web, user = cms_runtime(s, d)
    fields = {
        'title': ('blogname', 'sitename'),
        'description': ('blogdescription', 'MetaDesc'),
        'timezone': ('timezone_string', 'offset'),
    }
    field_index = 1 if application == 'joomla' else 0
    mapping = {key: names[field_index] for key, names in fields.items()}
    if not values:
        for key, native in mapping.items():
            print(f'{key}:', flush=True)
            operation = ('option', 'get') if application == 'wordpress' else ('config:get',)
            run(*command, *operation, native, user=user, cwd=web)
        return
    validate_site_settings(application, values)
    if application == 'joomla':
        try:
            run(*command, 'config:set', *(f'{mapping[key]}={value}' for key, value in values.items()),
                user=user, cwd=web)
        finally:
            run('chmod', '0600', web / 'configuration.php', user=user, cwd=web)
    else:
        for key, value in values.items():
            run(*command, 'option', 'update', mapping[key], data=value, user=user, cwd=web)


def setting_values(a, fields=('title', 'description', 'timezone')):
    return {field: getattr(a, field) for field in fields if getattr(a, field, None) is not None}


def site_settings(a):
    general_settings(state(), domain(a.domain), setting_values(a))


def wordpress_password(a, password_file):
    return admin_password(a, password_file, 'WordPress')


def admin_password(a, password_file, application):
    if password_file.is_file():
        return password_file.read_text().rstrip('\n')
    if not a.unattended:
        with warnings.catch_warnings():
            warnings.simplefilter('error', getpass.GetPassWarning)
            try:
                password = getpass.getpass(f'{application} admin password (hidden, empty = generated): ')
            except getpass.GetPassWarning:
                raise ValueError('A terminal with hidden input or --unattended is required') from None
        if password:
            if application == 'Joomla' and (len(password) < 12 or password != password.strip()):
                raise ValueError('The Joomla password needs at least 12 characters and no surrounding whitespace')
            return password
    password = secrets.token_urlsafe(24)
    write(password_file, password + '\n', 0o600)
    return password


def wordpress(a):
    d = domain(a.domain)
    if getattr(a, 'cmd', None) == 'wordpress':
        prompt_site_settings(a)
    validate_site_settings('wordpress', setting_values(a, ('description', 'timezone')))
    settings = state()
    if settings['sites'].get(d, {}).get('application') == 'joomla':
        raise ValueError(f'{d} is already managed as a Joomla site')
    site_database(settings, a, d, 'wordpress')
    if not os.access('/usr/local/bin/wp', os.X_OK):
        install_wp_cli(a, settings['php'])
    site(a, configure_web=False)
    s = state()
    entry = managed_site(s, d)
    web = SITE_ROOT / d / 'public'
    key = entry['user']
    wp = wp_cli(s, web)
    if not (web / 'wp-includes/version.php').exists():
        run(*wp, 'core', 'download', f'--locale={a.locale}', user=key)
    config_file = web / 'wp-config.php'
    if not config_file.exists():
        run_with_password(*wp, 'config', 'create', f'--dbname={key}', f'--dbuser={key}',
                          '--prompt=dbpass', data=entry['password'] + '\n', user=key,
                          operation='WordPress configuration')
    run('chmod', '0600', config_file, user=key)
    installed = subprocess.run(['runuser', '-u', key, '--', *wp, 'core', 'is-installed'],
                               check=False).returncode
    if installed not in (0, 1):
        raise ValueError('Could not determine WordPress installation state')
    if installed == 1:
        password_file = ROOT / (d + '.admin-password')
        password = wordpress_password(a, password_file)
        run_with_password(*wp, 'core', 'install', f'--url=http://{d}', f'--title={a.title or d}',
                          f'--admin_user={a.admin}', f'--admin_email={a.email}', '--skip-email',
                          '--prompt=admin_password', data=password + '\n', user=key,
                          operation='WordPress installation')
        print('WordPress installed successfully.')
        if password_file.is_file():
            print('Generated admin password file:', password_file)
    values = setting_values(a, ('description', 'timezone'))
    if values:
        general_settings(s, d, values)
    render(s, d)
    s['sites'][d]['stage'] = 'wordpress-ready'
    save(s)
    if a.ssl:
        ssl(a)


def unpack_joomla(web, key, php):
    major = 6 if tuple(map(int, php.split('.'))) >= (8, 3) else 5
    version, checksum = JOOMLA_RELEASES[major]
    print(f'Downloading Joomla {version}', flush=True)
    url = (f'https://github.com/joomla/joomla-cms/releases/download/{version}/'
           f'Joomla_{version}-Stable-Full_Package.zip')
    with tempfile.TemporaryDirectory(prefix='.joomla-', dir=web.parent) as folder:
        archive = P(folder) / 'joomla.zip'
        unpacked = P(folder) / 'public'
        run('curl', '--fail', '--silent', '--show-error', '--location', '--retry', '2',
            '--connect-timeout', '15', '--max-time', '180', '--proto', '=https',
            '--proto-redir', '=https', '--output', archive, url)
        if hashlib.sha256(archive.read_bytes()).hexdigest() != checksum:
            raise ValueError('Joomla package checksum mismatch')
        run('unzip', '-q', archive, '-d', unpacked)
        if not (unpacked / 'installation/joomla.php').is_file():
            raise ValueError('Joomla CLI installer is missing from the release package')
        run('chown', '-hR', f'{key}:{key}', unpacked)
        unpacked.chmod(0o755)
        unpacked.replace(web)


def install_joomla_cms(a, web, entry, php, database='mysql'):
    key = entry['user']
    password_file = ROOT / (a.domain + '.admin-password')
    password = admin_password(a, password_file, 'Joomla')
    driver, host = ('pgsql', '127.0.0.1') if database == 'postgresql' else ('mysqli', 'localhost')
    arguments = [
        str(web / 'installation/joomla.php'), 'install', '--no-interaction',
        f'--site-name={a.title or a.domain}', f'--admin-user={a.admin}',
        f'--admin-username={a.admin}', f'--admin-email={a.email}', f'--admin-password={password}',
        f'--db-type={driver}', f'--db-host={host}', f'--db-name={key}', f'--db-user={key}',
        f'--db-pass={entry["password"]}', '--db-prefix=ozd_', '--db-encryption=0', '--public-folder=',
    ]
    # Populate Joomla's CLI argument array inside PHP so passwords stay out of OS process arguments.
    launcher = """
$argv = $_SERVER['argv'] = json_decode(stream_get_contents(STDIN), true, 512, JSON_THROW_ON_ERROR);
$argc = $_SERVER['argc'] = count($argv);
chdir(dirname($argv[0], 2));
require $argv[0];
"""
    run_with_password(f'/usr/bin/php{php}', '-d', 'register_argc_argv=1', '-r', launcher,
                      data=json.dumps(arguments), user=key, operation='Joomla installation')


def joomla(a):
    d = a.domain = domain(a.domain)
    if a.cmd == 'joomla':
        prompt_application_identity(a, 'Joomla')
        prompt_site_settings(a)
    validate_site_settings('joomla', setting_values(a, ('description', 'timezone')))
    site(a, configure_web=False, application='joomla')
    s = state()
    entry = managed_site(s, d)
    database = entry.get('database', s['db'])
    web = SITE_ROOT / d / 'public'
    installer = web / 'installation/joomla.php'
    config_file = web / 'configuration.php'
    if not entry.get('joomla_installed'):
        if not any(web.iterdir()):
            unpack_joomla(web, entry['user'], s['php'])
        if not config_file.is_file():
            if not installer.is_file():
                raise ValueError('Joomla installer is missing and the site is incomplete')
            install_joomla_cms(a, web, entry, s['php'], database)
        if not config_file.is_file():
            raise ValueError('Joomla CLI did not write configuration.php')
        admin_query = ('SELECT COUNT(*) FROM ozd_users u JOIN ozd_user_usergroup_map m '
                       'ON m.user_id = u.id WHERE m.group_id = 8 AND u.block = 0;')
        if database == 'postgresql':
            admin_count = psql(entry['user'], admin_query).strip()
        else:
            client = 'mariadb' if database == 'mariadb' else 'mysql'
            admin_count = run(client, '--batch', '--skip-column-names', entry['user'],
                              data=admin_query, capture=True).strip()
        if not admin_count.isdecimal() or int(admin_count) == 0:
            raise ValueError('Joomla CLI did not create an active administrator')
        run('chmod', '0600', config_file, user=entry['user'])
        if (web / 'installation').exists():
            run('rm', '-rf', '--', web / 'installation', user=entry['user'])
        entry['joomla_installed'] = True
        print('Joomla installed successfully.')
    if not config_file.is_file():
        raise ValueError('The managed Joomla configuration is missing')
    entry['stage'] = 'joomla-ready'
    save(s)
    values = setting_values(a, ('description', 'timezone'))
    if values:
        general_settings(s, d, values)
    password_file = ROOT / (d + '.admin-password')
    if password_file.is_file():
        print('Generated admin password file:', password_file)
    if a.ssl:
        ssl(a)
    if a.cmd == 'joomla':
        scheme = 'https' if a.ssl or entry['ssl'] else 'http'
        host = (f'www.{d}' if a.www else d) if a.www is not None else entry.get('canonical_host', d)
        print(f'Joomla administration: {scheme}://{host}/administrator/')


def ssl(a):
    d = domain(a.domain)
    s = state()
    entry = managed_site(s, d)
    add_www = a.www is True and not entry.get('www', False)
    canonical = entry.get('canonical_host', d)
    if a.www is not None:
        canonical = f'www.{d}' if a.www else d
    if add_www:
        if d.startswith('www.'):
            raise ValueError('Use --www with the base domain')
        alias = domain(f'www.{d}')
        if alias in s['sites']:
            raise ValueError(f'{alias} is already managed as a separate site')

    names = ['-d', d]
    if add_www or entry.get('www'):
        names.extend(('-d', f'www.{d}'))
    ACME_ROOT.mkdir(mode=0o755, parents=True, exist_ok=True)
    render(s, d, pending_www=add_www)
    cmd = ['certbot', 'certonly', '--webroot', '-w', str(ACME_ROOT),
           '--cert-name', d, *names, '--non-interactive', '--agree-tos',
           '--email', a.email, '--keep-until-expiring']
    if add_www:
        cmd.append('--expand')
    try:
        run(*cmd)
        updated = entry | {'ssl': True, 'canonical_host': canonical}
        if add_www:
            updated['www'] = True
        s['sites'][d] = updated
        render(s, d)
    except (OSError, ValueError, subprocess.CalledProcessError, KeyboardInterrupt):
        if add_www:
            s['sites'][d] = entry
            try:
                render(s, d)
            except (OSError, ValueError, subprocess.CalledProcessError) as restore_error:
                print(f'Could not restore web configuration for {d}: {restore_error}', file=sys.stderr)
        raise
    save(s)

    web = SITE_ROOT / d / 'public'
    if entry.get('application') != 'joomla' and (web / 'wp-config.php').exists():
        wp = wp_cli(s, web)
        if s['web'] == 'proxy':
            run(*wp, 'config', 'set', 'FORCE_SSL_ADMIN', 'true', '--raw', user=entry['user'])
        for option in ('home', 'siteurl'):
            run(*wp, 'option', 'update', option, 'https://' + canonical, user=entry['user'])
    updated['stage'] = 'https-ready'
    save(s)


def dns(a):
    d = domain(a.domain)
    ns = domain(a.ns)
    ip = str(ipaddress.IPv4Address(a.ip))
    zone = P('/etc/bind/ozd') / (d + '.zone')
    zone.parent.mkdir(mode=0o755, exist_ok=True)
    zone.parent.chmod(0o755)
    previous = zone.read_text() if zone.is_file() else None
    serial_match = re.search(r'\((\d+) ', previous or '')
    serial = max(int(datetime.now(timezone.utc).timestamp()),
                 int(serial_match[1]) + 1 if serial_match else 0)
    if serial > 4294967295:
        raise ValueError('DNS serial out of range; review zone manually')
    content = (f'$TTL 3600\n@ IN SOA {ns}. hostmaster.{d}. ({serial} 3600 900 1209600 300)'
               f'\n@ IN NS {ns}.\n@ IN A {ip}\nwww IN A {ip}\n')
    if ns.endswith('.' + d) and ns != 'www.' + d:
        content += f'{ns}. IN A {ip}\n'
    local = P('/etc/bind/named.conf.local')
    line = f'zone "{d}" {{ type master; file "{zone}"; }};'
    old = local.read_text()
    with config_transaction() as stage:
        stage(zone, content, ['named-checkconf', '-z'], 'named')
        run('named-checkzone', d, zone)
        stage(local, old if line in old.splitlines() else old.rstrip() + '\n' + line + '\n',
              ['named-checkconf', '-z'], 'named')


def backup(a):
    s = state()
    if a.all:
        failures = []
        for name in sorted(s['sites']):
            try:
                backup_site(s, name)
            except (OSError, ValueError, subprocess.CalledProcessError) as exc:
                failures.append(name)
                print(f'Backup failed for {name}: {exc}', file=sys.stderr)
        return 1 if failures else 0
    if not a.domain:
        raise ValueError('Provide a domain or use --all')
    backup_site(s, domain(a.domain))


def backup_site(s, d):
    if d not in s['sites']:
        raise ValueError(f'Site not managed: {d}')
    user = s['sites'][d]['user']
    home = SITE_ROOT / d
    if not (home / 'public').is_dir():
        raise ValueError('Site files are not available')
    backups = ROOT / 'backups'
    backups.mkdir(mode=0o700, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.backup-', dir=backups) as temp:
        temp = P(temp)
        database = s['sites'][d].get('database', s['db'])
        if database == 'postgresql':
            dump = ['runuser', '-u', 'postgres', '--', '/usr/bin/pg_dump', '--format=plain', '--dbname', user]
        else:
            client = 'mariadb-dump' if database == 'mariadb' else 'mysqldump'
            dump = [client, '--single-transaction', '--no-tablespaces', '--', user]
        with (temp / 'database.sql').open('wb') as output:
            options = {'cwd': '/'} if database == 'postgresql' else {}
            subprocess.run(dump, stdout=output, check=True, **options)
        files = ['public']
        library_dir = home / 'php-libraries'
        if library_dir.is_dir() and not library_dir.is_symlink():
            files.extend(f'php-libraries/{name}' for name in ('composer.json', 'composer.lock')
                         if (library_dir / name).is_file())
        with (temp / 'site.tar.gz').open('wb') as output:
            subprocess.run(['runuser', '-u', user, '--', 'tar', '-czf', '-',
                            '-C', str(home), *files], stdout=output, check=True)
        write(temp / 'manifest.json', json.dumps({'domain': d, 'database': user, 'database_engine': database,
              'created_at': datetime.now(timezone.utc).isoformat()}, indent=2) + '\n', 0o600)
        final = backups / (d + '-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
                           + '-' + secrets.token_hex(4))
        # Publish a directory only after every required component succeeds.
        ready = temp / 'complete'
        ready.mkdir(mode=0o700)
        for filename in ('database.sql', 'site.tar.gz', 'manifest.json'):
            path = temp / filename
            path.chmod(0o600)
            path.rename(ready / filename)
        ready.rename(final)
    print(final)


def system_upgrade(a):
    if not a.apply:
        print('OZD Server: preview using the current local APT package lists', flush=True)
        apt('-s', '--with-new-pkgs', '--no-remove', 'upgrade')
        return
    apt_update()
    apt('-y', '--with-new-pkgs', '--no-remove', 'upgrade')
    if P('/run/reboot-required').exists():
        print('Ubuntu reports that a reboot is required.')
    return status(a)


def select_extensions(available, requested):
    if not requested:
        if not sys.stdin.isatty():
            raise ValueError('Specify extension names when running without an interactive terminal')
        menu = list(available)
        for index, name in enumerate(menu, 1):
            print(f'{index}. {name} - {PHP_EXTENSIONS[name]}')
        response = input('Choose extension numbers or names separated by space or comma. Enter cancels: ')
        requested = response.replace(',', ' ').split()
        selection = {str(index): name for index, name in enumerate(menu, 1)}
        requested = [selection.get(item, item) for item in requested]
    missing = sorted(set(requested) - available.keys())
    if missing:
        raise ValueError('Unavailable or unknown PHP extensions: ' + ', '.join(missing))
    return [available[name] for name in dict.fromkeys(requested)]


def php_extensions(a):
    version = state()['php']
    if a.action == 'install':
        apt_update()
    available = {}
    for name in PHP_EXTENSIONS:
        package = f'php{version}-{name}'
        if package_candidate(package):
            available[name] = package
    if a.action == 'list':
        for name, description in PHP_EXTENSIONS.items():
            package = available.get(name, 'unavailable in the local APT index')
            print(f'{name:12} {description:30} {package}')
        return
    if not available:
        raise ValueError(f'No PHP {version} extension packages are available')
    selected = select_extensions(available, a.extensions)
    if selected:
        apt('install', '-y', '--no-remove', *selected)
        service = f'php{version}-fpm'
        run(f'/usr/sbin/php-fpm{version}', '-t')
        run('systemctl', 'reload', service)


def python_install(a):
    if not a.domain:
        if a.requirements:
            raise ValueError('Specify a managed domain to install Python dependencies')
        apt_update()
        apt('install', '-y', '--no-remove', 'python3', 'python3-venv')
        run('/usr/bin/python3', '--version')
        return

    name = domain(a.domain)
    entry = managed_site(state(), name)
    home = SITE_ROOT / name
    if home.is_symlink() or not home.is_dir() or home.stat().st_uid != 0:
        raise ValueError('Managed site directory is missing or is not root-owned')
    requirements = P(a.requirements).absolute() if a.requirements else None
    if requirements and not requirements.is_file():
        raise ValueError('Requirements file not found')

    apt_update()
    apt('install', '-y', '--no-remove', 'python3', 'python3-venv')
    user = entry['user']
    account = pwd.getpwnam(user)
    venv = home / '.venv'
    if venv.is_symlink():
        raise ValueError('Refusing a symbolic link as the Python environment directory')
    if not venv.exists():
        venv.mkdir(mode=0o700)
    if not venv.is_dir():
        raise ValueError('Python environment path must be a directory')
    if venv.stat().st_uid == 0 and not any(venv.iterdir()):
        os.chown(venv, account.pw_uid, account.pw_gid)
    if venv.stat().st_uid != account.pw_uid:
        raise ValueError('Python environment ownership differs from the managed site account')

    run('/usr/bin/python3', '-I', '-m', 'venv', venv, user=user)
    pip = (venv / 'bin' / 'python', '-I', '-m', 'pip', '--isolated', '--disable-pip-version-check')
    if requirements:
        run(*pip, 'install', '--no-cache-dir', '-r', requirements, user=user)
    run(*pip, 'check', user=user)
    print(f'OZD Server Python environment: {venv}')


def service_operation(a):
    s = state()
    version = s['php']
    available = {
        'nginx': ('nginx', ('nginx', '-t')),
        'apache': ('apache2', ('apache2ctl', 'configtest')),
        'php': (f'php{version}-fpm', (f'/usr/sbin/php-fpm{version}', '-t')),
    }
    web_profiles = {'nginx': ['nginx'], 'apache': ['apache'], 'proxy': ['apache', 'nginx']}
    enabled = web_profiles[s['web']]
    targets = enabled if a.component == 'web' else [a.component]
    if a.component not in ('web', 'php') and a.component not in enabled:
        raise ValueError(f'{a.component} is not part of the active web profile')
    if a.action == 'status':
        run('systemctl', '--no-pager', 'status', *(available[component][0] for component in targets))
        return
    for component in targets:
        run(*available[component][1])
    if a.action == 'reload':
        run('systemctl', 'reload', *(available[component][0] for component in targets))


def install_composer(version):
    apt_update()
    apt('install', '-y', '--no-remove', 'composer')
    run(f'/usr/bin/php{version}', '/usr/bin/composer', '--version', '--no-plugins', '--no-scripts',
        user='www-data', cwd='/')


def composer_operation(a):
    s = state()
    executable = P('/usr/bin/composer')
    php = f"/usr/bin/php{s['php']}"
    if a.action == 'install' and not a.domain:
        return install_composer(s['php'])

    name = domain(a.domain)
    user = managed_site(s, name)['user']
    account = pwd.getpwnam(user)
    home = SITE_ROOT / name
    if home.is_symlink() or not home.is_dir() or home.stat().st_uid != 0:
        raise ValueError('Managed site directory is missing or is not root-owned')
    project = home / 'php-libraries'
    if a.action == 'install' and not (project / 'composer.json').is_file():
        raise ValueError('No composer.json in the site library directory; use composer require or supply the manifest')
    if a.action == 'require' and not all(
            re.fullmatch(r'[a-z0-9][a-z0-9_.-]*/[a-z0-9][a-z0-9_.-]*(?::[0-9A-Za-z.*^~<>=|!,+-]+)?', item)
            for item in a.packages):
        raise ValueError('Use Composer package names such as psr/log or psr/log:^3.0')
    if project.is_symlink() or (project.exists() and not project.is_dir()):
        raise ValueError('Invalid site library directory')
    if not project.exists():
        project.mkdir(mode=0o700)
        os.chown(project, account.pw_uid, account.pw_gid)
    if project.stat().st_uid != account.pw_uid:
        raise ValueError('Site library directory must belong to the site account')
    if not executable.is_file():
        install_composer(s['php'])
    # Composer may need an install cache, kept outside the web root.
    run('/usr/bin/env', f'COMPOSER_HOME={project / ".composer"}', 'COMPOSER=composer.json', php, executable,
        '--no-interaction', '--no-plugins', '--no-scripts', a.action, *getattr(a, 'packages', ()),
        user=user, cwd=project)
    print(f'Composer libraries: {project / "vendor"}')


def site_options(parser, install=False):
    parser.add_argument('--title', help='Site title')
    parser.add_argument('--description', help='Site description')
    parser.add_argument('--timezone', help='IANA time zone, e.g. Europe/Istanbul')
    if install:
        parser.add_argument('--configure', action='store_true',
                            help='Prompt for optional site settings; Enter keeps defaults')


def integer_range(minimum, maximum):
    def parse(value):
        number = int(value)
        if not minimum <= number <= maximum:
            raise argparse.ArgumentTypeError(f'expected an integer from {minimum} to {maximum}')
        return number
    return parse


def main():
    p = argparse.ArgumentParser(prog='ozd-server', description='OZD Server | Ubuntu server management')
    sub = p.add_subparsers(dest='cmd', required=True)
    p.add_argument('--version', action='version', version=f'OZD Server {VERSION}')
    i = sub.add_parser('install')
    i.add_argument('--web', choices=['nginx', 'apache', 'proxy'])
    i.add_argument('--db', choices=DATABASES)
    i.add_argument('--with-composer', action='store_true', help='Install Composer from Ubuntu packages')
    i.add_argument('--firewall', action=argparse.BooleanOptionalAction)
    i.add_argument('--ssh-port', type=int)
    i.add_argument('--php', choices=PHP_VERSIONS, help='PHP branch for a new installation')
    i.add_argument('--php-sury', action=argparse.BooleanOptionalAction,
                   help='Allow packages.sury.org if the selected PHP branch is unavailable in APT')
    i.add_argument('--config', help='JSON installation settings')
    preview = i.add_mutually_exclusive_group()
    preview.add_argument('--dry-run', action='store_true')
    preview.add_argument('--check-host', action='store_true', help='Read-only host preflight')
    i.add_argument('--wp-cli-sha256', default=WP_CLI_SHA256,
                   help='Override the bundled SHA-256 for the pinned WP-CLI release')
    i.add_argument('domain', nargs='?', help='Domain for automatic application and SSL setup')
    i.add_argument('--app', choices=('wordpress', 'joomla'), default='wordpress',
                   help='Application to install with the domain (default: wordpress)')
    i.add_argument('--www', action=argparse.BooleanOptionalAction, default=True,
                   help='Use www as the primary address (default); --no-www uses the base domain')
    i.add_argument('--admin', help='Application login; prompt if omitted')
    i.add_argument('--email', help='Application and SSL email; prompt if omitted')
    site_options(i, install=True)
    i.add_argument('--locale', help='WordPress locale (default: tr_TR)')
    i.add_argument('--unattended', action='store_true',
                   help='Generate a password and require --email; intended for automation')
    i.set_defaults(fn=install_project)
    for name, action, fn in (('site', 'create', site), ('ssl', 'install', ssl), ('dns', 'create', dns)):
        q = sub.add_parser(name)
        q.add_argument('action', choices=[action])
        q.add_argument('domain')
        q.set_defaults(fn=fn)
        if name == 'ssl':
            q.add_argument('--email', required=True)
            q.add_argument('--www', action=argparse.BooleanOptionalAction)
        elif name == 'dns':
            q.add_argument('--ip', required=True)
            q.add_argument('--ns', required=True)
        else:
            q.add_argument('--database', choices=DATABASES)
    for name, fn in (('wordpress', wordpress), ('joomla', joomla)):
        cms = sub.add_parser(name)
        actions = cms.add_subparsers(dest='action', required=True)
        q = actions.add_parser('install')
        q.add_argument('domain')
        q.add_argument('--email', required=True)
        q.add_argument('--www', action=argparse.BooleanOptionalAction,
                       help='Also certify www and use it as the primary site name')
        q.add_argument('--admin', default='siteadmin' if name == 'wordpress' else None)
        q.add_argument('--unattended', action='store_true')
        q.add_argument('--ssl', action='store_true')
        site_options(q, install=True)
        if name == 'wordpress':
            q.add_argument('--locale', default='tr_TR')
        else:
            q.add_argument('--database', choices=DATABASES)
        q.set_defaults(fn=fn)
        native = actions.add_parser('cli', help='Run the native CMS CLI as the site user')
        native.add_argument('domain')
        native.add_argument('arguments', nargs=argparse.REMAINDER)
        native.set_defaults(fn=cms_cli)
        settings = actions.add_parser('settings', help='View or set general site settings')
        settings.add_argument('domain')
        site_options(settings)
        settings.set_defaults(fn=site_settings)
    service = sub.add_parser('service', help='Inspect, check or reload the configured services')
    service.add_argument('action', choices=('status', 'check', 'reload'))
    service.add_argument('component', choices=('web', 'nginx', 'apache', 'php'))
    service.set_defaults(fn=service_operation)
    pg = sub.add_parser('postgresql', help='Add PostgreSQL to the current server profile')
    pg.add_argument('action', choices=['install'])
    pg.set_defaults(fn=postgresql_install)
    composer = sub.add_parser('composer', help='Install Composer or manage private site libraries')
    composer_actions = composer.add_subparsers(dest='action', required=True)
    composer_install = composer_actions.add_parser('install')
    composer_install.add_argument('domain', nargs='?')
    composer_install.set_defaults(fn=composer_operation)
    composer_require = composer_actions.add_parser('require')
    composer_require.add_argument('domain')
    composer_require.add_argument('packages', nargs='+')
    composer_require.set_defaults(fn=composer_operation)
    sub.add_parser('status').set_defaults(fn=status)
    update = sub.add_parser('update', help='Preview or apply Ubuntu package updates')
    update.add_argument('--apply', action='store_true',
                        help='Refresh APT and apply upgrades without removing packages')
    update.set_defaults(fn=system_upgrade)
    fpm = sub.add_parser('fpm', help='View or change a managed site PHP-FPM pool')
    fpm.add_argument('domain')
    fpm.add_argument('--max-children', type=integer_range(1, 65535))
    fpm.add_argument('--idle-seconds', type=integer_range(1, 86400))
    fpm.add_argument('--max-requests', type=integer_range(0, 1000000))
    fpm.set_defaults(fn=configure_fpm)
    php = sub.add_parser('php', help='List or install extensions for the active PHP version')
    php_actions = php.add_subparsers(dest='action', required=True)
    php_actions.add_parser('list').set_defaults(fn=php_extensions)
    php_install = php_actions.add_parser('install')
    php_install.add_argument('extensions', nargs='*', help='Names from php list, or leave blank for a menu')
    php_install.set_defaults(fn=php_extensions)
    python = sub.add_parser('python', help='Install Ubuntu Python or an isolated environment for a site')
    python.add_argument('action', choices=['install'])
    python.add_argument('domain', nargs='?')
    python.add_argument('--requirements', help='Requirements file readable by the managed site account')
    python.set_defaults(fn=python_install)
    b = sub.add_parser('backup')
    b.add_argument('domain', nargs='?')
    b.add_argument('--all', action='store_true')
    b.set_defaults(fn=backup)
    a = p.parse_args()
    if (a.cmd in ('wordpress', 'joomla') and a.action == 'install'
            and a.www is not None and not a.ssl):
        p.error(f'{a.cmd} install --www/--no-www requires --ssl')
    if getattr(a, 'configure', False) and getattr(a, 'unattended', False):
        p.error('--configure requires an interactive installation')
    if a.cmd == 'install':
        if a.app == 'joomla' and not a.domain:
            p.error('--app joomla requires a domain')
        if a.app == 'joomla' and a.locale is not None:
            p.error('--locale is a WordPress option')
        a.locale = a.locale or 'tr_TR'
        install_options(a)
        if a.domain and a.app == 'wordpress' and a.db == 'postgresql':
            p.error('WordPress requires --db mysql or --db mariadb')
        if a.domain:
            a.domain = domain(a.domain)
            if a.www:
                if a.domain.startswith('www.'):
                    p.error('Provide the base domain without the www prefix')
                domain(f'www.{a.domain}')
        if a.dry_run:
            return install_plan(a)
    if os.geteuid() != 0:
        p.error('Run as root')
    if a.cmd == 'install' and a.check_host:
        inspect_host(a)
        print('Host preflight passed')
        return 0
    if a.cmd == 'backup' and a.domain and a.all:
        b.error('Pass either a domain or --all')
    if ROOT.is_symlink():
        raise ValueError(f'Refusing state symlink: {ROOT}')
    ROOT.mkdir(mode=0o700, exist_ok=True)
    metadata = ROOT.stat()
    if metadata.st_uid != 0 or stat.S_IMODE(metadata.st_mode) != 0o700:
        raise ValueError(f'State directory must be owned by root and mode 0700: {ROOT}')
    with (ROOT / 'lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if a.cmd not in ('install', 'status') and not state()['ready']:
            raise ValueError('Installation incomplete; check ozd-server status')
        return a.fn(a)


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (KeyboardInterrupt, EOFError):
        print('OZD Server operation interrupted', file=sys.stderr)
        sys.exit(130)
    except (ValueError, OSError, subprocess.CalledProcessError) as e:
        detail = str(e) if not isinstance(e, subprocess.CalledProcessError) else f'exit {e.returncode}'
        print(f'OZD Server operation failed: {type(e).__name__}: {detail}', file=sys.stderr)
        sys.exit(1)
