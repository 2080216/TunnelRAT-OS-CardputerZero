#!/usr/bin/env bash
# Tunnel R.A.T. - SDR layer deps for the radar (Cardputer Zero). Run ON the device, once:
#   sudo bash tr-sdr-install-cardputerzero.sh
# rtl-sdr / rtl_433 / gpsd client from apt; dump1090 built from FlightAware's
# source because M5's trixie sources carry no dump1090 package at all.
set -u
ok(){ echo "[ok] $*"; } ; warn(){ echo "[warn] $*"; }
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq 2>/dev/null || true
for p in rtl-sdr rtl-433 gpsd-clients; do
  apt-get install -y -qq "$p" >/dev/null 2>&1 && ok "apt $p" || warn "apt $p failed"
done
# dump1090 (ADS-B) from source -> /usr/local/bin/dump1090-fa
if ! command -v dump1090-fa >/dev/null 2>&1 && ! command -v dump1090 >/dev/null 2>&1; then
  echo "[*] building dump1090 (FlightAware) from source, ~3 min ..."
  apt-get install -y -qq build-essential git pkg-config librtlsdr-dev libusb-1.0-0-dev libncurses-dev >/dev/null 2>&1 || warn "dump1090 build deps failed"
  rm -rf /tmp/dump1090
  if git clone -q --depth 1 https://github.com/flightaware/dump1090.git /tmp/dump1090 2>/dev/null \
     && (cd /tmp/dump1090 && make -j2 BLADERF=no HACKRF=no LIMESDR=no PLUTOSDR=no >/dev/null 2>&1) \
     && [ -x /tmp/dump1090/dump1090 ]; then
    install -m0755 /tmp/dump1090/dump1090 /usr/local/bin/dump1090-fa
    ok "dump1090-fa -> /usr/local/bin/dump1090-fa"
  else
    warn "dump1090 build failed (see /tmp/dump1090) - ADS-B layer stays dark"
  fi
fi
# keep the kernel DVB driver off the dongle (rtl-sdr's own blacklist usually does this)
grep -rqs "dvb_usb_rtl28xxu" /etc/modprobe.d/ || echo "blacklist dvb_usb_rtl28xxu" > /etc/modprobe.d/tunnel-rat-rtlsdr.conf
echo
echo "[done] radar SDR deps:"
for c in rtl_test rtl_433 rtl_power gpspipe dump1090-fa; do command -v "$c" >/dev/null 2>&1 && echo "   $c: ok" || echo "   $c: MISSING"; done
echo "   dongle: $(lsusb 2>/dev/null | grep -i -c 'rtl28\|0bda:28' ) RTL device(s) plugged in"
