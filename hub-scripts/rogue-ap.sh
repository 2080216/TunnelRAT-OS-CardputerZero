#!/bin/bash
# ============================================================================
#  Tunnel R.A.T. — Rogue AP control  (PINEAPPLE)
# ----------------------------------------------------------------------------
#  Brings up a SEPARATE access point on the USB WiFi adapter (the TP-Link),
#  distinct from the real `tunnel-rat` AP on the onboard card. For auditing
#  your OWN network and devices, or networks you are authorized to test.
#
#  While the rogue AP runs, the TP-Link cannot also be the internet uplink —
#  use Ethernet for internet, or run uplink-free for local capture.
#
#  Usage:
#    rogue-ap.sh start <SSID> [channel]   # default channel 6, open network
#    rogue-ap.sh stop
#    rogue-ap.sh status
#    rogue-ap.sh clients                  # list connected devices
# ============================================================================

# The rogue AP always runs on the USB adapter, never the onboard tunnel-rat card.
# Auto-detect it via the shared helper (override with TR_ADAPTER / TR_ROGUE_IFACE).
[ -f /opt/tunnel-rat/tr-lib.sh ] && source /opt/tunnel-rat/tr-lib.sh
if command -v tr_find_adapter >/dev/null 2>&1; then
    ROGUE_IFACE="$(tr_find_adapter)"
fi
ROGUE_IFACE="${ROGUE_IFACE:-${TR_ROGUE_IFACE:-}}"
ROGUE_IP="192.168.60.1"
ROGUE_SUBNET="192.168.60.0/24"
CONF="/tmp/rogue-hostapd.conf"
DNSMASQ_CONF="/tmp/rogue-dnsmasq.conf"
PIDFILE="/tmp/rogue-ap.pid"
DNSMASQ_PID="/tmp/rogue-dnsmasq.pid"
LEASES="/tmp/rogue.leases"

