#!/usr/bin/env bash
# Tunnel R.A.T. - GAMES installer (Cardputer Zero). Run ON the Cardputer, once:
#   sudo bash tr-games-install-cardputerzero.sh
# Installs the engines from apt (what trixie has), free game data where it can
# be fetched legally, and the per-game configs tuned for the 320x170 panel and
# the Cardputer keyboard (F/Z/X/C = arrows, like HOME). Re-runnable.
set -u
U="${SUDO_USER:-pi}"
G=/opt/tunnel-rat/games
mkdir -p "$G"/{home,doom,wolf,catabyss,xargon,pop}
ok(){ echo "[ok] $*"; } ; warn(){ echo "[warn] $*"; }

export DEBIAN_FRONTEND=noninteractive
apt-get update -qq 2>/dev/null || true
try_apt() { apt-get install -y -qq "$1" >/dev/null 2>&1 && ok "apt $1" || warn "apt $1 not available"; }
export PATH="$PATH:/usr/games"
try_apt chocolate-doom
try_apt freedoom
try_apt dosbox-staging
command -v dosbox >/dev/null 2>&1 || try_apt dosbox
try_apt game-data-packager
try_apt unzip
# M5's trixie sources have no ecwolf / sdlpop: Wolf3D runs its DOS shareware
# build under DOSBox; SDLPoP is built from source below (small, ~5 min).
try_apt ecwolf || true

# --- Wolfenstein 3D shareware (episode 1): let game-data-packager fetch the
# official 1wolf14.zip (it knows the mirrors), keep the download, and unpack the
# DOS game out of it (W3DSW14.SHR is a PKZIP self-extractor) into games/wolf.
if [ -z "$(find "$G/wolf" -iname 'wolf3d.exe' | head -1)" ] && command -v game-data-packager >/dev/null 2>&1; then
  echo "[*] fetching Wolfenstein 3D shareware (game-data-packager, needs internet) ..."
  mkdir -p "$G/wolf/_dl"
  (cd /tmp && /usr/games/game-data-packager -n --save-downloads "$G/wolf/_dl" wolf3d >/dev/null 2>&1) || true
  # gdp saves the file with the mirror's query string in the name ("1wolf14.zip?apogee")
  for f in "$G/wolf/_dl"/1wolf14.zip\?*; do [ -f "$f" ] && mv -f "$f" "$G/wolf/_dl/1wolf14.zip"; done 2>/dev/null
  Z="$(find "$G/wolf/_dl" -iname '1wolf14.zip' | head -1)"
  if [ -n "$Z" ] && command -v unzip >/dev/null 2>&1; then
    # the funet copy is the DEICE package: INSTALL.BAT + WOLF.1 (a zip with the
    # wrong extension) + WOLF.DAT; other mirrors ship W3DSW14.SHR (PKZIP SFX).
    # unzip handles both - just try every archive-shaped file in there.
    (cd "$G/wolf/_dl" && unzip -oq "$Z"; for a in $(find . -maxdepth 1 -type f \( -iname 'wolf.[0-9]' -o -iname '*.shr' \)); do
        unzip -oq "$a" -d "$G/wolf" 2>/dev/null || true
     done)
    [ -n "$(find "$G/wolf" -iname 'wolf3d.exe' | head -1)" ] && ok "Wolfenstein 3D shareware unpacked to $G/wolf" \
      || warn "1wolf14.zip fetched but WOLF3D.EXE not found after unpack - look in $G/wolf/_dl"
  else
    warn "could not fetch 1wolf14.zip - drop the shareware files (WOLF3D.EXE + *.WL1) into $G/wolf"
  fi
fi
cat > "$G/wolf/game.conf" <<CFG
[autoexec]
@echo off
mount c $G/wolf
c:
WOLF3D.EXE
exit
CFG

