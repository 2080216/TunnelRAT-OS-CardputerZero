#!/usr/bin/env bash
# =============================================================================
#  Tunnel R.A.T. — start the background stack  (root; scoped NOPASSWD wrapper)
#  Called by tr-ghost-launch.sh via sudo -n. Starts the dashboard, and the AP
#  only when --with-ap is passed.
# =============================================================================
set -uo pipefail

say() { echo "[stack-start] $*"; }

WITH_AP="no"
[ "${1:-}" = "--with-ap" ] && WITH_AP="yes"

if [ "$WITH_AP" = "yes" ]; then
  say "bringing up Tunnel R.A.T. AP (wlan0) + DHCP"
  systemctl start tunnel-rat-ap 2>/dev/null || true
  systemctl start hostapd      2>/dev/null || true
  systemctl start dnsmasq      2>/dev/null || true
fi

say "starting dashboard (:8080)"
systemctl start tunnel-rat-dashboard 2>/dev/null || true

exit 0
