#!/usr/bin/env bash
# Tunnel R.A.T. OS - direct-to-panel console boot (Cardputer Zero)
# ---------------------------------------------------------------------------
# WHY: labwc never drives the SPI panel on this image - it lands on a phantom
# 1920x1080 "headless" output, so no Wayland window can appear on the real
# screen. M5's apps + fb_load reach the panel by drawing STRAIGHT to DRM/KMS
# (/dev/dri/card1). So we do the same: run the HOME/TUI on a text VT pinned to
# the panel, and play the intro straight to the framebuffer.
#
# BOOT HANDOFF (the fix for the black gap): tr-static.service is already
# running from early boot and paints TV snow to fb0 the instant panel-mipi-dbi
# takes the panel (~19.6s). The intro player then kills the static, paints the
# rat frame and animates - ALL via fbdev, so there is no DRM modeset (and no
# blue blink) anywhere in the chain. Power-on firmware rat -> static ->
# rat -> animation -> HOME.
# fb_load (M5's DRM logo holder) is MASKED again: it used to bridge the gap but
# it showed a stale BMP and its release caused a ~1s blue re-modeset.
#
# A plain getty won't work here: `console=tty1` makes systemd refuse to spawn
# a login getty on tty1. So we move the kernel console off tty1 and run the
# launcher as a dedicated service that owns tty1 and forces it to the front.
#
#   sudo bash tr-os-console-cardputerzero.sh            # apply
#   sudo bash tr-os-console-cardputerzero.sh --revert   # back to M5 graphical boot
#   sudo TR_FBROT=1 bash tr-os-console-cardputerzero.sh # force console rotation 0..3
# ---------------------------------------------------------------------------
set -e
U="${SUDO_USER:-pi}"
UID_="$(id -u "$U")"
HOME_="$(getent passwd "$U" | cut -d: -f6)"
INSTALL_DIR=/opt/tunnel-rat
DEV=cardputerzero
INTRO="$INSTALL_DIR/tr-intro-${DEV}.mp4"
LAUNCH="$INSTALL_DIR/tr-console-${DEV}.sh"
RUN="sudo -u $U XDG_RUNTIME_DIR=/run/user/$UID_"
SRC="$(cd "$(dirname "$0")" && pwd)"
CFG=/boot/firmware/cmdline.txt; [ -f "$CFG" ] || CFG=/boot/cmdline.txt
SVC=/etc/systemd/system/tunnel-rat-console.service
INTRO_SVC=/etc/systemd/system/tunnel-rat-intro.service
GETTY_DROPIN=/etc/systemd/system/getty@tty1.service.d/tunnel-rat.conf
FBLOAD_DROPIN=/etc/systemd/system/fb_load.service.d/tunnel-rat.conf

# ---------------------------------------------------------------- revert ----
if [ "${1:-}" = "--revert" ]; then
  echo "[*] reverting to M5 graphical boot ..."
  systemctl disable --now tunnel-rat-console.service 2>/dev/null || true
  systemctl disable --now tunnel-rat-intro.service 2>/dev/null || true
  systemctl disable --now tr-static.service 2>/dev/null || true
  rm -f /etc/systemd/system/tr-static.service
  rm -f "$SVC" "$INTRO_SVC" "$GETTY_DROPIN" "$INSTALL_DIR/tr-intro-play.sh"
  rm -f /etc/udev/rules.d/99-tunnel-rat-intro.rules; udevadm control --reload 2>/dev/null || true
  # hand the boot logo back to M5: drop our fb_load override, restore its default
  rm -f "$FBLOAD_DROPIN" 2>/dev/null || true
  systemctl set-default graphical.target
  systemctl enable lightdm 2>/dev/null || true
  systemctl unmask fb_load.service 2>/dev/null || true
  systemctl daemon-reload
  $RUN systemctl --user enable APPLaunch.service 2>/dev/null || true
  # restore cmdline: console back to tty1, drop our extras
  sed -i 's/console=tty3/console=tty1/g' "$CFG"
  sed -i 's/ fbcon=rotate:[0-9]//g; s/ *quiet//g; s/ *logo.nologo//g; s/ *vt.global_cursor_default=0//g' "$CFG"
  grep -qw fbcon=map:off "$CFG" || sed -i '1 s/$/ fbcon=map:off/' "$CFG"
  [ -f "$HOME_/.bash_profile" ] && sed -i '/# >>> Tunnel R.A.T. console >>>/,/# <<< Tunnel R.A.T. console <<</d' "$HOME_/.bash_profile"
  systemctl daemon-reload
  echo "[done] reverted. Reboot: M5 graphical boot returns."
  exit 0
fi

# -------------------------------------------------- 1. text-console boot ----
systemctl set-default multi-user.target
systemctl disable lightdm 2>/dev/null || true
$RUN systemctl --user disable --now APPLaunch.service 2>/dev/null || true
# fb_load (M5 DRM logo holder) stays MASKED: tr-static + the fb player cover
# the gap now, and fb_load's DRM release caused a blue blink (see section 3).
rm -f "$FBLOAD_DROPIN" 2>/dev/null || true
systemctl disable fb_load.service 2>/dev/null || true
systemctl mask fb_load.service 2>/dev/null || true
# clean up earlier attempts so they can't interfere
rm -f "$GETTY_DROPIN" "$HOME_/.config/labwc/autostart" "$HOME_/.config/labwc/rc.xml" 2>/dev/null || true
[ -f "$HOME_/.bash_profile" ] && sed -i '/# >>> Tunnel R.A.T. console >>>/,/# <<< Tunnel R.A.T. console <<</d' "$HOME_/.bash_profile"
echo "[ok] boot target -> multi-user; lightdm/APPLaunch off; fb_load masked (static covers the gap)"

# -------------------------------------------- 2. console ON the SPI panel ---
# fb0 IS the panel (panel-mipi-dbi), so no map needed. Move the kernel console
# OFF tty1 (to tty3) so our TUI owns tty1 cleanly, and quiet the boot. Rotation
# tunable via TR_FBROT. The DRM intro is always upright regardless.
cp "$CFG" "$CFG.trbak.$(date +%s)"
sed -i 's/console=tty1/console=tty3/g' "$CFG"
sed -i 's/ *fbcon=map:off//g; s/ fbcon=rotate:[0-9]//g' "$CFG"
grep -qw quiet "$CFG"                      || sed -i '1 s/$/ quiet/' "$CFG"
grep -qw logo.nologo "$CFG"                || sed -i '1 s/$/ logo.nologo/' "$CFG"
grep -qw vt.global_cursor_default=0 "$CFG" || sed -i '1 s/$/ vt.global_cursor_default=0/' "$CFG"
[ -n "${TR_FBROT:-}" ] && sed -i "1 s/\$/ fbcon=rotate:$TR_FBROT/" "$CFG"
echo "[ok] kernel console -> tty3; panel VT (tty1) reserved for the TUI${TR_FBROT:+, fbcon rotate:$TR_FBROT}"

