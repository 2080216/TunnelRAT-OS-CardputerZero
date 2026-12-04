#!/bin/bash
# TR-NAME: Sightings Tracker (anti-tracking)
# TR-DESC: Count how often each signal is seen across scans; flag devices that keep reappearing (possible trackers) while ignoring stationary routers.
# TR-TARGET: rogue-ap
# ----------------------------------------------------------------------------
# Counter-surveillance: a device TRACKING you reappears across time/places; a
# neighbour's router is always in one spot. This scans, remembers every MAC in
# a persistent file with a count + first/last seen, suppresses known ISP/router
# infrastructure, and flags things that reappear across a time gap.
#
# Uses the C5 T-Dongle as the scanner when attached (dual-band); otherwise the
# NanoPi's own WiFi adapter. BLE sightings from the PicoCalc auditor also fold
# in if present.
#
# Usage:
#   sightings-tracker.sh scan      # do a scan, update counts, show new flags
#   sightings-tracker.sh report    # show the most-seen non-infrastructure signals
#   sightings-tracker.sh trackers  # show ONLY devices flagged as possible trackers
#   sightings-tracker.sh reset     # wipe the sightings history

set -u
[ -f /opt/tunnel-rat/tr-lib.sh ] && source /opt/tunnel-rat/tr-lib.sh

DB="/opt/tunnel-rat/captures/logs/sightings.db"   # mac|count|first|last|name|band
mkdir -p "$(dirname "$DB")"; touch "$DB"

# --- Infrastructure we DON'T care about (stationary ISP/router gear) ---
# SSID patterns that are almost always fixed infrastructure.
ISP_SSID='xfinity|XFINITY|CableWiFi|Verizon|VerizonWiFi|ATT|attwifi|CenturyLink|Spectrum|SpectrumWiFi|optimum|optimumwifi|COX|CoxWiFi|Frontier|TMobile|T-Mobile'
# OUI prefixes (first 3 octets) for common router/ISP/CPE vendors.
ISP_OUI='^(00:1a:c3|00:25:9c|a4:2b:8c|00:0c:e5|44:e9:dd|f8:2c:18|00:9a:cd|50:6a:03|b0:7f:b9|00:fc:8d|00:1d:d0|2c:3a:fd|00:26: b8|00:1f:90|00:24:7b)'

is_infra() {   # $1=ssid  $2=mac
  local ssid="$1" mac="$2"
  [ -n "$ssid" ] && echo "$ssid" | grep -qiE "$ISP_SSID" && return 0
  echo "$mac" | grep -qiE "$ISP_OUI" && return 0
  return 1
}

# --- Choose the scanner: C5 T-Dongle if attached, else the NanoPi adapter ---
scan_source() {
  # C5 presents as a USB serial device running our firmware. If the bridge
  # exists and a C5 is on a ttyACM port, prefer it. (Bridge: future.)
  for dev in /dev/ttyACM0 /dev/ttyACM1; do
    if [ -e "$dev" ] && [ -x /opt/tunnel-rat/c5-bridge.sh ]; then
      echo "c5:$dev"; return
    fi
  done
  local ifc
  ifc="$(tr_find_adapter 2>/dev/null)"
  [ -n "$ifc" ] && { echo "wifi:$ifc"; return; }
  echo "none:"
}

