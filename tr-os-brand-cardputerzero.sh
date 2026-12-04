#!/usr/bin/env bash
# Tunnel R.A.T. OS - branding layer for the Cardputer Zero.
# Turns the working install into its own OS identity: hostname, os-release,
# a release file, and a login banner (MOTD + issue). Idempotent + reversible
# (originals are backed up with a .trbak suffix). Run as root.
set -e
TR_NAME="Tunnel R.A.T. OS"
TR_VERSION="1.0"
TR_CHANNEL="cyberchuck01"
HOST="tunnelrat"

# --- hostname ---------------------------------------------------------------
OLD_HOST="$(cat /etc/hostname 2>/dev/null || echo cardputerzero)"
echo "$HOST" > /etc/hostname
if grep -q "127.0.1.1" /etc/hosts 2>/dev/null; then
  sed -i "s/127.0.1.1.*/127.0.1.1\t$HOST/" /etc/hosts
else
  printf '127.0.1.1\t%s\n' "$HOST" >> /etc/hosts
fi
hostnamectl set-hostname "$HOST" 2>/dev/null || true
echo "[ok] hostname: $OLD_HOST -> $HOST"

# --- dedicated release file -------------------------------------------------
cat > /etc/tunnel-rat-os-release <<EOF
NAME="$TR_NAME"
VERSION="$TR_VERSION"
ID=tunnel-rat-os
PRETTY_NAME="$TR_NAME $TR_VERSION"
CHANNEL="$TR_CHANNEL"
BASE="M5Stack CardputerZero / Raspberry Pi CM0"
EOF
echo "[ok] /etc/tunnel-rat-os-release written"

# --- os-release branding (keep the base ID; add TR identity) ----------------
if [ -f /etc/os-release ] && ! grep -q 'Tunnel R.A.T. OS' /etc/os-release; then
  cp /etc/os-release /etc/os-release.trbak 2>/dev/null || true
  {
    echo ''
    echo '# --- Tunnel R.A.T. OS ---'
    echo "TR_OS_NAME=\"$TR_NAME\""
    echo "TR_OS_VERSION=\"$TR_VERSION\""
    echo "TR_OS_CHANNEL=\"$TR_CHANNEL\""
  } >> /etc/os-release
  echo "[ok] /etc/os-release branded"
fi

# --- login banner (MOTD + issue) --------------------------------------------
[ -f /etc/motd ] && [ ! -f /etc/motd.trbak ] && cp /etc/motd /etc/motd.trbak
cat > /etc/motd <<'BANNER'

 _____                   _   ___    _ _____
|_   _|  _ _ _  _ _  ___| | | _ \  /_\_   _|
  | || || | ' \| ' \/ -_) | |   / / _ \| |
  |_| \_,_|_||_|_||_\___|_| |_|_\/_/ \_\_|
        T U N N E L   R . A . T .   O S
        cyberchuck01  -  CardputerZero
BANNER
echo "[ok] MOTD banner set"

# issue (shown at the login prompt / console) - keep it short
cp /etc/motd /etc/issue 2>/dev/null || true
printf '\n' >> /etc/issue

echo
echo "[done] Tunnel R.A.T. OS branding applied. New shell sessions show it;"
echo "       the hostname change takes full effect after a reboot."