# --------------------------------------------- 3. boot intro (early, panel) -
# Direct FRAMEBUFFER animation: pre-rendered RGB565 frames written straight to
# /dev/fb0. No decoder startup, so the first frame lands in ~0.5s.
FRAMES="$INSTALL_DIR/tr-frames-${DEV}.bin.gz"
[ -f "$SRC/tr-fbanim-${DEV}.py" ]       && install -D -m0755 "$SRC/tr-fbanim-${DEV}.py" "$INSTALL_DIR/tr-fbanim-${DEV}.py"
[ -f "$SRC/tr-frames-${DEV}.bin.gz" ]   && install -D -m0644 "$SRC/tr-frames-${DEV}.bin.gz" "$FRAMES"
[ -f "$SRC/tr-ratframe-${DEV}.bin" ]     && install -D -m0644 "$SRC/tr-ratframe-${DEV}.bin" "$INSTALL_DIR/tr-ratframe-${DEV}.bin"
# static sound (TV-static WAV played under the snow)
[ -f "$SRC/tr-static-${DEV}.wav" ] && install -D -m0644 "$SRC/tr-static-${DEV}.wav" "$INSTALL_DIR/tr-static-${DEV}.wav" && echo "[ok] static sound installed"
# splash soundtrack: any tr-intro-cardputerzero.{wav,mp3,ogg,m4a,flac} next to the installer
for ext in wav mp3 ogg m4a flac; do
  if [ -f "$SRC/tr-intro-${DEV}.$ext" ]; then
    if [ "$ext" = wav ]; then install -D -m0644 "$SRC/tr-intro-${DEV}.wav" "$INSTALL_DIR/tr-intro-${DEV}.wav"
    elif command -v ffmpeg >/dev/null 2>&1; then ffmpeg -y -loglevel error -i "$SRC/tr-intro-${DEV}.$ext" -ac 2 -ar 48000 -sample_fmt s16 "$INSTALL_DIR/tr-intro-${DEV}.wav"
    else echo "[warn] tr-intro-${DEV}.$ext found but no ffmpeg to convert it - supply a .wav"; fi
    [ -f "$SRC/tr-intro-${DEV}.$ext.at" ] && install -D -m0644 "$SRC/tr-intro-${DEV}.$ext.at" "$INSTALL_DIR/tr-intro-${DEV}.wav.at"
    [ -f "$SRC/tr-intro-${DEV}.wav.at" ] && install -D -m0644 "$SRC/tr-intro-${DEV}.wav.at" "$INSTALL_DIR/tr-intro-${DEV}.wav.at"
    [ -f "$INSTALL_DIR/tr-intro-${DEV}.wav" ] && echo "[ok] splash soundtrack installed (starts at $(cat "$INSTALL_DIR/tr-intro-${DEV}.wav.at" 2>/dev/null || echo 0)s)"; break
  fi
done
# the static painter: runs as tr-static.service from EARLY boot, snow
# pre-built, polling for the moment panel-mipi-dbi takes fb0 (~19.6s) and
# painting within ~50ms of it. It keeps going until the intro player stops it
# (just before it paints the rat). NOT udev RUN+= any more: python cold-start
# in the boot I/O storm took ~3s (blue panel meanwhile) and udev held card1
# back from systemd until it exited, delaying fb_load too.
[ -f "$SRC/tr-ratwrite-${DEV}.py" ]      && install -D -m0755 "$SRC/tr-ratwrite-${DEV}.py" "$INSTALL_DIR/tr-ratwrite-${DEV}.py"
[ -f "$INSTALL_DIR/tr-fbanim-${DEV}.py" ] && echo "[ok] fb animation player installed" || echo "[warn] fbanim player missing"
[ -f "$FRAMES" ] && echo "[ok] animation frames installed ($(du -h "$FRAMES" | cut -f1))" || echo "[warn] animation frames missing"
rm -f "$INSTALL_DIR/tr-bootmovie-${DEV}.mp4" 2>/dev/null || true   # old stepped movie, gone

# find the panel's DRM .device unit (card1) so we can order against it
CARD_DEV="$(systemctl list-units --type=device --all 2>/dev/null | grep -oE 'dev-dri-card1\.device' | head -1)"
[ -n "$CARD_DEV" ] || CARD_DEV="dev-dri-card1.device"

# --- (fb_load handoff removed) --------------------------------------------
# The DRM rat hold is gone: static (fbdev) runs until the player (fbdev) takes
# over, so nothing re-modesets the panel in between.
# the intro launcher: just runs the player. The player stops tr-static, paints
# the rat frame to fb0, then animates - static -> rat -> animation, no blip.
cat > "$INSTALL_DIR/tr-intro-play.sh" <<EOF
#!/bin/sh
# the player paints the rat + runs the animation, then a short static burst
# just before HOME takes the panel. The burst is hard-bounded by timeout so it
# can never delay boot.
F="$FRAMES"
[ -f "\$F" ] && /usr/bin/python3 "$INSTALL_DIR/tr-fbanim-${DEV}.py" "\$F" >/dev/null 2>&1
TR_STATIC_MODE=gray TR_STATIC_FPS=20 TR_STATIC_MAX=1.5 timeout 1.6 /usr/bin/python3 "$INSTALL_DIR/tr-ratwrite-${DEV}.py" >/dev/null 2>&1
exit 0
EOF
chmod +x "$INSTALL_DIR/tr-intro-play.sh"

cat > "$INTRO_SVC" <<EOF
[Unit]
Description=Tunnel R.A.T. boot intro (panel, direct framebuffer)
After=$CARD_DEV tr-static.service
Wants=$CARD_DEV
Before=tunnel-rat-console.service

[Service]
Type=oneshot
ExecStart=$INSTALL_DIR/tr-intro-play.sh
TimeoutStartSec=60
StandardInput=null
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable tunnel-rat-intro.service >/dev/null 2>&1 || true
# udev trigger: the INSTANT the panel's card1 appears (~19.6s):
#   pull the intro (kills the static, paints the rat, animates). No RUN+= here
#   on purpose - anything run from udev delays systemd seeing card1 (and so
#   the intro) until it exits.
#   The static itself is tr-static.service (below), already running by now.
cat > /etc/udev/rules.d/99-tunnel-rat-intro.rules <<EOF
ACTION=="add", SUBSYSTEM=="drm", KERNEL=="card1", TAG+="systemd", ENV{SYSTEMD_WANTS}+="tunnel-rat-intro.service"
EOF

# --- tr-static: early-boot snow painter -----------------------------------
# MUST start before systemd-udev-trigger (the coldplug that modprobes the
# panel driver). Measured 2026-12-02: with plain WantedBy=sysinit it started
# at 14.43s - AFTER fb0 became the panel at 14.35s - because sysinit.target
# isn't reached until udev-trigger has run. Python cold start on top of that
# = 1.5-2.7s of blue. Ordered Before= the trigger, python + the snow buffer
# are ready seconds ahead; it polls /sys/class/graphics/fb0/name and paints
# within ~10ms of fb0 becoming the panel.
cat > /etc/systemd/system/tr-static.service <<EOF
[Unit]
Description=Tunnel R.A.T. boot static (covers panel driver handoff)
DefaultDependencies=no
After=systemd-remount-fs.service
Before=systemd-udev-trigger.service sysinit.target tunnel-rat-intro.service

[Service]
Type=simple
ExecStart=/usr/bin/python3 $INSTALL_DIR/tr-ratwrite-${DEV}.py
Environment=TR_STATIC_MODE=gray
Environment=TR_STATIC_FPS=20
Environment=TR_STATIC_MAX=30
Nice=-10
IOSchedulingClass=realtime
KillMode=control-group
TimeoutStopSec=2
StandardOutput=null
StandardError=journal

[Install]
WantedBy=sysinit.target
EOF
systemctl daemon-reload
systemctl enable tr-static.service >/dev/null 2>&1 || true
echo "[ok] tr-static.service armed (early-boot snow painter, stopped by the intro player)"
udevadm control --reload 2>/dev/null || true
echo "[ok] boot intro -> tr-static snow at panel-load, then player: rat -> animation (all fbdev)"

