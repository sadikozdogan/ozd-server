#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
for arg in "$@"; do
  case "$arg" in
    --dry-run|--check-host|-h|--help) exec /usr/bin/python3 ./server.py install "$@" ;;
  esac
done
[[ $EUID == 0 ]] || { echo 'OZD Server setup requires sudo' >&2; exit 1; }
# Validate the target before changing the host.
/usr/bin/python3 ./server.py install "$@" --check-host
if [[ -e /usr/local/bin/ozd-server || -L /usr/local/bin/ozd-server ]]; then
  [[ -L /usr/local/bin/ozd-server && $(readlink /usr/local/bin/ozd-server) == /opt/ozd-server/server.py ]] || { echo "Existing ozd-server command is not managed by this installer" >&2; exit 1; }
fi
install -d -m 755 /opt/ozd-server
tmp=$(mktemp /opt/ozd-server/.server.XXXXXXXX)
trap 'rm -f -- "$tmp"' EXIT
install -m 755 server.py "$tmp"
mv -f -- "$tmp" /opt/ozd-server/server.py
ln -sfnT /opt/ozd-server/server.py /usr/local/bin/ozd-server
exec /usr/local/bin/ozd-server install "$@"
