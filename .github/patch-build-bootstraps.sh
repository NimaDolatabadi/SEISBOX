#!/bin/bash
# termux-packages' build-bootstraps.sh calls build-package.sh with names such as bzip2, curl,
# openssl-tool, xz-utils, which are now subpackages (libbz2, libcurl, openssl, liblzma) and
# cannot be built by name. Build the parent instead; its .debs include the subpackage, and
# extract_debs unpacks every built .deb anyway.
set -euo pipefail
f="${1:-scripts/build-bootstraps.sh}"
grep -q 'SEISBOX: subpackage' "$f" || sed -i '/^\tlocal package_name="\$2"$/a\
\t# SEISBOX: subpackage -> parent package\
\tlocal _sub\
\t_sub="$(ls "$TERMUX_PACKAGES_DIRECTORY"/{packages,root-packages,x11-packages}/*/"$package_name".subpackage.sh 2>/dev/null | head -1 || true)"\
\tif [ -n "$_sub" ]; then package_name="$(basename "$(dirname "$_sub")")"; echo "[*] $2 is part of $package_name"; fi' "$f"
grep -n 'SEISBOX: subpackage' "$f"

# The restricted AppArmor profile used during builds only allows writes under output/,
# so the finished zip goes there instead of the repository root.
sed -i 's|mv -f "${BOOTSTRAP_TMPDIR}/bootstrap-${1}.zip" "$TERMUX_PACKAGES_DIRECTORY/"|mkdir -p "$TERMUX_PACKAGES_DIRECTORY/output"; mv -f "${BOOTSTRAP_TMPDIR}/bootstrap-${1}.zip" "$TERMUX_PACKAGES_DIRECTORY/output/"|' "$f"
grep -n 'bootstrap-${1}.zip" "$TERMUX_PACKAGES_DIRECTORY/output/"' "$f"
