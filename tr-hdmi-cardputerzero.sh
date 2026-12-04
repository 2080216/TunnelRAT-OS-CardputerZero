#!/usr/bin/env bash
# Tunnel R.A.T. - HDMI DESKTOP MODE (Cardputer Zero)
# ---------------------------------------------------------------------------
# Plug an HDMI cable in -> a desktop-computer style session comes up on the
# HDMI output: Openbox + the Tunnel R.A.T. web dashboard in Chromium (app
# window), a browser, a file manager (pcmanfm) and Wireshark. Unplug -> it
# goes away. The SPI panel keeps HOME but shows "HDMI MODE" and leaves the
# keyboard to the big screen while the cable is in.
#
# How: a rootful X server pinned to the HDMI DRM card (modesetting, kmsdev),
# -sharevts so it never steals the panel's VT, DRM master only on the HDMI
# card - HOME keeps card1 (the panel) untouched. The session itself runs as pi.
#
#   tr-hdmi-cardputerzero.sh watch     # poll the HDMI connector (tr-hdmi-watch.service)
#   tr-hdmi-cardputerzero.sh session   # run the desktop until killed (tr-hdmi-desktop.service)
#   tr-hdmi-cardputerzero.sh status
set -u
U="${TR_USER:-pi}"
INSTALL=/opt/tunnel-rat
HDMI_DIR=$INSTALL/hdmi
RUNDIR=/run/tunnel-rat
FLAG=$RUNDIR/hdmi
DISP=":1"
XAUTH=$RUNDIR/hdmi.xauth
PORT="${TR_PORT:-8080}"

hdmi_card(){ # -> /dev/dri/cardN that owns the HDMI connector
  for c in /sys/class/drm/card*-HDMI-A-*; do
    [ -e "$c/status" ] || continue
    echo "/dev/dri/$(basename "$c" | cut -d- -f1)"; return
  done
  echo /dev/dri/card0
}
hdmi_connected(){ grep -qs '^connected' /sys/class/drm/card*-HDMI-A-*/status; }

# free RAM/CPU for the HDMI desktop while the cable is in: pause the panel HOME
# render loop (SIGSTOP - it just holds its last frame) and stop the heavy Flask
# hub. Both come back on unplug. Lightweight services (ratmail) are left running.
freeze_bg(){
  pkill -STOP -f 'tr-home-cardputerzero.py' 2>/dev/null || true
  systemctl stop tunnel-rat-hub.service 2>/dev/null || true
}
thaw_bg(){
  systemctl start tunnel-rat-hub.service 2>/dev/null || true
  pkill -CONT -f 'tr-home-cardputerzero.py' 2>/dev/null || true
}

mkdir -p "$RUNDIR"

case "${1:-status}" in
  status)
    echo "hdmi: $(hdmi_connected && echo connected || echo disconnected) on $(hdmi_card)"
    systemctl is-active tr-hdmi-desktop.service 2>/dev/null | sed 's/^/desktop: /'
    for c in Xorg openbox chromium pcmanfm wireshark; do command -v $c >/dev/null 2>&1 && echo "  $c: ok" || echo "  $c: MISSING"; done
    [ -f "$RUNDIR/hdmi-session.log" ] && { echo "--- session log"; tail -15 "$RUNDIR/hdmi-session.log"; }
    [ -f "$RUNDIR/hdmi-xorg.log" ] && { echo "--- Xorg (errors)"; grep -E "^\(EE\)|Fatal|no screens|cannot open" "$RUNDIR/hdmi-xorg.log" | tail -12; } ;;
  watch)
    # poll the connector (udev drm hotplug on the Pi is unreliable for HDMI; sysfs is not)
    last=""
    while :; do
      if hdmi_connected; then now=1; else now=0; fi
      if [ "$now" != "$last" ]; then
        if [ "$now" = 1 ]; then
          touch "$FLAG"; systemctl start tr-hdmi-desktop.service
        else
          systemctl stop tr-hdmi-desktop.service; rm -f "$FLAG"
        fi
        last="$now"
      fi
      sleep 2
    done ;;
  session)
    CARD="$(hdmi_card)"
    cat > "$HDMI_DIR/xorg.conf" <<XC
Section "ServerFlags"
    Option "AutoAddGPU" "off"
    Option "DontVTSwitch" "true"
    Option "BlankTime" "0"
    Option "StandbyTime" "0"
    Option "SuspendTime" "0"
    Option "OffTime" "0"
EndSection
Section "Device"
    Identifier "hdmi"
    Driver "modesetting"
    Option "kmsdev" "$CARD"
EndSection
Section "Screen"
    Identifier "hdmi-screen"
    Device "hdmi"
EndSection
Section "ServerLayout"
    Identifier "hdmi-layout"
    Screen "hdmi-screen"
EndSection
XC
    # shared X cookie for root (server) and $U (session)
    rm -f "$XAUTH"; touch "$XAUTH"
    COOKIE="$(head -c 16 /dev/urandom | od -An -tx1 | tr -d ' \n')"
    xauth -f "$XAUTH" add "$DISP" MIT-MAGIC-COOKIE-1 "$COOKIE" 2>/dev/null
    chown "$U" "$XAUTH"; chmod 600 "$XAUTH"
    touch "$FLAG"
    XBIN=/usr/lib/xorg/Xorg; [ -x "$XBIN" ] || XBIN="$(command -v Xorg || command -v X)"
    echo "=== $(date) session start: card=$CARD X=$XBIN" > "$RUNDIR/hdmi-session.log"
    "$XBIN" "$DISP" -config "$HDMI_DIR/xorg.conf" -auth "$XAUTH" -logfile "$RUNDIR/hdmi-xorg.log" \
        -sharevts -novtswitch -nolisten tcp -noreset vt7 >>"$RUNDIR/hdmi-session.log" 2>&1 &
    XPID=$!
    for _ in $(seq 1 40); do [ -S "/tmp/.X11-unix/X${DISP#:}" ] && break; sleep 0.25; done
    trap 'thaw_bg; kill $XPID 2>/dev/null; rm -f "$FLAG"; exit 0' TERM INT
    # the desktop, as the user
    if [ ! -S "/tmp/.X11-unix/X${DISP#:}" ]; then
      echo "Xorg never came up - see $RUNDIR/hdmi-xorg.log" >>"$RUNDIR/hdmi-session.log"; kill $XPID 2>/dev/null; rm -f "$FLAG"; exit 1
    fi
    runuser -u "$U" -- env DISPLAY="$DISP" XAUTHORITY="$XAUTH" HOME="$(getent passwd "$U" | cut -d: -f6)" \
        TR_PORT="$PORT" XDG_CONFIG_HOME="$HDMI_DIR/config" \
        openbox --config-file "$HDMI_DIR/openbox/rc.xml" --startup "$HDMI_DIR/autostart.sh" >>"$RUNDIR/hdmi-session.log" 2>&1 &
    OBPID=$!
    freeze_bg
    wait $OBPID
    thaw_bg
    kill $XPID 2>/dev/null
    rm -f "$FLAG" ;;
  *) echo "usage: $0 watch|session|status"; exit 2 ;;
esac
