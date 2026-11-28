#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Invoke only inside a clean disposable Ubuntu VM.
set -euo pipefail
if [[ ${OZD_DISPOSABLE_VM:-} != yes || $EUID != 0 ]]; then
  echo 'Use root in a disposable Ubuntu VM with OZD_DISPOSABLE_VM=yes' >&2
  exit 2
fi
if [[ $# -lt 2 || $# -gt 3 ]]; then
  echo 'Usage: smoke-ubuntu.sh WEB DB [WP_CLI_SHA256]' >&2
  exit 2
fi
cd "$(dirname "$0")/.."
args=(--web "$1" --db "$2")
if [[ $# == 3 ]]; then args+=(--wp-cli-sha256 "$3"); fi
if [[ -n ${OZD_PHP:-} ]]; then args+=(--php "$OZD_PHP"); fi
if [[ ${OZD_PHP_SURY:-false} == true ]]; then args+=(--php-sury); fi
domain=ozd-smoke.example.test
host="www.$domain"
if [[ ${OZD_NO_WWW:-false} == true ]]; then
  args+=(--no-www)
  host="$domain"
fi
fixture=$(mktemp -d)
trap 'rm -rf "$fixture"' EXIT
# This local CA fixture exercises OZD Server's complete path without public DNS or ACME.
cat > "$fixture/certbot" <<'CERTBOT'
#!/usr/bin/env bash
set -euo pipefail
names=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    --cert-name) domain=$2; shift 2 ;;
    -d) names+=("DNS:$2"); shift 2 ;;
    *) shift ;;
  esac
done
san=$(IFS=,; printf '%s' "${names[*]}")
install -d "/etc/letsencrypt/live/$domain"
umask 077
openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj "/CN=$domain" \
  -addext "subjectAltName=$san" -keyout "/etc/letsencrypt/live/$domain/privkey.pem" \
  -out "/etc/letsencrypt/live/$domain/fullchain.pem" >/dev/null 2>&1
CERTBOT
chmod 700 "$fixture/certbot"
result=0
PATH="$fixture:$PATH" bash install.sh "$domain" "${args[@]}" --email admin@example.test \
  --admin siteadmin --unattended --title "OZD Smoke" >"$fixture/install.log" 2>&1 || result=$?
python3 - "$fixture/install.log" "$domain" <<'PYTHON'
import json
from pathlib import Path
import sys
log, domain = Path(sys.argv[1]), sys.argv[2]
root = Path('/var/lib/ozd-server')
password_file = root / f'{domain}.admin-password'
state_file = root / 'state.json'
credentials = []
if password_file.is_file():
    credentials.append(password_file.read_text().strip())
if state_file.is_file():
    entry = json.loads(state_file.read_text())['sites'].get(domain, {})
    credentials.append(entry.get('password', ''))
output = log.read_text(errors='replace')
if any(password and password in output for password in credentials):
    raise SystemExit('Setup printed a credential. The installer log is withheld.')
PYTHON
cat "$fixture/install.log"
test "$result" -eq 0
ozd-server status
curl --fail --silent --show-error --location --max-time 30 --noproxy '*' \
  --cacert "/etc/letsencrypt/live/$domain/fullchain.pem" \
  --resolve "$domain:443:127.0.0.1" --resolve "www.$domain:443:127.0.0.1" \
  --output "$fixture/index" --write-out '%{url_effective}\n' "https://$domain/" |
  grep -Fx "https://$host/"
grep -Fq 'OZD Smoke' "$fixture/index"
ozd-server fpm "$domain" --max-children 6 --max-requests 250
ozd-server fpm "$domain" | python3 -c 'import json,sys; assert json.load(sys.stdin)["max_children"] == 6'
ozd-server php list
ozd-server python install "$domain"
"/srv/ozd/$domain/.venv/bin/python" -m pip check
ozd-server update
ozd-server dns create "$domain" --ip 192.0.2.42 --ns "ns.$domain"
named-checkzone "$domain" "/etc/bind/ozd/$domain.zone"
backup=$(ozd-server backup "$domain")
test -s "$backup/database.sql"
test -s "$backup/manifest.json"
tar -tzf "$backup/site.tar.gz" | grep -Fx 'public/wp-config.php'
echo 'One-command WordPress, local TLS, PHP-FPM, Python venv, APT preview, database, BIND and backup smoke checks passed.'
