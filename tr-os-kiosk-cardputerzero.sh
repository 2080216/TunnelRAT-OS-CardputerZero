#!/usr/bin/env bash
# Tunnel R.A.T. OS - Phase 1: boot into the TR TUI (Cardputer Zero)
# Rides M5's own labwc-pi session (correct LCD seat setup) instead of a custom
# one. On the way in it:
#   - cleans up the failed plymouth boot-animation (restores fb_load static rat)
#   - disables M5's APPLaunch HOME (a user service) -> kills the trailing M5 logo
#   - installs mpv + the rat INTRO VIDEO and plays it fullscreen once per boot
#   - points pi's labwc autostart at the TUI fullscreen (respawns on exit)
# Boot sequence becomes:
#   kernel boot (static rat logo) -> TR session -> rat intro video -> TUI menu
# Reversible.
#
#   sudo bash tr-os-kiosk-cardputerzero.sh            # apply
#   sudo bash tr-os-kiosk-cardputerzero.sh --revert   # back to M5 HOME
set -e
U="${SUDO_USER:-pi}"
UID_="$(id -u "$U")"
HOME_="$(getent passwd "$U" | cut -d: -f6)"
INSTALL_DIR=/opt/tunnel-rat
DEV=cardputerzero
RUN="sudo -u $U XDG_RUNTIME_DIR=/run/user/$UID_"
FBLOAD_DROPIN=/etc/systemd/system/fb_load.service.d/tunnel-rat.conf
SRC="$(cd "$(dirname "$0")" && pwd)"
INTRO="$INSTALL_DIR/tr-intro-${DEV}.mp4"
CFG=/boot/firmware/cmdline.txt; [ -f "$CFG" ] || CFG=/boot/cmdline.txt

# always clean up the earlier custom-session attempt (harmless if absent)
rm -f /etc/lightdm/lightdm.conf.d/99-tunnel-rat.conf /usr/share/wayland-sessions/tunnelrat.desktop
rm -rf "$INSTALL_DIR/kiosk" 2>/dev/null || true

if [ "${1:-}" = "--revert" ]; then
  echo "[*] reverting to M5 HOME ..."
  rm -f "$HOME_/.config/labwc/autostart" "$HOME_/.config/labwc/rc.xml"
  $RUN systemctl --user enable --now APPLaunch.service 2>/dev/null || true
  rm -f "$FBLOAD_DROPIN"; systemctl daemon-reload 2>/dev/null || true
  systemctl enable tunnel-rat-splash.service 2>/dev/null || true
  echo "[done] reverted. Reboot: M5 HOME + stock logo return."
  exit 0
fi

# --- 0. undo the failed plymouth boot-animation (idempotent) ----------------
# plymouth can't drive this SPI panel-mipi-dbi display (black screen), so make
# sure it's off and fb_load (static rat) owns the early boot splash again.
plymouth-set-default-theme -R pix 2>/dev/null || true
systemctl unmask fb_load.service 2>/dev/null || true
if [ -f "$CFG" ]; then
  sed -i 's/ splash//g' "$CFG"
  grep -qw plymouth.enable=0 "$CFG" || sed -i '1 s/$/ plymouth.enable=0/' "$CFG"
fi
echo "[ok] plymouth boot-anim disabled (fb_load static rat restored)"

# --- 1. rat boot splash via fb_load (idempotent) ---------------------------
[ -f "$HOME_/tr-splash-${DEV}.bmp" ] && install -D -m0644 "$HOME_/tr-splash-${DEV}.bmp" "$INSTALL_DIR/web/tr-splash-${DEV}.bmp"
if [ -f "$INSTALL_DIR/web/tr-splash-${DEV}.bmp" ]; then
  install -d /etc/systemd/system/fb_load.service.d
  cat > "$FBLOAD_DROPIN" <<EOF
[Service]
ExecStart=
ExecStart=/usr/sbin/fb_load --keep-open $INSTALL_DIR/web/tr-splash-${DEV}.bmp
EOF
  systemctl daemon-reload
  echo "[ok] boot splash -> rat BMP"
fi
systemctl disable --now tunnel-rat-splash.service 2>/dev/null || true

# --- 1b. fb_load release helper -------------------------------------------
# fb_load --keep-open holds the DRM panel so the compositor can't draw over it.
# M5's APPLaunch used to stop fb_load when HOME came up; we disabled APPLaunch,
# so the session must release it itself. Minimal-privilege root helper + sudoers
# so pi's labwc autostart can drop the splash the moment the session starts.
cat > "$INSTALL_DIR/tr-fbrelease" <<'EOF'
#!/bin/sh
systemctl stop fb_load.service 2>/dev/null
pkill -x fb_load 2>/dev/null
exit 0
EOF
chmod 0755 "$INSTALL_DIR/tr-fbrelease"
echo "$U ALL=(root) NOPASSWD: $INSTALL_DIR/tr-fbrelease" > /etc/sudoers.d/tunnel-rat-fbrelease
chmod 0440 /etc/sudoers.d/tunnel-rat-fbrelease
visudo -cf /etc/sudoers.d/tunnel-rat-fbrelease >/dev/null 2>&1 || rm -f /etc/sudoers.d/tunnel-rat-fbrelease
echo "[ok] fb_load release helper + sudoers"

