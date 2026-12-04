#!/bin/bash
# ============================================================================
#  Tunnel R.A.T. — Wardriving Logger  (WiGLE CSV output)
# ----------------------------------------------------------------------------
#  Continuously scans nearby WiFi, tags each network with the live GPS fix,
#  and appends to a WiGLE-format CSV you can upload to wigle.net.
#
#    wardrive-logger.sh start      # begin a logging session (loops in bg)
#    wardrive-logger.sh stop       # stop the session
#    wardrive-logger.sh status     # running? how many networks logged?
#
#  CSV lands in /opt/tunnel-rat/captures/wardrive/ and shows in the FILES tab.
#  For authorized wardriving — logs networks you observe, no connection made.
# ============================================================================

set -u
[ -f /opt/tunnel-rat/tr-lib.sh ] && source /opt/tunnel-rat/tr-lib.sh

OUTDIR="/opt/tunnel-rat/captures/wardrive"
PIDFILE="/tmp/tr_wardrive.pid"
SCAN_INTERVAL=5          # seconds between scans
mkdir -p "$OUTDIR"

# --- Get the current GPS fix from gpsd. Echoes "lat lon alt" or empty. ---
gps_fix() {
  command -v gpspipe >/dev/null 2>&1 || { echo ""; return; }
  # one TPV record; pull lat/lon/alt
  gpspipe -w -n 8 2>/dev/null | grep -m1 '"class":"TPV"' | python3 -c '
import sys, json
try:
    d = json.loads(sys.stdin.read())
    if d.get("mode",0) >= 2:
        print(f"{d.get(\"lat\",0)} {d.get(\"lon\",0)} {d.get(\"altMSL\",d.get(\"alt\",0))}")
except Exception:
    pass
' 2>/dev/null
}

# --- WiGLE auth-mode string from nmcli security field ---
wigle_auth() {
  local sec="$1"
  [ -z "$sec" ] && { echo "[OPEN]"; return; }
  case "$sec" in
    *WPA3*) echo "[WPA3-PSK-CCMP][ESS]";;
    *WPA2*) echo "[WPA2-PSK-CCMP][ESS]";;
    *WPA*)  echo "[WPA-PSK-TKIP][ESS]";;
    *WEP*)  echo "[WEP][ESS]";;
    *)      echo "[ESS]";;
  esac
}

start() {
  if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE" 2>/dev/null)" 2>/dev/null; then
    echo "Wardriving already running (PID $(cat "$PIDFILE"))."
    return
  fi
  local IFACE
  IFACE="$(tr_find_adapter 2>/dev/null)"; IFACE="${IFACE:-wlp1s0}"
  local STAMP CSV
  STAMP="$(date +%Y%m%d-%H%M%S)"
  CSV="$OUTDIR/tunnelrat-$STAMP.wigle.csv"

  # WiGLE CSV pre-header + column header (the format wigle.net expects)
  {
    echo "WigleWifi-1.4,appRelease=TunnelRAT,model=NanoPiZero2,release=1.0,device=tunnel-rat,display=,board=,brand=cyberchuck01"
    echo "MAC,SSID,AuthMode,FirstSeen,Channel,RSSI,CurrentLatitude,CurrentLongitude,AltitudeMeters,AccuracyMeters,Type"
  } > "$CSV"

  echo "$CSV" > /tmp/tr_wardrive.csvpath
  echo "=== Wardriving started — $(date) ==="
  echo "Interface: $IFACE   Output: $CSV"
  echo "Scanning every ${SCAN_INTERVAL}s, tagging with GPS. Move around to map networks."

  # Background logging loop
  (
    declare -A seen
    while true; do
      fix="$(gps_fix)"
      lat="${fix%% *}"; rest="${fix#* }"; lon="${rest%% *}"; alt="${rest##* }"
      [ -z "$lat" ] && { lat=0; lon=0; alt=0; }
      now="$(date '+%Y-%m-%d %H:%M:%S')"
      # scan: BSSID, SSID, CHAN, SIGNAL(0-100), SECURITY
      nmcli -t -f BSSID,SSID,CHAN,SIGNAL,SECURITY device wifi list --rescan yes 2>/dev/null \
        | sed -E 's/\\:/§/g' | while IFS=: read -r bssid ssid chan sig sec; do
          bssid="$(echo "$bssid" | sed 's/§/:/g')"
          [ -z "$bssid" ] && continue
          # RSSI estimate from nmcli 0-100 signal (WiGLE wants dBm, approx)
          rssi=$(( sig / 2 - 100 ))
          auth="$(wigle_auth "$sec")"
          # one row per network per fix (WiGLE dedups on upload)
          printf '%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,WIFI\n' \
            "$bssid" "$ssid" "$auth" "$now" "$chan" "$rssi" "$lat" "$lon" "$alt" "10" \
            >> "$CSV"
        done
      sleep "$SCAN_INTERVAL"
    done
  ) >/dev/null 2>&1 &
  echo $! > "$PIDFILE"
  echo "Logging in background (PID $(cat "$PIDFILE")). Stop with: wardrive-logger.sh stop"
}

stop() {
  if [ -f "$PIDFILE" ]; then
    kill "$(cat "$PIDFILE")" 2>/dev/null
    rm -f "$PIDFILE"
    local CSV; CSV="$(cat /tmp/tr_wardrive.csvpath 2>/dev/null)"
    echo "Wardriving stopped."
    if [ -n "$CSV" ] && [ -f "$CSV" ]; then
      local n; n=$(( $(wc -l < "$CSV") - 2 ))
      echo "Logged $n network observations to:"
      echo "  $CSV"
      echo "Download it from the FILES tab and upload to wigle.net."
    fi
  else
    echo "Wardriving is not running."
  fi
}

status() {
  if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE" 2>/dev/null)" 2>/dev/null; then
    local CSV; CSV="$(cat /tmp/tr_wardrive.csvpath 2>/dev/null)"
    echo "Wardriving: RUNNING (PID $(cat "$PIDFILE"))"
    if [ -n "$CSV" ] && [ -f "$CSV" ]; then
      echo "  Observations logged: $(( $(wc -l < "$CSV") - 2 ))"
      echo "  File: $CSV"
    fi
    fix="$(gps_fix)"
    [ -n "$fix" ] && echo "  Current GPS: $fix" || echo "  GPS: no fix yet"
  else
    echo "Wardriving: stopped"
  fi
}

case "${1:-status}" in
  start)  start ;;
  stop)   stop ;;
  status) status ;;
  *) echo "Usage: wardrive-logger.sh {start|stop|status}" ;;
esac
