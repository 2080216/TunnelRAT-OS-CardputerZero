#!/usr/bin/env python3
"""
Tunnel R.A.T. - direct framebuffer animation player (Cardputer Zero)
Writes pre-rendered RGB565 frames straight to /dev/fb0 (the SPI panel) with no
decoder startup - first frame lands in ~0.5s instead of mpv's ~5.5s, so there's
no blue gap after the firmware splash.

Frames file: concatenated raw RGB565LE frames, 320x170, 640-byte stride
(may be gzipped). Usage: tr-fbanim-cardputerzero.py [frames.bin[.gz]]
Sound: if /opt/tunnel-rat/tr-intro-cardputerzero.wav exists it plays from the
first animation frame (aplay on the ES8389 speaker). Drop any WAV there
(the installer converts mp3/ogg/m4a with ffmpeg when it can).
Env: TR_FPS (default 15), TR_HOLD (seconds to hold last frame, default 0.5),
     TR_SKIP (leading frames to skip = the static-rat intro, default 20)
"""
import os
import sys
import time
import gzip
import fcntl
import subprocess

SOUND = os.environ.get("TR_INTRO_WAV", "/opt/tunnel-rat/tr-intro-cardputerzero.wav")
# when in the animation the track starts (seconds): SOUND + ".at" holds a number,
# e.g. 20.3 for a clip that scores only the final stretch. Missing = 0 = first frame.
def _saved_vol():
    try:
        v = int(open("/opt/tunnel-rat/config/volume").read().strip())
        return str(max(0, min(100, v)) * 255 // 100)
    except Exception:
        return "200"

def sound_at():
    try:
        return float(open(SOUND + ".at").read().strip() or 0)
    except Exception:
        return 0.0


def speaker_dev():
    """ALSA device of the ES8389 codec (card 0 is HDMI = silent without a cable)"""
    try:
        out = subprocess.run(["aplay", "-l"], capture_output=True, text=True, timeout=5).stdout
        for ln in out.splitlines():
            if ln.startswith("card ") and "es8389" in ln.lower():
                return "plughw:%s,0" % ln.split(":")[0].split()[1]
    except Exception:
        pass
    return None


def start_sound():
    if not os.path.exists(SOUND):
        return None
    dev = speaker_dev()
    if dev:   # the codec boots muted; don't rely on tr-audio.service having run yet
        card = dev.split(":")[1].split(",")[0]
        v = _saved_vol()
        for args in (["sset", "Speaker", "on"], ["cset", "name=DACL Playback Volume", v], ["cset", "name=DACR Playback Volume", v]):
            subprocess.run(["amixer", "-c", card] + args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        return subprocess.Popen(["aplay", "-q"] + (["-D", dev] if dev else []) + [SOUND],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        return None

W, H, BPP = 320, 170, 2
FRAME = W * H * BPP            # 108800, matches stride 640 * 170
FB = "/dev/fb0"
FPS = float(os.environ.get("TR_FPS", "15"))
HOLD = float(os.environ.get("TR_HOLD", "0.5"))
path = sys.argv[1] if len(sys.argv) > 1 else "/opt/tunnel-rat/tr-frames-cardputerzero.bin.gz"

op = gzip.open if path.endswith(".gz") else open
delay = 1.0 / FPS

# Put the text console into GRAPHICS mode so fbcon stops drawing boot text over
# our frames (that overdraw was the flicker + black flashes at boot).
KDSETMODE = 0x4B3A
KD_TEXT = 0x00
KD_GRAPHICS = 0x01
tty = None
for ttypath in ("/dev/tty1", "/dev/tty0"):
    try:
        tty = os.open(ttypath, os.O_RDWR)
        fcntl.ioctl(tty, KDSETMODE, KD_GRAPHICS)
        break
    except Exception:
        if tty is not None:
            try:
                os.close(tty)
            except Exception:
                pass
        tty = None

try:
    fd = os.open(FB, os.O_RDWR)
except Exception as e:
    sys.stderr.write("fbanim: cannot open %s: %s\n" % (FB, e))
    if tty is not None:
        try:
            fcntl.ioctl(tty, KDSETMODE, KD_TEXT)
        except Exception:
            pass
    sys.exit(1)

# Boot-static handoff (tr-static.service is painting snow on fb0 right now):
#   1) open the (gzipped) animation and decode up to the first MOVING frame
#      while the snow is still covering the panel - the opening TR_SKIP frames
#      of the animation are the static rat (frames 1-20 = 1.3s), and Charles
#      wants the snow to cut STRAIGHT into motion, no held rat;
#   2) only once that frame is in memory, stop the static and paint it.
# Nothing is pre-painted any more (the old rat-frame slam was the "red rat on
# return"). Order: frame decoded -> static stopped -> frame painted.
SKIP = int(os.environ.get("TR_SKIP", "20"))
fsrc = op(path, "rb")
first = None
try:
    for _ in range(SKIP):
        if len(fsrc.read(FRAME)) < FRAME:
            break
    first = fsrc.read(FRAME)
    if len(first) < FRAME:          # animation shorter than SKIP: start at 0
        fsrc.close()
        fsrc = op(path, "rb")
        first = fsrc.read(FRAME)
except Exception:
    first = None

os.system("systemctl stop tr-static.service 2>/dev/null; "
          "pkill -f 'tr-ratwrite-cardputerzero.py' 2>/dev/null; "
          "pkill -f 'tr-static-cardputerzero.wav' 2>/dev/null; "       # the hiss loop + its aplay
          "systemctl stop fb_load.service 2>/dev/null")   # fb_load: old installs only
# warm HOME's imports into the page cache while the animation plays: a cold
# pygame import off the SD card is ~6 s on the Zero; cached it's well under 1 s
try:
    subprocess.Popen(["nice", "-n", "10", "/usr/bin/python3", "-c",
                      "import os; os.environ['PYGAME_HIDE_SUPPORT_PROMPT']='1'; os.environ['SDL_VIDEODRIVER']='dummy'; "
                      "import pygame, json, subprocess, threading, colorsys, glob; pygame.font.init()"],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
except Exception:
    pass
snd = None
SND_AT_FRAME = int(sound_at() * FPS)    # animation frame at which the track starts
frame_no = SKIP                         # we begin at frame SKIP (the static-rat frames are skipped)
if SND_AT_FRAME <= frame_no:
    snd = start_sound()                 # track starts with our first frame

last = None
try:
    with fsrc as f:
        nxt = time.monotonic()
        data = first
        while data and len(data) >= FRAME:
            os.lseek(fd, 0, 0)
            os.write(fd, data)
            last = data
            frame_no += 1
            if snd is None and SND_AT_FRAME and frame_no >= SND_AT_FRAME:
                snd = start_sound()     # cue the track at its frame
            nxt += delay
            s = nxt - time.monotonic()
            if s > 0:
                time.sleep(s)
            data = f.read(FRAME)
    # hold the final frame briefly so it doesn't flash away
    if last and HOLD > 0:
        end = time.monotonic() + HOLD
        while time.monotonic() < end:
            os.lseek(fd, 0, 0)
            os.write(fd, last)
            time.sleep(0.1)
finally:
    os.close(fd)
    if snd is not None:
        try: snd.wait(timeout=5)    # let the track finish if it's a hair longer
        except Exception:
            try: snd.kill()
            except Exception: pass
    # cover whatever gap is left before HOME with snow + hiss, stopped by HOME's flag
    try:
        subprocess.Popen(["systemd-run", "--unit=tr-static-end", "--collect", "--quiet",
                          "-p", "KillMode=control-group",
                          "--setenv=TR_STATIC_WAIT=0", "--setenv=TR_STATIC_MAX=20",
                          "--setenv=TR_STATIC_STOPFILE=/run/tunnel-rat/home-up",
                          "/usr/bin/python3", "/opt/tunnel-rat/tr-ratwrite-cardputerzero.py", "--now"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass
    # STAY in graphics mode holding the last frame: flipping back to text here
    # made fbcon paint tty1's text buffer (service banners) on the panel for the
    # seconds before HOME came up. HOME / the TUI set the mode they need.
    if tty is not None:
        try:
            os.close(tty)
        except Exception:
            pass
