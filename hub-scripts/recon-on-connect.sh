#!/bin/bash
# TR-NAME: Recon on Connect
# TR-DESC: Scan and log every device connected to the rogue AP (name, IP, MAC, open ports).
# TR-TARGET: rogue-ap
# ----------------------------------------------------------------------------
# For auditing your OWN network / devices you are authorized to test.
# Runs against the rogue AP subnet (192.168.60.0/24) on the USB adapter.

[ -f /opt/tunnel-rat/tr-lib.sh ] && source /opt/tunnel-rat/tr-lib.sh
IFACE="$(tr_find_adapter 2>/dev/null)"
IFACE="${IFACE:-${TR_ROGUE_IFACE:-}}"
if [ -z "$IFACE" ]; then echo "ERROR: no USB WiFi adapter found. Plug one in or set TR_ADAPTER."; exit 1; fi
SUBNET="192.168.60.0/24"
OUT="/opt/tunnel-rat/captures/logs/recon-$(date +%Y%m%d-%H%M%S).log"
mkdir -p "$(dirname "$OUT")"

echo "=== Recon on Connect — $(date) ===" | tee "$OUT"
echo "Interface: $IFACE   Subnet: $SUBNET" | tee -a "$OUT"
echo "" | tee -a "$OUT"

echo "--- Connected stations (from the AP) ---" | tee -a "$OUT"
iw dev "$IFACE" station dump 2>/dev/null | grep Station | awk '{print $2}' | tee -a "$OUT"
echo "" | tee -a "$OUT"

echo "--- DHCP leases (who got an address) ---" | tee -a "$OUT"
[ -f /tmp/rogue.leases ] && cat /tmp/rogue.leases | tee -a "$OUT" || echo "(none)" | tee -a "$OUT"
echo "" | tee -a "$OUT"

echo "--- Host + fast port scan of the subnet ---" | tee -a "$OUT"
nmap -sn "$SUBNET" 2>/dev/null | grep -E "Nmap scan report|MAC Address" | tee -a "$OUT"
echo "" | tee -a "$OUT"
# Light service scan of any live hosts (top 20 ports, no OS detection to stay quick)
for ip in $(nmap -sn "$SUBNET" 2>/dev/null | grep "Nmap scan report" | awk '{print $NF}' | tr -d '()'); do
  [ "$ip" = "192.168.60.1" ] && continue   # skip ourselves
  echo ">> $ip" | tee -a "$OUT"
  nmap -sT -Pn -T4 --top-ports 20 "$ip" 2>/dev/null | grep -E "^[0-9]+/tcp" | tee -a "$OUT"
done

echo "" | tee -a "$OUT"
echo "Saved: $OUT"
