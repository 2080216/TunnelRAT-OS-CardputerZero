#!/usr/bin/env bash
# =============================================================================
#  TUNNEL R.A.T. OS  —  CardputerZero Edition  (Remote Access Terminal)
#  Device : M5Stack CardputerZero  (Raspberry Pi CM0 / BCM2837, 512MB, aarch64)
#  Base   : the STOCK M5 CardputerZero image (Debian 13 "trixie" + M5's LCD,
#           keyboard, audio and IR drivers).  Nothing is reflashed — this
#           installer turns that image INTO Tunnel R.A.T. OS:
#
#             power on -> rat splash -> STATUS SCREEN (IPs · dashboard URL ·
#             GPS · battery) -> Enter = menu, r = radar, q = shell
#
#           M5's APPLaunch launcher is kept on disk and reachable from
#           System > M5 launcher, but it no longer owns the screen.
#  Author : cyberchuck01   ·   Repo: github.com/CyberChuck01/Tunnel-R.A.T.
# -----------------------------------------------------------------------------
#  Same DNA as the NanoPi hub and the uConsole build: Debian 13 underneath,
#  the dashboard as a systemd service on :8080 (NanoPi-style 3-column UI),
#  the same tool stack (sized for 512MB), captures that sync back to the hub.
#
#  This is the MATCHED INSTALLER half of the restore pair:
#     tunnel-rat-os-install-cardputerzero.sh   (this file)
#     dashboard-cardputerzero.py               (web UI)
#  plus the on-device pieces that ship beside it:
#     tunnelrat-tui-cardputerzero.py   LCD menu
#     tr-status-cardputerzero.py       boot status screen
#     tr-os-session-cardputerzero.sh   tty1 session loop
#     tr-splash-cardputerzero.py       framebuffer splash
#     tr-radar / tr-comms / tr-voice / tr-nfc / tr-media / tr-ir engines, art/
#  Run from a fresh flash of the stock M5 image; idempotent — re-run any time.
#  When the install is verified, tunnel-rat-os-mkimage-cardputerzero.sh turns
#  the SD into a flashable release .img.xz.
# -----------------------------------------------------------------------------
#  LEGAL: For authorized security testing, research and education ONLY, on
#  networks and devices you own or have explicit written permission to test.
#  You are solely responsible for complying with all applicable laws.
# =============================================================================
set -Eeuo pipefail

# -----------------------------------------------------------------------------
#  Appearance
# -----------------------------------------------------------------------------
GRN='\033[1;32m'; CYN='\033[1;36m'; YLW='\033[1;33m'; RED='\033[1;31m'; DIM='\033[2m'; RST='\033[0m'
log()   { echo -e "${GRN}[+]${RST} $*"; }
info()  { echo -e "${CYN}[*]${RST} $*"; }
warn()  { echo -e "${YLW}[!]${RST} $*"; }
err()   { echo -e "${RED}[x]${RST} $*" >&2; }
step()  { echo -e "\n${CYN}==== $* ====${RST}"; }

banner() {
cat <<'EOF'
   _______                     _  ___  ___ _____
  |__   __|_  _ _ __  _ _  ___| || _ \/ _ \_   _|   TUNNEL R.A.T.
     | | || | ' \| ' \/ -_) || |   / (_) || |       OS · CardputerZero Edition
     |_|\_,_|_||_|_||_\___|_||_|_|_\\___/ |_|        Raspberry Pi CM0 · cyberchuck01
EOF
}

# -----------------------------------------------------------------------------
#  Defaults / config
# -----------------------------------------------------------------------------
INSTALL_DIR="/opt/tunnel-rat"
DEVICE_NAME="cardputerzero"
REPO_URL="https://github.com/CyberChuck01/Tunnel-R.A.T.git"   # your existing repo
AP_IFACE="wlan0"          # onboard CM0 WiFi -> Tunnel R.A.T. access point
UPLINK_IFACE="wlan1"      # optional USB WiFi adapter -> uplink / monitor mode
AP_SSID="tunnel-rat"
AP_PSK="tunnelrat"        # CHANGE THIS after first boot
AP_ADDR="192.168.50.1"
DASH_PORT="8080"
TIER="full"               # starter | full
ENABLE_HEAVY_IDS="no"     # auto-start Suricata/Zeek? off by default on 512MB
WITH_TUI="yes"            # install local-screen TUI + autostart on the LCD
NEW_HOSTNAME="tunnelrat-cz"   # shows up as tunnelrat-cz.local (mDNS); the NanoPi keeps its own name
BOOT_TARGET="status"      # status | menu | radar  — what the LCD shows after the splash
OS_TAKEOVER="yes"         # make Tunnel R.A.T. the boot target (demotes M5 APPLaunch)
REAL_USER="${SUDO_USER:-${USER}}"

usage() {
  cat <<USG
Tunnel R.A.T. — CardputerZero installer

  sudo ./tunnel-rat-install-cardputerzero.sh [options]

  --tier starter|full     starter = core offense/defense only (light on RAM)
                          full    = every section + tool (default)
  --repo URL              your Tunnel-R.A.T. git repo to pull scripts/caplets from
  --enable-heavy-ids      auto-start Suricata/Zeek (NOT advised on 512MB)
  --no-tui                skip the built-in-screen TUI + console autostart
  --hostname NAME         device hostname       (default: ${NEW_HOSTNAME})
  --boot-target T         status|menu|radar     (default: ${BOOT_TARGET})
  --no-os                 install everything but leave M5's launcher as the boot target
  --ssid NAME             AP SSID            (default: ${AP_SSID})
  --psk  PASS             AP passphrase      (default: ${AP_PSK})
  --port N                dashboard port     (default: ${DASH_PORT})
  -h, --help              this help
USG
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --tier) TIER="${2:-full}"; shift 2;;
    --repo) REPO_URL="${2}"; shift 2;;
    --enable-heavy-ids) ENABLE_HEAVY_IDS="yes"; shift;;
    --no-tui) WITH_TUI="no"; shift;;
    --hostname) NEW_HOSTNAME="${2}"; shift 2;;
    --boot-target) BOOT_TARGET="${2:-status}"; shift 2;;
    --no-os) OS_TAKEOVER="no"; shift;;
    --ssid) AP_SSID="${2}"; shift 2;;
    --psk) AP_PSK="${2}"; shift 2;;
    --port) DASH_PORT="${2}"; shift 2;;
    -h|--help) usage; exit 0;;
    *) err "unknown option: $1"; usage; exit 1;;
  esac
done

trap 'err "Install failed on line $LINENO. The script is idempotent — fix and re-run."' ERR

# -----------------------------------------------------------------------------
#  Pre-flight
# -----------------------------------------------------------------------------
banner
echo -e "${DIM}  tier=${TIER}  ap=${AP_SSID}@${AP_IFACE} (${AP_ADDR})  dashboard=:${DASH_PORT}  host=${NEW_HOSTNAME}  boot=${BOOT_TARGET}${RST}\n"

if [[ "$(id -u)" -ne 0 ]]; then err "Run as root:  sudo $0"; exit 1; fi

ARCH="$(dpkg --print-architecture 2>/dev/null || uname -m)"
info "Architecture: ${ARCH}"
if ! command -v apt-get >/dev/null 2>&1; then
  err "This installer targets Raspberry Pi OS / Debian (apt). Aborting."
  exit 1
fi
if grep -qiE 'raspberry pi|raspbian|debian' /etc/os-release 2>/dev/null; then
  log "Debian-family OS detected — good."
else
  warn "Could not confirm a Debian-family OS; continuing anyway."
