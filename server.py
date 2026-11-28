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
P=pathlib.Path
ROOT=P('/var/lib/ozd-server')
SITE_ROOT = P('/srv/ozd')
ACME_ROOT = P('/var/www/ozd-acme')
VERSION = '1.1.0'
WP_CLI_VERSION = '2.12.0'
WP_CLI_SHA256 = 'ce34ddd838f7351d6759068d09793f26755463b4a4610a5a5c0a97b68220d85c'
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
FPM_DEFAULTS = {'max_children': 5, 'idle_seconds': 10, 'max_requests': 0}
APT_ENV = dict(os.environ, LC_ALL='C', DEBIAN_FRONTEND='noninteractive')

def run(*args, data=None, user=None, capture=False, env=None, private=False):
    cmd=list(map(str,args))
    if user:
        script = 'umask 077; exec "$@"' if private else 'umask 022; exec "$@"'
        cmd = ['runuser', '-u', user, '--', 'sh', '-c', script, 'ozd-server'] + cmd
    stdout = subprocess.DEVNULL if private else subprocess.PIPE if capture else None
    stderr = subprocess.DEVNULL if private else None
    return subprocess.run(cmd, input=data, text=True, check=True, stdout=stdout, stderr=stderr, env=env).stdout


def run_with_password(*args, data, operation, user=None):
    try:
        run(*args, data=data, user=user, private=True)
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
                  services=checks, services_healthy=healthy)
    print(json.dumps(report, indent=2))
    return 0 if healthy else 1


