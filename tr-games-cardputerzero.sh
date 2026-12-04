#!/usr/bin/env bash
# Tunnel R.A.T. - GAMES launcher (Cardputer Zero)
#   tr-games-cardputerzero.sh status        -> one line per game: key|label|ready|note
#   tr-games-cardputerzero.sh <doom|wolf|catabyss|xargon|pop>
# Everything renders straight to the SPI panel via SDL2 KMSDRM on card1 (the
# same path HOME uses). Game data lives under /opt/tunnel-rat/games/.
G=/opt/tunnel-rat/games
export PATH="$G/bin:$PATH:/usr/games:/usr/local/games:$G/pop"   # our own dosbox build first; Debian keeps game binaries in /usr/games
export SDL_VIDEODRIVER=kmsdrm SDL_KMSDRM_DEVICE_INDEX=1
export SDL_AUDIODRIVER=alsa        # HOME runs with dummy audio; games want the real thing
export HOME="$G/home"
AD="$(sudo -n /opt/tunnel-rat/tr-audio-cardputerzero.sh dev 2>/dev/null)"; [ -n "$AD" ] && export AUDIODEV="$AD"   # BT headphones when connected            # keeps every game's config inside /opt/tunnel-rat/games
mkdir -p "$HOME" 2>/dev/null || true

have() { command -v "$1" >/dev/null 2>&1; }
findf() { # findf DIR PATTERN -> first match (case-insensitive) or empty
  find "$1" -maxdepth 2 -iname "$2" 2>/dev/null | head -1; }

IWAD="$(findf /usr/share/games/doom 'freedoom1.wad')"; [ -n "$IWAD" ] || IWAD="$(findf "$G/doom" 'freedoom1.wad')"
WL1="$(findf "$G/wolf" 'vswap.wl1')";                  [ -n "$WL1" ]  || WL1="$(findf /usr/share/games/wolf3d 'vswap.wl1')"
WOLFEXE="$(findf "$G/wolf" 'wolf3d.exe')"              # DOS shareware exe -> DOSBox (last resort; 0.74-3 crashes on this arm64 image)
W4S="$G/wolf/wolf4sdl"                                   # native engine built by the games installer (preferred)
CAT="$(find "$G/catabyss" -maxdepth 4 -iname 'catabyss.exe' -o -maxdepth 4 -iname 'abysgame.exe' 2>/dev/null | head -1)"
XAR="$(find "$G/xargon" -maxdepth 4 \( -iname 'xargon.exe' -o -iname 'xrfile01.exe' \) 2>/dev/null | head -1)"
POP_BIN=""; for b in "$G/pop/prince" /usr/games/prince /usr/bin/prince /usr/games/sdlpop; do [ -x "$b" ] && { POP_BIN="$b"; break; }; done
POP_DATA="$(find "$G/pop" -maxdepth 3 -iname '*.DAT' 2>/dev/null | head -1)"; [ -n "$POP_DATA" ] || POP_DATA="$(findf /usr/share/sdlpop 'LEVELS.DAT')"; [ -n "$POP_DATA" ] || POP_DATA="$(findf /usr/share/games/sdlpop 'LEVELS.DAT')"

status() {
  r() { [ -n "$2" ] && echo "$1|$3|ready|" || echo "$1|$3|missing|$4"; }
  r doom     "$( (have chocolate-doom && [ -n "$IWAD" ]) && echo y)"  "Doom (Freedoom)"      "apt: chocolate-doom freedoom"
  r wolf     "$( [ -n "$WL1" ] && ( [ -x "$W4S" ] || have ecwolf || (have dosbox && [ -n "$WOLFEXE" ]) ) && echo y)" "Wolfenstein 3D" "shareware WL1 files in $G/wolf + run the games installer"
  r catabyss "$( (have dosbox && [ -n "$CAT" ]) && echo y)"           "Catacomb Abyss"       "drop the shareware files in $G/catabyss"
  r xargon   "$( (have dosbox && [ -n "$XAR" ]) && echo y)"           "Xargon"               "drop the freeware files in $G/xargon"
  r pop      "$( ([ -n "$POP_BIN" ] && [ -n "$POP_DATA" ]) && echo y)" "Prince of Persia"    "SDLPoP + your PoP data in $G/pop"
  r rodent   "$( [ -f /opt/tunnel-rat/tr-rodent-cardputerzero.py ] && echo y)" "Rat's Revenge"  "rerun the console installer"
}

pause_msg() { printf '\033[2J\033[H\n  %s\n\n  %s\n\n  press any key\n' "$1" "$2" >/dev/tty; read -rsn1 </dev/tty; }

