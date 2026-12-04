#!/usr/bin/env bash
# Tunnel R.A.T. Round-3 (Media/MP3 player) deploy — run ON the Cardputer:
#     sudo bash deploy-media-cardputerzero.sh
# Assumes the 3 runtime files were scp'd into the login user's home dir.
set -e
U="${SUDO_USER:-pi}"
INSTALL_DIR=/opt/tunnel-rat
DEV=cardputerzero
SRC="/home/$U"
RUID="$(id -u "$U")"

echo "[*] user=$U  install=$INSTALL_DIR  uid=$RUID"

apt-get install -y --no-install-recommends mpg123 pipewire-alsa >/dev/null 2>&1 \
  && echo "[ok] mpg123 + pipewire-alsa" \
  || echo "[warn] apt deps failed (offline?) - player may be silent until installed"

install -m0755 "$SRC/tr-media-${DEV}.py"      "$INSTALL_DIR/tr-media-${DEV}.py"
install -m0755 "$SRC/tunnelrat-tui-${DEV}.py" "$INSTALL_DIR/tunnelrat-tui-${DEV}.py"
install -m0644 "$SRC/dashboard-${DEV}.py"     "$INSTALL_DIR/web/dashboard-${DEV}.py"
chown "$U:$U" "$INSTALL_DIR/tr-media-${DEV}.py" \
              "$INSTALL_DIR/tunnelrat-tui-${DEV}.py" \
              "$INSTALL_DIR/web/dashboard-${DEV}.py"
echo "[ok] engine + TUI + dashboard in place"

install -d -o "$U" -g "$U" "$INSTALL_DIR/media"

cat >"$INSTALL_DIR/tr-media.sh" <<MW
#!/bin/sh
# routes playback into ${U}'s PipeWire session (dashboard runs as root)
U="$U"
RUID="\$(id -u "\$U" 2>/dev/null)"; [ -z "\$RUID" ] && RUID=$RUID
PY="$INSTALL_DIR/venv/bin/python"
APP="$INSTALL_DIR/tr-media-${DEV}.py"
if [ "\$(id -u)" = "\$RUID" ]; then
  exec env XDG_RUNTIME_DIR="/run/user/\$RUID" "\$PY" "\$APP" "\$@"
else
  exec sudo -u "\$U" env XDG_RUNTIME_DIR="/run/user/\$RUID" "\$PY" "\$APP" "\$@"
fi
MW
chmod 0755 "$INSTALL_DIR/tr-media.sh"
chown "$U:$U" "$INSTALL_DIR/tr-media.sh"
echo "[ok] user-session wrapper -> $INSTALL_DIR/tr-media.sh"

systemctl restart tunnel-rat-dashboard 2>/dev/null || true
echo
echo "[done] Round 3 deployed."
echo "       Drop MP3s in: $INSTALL_DIR/media"
echo "       LCD: open the Media section.  Dashboard: Media tab."