# --- Wolf4SDL from source: classic dosbox 0.74-3 dies in malloc on this arm64
# image, and ecwolf isn't packaged, so Wolfenstein gets its own native SDL2
# engine (AlumiuN/Wolf4SDL fork). Patched for the panel + Cardputer keys by
# tr-wolf4sdl-patch-cardputerzero.sh (next to this installer / in /opt).
if [ ! -x "$G/wolf/wolf4sdl" ]; then
  echo "[*] building Wolf4SDL from source (needs internet, ~3 min) ..."
  apt-get install -y -qq build-essential git libsdl2-dev libsdl2-mixer-dev >/dev/null 2>&1 || warn "Wolf4SDL build deps failed"
  PATCH="$(dirname "$0")/tr-wolf4sdl-patch-cardputerzero.sh"; [ -f "$PATCH" ] || PATCH=/opt/tunnel-rat/tr-wolf4sdl-patch-cardputerzero.sh
  rm -rf /tmp/Wolf4SDL
  if git clone -q --depth 1 https://github.com/AlumiuN/Wolf4SDL.git /tmp/Wolf4SDL 2>/dev/null \
     && (cd /tmp/Wolf4SDL && bash "$PATCH" >/dev/null && make -j2 SDL_MAJOR_VERSION=2 >/dev/null 2>&1) \
     && [ -x /tmp/Wolf4SDL/wolf4sdl ]; then
    install -m0755 /tmp/Wolf4SDL/wolf4sdl "$G/wolf/wolf4sdl"
    ok "Wolf4SDL built -> $G/wolf/wolf4sdl (needs the WL1 shareware files beside it)"
  else
    warn "Wolf4SDL build failed (see /tmp/Wolf4SDL) - Wolfenstein falls back to DOSBox"
  fi
fi

# --- DOSBox from source: M5's packaged 0.74-3 dies in glibc malloc on this
# arm64 image. A fresh build with the dynamic/recompiling core OFF (core=normal
# in dosbox.conf) runs the 1992-93 titles fine on the Zero's A53s.
if ! "$G/bin/dosbox" -version >/dev/null 2>&1; then
  echo "[*] building DOSBox 0.74-3 from source (~10 min) ..."
  apt-get install -y -qq build-essential automake autoconf libsdl1.2-compat-dev libsdl-net1.2-dev libpng-dev zlib1g-dev libasound2-dev >/dev/null 2>&1 \
    || apt-get install -y -qq build-essential automake autoconf libsdl1.2-dev libsdl-net1.2-dev libpng-dev zlib1g-dev libasound2-dev >/dev/null 2>&1 \
    || warn "DOSBox build deps failed"
  rm -rf /tmp/dosbox-src; mkdir -p /tmp/dosbox-src "$G/bin"
  BL=/tmp/dosbox-build.log; : > "$BL"
  (cd /tmp/dosbox-src && { apt-get source dosbox >>"$BL" 2>&1 || {
      echo "--- apt-get source failed, fetching orig tarball" >>"$BL"
      for u in "http://deb.debian.org/debian/pool/main/d/dosbox/dosbox_0.74-3.orig.tar.gz" \
               "https://downloads.sourceforge.net/project/dosbox/dosbox/0.74-3/dosbox-0.74-3.tar.gz"; do
        rm -f dosbox.tar.gz; curl -fsSL -o dosbox.tar.gz "$u" >>"$BL" 2>&1 || continue
        file dosbox.tar.gz >>"$BL" 2>&1
        tar xzf dosbox.tar.gz >>"$BL" 2>&1 && break
      done; }; })
  echo "--- /tmp/dosbox-src:" >>"$BL"; ls -la /tmp/dosbox-src >>"$BL" 2>&1
  SRCD="$(find /tmp/dosbox-src -mindepth 1 -maxdepth 1 -type d -name 'dosbox*' | head -1)"
  echo "--- SRCD=$SRCD:" >>"$BL"; ls "$SRCD" >>"$BL" 2>&1
  if [ -n "$SRCD" ] && (cd "$SRCD" \
       && { [ -f configure ] || { [ -f autogen.sh ] && sh ./autogen.sh >>"$BL" 2>&1; } || autoreconf -fi >>"$BL" 2>&1; } \
       && sh ./configure --disable-dynamic-core --disable-dynamic-x86 --disable-dynrec --disable-fpu-x86 >>"$BL" 2>&1 \
       && make -j2 >>"$BL" 2>&1) && [ -x "$SRCD/src/dosbox" ]; then
    install -m0755 "$SRCD/src/dosbox" "$G/bin/dosbox"
    ok "DOSBox built -> $G/bin/dosbox (no dynamic core)"
  else
    warn "DOSBox source build failed - last lines of $BL:"; tail -25 "$BL" | sed 's/^/      /'
  fi
fi