# --- 2. intro video: install mpv + the clip --------------------------------
if ! command -v mpv >/dev/null 2>&1; then
  echo "[*] installing mpv ..."
  apt-get update -qq 2>/dev/null || true
  apt-get install -y mpv >/dev/null 2>&1 || true
fi
if [ -f "$SRC/tr-intro-${DEV}.mp4" ]; then
  install -D -m0644 "$SRC/tr-intro-${DEV}.mp4" "$INTRO"
  echo "[ok] intro video -> $INTRO"
elif [ -f "$HOME_/tr-intro-${DEV}.mp4" ]; then
  install -D -m0644 "$HOME_/tr-intro-${DEV}.mp4" "$INTRO"
  echo "[ok] intro video -> $INTRO (from ~)"
else
  echo "[warn] tr-intro-${DEV}.mp4 not found next to script or in ~ - intro will be skipped"
fi
if command -v mpv >/dev/null 2>&1; then
  echo "[ok] mpv present ($(command -v mpv))"
else
  echo "[warn] mpv not installed - intro will be skipped at boot"
fi
# foot: Wayland-native terminal for the TUI (lxterminal is X11 and won't map
# under this labwc/pixman session; foot displays reliably on the panel)
if ! command -v foot >/dev/null 2>&1; then
  echo "[*] installing foot ..."
  apt-get install -y foot >/dev/null 2>&1 || true
fi
command -v foot >/dev/null 2>&1 && echo "[ok] foot present ($(command -v foot))" || echo "[warn] foot not installed - TUI terminal may not display"

# --- 3. stop M5's HOME grid (user service) ---------------------------------
if $RUN systemctl --user disable --now APPLaunch.service 2>/dev/null; then
  echo "[ok] disabled M5 APPLaunch HOME (no more trailing M5 logo)"
else
  echo "[warn] couldn't reach pi's user systemd from here (that's fine - it"
  echo "       still won't launch once the TR autostart replaces the session)"
fi

# --- 4. labwc autostart -> intro video, then TR TUI fullscreen -------------
install -d -o "$U" -g "$U" "$HOME_/.config/labwc"
cat > "$HOME_/.config/labwc/autostart" <<EOF
#!/bin/sh
/usr/bin/kanshi &
/usr/bin/lxsession-xdg-autostart
# Release the fb_load boot splash so labwc can own the panel
[ -x "$INSTALL_DIR/tr-fbrelease" ] && sudo -n "$INSTALL_DIR/tr-fbrelease" 2>/dev/null
# Tunnel R.A.T. intro: play the rat clip fullscreen once (press q to skip)
INTRO="$INTRO"
if [ -f "\$INTRO" ] && command -v mpv >/dev/null 2>&1; then
  mpv --vo=wlshm --fullscreen --no-audio --no-osc --no-config --really-quiet \\
      --no-terminal --loop-file=no --keep-open=no --cursor-autohide=always \\
      "\$INTRO" >/dev/null 2>&1 || true
fi
# Tunnel R.A.T. kiosk: fullscreen Wayland terminal running the TUI, respawn on exit
while : ; do
  foot --fullscreen sh -c 'T="$INSTALL_DIR/tr-launch.sh"; [ -x "\$T" ] || T="$INSTALL_DIR/venv/bin/python $INSTALL_DIR/tunnelrat-tui-${DEV}.py"; \$T'
  sleep 1
done &
EOF
cat > "$HOME_/.config/labwc/rc.xml" <<'EOF'
<?xml version="1.0"?>
<labwc_config>
  <core><gap>0</gap></core>
  <windowRules>
    <windowRule identifier="foot">
      <action name="ToggleFullscreen"/>
    </windowRule>
    <windowRule identifier="lxterminal">
      <action name="ToggleFullscreen"/>
    </windowRule>
  </windowRules>
</labwc_config>
EOF
chmod +x "$HOME_/.config/labwc/autostart"
chown -R "$U":"$U" "$HOME_/.config/labwc"
echo "[ok] labwc autostart -> rat intro -> TR TUI"

install -m0755 "$0" "$INSTALL_DIR/tr-os-kiosk-${DEV}.sh" 2>/dev/null || true
echo
echo "[done] Reboot to boot into Tunnel R.A.T.:  sudo reboot"
echo "   Sequence: static rat logo -> rat intro video (q skips) -> TUI menu"
echo "   Revert:  sudo bash $INSTALL_DIR/tr-os-kiosk-${DEV}.sh --revert && sudo reboot"
