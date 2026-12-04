#!/usr/bin/env bash
# Tunnel R.A.T. - Cap RF (NFC / Sub-GHz / LoRa / GPS) wiring deploy.
# Wraps M5's already-installed cap apps as TR menu entries.
# Run ON the Cardputer:   sudo bash deploy-cap-cardputerzero.sh
set -e
U="${SUDO_USER:-pi}"
INSTALL_DIR=/opt/tunnel-rat
DEV=cardputerzero
SRC="/home/$U"

echo "[*] user=$U  install=$INSTALL_DIR"

install -m0755 "$SRC/tunnelrat-tui-${DEV}.py" "$INSTALL_DIR/tunnelrat-tui-${DEV}.py"
install -m0644 "$SRC/dashboard-${DEV}.py"     "$INSTALL_DIR/web/dashboard-${DEV}.py"
chown "$U:$U" "$INSTALL_DIR/tunnelrat-tui-${DEV}.py" "$INSTALL_DIR/web/dashboard-${DEV}.py"
echo "[ok] TUI + dashboard updated with Cap RF sections"

# the cap apps run as root via the %gpio NOPASSWD sudoers - make sure we're in it
usermod -aG gpio "$U" 2>/dev/null || true
echo "[ok] $U added to gpio group (takes effect on next login / getty restart)"

echo "== cap apps present =="
for b in /usr/share/APPLaunch/bin/M5CardputerZero-Cap-CC1101-NFC \
         /usr/share/APPLaunch/bin/M5CardputerZero-Cap-CC1101-SubG-Chat \
         /usr/share/Cap-LoRa-1262/bin/Cap-LoRa-1262 \
         /usr/share/APPLaunch/bin/M5CardputerZero-Cap-LoRa-1262-GPS; do
  [ -x "$b" ] && echo "  OK  $(basename "$b")" || echo "  --  $(basename "$b") (missing)"
done

systemctl restart tunnel-rat-dashboard 2>/dev/null || true
systemctl restart getty@tty1 2>/dev/null || true
echo
echo "[done] Cap RF wired. LCD now has NFC / Sub-GHz / LoRa / GPS sections."
echo "   Attach the cap, then: NFC -> 'NFC reader (cap)' launches M5's app full-screen."
echo "   (If a launch fails, check /tmp/tr-cap.log.)"
