#!/usr/bin/env python3
"""
Tunnel R.A.T. - boot STATIC (Cardputer Zero)

Covers the gap between the firmware rat and the rat/animation with TV snow.

Runs as tr-static.service, started EARLY in boot (long before the panel driver
loads at ~19.6s). It pre-builds the snow, then sits polling /sys for the moment
panel-mipi-dbi takes over fb0 (fb0's name flips from "simple" to a "*drm*" name)
and starts painting within ~50ms of that. It keeps painting until the intro
player stops it (right before it paints the rat), hard-capped at TR_STATIC_MAX.

WHY A SERVICE AND NOT udev RUN+= : the udev-fired painter cold-started python
during the boot I/O storm and took ~3s to draw its first frame on the Zero 2
(blue panel the whole time), and udev withholds card1 from systemd until the
RUN program exits - so it delayed fb_load as well. Being already-running is the
whole trick: there is nothing to start when the panel appears.

While fb_load holds the panel via DRM (~21s) fbdev writes are not scanned out,
so the loop running underneath is harmless.

Sound: TR_STATIC_HISS=1 (default) plays white-noise hiss on the speaker while
the snow is up - stopped with the painter.
Env: TR_STATIC_MODE=gray|color (default gray = classic TV snow)
     TR_STATIC_FPS (default 20)   TR_STATIC_MAX (seconds of snow, default 20)
     TR_STATIC_WAIT (max seconds to wait for the panel, default 120)
Usage: tr-ratwrite-cardputerzero.py            # wait for panel, then snow
       tr-ratwrite-cardputerzero.py --now      # snow immediately (testing)
"""
import os
import sys
import fcntl
import time
import random
import subprocess

HISS = os.environ.get("TR_STATIC_HISS", "1") == "1"

KDSETMODE = 0x4B3A
KD_GRAPHICS = 0x01
W, H, BPP = 320, 170, 2
FRAME = W * H * BPP                       # 108800 (stride 640, contiguous)
FB = "/dev/fb0"
FBNAME = "/sys/class/graphics/fb0/name"
MODE = os.environ.get("TR_STATIC_MODE", "gray").lower()
FPS = float(os.environ.get("TR_STATIC_FPS", "20"))
MAXS = float(os.environ.get("TR_STATIC_MAX", "20"))
WAIT = float(os.environ.get("TR_STATIC_WAIT", "120"))
STOPFILE = os.environ.get("TR_STATIC_STOPFILE", "")     # exit as soon as this file appears

# gray RGB565LE lookup: one random byte -> one 16-bit gray pixel (5-bit level)
_LUT = []
for b in range(256):
    v = b >> 3                            # 0..31
    px = (v << 11) | ((v << 1) << 5) | v  # r=v g=2v b=v  (neutral gray)
    _LUT.append(px.to_bytes(2, "little"))


