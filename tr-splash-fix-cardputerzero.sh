#!/usr/bin/env bash
# Tunnel R.A.T. - diagnose + force the CyberChuck boot splash over M5Stack's.
# Run ON the Cardputer:   sudo bash tr-splash-fix-cardputerzero.sh
# Safe + reversible: it MASKS competing services (undo with `systemctl unmask`)
# and backs up any boot config it edits. Prints a full diagnosis first.
set -u
U="${SUDO_USER:-pi}"
INSTALL_DIR=/opt/tunnel-rat
DEV=cardputerzero
sec(){ printf '\n========== %s ==========\n' "$*"; }

sec "1. systemd units mentioning splash / logo / m5 / plymouth"
systemctl list-unit-files 2>/dev/null | grep -iE 'splash|logo|m5|plymouth|bootup' \
  || echo "(none found)"

sec "2. currently-active such units"
systemctl list-units --all 2>/dev/null | grep -iE 'splash|logo|m5|plymouth|bootup' \
  || echo "(none active)"

sec "3. enabled .wants symlinks matching those"
ls -l /etc/systemd/system/*.wants/ 2>/dev/null | grep -iE 'splash|logo|m5|plymouth' \
  || echo "(none)"

sec "4. timers that might redraw a logo"
systemctl list-timers --all 2>/dev/null | grep -iE 'splash|logo|m5' || echo "(none)"

sec "5. files that reference m5stack / bootlogo (startup paths)"
grep -rIl -iE 'm5stack|m5-logo|bootlogo|boot-logo|lcd.?logo' \
     /etc/systemd /etc/rc.local /etc/xdg /etc/profile.d /opt /usr/local /var/spool/cron 2>/dev/null \
  | grep -v tunnel-rat || echo "(none)"

sec "6. candidate M5 logo images on disk"
find /opt /usr/share /usr/local /boot /home /etc -iname '*.png' 2>/dev/null \
  | grep -iE 'm5|logo|splash|boot' | grep -v tunnel-rat || echo "(none)"

sec "7. plymouth default theme (if any)"
if command -v plymouth-set-default-theme >/dev/null 2>&1; then
  plymouth-set-default-theme 2>/dev/null || echo "(unset)"
else
  echo "(plymouth not installed)"
fi

# ---------------------------------------------------------------------------
#  FIX
# ---------------------------------------------------------------------------
sec "8. masking competing splash/logo/m5 services (not ours, not plymouth-core)"
MASKED=0
for unit in $(systemctl list-unit-files --no-legend 2>/dev/null | awk '{print $1}' \
            | grep -iE '(m5|bootlogo|boot-logo|splashscreen|lcd-?logo|lcdsplash)' \
            | grep -viE 'tunnel-rat'); do
  echo "  -> disable+mask $unit"
  systemctl disable --now "$unit" 2>/dev/null || true
  systemctl mask "$unit" 2>/dev/null || true
  MASKED=$((MASKED+1))
done
[ "$MASKED" = 0 ] && echo "  (no m5/bootlogo-named service units to mask - see sections 1/5/6)"

sec "9. plymouth: drop an M5 theme if it's the default"
if command -v plymouth-set-default-theme >/dev/null 2>&1; then
  cur="$(plymouth-set-default-theme 2>/dev/null || true)"
  case "$cur" in
    *m5*|*M5*) echo "  theme '$cur' -> text"; plymouth-set-default-theme -R text 2>/dev/null || true;;
    *) echo "  theme '${cur:-none}' - leaving as-is";;
  esac
fi

sec "10. turn the vendor firmware splash off"
for cfg in /boot/firmware/config.txt /boot/config.txt; do
  [ -f "$cfg" ] || continue
  if grep -q '^disable_splash=1' "$cfg"; then
    echo "  $cfg already has disable_splash=1"
  else
    cp "$cfg" "$cfg.trbak.$(date +%s)" && echo 'disable_splash=1' >> "$cfg" \
      && echo "  added disable_splash=1 to $cfg (backup made)"
  fi
done

sec "11. reassert CyberChuck as the active splash"
ART=""
for c in "$INSTALL_DIR/web/themes/tr-splash-red-${DEV}.png" \
         "$INSTALL_DIR/tr-splash-cyberchuck-${DEV}.png" \
         "/home/$U/tr-splash-cyberchuck-${DEV}.png" \
         "/home/$U/tr-splash-red-${DEV}.png" \
         "/home/$U/active-splash.png"; do
  [ -f "$c" ] && ART="$c" && break
done
if [ -n "$ART" ]; then
  install -D -m0644 "$ART" "$INSTALL_DIR/web/active-splash.png"
  chown "$U:$U" "$INSTALL_DIR/web/active-splash.png" 2>/dev/null || true
  echo "  active-splash.png  <-  $ART"
else
  echo "  [warn] CyberChuck art not found; leaving active-splash.png untouched"
fi

sec "12. make our splash paint LAST and hold longer"
# redraw after the console/getty grabs tty1, and hold ~12s so nothing flashes M5 back
if [ -f /etc/systemd/system/tunnel-rat-splash.service ]; then
  sed -i -E "s#(tr-splash-${DEV}\.py[^ ]* [^ ]*active-splash\.png) [0-9]+#\1 12#" \
      /etc/systemd/system/tunnel-rat-splash.service 2>/dev/null || true
  # add an After=getty ordering so we win the panel after the console opens it
  grep -q 'After=getty@tty1.service' /etc/systemd/system/tunnel-rat-splash.service \
    || sed -i 's/^Before=getty@tty1.service/After=getty@tty1.service/' \
         /etc/systemd/system/tunnel-rat-splash.service
  systemctl daemon-reload
  systemctl enable tunnel-rat-splash.service 2>/dev/null || true
  echo "  tunnel-rat-splash.service: hold=12s, draws after console opens tty1"
else
  echo "  [warn] tunnel-rat-splash.service missing - re-run the main installer"
fi

sec "13. final state of our splash service"
systemctl status tunnel-rat-splash.service --no-pager 2>/dev/null | head -14 \
  || echo "(service not present)"

echo
echo "[done] Reboot to verify:   sudo reboot"
echo "If M5 STILL comes back, copy sections 1-7 above to me - the culprit is in there."