fi
if grep -qiE 'BCM2837|BCM2710|Raspberry Pi|CM0' /proc/cpuinfo /proc/device-tree/model 2>/dev/null; then
  log "Broadcom/Pi-class SoC detected (expected for CardputerZero)."
else
  warn "SoC does not look like a Pi CM0 — this script is tuned for the CardputerZero."
fi

export DEBIAN_FRONTEND=noninteractive
APT="apt-get -y -o Dpkg::Options::=--force-confnew"

# Install a list of packages, tolerating individual misses (keeps install going)
apt_try() {
  local pkgs=("$@") p
  for p in "${pkgs[@]}"; do
    if $APT install "$p" >/dev/null 2>&1; then
      echo -e "    ${GRN}✓${RST} $p"
    else
      echo -e "    ${YLW}•${RST} $p ${DIM}(skipped / not in repo)${RST}"
    fi
  done
}
pipx_try() {
  local tool="$1"
  sudo -u "$REAL_USER" bash -lc "pipx install '$tool'" >/dev/null 2>&1 \
    && echo -e "    ${GRN}✓${RST} $tool (pipx)" \
    || echo -e "    ${YLW}•${RST} $tool ${DIM}(pipx skipped)${RST}"
}

# =============================================================================
step "1/14  System update + base toolchain"
# =============================================================================
$APT update
$APT full-upgrade || warn "full-upgrade had issues; continuing"
apt_try git curl wget ca-certificates gnupg lsb-release build-essential pkg-config \
        python3 python3-pip python3-venv python3-dev pipx \
        htop tmux jq unzip rfkill iproute2 iw usbutils net-tools \
        iptables conntrack libpcap-dev \
        avahi-daemon network-manager console-setup kbd fbset fonts-dejavu-core gnupg2
sudo -u "$REAL_USER" bash -lc 'pipx ensurepath' >/dev/null 2>&1 || true

# =============================================================================
step "2/14  512MB RAM mitigation (zram + swap)  —  CardputerZero only"
# =============================================================================
# The NanoPi has more headroom; the CM0 has 512MB, so we add compressed RAM
# swap (zram) plus a modest SD swapfile and tune swappiness. Without this the
# heavier tools OOM. This is the one real platform adaptation vs the NanoPi.
apt_try zram-tools
if [[ -d /etc/default ]]; then
  cat >/etc/default/zramswap <<'ZRAM'
# Tunnel R.A.T. CardputerZero — compress ~50% of RAM into zram swap
ALGO=zstd
PERCENT=50
PRIORITY=100
ZRAM
  systemctl enable --now zramswap 2>/dev/null || systemctl restart zramswap 2>/dev/null || true
fi
# The stock CardputerZero image already initializes zram, so reconfiguring it
# fails ("Can't change disksize for initialized device"). Add a real SD
# swapfile for headroom instead — with only ~352MB usable RAM the heavy apt
# steps will OOM and hard-reset the board without it.
SWAPFILE=/swapfile; SWAP_MB=2048
if ! swapon --show=NAME --noheadings 2>/dev/null | grep -qx "$SWAPFILE"; then
  if [[ ! -f "$SWAPFILE" ]]; then
    info "Creating ${SWAP_MB}MB swapfile on the SD (one-time)…"
    dd if=/dev/zero of="$SWAPFILE" bs=1M count="$SWAP_MB" status=none 2>/dev/null || \
      fallocate -l "${SWAP_MB}M" "$SWAPFILE"
    chmod 600 "$SWAPFILE"; mkswap "$SWAPFILE" >/dev/null 2>&1 || true
  fi
  swapon "$SWAPFILE" 2>/dev/null || true
fi
grep -q "^${SWAPFILE} " /etc/fstab 2>/dev/null || echo "${SWAPFILE} none swap sw 0 0" >>/etc/fstab
sysctl -w vm.swappiness=60 >/dev/null 2>&1 || true
grep -q '^vm.swappiness' /etc/sysctl.conf 2>/dev/null || echo 'vm.swappiness=60' >>/etc/sysctl.conf
free -h | awk 'NR<=3'
log "RAM headroom: ${SWAP_MB}MB SD swapfile active (zram left as the stock image set it)."

# =============================================================================
step "3/14  Project structure  (${INSTALL_DIR})"
# =============================================================================
mkdir -p "$INSTALL_DIR"/{scripts,web,config,logs,venv}
mkdir -p "$INSTALL_DIR"/captures/{bettercap,tcpdump,kismet,wifi,bluetooth,sdr,adsb,suricata,sighting}
chown -R "$REAL_USER":"$REAL_USER" "$INSTALL_DIR"
log "Created ${INSTALL_DIR} with per-tool capture subdirs."

# =============================================================================
step "4/14  OFFENSIVE section  (standard Debian/Kali packages)"
# =============================================================================
apt_try nmap tcpdump tshark arp-scan dnsutils whois netcat-openbsd macchanger
# Bettercap: prefer apt, fall back to golang build (as on the NanoPi)
if ! command -v bettercap >/dev/null 2>&1; then
  if ! $APT install bettercap >/dev/null 2>&1; then
    warn "bettercap not in apt — building via golang (slow on the CM0)"
    apt_try golang
    if command -v go >/dev/null 2>&1; then
      sudo -u "$REAL_USER" bash -lc 'GOBIN=$HOME/go/bin go install github.com/bettercap/bettercap@latest' >/dev/null 2>&1 \
        && install -m0755 "/home/$REAL_USER/go/bin/bettercap" /usr/local/bin/bettercap 2>/dev/null \
        && log "bettercap built" || warn "bettercap build skipped"
    fi
  fi
fi
pipx_try mitmproxy

# =============================================================================
step "5/14  DEFENSIVE section"
# =============================================================================
apt_try suricata clamav clamav-daemon fail2ban zeek
# On 512MB these are installed but NOT auto-started unless you opt in.
for svc in suricata zeek clamav-daemon clamav-freshclam; do
  systemctl disable "$svc" >/dev/null 2>&1 || true
  systemctl stop "$svc"    >/dev/null 2>&1 || true
done
if [[ "$ENABLE_HEAVY_IDS" == "yes" ]]; then
  warn "Enabling heavy IDS daemons on 512MB — expect heavy swap use."
  systemctl enable --now suricata >/dev/null 2>&1 || true
else
  info "Suricata/Zeek installed but stopped — start on demand from the dashboard."
fi

# =============================================================================
step "6/14  BLUETOOTH section"
# =============================================================================
apt_try bluez bluez-tools libbluetooth-dev bluetooth
systemctl enable --now bluetooth >/dev/null 2>&1 || true

# =============================================================================
step "7/14  SDR section  (NooElec NESDR / H4M PortaPack over USB)"
# =============================================================================
apt_try rtl-sdr librtlsdr-dev sox hackrf libhackrf-dev alsa-utils
if ! $APT install dump1090-fa >/dev/null 2>&1; then apt_try dump1090-mutability; fi
echo -e "blacklist dvb_usb_rtl28xxu\nblacklist rtl2832\nblacklist rtl2830" >/etc/modprobe.d/tunnel-rat-sdr.conf

