#!/usr/bin/env bash
# Tunnel R.A.T. - HDMI desktop mode installer (Cardputer Zero). Run ON the device, once:
#   sudo bash tr-hdmi-install-cardputerzero.sh
# A lean analysis desktop on HDMI: Openbox + Terminal + Wireshark + File Analyzer
# + a Media Player (mpv) for SD-card video/music. No browser, no YouTube.
# The LCD panel keeps HOME untouched; the desktop lives on HDMI only.
set -u
U="${SUDO_USER:-pi}"
INSTALL=/opt/tunnel-rat
H=$INSTALL/hdmi
ok(){ echo "[ok] $*"; } ; warn(){ echo "[warn] $*"; }
export DEBIAN_FRONTEND=noninteractive
echo "wireshark-common wireshark-common/install-setuid boolean true" | debconf-set-selections
apt-get update -qq 2>/dev/null || true
for p in xserver-xorg-core xserver-xorg-video-fbdev xserver-xorg-input-libinput xauth x11-xserver-utils openbox obconf \
         pcmanfm wireshark feh xterm lxterminal tint2 fonts-dejavu \
         mpv zenity zram-tools binwalk file libimage-exiftool-perl xxd; do
  apt-get install -y -qq "$p" >/dev/null 2>&1 && ok "apt $p" || warn "apt $p not available"
done
# rootful Xorg must be allowed to start from a service (no console login)
[ -f /etc/X11/Xwrapper.config ] && sed -i 's/^allowed_users=.*/allowed_users=anybody/' /etc/X11/Xwrapper.config
grep -qs '^needs_root_rights' /etc/X11/Xwrapper.config 2>/dev/null || echo "needs_root_rights=yes" >> /etc/X11/Xwrapper.config
usermod -aG wireshark "$U" 2>/dev/null || true
usermod -aG video,input,render "$U" 2>/dev/null || true
# retire old browser/youtube launchers if a previous install left them
rm -f "$INSTALL/tr-chrome.sh" "$INSTALL/tr-yt-hdmi.sh" 2>/dev/null || true

# --- File Analyzer: pick a file -> type, hashes, hex, strings, binwalk, entropy, exif ---
cat > "$INSTALL/tr-analyze-hdmi.sh" <<'AZ'
#!/bin/sh
# Tunnel R.A.T. file analyzer. Arg = file, else a GUI picker. Pairs with pcmanfm "Open With".
F="$1"
[ -n "$F" ] || F="$(zenity --file-selection --title='Rat Sniffer - pick a file to analyze' 2>/dev/null)"
[ -n "$F" ] || exit 0
R="$(mktemp /tmp/tr-analyze.XXXXXX)"
{
  echo "######## TUNNEL R.A.T. FILE ANALYZER ########"
  echo "file: $F"; echo
  echo "=== size / perms ==="; ls -la "$F"; stat -c 'bytes=%s  modified=%y' "$F" 2>/dev/null
  echo; echo "=== type ==="; file "$F"
  echo; echo "=== hashes ==="; md5sum "$F"; sha1sum "$F"; sha256sum "$F"
  echo; echo "=== hexdump (first 512 bytes) ==="; xxd "$F" 2>/dev/null | head -32
  echo; echo "=== printable strings (first 80) ==="; strings "$F" 2>/dev/null | head -80
  echo; echo "=== binwalk signature scan ==="; binwalk "$F" 2>/dev/null | head -60
  echo; echo "=== entropy map (packed/encrypted = high flat entropy) ==="; binwalk -E "$F" 2>/dev/null | head -24
  if command -v exiftool >/dev/null 2>&1; then echo; echo "=== metadata (exiftool) ==="; exiftool "$F" 2>/dev/null | head -60; fi
  echo; echo "######## end - q to quit ########"
} > "$R" 2>&1
TERM_CMD="xterm -fa Monospace -fs 10 -e"
command -v lxterminal >/dev/null 2>&1 && TERM_CMD="lxterminal -e"
exec $TERM_CMD sh -c "less -R '$R'; rm -f '$R'"
AZ
chmod +x "$INSTALL/tr-analyze-hdmi.sh"