# --- Catacomb Abyss (shareware 1.13, free) + Xargon (full, freeware by its author)
# both fetched from archive.org through its metadata API (first .zip in the item)
ia_fetch(){ # ia_fetch ITEM DESTDIR
  local item="$1" dest="$2" fn
  mkdir -p "$dest/_dl"
  fn="$(curl -fsSL "https://archive.org/metadata/$item/files" 2>/dev/null | python3 -c '
import sys,json
try:
    d=json.load(sys.stdin); fs=d.get("result",[])
except Exception: fs=[]
zs=[f["name"] for f in fs if f.get("name","").lower().endswith(".zip")]
zs.sort(key=lambda n:(("edit" in n.lower())*-1, len(n)))
print(zs[0] if zs else "")')"
  [ -n "$fn" ] || { warn "archive.org item $item: no zip found"; return 1; }
  local enc; enc="$(python3 -c 'import sys,urllib.parse;print(urllib.parse.quote(sys.argv[1]))' "$fn")"
  curl -fsSL -o "$dest/_dl/$(basename "$fn")" "https://archive.org/download/$item/$enc" || { warn "download failed: $item/$fn"; return 1; }
  (cd "$dest" && unzip -oq "_dl/$(basename "$fn")") || { warn "unzip failed: $fn"; return 1; }
  # nested archives / installers (some uploads zip a zip)
  for z in $(find "$dest" -maxdepth 2 -iname '*.zip' -not -path '*/_dl/*'); do (cd "$dest" && unzip -oq "$z" 2>/dev/null); done
  return 0
}
if [ -z "$(find "$G/catabyss" -iname 'catabyss.exe' -o -iname 'abysgame.exe' | head -1)" ]; then
  echo "[*] fetching Catacomb Abyss shareware from archive.org ..."
  ia_fetch TheCatacombAbyss "$G/catabyss" && [ -n "$(find "$G/catabyss" -iname 'catabyss.exe' -o -iname 'abysgame.exe' | head -1)" ] \
    && ok "Catacomb Abyss shareware in $G/catabyss" || warn "Catacomb Abyss: drop CATABYSS.EXE + data into $G/catabyss"
fi
if [ -z "$(find "$G/xargon" -iname 'xargon.exe' -o -iname 'xrfile01.exe' | head -1)" ]; then
  echo "[*] fetching Xargon (full, freeware) from archive.org ..."
  ia_fetch xargon-edit-version-04-01-24 "$G/xargon" && [ -n "$(find "$G/xargon" -iname 'xargon.exe' -o -iname 'xrfile01.exe' | head -1)" ] \
    && ok "Xargon in $G/xargon" || warn "Xargon: drop XARGON.EXE + data into $G/xargon"
fi

# --- SDLPoP from source (not in M5's apt). The upstream repo ships the game
# data; Charles can overwrite games/pop/data with his own copy if he prefers.
if [ ! -x "$G/pop/prince" ]; then
  echo "[*] building SDLPoP from source (needs internet, ~5 min) ..."
  apt-get install -y -qq build-essential git libsdl2-dev libsdl2-image-dev libsdl2-mixer-dev >/dev/null 2>&1 || warn "SDLPoP build deps failed"
  rm -rf /tmp/SDLPoP
  if git clone -q --depth 1 https://github.com/NagyD/SDLPoP.git /tmp/SDLPoP 2>/dev/null && (cd /tmp/SDLPoP/src && make -j2 >/dev/null 2>&1); then
    install -m0755 /tmp/SDLPoP/prince "$G/pop/prince"
    [ -d "$G/pop/data" ] || cp -r /tmp/SDLPoP/data "$G/pop/data"
    [ -d "$G/pop/mods" ] || cp -r /tmp/SDLPoP/mods "$G/pop/mods" 2>/dev/null || true
    [ -f "$G/pop/SDLPoP.ini" ] || cp /tmp/SDLPoP/SDLPoP.ini "$G/pop/SDLPoP.ini"
    # fullscreen at the panel mode, no aspect letterboxing
    sed -i 's/^start_fullscreen *=.*/start_fullscreen = true/; s/^use_correct_aspect_ratio *=.*/use_correct_aspect_ratio = false/; s/^use_integer_scaling *=.*/use_integer_scaling = false/' "$G/pop/SDLPoP.ini" 2>/dev/null || true
    ok "SDLPoP built -> $G/pop/prince"
  else
    warn "SDLPoP build failed (see /tmp/SDLPoP)"
  fi
fi