# =============================================================================
step "8/14  WARDRIVING section"
# =============================================================================
# --- Kismet APT repo: Kismet isn't in Debian trixie's base repos, so add
#     Kismet's own per-codename repo. If it doesn't carry this release, drop
#     the repo cleanly so the rest of apt keeps working (kismet just skips).
CODENAME="$( . /etc/os-release 2>/dev/null; echo "${VERSION_CODENAME:-}" )"
[[ -z "$CODENAME" ]] && CODENAME="$(lsb_release -cs 2>/dev/null || echo bookworm)"
if ! command -v kismet >/dev/null 2>&1 && [[ ! -f /usr/share/keyrings/kismet-archive-keyring.gpg ]]; then
  info "Adding Kismet APT repo for '${CODENAME}'…"
  if wget -q -O- https://www.kismetwireless.net/repos/kismet-release.gpg.key 2>/dev/null \
       | gpg --dearmor 2>/dev/null >/usr/share/keyrings/kismet-archive-keyring.gpg; then
    echo "deb [signed-by=/usr/share/keyrings/kismet-archive-keyring.gpg] https://www.kismetwireless.net/repos/apt/release/${CODENAME} ${CODENAME} main" \
      >/etc/apt/sources.list.d/kismet.list
    UPDOUT="$($APT update 2>&1 || true)"
    if echo "$UPDOUT" | grep -qiE 'kismetwireless\.net.*(404| Err| Failed|Unable|not found)'; then
      warn "Kismet repo has no '${CODENAME}' release — removing it; kismet will be skipped."
      rm -f /etc/apt/sources.list.d/kismet.list /usr/share/keyrings/kismet-archive-keyring.gpg
      $APT update >/dev/null 2>&1 || true
    else
      log "Kismet APT repo added (${CODENAME})."
    fi
  else
    warn "Couldn't fetch the Kismet repo key (offline?) — kismet may be skipped."
  fi
fi
apt_try kismet gpsd gpsd-clients aircrack-ng hcxdumptool hcxtools wifite reaver bully mdk4
usermod -aG dialout,plugdev "$REAL_USER" 2>/dev/null || true
getent group kismet >/dev/null && usermod -aG kismet "$REAL_USER" 2>/dev/null || true

# =============================================================================
step "9/14  OSINT"
# =============================================================================
pipx_try theHarvester
apt_try dnsrecon dnsenum

# =============================================================================
step "10/14  Pull YOUR feature scripts + caplets from the Tunnel-R.A.T. repo"
# =============================================================================
# Rather than re-author the offensive feature scripts, we clone your existing
# open-source repo so the CardputerZero runs the identical scripts/caplets as
# the NanoPi. If the repo isn't reachable, the dashboard still runs; the
# scripts/ dir just starts empty and you can scp them over from your PC folder.
if git clone --depth=1 "$REPO_URL" "$INSTALL_DIR/repo" >/dev/null 2>&1; then
  for d in scripts caplets payloads config; do
    if [[ -d "$INSTALL_DIR/repo/$d" ]]; then
      cp -rn "$INSTALL_DIR/repo/$d/." "$INSTALL_DIR/$d/" 2>/dev/null || true
    fi
  done
  find "$INSTALL_DIR/scripts" -name '*.sh' -exec chmod +x {} \; 2>/dev/null || true
  chown -R "$REAL_USER":"$REAL_USER" "$INSTALL_DIR"
  log "Pulled feature scripts/caplets from your repo into ${INSTALL_DIR}."
else
  warn "Repo not reachable. ${INSTALL_DIR}/scripts is empty — scp your scripts"
  warn "from C:\\Users\\cgese\\Downloads\\TRfull\\TrNanopi, or re-run with --repo."
fi

# =============================================================================
step "11/14  Tunnel R.A.T. access point  (${AP_SSID} on ${AP_IFACE})"
# =============================================================================
apt_try hostapd dnsmasq
systemctl unmask hostapd 2>/dev/null || true
cat >/etc/hostapd/hostapd.conf <<HAP
interface=${AP_IFACE}
driver=nl80211
ssid=${AP_SSID}
hw_mode=g
channel=6
wmm_enabled=1
auth_algs=1
wpa=2
wpa_key_mgmt=WPA-PSK
rsn_pairwise=CCMP
wpa_passphrase=${AP_PSK}
HAP
sed -i 's|^#\?DAEMON_CONF=.*|DAEMON_CONF="/etc/hostapd/hostapd.conf"|' /etc/default/hostapd 2>/dev/null || true

# static IP on the AP interface + DHCP via dnsmasq (matches NanoPi 192.168.50.1)
cat >/etc/dnsmasq.d/tunnel-rat.conf <<DNS
interface=${AP_IFACE}
dhcp-range=192.168.50.50,192.168.50.150,255.255.255.0,12h
address=/tunnel-rat.local/${AP_ADDR}
DNS
cat >/etc/systemd/system/tunnel-rat-ap.service <<APsvc
[Unit]
Description=Tunnel R.A.T. AP address (${AP_IFACE})
Wants=network.target
Before=hostapd.service
[Service]
Type=oneshot
ExecStart=/sbin/ip addr add ${AP_ADDR}/24 dev ${AP_IFACE}
ExecStop=/sbin/ip addr del ${AP_ADDR}/24 dev ${AP_IFACE}
RemainAfterExit=yes
[Install]
WantedBy=multi-user.target
APsvc
systemctl daemon-reload
systemctl enable tunnel-rat-ap.service >/dev/null 2>&1 || true
info "AP configured. Enable it with:  systemctl enable --now tunnel-rat-ap hostapd dnsmasq"
warn "Change the AP passphrase in /etc/hostapd/hostapd.conf before real use."

# =============================================================================
step "12/14  Dashboard service  (Flask on :${DASH_PORT})"
# =============================================================================
python3 -m venv "$INSTALL_DIR/venv"
"$INSTALL_DIR/venv/bin/pip" install --quiet --upgrade pip flask psutil 2>/dev/null || \
  warn "pip install into venv had issues (check network)."
# the matched dashboard file ships beside this installer
if [[ -f "$(dirname "$0")/dashboard-${DEVICE_NAME}.py" ]]; then
  install -m0644 "$(dirname "$0")/dashboard-${DEVICE_NAME}.py" "$INSTALL_DIR/web/dashboard-${DEVICE_NAME}.py"
  log "Installed dashboard-${DEVICE_NAME}.py"
else
  warn "dashboard-${DEVICE_NAME}.py not found next to the installer — copy it into ${INSTALL_DIR}/web/ manually."
fi
cat >/etc/systemd/system/tunnel-rat-dashboard.service <<DSVC
[Unit]
Description=Tunnel R.A.T. Dashboard (CardputerZero)
After=network.target
[Service]
Type=simple
User=root
Environment=TR_PORT=${DASH_PORT}
Environment=TR_INSTALL_DIR=${INSTALL_DIR}
Environment=TR_DEVICE=${DEVICE_NAME}
ExecStart=${INSTALL_DIR}/venv/bin/python ${INSTALL_DIR}/web/dashboard-${DEVICE_NAME}.py
Restart=on-failure
RestartSec=3
[Install]
WantedBy=multi-user.target
DSVC
systemctl daemon-reload
systemctl enable tunnel-rat-dashboard.service >/dev/null 2>&1 || true
info "Dashboard service installed. Start with:  systemctl start tunnel-rat-dashboard"

# login banner / MOTD  (red to match the brand)
cat >/etc/update-motd.d/00-tunnel-rat <<'MOTD'
#!/bin/sh
printf '\033[1;31m'
cat <<'ART'
   _______                     _  ___  ___ _____
  |__   __|_  _ _ __  _ _  ___| || _ \/ _ \_   _|   TUNNEL R.A.T.
     | | || | ' \| ' \/ -_) || |   / (_) || |       CardputerZero Edition
     |_|\_,_|_||_|_||_\___|_||_|_|_\\___/ |_|        cyberchuck01
ART
printf '\033[0m'
MOTD
chmod +x /etc/update-motd.d/00-tunnel-rat 2>/dev/null || true