# ---------------------------------------- 3a. trim slow boot services -------
# Measured boot was 57s; these services are pure waste on this device.
for s in NetworkManager-wait-online.service systemd-udev-settle.service \
         clamav-freshclam.service adbd.service \
         cloud-init.service cloud-init-main.service cloud-config.service \
         cloud-final.service cloud-init-local.service; do
  systemctl disable "$s" 2>/dev/null && echo "   - disabled $s" || true
done
# cloud-init: the clean kill-switch (nothing cloud about this box)
[ -d /etc/cloud ] && touch /etc/cloud/cloud-init.disabled 2>/dev/null || true
echo "[ok] trimmed boot services (network-wait, udev-settle, cloud-init, clamav, adbd)"
echo "[ok] boot handoff armed: firmware rat -> static -> rat -> animation, no black/blue"

# ---------------------------------- 3b. HOME launcher (rat bg + app icons) --
# pygame/SDL draws straight to the panel via kmsdrm - same DRM path as the
# intro. Needs python3-pygame (bundled SDL2 with kmsdrm) and panel/input access.
if ! /usr/bin/python3 -c 'import pygame' 2>/dev/null; then
  echo "[*] installing python3-pygame ..."
  apt-get install -y python3-pygame >/dev/null 2>&1 || true
fi
/usr/bin/python3 -c 'import pygame' 2>/dev/null \
  && echo "[ok] pygame present" || echo "[warn] pygame missing - HOME falls back to the TUI"
# SDL on kmsdrm reads the keyboard via evdev and the panel via DRM
usermod -aG video,render,input,tty "$U" 2>/dev/null || true
# install the background + the HOME launcher
[ -f "$SRC/tr-home-bg-${DEV}.png" ] && install -D -m0644 "$SRC/tr-home-bg-${DEV}.png" "$INSTALL_DIR/web/tr-home-bg-${DEV}.png"
[ -f "$SRC/tr-home-${DEV}.py" ]     && install -D -m0755 "$SRC/tr-home-${DEV}.py"     "$INSTALL_DIR/tr-home-${DEV}.py"
# themed terminal: runs text tools inside a pygame terminal over the wallpaper
[ -f "$SRC/tr-term-${DEV}.py" ] && install -D -m0755 "$SRC/tr-term-${DEV}.py" "$INSTALL_DIR/tr-term-${DEV}.py"
# pyte = VT emulation for the themed terminal (system python3, same as HOME)
if ! python3 -c "import pyte" >/dev/null 2>&1; then
  echo "[*] installing pyte (terminal emulation) ..."
  pip3 install --break-system-packages pyte >/dev/null 2>&1 || apt-get install -y python3-pyte >/dev/null 2>&1 || echo "[warn] pyte missing - themed terminal falls back to a scrolling log"
fi
python3 -c "import pyte" >/dev/null 2>&1 && echo "[ok] themed terminal ready (wallpaper behind tool text)" || echo "[warn] themed terminal in log-only mode"
# tool icons: white-mask sprite sheet + index, tinted by HOME with the theme colour
[ -f "$SRC/tr-icons-${DEV}.png" ]   && install -D -m0644 "$SRC/tr-icons-${DEV}.png"   "$INSTALL_DIR/web/tr-icons-${DEV}.png"
[ -f "$SRC/tr-icons-${DEV}.json" ]  && install -D -m0644 "$SRC/tr-icons-${DEV}.json"  "$INSTALL_DIR/web/tr-icons-${DEV}.json"
[ -f "$SRC/tr-icons-gen-${DEV}.py" ] && install -D -m0755 "$SRC/tr-icons-gen-${DEV}.py" "$INSTALL_DIR/tr-icons-gen-${DEV}.py"
[ -f "$INSTALL_DIR/web/tr-icons-${DEV}.png" ] && echo "[ok] tool icons installed" || echo "[warn] tool icons missing - HOME falls back to glyphs"
# /run/tunnel-rat: flags shared between root services and HOME (pi) - recreated at boot
echo "d /run/tunnel-rat 0775 0 $(id -g "$U") -" > /etc/tmpfiles.d/tunnel-rat.conf   # numeric: tmpfiles runs before NSS can resolve names
mkdir -p /run/tunnel-rat && chown root:"$U" /run/tunnel-rat && chmod 0775 /run/tunnel-rat
# radar: LCD radar with the uConsole v21 SDR layers (sub-GHz / ADS-B / tripwire / hunt)
[ -f "$SRC/tr-radar-${DEV}.py" ] && install -D -m0755 "$SRC/tr-radar-${DEV}.py" "$INSTALL_DIR/tr-radar-${DEV}.py"

# sub-GHz waterfall / analyzer (RTL-SDR; RX only) - panel app via a sudo wrapper
[ -f "$SRC/tr-subghz-${DEV}.py" ] && install -D -m0755 "$SRC/tr-subghz-${DEV}.py" "$INSTALL_DIR/tr-subghz-${DEV}.py"
if [ -f "$INSTALL_DIR/tr-subghz-${DEV}.py" ]; then
  cat > "$INSTALL_DIR/tr-subghz.sh" <<SG
#!/usr/bin/env bash
exec /usr/bin/python3 $INSTALL_DIR/tr-subghz-${DEV}.py "\$@" 2>>/dev/shm/tr-subghz.err
SG
  chown root:root "$INSTALL_DIR/tr-subghz.sh"; chmod 755 "$INSTALL_DIR/tr-subghz.sh"
  echo "$U ALL=(root) NOPASSWD: $INSTALL_DIR/tr-subghz.sh" > /etc/sudoers.d/tunnel-rat-subghz; chmod 0440 /etc/sudoers.d/tunnel-rat-subghz
  echo "[ok] sub-GHz analyzer installed (needs rtl-sdr: tr-sdr-install-${DEV}.sh)"
fi
# CC1101 hat driver (direct spidev0.1 + gpiochip0; the M5 cap's radio, in Linux)
[ -f "$SRC/tr-cc1101-${DEV}.py" ] && install -D -m0755 "$SRC/tr-cc1101-${DEV}.py" "$INSTALL_DIR/tr-cc1101-${DEV}.py"
if [ -f "$INSTALL_DIR/tr-cc1101-${DEV}.py" ]; then
  for d in python3-spidev gpiod python3-libgpiod; do dpkg -s "$d" >/dev/null 2>&1 || apt-get install -y "$d" >/dev/null 2>&1 || true; done
  cat > "$INSTALL_DIR/tr-cc1101.sh" <<CC
#!/usr/bin/env bash
exec /usr/bin/python3 $INSTALL_DIR/tr-cc1101-${DEV}.py "\$@"
CC
  chown root:root "$INSTALL_DIR/tr-cc1101.sh"; chmod 755 "$INSTALL_DIR/tr-cc1101.sh"
  echo "$U ALL=(root) NOPASSWD: $INSTALL_DIR/tr-cc1101.sh" > /etc/sudoers.d/tunnel-rat-cc1101; chmod 0440 /etc/sudoers.d/tunnel-rat-cc1101
  echo "[ok] CC1101 hat driver installed (Sub-GHz -> CC1101 probe to test)"
fi
# GPS panel (LoRa-1262 GPS cap; NMEA on /dev/ttyS0, EXT5V power) - panel app via sudo wrapper
[ -f "$SRC/tr-gps-${DEV}.py" ] && install -D -m0755 "$SRC/tr-gps-${DEV}.py" "$INSTALL_DIR/tr-gps-${DEV}.py"
if [ -f "$INSTALL_DIR/tr-gps-${DEV}.py" ]; then
  dpkg -s python3-serial >/dev/null 2>&1 || apt-get install -y python3-serial >/dev/null 2>&1 || true
  cat > "$INSTALL_DIR/tr-gps.sh" <<GP
