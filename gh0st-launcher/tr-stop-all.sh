#!/usr/bin/env bash
# =============================================================================
#  Tunnel R.A.T. — STOP ALL  (root; scoped NOPASSWD wrapper)
#  Device: M5Stack CardputerZero running Gh0st OS
# -----------------------------------------------------------------------------
#  Tears down every Tunnel R.A.T. service, tool process, radio change and
#  network change, returning the device to a clean Gh0st OS state. Safe to run
#  at any time (idempotent). Matches toolkit processes by explicit name so it
#  never touches Gh0st OS itself or your SSH session.
# -----------------------------------------------------------------------------
#  NB: no `set -e` — teardown must push past individual failures.
# =============================================================================
set -uo pipefail

INSTALL_DIR="/opt/tunnel-rat"
AP_IFACE="wlan0"
UPLINK_IFACE="wlan1"
AP_ADDR="192.168.50.1"
LOG="${INSTALL_DIR}/logs/stop-all.log"

# -----------------------------------------------------------------------------
# Kismet / gpsd are left ALONE by default. On this device the owner runs their
# own Kismet + gpsd for KWDriver wardriving, independently of Tunnel R.A.T., and
# a blanket teardown would kill that wardriving session. Set TR_STOP_KISMET=1 to
# include kismet/gpsd in the teardown (e.g. if Tunnel R.A.T. itself started them).
# -----------------------------------------------------------------------------
TR_STOP_KISMET="${TR_STOP_KISMET:-0}"

mkdir -p "$(dirname "$LOG")" 2>/dev/null || true
say() { echo "[stop-all] $*"; printf '%s %s\n' "$(date -Is 2>/dev/null)" "$*" >>"$LOG" 2>/dev/null || true; }

say "=== Tunnel R.A.T. stop-all started ==="

# -----------------------------------------------------------------------------
# 1) systemd services the toolkit created, or may have started on demand.
#    NB: tunnel-rat-dashboard is deliberately NOT here — it is stopped LAST
#    (step 6), so that when this teardown is launched FROM the dashboard it
#    doesn't kill itself before finishing.
# -----------------------------------------------------------------------------
SERVICES=(
  tunnel-rat-ap
  hostapd
  dnsmasq
  suricata
  zeek
  clamav-daemon
  clamav-freshclam
)
if [ "$TR_STOP_KISMET" = "1" ]; then
  SERVICES+=(kismet gpsd gpsd.socket)
else
  say "leaving kismet/gpsd running (KWDriver wardriving); set TR_STOP_KISMET=1 to include them"
fi
for s in "${SERVICES[@]}"; do
  if systemctl is-active --quiet "$s" 2>/dev/null; then
    say "stopping service: $s"
    systemctl stop "$s" 2>/dev/null || true
  fi
done

# -----------------------------------------------------------------------------
# 2) On-demand tool processes the TUI / dashboard / caplets spawn.
#    Matched by explicit name patterns (never a bare "python").
# -----------------------------------------------------------------------------
PATTERNS=(
  bettercap
  tcpdump
  tshark
  dumpcap
  mitmproxy
  mitmdump
  airodump-ng
  aireplay-ng
  airmon-ng
  aircrack-ng
  hcxdumptool
  hcxlabtool
  wifite
  reaver
  bully
  mdk4
  dump1090-fa
  dump1090-mutability
  dump1090
  rtl_tcp
  rtl_fm
  rtl_power
  rtl_adsb
  rtl_test
  rtl_433
  hackrf_transfer
  hackrf_sweep
  arpspoof
  dnsspoof
  ettercap
  autossh
  "ssh -N -R"
  wpad
  "tr-radar-cardputerzero.py"
  "tunnelrat-tui-cardputerzero.py"
  "dashboard-cardputerzero.py"
  "tr-voice-cardputerzero.py"
  "tr-comms-cardputerzero.py"
)
# Only kill kismet processes when explicitly asked (see TR_STOP_KISMET note above).
if [ "$TR_STOP_KISMET" = "1" ]; then
  PATTERNS+=(kismet)
fi
for p in "${PATTERNS[@]}"; do
  if pgrep -f -- "$p" >/dev/null 2>&1; then
    say "SIGTERM processes matching: $p"
    pkill -TERM -f -- "$p" 2>/dev/null || true
  fi
done
sleep 2
for p in "${PATTERNS[@]}"; do
  pkill -KILL -f -- "$p" 2>/dev/null || true
done

# -----------------------------------------------------------------------------
# 3) Radios / interfaces back to a sane state
# -----------------------------------------------------------------------------
if command -v iw >/dev/null 2>&1; then
  for ifc in "$UPLINK_IFACE" "${UPLINK_IFACE}mon" wlan1mon mon0; do
    if iw dev "$ifc" info >/dev/null 2>&1; then
      t="$(iw dev "$ifc" info 2>/dev/null | awk '/type/{print $2}')"
      if [ "$t" = "monitor" ]; then
        say "returning $ifc to managed mode"
        ip link set "$ifc" down 2>/dev/null || true
        iw dev "$ifc" set type managed 2>/dev/null || true
        ip link set "$ifc" up 2>/dev/null || true
      fi
    fi
  done
fi
if command -v airmon-ng >/dev/null 2>&1; then
  for m in $(iw dev 2>/dev/null | awk '/Interface/{print $2}' | grep -E 'mon' || true); do
    say "airmon-ng stop $m"
    airmon-ng stop "$m" >/dev/null 2>&1 || true
  done
fi

# -----------------------------------------------------------------------------
# 4) AP address off wlan0 (tunnel-rat-ap ExecStop also does this — belt & braces)
# -----------------------------------------------------------------------------
ip addr del "${AP_ADDR}/24" dev "${AP_IFACE}" 2>/dev/null || true

# -----------------------------------------------------------------------------
# 5) Routing / NAT that offensive caplets (arp.spoof, bettercap) may have set
# -----------------------------------------------------------------------------
say "clearing IP forwarding + NAT/forward rules"
sysctl -w net.ipv4.ip_forward=0 >/dev/null 2>&1 || true
if command -v iptables >/dev/null 2>&1; then
  iptables -t nat -F    2>/dev/null || true
  iptables -t mangle -F 2>/dev/null || true
  iptables -F FORWARD   2>/dev/null || true
fi

# -----------------------------------------------------------------------------
# 6) Dashboard LAST — see note on the SERVICES array. When this teardown was
#    launched from the dashboard via `systemd-run`, it runs in its own cgroup,
#    so stopping the dashboard here does not interrupt us.
# -----------------------------------------------------------------------------
if systemctl is-active --quiet tunnel-rat-dashboard 2>/dev/null; then
  say "stopping service: tunnel-rat-dashboard"
  systemctl stop tunnel-rat-dashboard 2>/dev/null || true
fi

say "=== Tunnel R.A.T. stop-all complete — returned to Gh0st OS ==="
exit 0
