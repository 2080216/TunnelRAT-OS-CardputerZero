#!/usr/bin/env bash
# =============================================================================
#  Tunnel R.A.T. — "Stop" panic button  (runs as the normal user)
#  The clickable Stop icon. Calls the scoped root stop-all wrapper, then waits
#  so you can read the result before closing (hold Esc / it auto-returns).
# =============================================================================
set -uo pipefail
INSTALL_DIR="/opt/tunnel-rat"

echo "Stopping ALL Tunnel R.A.T. activity…"
echo
sudo -n "${INSTALL_DIR}/tr-stop-all.sh" || {
  echo
  echo "!! Stop failed. Is /etc/sudoers.d/tunnel-rat-ghost installed?"
  echo "   Re-run: sudo bash install-gh0st-launcher.sh"
  sleep 5
  exit 1
}
echo
echo "Done — back to Gh0st OS."
echo "(hold Esc to close this screen)"
sleep 3
exit 0
