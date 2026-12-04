#!/usr/bin/env python3
"""
Tunnel R.A.T. - THEME ENGINE (Cardputer Zero)

Everything on the device tracks a theme hue: HOME icons / ring / accents, the
HOME wallpaper (recoloured rat art), the TUI colour pair, and the power-on
firmware splash (.bin rebuilt for the next boot). Red (hue 0) is the default.

Recolouring works by HUE ROTATION from pristine red "master" copies, so it can
be re-applied any number of times without degrading:
    web/tr-home-bg-cardputerzero.master.png      -> web/tr-home-bg-cardputerzero.png
    web/CardputerZero_splash_rat.master.bin      -> /boot/firmware/CardputerZero_splash_rat.bin

The firmware .bin is ST7789 bytecode (init commands + 320 rows x 170 px of
big-endian RGB565); only the pixel regions are touched, every command byte is
left exactly as M5 shipped it (same size, same structure).

Usage (root - HOME calls it via sudo -n, sudoers rule from the installer):
    tr-theme-cardputerzero.py apply --icons H --bg H --splash H   (H = hue 0-359)
    tr-theme-cardputerzero.py apply --all H
    tr-theme-cardputerzero.py show
    tr-theme-cardputerzero.py reset           (= --all 0, red)
"""
import os, sys, colorsys, shutil

INSTALL = "/opt/tunnel-rat"
WEB = INSTALL + "/web"
THEME = INSTALL + "/theme.conf"
BG = WEB + "/tr-home-bg-cardputerzero.png"
BG_MASTER = WEB + "/tr-home-bg-cardputerzero.master.png"
BIN = "/boot/firmware/CardputerZero_splash_rat.bin"
BIN_MASTER = WEB + "/CardputerZero_splash_rat.master.bin"
TUI_THEME = INSTALL + "/config/theme"

NAMES = [(0, "Red"), (30, "Orange"), (55, "Yellow"), (120, "Green"),
         (180, "Cyan"), (240, "Blue"), (275, "Purple"), (300, "Magenta"),
         (330, "Pink")]


def hue_name(h):
    h = h % 360
    best = min(NAMES, key=lambda t: min(abs(t[0] - h), 360 - abs(t[0] - h)))
    return best[1]


def accent_rgb(h):
    """Icon/ring colour for a hue: saturated, bright (hue 0 ~= the old red)."""
    r, g, b = colorsys.hsv_to_rgb((h % 360) / 360.0, 0.82, 0.84)
    return (int(r * 255), int(g * 255), int(b * 255))


def read_theme():
    t = {"icons": 0, "bg": 0, "splash": 0}
    try:
        for ln in open(THEME):
            ln = ln.strip()
            for k in ("icons", "bg", "splash"):
                if ln.startswith(k + "_hue="):
                    t[k] = int(float(ln.split("=", 1)[1])) % 360
    except Exception:
        pass
    return t


def write_theme(t):
    r, g, b = accent_rgb(t["icons"])
    os.makedirs(os.path.dirname(THEME), exist_ok=True)
    with open(THEME, "w") as f:
        f.write("# Tunnel R.A.T. theme - written by tr-theme-cardputerzero.py\n")
        f.write("color=%d,%d,%d\n" % (r, g, b))              # HOME reads this
        f.write("icons_hue=%d\nbg_hue=%d\nsplash_hue=%d\n" % (t["icons"], t["bg"], t["splash"]))
        f.write("name=%s\n" % hue_name(t["icons"]))
    # TUI: colour name (nearest curses colour) - keeps the old red/green format
    try:
        os.makedirs(os.path.dirname(TUI_THEME), exist_ok=True)
        with open(TUI_THEME, "w") as f:
            f.write("color=%d,%d,%d\n" % (r, g, b))
    except Exception:
        pass


# --- hue rotation ---------------------------------------------------------
def make_shifter(delta_deg):
    """returns f(r,g,b)->(r,g,b) rotating hue by delta; memoised (art has few
    unique colours after 565 quantisation, so this is fast even in pure python)"""
    d = (delta_deg % 360) / 360.0
    cache = {}

    def f(r, g, b):
        k = (r << 16) | (g << 8) | b
        v = cache.get(k)
        if v is None:
            h, s, val = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
            if s < 0.08:                      # greys stay grey
                v = (r, g, b)
            else:
                rr, gg, bb = colorsys.hsv_to_rgb((h + d) % 1.0, s, val)
                v = (int(rr * 255 + 0.5), int(gg * 255 + 0.5), int(bb * 255 + 0.5))
            cache[k] = v
        return v
    return f