# =============================================================================
step "13/14  Theme art, LCD splash/wallpaper + local screen UI"
# =============================================================================
# --- fbi: framebuffer image viewer for the boot splash / wallpaper ---
apt_try fbi

# --- theme art (red + green: splash, wallpaper, emblems) ---
# Ships beside this installer (same folder, or an ./art subfolder).
mkdir -p "$INSTALL_DIR/web/themes"
SRCDIR="$(dirname "$0")"
for f in tr-splash-red-${DEVICE_NAME}.png tr-wall-red-${DEVICE_NAME}.png \
         tr-splash-green-${DEVICE_NAME}.png tr-wall-green-${DEVICE_NAME}.png \
         tr-emblem-red.png tr-emblem-green.png tr-icon-rat.png \
         tr-bg-red-${DEVICE_NAME}.jpg tr-bg-green-${DEVICE_NAME}.jpg \
         tr-bg-amber-${DEVICE_NAME}.jpg tr-bg-ice-${DEVICE_NAME}.jpg tr-bg-mono-${DEVICE_NAME}.jpg; do
  for cand in "$SRCDIR/$f" "$SRCDIR/art/$f"; do
    [[ -f "$cand" ]] && install -m0644 "$cand" "$INSTALL_DIR/web/themes/$f" && break
  done
done
if ls "$INSTALL_DIR/web/themes/"*.png >/dev/null 2>&1; then
  log "Installed theme art into web/themes/ (splash/wall/emblem + NanoPi-style dashboard backgrounds)."
else
  warn "No theme art found next to the installer — splash/wallpaper will be skipped."
  warn "Copy the tr-*.png files into ${INSTALL_DIR}/web/themes/ to enable them."
fi
echo "red" > "$INSTALL_DIR/config/theme"
chown -R "$REAL_USER":"$REAL_USER" "$INSTALL_DIR/web" "$INSTALL_DIR/config"

# --- theme switch script: updates the active splash/wallpaper + records theme.
#     Called by the dashboard Themes tab and the TUI. red|green have art;
#     any web-only theme keeps the red LCD art.
cat >"$INSTALL_DIR/scripts/set-theme-${DEVICE_NAME}.sh" <<EOS
#!/usr/bin/env bash
set -euo pipefail
T="\${1:-red}"; case "\$T" in red|green) ;; *) T=red;; esac
TH="${INSTALL_DIR}/web/themes"
[[ -f "\$TH/tr-splash-\$T-${DEVICE_NAME}.png" ]] && ln -sf "\$TH/tr-splash-\$T-${DEVICE_NAME}.png" "${INSTALL_DIR}/web/active-splash.png"
[[ -f "\$TH/tr-wall-\$T-${DEVICE_NAME}.png" ]]   && ln -sf "\$TH/tr-wall-\$T-${DEVICE_NAME}.png"   "${INSTALL_DIR}/web/active-wall.png"
echo "\$T" > "${INSTALL_DIR}/config/theme"
EOS
chmod +x "$INSTALL_DIR/scripts/set-theme-${DEVICE_NAME}.sh"
"$INSTALL_DIR/scripts/set-theme-${DEVICE_NAME}.sh" red || true   # seed active links

# --- boot splash on the LCD console (best-effort; tune once M5 ships fb docs) ---
if [[ -e "$INSTALL_DIR/web/active-splash.png" ]]; then
  # CardputerZero's LCD framebuffer is /dev/fb_lcd (confirmed from kernel log);
  # fall back to /dev/fb0 on other boards.
  FB_DEV=/dev/fb0; [[ -e /dev/fb_lcd ]] && FB_DEV=/dev/fb_lcd
  # ship the framebuffer splash shower (reliable; fbi needs a free VT at boot)
  [[ -f "$SRCDIR/tr-splash-${DEVICE_NAME}.py" ]] && \
    install -m0755 "$SRCDIR/tr-splash-${DEVICE_NAME}.py" "$INSTALL_DIR/tr-splash-${DEVICE_NAME}.py"
  cat >/etc/systemd/system/tunnel-rat-splash.service <<SPL
[Unit]
Description=Tunnel R.A.T. boot splash (CardputerZero LCD)
DefaultDependencies=no
After=local-fs.target
Before=getty@tty1.service
[Service]
Type=oneshot
ExecStart=${INSTALL_DIR}/venv/bin/python ${INSTALL_DIR}/tr-splash-${DEVICE_NAME}.py ${INSTALL_DIR}/web/active-splash.png 6
TimeoutStartSec=20
[Install]
WantedBy=multi-user.target
SPL
  systemctl enable tunnel-rat-splash.service >/dev/null 2>&1 || true
  info "Boot splash installed on ${FB_DEV}."
fi

# --- local screen UI (TUI) ---
if [[ "$WITH_TUI" == "yes" ]]; then
  "$INSTALL_DIR/venv/bin/pip" install --quiet rich 2>/dev/null || true
  if [[ -f "$SRCDIR/tunnelrat-tui-${DEVICE_NAME}.py" ]]; then
    install -m0755 "$SRCDIR/tunnelrat-tui-${DEVICE_NAME}.py" "$INSTALL_DIR/tunnelrat-tui-${DEVICE_NAME}.py"
    log "Installed local TUI."
  else
    warn "tunnelrat-tui-${DEVICE_NAME}.py not found next to the installer — copy it into ${INSTALL_DIR}/ manually."
  fi

  # --- capture helper (runs tcpdump/btmon as root via a scoped sudoers rule) ---
  apt_try tcpdump
  cat >"$INSTALL_DIR/tr-capture.sh" <<'CAPEOF'
