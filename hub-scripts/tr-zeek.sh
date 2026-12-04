#!/usr/bin/env bash
# =====================================================================
#  tr-zeek.sh — Zeek network monitor for Tunnel R.A.T. (NanoPi Zero2)
#  cyberchuck01 · monitor only networks you own / are authorized on
#
#  sudo tr-zeek install [--start]  install + configure Zeek
#  sudo tr-zeek start [iface]      start live monitoring
#  sudo tr-zeek stop | restart
#       tr-zeek status             running? iface, RAM, live log sizes
#  sudo tr-zeek iface [name]       show / set capture interface
#       tr-zeek ifaces             list interfaces + what each one sees
#  sudo tr-zeek boot on|off        auto-start at boot
#       tr-zeek summary [dir]      readable summary of live logs (or a dir)
#       tr-zeek read [file.pcap]   analyze a capture offline (no arg = list pcaps)
#       tr-zeek tail [log] [raw]   follow conn|dns|http|ssl|notice|weird|dhcp
#       tr-zeek doctor             diagnostics — paste output back to Claude
# =====================================================================
set -uo pipefail

ZEEK_PREFIX=/opt/zeek
ZEEK_BIN=$ZEEK_PREFIX/bin
SPOOL=$ZEEK_PREFIX/spool/zeek                 # live logs (current hour)
TR_DIR=/opt/tunnel-rat
CAP_DIR=$TR_DIR/captures/zeek
ARCHIVE_DIR=$CAP_DIR/archive                  # rotated hourly logs (.gz)
PCAP_OUT=$CAP_DIR/pcap                        # offline analysis results
CONF=$TR_DIR/zeek.conf
KEYRING=/etc/apt/keyrings/zeek-obs.gpg
LIST=/etc/apt/sources.list.d/zeek-obs.list
APTLOG=/tmp/tr-zeek-apt.log
MARK="# --- Tunnel R.A.T. additions ---"

G=$'\e[32m'; Y=$'\e[33m'; R=$'\e[31m'; C=$'\e[36m'; N=$'\e[0m'
ok()   { echo "${G}[+]${N} $*"; }
warn() { echo "${Y}[!]${N} $*"; }
err()  { echo "${R}[x]${N} $*" >&2; }
info() { echo "${C}[*]${N} $*"; }

need_root() { [ "$(id -u)" -eq 0 ] || { err "Run as root:  sudo tr-zeek ${CMD:-}"; exit 1; }; }
installed() { [ -x "$ZEEK_BIN/zeek" ] && [ -x "$ZEEK_BIN/zeekctl" ]; }
ensure_installed() { installed || { err "Zeek isn't installed yet — run:  sudo tr-zeek install"; exit 1; }; }

obs_dist() {
  local code=""
  [ -r /etc/os-release ] && code=$(. /etc/os-release; echo "${VERSION_CODENAME:-}")
  case "$code" in
    bookworm) echo Debian_12 ;;
    *)        echo Debian_13 ;;   # trixie (Tunnel R.A.T. baseline)
  esac
}
OBS_BASE="https://download.opensuse.org/repositories/security:/zeek/$(obs_dist)"

