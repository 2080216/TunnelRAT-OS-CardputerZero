#!/usr/bin/env bash
# Tunnel R.A.T. OS - boot ANIMATION via plymouth (Cardputer Zero).
# Plays the rat intro once through boot, holds the final frame.
# Needs tunnelrat-plymouth.tgz next to this script.
#   sudo bash tr-os-bootanim-cardputerzero.sh            # apply
#   sudo bash tr-os-bootanim-cardputerzero.sh --revert   # back to static rat
set -e
SRC="$(cd "$(dirname "$0")" && pwd)"
THEME=/usr/share/plymouth/themes/tunnelrat
CFG=/boot/firmware/cmdline.txt; [ -f "$CFG" ] || CFG=/boot/cmdline.txt

if [ "${1:-}" = "--revert" ]; then
  echo "[*] reverting to static rat splash ..."
  plymouth-set-default-theme -R pix 2>/dev/null || true
  systemctl unmask fb_load.service 2>/dev/null || true
  if [ -f "$CFG" ]; then
    sed -i 's/ splash//g' "$CFG"
    grep -qw plymouth.enable=0 "$CFG" || sed -i '1 s/$/ plymouth.enable=0/' "$CFG"
  fi
  echo "[done] reverted - reboot. (fb_load static rat returns.)"
  exit 0
fi

# 1. plymouth present?
command -v plymouth-set-default-theme >/dev/null 2>&1 || \
  apt-get install -y plymouth plymouth-themes >/dev/null 2>&1 || true
command -v plymouth-set-default-theme >/dev/null 2>&1 || { echo "[err] plymouth not available"; exit 1; }

# 2. install the theme
rm -rf "$THEME"; install -d "$THEME"
tar xzf "$SRC/tunnelrat-plymouth.tgz" -C "$THEME"
echo "[ok] theme installed ($(ls "$THEME"/progress-*.png 2>/dev/null | wc -l) frames)"

# 3. set default + rebuild initramfs
plymouth-set-default-theme tunnelrat
update-initramfs -u >/dev/null 2>&1 || plymouth-set-default-theme -R tunnelrat
echo "[ok] default theme = tunnelrat, initramfs rebuilt"

# 4. cmdline: turn plymouth splash ON
if [ -f "$CFG" ]; then
  cp "$CFG" "$CFG.trbak.$(date +%s)"
  sed -i 's/ plymouth.enable=0//g' "$CFG"
  grep -qw splash "$CFG" || sed -i '1 s/$/ splash/' "$CFG"
  echo "[ok] cmdline splash enabled"
fi

# 5. let plymouth own the splash (fb_load's static rat would draw over it)
systemctl mask fb_load.service 2>/dev/null || true
echo "[ok] fb_load masked (plymouth owns the boot splash)"

echo
echo "[done] Reboot to see the rat intro:  sudo reboot"
echo "   Revert: sudo bash $THEME/../tr-os-bootanim-cardputerzero.sh --revert  (or re-run from ~)"
echo "   NOTE: if the animation plays too slow/fast, tell me and I'll tune the frame step."
