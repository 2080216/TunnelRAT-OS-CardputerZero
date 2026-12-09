#!/usr/bin/env bash
# Remove GhostScan. Keeps your reports in ~/ghostscan/reports.
#   sudo bash uninstall.sh
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "Run with sudo"; exit 1; }
rm -rf /opt/ghostscan
rm -f /usr/local/bin/ghostscan
rm -f /usr/share/APPLaunch/applications/ghostscan.desktop
rm -f /usr/share/APPLaunch/share/images/ghostscan.png
echo "GhostScan removed. Reports were kept."