start() {
  local SSID="${1:-tunnel-rat-test}"
  local CH="${2:-6}"
  local PASS="${3:-}"

  # Guard: must have a detected adapter, and never the onboard AP card.
  if [ -z "$ROGUE_IFACE" ]; then
    echo "ERROR: no USB WiFi adapter found."
    echo "Plug one in (the onboard ${TR_AP_IFACE:-wlp1s0} is reserved for the AP),"
    echo "or set TR_ADAPTER=<iface> to force one."
    exit 1
  fi
  if [ "$ROGUE_IFACE" = "${TR_AP_IFACE:-wlp1s0}" ]; then
    echo "ERROR: refusing to run rogue AP on the onboard tunnel-rat card."
    exit 1
  fi
  if ! ip link show "$ROGUE_IFACE" >/dev/null 2>&1; then
    echo "ERROR: adapter $ROGUE_IFACE not found. Plug in the USB WiFi adapter."
    exit 1
  fi

  stop >/dev/null 2>&1  # clean any previous session

  # Free the adapter from NetworkManager so hostapd can own it.
  nmcli device set "$ROGUE_IFACE" managed no 2>/dev/null
  ip addr flush dev "$ROGUE_IFACE" 2>/dev/null
  ip addr add "$ROGUE_IP/24" dev "$ROGUE_IFACE"
  ip link set "$ROGUE_IFACE" up

  cat > "$CONF" <<EOF
interface=$ROGUE_IFACE
driver=nl80211
ssid=$SSID
hw_mode=g
channel=$CH
auth_algs=1
wmm_enabled=1
EOF
  # If a password (8-63 chars) was given, make it a WPA2 network.
  if [ -n "$PASS" ] && [ ${#PASS} -ge 8 ] && [ ${#PASS} -le 63 ]; then
    cat >> "$CONF" <<EOF
wpa=2
wpa_key_mgmt=WPA-PSK
rsn_pairwise=CCMP
wpa_passphrase=$PASS
EOF
    echo "(secured WPA2 with the password you set)"
  elif [ -n "$PASS" ]; then
    echo "WARN: password must be 8-63 chars — running OPEN instead."
  fi

  cat > "$DNSMASQ_CONF" <<EOF
interface=$ROGUE_IFACE
bind-interfaces
dhcp-range=192.168.60.10,192.168.60.100,255.255.255.0,12h
dhcp-option=option:router,$ROGUE_IP
dhcp-option=option:dns-server,$ROGUE_IP
dhcp-leasefile=$LEASES
EOF

  # DHCP for clients that join the rogue AP
  dnsmasq --conf-file="$DNSMASQ_CONF" --pid-file="$DNSMASQ_PID" 2>/dev/null

  # NAT so clients reach the internet via whatever uplink is live (Ethernet,
  # etc.) — out any interface that is NOT the rogue adapter.
  sysctl -w net.ipv4.ip_forward=1 >/dev/null
  nft add table ip rogue_nat 2>/dev/null
  nft add chain ip rogue_nat post '{ type nat hook postrouting priority 100; }' 2>/dev/null
  nft add rule ip rogue_nat post ip saddr $ROGUE_SUBNET oifname != "$ROGUE_IFACE" masquerade 2>/dev/null

  # Launch hostapd detached, log to a file the dashboard can tail
  hostapd "$CONF" > /tmp/tr_rogue-ap.log 2>&1 &
  echo $! > "$PIDFILE"
  sleep 2
  if kill -0 "$(cat $PIDFILE)" 2>/dev/null; then
    echo "Rogue AP UP: SSID \"$SSID\" ch $CH on $ROGUE_IFACE ($ROGUE_IP)"
    echo "Internet for clients requires a live uplink (Ethernet). Local capture works regardless."
    # Safety: confirm the onboard tunnel-rat AP (your dashboard path) survived.
    if ip -4 addr show wlp1s0 2>/dev/null | grep -q "192.168.50.1"; then
      echo "OK: dashboard still reachable over tunnel-rat AP at http://192.168.50.1:8080"
    else
      echo "WARN: onboard AP (192.168.50.1) not seen — restoring it..."
      systemctl restart hostapd 2>/dev/null
    fi
  else
    echo "Rogue AP FAILED to start — check /tmp/tr_rogue-ap.log"
    tail -5 /tmp/tr_rogue-ap.log
  fi
}

stop() {
  [ -f "$PIDFILE" ] && kill "$(cat $PIDFILE)" 2>/dev/null && rm -f "$PIDFILE"
  [ -f "$DNSMASQ_PID" ] && kill "$(cat $DNSMASQ_PID)" 2>/dev/null && rm -f "$DNSMASQ_PID"
  pkill -f "hostapd $CONF" 2>/dev/null
  nft delete table ip rogue_nat 2>/dev/null
  ip addr flush dev "$ROGUE_IFACE" 2>/dev/null
  # Hand the adapter back to NetworkManager so it can be an uplink again
  nmcli device set "$ROGUE_IFACE" managed yes 2>/dev/null
  echo "Rogue AP stopped; $ROGUE_IFACE returned to NetworkManager."
}

status() {
  if [ -f "$PIDFILE" ] && kill -0 "$(cat $PIDFILE)" 2>/dev/null; then
    echo "Rogue AP: RUNNING on $ROGUE_IFACE"
    grep -E '^ssid=|^channel=' "$CONF" 2>/dev/null
    iw dev "$ROGUE_IFACE" info 2>/dev/null | grep -E 'type|ssid|channel'
  else
    echo "Rogue AP: stopped"
  fi
}

clients() {
  echo "=== connected clients ==="
  iw dev "$ROGUE_IFACE" station dump 2>/dev/null | grep Station | awk '{print $2}'
  echo "=== DHCP leases ==="
  [ -f "$LEASES" ] && cat "$LEASES" || echo "(none)"
}

case "$1" in
  start)   start "$2" "$3" ;;
  stop)    stop ;;
  status)  status ;;
  clients) clients ;;
  *) echo "Usage: rogue-ap.sh {start <SSID> [channel]|stop|status|clients}" ;;
esac