# --- Media Player (HDMI): pick video/music from the SD card -> mpv fullscreen ---
cat > "$INSTALL/tr-media-hdmi.sh" <<'MP'
#!/bin/sh
# Tunnel R.A.T. media player (HDMI). Arg(s) = files, else a GUI picker.
if [ "$#" -gt 0 ]; then exec mpv --force-window=yes --fullscreen --really-quiet "$@"; fi
SEL="$(zenity --file-selection --multiple --separator='|' \
      --title='Rat Jukebox - pick video or music from the SD card' 2>/dev/null)"
[ -n "$SEL" ] || exit 0
OLDIFS="$IFS"; IFS='|'; set -- $SEL; IFS="$OLDIFS"
exec mpv --force-window=yes --fullscreen --really-quiet "$@"
MP
chmod +x "$INSTALL/tr-media-hdmi.sh"

# --- compressed swap: headroom on a 352MB device --------------------------
[ -f /etc/default/zramswap ] && { grep -q '^ALGO' /etc/default/zramswap || printf 'ALGO=zstd\nPERCENT=200\n' > /etc/default/zramswap; } || printf 'ALGO=zstd\nPERCENT=200\n' > /etc/default/zramswap
systemctl enable --now zramswap 2>/dev/null || true

mkdir -p "$H/openbox" "$H/config/tint2" "$H/config/pcmanfm/default"
[ -f "$INSTALL/tr-hdmi-wall-cardputerzero.png" ] || cp "$(dirname "$0")/tr-hdmi-wall-cardputerzero.png" "$INSTALL/" 2>/dev/null || true

# --- Openbox: keybinds + root menu --------------------------------------
cat > "$H/openbox/rc.xml" <<'RC'
<?xml version="1.0" encoding="UTF-8"?>
<openbox_config xmlns="http://openbox.org/3.4/rc">
  <focus><focusNew>yes</focusNew><followMouse>no</followMouse></focus>
  <theme><name>Clearlooks</name><titleLayout>NLIMC</titleLayout></theme>
  <desktops><number>2</number><names><name>Work</name><name>Capture</name></names></desktops>
  <keyboard>
    <keybind key="W-t"><action name="Execute"><command>sh -c 'command -v lxterminal >/dev/null && lxterminal || xterm'</command></action></keybind>
    <keybind key="W-w"><action name="Execute"><command>wireshark</command></action></keybind>
    <keybind key="W-a"><action name="Execute"><command>INSTALL/tr-analyze-hdmi.sh</command></action></keybind>
    <keybind key="W-m"><action name="Execute"><command>INSTALL/tr-media-hdmi.sh</command></action></keybind>
    <keybind key="W-f"><action name="Execute"><command>pcmanfm</command></action></keybind>
    <keybind key="W-q"><action name="Close"/></keybind>
    <keybind key="A-F4"><action name="Close"/></keybind>
    <keybind key="A-space"><action name="ShowMenu"><menu>client-menu</menu></action></keybind>
    <keybind key="C-A-Escape"><action name="Kill"/></keybind>
    <keybind key="A-Tab"><action name="NextWindow"><finalactions><action name="Focus"/><action name="Raise"/><action name="Unshade"/></finalactions></action></keybind>
    <keybind key="W-Up"><action name="ToggleMaximize"/></keybind>
    <keybind key="W-Left"><action name="GoToDesktop"><to>left</to><wrap>yes</wrap></action></keybind>
    <keybind key="W-Right"><action name="GoToDesktop"><to>right</to><wrap>yes</wrap></action></keybind>
  </keyboard>
  <mouse><context name="Root"><mousebind button="Right" action="Press"><action name="ShowMenu"><menu>root-menu</menu></action></mousebind></context>
    <context name="Titlebar"><mousebind button="Left" action="Drag"><action name="Move"/></mousebind><mousebind button="Left" action="DoubleClick"><action name="ToggleMaximize"/></mousebind><mousebind button="Right" action="Press"><action name="ShowMenu"><menu>client-menu</menu></action></mousebind></context>
    <context name="Frame"><mousebind button="Left" action="Press"><action name="Focus"/><action name="Raise"/></mousebind></context>
    <context name="Close"><mousebind button="Left" action="Click"><action name="Close"/></mousebind></context>
    <context name="Maximize"><mousebind button="Left" action="Click"><action name="ToggleMaximize"/></mousebind></context>
    <context name="Iconify"><mousebind button="Left" action="Click"><action name="Iconify"/></mousebind></context>
  </mouse>
  <menu><file>MENUFILE</file></menu>