#!/usr/bin/env bash
set -euo pipefail
MODE="${1:-}"; ARG="${2:-}"; SECS="${3:-30}"; OUT="${4:-}"
case "$OUT" in /opt/tunnel-rat/captures/*) ;; *) echo "bad path"; exit 2;; esac
case "$SECS" in *[!0-9]*) echo "bad secs"; exit 2;; esac
mkdir -p "$(dirname "$OUT")"
case "$MODE" in
  tcpdump) timeout "$SECS" tcpdump -i "$ARG" -w "$OUT" -U 2>&1 || true ;;
  btmon)   timeout "$SECS" btmon -w "$OUT" 2>&1 || true ;;
  *) echo "bad mode"; exit 2;;
esac
chmod 0644 "$OUT" 2>/dev/null || true
echo "capture done: $OUT"
CAPEOF
  chown root:root "$INSTALL_DIR/tr-capture.sh"; chmod 755 "$INSTALL_DIR/tr-capture.sh"
  echo "${REAL_USER} ALL=(root) NOPASSWD: ${INSTALL_DIR}/tr-capture.sh" >/etc/sudoers.d/tunnel-rat-capture
  chmod 440 /etc/sudoers.d/tunnel-rat-capture
  visudo -cf /etc/sudoers.d/tunnel-rat-capture >/dev/null 2>&1 || { warn "capture sudoers rejected"; rm -f /etc/sudoers.d/tunnel-rat-capture; }
  log "Capture helper + sudoers installed."

  # --- self-test: one-shot tool/service check (System > self-test in the TUI,
  #     a button in the dashboard, or run it directly over SSH). ---
  cat >"$INSTALL_DIR/tr-selftest-${DEVICE_NAME}.sh" <<'STEOF'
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
STEOF
  chmod +x "$INSTALL_DIR/tr-selftest-${DEVICE_NAME}.sh"
  chown "$REAL_USER":"$REAL_USER" "$INSTALL_DIR/tr-selftest-${DEVICE_NAME}.sh"
  log "Self-test script installed (${INSTALL_DIR}/tr-selftest-${DEVICE_NAME}.sh)."

  # --- radar: full-color LCD radar (WiFi+BT now; sub-GHz/NFC with CC1101 cap) ---
  "$INSTALL_DIR/venv/bin/pip" install --quiet pillow numpy bleak 2>/dev/null \
    && log "Radar deps (pillow/numpy/bleak) installed." \
    || warn "Radar deps failed (pip offline?) - radar may not start."
  if [[ -f "$SRCDIR/tr-radar-${DEVICE_NAME}.py" ]]; then
    install -m0755 "$SRCDIR/tr-radar-${DEVICE_NAME}.py" "$INSTALL_DIR/tr-radar-${DEVICE_NAME}.py"
  else
    warn "tr-radar-${DEVICE_NAME}.py not found next to installer - radar menu will be inert."
  fi
  cat >"$INSTALL_DIR/tr-radar.sh" <<RADEOF
#!/usr/bin/env bash
exec ${INSTALL_DIR}/venv/bin/python ${INSTALL_DIR}/tr-radar-${DEVICE_NAME}.py "\$@"
RADEOF
  chown root:root "$INSTALL_DIR/tr-radar.sh"; chmod 755 "$INSTALL_DIR/tr-radar.sh"
  echo "${REAL_USER} ALL=(root) NOPASSWD: ${INSTALL_DIR}/tr-radar.sh" >/etc/sudoers.d/tunnel-rat-radar
  chmod 440 /etc/sudoers.d/tunnel-rat-radar
  visudo -cf /etc/sudoers.d/tunnel-rat-radar >/dev/null 2>&1 || { warn "radar sudoers rejected"; rm -f /etc/sudoers.d/tunnel-rat-radar; }
  log "Radar installed (tr-radar.sh + sudoers + deps)."

  # --- comms: encrypted contacts vault + E2E messaging (NaCl box) ---
  "$INSTALL_DIR/venv/bin/pip" install --quiet cryptography pynacl 2>/dev/null \
    && log "Comms deps (cryptography/pynacl) installed." \
    || warn "Comms deps failed (pip offline?) - Comms menu will warn until fixed."
  if [[ -f "$SRCDIR/tr-comms-${DEVICE_NAME}.py" ]]; then
    install -m0755 "$SRCDIR/tr-comms-${DEVICE_NAME}.py" "$INSTALL_DIR/tr-comms-${DEVICE_NAME}.py"
  else
    warn "tr-comms-${DEVICE_NAME}.py not found next to installer - Comms menu inert."
  fi
  install -d -o "$REAL_USER" -g "$REAL_USER" "$INSTALL_DIR/comms"
  touch "$INSTALL_DIR/comms/inbox.jsonl"
  chown "$REAL_USER":"$REAL_USER" "$INSTALL_DIR/comms/inbox.jsonl"
  log "Comms installed (vault dir + inbox, owned by ${REAL_USER})."

  # --- voice: short encrypted push-to-talk clips (reuses the Comms vault) ---
  apt-get install -y --no-install-recommends ffmpeg alsa-utils pipewire-alsa >/dev/null 2>&1 \
    && log "Voice deps (ffmpeg + alsa-utils + pipewire-alsa) installed." \
    || warn "Voice deps failed (apt offline?) - record/playback may be silent."
  if [[ -f "$SRCDIR/tr-voice-${DEVICE_NAME}.py" ]]; then
    install -m0755 "$SRCDIR/tr-voice-${DEVICE_NAME}.py" "$INSTALL_DIR/tr-voice-${DEVICE_NAME}.py"
    chown "$REAL_USER":"$REAL_USER" "$INSTALL_DIR/tr-voice-${DEVICE_NAME}.py" 2>/dev/null || true
  else
    warn "tr-voice-${DEVICE_NAME}.py not found next to installer - Voice menu inert."
  fi
  install -d -o "$REAL_USER" -g "$REAL_USER" "$INSTALL_DIR/comms"
  touch "$INSTALL_DIR/comms/voice-inbox.jsonl"
  chown "$REAL_USER":"$REAL_USER" "$INSTALL_DIR/comms/voice-inbox.jsonl"
  log "Voice installed (encrypted push-to-talk, <=10s Opus clips)."

  # --- nfc: tag read/write + tap-to-exchange-contact (PN532 / ACR122U) ---
  apt-get install -y --no-install-recommends libusb-1.0-0 >/dev/null 2>&1 || true
  "$INSTALL_DIR/venv/bin/pip" install --quiet nfcpy ndeflib pyusb >/dev/null 2>&1 \
    && log "NFC deps (nfcpy + ndeflib + pyusb) installed." \
    || warn "NFC deps failed (pip offline?) - NFC menu will warn until fixed."
  if [[ -f "$SRCDIR/tr-nfc-${DEVICE_NAME}.py" ]]; then
    install -m0755 "$SRCDIR/tr-nfc-${DEVICE_NAME}.py" "$INSTALL_DIR/tr-nfc-${DEVICE_NAME}.py"
    chown "$REAL_USER":"$REAL_USER" "$INSTALL_DIR/tr-nfc-${DEVICE_NAME}.py" 2>/dev/null || true
  else
    warn "tr-nfc-${DEVICE_NAME}.py not found next to installer - NFC menu inert."
  fi
  # the kernel grabs an ACR122U via pn533/nfc; free it so nfcpy can claim it
  cat >/etc/modprobe.d/tunnel-rat-nfc.conf <<'NFCBL'
blacklist pn533
blacklist pn533_usb
blacklist nfc
NFCBL
  # udev: let the plugdev group open the readers without root
  cat >/etc/udev/rules.d/99-tunnel-rat-nfc.rules <<'NFCUDEV'
# ACR122U
SUBSYSTEM=="usb", ATTRS{idVendor}=="072f", ATTRS{idProduct}=="2200", GROUP="plugdev", MODE="0660"
# PN532 (NXP / common USB-UART bridges)
SUBSYSTEM=="usb", ATTRS{idVendor}=="04e6", GROUP="plugdev", MODE="0660"
SUBSYSTEM=="tty", ATTRS{idVendor}=="10c4", GROUP="plugdev", MODE="0660"
SUBSYSTEM=="tty", ATTRS{idVendor}=="1a86", GROUP="plugdev", MODE="0660"
NFCUDEV
  udevadm control --reload-rules 2>/dev/null || true
  log "NFC installed (reader support; blacklist+udev applied, reboot to free an ACR122U)."

  # --- media: MP3/WAV player shared by the LCD Media menu + dashboard Media tab
  apt-get install -y --no-install-recommends mpg123 pipewire-alsa >/dev/null 2>&1 \
    && log "Media deps (mpg123 + pipewire-alsa) installed." \
    || warn "Media deps failed (apt offline?) - player may be silent."
  if [[ -f "$SRCDIR/tr-media-${DEVICE_NAME}.py" ]]; then
    install -m0755 "$SRCDIR/tr-media-${DEVICE_NAME}.py" "$INSTALL_DIR/tr-media-${DEVICE_NAME}.py"
    chown "$REAL_USER":"$REAL_USER" "$INSTALL_DIR/tr-media-${DEVICE_NAME}.py" 2>/dev/null || true
  else
    warn "tr-media-${DEVICE_NAME}.py not found next to installer - Media menu inert."
  fi
  install -d -o "$REAL_USER" -g "$REAL_USER" "$INSTALL_DIR/media"
  # root->user wrapper so dashboard-driven playback reaches the user's PipeWire session
  RUID="$(id -u "$REAL_USER" 2>/dev/null || echo 1000)"
  cat >"$INSTALL_DIR/tr-media.sh" <<MW
#!/bin/sh
U="${REAL_USER}"
RUID="\$(id -u "\$U" 2>/dev/null)"; [ -z "\$RUID" ] && RUID=${RUID}
PY="${INSTALL_DIR}/venv/bin/python"
APP="${INSTALL_DIR}/tr-media-${DEVICE_NAME}.py"
if [ "\$(id -u)" = "\$RUID" ]; then
  exec env XDG_RUNTIME_DIR="/run/user/\$RUID" "\$PY" "\$APP" "\$@"
else
  exec sudo -u "\$U" env XDG_RUNTIME_DIR="/run/user/\$RUID" "\$PY" "\$APP" "\$@"
fi
MW
  chmod 755 "$INSTALL_DIR/tr-media.sh"
  loginctl enable-linger "$REAL_USER" >/dev/null 2>&1 || true   # keep the user's PipeWire alive headless
  log "Media installed (player engine + wrapper, drop MP3s in ${INSTALL_DIR}/media)."

  # --- ir: learn/send/listen on the built-in IR Tx/Rx (from the IR round) ---
  if [[ -f "$SRCDIR/tr-ir-${DEVICE_NAME}.py" ]]; then
    install -m0755 "$SRCDIR/tr-ir-${DEVICE_NAME}.py" "$INSTALL_DIR/tr-ir-${DEVICE_NAME}.py"
    chown "$REAL_USER":"$REAL_USER" "$INSTALL_DIR/tr-ir-${DEVICE_NAME}.py" 2>/dev/null || true
    apt-get install -y --no-install-recommends ir-keytable lirc >/dev/null 2>&1 || true
    install -d -o "$REAL_USER" -g "$REAL_USER" "$INSTALL_DIR/ir"
    log "IR installed (tr-ir engine + lirc/ir-keytable)."
  else
    warn "tr-ir-${DEVICE_NAME}.py not found next to installer - IR menu inert (copy it in from the IR round)."
  fi

  APPL=/usr/share/APPLaunch
  if [[ -d "$APPL/applications" ]]; then
    # --- CardputerZero: register Tunnel R.A.T. as an icon in M5's launcher ---
    if [[ -f "$SRCDIR/art/tr-icon-rat.png" ]]; then
      install -m0644 "$SRCDIR/art/tr-icon-rat.png" "$APPL/share/images/tunnel-rat.png"
    elif [[ -f "$INSTALL_DIR/web/themes/tr-emblem-red.png" ]]; then
      cp "$INSTALL_DIR/web/themes/tr-emblem-red.png" "$APPL/share/images/tunnel-rat.png"
    fi
    # wrapper the icon runs — as root, so the menu's systemctl/kismet actions work.
    # Kept root-owned (not user-writable) like M5's own app binaries.
    cat >"$INSTALL_DIR/tr-launch.sh" <<EOS
#!/usr/bin/env bash
exec ${INSTALL_DIR}/venv/bin/python ${INSTALL_DIR}/tunnelrat-tui-${DEVICE_NAME}.py "\$@"
EOS
    chown root:root "$INSTALL_DIR/tr-launch.sh"; chmod 755 "$INSTALL_DIR/tr-launch.sh"
    # passwordless sudo scoped to just that wrapper (mirrors M5's NFC/GPS .desktop entries)
    echo "${REAL_USER} ALL=(root) NOPASSWD: ${INSTALL_DIR}/tr-launch.sh" >/etc/sudoers.d/tunnel-rat
    chmod 440 /etc/sudoers.d/tunnel-rat
    visudo -cf /etc/sudoers.d/tunnel-rat >/dev/null 2>&1 || { warn "sudoers rule rejected, removing"; rm -f /etc/sudoers.d/tunnel-rat; }
    # NOTE: Exec runs the venv python DIRECTLY (no sudo wrapper). A Terminal=true
    # launcher entry + `sudo -n` together break the launch on APPLaunch, which is
    # what left the icon dead before. The TUI's root actions (systemctl, kismet)
    # are better run over SSH or via the scoped capture helper.
    cat >"$APPL/applications/tunnel-rat.desktop" <<EOS
[Desktop Entry]
Type=Application
Name=Tunnel R.A.T.
Exec=${INSTALL_DIR}/venv/bin/python ${INSTALL_DIR}/tunnelrat-tui-${DEVICE_NAME}.py
Terminal=true
Icon=share/images/tunnel-rat.png
Categories=Utility;
EOS
    log "Registered Tunnel R.A.T. in the CardputerZero launcher (rat icon, direct python)."
  elif [[ -f "$INSTALL_DIR/tunnelrat-tui-${DEVICE_NAME}.py" ]]; then
    # --- headless board (no APPLaunch): autostart the TUI on the console (tty1) ---
    mkdir -p /etc/systemd/system/getty@tty1.service.d
    cat >/etc/systemd/system/getty@tty1.service.d/tunnel-rat.conf <<GTUI
[Service]
ExecStart=
ExecStart=-/sbin/agetty --autologin ${REAL_USER} --noclear %I \$TERM
GTUI
    BRC="/home/${REAL_USER}/.bashrc"
    if ! grep -q 'tunnelrat-tui' "$BRC" 2>/dev/null; then
      cat >>"$BRC" <<RC

# Tunnel R.A.T. — launch local TUI on the built-in screen (tty1) only
if [ "\$(tty)" = "/dev/tty1" ]; then
  sudo ${INSTALL_DIR}/venv/bin/python ${INSTALL_DIR}/tunnelrat-tui-${DEVICE_NAME}.py
fi
RC
    fi
  fi
  systemctl daemon-reload
fi

# =============================================================================
step "14/14  Tunnel R.A.T. OS  —  boot target, hostname, plug-and-play network"
# =============================================================================
# This is what makes it an OS and not an app: after the splash the LCD shows
# the Tunnel R.A.T. status screen (IPs, dashboard URL, GPS, battery), Enter
# opens the menu, r opens the radar.  M5's APPLaunch stays installed and is
# reachable from System > M5 launcher, but it no longer owns tty1.
OSDIR="$INSTALL_DIR"
mkdir -p "$INSTALL_DIR/config"
echo "$BOOT_TARGET" > "$INSTALL_DIR/config/boot-target"
chown "$REAL_USER":"$REAL_USER" "$INSTALL_DIR/config/boot-target"

# --- 14a. on-device pieces: status screen + session loop ---------------------
for f in tr-status-${DEVICE_NAME}.py tr-os-session-${DEVICE_NAME}.sh; do
  if [[ -f "$SRCDIR/$f" ]]; then
    install -m0755 "$SRCDIR/$f" "$INSTALL_DIR/$f"
  else
    warn "$f not found next to the installer — the boot session will fall back to the TUI."
  fi
done

# --- 14b. hostname + mDNS (tunnelrat-cz.local) ------------------------------
CUR_HOST="$(hostname)"
if [[ -n "$NEW_HOSTNAME" && "$CUR_HOST" != "$NEW_HOSTNAME" ]]; then
  hostnamectl set-hostname "$NEW_HOSTNAME" 2>/dev/null || echo "$NEW_HOSTNAME" >/etc/hostname
  sed -i "s/127\.0\.1\.1.*/127.0.1.1\t${NEW_HOSTNAME}/" /etc/hosts 2>/dev/null || true
  grep -q "127.0.1.1" /etc/hosts || echo -e "127.0.1.1\t${NEW_HOSTNAME}" >>/etc/hosts
  log "Hostname: ${CUR_HOST} -> ${NEW_HOSTNAME}"
