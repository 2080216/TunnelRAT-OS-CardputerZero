#!/usr/bin/env bash
# Tunnel R.A.T. - "BURN THE HOUSE DOWN" duress wipe (Cardputer Zero)
# ---------------------------------------------------------------------------
# Scorched earth, behind a duress code, under a flames cover:
#   0  flames start on the panel (theme colour) - everything they need is in RAM
#   1  vault key + LUKS header destroyed            -> encrypted data gone (instant)
#   2  partition table + boot partition overwritten -> device will NOT boot (seconds)
#   3  sensitive files shredded (captures, keys, wifi creds, histories, comms...)
#   4  the whole root partition overwritten with random data (minutes), reboot
# After this the SD card has to be re-flashed. There is no undo.
#
# Root only (HOME calls it via sudo -n; sudoers rule from the installer).
#   --armed                read the duress code on stdin, verify, BURN
#   --dry-run              flames + print the plan, touch NOTHING (code not needed)
#   --set-code             read new code (twice) on stdin; needs the old code first if one exists
#   --has-code             exit 0 if a code is set
#   --init-vault [MB]      create the encrypted data vault (LUKS file) + move captures/comms into it
#   --status               what would burn, is the vault present, etc.
set -u
INSTALL=/opt/tunnel-rat
CODEFILE=/etc/tunnel-rat/duress.sha256        # root-only, salted sha256
VAULT_IMG=$INSTALL/vault.img
VAULT_KEY=/etc/tunnel-rat/vault.key           # root-only
VAULT_MAP=tr-vault
VAULT_MNT=$INSTALL/data
FLAMES=$INSTALL/tr-flames-cardputerzero.py
LOG=/dev/shm/tr-burn.log

die(){ echo "burn: $*" >&2; exit 1; }
[ "$(id -u)" = 0 ] || die "root only"
mkdir -p /etc/tunnel-rat; chmod 700 /etc/tunnel-rat

hash_code(){ # hash_code SALT CODE
  printf '%s:%s' "$1" "$2" | sha256sum | cut -d' ' -f1; }

verify_code(){ # reads one line from stdin -> 0 ok / 1 bad / 2 none set
  [ -s "$CODEFILE" ] || return 2
  IFS= read -r code || return 1
  local salt stored; salt="$(cut -d: -f1 "$CODEFILE")"; stored="$(cut -d: -f2 "$CODEFILE")"
  [ "$(hash_code "$salt" "$code")" = "$stored" ]; }

root_dev(){ # -> whole disk the root fs lives on, e.g. /dev/mmcblk0
  local src; src="$(findmnt -no SOURCE / 2>/dev/null)"
  [ -n "$src" ] || return 1
  lsblk -no PKNAME "$src" 2>/dev/null | head -1 | sed 's|^|/dev/|'; }
root_part(){ findmnt -no SOURCE / 2>/dev/null; }
boot_part(){ findmnt -no SOURCE /boot/firmware 2>/dev/null || findmnt -no SOURCE /boot 2>/dev/null; }

# everything worth shredding BEFORE the big overwrite (order = most sensitive first)
sensitive_list(){
  cat <<LIST
$VAULT_KEY
$CODEFILE
$INSTALL/captures
$INSTALL/data
$INSTALL/comms
$INSTALL/config
$INSTALL/kismet
/var/log/kismet
/root/.ssh
/home/*/.ssh
/home/*/.bash_history
/root/.bash_history
/etc/NetworkManager/system-connections
/etc/wpa_supplicant
/var/lib/NetworkManager
/etc/ssh/ssh_host_*
/home/*/.wigle*
/home/*/.config
/var/log
LIST
}

plan(){
  local disk part boot; disk="$(root_dev)"; part="$(root_part)"; boot="$(boot_part)"
  echo "  flames:          $FLAMES $( [ -f "$FLAMES" ] && echo ok || echo MISSING)"
  echo "  vault:           $( [ -f "$VAULT_IMG" ] && echo "$VAULT_IMG + key -> luksErase + shred" || echo "none (set up with --init-vault)")"
  echo "  disk:            ${disk:-?}   root: ${part:-?}   boot: ${boot:-?}"
  echo "  step 1  kill vault key/header"
  echo "  step 2  urandom -> first 64 MiB of $disk (partition table) + all of ${boot:-boot} + last 1 MiB (GPT backup)"
  echo "  step 3  shred:"; sensitive_list | sed 's/^/           /'
  echo "  step 4  urandom -> all of ${part:-root} (minutes), then reboot into a brick"
}

