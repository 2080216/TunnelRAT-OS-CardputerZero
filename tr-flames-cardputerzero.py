#!/usr/bin/env python3
"""
Tunnel R.A.T. - FLAMES (Cardputer Zero)
Full-panel fire (the classic Doom fire effect) in the theme colour, written
straight to /dev/fb0. The cover for the duress wipe: it preloads everything it
needs and then never touches the filesystem again, so it keeps burning while
the storage underneath it is being destroyed.

Usage: tr-flames-cardputerzero.py [seconds]     (default: forever)
Env:   TR_FLAME_HUE=0..359 (default: icons_hue from /opt/tunnel-rat/theme.conf)
"""
import os, sys, time, fcntl, colorsys, random

W, H = 320, 170
FW, FH = 160, 85                      # simulate at half res, upscale x2
KDSETMODE, KD_GRAPHICS = 0x4B3A, 0x01
THEME = "/opt/tunnel-rat/theme.conf"


def theme_hue():
    try:
        return int(os.environ["TR_FLAME_HUE"]) % 360
    except Exception:
        pass
    try:
        for ln in open(THEME):
            if ln.startswith("icons_hue="):
                return int(float(ln.split("=", 1)[1])) % 360
    except Exception:
        pass
    return 0


def palette565(hue):
    """37 entries: black -> deep theme colour -> bright -> near white (RGB565 LE)"""
    out = []
    for i in range(37):
        t = i / 36.0
        if t < 0.15:
            r, g, b = colorsys.hsv_to_rgb(hue / 360.0, 1.0, t / 0.15 * 0.45)
        elif t < 0.7:
            r, g, b = colorsys.hsv_to_rgb(hue / 360.0, 1.0, 0.45 + (t - 0.15) / 0.55 * 0.55)
        else:
            k = (t - 0.7) / 0.3
            r, g, b = colorsys.hsv_to_rgb(((hue + 25 * k) % 360) / 360.0, 1.0 - 0.85 * k, 1.0)
        v = ((int(r * 31) & 31) << 11) | ((int(g * 63) & 63) << 5) | (int(b * 31) & 31)
        out.append(v)
    return out


def main():
    secs = float(sys.argv[1]) if len(sys.argv) > 1 else 0.0
    for tty in ("/dev/tty0", "/dev/tty1"):
        try:
            t = os.open(tty, os.O_RDWR); fcntl.ioctl(t, KDSETMODE, KD_GRAPHICS); os.close(t)
        except Exception:
            pass
    pal = palette565(theme_hue())
    fd = os.open("/dev/fb0", os.O_RDWR)
    try:
        import numpy as np
        pal_np = np.array(pal, dtype="<u2")
        fire = np.zeros((FH, FW), dtype=np.int16)
        fire[FH - 1, :] = 36
        xs = np.arange(FW)
        end = time.monotonic() + secs if secs > 0 else None
        while end is None or time.monotonic() < end:
            # Doom fire: each cell feeds the one above, drifting sideways and cooling
            for y in range(1, FH):
                src = fire[y]
                rnd = np.random.randint(0, 4, FW)
                dst = (xs - rnd + 1) % FW
                fire[y - 1, dst] = np.maximum(src - (rnd & 1), 0)
            img = pal_np[fire]                                  # FH x FW uint16
            img = np.repeat(np.repeat(img, 2, axis=0), 2, axis=1)   # -> 170 x 320
            os.lseek(fd, 0, 0); os.write(fd, img.tobytes())
            time.sleep(0.03)
    except ImportError:
        # pure-python fallback (slower, still burns)
        fire = [[0] * FW for _ in range(FH)]
        fire[FH - 1] = [36] * FW
        end = time.monotonic() + secs if secs > 0 else None
        while end is None or time.monotonic() < end:
            for y in range(1, FH):
                row, up = fire[y], fire[y - 1]
                for x in range(FW):
                    r = random.randint(0, 3)
                    up[(x - r + 1) % FW] = max(row[x] - (r & 1), 0)
            buf = bytearray()
            for y in range(FH):
                line = b"".join(pal[v].to_bytes(2, "little") * 2 for v in fire[y])
                buf += line + line
            os.lseek(fd, 0, 0); os.write(fd, bytes(buf))
            time.sleep(0.05)
    finally:
        os.close(fd)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