#!/usr/bin/env bash
exec /usr/bin/python3 $INSTALL_DIR/tr-gps-${DEV}.py "\$@" 2>>/dev/shm/tr-gps.err
GP
  chown root:root "$INSTALL_DIR/tr-gps.sh"; chmod 755 "$INSTALL_DIR/tr-gps.sh"
  echo "$U ALL=(root) NOPASSWD: $INSTALL_DIR/tr-gps.sh" > /etc/sudoers.d/tunnel-rat-gps; chmod 0440 /etc/sudoers.d/tunnel-rat-gps
  echo "[ok] GPS panel installed (GPS tile -> GPS display)"
fi
# LoRa SX1262 native driver (spidev0.1 + gpiochip0 BUSY=22 DIO1=23 pwr=26)
[ -f "$SRC/tr-lora-${DEV}.py" ] && install -D -m0755 "$SRC/tr-lora-${DEV}.py" "$INSTALL_DIR/tr-lora-${DEV}.py"
if [ -f "$INSTALL_DIR/tr-lora-${DEV}.py" ]; then
  for d in python3-spidev python3-libgpiod; do dpkg -s "$d" >/dev/null 2>&1 || apt-get install -y "$d" >/dev/null 2>&1 || true; done
  cat > "$INSTALL_DIR/tr-lora.sh" <<LR
#!/usr/bin/env bash
exec /usr/bin/python3 $INSTALL_DIR/tr-lora-${DEV}.py "\$@"
LR
  chown root:root "$INSTALL_DIR/tr-lora.sh"; chmod 755 "$INSTALL_DIR/tr-lora.sh"
  echo "$U ALL=(root) NOPASSWD: $INSTALL_DIR/tr-lora.sh" > /etc/sudoers.d/tunnel-rat-lora; chmod 0440 /etc/sudoers.d/tunnel-rat-lora
  echo "[ok] LoRa SX1262 driver installed (LoRa -> LoRa probe to test)"
fi
# nRF24L01+ on shared hardware SPI0 /dev/spidev0.1 (no overlay, no reboot; external module, see tr-nrf24 header)
[ -f "$SRC/tr-nrf24-${DEV}.py" ] && install -D -m0755 "$SRC/tr-nrf24-${DEV}.py" "$INSTALL_DIR/tr-nrf24-${DEV}.py"
[ -f "$SRC/tr-sigjam-${DEV}.jpg" ] && install -D -m0644 "$SRC/tr-sigjam-${DEV}.jpg" "$INSTALL_DIR/tr-sigjam-${DEV}.jpg"
if [ -f "$INSTALL_DIR/tr-nrf24-${DEV}.py" ]; then
  cat > "$INSTALL_DIR/tr-nrf24.sh" <<NR
#!/usr/bin/env bash
exec /usr/bin/python3 $INSTALL_DIR/tr-nrf24-${DEV}.py "\$@"
NR
  chown root:root "$INSTALL_DIR/tr-nrf24.sh"; chmod 755 "$INSTALL_DIR/tr-nrf24.sh"
  echo "$U ALL=(root) NOPASSWD: $INSTALL_DIR/tr-nrf24.sh" > /etc/sudoers.d/tunnel-rat-nrf24; chmod 0440 /etc/sudoers.d/tunnel-rat-nrf24
  # nRF24 shares the existing hardware SPI0 bus (/dev/spidev0.1) - NO overlay, NO reboot.
  # SPI1 is unusable here (I2S audio owns GPIO18-21), so strip any leftover
  # spi1-1cs lines from earlier attempts to keep the boot config clean.
  CFG=/boot/firmware/config.txt; [ -f "$CFG" ] || CFG=/boot/config.txt
  [ -f "$CFG" ] && sed -i '/^dtoverlay=spi1-1cs$/d' "$CFG"
  echo "[ok] nRF24 driver installed on hardware SPI0 (/dev/spidev0.1, no reboot needed)"
  echo "     wire: SCK->G11  MOSI->G10  MISO->G9  CSN->G7(CS1)  CE->3V3  (use with NO cap attached)"
fi

# Jam / interference detector (passive RF watch): nRF24 RPD sweep + iw survey + BLE rate.
# Runs as root (SPI + iw + hci) via a scoped sudo wrapper; beeps drop to the login user.
for d in iw bluez; do dpkg -s "$d" >/dev/null 2>&1 || apt-get install -y "$d" >/dev/null 2>&1 || true; done
[ -f "$SRC/tr-jamdet-${DEV}.py" ] && install -D -m0755 "$SRC/tr-jamdet-${DEV}.py" "$INSTALL_DIR/tr-jamdet-${DEV}.py"
if [ -f "$INSTALL_DIR/tr-jamdet-${DEV}.py" ]; then
  cat > "$INSTALL_DIR/tr-jamdet.sh" <<JD
#!/usr/bin/env bash
exec /usr/bin/python3 $INSTALL_DIR/tr-jamdet-${DEV}.py "\$@"
JD
  chown root:root "$INSTALL_DIR/tr-jamdet.sh"; chmod 755 "$INSTALL_DIR/tr-jamdet.sh"
  echo "$U ALL=(root) NOPASSWD: $INSTALL_DIR/tr-jamdet.sh" > /etc/sudoers.d/tunnel-rat-jamdet; chmod 0440 /etc/sudoers.d/tunnel-rat-jamdet
  mkdir -p "$INSTALL_DIR/captures/jamdet"; chown -R "$U":"$U" "$INSTALL_DIR/captures/jamdet" 2>/dev/null || true
  echo "[ok] jam detector installed (JAMWATCH tile; passive 2.4GHz RF watch)"
fi

# M5 vendor cap GUIs (NFC reader + Sub-GHz chat): the menu launches them with
# `sudo -n`, so they need a NOPASSWD rule like every other tool, or they never start.
CAPBINS=""
for _b in M5CardputerZero-Cap-CC1101-NFC M5CardputerZero-Cap-CC1101-SubG-Chat; do
  [ -x "/usr/share/APPLaunch/bin/$_b" ] && CAPBINS="${CAPBINS:+$CAPBINS, }/usr/share/APPLaunch/bin/$_b"
done
if [ -n "$CAPBINS" ]; then
  echo "$U ALL=(root) NOPASSWD: $CAPBINS" > /etc/sudoers.d/tunnel-rat-capapps
  chmod 0440 /etc/sudoers.d/tunnel-rat-capapps
  echo "[ok] cap NFC/SubG vendor apps allowed via sudo -n (NFC reader works from the menu)"
fi

# speaker: the ES8389 codec boots muted; M5's desktop used to unmute it. Do it
# here + at every boot (tr-audio.service) so radar beeps / games / mpv have sound.
if command -v amixer >/dev/null 2>&1; then
  CARD="$(aplay -l 2>/dev/null | grep -i 'es8389' | sed -n 's/^card \([0-9]*\):.*/\1/p' | head -1)"
  if [ -n "$CARD" ]; then
    amixer -c "$CARD" sset Speaker on >/dev/null 2>&1 || true
    amixer -c "$CARD" cset name='DACL Playback Volume' 200 >/dev/null 2>&1 || true
    amixer -c "$CARD" cset name='DACR Playback Volume' 200 >/dev/null 2>&1 || true
    cat > /etc/systemd/system/tr-audio.service <<EOF
