#!/usr/bin/env bash
# Tunnel R.A.T. - OSINT toolkit installer (CardputerZero). Run once:
#   sudo bash /opt/tunnel-rat/tr-osint-install-cardputerzero.sh
# apt tools + pipx tools (theHarvester/sherlock/holehe aren't in trixie apt).
set -u
[ "$(id -u)" = 0 ] || { echo "run with sudo"; exit 1; }
log(){ printf '\n\033[36m[*] %s\033[0m\n' "$*"; }; ok(){ printf '\033[32m[ok]\033[0m %s\n' "$*"; }; warn(){ printf '\033[33m[warn]\033[0m %s\n' "$*"; }

log "apt OSINT tools"
apt-get update -y >/dev/null 2>&1 || true
for p in whois dnsutils dnsrecon whatweb sslscan nmap libimage-exiftool-perl pipx python3-venv; do
  dpkg -s "$p" >/dev/null 2>&1 || DEBIAN_FRONTEND=noninteractive apt-get install -y "$p" >/dev/null 2>&1 \
    && printf '  + %s\n' "$p" || warn "$p not in apt"
done

log "pipx tools (theHarvester / sherlock / holehe)"
command -v pipx >/dev/null 2>&1 || apt-get install -y pipx >/dev/null 2>&1
export PIPX_HOME=/opt/pipx PIPX_BIN_DIR=/usr/local/bin
pipx ensurepath >/dev/null 2>&1 || true
for spec in "theHarvester" "sherlock-project" "holehe"; do
  bin="${spec%%-*}"; [ "$spec" = "sherlock-project" ] && bin="sherlock"
  if command -v "$bin" >/dev/null 2>&1; then ok "$bin present"; continue; fi
  log "pipx install $spec"
  pipx install "$spec" >/dev/null 2>&1 && ok "$bin installed" || warn "$bin via pipx failed (needs internet / build deps)"
done
ok "OSINT toolkit done - open it from the panel: WiFi tile is tools; OSINT is its own tile/section."