fi
systemctl enable --now avahi-daemon >/dev/null 2>&1 || true
info "mDNS: ssh ${REAL_USER}@${NEW_HOSTNAME}.local  ·  http://${NEW_HOSTNAME}.local:${DASH_PORT}"

# --- 14c. plug-and-play Ethernet: DHCP, link-local fallback, never blocks boot
if command -v nmcli >/dev/null 2>&1; then
  systemctl enable --now NetworkManager >/dev/null 2>&1 || true
  ETH="$(ls /sys/class/net 2>/dev/null | grep -E '^(eth|en)' | head -n1 || true)"
  if [[ -n "$ETH" ]]; then
    if ! nmcli -t -f NAME con show 2>/dev/null | grep -qx "tunnel-rat-eth"; then
      nmcli con add type ethernet ifname "$ETH" con-name tunnel-rat-eth \
        ipv4.method auto ipv4.dhcp-timeout 20 ipv6.method auto \
        connection.autoconnect yes connection.autoconnect-priority 10 >/dev/null 2>&1 \
        && log "NetworkManager: ${ETH} = DHCP with 20s timeout (tunnel-rat-eth)." \
        || warn "could not add the tunnel-rat-eth connection (NetworkManager not managing ${ETH}?)"
    fi
    # link-local fallback: if no DHCP server answers you still get 169.254.x.x and
    # the status screen shows it — plug a laptop straight in and reach the dashboard.
    nmcli con mod tunnel-rat-eth ipv4.link-local enabled >/dev/null 2>&1 || true
  fi
  # don't let a missing cable hold the boot at "waiting for network"
  systemctl disable NetworkManager-wait-online.service >/dev/null 2>&1 || true
