#!/usr/bin/env bash
# =============================================================================
#  Tunnel R.A.T. OS — CardputerZero  ::  release image builder
#
#  Turns a finished, verified SD card into a flashable release:
#      tunnel-rat-os-cardputerzero-YYYYMMDD.img.xz   (+ .sha256)
#  that anyone can write with Raspberry Pi Imager / Balena Etcher — same idea
#  as the NanoPi "ready-to-flash image" plan, done for the Cardputer first.
#
#  Two halves, two machines:
#
#   1) ON THE CARDPUTER (as root)         sudo bash $0 --prep
#      Scrubs the install so it's clean for strangers: apt cache, logs,
#      shell history, WiFi passwords, SSH host keys (regenerated on first
#      boot), the remote API key (regenerated), your PGP/comms vaults,
#      captures and media.  Installs a first-boot service that expands the
#      root filesystem to the new card.  Zero-fills free space so the image
#      compresses small.  Then: sudo poweroff, pull the SD.
#
#   2) ON A LINUX PC / WSL2 (as root)
#        bash $0 --capture /dev/sdX                 read the SD -> .img, shrink, xz
#        bash $0 --shrink  some-file.img            shrink + xz an image you already read
#      Windows flow: read the SD with Win32DiskImager ("Read" to a .img),
#      then in WSL2:  sudo bash $0 --shrink /mnt/c/Users/cgese/Downloads/cz.img
#      Needs: sfdisk+losetup (util-linux), e2fsck/resize2fs (e2fsprogs), xz.
#
#  --prep keeps: the OS install itself, hostname, theme, boot target, the AP
#  config (default passphrase), user 'pi' (password unchanged — tell users
#  the default and to change it).
# =============================================================================
set -Eeuo pipefail
INSTALL_DIR=/opt/tunnel-rat
DEVICE=cardputerzero
OUT_DIR="${OUT_DIR:-$PWD}"
STAMP="$(date +%Y%m%d)"
GRN='\033[1;32m'; CYN='\033[1;36m'; YLW='\033[1;33m'; RED='\033[1;31m'; RST='\033[0m'
log(){ echo -e "${GRN}[+]${RST} $*"; }; info(){ echo -e "${CYN}[*]${RST} $*"; }
warn(){ echo -e "${YLW}[!]${RST} $*"; }; die(){ echo -e "${RED}[x]${RST} $*" >&2; exit 1; }
[[ $EUID -eq 0 ]] || die "run as root (sudo)"

usage(){ sed -n '2,33p' "$0" | sed 's/^# \{0,2\}//'; exit 0; }

