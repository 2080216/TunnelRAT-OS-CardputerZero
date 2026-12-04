#!/usr/bin/env bash
# Tunnel R.A.T. — CardputerZero self-test. Checks tools, dongles and services.
GRN='\033[1;32m'; RED='\033[1;31m'; YLW='\033[1;33m'; RST='\033[0m'
# no color when piped (TUI/dashboard capture it) or NO_COLOR is set
if [ -n "${NO_COLOR:-}" ] || [ ! -t 1 ]; then GRN=''; RED=''; YLW=''; RST=''; fi
ok(){ printf "  ${GRN}PASS${RST}  %s\n" "$1"; }
no(){ printf "  ${RED}FAIL${RST}  %s\n" "$1"; }
wn(){ printf "  ${YLW}----${RST}  %s\n" "$1"; }
have(){ command -v "$1" >/dev/null 2>&1; }
echo "Tunnel R.A.T. — CardputerZero self-test"
echo "---------------------------------------"
echo "Tools:"
for t in nmap tcpdump tshark bluetoothctl rtl_test rtl_fm rtl_power hackrf_info \
         kismet gpspipe aircrack-ng hcxdumptool iw pw-play; do
  if have "$t"; then ok "$t"; else no "$t (not installed)"; fi
done
echo "SDR dongle:"
if have rtl_test && timeout 4 rtl_test -t >/dev/null 2>&1; then ok "RTL-SDR responds"
else wn "no RTL-SDR seen (plug the Nano v3 in; blacklist takes a reboot)"; fi
echo "Audio (speaker):"
if have pw-play; then ok "pw-play present (PipeWire -> ES8389)"; else no "pw-play missing"; fi
echo "Capture helper:"
if [ -x /opt/tunnel-rat/tr-capture.sh ] && \
   sudo -n /opt/tunnel-rat/tr-capture.sh 2>&1 | grep -q 'bad mode'; then
  ok "tr-capture.sh + passwordless sudo rule"
else wn "capture helper/sudo rule missing (re-run installer)"; fi
echo "Services:"
for s in tunnel-rat-dashboard bluetooth; do
  st=$(systemctl is-active "$s" 2>/dev/null)
  if [ "$st" = active ]; then ok "$s ($st)"; else wn "$s ($st)"; fi
done
echo "WiFi interfaces:"
ls /sys/class/net 2>/dev/null | grep -E '^wlan' | sed 's/^/  /' || wn "no wlan interface"
echo "Memory / swap:"
free -h | awk 'NR==1 || /Mem|Swap/ {print "  "$0}'
echo "---------------------------------------"
echo "done."