do_scan() {
  local src; src="$(scan_source)"
  local kind="${src%%:*}" arg="${src#*:}"
  local now; now="$(date +%s)"
  local seen=0 flagged=0

  echo "=== Sightings scan — $(date '+%Y-%m-%d %H:%M:%S') ==="
  if [ "$kind" = "none" ]; then
    echo "No scanner available (no C5 dongle, no WiFi adapter)."; return 1
  fi
  echo "Scanner: $kind ($arg)"
  echo ""

  # Collect this scan's sightings as "mac|ssid|band" lines.
  local tmp="/tmp/tr_sightings_scan.txt"; : > "$tmp"
  if [ "$kind" = "c5" ]; then
    # Drive the C5 firmware over serial for a dual-band scan (bridge formats JSON).
    /opt/tunnel-rat/c5-bridge.sh scan_all 2>/dev/null \
      | grep -oE '"bssid":"[^"]*"[^}]*"ssid":"[^"]*"' \
      | sed -E 's/.*"bssid":"([^"]*)".*"ssid":"([^"]*)".*/\1|\2|dual/' >> "$tmp"
  else
    # NanoPi WiFi scan via nmcli (quick, no monitor mode needed).
    nmcli -t -f BSSID,SSID,CHAN device wifi list --rescan yes 2>/dev/null \
      | sed -E 's/\\:/§/g' \
      | awk -F: '{mac=$1; ssid=$2; print tolower(mac)"|"ssid"|wifi"}' \
      | sed 's/§/:/g' >> "$tmp"
  fi

  # Update the DB for each sighting.
  while IFS='|' read -r mac ssid band; do
    [ -z "$mac" ] && continue
    seen=$((seen+1))
    if is_infra "$ssid" "$mac"; then continue; fi   # ignore stationary infra
    local line count first last name
    line="$(grep -i "^$mac|" "$DB" 2>/dev/null | head -1)"
    if [ -n "$line" ]; then
      count="$(echo "$line" | cut -d'|' -f2)"; first="$(echo "$line" | cut -d'|' -f3)"
      count=$((count+1)); last="$now"
      name="$(echo "$line" | cut -d'|' -f5)"; [ -z "$name" ] && name="$ssid"
      grep -iv "^$mac|" "$DB" > "$DB.tmp"; mv "$DB.tmp" "$DB"
      echo "$mac|$count|$first|$last|$name|$band" >> "$DB"
      # Flag: seen before across a time gap of > 10 min = reappeared = suspicious.
      if [ $((last - first)) -gt 600 ] && [ "$count" -ge 2 ]; then
        echo "  ⚠ REAPPEARED x$count: $mac ${name:+($name)} — first seen $(date -d @$first '+%H:%M' 2>/dev/null)"
        flagged=$((flagged+1))
      fi
    else
      echo "$mac|1|$now|$now|$ssid|$band" >> "$DB"
    fi
  done < "$tmp"

  echo ""
  echo "Saw $seen signals this scan. $flagged reappearing device(s) flagged."
  echo "Run several scans over time / as you move — persistent reappearance = possible tracker."
}

report() {
  echo "=== Most-seen signals (infrastructure already excluded) ==="
  if [ ! -s "$DB" ]; then echo "  No sightings yet — run a scan."; return; fi
  sort -t'|' -k2 -nr "$DB" | head -25 | while IFS='|' read -r mac count first last name band; do
    printf "  x%-4s %s  %s  [%s]\n" "$count" "$mac" "${name:-?}" "$band"
  done
}

trackers() {
  echo "=== Possible trackers (reappeared across a time gap) ==="
  if [ ! -s "$DB" ]; then echo "  No sightings yet — run a scan."; return; fi
  local any=0
  sort -t'|' -k2 -nr "$DB" | while IFS='|' read -r mac count first last name band; do
    if [ "$count" -ge 2 ] && [ $((last - first)) -gt 600 ]; then
      printf "  ⚠ x%-3s %s  %s  first %s  last %s\n" "$count" "$mac" "${name:-?}" \
        "$(date -d @$first '+%m-%d %H:%M' 2>/dev/null)" "$(date -d @$last '+%m-%d %H:%M' 2>/dev/null)"
      any=1
    fi
  done
  echo ""
  echo "A device here has been seen MORE THAN ONCE across time. If it follows you"
  echo "between locations too, treat it as a likely tracker."
}

case "${1:-scan}" in
  scan)     do_scan ;;
  report)   report ;;
  trackers) trackers ;;
  reset)    : > "$DB"; echo "Sightings history wiped." ;;
  *) echo "Usage: sightings-tracker.sh {scan|report|trackers|reset}" ;;
esac
