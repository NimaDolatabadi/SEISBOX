#!/data/data/com.termux/files/usr/bin/bash
# SEISBOX installer — run inside Termux (not inside Ubuntu).
#
#   pkg install -y git && git clone https://github.com/NimaDolatabadi/SEISBOX ~/SEISBOX
#   bash ~/SEISBOX/install.sh
#
# Safe to re-run: every step skips what is already done.
# Options (environment variables):
#   SEISBOX_PY=lock    (default) install the exact tested package versions
#   SEISBOX_PY=latest  install the newest versions of the main packages instead
#   SEISBOX_PROJECTS=/sdcard/termux/projects   where your scripts/data live
#   SEISBOX_PREBUILT=1  download the ready-made Ubuntu image (built by the rootfs workflow)
#                       instead of building the Python environment on the phone (much faster)
#   SEISBOX_APP=1       set by the SEISBOX app: also installs the Termux:X11 and SEISBOX:API apps
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DISTRO=ubuntu
IMAGE=ubuntu:24.04
PROJECTS="${SEISBOX_PROJECTS:-/sdcard/termux/projects}"
PREBUILT="${SEISBOX_PREBUILT:-0}"
ROOTFS_URL="${SEISBOX_ROOTFS_URL:-https://github.com/NimaDolatabadi/SEISBOX/releases/download/rootfs/seisbox-rootfs-aarch64.tar.xz}"
X11_APK="https://github.com/termux/termux-x11/releases/download/nightly/termux-x11-universal-release.apk"
API_APK="https://github.com/NimaDolatabadi/SEISBOX-app/releases/latest/download/SEISBOX-API.apk"
CACHE="$HOME/.cache/seisbox"

say() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }

# download with resume + sha256 check (the image is ~1 GB; phone networks drop)
fetch_image() {
  local out="$CACHE/rootfs.tar.xz" want got i
  mkdir -p "$CACHE"
  want="$(curl -fsSL --retry 5 "$ROOTFS_URL.sha256" | cut -d' ' -f1)"
  [ -n "$want" ] || { echo "Cannot reach $ROOTFS_URL.sha256"; return 1; }
  for i in 1 2 3 4 5 6; do
    if [ -f "$out" ]; then
      got="$(sha256sum "$out" | cut -d' ' -f1)"
      [ "$got" = "$want" ] && return 0
    fi
    echo "Downloading the SEISBOX image (attempt $i, resumes where it stopped)..."
    if ! curl -fL --retry 5 --retry-delay 5 -C - -o "$out" "$ROOTFS_URL"; then
      # curl fails on a finished or broken partial file: start over if it does not check out
      [ -f "$out" ] && [ "$(sha256sum "$out" | cut -d' ' -f1)" = "$want" ] && return 0
      [ "$i" -ge 2 ] && rm -f "$out"
      sleep 5
    fi
  done
  echo "Download failed (checksum mismatch or no network)."; return 1
}

# SEISBOX app: companion apps, installed through Android's installer (one tap each)
offer_apk() {   # package url label
  pm list packages 2>/dev/null | grep -qx "package:$1" && { echo "  $3: already installed"; return 0; }
  mkdir -p "$CACHE"
  local f="$CACHE/$1.apk"
  curl -fL --retry 5 -o "$f" "$2" || { echo "  $3: download failed, skipped"; return 0; }
  echo "  $3: Android will ask to install it. Tap Install, then come back here."
  echo "  (First time only: allow SEISBOX to install apps when Android asks.)"
  termux-open "$f" || true
  read -r -p "  Press Enter when done (or to skip) " _ || true
  rm -f "$f"
}

[ -n "${PREFIX:-}" ] && [ -d "$PREFIX/bin" ] || { echo "Run this in Termux (or the SEISBOX app)."; exit 1; }
# app id of the app we run in: com.termux, or com.seisbox for the SEISBOX app
APP_PKG="$(basename "$(dirname "$(dirname "$PREFIX")")")"
# put SEISBOX's Termux-side scripts in $PREFIX/bin with this app's interpreter paths
install_bin() {
  sed "1s|^#!/data/data/com.termux/files/usr/|#!$PREFIX/|" "$1" > "$PREFIX/bin/$2"
  chmod 755 "$PREFIX/bin/$2"
}
[ "$(uname -m)" = aarch64 ] || echo "Warning: tested only on aarch64 (64-bit ARM)."

if [ "$APP_PKG" = com.termux ]; then
  say "1/6  Updating Termux packages"
  pkg update -y -o Dpkg::Options::=--force-confnew
  pkg upgrade -y -o Dpkg::Options::=--force-confnew

  say "2/6  Installing Termux packages"
  pkg install -y proot-distro git curl wget chafa gnuplot python x11-repo
  pkg install -y termux-x11-nightly