fi
# AP (hostapd) stays staged but OFF — flip it from Network > AP on, or the dashboard.

# --- 14d. quiet boot + no vendor splash (backups kept) ----------------------
for cfg in /boot/firmware/config.txt /boot/config.txt; do
  [[ -f "$cfg" ]] || continue
  grep -q '^disable_splash=1' "$cfg" || { cp -n "$cfg" "$cfg.tr-os.bak"; echo 'disable_splash=1' >>"$cfg"; }
  break
done
for cl in /boot/firmware/cmdline.txt /boot/cmdline.txt; do
  [[ -f "$cl" ]] || continue
  cp -n "$cl" "$cl.tr-os.bak"
  line="$(tr -d '\n' <"$cl")"
  for kv in quiet loglevel=3 logo.nologo vt.global_cursor_default=0 consoleblank=0; do
    case " $line " in *" $kv "*) ;; *) line="$line $kv";; esac
  done
  echo "$line" >"$cl"
  log "Kernel cmdline: quiet boot, no cursor, no console blanking (backup: $(basename "$cl").tr-os.bak)"
  break
done

# --- 14e. console -> LCD: make sure tty1 draws on fb_lcd, not an HDMI fb ----
# M5's LCD shows up as its own framebuffer (/dev/fb_lcd).  If the kernel put
# the text console (fbcon) on another fb, the menu would draw on HDMI instead
# of the screen in your hand.  A tiny root oneshot maps console 1 to the LCD,
# kills the fbcon cursor blink, and opens the fb for the session user.
cat >"$INSTALL_DIR/tr-os-prep.sh" <<'PREP'
#!/bin/sh
# Tunnel R.A.T. OS — pre-session prep (root). Idempotent.
LCD=""
for d in /sys/class/graphics/fb*; do
  [ -e "$d/name" ] || continue
  n="$(cat "$d/name" 2>/dev/null)"
  case "$n" in *lcd*|*LCD*|*st7789*|*ili*|*fb_lcd*|*spi*) LCD="${d##*/fb}";; esac
done
[ -z "$LCD" ] && [ -e /dev/fb_lcd ] && LCD="$(readlink -f /dev/fb_lcd | sed 's/.*fb//')"
if [ -n "$LCD" ] && command -v con2fbmap >/dev/null 2>&1; then
  con2fbmap 1 "$LCD" 2>/dev/null || true
fi
echo 0 > /sys/class/graphics/fbcon/cursor_blink 2>/dev/null || true
for f in /dev/fb_lcd /dev/fb0 /dev/fb1; do [ -e "$f" ] && chmod 666 "$f"; done
exit 0
PREP
chmod 755 "$INSTALL_DIR/tr-os-prep.sh"
cat >/etc/systemd/system/tunnel-rat-os-prep.service <<PSVC
[Unit]
Description=Tunnel R.A.T. OS — map console to the LCD, open the framebuffer
DefaultDependencies=no
After=local-fs.target systemd-udevd.service
Before=getty@tty1.service tunnel-rat-splash.service
[Service]
Type=oneshot
ExecStart=${INSTALL_DIR}/tr-os-prep.sh
RemainAfterExit=yes
[Install]
WantedBy=multi-user.target
PSVC
systemctl enable tunnel-rat-os-prep.service >/dev/null 2>&1 || true
usermod -aG video,tty,input,audio "$REAL_USER" 2>/dev/null || true

# --- 14f. scoped sudo for the LCD session (status screen 'd', TUI service toggles)
cat >/etc/sudoers.d/tunnel-rat-os <<SUDO
# Tunnel R.A.T. OS — LCD session is the login user; these are the root actions the
# menu/status screen fire.  Everything else stays password-protected.
Cmnd_Alias TR_SVC = /usr/bin/systemctl start *, /usr/bin/systemctl stop *, /usr/bin/systemctl restart *, /usr/bin/systemctl status *, /usr/bin/systemctl --no-pager status *, /usr/bin/systemctl is-active *, /usr/bin/systemctl enable *, /usr/bin/systemctl disable *
Cmnd_Alias TR_POWER = /usr/sbin/reboot, /usr/sbin/poweroff, /usr/bin/systemctl reboot, /usr/bin/systemctl poweroff
Cmnd_Alias TR_NET = /usr/bin/nmcli, /usr/sbin/ip, /usr/sbin/iw, /usr/sbin/airmon-ng, /usr/sbin/rfkill
Cmnd_Alias TR_TOOLS = /usr/bin/nmap, /usr/bin/tcpdump, /usr/bin/kismet, /usr/bin/bettercap, /usr/local/bin/bettercap, /usr/bin/airodump-ng, /usr/bin/hcxdumptool, /usr/bin/btmon, /usr/bin/hciconfig, /usr/bin/clamscan, /usr/bin/fail2ban-client, /usr/bin/journalctl, /usr/bin/dmesg
${REAL_USER} ALL=(root) NOPASSWD: TR_SVC, TR_POWER, TR_NET, TR_TOOLS
SUDO
chmod 440 /etc/sudoers.d/tunnel-rat-os
visudo -cf /etc/sudoers.d/tunnel-rat-os >/dev/null 2>&1 || { warn "tunnel-rat-os sudoers rejected"; rm -f /etc/sudoers.d/tunnel-rat-os; }