start_flames(){
  [ -f "$FLAMES" ] || return
  # warm the interpreter + numpy into RAM before the storage goes away
  ( cd /dev/shm && exec /usr/bin/python3 "$FLAMES" "${1:-0}" ) >/dev/null 2>&1 &
  FLAMES_PID=$!
  sleep 1.5
}

burn(){
  local disk part boot; disk="$(root_dev)"; part="$(root_part)"; boot="$(boot_part)"
  case "$disk" in /dev/mmcblk*|/dev/sd*|/dev/nvme*) ;; *) die "refusing: cannot identify the boot disk ($disk)";; esac
  [ -b "$disk" ] && [ -b "$part" ] || die "refusing: $disk / $part are not block devices"
  # pull the tools we need into RAM: once the root fs is shredded, no new execs
  mkdir -p /dev/shm/b && cp /bin/dd /usr/bin/shred /bin/sync /bin/sleep /dev/shm/b/ 2>/dev/null
  cp /usr/sbin/cryptsetup /dev/shm/b/ 2>/dev/null || true
  export PATH=/dev/shm/b:$PATH
  : > "$LOG"
  start_flames 0
  swapoff -a 2>/dev/null || true
  sync
  # 1. vault: key + header first = instant loss of everything inside
  if [ -f "$VAULT_IMG" ]; then
    cryptsetup close "$VAULT_MAP" 2>/dev/null || umount -l "$VAULT_MNT" 2>/dev/null
    [ -f "$VAULT_KEY" ] && shred -n 2 -z -u "$VAULT_KEY" 2>>"$LOG"
    dd if=/dev/urandom of="$VAULT_IMG" bs=1M count=16 conv=notrunc,fsync 2>>"$LOG"   # LUKS header + keyslots
  fi
  echo "1 vault dead $(date +%T)" >>"$LOG"
  # 2. partition table + boot partition + GPT backup: the device is unbootable from here
  dd if=/dev/urandom of="$disk" bs=1M count=64 conv=fsync 2>>"$LOG"
  [ -n "$boot" ] && [ -b "$boot" ] && dd if=/dev/urandom of="$boot" bs=4M conv=fsync 2>>"$LOG"
  local sz; sz="$(blockdev --getsize64 "$disk" 2>/dev/null || echo 0)"
  [ "$sz" -gt 2097152 ] && dd if=/dev/urandom of="$disk" bs=1M count=1 seek=$(( sz / 1048576 - 1 )) conv=fsync 2>>"$LOG"
  echo "2 boot dead $(date +%T)" >>"$LOG"
  sync
  # 3. sensitive files (while the root fs still works enough to find them)
  sensitive_list | while IFS= read -r pat; do
    for p in $pat; do
      [ -e "$p" ] || continue
      if [ -d "$p" ]; then
        find "$p" -type f -exec shred -n 1 -z -u {} + 2>>"$LOG"
      else
        shred -n 1 -z -u "$p" 2>>"$LOG"
      fi
    done
  done
  sync
  echo "3 shredded $(date +%T)" >>"$LOG"
  # 4. the rest: overwrite the whole root partition under our own feet. dd is
  #    already running from RAM; the flames keep burning from RAM.
  dd if=/dev/urandom of="$part" bs=4M conv=fsync 2>/dev/null
  sync
  echo 1 > /proc/sys/kernel/sysrq 2>/dev/null
  echo b > /proc/sysrq-trigger 2>/dev/null
  reboot -f 2>/dev/null
}

