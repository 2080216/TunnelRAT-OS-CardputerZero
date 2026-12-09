#!/usr/bin/env bash
# =============================================================================
#  Tunnel R.A.T. — Gh0st OS clickable launcher installer
#  Device: M5Stack CardputerZero running Gh0st OS (same APPLaunch app store as
#  the stock Cardputer Zero firmware).
# -----------------------------------------------------------------------------
#  Turns Tunnel R.A.T. into ONE clickable app that starts it and, when closed,
#  stops ALL Tunnel R.A.T. activity and returns to Gh0st OS. Adds an optional
#  second "Stop Tunnel R.A.T." panic-button icon.
#
#  Run ON THE DEVICE, from inside this folder, AFTER the main Tunnel R.A.T.
#  installer has run:
#       sudo bash install-gh0st-launcher.sh
# =============================================================================
set -Eeuo pipefail

GRN='\033[1;32m'; CYN='\033[1;36m'; YLW='\033[1;33m'; RED='\033[1;31m'; RST='\033[0m'
log()  { echo -e "${GRN}[+]${RST} $*"; }
info() { echo -e "${CYN}[*]${RST} $*"; }
warn() { echo -e "${YLW}[!]${RST} $*"; }
err()  { echo -e "${RED}[x]${RST} $*" >&2; }

[ "$(id -u)" -eq 0 ] || { err "Run as root:  sudo bash $0"; exit 1; }

INSTALL_DIR="/opt/tunnel-rat"
APPL="/usr/share/APPLaunch"
SRC="$(cd "$(dirname "$0")" && pwd)"
REAL_USER="${SUDO_USER:-pager}"
[ "${1:-}" = "--user" ] && REAL_USER="${2:-$REAL_USER}"

info "Device user : ${REAL_USER}"
info "Install dir : ${INSTALL_DIR}"
info "App store   : ${APPL}/applications  (Gh0st OS / APPLaunch)"

if [ ! -d "$INSTALL_DIR" ]; then
  warn "${INSTALL_DIR} does not exist yet."
  warn "Run the main installer first:  sudo bash tunnel-rat-install-cardputerzero.sh"
  mkdir -p "$INSTALL_DIR"
fi
mkdir -p "$INSTALL_DIR/logs"

# --- 1) scripts --------------------------------------------------------------
install -m0755 -o root -g root "$SRC/tr-ghost-launch.sh" "$INSTALL_DIR/tr-ghost-launch.sh"
install -m0755 -o root -g root "$SRC/tr-stack-start.sh"  "$INSTALL_DIR/tr-stack-start.sh"
install -m0755 -o root -g root "$SRC/tr-stop-all.sh"     "$INSTALL_DIR/tr-stop-all.sh"
install -m0755 -o root -g root "$SRC/tr-stop-click.sh"   "$INSTALL_DIR/tr-stop-click.sh"
log "Installed launcher + stop scripts into ${INSTALL_DIR}."

# --- 2) scoped passwordless sudo for just the two root wrappers --------------
cat >/etc/sudoers.d/tunnel-rat-ghost <<SUDO
${REAL_USER} ALL=(root) NOPASSWD: ${INSTALL_DIR}/tr-stack-start.sh, ${INSTALL_DIR}/tr-stop-all.sh
SUDO
chmod 440 /etc/sudoers.d/tunnel-rat-ghost
if ! visudo -cf /etc/sudoers.d/tunnel-rat-ghost >/dev/null 2>&1; then
  err "sudoers rule rejected — removing it."
  rm -f /etc/sudoers.d/tunnel-rat-ghost
  exit 1
fi
log "Installed scoped NOPASSWD sudoers rule for ${REAL_USER}."

# --- 3) icons ----------------------------------------------------------------
mkdir -p "$APPL/share/images"
if [ -f "$SRC/tr-icon-rat.png" ]; then
  install -m0644 "$SRC/tr-icon-rat.png"  "$APPL/share/images/tunnel-rat.png"
  log "Installed app icon."
else
  warn "tr-icon-rat.png missing — Gh0st OS will show the first letter instead."
fi
if [ -f "$SRC/tr-icon-stop.png" ]; then
  install -m0644 "$SRC/tr-icon-stop.png" "$APPL/share/images/tunnel-rat-stop.png"
  log "Installed stop icon."
fi

# --- 4) .desktop entries in the Gh0st OS / APPLaunch app store ---------------
cat >"$APPL/applications/tunnel-rat.desktop" <<'DESK'
[Desktop Entry]
Type=Application
Name=Tunnel R.A.T.
Comment=Start Tunnel R.A.T.; close to stop everything and return to Gh0st OS
Exec=bash /opt/tunnel-rat/tr-ghost-launch.sh
Terminal=true
Icon=share/images/tunnel-rat.png
Categories=Utility;Security;
DESK

cat >"$APPL/applications/tunnel-rat-stop.desktop" <<'DESK'
[Desktop Entry]
Type=Application
Name=Stop Tunnel R.A.T.
Comment=Stop ALL Tunnel R.A.T. activity and return to Gh0st OS
Exec=bash /opt/tunnel-rat/tr-stop-click.sh
Terminal=true
Icon=share/images/tunnel-rat-stop.png
Categories=Utility;Security;
DESK
log "Registered 'Tunnel R.A.T.' + 'Stop Tunnel R.A.T.' in the app store."

# --- 5) refresh the dashboard so its web 'STOP ALL' button is present --------
DASH_SRC="$(cd "$SRC/.." 2>/dev/null && pwd)/dashboard-cardputerzero.py"
DASH_DST="${INSTALL_DIR}/web/dashboard-cardputerzero.py"
if [ -f "$DASH_SRC" ]; then
  mkdir -p "${INSTALL_DIR}/web"
  install -m0644 "$DASH_SRC" "$DASH_DST"
  log "Refreshed dashboard (adds the web STOP ALL button)."
  if systemctl is-active --quiet tunnel-rat-dashboard 2>/dev/null; then
    systemctl restart tunnel-rat-dashboard 2>/dev/null || true
    log "Restarted tunnel-rat-dashboard."
  fi
else
  warn "dashboard-cardputerzero.py not found in the parent folder — skipping"
  warn "dashboard refresh. The web STOP ALL button needs that updated file."
fi

echo
echo -e "${GRN}============================================================${RST}"
echo -e "${GRN} Gh0st OS launcher installed${RST}"
echo -e "${GRN}============================================================${RST}"
cat <<DONE

  On the Gh0st OS home screen you now have:
    * Tunnel R.A.T.        tap to start (TUI opens; dashboard comes up on :8080)
    * Stop Tunnel R.A.T.   panic button — stops everything, back to Gh0st OS

  Closing the Tunnel R.A.T. app (TUI "Quit", or hold Esc ~3s) automatically
  stops every service, tool, radio and network change it started.

  The dashboard (http://<ip>:8080) also now has a red "STOP ALL" button in the
  top bar that fires the exact same teardown remotely.

  Default behaviour on open: dashboard ON, WiFi AP OFF.
  To auto-start the AP too, edit ${INSTALL_DIR}/tr-ghost-launch.sh and set
  START_AP="yes" (note: that takes wlan0 and drops any WiFi client link).

  If the home screen doesn't refresh, reboot or re-enter the launcher.
  Authorized testing only.
DONE