# --- 14g. demote M5 APPLaunch, own tty1 ------------------------------------
if [[ "$OS_TAKEOVER" == "yes" ]]; then
  # whatever starts APPLaunch on the console: a unit, a getty override, or a
  # profile hook.  Disable the unit (not masked — System > M5 launcher can
  # still start it on demand), neutralise the hooks, keep backups.
  for unit in $(systemctl list-unit-files --no-legend 2>/dev/null | awk '{print $1}' \
               | grep -iE 'applaunch|m5launch|m5-launch|m5stack' | grep -viE 'tunnel-rat' || true); do
    systemctl disable --now "$unit" >/dev/null 2>&1 && info "disabled ${unit} (M5 launcher autostart)" || true
  done
  for hook in /etc/profile.d/*.sh "/home/${REAL_USER}/.bash_profile" "/home/${REAL_USER}/.profile" "/home/${REAL_USER}/.bashrc" /etc/rc.local; do
    [[ -f "$hook" ]] || continue
    if grep -qiE 'APPLaunch|m5launch' "$hook" 2>/dev/null && ! grep -q 'tunnel-rat-os' "$hook"; then
      cp -n "$hook" "$hook.tr-os.bak"
      sed -i -E 's~^([^#].*(APPLaunch|m5launch).*)$~# tunnel-rat-os: \1~I' "$hook"
      info "neutralised APPLaunch autostart in ${hook} (backup .tr-os.bak)"
    fi
  done
  # a previous build's tty1 TUI autostart in .bashrc is superseded by the session
  BRC="/home/${REAL_USER}/.bashrc"
  if grep -q 'tunnelrat-tui' "$BRC" 2>/dev/null && ! grep -q 'tunnel-rat-os' "$BRC"; then
    sed -i '/# Tunnel R.A.T. — launch local TUI/,/^fi$/ s/^/# tunnel-rat-os: /' "$BRC" 2>/dev/null || true
  fi

  # autologin the session user on tty1 (the LCD console)
  mkdir -p /etc/systemd/system/getty@tty1.service.d
  cat >/etc/systemd/system/getty@tty1.service.d/tunnel-rat-os.conf <<GTOS
[Unit]
After=tunnel-rat-os-prep.service tunnel-rat-splash.service
[Service]
ExecStart=
ExecStart=-/sbin/agetty --autologin ${REAL_USER} --noclear --skip-login %I linux
Type=idle
GTOS
  # a login shell on tty1 execs the session loop (and only on tty1)
  BPROF="/home/${REAL_USER}/.bash_profile"
  touch "$BPROF"; chown "$REAL_USER":"$REAL_USER" "$BPROF"
  if ! grep -q 'tunnel-rat-os session' "$BPROF"; then
    cat >>"$BPROF" <<RC

# tunnel-rat-os session — the LCD console boots into Tunnel R.A.T. OS
if [ "\$(tty)" = "/dev/tty1" ] && [ -x ${INSTALL_DIR}/tr-os-session-${DEVICE_NAME}.sh ]; then
  exec ${INSTALL_DIR}/tr-os-session-${DEVICE_NAME}.sh
fi
RC
  fi
  # .bash_profile is only read if it exists AND the shell is a login shell — agetty
  # autologin gives us that.  Make sure .profile still gets sourced for PATH etc.
  grep -q '\.profile' "$BPROF" || sed -i '1i [ -f ~/.profile ] \&\& . ~/.profile' "$BPROF"

  # splash: shorter hold (the status screen takes over), drawn before getty
  if [[ -f /etc/systemd/system/tunnel-rat-splash.service ]]; then
    sed -i -E "s#(active-splash\.png) [0-9]+#\1 4#" /etc/systemd/system/tunnel-rat-splash.service
    sed -i 's/^After=getty@tty1.service/Before=getty@tty1.service/' /etc/systemd/system/tunnel-rat-splash.service
    grep -q 'After=tunnel-rat-os-prep' /etc/systemd/system/tunnel-rat-splash.service || \
      sed -i 's/^After=local-fs.target/After=local-fs.target tunnel-rat-os-prep.service/' /etc/systemd/system/tunnel-rat-splash.service
  fi
  systemctl daemon-reload
  systemctl enable getty@tty1.service >/dev/null 2>&1 || true
  systemctl set-default multi-user.target >/dev/null 2>&1 || true
  log "Boot target: splash -> ${BOOT_TARGET} screen on the LCD (user ${REAL_USER}, tty1)."

  # M5 launcher stays one keypress away: System > M5 launcher runs this
  cat >"$INSTALL_DIR/tr-m5-launcher.sh" <<'M5'
#!/usr/bin/env bash
# Hand the LCD back to M5's APPLaunch for this session (exit it to return).
for b in /usr/share/APPLaunch/APPLaunch /usr/share/APPLaunch/bin/APPLaunch /usr/local/bin/APPLaunch /usr/bin/APPLaunch; do
  [[ -x "$b" ]] && { cd "$(dirname "$b")" && exec "$b" "$@"; }
done
if systemctl list-unit-files --no-legend 2>/dev/null | awk '{print $1}' | grep -qiE 'applaunch'; then
  u="$(systemctl list-unit-files --no-legend | awk '{print $1}' | grep -iE 'applaunch' | head -n1)"
  echo "starting ${u} (stop it from SSH: sudo systemctl stop ${u})"; sudo -n systemctl start "$u"; exit 0
fi
echo "APPLaunch binary not found — is the stock M5 launcher still installed?"; sleep 3
M5
  chmod 755 "$INSTALL_DIR/tr-m5-launcher.sh"
else
  info "--no-os: M5's launcher stays the boot target; Tunnel R.A.T. is its icon."
fi

# --- 14h. version stamp + update helper --------------------------------------
cat >"$INSTALL_DIR/config/os-release" <<OSR
TR_OS_NAME="Tunnel R.A.T. OS"
TR_OS_DEVICE="${DEVICE_NAME}"
TR_OS_BUILD="$(date +%Y%m%d)"
TR_OS_BASE="$( . /etc/os-release; echo "${PRETTY_NAME:-Debian}")"
TR_OS_HOST="${NEW_HOSTNAME}"
OSR
chown -R "$REAL_USER":"$REAL_USER" "$INSTALL_DIR/config"
systemctl daemon-reload
systemctl restart tunnel-rat-dashboard >/dev/null 2>&1 || true

# =============================================================================
#  Done
# =============================================================================
IP_AP="${AP_ADDR}"
IP_NOW="$(hostname -I 2>/dev/null | awk '{print $1}')"
echo -e "\n${GRN}============================================================${RST}"
echo -e "${GRN} Tunnel R.A.T. OS — CardputerZero install complete${RST}"
echo -e "${GRN}============================================================${RST}"
cat <<DONE

  Reboot to finish:      sudo reboot
    -> rat splash -> ${BOOT_TARGET} screen on the LCD
       Enter = menu · r = radar · q = shell · d = (re)start dashboard

  Dashboard          :   http://${IP_NOW:-<ip>}:${DASH_PORT}   or  http://${NEW_HOSTNAME}.local:${DASH_PORT}
                         (admin / changeme — change it)
  SSH                :   ssh ${REAL_USER}@${NEW_HOSTNAME}.local
  Plug-and-play      :   Ethernet gets DHCP (link-local fallback); the status
                         screen shows every IP as it comes up.
  Access point       :   ${AP_SSID} (pass: ${AP_PSK}) staged OFF — Network > AP on
  M5 launcher        :   System > M5 launcher (APPLaunch still installed)
  Verify tools       :   ${INSTALL_DIR}/tr-selftest-${DEVICE_NAME}.sh
  Boot target later  :   echo menu|radar|status > ${INSTALL_DIR}/config/boot-target
  Pause the LCD loop :   touch ${INSTALL_DIR}/config/no-session   (rm it to resume)

  Feature scripts/caplets : ${INSTALL_DIR}/scripts  ${INSTALL_DIR}/caplets
  Theme art               : ${INSTALL_DIR}/web/themes/
  Captures                : ${INSTALL_DIR}/captures/<tool>/

  512MB note: Suricata/Zeek are installed but left stopped. Start them one at a
  time from the dashboard; don't run the whole defensive stack at once.

  Release image: once this boot is verified, run
      sudo bash tunnel-rat-os-mkimage-cardputerzero.sh --prep
  then read the SD on a PC and shrink it with the same script (--shrink).

  Authorized testing only. Change default creds before deploying.
DONE