[Unit]
Description=Tunnel R.A.T. speaker unmute (ES8389)
After=sound.target alsa-restore.service bluetooth.service
[Service]
Type=oneshot
ExecStart=$INSTALL_DIR/tr-audio-${DEV}.sh boot
[Install]
WantedBy=multi-user.target
EOF
    systemctl daemon-reload; systemctl enable tr-audio.service >/dev/null 2>&1 || true
    echo "[ok] speaker unmuted (ES8389 = card $CARD), tr-audio.service armed"
  fi
fi
# radar wrapper (root via sudoers): keep stderr in /dev/shm/tr-radar.err for debugging
if [ -d "$INSTALL_DIR/venv" ]; then
  cat > "$INSTALL_DIR/tr-radar.sh" <<EOF
#!/usr/bin/env bash
exec $INSTALL_DIR/venv/bin/python $INSTALL_DIR/tr-radar-${DEV}.py "\$@" 2>>/dev/shm/tr-radar.err
EOF
  chown root:root "$INSTALL_DIR/tr-radar.sh"; chmod 755 "$INSTALL_DIR/tr-radar.sh"
  grep -qs "tr-radar.sh" /etc/sudoers.d/tunnel-rat-radar 2>/dev/null || { echo "$U ALL=(root) NOPASSWD: $INSTALL_DIR/tr-radar.sh" > /etc/sudoers.d/tunnel-rat-radar; chmod 0440 /etc/sudoers.d/tunnel-rat-radar; }
fi
install -d "$INSTALL_DIR/config"
[ -f "$INSTALL_DIR/config/surveillance_aircraft.txt" ] || cat > "$INSTALL_DIR/config/surveillance_aircraft.txt" <<EOF
# Tunnel R.A.T. radar - ADS-B watchlist, one per line: ICAO hex (e.g. A1B2C3) or callsign (e.g. N123AB)
# matches flash RED + "WATCH" on the radar. Lines starting with # are ignored.
EOF
[ -f "$INSTALL_DIR/config/home_latlon" ] || echo "# lat,lon used for ADS-B bearing/distance when there is no GPS fix, e.g. 39.3600,-76.5200" > "$INSTALL_DIR/config/home_latlon"
[ -f "$SRC/tr-sdr-install-${DEV}.sh" ] && install -D -m0755 "$SRC/tr-sdr-install-${DEV}.sh" "$INSTALL_DIR/tr-sdr-install-${DEV}.sh"
[ -f "$INSTALL_DIR/tr-radar-${DEV}.py" ] && echo "[ok] radar installed (SDR layers: sudo bash $INSTALL_DIR/tr-sdr-install-${DEV}.sh)"
# PiPack remote app (same PiPack_remote_server API as the PicoCalc app); nmcli for joining its hotspot
[ -f "$SRC/tr-pipack-${DEV}.py" ] && install -D -m0755 "$SRC/tr-pipack-${DEV}.py" "$INSTALL_DIR/tr-pipack-${DEV}.py"

# ---- Rat Mail: PGP keyring + WiFi encrypted messaging between TR devices -----
command -v gpg >/dev/null 2>&1 || apt-get install -y gnupg >/dev/null 2>&1 || true
[ -f "$SRC/tr-ir-${DEV}.py" ] && install -D -m0755 "$SRC/tr-ir-${DEV}.py" "$INSTALL_DIR/tr-ir-${DEV}.py"
[ -f "$SRC/tr-nfc-${DEV}.py" ] && install -D -m0755 "$SRC/tr-nfc-${DEV}.py" "$INSTALL_DIR/tr-nfc-${DEV}.py"
# native ST25R3916 cap NFC driver (chip probe + Geiger tag hunter; read/write WIP)
[ -f "$SRC/tr-nfccap-${DEV}.py" ] && install -D -m0755 "$SRC/tr-nfccap-${DEV}.py" "$INSTALL_DIR/tr-nfccap-${DEV}.py"
if [ -f "$INSTALL_DIR/tr-nfccap-${DEV}.py" ]; then
  cat > "$INSTALL_DIR/tr-nfccap.sh" <<NC
#!/usr/bin/env bash
exec /usr/bin/python3 $INSTALL_DIR/tr-nfccap-${DEV}.py "\$@"
NC
  chown root:root "$INSTALL_DIR/tr-nfccap.sh"; chmod 755 "$INSTALL_DIR/tr-nfccap.sh"
  echo "$U ALL=(root) NOPASSWD: $INSTALL_DIR/tr-nfccap.sh" > /etc/sudoers.d/tunnel-rat-nfccap; chmod 0440 /etc/sudoers.d/tunnel-rat-nfccap
  echo "[ok] native cap NFC installed (NFC -> Tag Hunter)"
fi
if [ -d "$INSTALL_DIR/venv" ] && ! "$INSTALL_DIR/venv/bin/python" -c "import nfc" >/dev/null 2>&1; then
  echo "[*] installing nfcpy (NFC read/write) ..."; "$INSTALL_DIR/venv/bin/pip" install --quiet nfcpy ndeflib pyusb >/dev/null 2>&1 \
    && echo "[ok] nfcpy installed" || echo "[warn] nfcpy install failed (needs internet)"
fi
mkdir -p "$INSTALL_DIR/nfc"; chown "$U" "$INSTALL_DIR/nfc" 2>/dev/null || true

[ -f "$SRC/tr-ir-library-${DEV}.json" ] && install -D -m0644 "$SRC/tr-ir-library-${DEV}.json" "$INSTALL_DIR/tr-ir-library-${DEV}.json"
for f in tr-ratmail-${DEV}.py tr-ratmail-listener-${DEV}.py tr-osint-${DEV}.sh tr-osint-install-${DEV}.sh tr-btspam-${DEV}.py; do
  [ -f "$SRC/$f" ] && install -D -m0755 "$SRC/$f" "$INSTALL_DIR/$f"
done
# device keyring + comms dirs owned by the console user (gpg needs 0700)
mkdir -p "$INSTALL_DIR/pgp/gnupg" "$INSTALL_DIR/comms/inbox"
chown -R "$U" "$INSTALL_DIR/pgp" "$INSTALL_DIR/comms" 2>/dev/null || true
chmod 700 "$INSTALL_DIR/pgp/gnupg" 2>/dev/null || true
if [ -f "$INSTALL_DIR/tr-ratmail-listener-${DEV}.py" ]; then
  cat > /etc/systemd/system/tunnel-rat-ratmail.service <<SVC
[Unit]
Description=Tunnel R.A.T. Rat Mail listener (PGP messaging, port 8765)
After=network-online.target
Wants=network-online.target
[Service]
Type=simple
User=$U
Environment=TR_GNUPGHOME=$INSTALL_DIR/pgp/gnupg
Environment=TR_MAIL_INBOX=$INSTALL_DIR/comms/inbox
Environment=TR_MAIL_NAME=$INSTALL_DIR/comms/myname
Environment=TR_MAIL_PORT=8765
ExecStart=/usr/bin/python3 $INSTALL_DIR/tr-ratmail-listener-${DEV}.py
Restart=on-failure
RestartSec=3
[Install]
WantedBy=multi-user.target
SVC
  systemctl daemon-reload
  systemctl enable --now tunnel-rat-ratmail.service >/dev/null 2>&1 || true
  echo "[ok] Rat Mail listener on :8765 (PGP messaging); OSINT: sudo bash $INSTALL_DIR/tr-osint-install-${DEV}.sh"
