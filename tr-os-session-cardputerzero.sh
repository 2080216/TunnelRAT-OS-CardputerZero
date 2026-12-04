#!/usr/bin/env bash
# =============================================================================
#  Tunnel R.A.T. OS — CardputerZero LCD session (runs on tty1 after autologin)
#
#  Boot flow:  firmware -> rat splash -> THIS -> status screen -> menu/radar
#  The loop never exits on its own: quitting the menu drops you back to the
#  status screen, quitting the shell drops you back here too.  Pull the plug
#  on the loop from SSH with:   touch /opt/tunnel-rat/config/no-session
#
#  Boot target (what shows first) lives in /opt/tunnel-rat/config/boot-target:
#      status  (default) | menu | radar
# =============================================================================
INSTALL_DIR="${TR_INSTALL_DIR:-/opt/tunnel-rat}"
DEVICE="${TR_DEVICE:-cardputerzero}"
PY="$INSTALL_DIR/venv/bin/python"
STATUS="$INSTALL_DIR/tr-status-${DEVICE}.py"
TUI="$INSTALL_DIR/tunnelrat-tui-${DEVICE}.py"
RADAR="$INSTALL_DIR/tr-radar.sh"
CFG="$INSTALL_DIR/config"
export TR_INSTALL_DIR="$INSTALL_DIR" TR_DEVICE="$DEVICE"
export TR_PORT="${TR_PORT:-8080}" TR_AP_ADDR="${TR_AP_ADDR:-192.168.50.1}"

[[ -f "$CFG/no-session" ]] && { echo "tunnel-rat session disabled (config/no-session)"; exec bash --login; }

# --- console cosmetics: no blanking, no cursor, smaller font so 320x170 fits
setterm -blank 0 -powersave off -cursor off 2>/dev/null || true
for f in /usr/share/consolefonts/Lat15-Terminus12x6.psf.gz \
         /usr/share/consolefonts/Uni2-Terminus12x6.psf.gz \
         /usr/share/consolefonts/Lat2-Terminus12x6.psf.gz; do
  [[ -f "$f" ]] && setfont "$f" 2>/dev/null && break
done
clear

target="$(cat "$CFG/boot-target" 2>/dev/null || echo status)"
first=1

run_status() {
  clear
  "$PY" "$STATUS"; rc=$?
  case "$rc" in
    10) run_tui ;;
    11) run_radar ;;
    12) run_shell ;;
  esac
}
run_tui()   { clear; "$PY" "$TUI" 2>/tmp/tui.log; clear; }
run_radar() {
  clear
  if [[ -x "$RADAR" ]]; then sudo -n "$RADAR"; else echo "radar not installed"; sleep 2; fi
  clear
}
run_shell() {
  clear
  setterm -cursor on 2>/dev/null || true
  echo "Tunnel R.A.T. shell — 'exit' returns to the status screen."
  bash --login
  setterm -cursor off 2>/dev/null || true
}

while true; do
  if [[ $first = 1 ]]; then
    first=0
    case "$target" in
      menu)  run_tui ;;
      radar) run_radar ;;
      *)     run_status ;;
    esac
  else
    run_status
  fi
  [[ -f "$CFG/no-session" ]] && exec bash --login
  sleep 0.3
done
