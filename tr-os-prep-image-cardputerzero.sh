#!/usr/bin/env bash
# Tunnel R.A.T. OS - prep the SD for imaging/distribution.
# Wipes per-device secrets + personal data, clears logs/history, and arranges
# for a fresh identity (SSH host keys, machine-id) on first boot of a flash.
#
#   *** DESTRUCTIVE to local state ***  Run this only when you're making the
#   master image, as root, then power off and image the card. Don't run it on
#   your daily driver unless you mean to reset it.
#
#   sudo bash tr-os-prep-image-cardputerzero.sh
set -e
INSTALL_DIR=/opt/tunnel-rat

echo "[*] sanitizing Tunnel R.A.T. per-device state ..."
# TR secrets + personal data (new flash regenerates / re-enrolls these)
rm -f  "$INSTALL_DIR"/config/remote_api.key 2>/dev/null || true
rm -rf "$INSTALL_DIR"/comms/*   2>/dev/null || true     # vault, inbox, voice clips
rm -rf "$INSTALL_DIR"/ir/*      2>/dev/null || true     # saved IR captures
rm -rf "$INSTALL_DIR"/captures/* 2>/dev/null || true    # pcap/scan output
echo "[ok] cleared vault / api key / IR captures / captures"

# system identity -> regenerate on first boot
rm -f /etc/ssh/ssh_host_* 2>/dev/null || true
: > /etc/machine-id 2>/dev/null || true
rm -f /var/lib/dbus/machine-id 2>/dev/null || true

# first-boot unit: regenerate SSH host keys if missing, then self-disable
cat > /etc/systemd/system/tr-firstboot-ssh.service <<'EOF'
[Unit]
Description=Tunnel R.A.T. OS first-boot SSH host key regen
ConditionPathExists=!/etc/ssh/ssh_host_rsa_key
Before=ssh.service ssh.socket
[Service]
Type=oneshot
ExecStart=/usr/bin/ssh-keygen -A
ExecStartPost=/bin/systemctl disable tr-firstboot-ssh.service
RemainAfterExit=yes
[Install]
WantedBy=multi-user.target
EOF
systemctl enable tr-firstboot-ssh.service 2>/dev/null || true
echo "[ok] SSH host keys + machine-id will regenerate on first boot"

# logs, history, caches (shrinks the image, removes traces)
journalctl --rotate 2>/dev/null || true
journalctl --vacuum-time=1s 2>/dev/null || true
find /var/log -type f -exec sh -c ': > "$1"' _ {} \; 2>/dev/null || true
rm -f /root/.bash_history /home/*/.bash_history 2>/dev/null || true
apt-get clean 2>/dev/null || true
echo "[ok] logs / shell history / apt cache cleared"

echo
echo "[done] Image master is sanitized."
echo "   Now:  sudo poweroff   -> pull the SD -> image it on your PC"
echo "   (see TUNNEL-RAT-OS-IMAGING.md)"
