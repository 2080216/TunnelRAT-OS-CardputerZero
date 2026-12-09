#!/usr/bin/env bash
# GhostScan installer for Gh0st OS (M5Stack CardputerZero, APPLaunch).
#
#   sudo bash install.sh [--user pager] [--no-oui]
#
# What it does, and nothing else:
#   - copies the app to /opt/ghostscan (plain Python 3, no pip, no venv)
#   - adds a `ghostscan` command in /usr/local/bin
#   - adds the GhostScan tile: /usr/share/APPLaunch/applications/ghostscan.desktop
#     and its icon in /usr/share/APPLaunch/share/images/
#   - adds the user to the `bluetooth` and `netdev` groups if those exist
#   - optionally downloads the IEEE manufacturer list for the user
#
# It runs no apt, installs no packages, writes no sudoers rule, and never
# touches Kismet (/etc/kismet, ~/.kismet) or gpsd, or stops any service.
set -euo pipefail

APP_USER="pager"
GET_OUI=1
while [ $# -gt 0 ]; do
  case "$1" in
    --user) APP_USER="$2"; shift 2 ;;
    --no-oui) GET_OUI=0; shift ;;
    -h|--help) sed -n '2,16p' "$0"; exit 0 ;;
    *) echo "unknown option: $1"; exit 2 ;;
  esac
done

if [ "$(id -u)" -ne 0 ]; then
  echo "Run with sudo: sudo bash install.sh --user $APP_USER"; exit 1
fi
if ! id "$APP_USER" >/dev/null 2>&1; then
  echo "User '$APP_USER' does not exist. Use --user NAME."; exit 1
fi

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEST=/opt/ghostscan
APPL=/usr/share/APPLaunch

echo "[1/5] Installing app to $DEST"
rm -rf "$DEST.new"
mkdir -p "$DEST.new"
cp -r "$SRC/ghostscan" "$DEST.new/"
install -m0755 "$SRC/bin/ghostscan-launch.sh" "$DEST.new/ghostscan-launch.sh"
find "$DEST.new" -name '__pycache__' -prune -exec rm -rf {} +
rm -rf "$DEST"
mv "$DEST.new" "$DEST"

echo "[2/5] Adding the ghostscan command"
cat > /usr/local/bin/ghostscan <<'EOF'
#!/bin/sh
PYTHONPATH=/opt/ghostscan exec python3 -m ghostscan "$@"
EOF
chmod 0755 /usr/local/bin/ghostscan

echo "[3/5] Adding the launcher tile"
if [ -d "$APPL" ]; then
  mkdir -p "$APPL/applications" "$APPL/share/images"
  install -m0644 "$SRC/assets/ghostscan.png" "$APPL/share/images/ghostscan.png"
  cat > "$APPL/applications/ghostscan.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=GhostScan
Comment=LAN, Wi-Fi and Bluetooth device scanner with report export
Exec=bash /opt/ghostscan/ghostscan-launch.sh
Terminal=true
Icon=share/images/ghostscan.png
Categories=Utility;Network;
EOF
  chmod 0644 "$APPL/applications/ghostscan.desktop"
else
  echo "    $APPL not found (not Gh0st OS?). Skipped the tile; run 'ghostscan' from a shell."
fi

echo "[4/5] Group access for Bluetooth and Wi-Fi scans"
for g in bluetooth netdev; do
  if getent group "$g" >/dev/null; then
    if id -nG "$APP_USER" | tr ' ' '\n' | grep -qx "$g"; then
      echo "    $APP_USER already in $g"
    else
      usermod -aG "$g" "$APP_USER" && echo "    added $APP_USER to $g (takes effect at next login/reboot)"
    fi
  fi
done

echo "[5/5] Manufacturer (OUI) list"
HOME_DIR="$(getent passwd "$APP_USER" | cut -d: -f6)"
install -d -o "$APP_USER" -g "$(id -gn "$APP_USER")" "$HOME_DIR/ghostscan" "$HOME_DIR/ghostscan/reports"
if [ "$GET_OUI" = 1 ]; then
  if sudo -u "$APP_USER" -H PYTHONPATH="$DEST" python3 -m ghostscan --update-oui; then
    :
  else
    echo "    Download failed (offline?). Later run: ghostscan --update-oui"
  fi
fi

echo
echo "Done. Open GhostScan from the Gh0st OS home screen."
echo "Reports are saved to $HOME_DIR/ghostscan/reports"
