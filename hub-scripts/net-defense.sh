#!/bin/bash
# ============================================================================
#  Tunnel R.A.T. — Network Defense  (your own network)
# ----------------------------------------------------------------------------
#  Defensive tools for the network you run:
#    devices   — list everything currently connected (AP + LAN)
#    unknown   — flag devices NOT in the known-devices allowlist
#    alerts    — recent Suricata IDS alerts (malicious-traffic detection)
#    block <MAC>   — properly block a device (firewall, stays blocked)
#    unblock <MAC> — remove a block
#    allow <MAC> [name] — add a device to the known list (stops it flagging)
#    known     — show the allowlist
#
#  Blocking here is REAL access control (firewall MAC drop), unlike deauth.
# ============================================================================

set -u
[ -f /opt/tunnel-rat/tr-lib.sh ] && source /opt/tunnel-rat/tr-lib.sh

AP_IFACE="${TR_AP_IFACE:-wlp1s0}"
KNOWN_FILE="/opt/tunnel-rat/known-devices.txt"   # one "MAC name" per line
AP_SUBNET="192.168.50.0/24"
mkdir -p "$(dirname "$KNOWN_FILE")"; touch "$KNOWN_FILE"

# --- list all connected devices (AP stations + ARP/neighbor table) ---
devices() {
  echo "=== Connected devices — $(date '+%H:%M:%S') ==="
  echo "--- On the AP ($AP_IFACE) ---"
  iw dev "$AP_IFACE" station dump 2>/dev/null | awk '/Station/{print $2}' | while read -r m; do
    name="$(grep -i "^$m " "$KNOWN_FILE" | cut -d' ' -f2-)"
    echo "  $m ${name:+($name)}"
  done
  echo "--- On the LAN (neighbor table) ---"
  ip neigh | grep -iE "REACHABLE|STALE" | awk '{print "  "$5"  "$1}' | sort -u
}

# --- flag devices not in the allowlist ---
unknown() {
  echo "=== Unknown devices (not in allowlist) — $(date '+%H:%M:%S') ==="
  local found=0
  for m in $(iw dev "$AP_IFACE" station dump 2>/dev/null | awk '/Station/{print $2}'); do
    if ! grep -qi "^$m " "$KNOWN_FILE"; then
      ip="$(ip neigh | grep -i "$m" | awk '{print $1}' | head -1)"
      echo "  ⚠ UNKNOWN: $m ${ip:+($ip)}"
      found=1
    fi
  done
  [ "$found" -eq 0 ] && echo "  All connected devices are known. ✓"
  echo ""
  echo "To trust one:  allow <MAC> <name>    |  To block:  block <MAC>"
}

# --- recent Suricata alerts (malicious traffic) ---
alerts() {
  local LOG="/var/log/suricata/fast.log"
  echo "=== IDS alerts (Suricata) — most recent ==="
  if ! systemctl is-active --quiet suricata; then
    echo "  Suricata is not running. Start it from the DEFENSIVE tab first."
    return
  fi
  if [ -f "$LOG" ]; then
    tail -30 "$LOG" 2>/dev/null | sed 's/^/  /' || echo "  (no alerts logged yet)"
    [ -s "$LOG" ] || echo "  No alerts yet — quiet network, or rules still loading."
  else
    echo "  No alert log at $LOG yet. Suricata may still be starting,"
    echo "  or needs its monitored interface set in /etc/suricata/suricata.yaml."
  fi
}

# --- real blocking via firewall (nftables drop by MAC) ---
block() {
  local MAC="$1"
  [ -z "$MAC" ] && { echo "Usage: block <MAC>"; return 1; }
  nft add table ip tr_block 2>/dev/null
  nft add chain ip tr_block fwd '{ type filter hook forward priority -10; }' 2>/dev/null
  nft add chain ip tr_block inp '{ type filter hook input priority -10; }' 2>/dev/null
  nft add rule ip tr_block fwd ether saddr "$MAC" drop 2>/dev/null
  nft add rule ip tr_block inp ether saddr "$MAC" drop 2>/dev/null
  # Also kick it now so the block takes effect immediately on the AP.
  iw dev "$AP_IFACE" station del "$MAC" 2>/dev/null
  echo "Blocked $MAC (firewall drop + kicked). It cannot use the network."
  echo "This is real access control — it stays blocked until you unblock."
}

unblock() {
  local MAC="$1"
  [ -z "$MAC" ] && { echo "Usage: unblock <MAC>   (or: unblock all)"; return 1; }
  if [ "$MAC" = "all" ] || [ "$MAC" = "ALL" ]; then
    unblock_all; return
  fi
  # Rebuild the block table without this MAC (simplest reliable way).
  local others
  others="$(nft list chain ip tr_block fwd 2>/dev/null | grep -i "ether saddr" | grep -ivE "$MAC" | grep -oE '([0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}' | sort -u)"
  nft delete table ip tr_block 2>/dev/null
  for m in $others; do block "$m" >/dev/null; done
  echo "Unblocked $MAC. The device can rejoin the network now."
  [ -n "$others" ] && { echo "Still blocked:"; for m in $others; do echo "  $m"; done; }
}

# Panic / mistake recovery — remove ALL blocks at once.
unblock_all() {
  if nft list table ip tr_block >/dev/null 2>&1; then
    nft delete table ip tr_block 2>/dev/null
    echo "ALL blocks removed. Every device can rejoin the network."
    echo "(This is the 'undo my mistake' button — nothing stays blocked.)"
  else
    echo "No blocks are active — nothing to undo."
  fi
}

# Show exactly who is currently blocked, so you can see what to undo.
blocked() {
  echo "=== Currently blocked devices ==="
  local list
  list="$(nft list chain ip tr_block fwd 2>/dev/null | grep -oE '([0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}' | sort -u)"
  if [ -n "$list" ]; then
    for m in $list; do
      name="$(grep -i "^$m " "$KNOWN_FILE" | cut -d' ' -f2-)"
      echo "  $m ${name:+($name)}"
    done
    echo ""
    echo "Undo one:  unblock <MAC>   |   Undo everything:  unblock all"
  else
    echo "  (none — no devices are blocked)"
  fi
}

allow() {
  local MAC="$1"; shift || true
  local NAME="${*:-device}"
  [ -z "$MAC" ] && { echo "Usage: allow <MAC> [name]"; return 1; }
  grep -qi "^$MAC " "$KNOWN_FILE" || echo "$MAC $NAME" >> "$KNOWN_FILE"
  echo "Added $MAC ($NAME) to the known-devices allowlist."
}

known() {
  echo "=== Known devices (allowlist) ==="
  [ -s "$KNOWN_FILE" ] && cat "$KNOWN_FILE" | sed 's/^/  /' || echo "  (empty — nothing trusted yet)"
}

case "${1:-}" in
  devices) devices ;;
  unknown) unknown ;;
  alerts)  alerts ;;
  block)   block "${2:-}" ;;
  unblock) unblock "${2:-}" ;;
  unblock-all) unblock_all ;;
  blocked) blocked ;;
  allow)   allow "${2:-}" "${3:-}" ;;
  known)   known ;;
  *) echo "Usage: net-defense.sh {devices|unknown|alerts|blocked|block <MAC>|unblock <MAC>|unblock-all|allow <MAC> [name]|known}" ;;
esac
