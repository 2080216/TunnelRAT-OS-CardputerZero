#!/usr/bin/env bash
# Tunnel R.A.T. - IR (onboard TX GPIO12 / RX GPIO13) deploy.
# Run ON the Cardputer:   sudo bash deploy-ir-cardputerzero.sh
# Assumes the 3 runtime files were scp'd into the login user's home dir.
set -e
U="${SUDO_USER:-pi}"
INSTALL_DIR=/opt/tunnel-rat
DEV=cardputerzero
SRC="/home/$U"

echo "[*] user=$U  install=$INSTALL_DIR"

apt-get install -y --no-install-recommends v4l-utils ir-keytable >/dev/null 2>&1 \
  && echo "[ok] v4l-utils / ir-ctl" \
  || echo "[warn] apt deps failed (offline?) - IR menu will warn until fixed"

install -m0755 "$SRC/tr-ir-${DEV}.py"         "$INSTALL_DIR/tr-ir-${DEV}.py"
install -m0755 "$SRC/tunnelrat-tui-${DEV}.py" "$INSTALL_DIR/tunnelrat-tui-${DEV}.py"
install -m0644 "$SRC/dashboard-${DEV}.py"     "$INSTALL_DIR/web/dashboard-${DEV}.py"
chown "$U:$U" "$INSTALL_DIR/tr-ir-${DEV}.py" \
              "$INSTALL_DIR/tunnelrat-tui-${DEV}.py" \
              "$INSTALL_DIR/web/dashboard-${DEV}.py"
echo "[ok] ir engine + TUI + dashboard in place"

install -d -o "$U" -g "$U" "$INSTALL_DIR/ir"

IRCFG=/boot/firmware/config.txt; [ -f "$IRCFG" ] || IRCFG=/boot/config.txt
if [ -f "$IRCFG" ]; then
  cp "$IRCFG" "$IRCFG.trbak.$(date +%s)" 2>/dev/null || true
  grep -q '^dtoverlay=gpio-ir,gpio_pin=13' "$IRCFG" || echo 'dtoverlay=gpio-ir,gpio_pin=13' >> "$IRCFG"
  grep -q '^dtoverlay=gpio-ir-tx,gpio_pin=12' "$IRCFG" || echo 'dtoverlay=gpio-ir-tx,gpio_pin=12' >> "$IRCFG"
  echo "[ok] gpio-ir overlays added to $IRCFG (RX=13, TX=12)"
else
  echo "[warn] no config.txt - add the gpio-ir overlays manually"
fi

systemctl restart tunnel-rat-dashboard 2>/dev/null || true
echo
echo "[done] IR deployed.  REBOOT to create /dev/lirc* :  sudo reboot"
echo "   After reboot:  LCD -> IR -> ir devices (info) should list TX + RX."
echo "   Learn a remote:  IR -> learn a button -> point remote, press it."