# -----------------------------------------------------------------------------
prep() {
  [[ -d "$INSTALL_DIR" ]] || die "no $INSTALL_DIR here — run --prep ON the Cardputer after the OS installer."
  U="${SUDO_USER:-pi}"; H="$(getent passwd "$U" | cut -d: -f6)"
  echo; warn "This scrubs personal data from THIS device to make a public image."
  warn "Captures, media, comms/PGP vaults, WiFi passwords and logs will be deleted."
  read -r -p "Type YES to continue: " ans; [[ "$ans" == "YES" ]] || die "aborted"

  info "stopping services"
  systemctl stop tunnel-rat-dashboard kismet suricata zeek hostapd dnsmasq 2>/dev/null || true

  info "removing personal data"
  rm -rf "$INSTALL_DIR"/captures/* "$INSTALL_DIR"/media/* "$INSTALL_DIR"/comms "$INSTALL_DIR"/pgp \
         "$INSTALL_DIR"/logs/* "$INSTALL_DIR"/config/remote_api.key "$INSTALL_DIR"/config/no-session 2>/dev/null || true
  mkdir -p "$INSTALL_DIR"/captures/{bettercap,tcpdump,kismet,wifi,bluetooth,sdr,adsb,suricata,sighting} "$INSTALL_DIR"/media "$INSTALL_DIR"/logs
  chown -R "$U":"$U" "$INSTALL_DIR"/captures "$INSTALL_DIR"/media "$INSTALL_DIR"/logs 2>/dev/null || true
  rm -f "$H"/.bash_history "$H"/.python_history "$H"/.lesshst "$H"/.wget-hsts /root/.bash_history 2>/dev/null || true
  rm -rf "$H"/.cache/* /root/.cache/* "$H"/.gnupg /root/.gnupg "$H"/.ssh/known_hosts 2>/dev/null || true
  # WiFi: drop every saved network except the tunnel-rat-eth profile
  if command -v nmcli >/dev/null 2>&1; then
    while IFS=: read -r name type; do
      [[ "$type" == *wireless* ]] && nmcli con delete "$name" >/dev/null 2>&1 && info "  removed wifi profile: $name"
    done < <(nmcli -t -f NAME,TYPE con show 2>/dev/null)
  fi
  rm -f /etc/wpa_supplicant/wpa_supplicant*.conf.tr-os.bak 2>/dev/null || true
  # kismet/wigle creds, if any
  rm -f "$H"/.kismet/kismet_httpd.conf "$INSTALL_DIR"/config/wigle* 2>/dev/null || true

  info "apt + journal cleanup"
  apt-get clean >/dev/null 2>&1 || true
  rm -rf /var/lib/apt/lists/* /var/tmp/* /tmp/* 2>/dev/null || true
  journalctl --rotate >/dev/null 2>&1 || true; journalctl --vacuum-time=1s >/dev/null 2>&1 || true
  find /var/log -type f \( -name '*.gz' -o -name '*.1' -o -name '*.old' \) -delete 2>/dev/null || true
  find /var/log -type f -exec truncate -s0 {} \; 2>/dev/null || true

  info "SSH host keys + machine-id -> regenerated on first boot"
  rm -f /etc/ssh/ssh_host_* ; : > /etc/machine-id; rm -f /var/lib/dbus/machine-id
  cat >/etc/systemd/system/tunnel-rat-firstboot.service <<'FB'
[Unit]
Description=Tunnel R.A.T. OS first boot (ssh keys, machine-id, expand rootfs)
Before=ssh.service sshd.service tunnel-rat-dashboard.service getty@tty1.service
After=local-fs.target
ConditionPathExists=/etc/tunnel-rat-firstboot
[Service]
Type=oneshot
ExecStart=/opt/tunnel-rat/tr-firstboot.sh
RemainAfterExit=yes
[Install]
WantedBy=multi-user.target
FB
  cat >"$INSTALL_DIR/tr-firstboot.sh" <<'FBS'
#!/bin/sh
# Tunnel R.A.T. OS — runs once on the first boot of a freshly flashed card.
systemd-machine-id-setup 2>/dev/null || true
dpkg-reconfigure -f noninteractive openssh-server >/dev/null 2>&1 || ssh-keygen -A
# expand the root partition + filesystem to fill the new card
ROOT_DEV="$(findmnt -n -o SOURCE / )"                       # e.g. /dev/mmcblk0p2
DISK="$(lsblk -no PKNAME "$ROOT_DEV" 2>/dev/null)"; PART="${ROOT_DEV##*p}"
if [ -n "$DISK" ] && [ -n "$PART" ]; then
  if command -v growpart >/dev/null 2>&1; then growpart "/dev/$DISK" "$PART" >/dev/null 2>&1 || true
  else echo ",+" | sfdisk --no-reread -N "$PART" "/dev/$DISK" >/dev/null 2>&1 || true; partx -u "/dev/$DISK" 2>/dev/null || true; fi
  resize2fs "$ROOT_DEV" >/dev/null 2>&1 || true
fi
# fresh remote API key is minted by the dashboard on its first start
rm -f /etc/tunnel-rat-firstboot
systemctl disable tunnel-rat-firstboot.service >/dev/null 2>&1 || true
exit 0
FBS
  chmod 755 "$INSTALL_DIR/tr-firstboot.sh"; touch /etc/tunnel-rat-firstboot
  systemctl daemon-reload; systemctl enable tunnel-rat-firstboot.service >/dev/null 2>&1
  apt-get install -y cloud-guest-utils >/dev/null 2>&1 || true   # growpart (optional)

  info "release stamp"
  sed -i "s/^TR_OS_BUILD=.*/TR_OS_BUILD=\"${STAMP}\"/" "$INSTALL_DIR/config/os-release" 2>/dev/null || true
  echo "status" > "$INSTALL_DIR/config/boot-target"

  info "zero-filling free space (makes the .xz small — takes a few minutes)"
  sync; fstrim -v / 2>/dev/null || true
  dd if=/dev/zero of=/zero.fill bs=4M status=progress 2>/dev/null || true; rm -f /zero.fill; sync
  # swapfile: keep the file (installer expects it) but zero it so it compresses
  if [[ -f /swapfile ]]; then
    swapoff /swapfile 2>/dev/null || true
    dd if=/dev/zero of=/swapfile bs=1M count=2048 status=none 2>/dev/null || true
    chmod 600 /swapfile; mkswap /swapfile >/dev/null 2>&1 || true
  fi
  echo
  log "prep done. Now:   sudo poweroff   -> pull the SD -> read it on a PC -> $0 --shrink"
  warn "Don't boot this card again before imaging, or the first-boot flag + keys get consumed."
}