def packages_for(web, db, php=None):
    prefix = 'php' + (php or '')
    packages = [f'{prefix}-{component}' for component in PHP_CORE]
    packages += ['curl', 'ca-certificates', 'bind9', 'bind9-utils', 'certbot',
                 'ufw', 'fail2ban', 'unzip', db + '-server']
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
    if settings['web'] not in ('nginx', 'apache', 'proxy') or settings['db'] not in ('mysql', 'mariadb'):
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
    if a.domain:
        plan['wordpress'] = {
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
        if hashlib.sha256(candidate.read_bytes()).hexdigest() != a.wp_cli_sha256.lower():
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
        for p in ['/etc/nginx','/etc/apache2','/var/lib/mysql','/etc/bind']:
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
    run('systemctl','enable','--now','named',f'php{v}-fpm','mysql' if a.db=='mysql' else 'mariadb','fail2ban')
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


def site(a, configure_web=True):
    s = state()
    d = domain(a.domain)
    key = 'ozd_' + hashlib.sha256(d.encode()).hexdigest()[:16]
    home = str(SITE_ROOT / d)
    web = home + '/public'
    if d.startswith('www.') and s['sites'].get(d[4:], {}).get('www'):
        raise ValueError(f'{d} is already a www alias of {d[4:]}')
    if d not in s['sites']:
        if P(home).exists(): raise ValueError('Existing directory')
        s['sites'][d]={'user':key,'password':secrets.token_hex(24),'ssl':False}
    s['sites'][d]['stage'] = 'site-setup'
    save(s)
    entry=s['sites'][d]
    try: pwd.getpwnam(key)
    except KeyError: run('useradd','--system','--user-group','--home-dir',home,'--shell','/usr/sbin/nologin',key)
    SITE_ROOT.mkdir(mode=0o755, exist_ok=True)
    P(home).mkdir(mode=0o755, exist_ok=True)
    P(web).mkdir(mode=0o755, exist_ok=True)
    run('chown', f'{key}:{key}', web)
    P(home).chmod(0o755)
    P(web).chmod(0o755)
    ACME_ROOT.mkdir(mode=0o755, parents=True, exist_ok=True)
    sql = (f"CREATE DATABASE IF NOT EXISTS `{key}` CHARACTER SET utf8mb4; "
           f"CREATE USER IF NOT EXISTS '{key}'@'localhost' IDENTIFIED BY '{entry['password']}'; "
           f"GRANT ALL ON `{key}`.* TO '{key}'@'localhost';\n")
    run_with_password('mariadb' if s['db'] == 'mariadb' else 'mysql',
                      data=sql, operation='Site database setup')
    with config_transaction() as stage:
        stage_fpm(s, d, stage)
        if configure_web:
            render_configs(s, d, stage)
    s['sites'][d]['stage'] = 'site-ready' if configure_web else 'wordpress-install'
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

        def nginx_vhost(listen, name_alias):
            names = f'{d} {name_alias}' if name_alias else d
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
    {body}
}}
"""

        content = nginx_vhost('listen 80;', http_alias)
        if entry['ssl']:
            tls = ('listen 443 ssl;\n'
                   f'    ssl_certificate {cert}/fullchain.pem;\n'
                   f'    ssl_certificate_key {cert}/privkey.pem;')
            content += nginx_vhost(tls, alias)
        stage(f'/etc/nginx/sites-enabled/{d}.conf', content, ['nginx', '-t'], 'nginx')


def wp_cli(settings, web):
    path = P('/usr/local/bin/wp')
    with path.open('rb') as handle:
        first_line = handle.readline(256).strip()
    if first_line.startswith(b'<?php') or re.fullmatch(rb'#!.*[ /]php(?:8\.\d+)?', first_line):
        return (f"/usr/bin/php{settings['php']}", str(path), f'--path={web}')
    return (str(path), f'--path={web}')


def prompt_wordpress_identity(a):
    if not a.unattended and not sys.stdin.isatty():
        raise ValueError('Run setup in a terminal or provide --unattended and --email')
    if a.admin is None:
        a.admin = 'siteadmin' if a.unattended else input('WordPress username [siteadmin]: ').strip() or 'siteadmin'
    if a.email is None:
        if a.unattended:
            raise ValueError('--unattended requires --email')
        a.email = input('WordPress and SSL email: ').strip()
    if not re.fullmatch(r'[A-Za-z0-9_.@-]{1,60}', a.admin):
        raise ValueError('Invalid WordPress username')
    if not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', a.email):
        raise ValueError('Enter a valid email address')


def install_project(a):
    if not a.domain:
        return install(a)
    prompt_wordpress_identity(a)
    print('OZD Server: point the necessary DNS records at this server before SSL validation.', flush=True)
    if not inspect_host(a)['ready']:
        install(a)
    a.ssl = True
    wordpress(a)
    host = f'www.{a.domain}' if a.www else a.domain
    print(f'OZD Server installation complete: https://{host}/')
    print(f'WordPress administration: https://{host}/wp-admin/')


def wordpress_password(a, password_file):
    if password_file.is_file():
        return password_file.read_text().rstrip('\n')
    if not a.unattended:
        with warnings.catch_warnings():
            warnings.simplefilter('error', getpass.GetPassWarning)
            try:
                password = getpass.getpass('WordPress admin password (hidden, empty = generated): ')
            except getpass.GetPassWarning:
                raise ValueError('A terminal with hidden input or --unattended is required') from None
        if password:
            return password
    password = secrets.token_urlsafe(24)
    write(password_file, password + '\n', 0o600)
    return password


def wordpress(a):
    d = domain(a.domain)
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
    render(s, d)
    s['sites'][d]['stage'] = 'wordpress-ready'
    save(s)
    if a.ssl:
        ssl(a)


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
    if (web / 'wp-config.php').exists():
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
        database = 'mariadb-dump' if s['db'] == 'mariadb' else 'mysqldump'
        with (temp / 'database.sql').open('wb') as output:
            subprocess.run([database, '--single-transaction', '--no-tablespaces',
                            '--', user], stdout=output, check=True)
        with (temp / 'site.tar.gz').open('wb') as output:
            subprocess.run(['runuser', '-u', user, '--', 'tar', '-czf', '-',
                            '-C', str(home), 'public'], stdout=output, check=True)
        write(temp / 'manifest.json', json.dumps({'domain': d, 'database': user,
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
    i.add_argument('--db', choices=['mysql', 'mariadb'])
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
    i.add_argument('domain', nargs='?', help='Domain for automatic WordPress and SSL setup')
    i.add_argument('--www', action=argparse.BooleanOptionalAction, default=True,
                   help='Use www as the primary address (default); --no-www uses the base domain')
    i.add_argument('--admin', help='WordPress login; prompt if omitted')
    i.add_argument('--email', help='WordPress and SSL email; prompt if omitted')
    i.add_argument('--title', help='WordPress site title')
    i.add_argument('--locale', default='tr_TR')
    i.add_argument('--unattended', action='store_true',
                   help='Generate a password and require --email; intended for automation')
    i.set_defaults(fn=install_project)
    for name,fn in [('site',site),('wordpress',wordpress),('ssl',ssl),('dns',dns)]:
        q=sub.add_parser(name); q.add_argument('action',choices=['create' if name in ('site','dns') else 'install']); q.add_argument('domain'); q.set_defaults(fn=fn)
        if name in ('wordpress', 'ssl'):
            q.add_argument('--email', required=True)
            q.add_argument('--www', action=argparse.BooleanOptionalAction,
                           help='Also certify www and use it as the primary site name')
        if name=='wordpress':
            q.add_argument('--title'); q.add_argument('--admin',default='siteadmin'); q.add_argument('--locale',default='tr_TR'); q.add_argument('--unattended',action='store_true'); q.add_argument('--ssl',action='store_true')
        if name=='dns': q.add_argument('--ip',required=True); q.add_argument('--ns',required=True)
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
    if a.cmd == 'wordpress' and a.www is not None and not a.ssl:
        p.error('wordpress install --www requires --ssl')
    if a.cmd == 'install':
        install_options(a)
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