</openbox_config>
RC
sed -i "s|INSTALL/tr-analyze-hdmi.sh|$INSTALL/tr-analyze-hdmi.sh|; s|INSTALL/tr-media-hdmi.sh|$INSTALL/tr-media-hdmi.sh|; s|MENUFILE|$H/openbox/menu.xml|" "$H/openbox/rc.xml"
cat > "$H/openbox/menu.xml" <<MENU
<?xml version="1.0" encoding="UTF-8"?>
<openbox_menu xmlns="http://openbox.org/3.4/menu">
<menu id="root-menu" label="Tunnel R.A.T.">
  <item label="Terminal  (Win+T)"><action name="Execute"><command>sh -c 'command -v lxterminal >/dev/null \&\& lxterminal || xterm'</command></action></item>
  <item label="Wireshark  (Win+W)"><action name="Execute"><command>wireshark</command></action></item>
  <item label="File Analyzer  (Win+A)"><action name="Execute"><command>$INSTALL/tr-analyze-hdmi.sh</command></action></item>
  <item label="Media Player  (Win+M)"><action name="Execute"><command>$INSTALL/tr-media-hdmi.sh</command></action></item>
  <item label="Files  (Win+F)"><action name="Execute"><command>pcmanfm</command></action></item>
  <separator/>
  <item label="Reconfigure"><action name="Reconfigure"/></item>
  <item label="Exit desktop"><action name="Exit"/></item>
</menu>
</openbox_menu>
MENU
# --- tint2 panel (taskbar + clock) --------------------------------------
cat > "$H/config/tint2/tint2rc" <<'T2'
panel_items = TLSC
panel_position = bottom center horizontal
panel_size = 100% 34
panel_background_id = 1
rounded = 0
border_width = 0
background_color = #0a0506 90
taskbar_mode = single_desktop
task_text = 1
task_maximum_size = 220 34
font = DejaVu Sans Bold 10
task_font_color = #e0e0e0 100
task_active_background_id = 2
launcher_item_app = /usr/share/applications/lxterminal.desktop
launcher_item_app = /usr/share/applications/wireshark.desktop
launcher_item_app = /usr/share/applications/pcmanfm.desktop
launcher_item_app = /usr/share/applications/mpv.desktop
launcher_icon_size = 26
time1_format = %H:%M
time1_font = DejaVu Sans Bold 11
clock_font_color = #ff5050 100
T2
# --- autostart: wallpaper, panel, a terminal ----------------------------
cat > "$H/autostart.sh" <<AS
#!/bin/sh
xset s off -dpms 2>/dev/null
xsetroot -solid '#0a0506' 2>/dev/null
[ -f $INSTALL/tr-hdmi-wall-cardputerzero.png ] && command -v feh >/dev/null && feh --no-fehbg --bg-fill $INSTALL/tr-hdmi-wall-cardputerzero.png &
command -v tint2 >/dev/null && tint2 -c $H/config/tint2/tint2rc &
# open a terminal so the analysis desktop is usable the moment it comes up
(command -v lxterminal >/dev/null && lxterminal || xterm) &
AS
chmod +x "$H/autostart.sh"
chown -R "$U" "$H"

# --- services: watcher (hotplug) + desktop session ----------------------
cat > /etc/systemd/system/tr-hdmi-desktop.service <<SVC
[Unit]
Description=Tunnel R.A.T. HDMI analysis desktop (Openbox: terminal + Wireshark + analyzer + media)
After=multi-user.target
[Service]
Type=simple
Environment=TR_USER=$U
ExecStart=$INSTALL/tr-hdmi-cardputerzero.sh session
KillMode=control-group
Restart=no
SVC
cat > /etc/systemd/system/tr-hdmi-watch.service <<SVC
[Unit]
Description=Tunnel R.A.T. HDMI hotplug watcher
After=multi-user.target
[Service]
Type=simple
Environment=TR_USER=$U
ExecStart=$INSTALL/tr-hdmi-cardputerzero.sh watch
Restart=always
RestartSec=3
[Install]
WantedBy=multi-user.target
SVC
# old dashboard sudoers no longer needed (no browser auto-launch)
rm -f /etc/sudoers.d/tunnel-rat-hdmi 2>/dev/null || true
systemctl daemon-reload
systemctl enable --now tr-hdmi-watch.service >/dev/null 2>&1 && ok "tr-hdmi-watch.service running (plug HDMI in to test)"
echo
$INSTALL/tr-hdmi-cardputerzero.sh status 2>/dev/null || true
