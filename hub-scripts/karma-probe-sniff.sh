#!/bin/bash
# TR-NAME: Karma / Probe Sniff
# TR-DESC: Capture probe requests to see which networks nearby devices are looking for, then spoof one to test auto-connect.
# TR-TARGET: rogue-ap
# ----------------------------------------------------------------------------
# For auditing YOUR OWN devices — see what network names your phones/laptops
# leak (the networks they'll auto-join), then spoof one with the rogue AP to
# test whether they auto-connect without asking.
#
# This is the "targeted Karma" workflow: SNIFF what's probed, then SPOOF one.
#
# Usage:
#   karma-probe-sniff.sh [seconds]      # sniff probe requests (default 30s)
# Then, to test a device, start the rogue AP with a name you saw here:
#   rogue-ap.sh start "<SSID a device probed for>" 6
# and watch PINEAPPLE -> Rogue clients to see if the device auto-joined.

[ -f /opt/tunnel-rat/tr-lib.sh ] && source /opt/tunnel-rat/tr-lib.sh
IFACE="$(tr_find_adapter 2>/dev/null)"
IFACE="${IFACE:-${TR_ROGUE_IFACE:-}}"
if [ -z "$IFACE" ]; then echo "ERROR: no USB WiFi adapter found. Plug one in or set TR_ADAPTER."; exit 1; fi
SECS="${1:-30}"
STAMP="$(date +%Y%m%d-%H%M%S)"
OUT="/opt/tunnel-rat/captures/logs/probes-$STAMP.log"
mkdir -p "$(dirname "$OUT")"

echo "=== Karma Probe Sniff — $(date) ==="
echo "Interface: $IFACE   Duration: ${SECS}s"
echo "Listening for probe requests (networks devices are searching for)..."
echo ""

# Monitor mode is required to see probe-request management frames.
airmon-ng check kill 2>/dev/null
airmon-ng start "$IFACE" 2>/dev/null
MON="${IFACE}mon"
ip link show "$MON" >/dev/null 2>&1 || MON="$IFACE"

# Capture probe requests with tcpdump. Type 0 subtype 4 = probe request.
# The SSID being probed for is in the tagged parameters; tshark extracts it
# cleanly if present, otherwise fall back to tcpdump.
if command -v tshark >/dev/null 2>&1; then
  timeout "${SECS}s" tshark -i "$MON" -n -l \
    -Y "wlan.fc.type_subtype == 0x04" \
    -T fields -e wlan.sa -e wlan_mgt.ssid 2>/dev/null \
    | awk 'NF>=1 {print}' | sort -u > /tmp/karma_probes.txt
else
  timeout "${SECS}s" tcpdump -i "$MON" -e -s 256 type mgt subtype probe-req 2>/dev/null \
    | grep -oE "Probe Request \([^)]*\)" | sort -u > /tmp/karma_probes.txt
fi

# Return adapter to managed mode so it can be the rogue AP / uplink again.
airmon-ng stop "$MON" 2>/dev/null
systemctl restart NetworkManager 2>/dev/null

echo "--- Networks devices were probing for ---" | tee "$OUT"
if [ -s /tmp/karma_probes.txt ]; then
  # Show device MAC + the SSID each is looking for; skip blank/broadcast probes.
  grep -vE "^\s*$" /tmp/karma_probes.txt | while read -r line; do
    echo "  $line" | tee -a "$OUT"
  done
  echo "" | tee -a "$OUT"
  echo "To test a device: start the Rogue AP with one of the SSID names above," | tee -a "$OUT"
  echo "then check Rogue clients to see if the device auto-joined." | tee -a "$OUT"
else
  echo "  (no named probes captured — devices may be using randomized probes," | tee -a "$OUT"
  echo "   or the adapter didn't enter monitor mode. Try again, or move closer.)" | tee -a "$OUT"
fi
echo ""
echo "Saved: $OUT"