def recolor_png(src, dst, delta):
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    import pygame
    pygame.display.init()
    surf = pygame.image.load(src)
    w, h = surf.get_size()
    raw = pygame.image.tostring(surf, "RGB")
    if delta % 360 == 0:
        out = raw
    else:
        f = make_shifter(delta)
        ob = bytearray(len(raw))
        for i in range(0, len(raw), 3):
            r, g, b = f(raw[i], raw[i + 1], raw[i + 2])
            ob[i] = r; ob[i + 1] = g; ob[i + 2] = b
        out = bytes(ob)
    ns = pygame.image.fromstring(out, (w, h), "RGB")
    tmp = dst + ".tmp.png"
    pygame.image.save(ns, tmp)
    os.replace(tmp, dst)
    pygame.display.quit()


def bin_regions(d):
    """(offset, length) of every pixel row in the splash bytecode (320 rows)."""
    assert d[:10] == b"SPLASH ASM", "not a SPLASH ASM bin"
    assert d[257] == 0x10 and d[262] == 0x2C, "unexpected RAMWR layout"
    ln = d[260] | (d[261] << 8)
    regions = [(263, ln - 1)]
    i = 257 + 5 + ln
    while i < len(d) - 5:
        if d[i] == 0x10 and d[i + 1] == 0x00 and d[i + 2] == 0x01:
            L = d[i + 3] | (d[i + 4] << 8)
            regions.append((i + 5, L)); i += 5 + L
        else:
            break
    assert len(regions) == 320, "expected 320 rows, got %d" % len(regions)
    return regions


def recolor_bin(src, dst, delta):
    d = bytearray(open(src, "rb").read())
    if delta % 360 != 0:
        f = make_shifter(delta)
        for off, L in bin_regions(d):
            for p in range(off, off + L, 2):
                v = (d[p] << 8) | d[p + 1]                        # big-endian 565
                r = ((v >> 11) & 31) << 3; g = ((v >> 5) & 63) << 2; b = (v & 31) << 3
                r, g, b = f(r | (r >> 5), g | (g >> 6), b | (b >> 5))
                v = ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)
                d[p] = (v >> 8) & 0xFF; d[p + 1] = v & 0xFF
    tmp = dst + ".tmp"
    with open(tmp, "wb") as fo:
        fo.write(d)
    os.replace(tmp, dst)
    try:
        os.chmod(dst, 0o755)
    except Exception:
        pass


# --- commands -------------------------------------------------------------
def ensure_masters():
    """first run: snapshot the shipped (red) files as masters"""
    if not os.path.exists(BG_MASTER) and os.path.exists(BG):
        shutil.copy2(BG, BG_MASTER)
    if not os.path.exists(BIN_MASTER) and os.path.exists(BIN):
        shutil.copy2(BIN, BIN_MASTER)


def apply(t):
    ensure_masters()
    msgs = []
    write_theme(t)
    msgs.append("icons -> %s (hue %d)" % (hue_name(t["icons"]), t["icons"]))
    if os.path.exists(BG_MASTER):
        recolor_png(BG_MASTER, BG, t["bg"])
        msgs.append("wallpaper -> %s" % hue_name(t["bg"]))
    else:
        msgs.append("wallpaper master missing - skipped")
    if os.path.exists(BIN_MASTER):
        try:
            recolor_bin(BIN_MASTER, BIN, t["splash"])
            msgs.append("power-on splash -> %s (next boot)" % hue_name(t["splash"]))
        except Exception as e:
            msgs.append("splash NOT rebuilt: %s" % e)
    else:
        msgs.append("splash master missing - skipped")
    return msgs


def main(argv):
    if not argv or argv[0] in ("show", "-h", "--help"):
        t = read_theme()
        print("icons=%d (%s) bg=%d (%s) splash=%d (%s)" % (
            t["icons"], hue_name(t["icons"]), t["bg"], hue_name(t["bg"]),
            t["splash"], hue_name(t["splash"])))
        return 0
    if argv[0] == "reset":
        t = {"icons": 0, "bg": 0, "splash": 0}
    elif argv[0] == "apply":
        t = read_theme()
        a = argv[1:]
        i = 0
        while i < len(a):
            if a[i] == "--all" and i + 1 < len(a):
                v = int(float(a[i + 1])) % 360; t = {"icons": v, "bg": v, "splash": v}; i += 2
            elif a[i] in ("--icons", "--bg", "--splash") and i + 1 < len(a):
                t[a[i][2:]] = int(float(a[i + 1])) % 360; i += 2
            else:
                i += 1
    else:
        print(__doc__); return 2
    if os.geteuid() != 0:
        print("needs root (sudo)"); return 1
    for m in apply(t):
        print(m)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