fi
if [ -f "$INSTALL_DIR/tr-btspam-${DEV}.py" ]; then
  echo "$U ALL=(root) NOPASSWD: $INSTALL_DIR/tr-btspam-${DEV}.py" > /etc/sudoers.d/tunnel-rat-btspam; chmod 0440 /etc/sudoers.d/tunnel-rat-btspam
  command -v hcitool >/dev/null 2>&1 || apt-get install -y bluez >/dev/null 2>&1 || true
fi
# nmcli without a password: the Wi-Fi screen in Settings + the PiPack app's hotspot join
echo "$U ALL=(root) NOPASSWD: /usr/bin/nmcli" > /etc/sudoers.d/tunnel-rat-pipack; chmod 0440 /etc/sudoers.d/tunnel-rat-pipack
# audio helper: volume (saved for boot) + Bluetooth headphones via bluez-alsa; HOME drives it through sudo
[ -f "$SRC/tr-audio-${DEV}.sh" ] && install -D -m0755 -o root -g root "$SRC/tr-audio-${DEV}.sh" "$INSTALL_DIR/tr-audio-${DEV}.sh"
echo "$U ALL=(root) NOPASSWD: $INSTALL_DIR/tr-audio-${DEV}.sh" > /etc/sudoers.d/tunnel-rat-audio; chmod 0440 /etc/sudoers.d/tunnel-rat-audio

# WiFi tools: Blue Team (defensive) + Red Team (offensive). Helper runs as root.
[ -f "$SRC/tr-wifi-${DEV}.sh" ] && install -D -m0755 -o root -g root "$SRC/tr-wifi-${DEV}.sh" "$INSTALL_DIR/tr-wifi-${DEV}.sh"
echo "$U ALL=(root) NOPASSWD: $INSTALL_DIR/tr-wifi-${DEV}.sh" > /etc/sudoers.d/tunnel-rat-wifi; chmod 0440 /etc/sudoers.d/tunnel-rat-wifi
# the toolset (best-effort; each missing tool just hides its menu entry)
WT_MISS=""
for pkg in aircrack-ng tshark mdk4 hcxtools hcxdumptool arp-scan nmap iw; do
  command -v "${pkg%%-*}" >/dev/null 2>&1 || dpkg -s "$pkg" >/dev/null 2>&1 || WT_MISS="$WT_MISS $pkg"
done
if [ -n "$WT_MISS" ]; then
  echo "[*] installing WiFi toolset ($WT_MISS) ..."
  DEBIAN_FRONTEND=noninteractive apt-get install -y $WT_MISS >/dev/null 2>&1 || true
fi
# tshark needs non-root capture perms for the 'pi' dumpcap path; helper runs as root anyway
echo "wireshark-common wireshark-common/install-setuid boolean true" | debconf-set-selections 2>/dev/null || true
command -v airodump-ng >/dev/null 2>&1 && echo "[ok] WiFi tools ready (aircrack-ng present)" || echo "[warn] aircrack-ng missing - Red Team recon/handshake hidden until installed"
if ! command -v bluealsa >/dev/null 2>&1 && ! [ -x /usr/bin/bluealsa ]; then
  echo "[*] installing bluez + bluez-alsa (Bluetooth headphones) ..."
  apt-get install -y bluez bluez-alsa-utils >/dev/null 2>&1 || echo "[warn] bluez-alsa-utils not installed - Bluetooth headphones unavailable"
fi
systemctl enable --now bluetooth.service >/dev/null 2>&1 || true
systemctl enable --now bluealsa.service >/dev/null 2>&1 || true
[ -f "$INSTALL_DIR/config/volume" ] || { mkdir -p "$INSTALL_DIR/config"; echo 78 > "$INSTALL_DIR/config/volume"; }
# HOME may silence a boot hiss that outlived its service
echo "$U ALL=(root) NOPASSWD: /usr/bin/pkill -f tr-static-cardputerzero.wav" > /etc/sudoers.d/tunnel-rat-hiss; chmod 0440 /etc/sudoers.d/tunnel-rat-hiss
[ -f "$INSTALL_DIR/tr-pipack-${DEV}.py" ] && echo "[ok] PiPack app installed (HOME -> PiPACK -> K to enter the API key)"
# HDMI desktop mode: watcher/session script + wallpaper (apt + services: tr-hdmi-install)
[ -f "$SRC/tr-hdmi-${DEV}.sh" ]         && install -D -m0755 "$SRC/tr-hdmi-${DEV}.sh"         "$INSTALL_DIR/tr-hdmi-${DEV}.sh"
[ -f "$SRC/tr-hdmi-install-${DEV}.sh" ] && install -D -m0755 "$SRC/tr-hdmi-install-${DEV}.sh" "$INSTALL_DIR/tr-hdmi-install-${DEV}.sh"
[ -f "$SRC/tr-hdmi-wall-${DEV}.png" ]   && install -D -m0644 "$SRC/tr-hdmi-wall-${DEV}.png"   "$INSTALL_DIR/tr-hdmi-wall-${DEV}.png"
[ -x "$INSTALL_DIR/tr-hdmi-${DEV}.sh" ] && echo "[ok] HDMI desktop scripts installed (packages+services: sudo bash $INSTALL_DIR/tr-hdmi-install-${DEV}.sh)"

# ---- HUB dashboard (ported NanoPi dashboard) for HDMI analysis, on :8088 -----
# the full NanoPi web dashboard, run locally; HDMI mode opens it big-screen.
if [ -f "$SRC/tr-hub-${DEV}.py" ]; then
  install -D -m0755 "$SRC/tr-hub-${DEV}.py" "$INSTALL_DIR/tr-hub-${DEV}.py"
  # scripts the dashboard's buttons call + offline vendor assets
  mkdir -p "$INSTALL_DIR/scripts" "$INSTALL_DIR/vendor"
  if [ -d "$SRC/hub-scripts" ]; then
    for f in "$SRC/hub-scripts/"*.sh; do [ -f "$f" ] && install -m0755 "$f" "$INSTALL_DIR/scripts/"; done
    [ -f "$SRC/hub-scripts/openpgp.min.js" ] && install -m0644 "$SRC/hub-scripts/openpgp.min.js" "$INSTALL_DIR/vendor/openpgp.min.js"
  fi
  mkdir -p "$INSTALL_DIR/captures" "$INSTALL_DIR/config"
  # runtime deps so the service can start even before the heavy toolset install
  for d in python3-flask python3-psutil python3-netifaces; do
    python3 -c "import ${d#python3-}" >/dev/null 2>&1 || dpkg -s "$d" >/dev/null 2>&1 || apt-get install -y "$d" >/dev/null 2>&1 || true
  done
  cat > /etc/systemd/system/tunnel-rat-hub.service <<SVC
[Unit]
Description=Tunnel R.A.T. HUB dashboard (ported NanoPi, HDMI analysis)
After=network-online.target
Wants=network-online.target
[Service]
Type=simple
Environment=TR_HUB_PORT=8088
Environment=TUNNEL_RAT_API_KEY=tunnelrat-change-me
ExecStart=/usr/bin/python3 $INSTALL_DIR/tr-hub-${DEV}.py
Restart=on-failure
RestartSec=3
[Install]
WantedBy=multi-user.target
SVC
  systemctl daemon-reload
  systemctl enable tunnel-rat-hub.service >/dev/null 2>&1 || true
  # start it now only if flask is present (else it waits for the toolset install)
  python3 -c "import flask" >/dev/null 2>&1 && systemctl restart tunnel-rat-hub.service >/dev/null 2>&1 || true
  echo "[ok] HUB dashboard installed on :8088 (full toolset: sudo bash $INSTALL_DIR/tr-hub-install-${DEV}.sh)"
  [ -f "$SRC/tr-hub-install-${DEV}.sh" ] && install -D -m0755 "$SRC/tr-hub-install-${DEV}.sh" "$INSTALL_DIR/tr-hub-install-${DEV}.sh"
