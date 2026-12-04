#!/usr/bin/env bash
# Tunnel R.A.T. - Voice (encrypted push-to-talk) deploy.
# Run ON the Cardputer:   sudo bash deploy-voice-cardputerzero.sh
# Assumes the 3 runtime files were scp'd into the login user's home dir.
set -e
U="${SUDO_USER:-pi}"
INSTALL_DIR=/opt/tunnel-rat
DEV=cardputerzero
SRC="/home/$U"

echo "[*] user=$U  install=$INSTALL_DIR"

apt-get install -y --no-install-recommends ffmpeg alsa-utils pipewire-alsa >/dev/null 2>&1 \
  && echo "[ok] ffmpeg + alsa-utils + pipewire-alsa" \
  || echo "[warn] apt deps failed (offline?) - record/playback may be silent"

# voice reuses the comms vault; make sure its crypto deps are present
"$INSTALL_DIR/venv/bin/pip" install --quiet cryptography pynacl >/dev/null 2>&1 || true

install -m0755 "$SRC/tr-voice-${DEV}.py"      "$INSTALL_DIR/tr-voice-${DEV}.py"
install -m0755 "$SRC/tunnelrat-tui-${DEV}.py" "$INSTALL_DIR/tunnelrat-tui-${DEV}.py"
install -m0644 "$SRC/dashboard-${DEV}.py"     "$INSTALL_DIR/web/dashboard-${DEV}.py"
chown "$U:$U" "$INSTALL_DIR/tr-voice-${DEV}.py" \
              "$INSTALL_DIR/tunnelrat-tui-${DEV}.py" \
              "$INSTALL_DIR/web/dashboard-${DEV}.py"
echo "[ok] voice engine + TUI + dashboard in place"

install -d -o "$U" -g "$U" "$INSTALL_DIR/comms"
touch "$INSTALL_DIR/comms/voice-inbox.jsonl"
chown "$U:$U" "$INSTALL_DIR/comms/voice-inbox.jsonl"

systemctl restart tunnel-rat-dashboard 2>/dev/null || true
echo
echo "[done] Voice deployed."
echo "   Mic check:  on the LCD -> Voice -> mic test (rec+play)"
echo "   Send:       Voice -> record + send  (unlock the vault in Comms first)"
echo "   Receive:    clips land in voice-inbox; Voice -> play a clip"
