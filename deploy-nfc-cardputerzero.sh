#!/usr/bin/env bash
# Tunnel R.A.T. - NFC (tag read/write + tap-to-exchange-contact) deploy.
# Run ON the Cardputer:   sudo bash deploy-nfc-cardputerzero.sh
# Assumes the 3 runtime files were scp'd into the login user's home dir.
set -e
U="${SUDO_USER:-pi}"
INSTALL_DIR=/opt/tunnel-rat
DEV=cardputerzero
SRC="/home/$U"

echo "[*] user=$U  install=$INSTALL_DIR"

apt-get install -y --no-install-recommends libusb-1.0-0 >/dev/null 2>&1 || true
"$INSTALL_DIR/venv/bin/pip" install --quiet nfcpy ndeflib pyusb >/dev/null 2>&1 \
  && echo "[ok] nfcpy + ndeflib + pyusb" \
  || echo "[warn] pip deps failed (offline?) - NFC menu will warn until fixed"

install -m0755 "$SRC/tr-nfc-${DEV}.py"        "$INSTALL_DIR/tr-nfc-${DEV}.py"
install -m0755 "$SRC/tunnelrat-tui-${DEV}.py" "$INSTALL_DIR/tunnelrat-tui-${DEV}.py"
install -m0644 "$SRC/dashboard-${DEV}.py"     "$INSTALL_DIR/web/dashboard-${DEV}.py"
chown "$U:$U" "$INSTALL_DIR/tr-nfc-${DEV}.py" \
              "$INSTALL_DIR/tunnelrat-tui-${DEV}.py" \
              "$INSTALL_DIR/web/dashboard-${DEV}.py"
echo "[ok] nfc engine + TUI + dashboard in place"

# free an ACR122U from the kernel so nfcpy can claim it
cat >/etc/modprobe.d/tunnel-rat-nfc.conf <<'NFCBL'
blacklist pn533
blacklist pn533_usb
blacklist nfc
NFCBL
cat >/etc/udev/rules.d/99-tunnel-rat-nfc.rules <<'NFCUDEV'
SUBSYSTEM=="usb", ATTRS{idVendor}=="072f", ATTRS{idProduct}=="2200", GROUP="plugdev", MODE="0660"
SUBSYSTEM=="usb", ATTRS{idVendor}=="04e6", GROUP="plugdev", MODE="0660"
SUBSYSTEM=="tty", ATTRS{idVendor}=="10c4", GROUP="plugdev", MODE="0660"
SUBSYSTEM=="tty", ATTRS{idVendor}=="1a86", GROUP="plugdev", MODE="0660"
NFCUDEV
udevadm control --reload-rules 2>/dev/null || true
usermod -aG plugdev "$U" 2>/dev/null || true

systemctl restart tunnel-rat-dashboard 2>/dev/null || true
echo
echo "[done] NFC deployed."
echo "   Plug in a PN532 or ACR122U.  LCD -> NFC -> reader status to confirm."
echo "   UART PN532?  run:  $INSTALL_DIR/venv/bin/python $INSTALL_DIR/tr-nfc-${DEV}.py path tty:USB0:pn532"
echo "   NOTE: if you have an ACR122U, reboot once so the kernel releases it."