fi
# games: launcher (HOME's GAMES folder) + the one-shot apt/data installer
[ -f "$SRC/tr-games-${DEV}.sh" ]         && install -D -m0755 "$SRC/tr-games-${DEV}.sh"         "$INSTALL_DIR/tr-games-${DEV}.sh"
[ -f "$SRC/tr-games-install-${DEV}.sh" ] && install -D -m0755 "$SRC/tr-games-install-${DEV}.sh" "$INSTALL_DIR/tr-games-install-${DEV}.sh"
[ -f "$SRC/tr-gamekill-${DEV}.py" ]      && install -D -m0755 "$SRC/tr-gamekill-${DEV}.py"      "$INSTALL_DIR/tr-gamekill-${DEV}.py"
[ -f "$SRC/tr-wolf4sdl-patch-${DEV}.sh" ] && install -D -m0755 "$SRC/tr-wolf4sdl-patch-${DEV}.sh" "$INSTALL_DIR/tr-wolf4sdl-patch-${DEV}.sh"
[ -x "$INSTALL_DIR/tr-games-${DEV}.sh" ] && echo "[ok] games launcher installed (engines/data: sudo bash $INSTALL_DIR/tr-games-install-${DEV}.sh)"
# duress wipe ("burn the house down"): flames cover + scorched-earth script,
# root-owned, pi may sudo it (the script itself gates on the duress code)
[ -f "$SRC/tr-flames-${DEV}.py" ] && install -D -m0755 -o root -g root "$SRC/tr-flames-${DEV}.py" "$INSTALL_DIR/tr-flames-${DEV}.py"
[ -f "$SRC/tr-rodent-${DEV}.py" ] && install -D -m0755 -o root -g root "$SRC/tr-rodent-${DEV}.py" "$INSTALL_DIR/tr-rodent-${DEV}.py"
[ -f "$SRC/tr-burn-${DEV}.sh" ]   && install -D -m0755 -o root -g root "$SRC/tr-burn-${DEV}.sh"   "$INSTALL_DIR/tr-burn-${DEV}.sh"
if [ -x "$INSTALL_DIR/tr-burn-${DEV}.sh" ]; then
  echo "$U ALL=(root) NOPASSWD: $INSTALL_DIR/tr-burn-${DEV}.sh" > /etc/sudoers.d/tunnel-rat-burn; chmod 0440 /etc/sudoers.d/tunnel-rat-burn
  apt-get install -y -qq cryptsetup >/dev/null 2>&1 || true     # for --init-vault (optional)
  echo "[ok] burn-the-house-down installed (Settings -> set duress code; vault: sudo $INSTALL_DIR/tr-burn-${DEV}.sh --init-vault 1024)"
fi
# theme engine: recolours wallpaper + power-on splash .bin from red MASTER copies
# and writes theme.conf (HOME) + config/theme (TUI). Root-owned, pi may sudo it.
[ -f "$SRC/tr-theme-${DEV}.py" ] && install -D -m0755 -o root -g root "$SRC/tr-theme-${DEV}.py" "$INSTALL_DIR/tr-theme-${DEV}.py"
[ -f "$SRC/tr-home-bg-${DEV}.png" ] && install -D -m0644 "$SRC/tr-home-bg-${DEV}.png" "$INSTALL_DIR/web/tr-home-bg-${DEV}.master.png"
[ -f "$SRC/CardputerZero_splash_rat.bin" ] && install -D -m0644 "$SRC/CardputerZero_splash_rat.bin" "$INSTALL_DIR/web/CardputerZero_splash_rat.master.bin"
[ -f "$INSTALL_DIR/web/CardputerZero_splash_rat.master.bin" ] || { [ -f /boot/firmware/CardputerZero_splash_rat.bin ] && cp /boot/firmware/CardputerZero_splash_rat.bin "$INSTALL_DIR/web/CardputerZero_splash_rat.master.bin"; }
echo "$U ALL=(root) NOPASSWD: $INSTALL_DIR/tr-theme-${DEV}.py" > /etc/sudoers.d/tunnel-rat-theme
chmod 0440 /etc/sudoers.d/tunnel-rat-theme
[ -f "$INSTALL_DIR/theme.conf" ] || printf 'color=214,39,39\nicons_hue=0\nbg_hue=0\nsplash_hue=0\nname=Red\n' > "$INSTALL_DIR/theme.conf"
# re-apply the saved theme so a fresh wallpaper/icon install comes up in the user's colour
[ -x "$INSTALL_DIR/tr-theme-${DEV}.py" ] && /usr/bin/python3 "$INSTALL_DIR/tr-theme-${DEV}.py" apply >/dev/null 2>&1 && echo "[ok] theme engine installed (current: $(/usr/bin/python3 "$INSTALL_DIR/tr-theme-${DEV}.py" show))"
[ -f "$SRC/tunnelrat-tui-${DEV}.py" ] && install -D -m0755 "$SRC/tunnelrat-tui-${DEV}.py" "$INSTALL_DIR/tunnelrat-tui-${DEV}.py"
# the TUI wrapper must pass args through: HOME tiles open the TUI straight
# into a section with `--section NAME` (root-owned like M5's app binaries)
if [ -d "$INSTALL_DIR/venv" ]; then
  cat > "$INSTALL_DIR/tr-launch.sh" <<EOF
#!/usr/bin/env bash
exec $INSTALL_DIR/venv/bin/python $INSTALL_DIR/tunnelrat-tui-${DEV}.py "\$@"
EOF
  chown root:root "$INSTALL_DIR/tr-launch.sh"; chmod 755 "$INSTALL_DIR/tr-launch.sh"
fi
[ -f "$INSTALL_DIR/web/tr-home-bg-${DEV}.png" ] && echo "[ok] home background installed" || echo "[warn] home background missing"
[ -f "$INSTALL_DIR/tr-home-${DEV}.py" ] && echo "[ok] home launcher installed" || echo "[warn] home launcher missing"

# Media player (SD-card video/music via mpv) - replaces the old YouTube app
[ -f "$SRC/tr-media-${DEV}.py" ] && install -D -m0755 "$SRC/tr-media-${DEV}.py" "$INSTALL_DIR/tr-media-${DEV}.py"
command -v mpv >/dev/null 2>&1 || { echo "[*] installing mpv ..."; apt-get install -y mpv >/dev/null 2>&1 || true; }
command -v mpv >/dev/null 2>&1 && echo "[ok] mpv present - media player ready" || echo "[warn] mpv missing - media player needs it (apt install mpv)"
[ -f "$INSTALL_DIR/tr-media-${DEV}.py" ] && echo "[ok] media player installed" || echo "[warn] media player missing"
# retire the old YouTube app if a previous install left it
rm -f "$INSTALL_DIR/tr-youtube-${DEV}.py" 2>/dev/null || true

# Camera (IMX219 via libcamera/picamera2) + QR scanner/generator
for f in tr-keymap tr-camera tr-qr tr-face tr-lock tr-mic tr-imu tr-sched tr-info tr-trapcam tr-gallery tr-ipcam tr-bundle tr-voice; do
  [ -f "$SRC/$f-${DEV}.py" ] && install -D -m0755 "$SRC/$f-${DEV}.py" "$INSTALL_DIR/$f-${DEV}.py"
