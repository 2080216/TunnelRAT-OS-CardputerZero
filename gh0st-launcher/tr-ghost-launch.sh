#!/usr/bin/env bash
# =============================================================================
#  Tunnel R.A.T. — Gh0st OS launcher / supervisor   (runs as the normal user)
#  Device: M5Stack CardputerZero (Pi CM0) running Gh0st OS (APPLaunch store)
# -----------------------------------------------------------------------------
#  ONE clickable app. Opening it starts Tunnel R.A.T. and shows the LCD TUI in
#  front. Closing it — whether you pick Quit in the TUI, or hold Esc so Gh0st OS
#  SIGTERMs the app — tears down ALL Tunnel R.A.T. activity and drops you back
#  to a clean Gh0st OS.
#
#  Gh0st OS only SIGTERMs this app's own process group on hold-Esc, then SIGKILLs
#  it ~3s later. The background services + tools Tunnel R.A.T. spawns live
#  OUTSIDE that group, so we trap the signal and fire the stop-all DETACHED
#  (setsid) via a scoped NOPASSWD sudo wrapper — it finishes even after Gh0st OS
#  kills this group.
# -----------------------------------------------------------------------------
#  For authorized security testing, research and education ONLY.
# =============================================================================
set -uo pipefail

INSTALL_DIR="/opt/tunnel-rat"
DEVICE="cardputerzero"
PY="${INSTALL_DIR}/venv/bin/python"
TUI="${INSTALL_DIR}/tunnelrat-tui-${DEVICE}.py"

# ---- config -----------------------------------------------------------------
START_DASHBOARD="yes"   # bring up the Flask dashboard (http://<ip>:8080) on open
START_AP="no"           # bring up the tunnel-rat WiFi AP on open.
                        # "yes" takes wlan0 for the AP and will drop any WiFi
                        # client connection — leave "no" unless you want the AP.
# -----------------------------------------------------------------------------

stopped=0
stop_all() {
  [ "$stopped" = 1 ] && return
  stopped=1
  echo
  echo ">> Stopping ALL Tunnel R.A.T. activity — returning to Gh0st OS…"
  # Detached (new session) so Gh0st OS's group SIGKILL can't interrupt teardown.
  # sudo target is exactly the scoped wrapper (see /etc/sudoers.d/tunnel-rat-ghost).
  setsid sudo -n "${INSTALL_DIR}/tr-stop-all.sh" </dev/null >/dev/null 2>&1 &
  sleep 1
}

# Clean exit (TUI Quit) -> EXIT trap. Hold-Esc / Ctrl-C -> TERM/INT/HUP.
trap 'stop_all' EXIT
trap 'stop_all; exit 0' TERM INT HUP

# ---- start the background stack --------------------------------------------
if [ "$START_DASHBOARD" = "yes" ] || [ "$START_AP" = "yes" ]; then
  args=()
  [ "$START_AP" = "yes" ] && args+=(--with-ap)
  if ! sudo -n "${INSTALL_DIR}/tr-stack-start.sh" "${args[@]}"; then
    echo "!! Could not start the background stack."
    echo "   (Is /etc/sudoers.d/tunnel-rat-ghost installed? Re-run the installer.)"
    sleep 3
  fi
fi

# ---- run the LCD TUI in the foreground -------------------------------------
if [ -x "$PY" ] && [ -f "$TUI" ]; then
  "$PY" "$TUI"
else
  echo "Tunnel R.A.T. TUI not found at:"
  echo "  $TUI"
  echo
  echo "Install Tunnel R.A.T. first:"
  echo "  sudo bash tunnel-rat-install-cardputerzero.sh"
  sleep 5
fi

# Falling off the end (or any trapped signal) triggers stop_all via the traps.
exit 0
