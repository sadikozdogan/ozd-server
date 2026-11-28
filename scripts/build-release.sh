#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-or-later
set -euo pipefail
cd "$(dirname "$0")/.."
commit=${1:-HEAD}
version=$(git show "$commit:VERSION")
if [[ ! "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+(-rc\.[0-9]+)?$ ]]; then
  echo 'VERSION is invalid' >&2
  exit 1
fi
mkdir -p dist
file="ozd-server-$version.zip"
git archive --format=zip --prefix=ozd-server/ -o "dist/$file" "$commit"
(cd dist && sha256sum "$file" > "$file.sha256")
printf '%s\n' "dist/$file" "dist/$file.sha256"