LOG="$G/last.log"
GAMEKILL="$(cd "$(dirname "$0")" && pwd)/tr-gamekill-cardputerzero.py"
run_logged(){ # run the game, record how it ended
  echo "+ $*  (cwd $PWD)" >>"$LOG"
  if [ -e "$G/gdb" ] && command -v gdb >/dev/null; then   # touch /opt/tunnel-rat/games/gdb -> backtrace into last.log
    gdb -batch -ex run -ex bt --args "$@" >>"$LOG" 2>&1; rc=$?
  else
    # run the game as its own session leader so the panic-quit watchdog can
    # kill the whole group when ESC is HELD (~0.7s). A tap still hits the game.
    setsid "$@" >>"$LOG" 2>&1 &
    gpid=$!
    wkpid=""
    [ -f "$GAMEKILL" ] && { python3 "$GAMEKILL" "$gpid" >>"$LOG" 2>&1 & wkpid=$!; }
    wait "$gpid" 2>/dev/null; rc=$?
    [ -n "$wkpid" ] && kill "$wkpid" 2>/dev/null
  fi
  case $rc in 0) echo "exit 0 (normal)";; 139) echo "exit 139 = SEGFAULT";; 134) echo "exit 134 = ABORT (glibc/assert)";; 127) echo "exit 127 = not found";; *) echo "exit $rc";; esac >>"$LOG"
  exit $rc; }
case "${1:-status}" in
  status) status ;;
  doom|wolf|catabyss|xargon|pop|rodent)
    # every launch logs stdout+stderr to games/last.log so failures can be read
    { echo "=== $(date) $1 ==="; env | grep -E '^SDL_|^HOME='; } > "$LOG" 2>/dev/null
    exec >>"$LOG" 2>&1
    ;;&
  doom)
    [ -n "$IWAD" ] && have chocolate-doom || { pause_msg "Doom not ready" "run tr-games-install-cardputerzero.sh"; exit 1; }
    cd "$G/doom" && run_logged chocolate-doom -iwad "$IWAD" -config "$G/doom/default.cfg" -extraconfig "$G/doom/chocolate-doom.cfg" -fullscreen -nogui ${TR_GAMES_NOSOUND:+-nosound} ;;
  wolf)
    if [ -x "$W4S" ] && [ -n "$WL1" ]; then
      cd "$(dirname "$WL1")" || exit 1
      # Wolf4SDL opens lowercase names (vswap.wl1); the shareware unpacks UPPERCASE.
      # Linux cares, so give it lowercase links to every data file.
      for f in *.WL1 *.WL6 *.SOD *.SD1 *.SD2 *.SD3; do
        [ -e "$f" ] || continue; l="$(echo "$f" | tr 'A-Z' 'a-z')"; [ -e "$l" ] || ln -s "$f" "$l" 2>/dev/null
      done
      run_logged "$W4S" --res 320 200 ${TR_GAMES_WINDOWED:+--windowed}
    elif have ecwolf && [ -n "$WL1" ]; then
      cd "$(dirname "$WL1")" && run_logged ecwolf --config "$G/wolf/ecwolf.cfg" --data wl1
    elif have dosbox && [ -n "$WOLFEXE" ]; then
      run_logged dosbox -conf "$G/dosbox.conf" -conf "$G/wolf/game.conf"
    fi
    pause_msg "Wolfenstein not ready" "shareware files (WOLF3D.EXE + *.WL1) go in $G/wolf"; exit 1 ;;
  catabyss)
    [ -n "$CAT" ] && have dosbox || { pause_msg "Catacomb Abyss not ready" "put the shareware files in $G/catabyss"; exit 1; }
    run_logged dosbox -conf "$G/dosbox.conf" -conf "$G/catabyss/game.conf" ;;
  xargon)
    [ -n "$XAR" ] && have dosbox || { pause_msg "Xargon not ready" "put the freeware files in $G/xargon"; exit 1; }
    run_logged dosbox -conf "$G/dosbox.conf" -conf "$G/xargon/game.conf" ;;
  pop)
    [ -n "$POP_BIN" ] && [ -n "$POP_DATA" ] || { pause_msg "Prince of Persia not ready" "SDLPoP + your own PoP data files in $G/pop"; exit 1; }
    cd "$G/pop"; run_logged "$POP_BIN" ;;
  rodent)
    run_logged python3 /opt/tunnel-rat/tr-rodent-cardputerzero.py ;;
  *) echo "usage: $0 status|doom|wolf|catabyss|xargon|pop|rodent"; exit 2 ;;
esac
