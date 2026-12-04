#!/usr/bin/env bash
# =============================================================================
#  Tunnel R.A.T. - HUB toolset (CardputerZero)
#  Installs "everything the NanoPi has" that the ported hub dashboard calls, so
#  the HDMI analysis dashboard's buttons actually work. Each package is tried on
#  its own - a miss just means that one dashboard button reports "not installed".
#  Heavy (ClamAV/Suricata pull ~hundreds of MB); run it once, with a good uplink.
#  Run:  sudo bash /opt/tunnel-rat/tr-hub-install-cardputerzero.sh
# =============================================================================
set -u
[ "$(id -u)" = 0 ] || { echo "run with sudo"; exit 1; }
INSTALL=/opt/tunnel-rat
log(){ printf '\n\033[36m[*] %s\033[0m\n' "$*"; }
ok(){ printf '\033[32m[ok]\033[0m %s\n' "$*"; }
warn(){ printf '\033[33m[warn]\033[0m %s\n' "$*"; }

log "refreshing apt"
apt-get update -y >/dev/null 2>&1 || warn "apt update had errors (continuing)"
echo 'wireshark-common wireshark-common/install-setuid boolean true' | debconf-set-selections 2>/dev/null || true

# dashboard runtime + the NanoPi 'core' recon/analysis toolset (trixie names)
PKGS="
python3-flask python3-psutil python3-netifaces gpsd gpsd-clients jq
net-tools iproute2 iptables nftables netcat-openbsd dnsutils traceroute whois
tcpdump tshark nmap arp-scan netdiscover dsniff ettercap-text-only
suricata clamav fail2ban auditd hashcat yara aircrack-ng
whatweb wafw00f nikto exiftool sslscan
rtl-sdr rtl-433 hackrf soapysdr-tools soapysdr-module-hackrf
python3-serial python3-websockets chrony bluez hcxtools hcxdumptool
"
installed=0; missing=""
for p in $PKGS; do
  if dpkg -s "$p" >/dev/null 2>&1; then installed=$((installed+1)); continue; fi
  if DEBIAN_FRONTEND=noninteractive apt-get install -y "$p" >/dev/null 2>&1; then
    installed=$((installed+1)); printf '  + %s\n' "$p"
  else missing="$missing $p"; fi
done
ok "apt toolset: $installed packages present"
[ -n "$missing" ] && warn "not found in apt (dashboard hides these):$missing"

# ClamAV: scan-on-demand only - the daemon keeps ~800 MB resident (OOMs small Pis)
systemctl disable --now clamav-daemon.socket clamav-daemon.service >/dev/null 2>&1 || true
f=/etc/clamav/freshclam.conf
[ -f "$f" ] && { grep -q '^TestDatabases' "$f" && sed -i 's/^TestDatabases.*/TestDatabases no/' "$f" || echo 'TestDatabases no' >> "$f"; }
mkdir -p /var/log/clamav && chown clamav:clamav /var/log/clamav 2>/dev/null || true
( systemctl stop clamav-freshclam 2>/dev/null; freshclam >/dev/null 2>&1; systemctl start clamav-freshclam 2>/dev/null ) &
# non-root tcpdump capture (dashboard CLI)
setcap cap_net_raw,cap_net_admin+eip /usr/bin/tcpdump 2>/dev/null || true

# bettercap: apt, else skip (Go build is slow on the CM0 - do it by hand if wanted)
if ! command -v bettercap >/dev/null 2>&1; then
  DEBIAN_FRONTEND=noninteractive apt-get install -y bettercap >/dev/null 2>&1 \
    && ok "bettercap installed" || warn "bettercap not in apt (MITM tab will show it missing)"
fi

# pipx extras the NanoPi adds (optional, bigger). Skip on --no-pipx.
if [ "${1:-}" != "--no-pipx" ] && command -v pipx >/dev/null 2>&1 || apt-get install -y pipx >/dev/null 2>&1; then
  export PIPX_HOME=/opt/pipx PIPX_BIN_DIR=/usr/local/bin
  for tool in mitmproxy theHarvester; do
    command -v "$tool" >/dev/null 2>&1 || { log "pipx $tool"; pipx install "$tool" >/dev/null 2>&1 && ok "$tool" || warn "$tool via pipx failed"; }
  done
fi

ok "HUB toolset done. Start/boot the dashboard:  sudo systemctl enable --now tunnel-rat-hub"
echo "   HDMI mode opens it automatically (http://localhost:8088)."