# -----------------------------------------------------------------------------
need(){ command -v "$1" >/dev/null 2>&1 || die "missing tool: $1  (apt install $2)"; }

shrink() {
  IMG="$1"; [[ -f "$IMG" ]] || die "no such image: $IMG"
  need sfdisk util-linux; need e2fsck e2fsprogs; need resize2fs e2fsprogs; need losetup util-linux; need xz xz-utils
  info "image: $IMG ($(du -h "$IMG" | cut -f1))"
  # last partition = rootfs (ext4) on Pi images.  sfdisk ships with util-linux
  # everywhere (WSL2 included), so no parted needed.
  LAST="$(sfdisk -d "$IMG" | grep -E '^[^ ]+ *: *start=' | tail -n1)"
  PN="$(echo "$LAST" | awk '{print $1}' | sed -E 's/.*[^0-9]([0-9]+)$/\1/')"
  SSTART="$(echo "$LAST" | sed -E 's/.*start= *([0-9]+).*/\1/')"
  PSTART=$(( SSTART * 512 ))
  LOOP="$(losetup -f --show -o "$PSTART" "$IMG")"
  trap 'losetup -d "$LOOP" 2>/dev/null || true' EXIT
  info "rootfs = partition $PN, sector $SSTART, on $LOOP"
  e2fsck -fy "$LOOP" >/dev/null 2>&1 || warn "e2fsck reported fixes"
  BLK="$(tune2fs -l "$LOOP" | awk -F: '/Block size/{gsub(/ /,"",$2);print $2}')"
  MINBLK="$(resize2fs -P "$LOOP" 2>/dev/null | awk -F: '{gsub(/ /,"",$2);print $2}')"
  NEWBLK=$(( MINBLK + (256*1024*1024)/BLK ))          # +256MB headroom for first boot
  info "shrinking filesystem to ${NEWBLK} blocks of ${BLK}B"
  resize2fs -p "$LOOP" "$NEWBLK" >/dev/null 2>&1 || die "resize2fs failed"
  losetup -d "$LOOP"; trap - EXIT
  NEWSECT=$(( (NEWBLK * BLK + 511) / 512 ))
  echo ",${NEWSECT}" | sfdisk --no-reread --no-tell-kernel -N "$PN" "$IMG" >/dev/null 2>&1 || die "sfdisk resizepart failed"
  truncate -s $(( (SSTART + NEWSECT) * 512 + 4*1024*1024 )) "$IMG"
  log "shrunk image: $(du -h "$IMG" | cut -f1)"
  OUT="$OUT_DIR/tunnel-rat-os-${DEVICE}-${STAMP}.img"
  [[ "$IMG" == "$OUT" ]] || mv "$IMG" "$OUT"
  info "compressing (xz -T0 -6) …"
  xz -T0 -6 -f "$OUT"
  ( cd "$OUT_DIR" && sha256sum "$(basename "$OUT").xz" > "$(basename "$OUT").xz.sha256" )
  echo; log "release ready:"
  ls -la "$OUT.xz" "$OUT.xz.sha256"
  echo "  flash with Raspberry Pi Imager (Use custom) or Balena Etcher."
  echo "  first boot: ~1 min longer (ssh keys, rootfs expand), then the rat splash -> status screen."
}

capture() {
  DEV="$1"; [[ -b "$DEV" ]] || die "not a block device: $DEV  (lsblk to find the SD)"
  need dd coreutils
  for p in "$DEV"*; do umount "$p" 2>/dev/null || true; done
  RAW="$OUT_DIR/tunnel-rat-os-${DEVICE}-${STAMP}.img"
  info "reading $DEV -> $RAW (whole card; shrink follows)"
  dd if="$DEV" of="$RAW" bs=4M status=progress conv=fsync
  sync; shrink "$RAW"
}

case "${1:-}" in
  --prep)    prep ;;
  --shrink)  shrink "${2:?image path}" ;;
  --capture) capture "${2:?/dev/sdX}" ;;
  *) usage ;;
esac