done
# voice passphrase unlock: pure-numpy MFCC+DTW, no heavy model
dpkg -s python3-numpy >/dev/null 2>&1 || apt-get install -y python3-numpy >/dev/null 2>&1 || true
mkdir -p "$INSTALL_DIR/voice"; chown -R "$U":"$U" "$INSTALL_DIR/voice" 2>/dev/null || true
# shared keymap: expose under the importable name tr_keymap.py on the opt path
[ -f "$INSTALL_DIR/tr-keymap-${DEV}.py" ] && install -m0644 "$INSTALL_DIR/tr-keymap-${DEV}.py" "$INSTALL_DIR/tr_keymap.py"
mkdir -p "$INSTALL_DIR/captures/camera" "$INSTALL_DIR/captures/qr" "$INSTALL_DIR/captures/docs" "$INSTALL_DIR/captures/audio" "$INSTALL_DIR/captures/sched" "$INSTALL_DIR/captures/trapcam" "$INSTALL_DIR/sched" "$INSTALL_DIR/evidence" "$INSTALL_DIR/ipcam" "$INSTALL_DIR/face"
# HOME runs apps as the session user, so captures/model dirs must be user-writable
chown -R "$U":"$U" "$INSTALL_DIR/captures" "$INSTALL_DIR/evidence" "$INSTALL_DIR/ipcam" "$INSTALL_DIR/face" 2>/dev/null || true
for d in python3-picamera2 python3-qrcode python3-pil libzbar0 tesseract-ocr python3-opencv opencv-data; do
  dpkg -s "$d" >/dev/null 2>&1 || apt-get install -y "$d" >/dev/null 2>&1 || true
done
python3 -c "import pyzbar"      >/dev/null 2>&1 || pip3 install --break-system-packages pyzbar      >/dev/null 2>&1 || true
python3 -c "import pytesseract" >/dev/null 2>&1 || pip3 install --break-system-packages pytesseract >/dev/null 2>&1 || true
python3 -c "import picamera2" >/dev/null 2>&1 && echo "[ok] camera stack (picamera2) ready" || echo "[warn] picamera2 missing - camera app needs it (apt install python3-picamera2)"
python3 -c "import pyzbar"    >/dev/null 2>&1 && echo "[ok] QR decoder (pyzbar) ready"     || echo "[warn] pyzbar missing - QR scan needs it (pip3 install pyzbar)"
[ -f "$INSTALL_DIR/tr-camera-${DEV}.py" ] && echo "[ok] camera app installed" || echo "[warn] camera app missing"
[ -f "$INSTALL_DIR/tr-qr-${DEV}.py" ]     && echo "[ok] QR app installed"     || echo "[warn] QR app missing"
[ -f "$INSTALL_DIR/tr-face-${DEV}.py" ]   && echo "[ok] face-rec installed (enroll: sudo python3 $INSTALL_DIR/tr-face-${DEV}.py enroll)" || true
[ -f "$INSTALL_DIR/tr-lock-${DEV}.py" ]   && echo "[ok] face-unlock installed (stays OFF until: sudo python3 $INSTALL_DIR/tr-lock-${DEV}.py enable)" || true
[ -f "$INSTALL_DIR/tr-mic-${DEV}.py" ]    && echo "[ok] mic recorder installed" || true
[ -f "$INSTALL_DIR/tr-imu-${DEV}.py" ]    && echo "[ok] IMU (bmi270/bmm150) installed" || true
[ -f "$INSTALL_DIR/tr-info-${DEV}.py" ]   && echo "[ok] INFO/help installed" || true

# scheduler: a systemd timer fires the dispatcher every 5 min (RTC-backed)
if [ -f "$INSTALL_DIR/tr-sched-${DEV}.py" ]; then
  cat > /etc/systemd/system/tr-sched.service <<SVC
[Unit]
Description=Tunnel R.A.T. scheduled scans dispatcher
[Service]
Type=oneshot
ExecStart=/usr/bin/python3 $INSTALL_DIR/tr-sched-${DEV}.py run
SVC
  cat > /etc/systemd/system/tr-sched.timer <<TMR
[Unit]
Description=Run Tunnel R.A.T. scheduled scans every 5 min
[Timer]
OnBootSec=2min
OnUnitActiveSec=5min
Persistent=true
[Install]
WantedBy=timers.target
TMR
  systemctl daemon-reload
  systemctl enable --now tr-sched.timer >/dev/null 2>&1 || true
  echo "[ok] scheduler installed (tr-sched add <name> <min> <type>)"
fi

# ------------------------------------------------ 4. the console launcher ---
cat > "$LAUNCH" <<EOF
#!/bin/sh
# Tunnel R.A.T. panel console launcher (runs on tty1, the panel).
# The boot intro is played by tunnel-rat-intro.service BEFORE this; here we
# just bring up the HOME (and the apps it launches).
export PYGAME_HIDE_SUPPORT_PROMPT=1      # keep pygame's banner off the panel
printf '\033[?25l\033[2J\033[H'
HOME_APP="$INSTALL_DIR/tr-home-${DEV}.py"
kd_text(){ /usr/bin/python3 -c 'import os,fcntl
for t in ("/dev/tty1","/dev/tty0"):
    try:
        f=os.open(t,os.O_RDWR); fcntl.ioctl(f,0x4B3A,0); os.close(f)
    except Exception: pass' 2>/dev/null; }
# face-unlock gate: no-op unless enabled (tr-lock enable); fails OPEN on any error
[ -f "$INSTALL_DIR/tr-lock-${DEV}.py" ] && /usr/bin/python3 "$INSTALL_DIR/tr-lock-${DEV}.py" run 2>>"$HOME_/tr-lock.err" || true
while : ; do
  if [ -f "\$HOME_APP" ]; then
    /usr/bin/python3 "\$HOME_APP" 2>>"$HOME_/tr-home.err"; rc=\$?
    [ "\$rc" = 3 ] && HOME_APP=""        # no pygame: fall through to the TUI from now on
  else
    # no pygame/home: run the TUI directly (curses needs the console in text mode)
    kd_text
    T="$INSTALL_DIR/tr-launch.sh"
    [ -x "\$T" ] || T="$INSTALL_DIR/venv/bin/python $INSTALL_DIR/tunnelrat-tui-${DEV}.py"
    \$T
  fi
  sleep 1
done
EOF
chmod +x "$LAUNCH"
echo "[ok] launcher -> $LAUNCH (HOME icons -> apps)"

# --------------------------------------- 5. dedicated service, pinned tty1 --
cat > "$SVC" <<EOF
[Unit]
Description=Tunnel R.A.T. panel console (HOME on tty1)
After=systemd-user-sessions.service tunnel-rat-intro.service
Conflicts=getty@tty1.service

[Service]
Type=idle
ExecStartPre=-/usr/bin/chvt 1
ExecStart=$LAUNCH
Restart=always
RestartSec=1
User=$U
WorkingDirectory=$HOME_
PAMName=login
TTYPath=/dev/tty1
TTYReset=yes
TTYVHangup=yes
StandardInput=tty
StandardOutput=tty
StandardError=journal
UtmpIdentifier=tty1

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable tunnel-rat-console.service
echo "[ok] tunnel-rat-console.service enabled (owns tty1, forces it to front)"

install -m0755 "$0" "$INSTALL_DIR/tr-os-console-${DEV}.sh" 2>/dev/null || true
echo
echo "[done] Reboot:  sudo reboot"
echo "   Panel: firmware rat -> static -> rat -> animation -> HOME, no black gap"
echo "   Sideways text? tell me which way -> I set TR_FBROT (0/1/2/3)."
echo "   Revert:  sudo bash $INSTALL_DIR/tr-os-console-${DEV}.sh --revert && sudo reboot"
