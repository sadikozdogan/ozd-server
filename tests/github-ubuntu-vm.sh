#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-or-later
set -euo pipefail
# Run only in a GitHub-hosted runner. The installer runs inside the guest.
[[ ${GITHUB_ACTIONS:-} == true && ${RUNNER_ENVIRONMENT:-} == github-hosted ]] || {
  echo 'This script is for a GitHub-hosted runner.' >&2
  exit 2
}
web=${OZD_WEB:-nginx}
app=${OZD_APP:-wordpress}
db=${OZD_DB:-mysql}
php=${OZD_PHP:-}
php_sury=${OZD_PHP_SURY:-false}
no_www=${OZD_NO_WWW:-false}
# Digest listed for the exact PHAR on GitHub's upstream release assets page.
digest=${OZD_WP_CLI_SHA256:-ce34ddd838f7351d6759068d09793f26755463b4a4610a5a5c0a97b68220d85c}
case "$web" in nginx|apache|proxy) ;; *) exit 2 ;; esac
case "$app" in wordpress|joomla) ;; *) exit 2 ;; esac
case "$db" in mysql|mariadb|postgresql) ;; *) exit 2 ;; esac
[[ $db != postgresql || $app == joomla ]] || { echo "PostgreSQL requires Joomla in this test"; exit 2; }
case "$php" in ""|8.3|8.4|8.5) ;; *) exit 2 ;; esac
case "$php_sury" in true|false) ;; *) exit 2 ;; esac
case "$no_www" in true|false) ;; *) exit 2 ;; esac
[[ $digest =~ ^[0-9a-fA-F]{64}$ ]] || { echo 'Invalid WP-CLI SHA-256' >&2; exit 2; }

root=$(cd "$(dirname "$0")/.." && pwd -P)
work=$(mktemp -d "${RUNNER_TEMP:-/tmp}/ozd-vm.XXXXXXXX")
vm_pid=
cleanup() {
  local result=$?
  trap - EXIT
  if [[ -n $vm_pid ]]; then
    kill "$vm_pid" 2>/dev/null || true
    wait "$vm_pid" 2>/dev/null || true
  fi
  if (( result != 0 )) && [[ -f $work/serial.log ]]; then
    echo 'Guest boot log (last 80 lines):' >&2
    tail -n 80 "$work/serial.log" >&2
  fi
  rm -rf -- "$work"
  exit "$result"
}
trap cleanup EXIT
cd "$work"

base=https://cloud-images.ubuntu.com/releases/noble/release
image=ubuntu-24.04-server-cloudimg-amd64.img
download() {
  curl --proto '=https' --proto-redir '=https' --fail --silent --show-error \
       --location --retry 3 --max-time 420 --output "$1" "$base/$1"
}
download SHA256SUMS
download "$image"
awk -v filename="$image" '($2 == filename || $2 == "*" filename) {print; found++} END {if (found != 1) exit 1}' SHA256SUMS > image.sha256
sha256sum --check image.sha256
qemu-img create -f qcow2 -F qcow2 -b "$work/$image" guest.qcow2 16G

ssh-keygen -q -t ed25519 -N '' -f client
ssh-keygen -q -t ed25519 -N '' -f host
printf '[127.0.0.1]:22222 %s\n' "$(cut -d' ' -f1-2 host.pub)" > known_hosts
{
  cat <<EOF
#cloud-config
ssh_pwauth: false
disable_root: true
ssh_authorized_keys:
  - $(cat client.pub)
ssh_deletekeys: true
ssh_keys:
  ed25519_public: $(cut -d' ' -f1-2 host.pub)
  ed25519_private: |
EOF
  sed 's/^/    /' host
} > user-data
printf 'instance-id: ozd-ci\nlocal-hostname: ozd-ci\n' > meta-data
cloud-localds seed.img user-data meta-data
# Start in a separate VM even though the runner already contains web servers and MySQL.
cp /usr/share/OVMF/OVMF_VARS_4M.fd vars.fd
accel=( -accel tcg,thread=multi )
if [[ -w /dev/kvm && -r /dev/kvm ]]; then accel=( -accel kvm -cpu host ); fi
qemu-system-x86_64 -machine q35 "${accel[@]}" -m 3072 -smp 2 \
  -display none -monitor none -serial "file:$work/serial.log" \
  -drive if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd \
  -drive if=pflash,format=raw,file=vars.fd \
  -drive if=virtio,format=qcow2,file=guest.qcow2 \
  -drive if=virtio,format=raw,readonly=on,file=seed.img \
  -netdev user,id=net0,hostfwd=tcp:127.0.0.1:22222-:22 \
  -device virtio-net-pci,netdev=net0 &
vm_pid=$!

opts=( -o BatchMode=yes -o IdentitiesOnly=yes -o ConnectTimeout=5
       -o StrictHostKeyChecking=yes -o UserKnownHostsFile="$work/known_hosts"
       -i "$work/client" )
ssh_guest() { ssh "${opts[@]}" -p 22222 ubuntu@127.0.0.1 "$@"; }
ready=false
for (( attempt=0; attempt<72; attempt++ )); do
  kill -0 "$vm_pid" 2>/dev/null || { echo 'QEMU exited during boot' >&2; exit 1; }
  if ssh_guest true 2>/dev/null; then ready=true; break; fi
  sleep 5
done
[[ $ready == true ]] || { echo 'Guest SSH did not become ready' >&2; exit 1; }
ssh_guest 'timeout 360 cloud-init status --wait'
ssh_guest 'mkdir -p ~/ozd/tests'
scp "${opts[@]}" -P 22222 "$root/install.sh" "$root/server.py" ubuntu@127.0.0.1:ozd/
scp "${opts[@]}" -P 22222 "$root/tests/smoke-ubuntu.sh" ubuntu@127.0.0.1:ozd/tests/
ssh_guest "cd ~/ozd && sudo OZD_DISPOSABLE_VM=yes OZD_APP='$app' OZD_PHP='$php' OZD_PHP_SURY='$php_sury' OZD_NO_WWW='$no_www' bash tests/smoke-ubuntu.sh '$web' '$db' '$digest'"
