#!/usr/bin/env bash
# Tunnel R.A.T. audio helper (CardputerZero) - speaker volume + Bluetooth headphones.
# Runs as root (sudoers: tunnel-rat-audio). Raw ALSA design: the ES8389 speaker is
# plughw:N,0; Bluetooth headphones go through bluez-alsa (bluealsa:DEV=MAC,PROFILE=a2dp).
#   tr-audio.sh dev                 -> ALSA device string every player should use
#   tr-audio.sh volume [0-100]      -> get / set + save the volume (speaker + BT)
#   tr-audio.sh boot                -> unmute + apply saved volume (tr-audio.service)
#   tr-audio.sh bt status|scan|connect MAC|disconnect|forget MAC
#   tr-audio.sh test                -> short beep on the current device
CFG=/opt/tunnel-rat/config; mkdir -p "$CFG"
VOLF="$CFG/volume"; BTF="$CFG/bt_mac"
MAXV=255                                   # ES8389 'DACL/DACR Playback Volume' range

card(){ aplay -l 2>/dev/null | grep -i es8389 | sed -n 's/^card \([0-9]*\):.*/\1/p' | head -1; }
saved_vol(){ local v; v="$(cat "$VOLF" 2>/dev/null)"; case "$v" in ''|*[!0-9]*) v=78;; esac; [ "$v" -gt 100 ] && v=100; echo "$v"; }
bt_mac(){ cat "$BTF" 2>/dev/null; }
bt_connected(){ local m; m="$(bt_mac)"; [ -n "$m" ] && bluetoothctl info "$m" 2>/dev/null | grep -q 'Connected: yes'; }

apply_vol(){ # apply_vol PCT
  local p="$1" c raw; c="$(card)"
  if [ -n "$c" ]; then
    raw=$(( p * MAXV / 100 ))
    amixer -c "$c" sset Speaker on >/dev/null 2>&1
    amixer -c "$c" cset name='DACL Playback Volume' "$raw" >/dev/null 2>&1
    amixer -c "$c" cset name='DACR Playback Volume' "$raw" >/dev/null 2>&1
  fi
  if bt_connected; then   # bluealsa exposes "<name> - A2DP" controls on its own mixer
    local ctl; ctl="$(amixer -D bluealsa scontrols 2>/dev/null | sed -n "s/^Simple mixer control '\(.* - A2DP\)',.*/\1/p" | head -1)"
    [ -n "$ctl" ] && amixer -D bluealsa sset "$ctl" "${p}%" >/dev/null 2>&1
  fi
}

case "${1:-}" in
  dev)
    if bt_connected; then echo "bluealsa:DEV=$(bt_mac),PROFILE=a2dp"
    else c="$(card)"; echo "plughw:${c:-1},0"; fi ;;
  volume)
    if [ -n "${2:-}" ]; then v="$2"; case "$v" in *[!0-9]*) echo "bad volume" >&2; exit 2;; esac
      [ "$v" -gt 100 ] && v=100; echo "$v" > "$VOLF"; chmod 644 "$VOLF"; apply_vol "$v"; fi
    saved_vol ;;
  boot)
    apply_vol "$(saved_vol)"
    m="$(bt_mac)"; [ -n "$m" ] && { bluetoothctl power on >/dev/null 2>&1; bluetoothctl connect "$m" >/dev/null 2>&1 & } ; exit 0 ;;
  bt)
    case "${2:-status}" in
      status)
        m="$(bt_mac)"
        if [ -z "$m" ]; then echo "none"
        elif bt_connected; then echo "connected $m $(bluetoothctl info "$m" | sed -n 's/^\s*Name: //p' | head -1)"
        else echo "saved $m $(bluetoothctl info "$m" 2>/dev/null | sed -n 's/^\s*Name: //p' | head -1)"; fi ;;
      scan)   # MAC<TAB>NAME per line, paired/known first
        bluetoothctl power on >/dev/null 2>&1; bluetoothctl agent NoInputNoOutput >/dev/null 2>&1
        timeout 9 bluetoothctl --timeout 8 scan on >/dev/null 2>&1
        { bluetoothctl devices Paired 2>/dev/null; bluetoothctl devices 2>/dev/null; } \
          | sed -n 's/^Device \([0-9A-F:]*\).*/\1/p' | awk '!seen[$0]++' \
          | while read -r m; do
              nm="$(bluetoothctl info "$m" 2>/dev/null | sed -n 's/^[[:space:]]*Name: //p' | head -1)"
              [ -z "$nm" ] && nm="$(bluetoothctl info "$m" 2>/dev/null | sed -n 's/^[[:space:]]*Alias: //p' | head -1)"
              case "$nm" in ""|"${m//:/-}") nm="(unknown) $m";; esac
              printf '%s\t%s\n' "$m" "$nm"
            done ;;
      connect)
        m="$3"; [ -n "$m" ] || exit 2
        bluetoothctl power on >/dev/null 2>&1; bluetoothctl agent NoInputNoOutput >/dev/null 2>&1; bluetoothctl default-agent >/dev/null 2>&1
        bluetoothctl info "$m" 2>/dev/null | grep -q 'Paired: yes' || timeout 25 bluetoothctl pair "$m" >/dev/null 2>&1
        bluetoothctl trust "$m" >/dev/null 2>&1
        if timeout 20 bluetoothctl connect "$m" 2>&1 | grep -q 'Connection successful'; then
          echo "$m" > "$BTF"; chmod 644 "$BTF"; sleep 2; apply_vol "$(saved_vol)"; echo "connected"; exit 0
        else echo "connect failed"; exit 1; fi ;;
      disconnect)
        m="$(bt_mac)"; [ -n "$m" ] && bluetoothctl disconnect "$m" >/dev/null 2>&1; rm -f "$BTF"; echo "speaker"; exit 0 ;;
      forget)
        m="$3"; [ -n "$m" ] || exit 2; bluetoothctl disconnect "$m" >/dev/null 2>&1; bluetoothctl remove "$m" >/dev/null 2>&1
        [ "$(bt_mac)" = "$m" ] && rm -f "$BTF"; echo "forgot"; exit 0 ;;
      *) echo "usage: $0 bt status|scan|connect MAC|disconnect|forget MAC" >&2; exit 2 ;;
    esac ;;
  test)
    d="$("$0" dev)"
    python3 -c 'import sys,math,struct
r=48000;sys.stdout.buffer.write(b"".join(struct.pack("<hh",int(9000*math.sin(2*math.pi*880*i/r)),int(9000*math.sin(2*math.pi*880*i/r))) for i in range(r//3)))' \
      | timeout 5 aplay -q -t raw -f S16_LE -r 48000 -c 2 -D "$d" - 2>/dev/null && echo "beep on $d" || echo "no sound on $d" ;;
  *) echo "usage: $0 dev|volume [N]|boot|bt ...|test" >&2; exit 2 ;;
esac