def _saved_vol():
    try:
        v = int(open("/opt/tunnel-rat/config/volume").read().strip())
        return str(max(0, min(100, v)) * 255 // 100)
    except Exception:
        return "200"

def speaker_card(wait=0.0):
    """ALSA card number of the ES8389 codec; it registers ~1 s AFTER the panel
    at boot, so optionally wait for it."""
    end = time.monotonic() + wait
    while True:
        try:
            out = subprocess.run(["aplay", "-l"], capture_output=True, text=True, timeout=5).stdout
            for ln in out.splitlines():
                if ln.startswith("card ") and "es8389" in ln.lower():
                    return ln.split(":")[0].split()[1]
        except Exception:
            pass
        if time.monotonic() >= end:
            return None
        time.sleep(0.25)


_HISS = {"p": None, "stop": False}
STATIC_WAV = os.environ.get("TR_STATIC_WAV", "/opt/tunnel-rat/tr-static-cardputerzero.wav")


def start_hiss():
    """TV-static sound while the snow is up: a pre-rendered WAV (S16/48k/stereo,
    the format this codec is known to play) via aplay, looped. Runs from a
    thread because the codec registers ~1 s AFTER the panel does."""
    if not HISS or not os.path.exists(STATIC_WAV):
        return None
    import threading

    def run():
        card = speaker_card(wait=12.0)
        if card is None or _HISS["stop"]:
            return
        v = _saved_vol()
        for args in (["sset", "Speaker", "on"], ["cset", "name=DACL Playback Volume", v],
                     ["cset", "name=DACR Playback Volume", v]):
            subprocess.run(["amixer", "-c", card] + args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if _HISS["stop"]:
            return
        # loop the file until stopped (the snow rarely outlasts one pass anyway)
        cmd = "while :; do aplay -q -D plughw:%s,0 '%s' || exit 0; done" % (card, STATIC_WAV)
        try:
            _HISS["p"] = subprocess.Popen(["sh", "-c", cmd], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                          preexec_fn=os.setsid)
        except Exception:
            _HISS["p"] = None
    threading.Thread(target=run, daemon=True).start()
    return _HISS


def stop_hiss():
    _HISS["stop"] = True
    p = _HISS.get("p")
    if p is not None:
        try: os.killpg(os.getpgid(p.pid), 15)
        except Exception: pass
    # belt and braces: the loop shell / aplay by name (whatever started them)
    subprocess.run(["pkill", "-f", "tr-static-cardputerzero.wav"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def graphics_mode():
    # active vt (tty0) + tty1 -> KD_GRAPHICS so fbcon can't draw over us
    for ttypath in ("/dev/tty0", "/dev/tty1"):
        try:
            t = os.open(ttypath, os.O_RDWR)
            fcntl.ioctl(t, KDSETMODE, KD_GRAPHICS)
            os.close(t)
        except Exception:
            pass


def snow_pool():
    """One big random buffer; every frame is a random even-offset slice of it,
    so per-frame cost is ~zero (important on the Zero's little A53)."""
    n = FRAME * 3
    if MODE == "color":
        return os.urandom(n)
    rnd = os.urandom(n // 2)
    return b"".join([_LUT[b] for b in rnd])


def one_frame(pool):
    off = random.randrange(0, (len(pool) - FRAME) // 2) * 2
    return pool[off:off + FRAME]


def fb0_is_panel():
    """True once fb0 belongs to the DRM panel driver (not simplefb)."""
    try:
        with open(FBNAME) as f:
            name = f.read().strip().lower()
    except Exception:
        return False
    if not name or name.startswith("simple"):
        return False
    return os.path.exists(FB)


def wait_for_panel():
    end = time.monotonic() + WAIT
    while time.monotonic() < end:
        if fb0_is_panel():
            return True
        time.sleep(0.01)
    return False


def snow():
    pool = snow_pool()                     # built BEFORE the panel shows up
    if "--now" not in sys.argv[1:]:
        if not wait_for_panel():
            sys.stderr.write("tr-static: panel fb0 never appeared\n")
            return 1
    graphics_mode()
    hiss = start_hiss()
    # the panel node can appear a hair before it's writable - retry briefly
    fd = None
    for _ in range(50):
        try:
            fd = os.open(FB, os.O_RDWR)
            break
        except Exception:
            time.sleep(0.02)
    if fd is None:
        sys.stderr.write("tr-static: cannot open fb0\n")
        return 1
    delay = 1.0 / FPS
    end = time.monotonic() + MAXS
    if STOPFILE:
        try: os.remove(STOPFILE)          # stale flag from the last run
        except Exception: pass
    try:
        while time.monotonic() < end:
            if STOPFILE and os.path.exists(STOPFILE):
                break
            os.lseek(fd, 0, 0)
            try:
                os.write(fd, one_frame(pool))
            except OSError:
                time.sleep(0.05)          # fb0 briefly unavailable; keep going
                continue
            time.sleep(delay)
    finally:
        os.close(fd)
        stop_hiss()
    return 0


if __name__ == "__main__":
    sys.exit(snow())