# ---------------------------------------------------------------- interfaces
ap_iface() {
  local f i
  for f in /etc/hostapd/hostapd.conf /etc/hostapd/*.conf; do
    [ -r "$f" ] || continue
    i=$(sed -n 's/^interface=//p' "$f" | head -1)
    [ -n "$i" ] && { echo "$i"; return; }
  done
  for i in wlp1s0 wlan0; do ip link show "$i" >/dev/null 2>&1 && { echo "$i"; return; }; done
  echo eth0
}
uplink_iface() {
  ip route show default 2>/dev/null | awk '{for(i=1;i<=NF;i++) if($i=="dev"){print $(i+1); exit}}'
}
current_iface() {
  local i=""
  [ -r "$CONF" ] && i=$(sed -n 's/^ZEEK_IFACE=//p' "$CONF" | tail -1)
  [ -z "$i" ] && [ -r "$ZEEK_PREFIX/etc/node.cfg" ] && i=$(sed -n 's/^interface=//p' "$ZEEK_PREFIX/etc/node.cfg" | head -1)
  [ -z "$i" ] && i=$(ap_iface)
  echo "$i"
}
check_iface() {
  if ! ip link show "$1" >/dev/null 2>&1; then
    err "Interface '$1' doesn't exist. Options:"; cmd_ifaces; return 1
  fi
  if [ "$(cat "/sys/class/net/$1/operstate" 2>/dev/null)" = "down" ]; then
    warn "$1 is DOWN — Zeek will start but see nothing until it comes up."
  fi
  return 0
}
cmd_ifaces() {
  local ap up; ap=$(ap_iface); up=$(uplink_iface)
  printf "  %-14s %-8s %s\n" IFACE STATE "WHAT ZEEK SEES THERE"
  ip -o link show | awk -F': ' '{print $2}' | cut -d@ -f1 \
    | grep -vE '^(lo|docker|veth|br-|virbr)' | while read -r i; do
      local st role=""
      st=$(cat "/sys/class/net/$i/operstate" 2>/dev/null || echo "?")
      [ "$i" = "$ap" ] && role="tunnel-rat AP — every device joined to your AP"
      [ "$i" = "$up" ] && role="${role:+$role; }uplink — mostly this box's own traffic"
      case "$i" in eth*|end*|enp*) [ -z "$role" ] && role="wired — whole LAN if inline / mirror port";; esac
      case "$i" in tun*|wg*) role="${role:-VPN tunnel}";; esac
      printf "  %-14s %-8s %s\n" "$i" "$st" "${role:--}"
  done
}

mem_warn() {
  local tot avail
  tot=$(awk '/MemTotal/{print int($2/1024)}' /proc/meminfo)
  avail=$(awk '/MemAvailable/{print int($2/1024)}' /proc/meminfo)
  if systemctl is-active --quiet suricata 2>/dev/null && [ "$tot" -lt 1800 ]; then
    warn "Suricata is also running on a ${tot} MB board — both at once is tight. Consider stopping one."
  fi
  [ "$avail" -lt 250 ] && warn "Only ${avail} MB RAM free — Zeek may get OOM-killed."
  return 0
}

# ------------------------------------------------------------------ install
remove_repo() {
  rm -f "$LIST" "$KEYRING" /var/lib/apt/lists/download.opensuse.org_repositories_security:_zeek_* 2>/dev/null
}

try_repo_install() {
  info "Route 1: Zeek's official OBS apt repo ($(obs_dist))"
  mkdir -p /etc/apt/keyrings
  if ! curl -fsSL --max-time 30 "$OBS_BASE/Release.key" | gpg --dearmor --yes -o "$KEYRING" 2>/dev/null; then
    warn "Couldn't fetch the repo signing key."; remove_repo; return 1
  fi
  echo "deb [signed-by=$KEYRING] $OBS_BASE/ /" > "$LIST"
  # Update ONLY this repo so a bad signature can't break apt for everything else.
  apt-get update -o Dir::Etc::sourcelist="$LIST" -o Dir::Etc::sourceparts="-" \
                 -o APT::Get::List-Cleanup="0" >"$APTLOG" 2>&1
  local rc=$?
  if [ $rc -ne 0 ] || grep -qiE 'sqv|not signed|NO_PUBKEY|SHA1 is not|^E:|^Err:' "$APTLOG"; then
    warn "Debian 13 rejected the repo signature (apt/sqv policy). Details:"
    grep -iE 'sqv|SHA1|not signed|NO_PUBKEY|^E:' "$APTLOG" | head -3 | sed 's/^/      /'
    remove_repo; return 1
  fi
  ok "Repo signature verified."
  # NOT the 'zeek' metapackage: it pins exact versions of arch:all packages
  # (zkg/client) that publish ahead of the arm64 builds -> unmet deps on arm64.
  # It also drags in compilers/dev headers we don't need on a NanoPi.
  local pkgs
  for pkgs in "zeek-core zeekctl" "zeek-lts-core zeekctl-lts"; do
    info "apt install $pkgs"
    # shellcheck disable=SC2086
    if DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends $pkgs; then
      return 0
    fi
    warn "'$pkgs' didn't resolve — trying next option."
  done
  return 1
}

try_direct_install() {
  info "Route 2: arm64 .debs straight from Zeek's OBS (deps from Debian's signed repos)"
  local arch idx dir=/tmp/tr-zeek-debs pfx core ver ctl
  arch=$(dpkg --print-architecture)
  idx=$(curl -fsSL --max-time 30 "$OBS_BASE/$arch/") || { err "Can't list $OBS_BASE/$arch/"; return 1; }
  mkdir -p "$dir"; rm -f "$dir"/*.deb
  for pfx in zeek zeek-lts; do
    core=$(grep -oE "${pfx}-core_[0-9][0-9.]*-[0-9]+_${arch}\.deb" <<<"$idx" | sort -uV | tail -1)
    [ -n "$core" ] || continue
    ver=${core#"${pfx}-core_"}; ver=${ver%"_${arch}.deb"}
    if [ "$pfx" = zeek ]; then ctl="zeekctl_${ver}_${arch}.deb"; else ctl="zeekctl-lts_${ver}_${arch}.deb"; fi
    grep -qF "$ctl" <<<"$idx" || { warn "No matching $ctl published — skipping $pfx"; continue; }
    info "Downloading $core + $ctl"
    if curl -fL --max-time 600 -o "$dir/$core" "$OBS_BASE/$arch/$core" \
       && curl -fL --max-time 600 -o "$dir/$ctl" "$OBS_BASE/$arch/$ctl"; then
      if DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "$dir/$core" "$dir/$ctl"; then
        warn "Installed via HTTPS download — no apt repo signature check on the Zeek .debs themselves,"
        warn "and no auto-updates. Re-run 'sudo tr-zeek install' later to pick up a newer build."
        return 0
      fi
    fi
    warn "$pfx route failed."
  done
  return 1
}

set_cfg() {   # set_cfg Key Value  -> zeekctl.cfg
  local key="$1" val="$2" f=$ZEEK_PREFIX/etc/zeekctl.cfg
  if grep -qE "^[[:space:]]*${key}[[:space:]]*=" "$f"; then
    sed -i -E "s|^[[:space:]]*${key}[[:space:]]*=.*|${key} = ${val}|" "$f"
  else
    echo "${key} = ${val}" >> "$f"
  fi
}

write_node_cfg() {
  cat > "$ZEEK_PREFIX/etc/node.cfg" <<EOF
# Managed by tr-zeek.sh — change with:  sudo tr-zeek iface <name>
[zeek]
type=standalone
host=localhost
interface=$1
EOF
  echo "ZEEK_IFACE=$1" > "$CONF"
}

write_units() {
  cat > /etc/systemd/system/tr-zeek.service <<EOF
[Unit]
Description=Tunnel R.A.T. Zeek network monitor
After=network-online.target hostapd.service
Wants=network-online.target

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=$ZEEK_BIN/zeekctl deploy
ExecStop=$ZEEK_BIN/zeekctl stop
TimeoutStartSec=180

[Install]
WantedBy=multi-user.target
EOF
  # Housekeeping: restart Zeek if it crashes, expire old logs, disk-space guard.
  # Only runs while tr-zeek is meant to be on (no surprise auto-starts).
  cat > /etc/systemd/system/tr-zeek-cron.service <<EOF
[Unit]
Description=Zeek housekeeping (crash restart, log expiry, disk check)

[Service]
Type=oneshot
ExecCondition=/bin/systemctl is-active --quiet tr-zeek.service
ExecStart=$ZEEK_BIN/zeekctl cron
EOF
  cat > /etc/systemd/system/tr-zeek-cron.timer <<EOF
[Unit]
Description=Run zeekctl cron every 5 minutes

[Timer]
OnBootSec=5min
OnUnitActiveSec=5min

[Install]
WantedBy=timers.target
EOF
  systemctl daemon-reload
  systemctl enable --now tr-zeek-cron.timer >/dev/null 2>&1 || true
}

configure() {
  local iface="$1" etc=$ZEEK_PREFIX/etc lz=$ZEEK_PREFIX/share/zeek/site/local.zeek b
  mkdir -p "$ARCHIVE_DIR" "$PCAP_OUT"
  [ -f "$etc/node.cfg.tr-orig" ]    || cp "$etc/node.cfg"    "$etc/node.cfg.tr-orig"    2>/dev/null
  [ -f "$etc/zeekctl.cfg.tr-orig" ] || cp "$etc/zeekctl.cfg" "$etc/zeekctl.cfg.tr-orig" 2>/dev/null
  write_node_cfg "$iface"
  set_cfg LogDir            "$ARCHIVE_DIR"   # rotated logs land in captures/ -> FILES tab
  set_cfg LogExpireInterval 3day             # SD card: don't keep forever
  set_cfg MinDiskSpace      10               # warn/act below 10% free
  set_cfg SendMail          ""               # no MTA on this box
  if [ -f "$lz" ] && ! grep -qF "$MARK" "$lz"; then
    cat >> "$lz" <<EOF

$MARK
# JSON logs — easy for the dashboard / python to parse
@load policy/tuning/json-logs.zeek
# MAC addresses in conn.log — lines up with net-defense device lists
@load policy/protocols/conn/mac-logging
# Capturing on the host itself: NIC checksum offload makes good packets look
# "bad" and Zeek quietly skips most TCP analysis without this.
redef ignore_checksums = T;
EOF
  fi
  for b in zeek zeekctl zeek-cut; do
    [ -x "$ZEEK_BIN/$b" ] && ln -sf "$ZEEK_BIN/$b" "/usr/local/bin/$b"
  done
  ln -sf "$(readlink -f "$0")" /usr/local/bin/tr-zeek
  write_units
}

cmd_install() {
  need_root
  local arch iface; arch=$(dpkg --print-architecture)
  info "Tunnel R.A.T. Zeek install — $(obs_dist) / $arch"
  if installed; then
    ok "Zeek already installed: $("$ZEEK_BIN/zeek" --version 2>&1)"
    info "Re-applying Tunnel R.A.T. config only."
  else
    info "Refreshing package lists..."
    apt-get update >/dev/null 2>&1 || warn "apt-get update reported problems (continuing)"
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      curl gnupg ca-certificates python3 >/dev/null 2>&1 || true
    if ! curl -fsI --max-time 15 "$OBS_BASE/Release.key" >/dev/null 2>&1; then
      err "Can't reach download.opensuse.org — is the uplink joined? (WIFI tab / nmcli)"; exit 1
    fi
    if try_repo_install || try_direct_install; then
      ok "Zeek packages installed."
    else
      err "Every install route failed. Run:  tr-zeek doctor   and send me the output."; exit 1
    fi
  fi
  installed || { err "zeek/zeekctl binaries missing after install."; exit 1; }
  iface=$(current_iface)
  configure "$iface"
  info "Validating config..."
  "$ZEEK_BIN/zeekctl" install >/dev/null 2>&1
  if "$ZEEK_BIN/zeekctl" check; then ok "Config valid."; else err "zeekctl check failed — run: tr-zeek doctor"; exit 1; fi
  ok "Ready: $("$ZEEK_BIN/zeek" --version 2>&1)"
  echo "    Interface : $iface   (list: tr-zeek ifaces | change: sudo tr-zeek iface <name>)"
  echo "    Start     : sudo tr-zeek start      Auto-start: sudo tr-zeek boot on"
  echo "    Offline   : tr-zeek read <file.pcap>"
  [ "${1:-}" = "--start" ] && cmd_start "$iface"
  return 0
}

# ------------------------------------------------------------------ control
cmd_start() {
  need_root; ensure_installed
  local iface="${1:-$(current_iface)}"
  check_iface "$iface" || exit 1
  write_node_cfg "$iface"
  mem_warn
  info "Starting Zeek on $iface ..."
  if systemctl restart tr-zeek.service; then
    sleep 3
    if pgrep -x zeek >/dev/null; then
      ok "Zeek running on $iface — live logs in $SPOOL"
      echo "    Watch: tr-zeek tail conn    |  tr-zeek tail dns    |  Summary: tr-zeek summary"
    else
      warn "zeekctl reported success but no zeek process yet — check: tr-zeek status"
    fi
  else
    err "Start failed:"; journalctl -u tr-zeek -n 25 --no-pager 2>/dev/null
    echo; echo "Run: tr-zeek doctor"; exit 1
  fi
}

cmd_stop() {
  need_root
  systemctl stop tr-zeek.service 2>/dev/null
  installed && "$ZEEK_BIN/zeekctl" stop >/dev/null 2>&1
  ok "Zeek stopped."
}

cmd_iface() {
  local new="${1:-}"
  if [ -z "$new" ]; then current_iface; return; fi
  need_root; ensure_installed
  check_iface "$new" || exit 1
  write_node_cfg "$new"
  ok "Capture interface set to $new"
  if pgrep -x zeek >/dev/null; then info "Restarting Zeek on $new"; cmd_start "$new"; fi
}

cmd_boot() {
  need_root; ensure_installed
  case "${1:-}" in
    on)  systemctl enable tr-zeek.service >/dev/null 2>&1 && ok "Zeek will start at boot on $(current_iface)." ;;
    off) systemctl disable tr-zeek.service >/dev/null 2>&1; ok "Zeek won't auto-start at boot." ;;
    *)   echo "boot: $(systemctl is-enabled tr-zeek.service 2>/dev/null || echo disabled)   (usage: tr-zeek boot on|off)" ;;
  esac
}

cmd_status() {
  if ! installed; then warn "Zeek not installed — run: sudo tr-zeek install"; return 1; fi
  local pid rss
  echo "Version : $("$ZEEK_BIN/zeek" --version 2>&1)"
  echo "Iface   : $(current_iface)"
  echo "Boot    : $(systemctl is-enabled tr-zeek.service 2>/dev/null || echo disabled)"
  pid=$(pgrep -x zeek | head -1)
  if [ -n "$pid" ]; then
    rss=$(ps -o rss= -p "$pid" 2>/dev/null | tr -d ' '); rss=${rss:-0}
    echo "State   : ${G}RUNNING${N} (pid $pid, $((rss / 1024)) MB RAM)"
  else
    echo "State   : ${Y}stopped${N}"
  fi
  if ls "$SPOOL"/*.log >/dev/null 2>&1; then
    echo "Live logs ($SPOOL):"
    ls -1sh "$SPOOL"/*.log 2>/dev/null | grep -vE 'stderr|stdout|loaded_scripts|packet_filter' | sed 's/^/   /'
  fi
  return 0
}

# ------------------------------------------------------------------ viewing
read -r -d '' PY_SUMMARY <<'PYEOF'
import sys, os, json, gzip, glob, collections
d = sys.argv[1]
def rows(name):
    seen = set()
    for pat in (name + '.log', name + '.*.log', name + '.log.gz', name + '.*.log.gz'):
        for f in sorted(glob.glob(os.path.join(d, pat))):
            if f in seen: continue
            seen.add(f)
            op = gzip.open if f.endswith('.gz') else open
            fields = None
            try:
                with op(f, 'rt', errors='replace') as fh:
                    for line in fh:
                        line = line.rstrip('\n')
                        if not line: continue
                        if line[0] == '{':
                            try: yield json.loads(line)
                            except ValueError: pass
                        elif line.startswith('#fields'):
                            fields = line.split('\t')[1:]
                        elif line[0] != '#' and fields:
                            yield dict(zip(fields, line.split('\t')))
            except OSError:
                pass
def num(v):
    try: return int(float(v))
    except (TypeError, ValueError): return 0
def hb(b):
    for u in ('B', 'KB', 'MB', 'GB'):
        if b < 1024: return f"{b:.0f}{u}"
        b /= 1024
    return f"{b:.1f}TB"
def show(title, items):
    items = list(items)
    if not items: return
    print(f"\n== {title} ==")
    for line in items: print("  " + line)

print(f"Zeek summary — {d}")
talk, ports, hosts, nconn = collections.Counter(), collections.Counter(), set(), 0
for r in rows('conn'):
    nconn += 1
    o, t = r.get('id.orig_h', '?'), r.get('id.resp_h', '?')
    hosts.update((o, t))
    talk[o] += num(r.get('orig_bytes')) + num(r.get('resp_bytes'))
    svc = r.get('service') or '-'
    ports[f"{r.get('id.resp_p', '?')}/{r.get('proto', '?')} ({svc})"] += 1
if not nconn:
    print("\n(no conn.log entries yet — is traffic crossing this interface?)")
else:
    print(f"\n{nconn} connections, {len(hosts)} unique IPs")
show("Top talkers (bytes)", (f"{hb(v):>8}  {k}" for k, v in talk.most_common(10)))
show("Top destination ports", (f"{v:>6}  {k}" for k, v in ports.most_common(10)))
dns = collections.Counter(r.get('query') for r in rows('dns') if r.get('query') not in (None, '-', ''))
show("Top DNS lookups", (f"{v:>6}  {k}" for k, v in dns.most_common(15)))
sni = collections.Counter(r.get('server_name') for r in rows('ssl') if r.get('server_name') not in (None, '-', ''))
show("Top TLS sites (SNI)", (f"{v:>6}  {k}" for k, v in sni.most_common(10)))
http = collections.Counter(r.get('host') for r in rows('http') if r.get('host') not in (None, '-', ''))
show("Plain-HTTP hosts (unencrypted!)", (f"{v:>6}  {k}" for k, v in http.most_common(10)))
dev = {}
for r in rows('dhcp'):
    mac = r.get('mac') or '?'
    dev[mac] = f"{mac}  {r.get('assigned_addr', '-')}  {r.get('host_name') or r.get('client_fqdn') or '-'}"
show("Devices seen via DHCP", sorted(dev.values()))
sw = sorted({f"{r.get('host', '?')}: {r.get('name', '?')} {r.get('version.major', '') or ''}".strip() for r in rows('software')})
show("Software fingerprints", sw[:15])
notes = [f"{r.get('note', '?')}: {r.get('msg', '')}" for r in rows('notice')]
show("NOTICES (look at these)", notes[-10:])
weird = collections.Counter(r.get('name') for r in rows('weird'))
show("Weird (protocol oddities)", (f"{v:>6}  {k}" for k, v in weird.most_common(5)))
PYEOF

read -r -d '' PY_TAIL <<'PYEOF'
import sys, json, time
log = sys.argv[1]
for line in sys.stdin:
    line = line.strip()
    if not line or line.startswith('#'): continue
    if line[0] != '{': print(line, flush=True); continue
    try: r = json.loads(line)
    except ValueError: continue
    try: ts = time.strftime('%H:%M:%S', time.localtime(float(r.get('ts', 0))))
    except (TypeError, ValueError): ts = '--:--:--'
    oh, rh = r.get('id.orig_h', '?'), r.get('id.resp_h', '?')
    o, t = f"{oh}:{r.get('id.orig_p', '')}", f"{rh}:{r.get('id.resp_p', '')}"
    if log == 'conn':
        s = f"{o} -> {t} {r.get('proto', '')}/{r.get('service', '-')} {r.get('orig_bytes') or 0}/{r.get('resp_bytes') or 0}B {r.get('conn_state', '')}"
    elif log == 'dns':
        s = f"{oh} ? {r.get('query', '')} -> {', '.join(r.get('answers') or []) or r.get('rcode_name', '')}"
    elif log == 'http':
        s = f"{oh} {r.get('method', '')} {r.get('host', '')}{r.get('uri', '')} [{r.get('status_code', '')}]"
    elif log == 'ssl':
        s = f"{oh} TLS {r.get('server_name', '-')} {r.get('version', '')}"
    elif log == 'dhcp':
        s = f"DHCP {r.get('mac', '?')} {r.get('assigned_addr', '-')} {r.get('host_name', '-')}"
    elif log == 'notice':
        s = f"NOTICE {r.get('note', '')}: {r.get('msg', '')}"
    elif log == 'weird':
        s = f"weird {r.get('name', '')} {o} -> {t}"
    else:
        s = json.dumps(r)[:220]
    print(f"{ts}  {s}", flush=True)
PYEOF

cmd_summary() {
  local d="${1:-$SPOOL}"
  [ -d "$d" ] || { err "No such directory: $d"; return 1; }
  python3 -c "$PY_SUMMARY" "$d"
}

cmd_tail() {
  local log="${1:-conn}" mode="${2:-}"; log=${log%.log}
  local f="$SPOOL/$log.log"
  if [ ! -f "$f" ]; then
    err "No $f yet (Zeek running? traffic on the interface?). Available:"
    ls "$SPOOL" 2>/dev/null | grep '\.log$' | sed 's/^/   /'; return 1
  fi
  if [ "$mode" = raw ]; then tail -n 30 -F "$f"
  else tail -n 30 -F "$f" | python3 -u -c "$PY_TAIL" "$log"; fi
}

cmd_read() {
  ensure_installed
  local p="${1:-}" name out
  if [ -z "$p" ]; then
    echo "usage: tr-zeek read <file.pcap>   — recent captures:"
    find "$TR_DIR/captures" -type f \( -name '*.pcap' -o -name '*.pcapng' -o -name '*.cap' \) \
      -printf '%TY-%Tm-%Td %TH:%TM  %8s B  %p\n' 2>/dev/null | sort -r | head -15 | sed 's/^/   /'
    return 1
  fi
  [ -f "$p" ] || { err "No such file: $p"; return 1; }
  p=$(readlink -f "$p")
  name=$(basename "$p"); name=${name%.*}
  out="$PCAP_OUT/${name}-$(date +%Y%m%d-%H%M%S)"
  mkdir -p "$out"
  info "Analyzing $p"
  ( cd "$out" && "$ZEEK_BIN/zeek" -C -r "$p" local ) 2>&1 | tail -n 15
  if ! ls "$out"/conn.log "$out"/dns.log >/dev/null 2>&1 && ! ls "$out"/*.log >/dev/null 2>&1; then
    warn "No logs produced — capture may be empty, WPA-encrypted 802.11, or non-IP."
    return 1
  fi
  ok "Logs saved to $out"
  cmd_summary "$out"
}

cmd_doctor() {
  local i; i=$(current_iface)
  echo "=== tr-zeek doctor — $(date '+%F %T') ==="
  echo "arch       : $(dpkg --print-architecture)"
  echo "os         : $(. /etc/os-release 2>/dev/null; echo "${PRETTY_NAME:-?}") [${VERSION_CODENAME:-?} -> $(obs_dist)]" 2>/dev/null
  echo "kernel     : $(uname -r)"
  echo "ram        : $(awk '/MemTotal/{t=$2}/MemAvailable/{a=$2}END{printf "%d MB total, %d MB free", t/1024, a/1024}' /proc/meminfo)"
  echo "disk /opt  : $(df -h /opt | awk 'NR==2{print $4" free of "$2" ("$5" used)"}')"
  printf "internet   : "; curl -fsI --max-time 10 "$OBS_BASE/Release.key" >/dev/null 2>&1 && echo "OBS reachable" || echo "CAN'T reach download.opensuse.org"
  echo "repo list  : $([ -f "$LIST" ] && cat "$LIST" || echo 'none (direct-.deb install or not installed)')"
  echo "packages   :"; dpkg-query -W -f='   ${Package} ${Version} [${db:Status-Abbrev}]\n' 'zeek*' 2>/dev/null | grep -E '\[ii' || echo "   (none installed)"
  echo "binary     : $([ -x "$ZEEK_BIN/zeek" ] && "$ZEEK_BIN/zeek" --version 2>&1 || echo missing)"
  echo "iface      : $i ($(cat "/sys/class/net/$i/operstate" 2>/dev/null || echo MISSING))   AP=$(ap_iface) uplink=$(uplink_iface)"
  echo "service    : tr-zeek=$(systemctl is-active tr-zeek 2>/dev/null) boot=$(systemctl is-enabled tr-zeek 2>/dev/null) timer=$(systemctl is-active tr-zeek-cron.timer 2>/dev/null)"
  echo "process    : $(pgrep -a -x zeek 2>/dev/null || echo 'not running')"
  echo "suricata   : $(systemctl is-active suricata 2>/dev/null)"
  if installed && [ "$(id -u)" -eq 0 ]; then
    echo "--- zeekctl status ---"; "$ZEEK_BIN/zeekctl" status 2>&1 | tail -n 4
    echo "--- zeekctl check ---";  "$ZEEK_BIN/zeekctl" check 2>&1 | tail -n 6
  fi
  for f in stderr.log reporter.log; do
    [ -s "$SPOOL/$f" ] && { echo "--- $f (last 8) ---"; tail -n 8 "$SPOOL/$f"; }
  done
  echo "--- journal tr-zeek (last 8) ---"; journalctl -u tr-zeek -n 8 --no-pager 2>/dev/null || true
  [ -f "$APTLOG" ] && { echo "--- last repo apt log ---"; tail -n 6 "$APTLOG"; }
  return 0
}

usage() { sed -n '3p;6,16p' "$(readlink -f "$0")" | sed 's/^#  \{0,1\}//'; }

CMD="${1:-help}"; shift 2>/dev/null || true
case "$CMD" in
  install) cmd_install "$@" ;;
  start|restart) cmd_start "$@" ;;
  stop)    cmd_stop ;;
  status)  cmd_status ;;
  iface)   cmd_iface "$@" ;;
  ifaces)  cmd_ifaces ;;
  boot)    cmd_boot "$@" ;;
  summary) cmd_summary "$@" ;;
  read)    cmd_read "$@" ;;
  tail)    cmd_tail "$@" ;;
  doctor)  cmd_doctor ;;
  *)       usage ;;
esac
