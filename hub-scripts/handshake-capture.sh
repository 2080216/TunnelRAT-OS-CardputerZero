#!/bin/bash
# TR-NAME: Handshake Capture
# TR-DESC: Capture WPA/WPA2 handshakes on the rogue AP channel for later offline analysis.
# TR-TARGET: rogue-ap
# ----------------------------------------------------------------------------
# For auditing your OWN network / devices you are authorized to test.
# Captures to a .pcap you can run through aircrack-ng/hashcat yourself.

[ -f /opt/tunnel-rat/tr-lib.sh ] && source /opt/tunnel-rat/tr-lib.sh
IFACE="$(tr_find_adapter 2>/dev/null)"
IFACE="${IFACE:-${TR_ROGUE_IFACE:-}}"
if [ -z "$IFACE" ]; then echo "ERROR: no USB WiFi adapter found. Plug one in or set TR_ADAPTER."; exit 1; fi
CH="${1:-6}"
SECS="${2:-60}"
STAMP="$(date +%Y%m%d-%H%M%S)"
OUT="/opt/tunnel-rat/captures/aircrack/handshake-$STAMP"
mkdir -p "$(dirname "$OUT")"

echo "=== Handshake Capture — $(date) ==="
echo "Interface: $IFACE   Channel: $CH   Duration: ${SECS}s"
echo ""

# airodump-ng needs monitor mode. Try to enable it on the adapter.
echo "Enabling monitor mode on $IFACE ..."
airmon-ng check kill 2>/dev/null
airmon-ng start "$IFACE" "$CH" 2>/dev/null
MON="${IFACE}mon"
ip link show "$MON" >/dev/null 2>&1 || MON="$IFACE"   # some drivers keep the same name

echo "Capturing on $MON for ${SECS}s (writing $OUT-01.cap) ..."
timeout "${SECS}s" airodump-ng -c "$CH" -w "$OUT" --output-format pcap "$MON" 2>/dev/null

# Return the adapter to managed mode so it can be an AP/uplink again.
airmon-ng stop "$MON" 2>/dev/null
systemctl restart NetworkManager 2>/dev/null

CAP="$OUT-01.cap"
if [ -f "$CAP" ]; then
  echo ""
  echo "Capture saved: $CAP"
  echo "Check for a handshake:"
  aircrack-ng "$CAP" 2>/dev/null | grep -iE "handshake|WPA" | head
  echo ""
  echo "Crack later with: aircrack-ng -w <wordlist> $CAP"
else
  echo "No capture file produced — the adapter may not support monitor mode,"
  echo "or no WPA traffic was seen. (The rogue AP must be WPA2, not open.)"
fi