# --- Doom: key_* values are DOS scancodes (chocolate-doom translates them): F=33 Z=44 X=45 C=46 A=30 D=32 Enter=28 Space=57 `=41 P=25
# --- Doom: 320x170 fullscreen, F/Z/X/C movement, A/D strafe, Enter = fire, Space = use
cat > "$G/doom/default.cfg" <<'CFG'
key_right 46
key_left 44
key_up 33
key_down 45
key_strafeleft 30
key_straferight 32
key_fire 28
key_use 57
key_strafe 56
key_speed 42
use_mouse 0
sfx_volume 8
music_volume 8
show_messages 1
screenblocks 10
detaillevel 0
usegamma 0
CFG
cat > "$G/doom/chocolate-doom.cfg" <<'CFG'
fullscreen 1
fullscreen_width 0
fullscreen_height 0
aspect_ratio_correct 0
integer_scaling 0
vga_porch_flash 0
force_software_renderer 1
startup_delay 0
show_endoom 0
key_menu_activate 41
key_menu_confirm 28
key_menu_back 14
key_menu_up 33
key_menu_down 45
key_menu_left 44
key_menu_right 46
key_pause 25
CFG
# chocolate-doom also reads its XDG dir; keep a copy there so the bindings apply even without -config
mkdir -p "$G/home/.local/share/chocolate-doom"
cp -f "$G/doom/default.cfg" "$G/doom/chocolate-doom.cfg" "$G/home/.local/share/chocolate-doom/"
chown -R pi "$G/home" "$G/doom" 2>/dev/null || true

# --- ECWolf: fullscreen at the panel mode (arrows = Fn+keys for now)
cat > "$G/wolf/ecwolf.cfg" <<'CFG'
Vid_FullScreen = 1;
Vid_Aspect = 0;
Vid_Vsync = 1;
Vid_FullScreenWidth = 0;
Vid_FullScreenHeight = 0;
MusicVolume = 12;
SoundVolume = 16;
CFG

# --- DOSBox (classic 0.74 on M5's image, via sdl12-compat -> SDL2 KMSDRM):
# panel fullscreen, plain surface output
cat > "$G/dosbox.conf" <<'CFG'
[sdl]
fullscreen = true
fullresolution = original
output = surface
autolock = false
usescancodes = true
[dosbox]
memsize = 16
[cpu]
core = normal
cputype = auto
cycles = 6000
[mixer]
rate = 22050
blocksize = 2048
[midi]
mididevice = none
[sblaster]
sbtype = sb16
[speaker]
pcspeaker = true
CFG
CATD="$(dirname "$(find "$G/catabyss" -iname 'catabyss.exe' -o -iname 'abysgame.exe' 2>/dev/null | head -1)" 2>/dev/null)"; [ -n "$CATD" ] && [ "$CATD" != "." ] || CATD="$G/catabyss"
cat > "$G/catabyss/game.conf" <<CFG
[autoexec]
@echo off
mount c "$CATD"
c:
if exist CATABYSS.EXE CATABYSS.EXE ^(a@&r`
if exist ABYSGAME.EXE ABYSGAME.EXE
exit
CFG
XEXE="$(find "$G/xargon" -not -path '*/Original Files/*' \( -iname 'xargon.exe' -o -iname 'xrfile01.exe' \) 2>/dev/null | head -1)"
if [ -n "$XEXE" ] && [ "$(dirname "$XEXE")" != "$G/xargon" ]; then
  cp -rn "$(dirname "$XEXE")"/. "$G/xargon"/ 2>/dev/null; XEXE="$G/xargon/$(basename "$XEXE")"
fi
XARD="$G/xargon"; XARN="$(basename "${XEXE:-XARGON.EXE}")"
cat > "$G/xargon/game.conf" <<CFG
[autoexec]
@echo off
mount c "$XARD"
c:
$XARN
exit
CFG
cat > "$G/README-games.txt" <<TXT
Tunnel R.A.T. games - what goes where
  doom/      nothing needed (Freedoom from apt)
  wolf/      Wolfenstein 3D SHAREWARE files (VSWAP.WL1 etc.), if game-data-packager couldn't fetch them
  catabyss/  Catacomb Abyss SHAREWARE files (CATABYSS.EXE + data) - freeware from 3D Realms
  xargon/    Xargon FREEWARE files (XARGON.EXE + data) - released free by the author
  pop/       Prince of Persia: your OWN game data (LEVELS.DAT, PRINCE.DAT, ...) in pop/data/
Keys: Doom uses F/Z/X/C = arrows, A/D strafe, Enter fire, Space use. Others: Fn + arrow keys.
TXT
chown -R "$U" "$G" 2>/dev/null || true
echo
echo "[done] games status:"
/opt/tunnel-rat/tr-games-cardputerzero.sh status | sed 's/|/  /g'