case "${1:-}" in
  --has-code)  [ -s "$CODEFILE" ] ;;
  --status)    plan; echo "  duress code: $( [ -s "$CODEFILE" ] && echo set || echo NOT SET)" ;;
  --set-code)
    if [ -s "$CODEFILE" ]; then
      verify_code || die "old code wrong"
    fi
    IFS= read -r new1 || die "no code"; IFS= read -r new2 || die "no confirm"
    [ "$new1" = "$new2" ] || die "codes differ"
    [ ${#new1} -ge 4 ] || die "code too short (4+ chars)"
    salt="$(head -c 16 /dev/urandom | od -An -tx1 | tr -d ' \n')"
    printf '%s:%s\n' "$salt" "$(hash_code "$salt" "$new1")" > "$CODEFILE"; chmod 600 "$CODEFILE"
    echo "duress code set" ;;
  --dry-run)
    echo "DRY RUN - nothing is touched. The real thing would:"; plan
    start_flames 8; wait "$FLAMES_PID" 2>/dev/null
    for t in /dev/tty0 /dev/tty1; do python3 - "$t" <<'PY' 2>/dev/null
import sys,os,fcntl
t=os.open(sys.argv[1],os.O_RDWR); fcntl.ioctl(t,0x4B3A,0x00); os.close(t)
PY
    done
    echo "dry run done" ;;
  --init-vault)
    MB="${2:-1024}"
    command -v cryptsetup >/dev/null 2>&1 || die "cryptsetup not installed (sudo apt install cryptsetup)"
    [ -f "$VAULT_IMG" ] && die "vault already exists at $VAULT_IMG"
    head -c 64 /dev/urandom > "$VAULT_KEY"; chmod 600 "$VAULT_KEY"
    fallocate -l "${MB}M" "$VAULT_IMG" || dd if=/dev/zero of="$VAULT_IMG" bs=1M count="$MB"
    cryptsetup luksFormat -q --type luks2 "$VAULT_IMG" "$VAULT_KEY" || die "luksFormat failed"
    cryptsetup open "$VAULT_IMG" "$VAULT_MAP" --key-file "$VAULT_KEY" || die "open failed"
    mkfs.ext4 -q -L TRVAULT "/dev/mapper/$VAULT_MAP"
    mkdir -p "$VAULT_MNT"; mount "/dev/mapper/$VAULT_MAP" "$VAULT_MNT"
    # move the sensitive dirs inside and leave symlinks behind
    for d in captures comms kismet; do
      if [ -d "$INSTALL/$d" ] && [ ! -L "$INSTALL/$d" ]; then
        mv "$INSTALL/$d" "$VAULT_MNT/$d" && ln -s "$VAULT_MNT/$d" "$INSTALL/$d"
      elif [ ! -e "$INSTALL/$d" ]; then
        mkdir -p "$VAULT_MNT/$d" && ln -s "$VAULT_MNT/$d" "$INSTALL/$d"
      fi
    done
    chown -R "${SUDO_USER:-pi}" "$VAULT_MNT" 2>/dev/null || true
    # auto-open at boot
    cat > /etc/systemd/system/tr-vault.service <<SVC
[Unit]
Description=Tunnel R.A.T. encrypted data vault
DefaultDependencies=no
After=local-fs.target
Before=tunnel-rat-console.service tunnel-rat-dashboard.service
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/sbin/cryptsetup open $VAULT_IMG $VAULT_MAP --key-file $VAULT_KEY
ExecStart=/bin/mount /dev/mapper/$VAULT_MAP $VAULT_MNT
ExecStop=/bin/umount $VAULT_MNT
ExecStop=/usr/sbin/cryptsetup close $VAULT_MAP
[Install]
WantedBy=multi-user.target
SVC
    systemctl daemon-reload; systemctl enable tr-vault.service >/dev/null 2>&1
    echo "vault ready: $VAULT_MNT (${MB} MB, LUKS2, key $VAULT_KEY). captures/comms/kismet now live inside it." ;;
  --armed)
    verify_code; rc=$?
    [ $rc = 2 ] && die "no duress code set"
    [ $rc = 0 ] || { sleep 2; die "wrong code"; }
    burn ;;
  *) echo "usage: $0 --armed | --dry-run | --set-code | --has-code | --init-vault [MB] | --status"; exit 2 ;;
esac