else
  say "1-2/6  $APP_PKG: Android-side packages are built into the app"
  # Termux's repositories are built for com.termux; installing from them would break this app
  if [ -f "$PREFIX/etc/apt/sources.list" ] && ! grep -q SEISBOX "$PREFIX/etc/apt/sources.list"; then
    printf '# SEISBOX: packages here are built for %s, so the Termux repositories\n# (built for com.termux) are switched off. Use apt inside Ubuntu (geo) instead.\n' \
      "$APP_PKG" > "$PREFIX/etc/apt/sources.list"
    rm -f "$PREFIX"/etc/apt/sources.list.d/*.list
  fi
  for c in proot-distro git curl python3 termux-x11; do
    command -v "$c" >/dev/null || { echo "Missing $c in this app build."; exit 1; }
  done
fi

say "3/6  Shared storage (/sdcard)"
if [ ! -w /sdcard ]; then
  echo "Android will ask for storage permission — tap Allow."
  termux-setup-storage
  for i in $(seq 1 30); do [ -w /sdcard ] && break; sleep 1; done
fi
mkdir -p "$PROJECTS"

say "4/6  Ubuntu 24.04 container ($DISTRO)"
if proot-distro login "$DISTRO" -- true 2>/dev/null; then
  echo "Container '$DISTRO' already installed — reusing it."
elif [ "$PREBUILT" = 1 ]; then
  fetch_image
  echo "Unpacking (a few minutes)..."
  proot-distro install --name "$DISTRO" "$CACHE/rootfs.tar.xz"
  rm -f "$CACHE/rootfs.tar.xz"
else
  proot-distro install --name "$DISTRO" "$IMAGE"
fi

if [ "$PREBUILT" = 1 ] && proot-distro login "$DISTRO" -- test -x /root/geo/bin/python 2>/dev/null; then
  say "5/6  Python 'geo' environment: ready-made image, nothing to build"
else
  say "5/6  Python 3.12 'geo' environment inside Ubuntu (slow: 20-60 min)"
  proot-distro login "$DISTRO" --bind "$REPO:/opt/seisbox" \
    --env SEISBOX_PY="${SEISBOX_PY:-lock}" -- bash /opt/seisbox/ubuntu/setup.sh
fi

say "6/6  Termux shortcuts, welcome screen, example projects"
install_bin "$REPO/termux/bin/seislive" seislive
install_bin "$REPO/termux/bin/Events" Events
mkdir -p "$PREFIX/share/seisbox" && cp "$REPO/termux/share/countries.json" "$PREFIX/share/seisbox/"
install_bin "$REPO/termux/bin/quakemt" quakemt
install_bin "$REPO/termux/bin/mtreport" mtreport
install_bin "$REPO/termux/bin/seisview" seisview
ln -sf Events "$PREFIX/bin/events"
cp "$REPO/termux/seisbox.bashrc" "$HOME/.seisbox.bashrc"
sed -i "s|^export SEISBOX_PROJECTS=.*|export SEISBOX_PROJECTS=\"$PROJECTS\"|" "$HOME/.seisbox.bashrc"
grep -qs 'seisbox.bashrc' "$HOME/.bashrc" || \
  printf '\n# SEISBOX\n[ -f ~/.seisbox.bashrc ] && . ~/.seisbox.bashrc\n' >> "$HOME/.bashrc"
[ -f "$HOME/.termux_welcome" ] || cp "$REPO/termux/welcome.txt" "$HOME/.termux_welcome"
[ -f "$HOME/.gnuplot" ] || cp "$REPO/termux/gnuplot" "$HOME/.gnuplot"
touch "$HOME/.hushlogin"   # hide default Termux MOTD; our welcome replaces it
# copy example projects without overwriting your own edits
cp -rn "$REPO/projects/." "$PROJECTS/"
cp -n "$REPO/examples/"*.py "$PROJECTS/"

if [ "${SEISBOX_APP:-0}" = 1 ]; then
  say "Extra apps: plot windows (Termux:X11) and notifications (SEISBOX:API)"
  [ "$APP_PKG" = com.termux ] && { pkg install -y termux-api || true; }
  offer_apk com.termux.x11 "$X11_APK" "Termux:X11"
  offer_apk "$APP_PKG.api" "$API_APK" "SEISBOX:API"
fi

say "Done!"
cat <<EOF
Close Termux completely and open it again (or run: source ~/.bashrc).
Then try:
  geo                        Ubuntu shell with Python 3.12 + all packages
  python $PROJECTS/tplot_demo.py     (inside geo) plot in the terminal
  seislive IU.ANMO.00.BHZ    live seismogram (needs the Termux:X11 app)
  Events                     latest earthquakes worldwide (filter by source, region, magnitude)
  welcome                    show the command list
EOF
