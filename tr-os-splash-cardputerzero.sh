#!/usr/bin/env bash
# Tunnel R.A.T. OS - splash: install the rat as the ONLY boot logo.
# Points fb_load at our BMP and strips M5's kernel/plymouth logos.
# Run ON the Cardputer:  sudo bash tr-os-splash-cardputerzero.sh
set -e
U="${SUDO_USER:-pi}"
INSTALL_DIR=/opt/tunnel-rat
DEV=cardputerzero

# 1. install the (correctly-oriented) BMP + point fb_load at it
[ -f "/home/$U/tr-splash-${DEV}.bmp" ] && install -D -m0644 "/home/$U/tr-splash-${DEV}.bmp" "$INSTALL_DIR/web/tr-splash-${DEV}.bmp"
install -d /etc/systemd/system/fb_load.service.d
printf '[Service]\nExecStart=\nExecStart=/usr/sbin/fb_load --keep-open %s/web/tr-splash-%s.bmp\n' \
  "$INSTALL_DIR" "$DEV" > /etc/systemd/system/fb_load.service.d/tunnel-rat.conf
systemctl daemon-reload
echo "[ok] fb_load boot logo -> rat"

# 2. strip M5's kernel boot logo + plymouth splash (append-only, backed up)
CFG=/boot/firmware/cmdline.txt; [ -f "$CFG" ] || CFG=/boot/cmdline.txt
if [ -f "$CFG" ]; then
  cp "$CFG" "$CFG.trbak.$(date +%s)"
  for p in logo.nologo plymouth.enable=0 vt.global_cursor_default=0; do
    grep -qw "$p" "$CFG" || sed -i "1 s|\$| $p|" "$CFG"
  done
  echo "[ok] cmdline: $(cat "$CFG")"
else
  echo "[warn] no cmdline.txt found"
fi

# 3. strip M5's FIRMWARE splash (the first "M5 STACK" screen, shown before Linux)
CFGT=/boot/firmware/config.txt; [ -f "$CFGT" ] || CFGT=/boot/config.txt
if [ -f "$CFGT" ] && grep -q '^splash_screen=' "$CFGT"; then
  cp "$CFGT" "$CFGT.trbak.$(date +%s)"
  sed -i 's/^splash_screen=/#splash_screen=/' "$CFGT"
  echo "[ok] disabled M5 firmware splash (splash_screen=)"
fi
# replace the stray boot splash.bmp with our rat too (insurance)
[ -f "$INSTALL_DIR/web/tr-splash-${DEV}.bmp" ] && [ -f /boot/firmware/splash.bmp ] && \
  install -m0755 "$INSTALL_DIR/web/tr-splash-${DEV}.bmp" /boot/firmware/splash.bmp 2>/dev/null || true

# 4. retire the dead framebuffer-write splash service + plymouth
systemctl disable --now tunnel-rat-splash.service 2>/dev/null || true
systemctl disable plymouth-start.service plymouth-quit.service 2>/dev/null || true

echo
echo "[done] Reboot - only the rat should show:  sudo reboot"
echo "   (backup of cmdline is next to it as cmdline.txt.trbak.*)"
