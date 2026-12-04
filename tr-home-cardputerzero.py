#!/usr/bin/env python3
"""
Tunnel R.A.T. - panel HOME launcher (Cardputer Zero) - DOUBLE GRID

Draws straight to the SPI panel via SDL/KMSDRM (no compositor), the same
direct-to-DRM path the intro uses. Background = the scratch-font splash art.

Every tool is on the home screen (no TOOLS folder): two rows of icon tiles,
paged left/right. Column-major order, so LEFT/RIGHT walks along a row and
UP/DOWN flips between the two rows; running off a page edge turns the page.

Opening a tool icon shows its FOLDER: a panel-drawn list of that tool's
actions (pulled live from the TUI's menu), each of which runs through the TUI
engine and comes straight back to the folder.

Keys (no Fn needed on the Cardputer keyboard):
       F = up   Z = left   X = down   C = right     (real arrows work too)
       Enter/Space = open   1-9/0 = quick pick on this page   Tab = next page
       Backspace = back (folders)   Q (shift) = quit to TUI
"""
import os, sys, time, subprocess, fcntl

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")   # no "Hello from the pygame community" on the panel
os.environ.setdefault("SDL_VIDEODRIVER", "kmsdrm")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("SDL_KMSDRM_DEVICE_INDEX", "1")   # card1 = SPI panel

INSTALL = "/opt/tunnel-rat"
BG = INSTALL + "/web/tr-home-bg-cardputerzero.png"
ICONS = INSTALL + "/web/tr-icons-cardputerzero.png"     # white masks, tinted here
ICONS_IDX = INSTALL + "/web/tr-icons-cardputerzero.json"
THEME_FILE = INSTALL + "/theme.conf"                    # written by the theme engine
THEME_ENGINE = INSTALL + "/tr-theme-cardputerzero.py"   # runs as root via sudo -n
AUDIO_SH = "/opt/tunnel-rat/tr-audio-cardputerzero.sh"
BURN = INSTALL + "/tr-burn-cardputerzero.sh"            # duress wipe, root via sudo -n
HDMI_FLAG = "/run/tunnel-rat/hdmi"                      # present while the HDMI desktop is up
UP_FLAG = "/run/tunnel-rat/home-up"                     # HOME painted: tells the boot snow cover to stop
TUI = [INSTALL + "/venv/bin/python", INSTALL + "/tunnelrat-tui-cardputerzero.py"]
TUI_FALLBACK = INSTALL + "/tr-launch.sh"
MEDIA = ["/usr/bin/python3", INSTALL + "/tr-media-cardputerzero.py"]
CAMERA = ["/usr/bin/python3", INSTALL + "/tr-camera-cardputerzero.py"]
QR = ["/usr/bin/python3", INSTALL + "/tr-qr-cardputerzero.py"]
MIC = ["/usr/bin/python3", INSTALL + "/tr-mic-cardputerzero.py"]
IMU = ["/usr/bin/python3", INSTALL + "/tr-imu-cardputerzero.py"]
TRAPCAM = ["/usr/bin/python3", INSTALL + "/tr-trapcam-cardputerzero.py"]
GALLERY = ["/usr/bin/python3", INSTALL + "/tr-gallery-cardputerzero.py"]
IPCAM = ["/usr/bin/python3", INSTALL + "/tr-ipcam-cardputerzero.py"]
BUNDLE = ["/usr/bin/python3", INSTALL + "/tr-bundle-cardputerzero.py"]
INFO = ["/usr/bin/python3", INSTALL + "/tr-info-cardputerzero.py"]
JAMDET_SH = INSTALL + "/tr-jamdet.sh"                  # RF watch, root via sudo -n
GAMES = INSTALL + "/tr-games-cardputerzero.sh"
PIPACK = ["/usr/bin/python3", INSTALL + "/tr-pipack-cardputerzero.py"]
RATMAIL = INSTALL + "/tr-ratmail-cardputerzero.py"
TERM_APP = INSTALL + "/tr-term-cardputerzero.py"   # pygame terminal over the wallpaper
# text tool sections run inside tr-term (wallpaper behind text); graphical
# apps (Radar, SDR, NFC, IR, caps) drive the panel directly and are NOT wrapped.
TERM_SECTIONS = {"Blue Team", "Red Team", "OSINT", "BT Scan", "BT Red", "Network", "Wardriving",
                 "Capture", "System", "Comms", "Voice"}

CAP = {
    "nfc":  "/usr/share/APPLaunch/bin/M5CardputerZero-Cap-CC1101-NFC",
    "subg": "/usr/share/APPLaunch/bin/M5CardputerZero-Cap-CC1101-SubG-Chat",
    "lora": "/usr/share/Cap-LoRa-1262/bin/Cap-LoRa-1262",
    "gps":  "/usr/share/APPLaunch/bin/M5CardputerZero-Cap-LoRa-1262-GPS",
}

# label, icon, kind, key
#   icon -> name in tr-icons-cardputerzero.json (glyph fallback if sheet missing)
#   tui  -> FOLDER view of TUI section <key>; items run via the TUI engine
#   cap  -> M5 cap app
#   media -> SD-card media player
#   games -> native GAMES folder (tr-games-cardputerzero.sh status / <key>)
#   pipack -> native PiPack remote app (same API as the PicoCalc app)
#   soon -> placeholder
APPS = [
    ("WiFi",     "wifi",     "tui",  "WiFi"),
    ("BT",       "bt",       "tui",  "Bluetooth"),
    ("SUB-GHZ",  "subghz",   "tui",  "Sub-GHz"),
    ("SDR",      "sdr",      "tui",  "SDR"),
    ("NFC",      "nfc",      "tui",  "NFC"),
    ("IR",       "ir",       "tui",  "IR"),
    ("LoRa",     "lora",     "tui",  "LoRa"),
    ("nRF24",    "nrf",      "tui",  "nRF24"),
    ("GPS",      "gps",      "tui",  "GPS"),
    ("RADAR",    "radar",    "tui",  "Radar"),
    ("WARDRIVE", "wardrive", "tui",  "Wardriving"),
    ("OSINT",    "osint",    "tui",  "OSINT"),
    ("MAIL",     "mail",     "mailapp", "ratmail"),
    ("CAPTURE",  "capture",  "tui",  "Capture"),
    ("COMMS",    "comms",    "tui",  "Comms"),
    ("VOICE",    "voice",    "tui",  "Voice"),
    ("PiPACK",   "pipack",   "pipack", "pipack"),
    ("MEDIA",    "media",    "media","media"),
    ("CAMERA",   "camera",   "camera","camera"),
    ("QR",       "qr",       "qr",   "qr"),
    ("PHOTOS",   "gallery",  "gallery","gallery"),
    ("IPCAM",    "ipcam",    "ipcam","ipcam"),
    ("MIC",      "mic",      "mic",  "mic"),
    ("IMU",      "imu",      "imu",  "imu"),
    ("TRAP",     "trapcam",  "trapcam", "trapcam"),
    ("JAMWATCH", "jamdet",   "jamdet", "jamdet"),
    ("GAMES",    "games",    "games", "games"),
    ("INFO",     "info",     "info", "info"),
    ("EVIDENCE", "bundle",   "bundle","bundle"),
    ("SETTINGS", "settings", "tui",  "System"),
]

# HUBS: a tile that opens into sub-folders instead of a flat tool list.
# WiFi now holds Blue Team (defend), Red Team (attack) and the Network utils.
HUBS = {
    "WiFi": [
        ("Blue Team  - defend", "Blue Team"),
        ("Red Team  - attack",  "Red Team"),
        ("Network  - ip / AP",  "Network"),
    ],
    "Bluetooth": [
        ("Scan & Info",         "BT Scan"),
        ("Spam  - red team",    "BT Red"),
    ],
}
GLYPH = {"wifi": "~", "bt": "*", "radar": "@", "subghz": "((", "sdr": "^",
         "nfc": "))", "ir": "=>", "lora": "/\\", "gps": "<>", "wardrive": "#",
         "capture": "[]", "comms": "<-", "voice": "))", "media": "|>",
         "pipack": "P", "games": "G", "settings": "%",
         "blue": "B+", "red": "R!", "mail": "@>", "osint": "0o", "nrf": "24",
         "camera": "()", "qr": "::", "mic": "o)", "imu": "+|", "info": "?i", "trapcam": "!o", "gallery": "[o", "ipcam": "=o", "bundle": "[#", "jamdet": "!~"}

W, H = 320, 170
ROWS = 2
COLS = 5                     # per page -> 10 tiles a page
TOP = 46                     # title band of the background art
RED = (210, 40, 40)
RED_HI = (255, 80, 80)


# --- status corner: battery (bq27220 fuel gauge via sysfs) + wifi (nmcli) ------
import threading
_STATUS = {"bat": None, "chg": False, "ssid": "", "sig": -1, "ip": ""}


def _bat_path():
    import glob
    for base in sorted(glob.glob("/sys/class/power_supply/*")):
        try:
            if open(base + "/type").read().strip() == "Battery" and os.path.exists(base + "/capacity"):
                return base
        except Exception:
            pass
    return None


def status_loop():
    bat = _bat_path()
    while True:
        try:
            if bat:
                cap = int(open(bat + "/capacity").read().strip())
                # bq27220 straight out of the box is uncalibrated and can report a
                # few % on a full pack: cross-check against the cell voltage
                try:
                    uv = int(open(bat + "/voltage_now").read().strip())
                    if uv > 100000:                      # microvolts
                        vpct = int(max(0.0, min(1.0, (uv / 1e6 - 3.40) / (4.15 - 3.40))) * 100)
                        if abs(vpct - cap) > 40:
                            cap = vpct
                except Exception:
                    pass
                _STATUS["bat"] = cap
                st = open(bat + "/status").read().strip().lower() if os.path.exists(bat + "/status") else ""
                _STATUS["chg"] = st in ("charging", "full")
        except Exception:
            _STATUS["bat"] = None
        try:
            out = subprocess.run(["nmcli", "-t", "-f", "ACTIVE,SIGNAL,SSID", "dev", "wifi"],
                                 capture_output=True, text=True, timeout=8).stdout
            ssid, sig = "", -1
            for ln in out.splitlines():
                parts = ln.split(":", 2)
                if len(parts) == 3 and parts[0] == "yes":
                    sig = int(parts[1] or 0); ssid = parts[2]; break
            if sig < 0:
                # not NetworkManager-managed (or nmcli can't see it): ask the kernel
                link = subprocess.run(["sh", "-c", "for i in $(iw dev 2>/dev/null | awk '/Interface/{print $2}'); do iw dev $i link 2>/dev/null; done"],
                                      capture_output=True, text=True, timeout=6).stdout
                for ln in link.splitlines():
                    ln = ln.strip()
                    if ln.startswith("SSID:"):
                        ssid = ln[5:].strip()
                    elif ln.startswith("signal:"):
                        try:
                            dbm = int(ln.split()[1]); sig = max(0, min(100, 2 * (dbm + 100)))
                        except Exception:
                            sig = 50
                if ssid and sig < 0:
                    sig = 50
            _STATUS["ssid"], _STATUS["sig"] = ssid, sig
            ip = subprocess.run(["sh", "-c", "ip -4 -o addr show scope global | awk '{print $4}' | head -1"],
                                capture_output=True, text=True, timeout=5).stdout.strip()
            _STATUS["ip"] = ip.split("/")[0]
        except Exception:
            pass
        time.sleep(5)


def draw_status(pygame, screen, font, W, acc):
    """top-right corner: wifi bars + battery. Returns nothing."""
    x = W - 4
    # battery: 18x8 body + nub, fill level, red < 20%, bolt when charging
    b = _STATUS["bat"]
    body = pygame.Rect(x - 20, 3, 18, 8)
    pygame.draw.rect(screen, (200, 200, 200), body, width=1, border_radius=2)
    pygame.draw.rect(screen, (200, 200, 200), (x - 2, 5, 2, 4))
    if b is not None:
        col = (230, 60, 60) if b < 20 else (90, 220, 110) if b > 50 else (240, 190, 50)
        w = max(1, int(14 * b / 100))
        pygame.draw.rect(screen, col, (body.x + 2, body.y + 2, w, 4))
        if _STATUS["chg"]:
            pygame.draw.polygon(screen, (255, 255, 255), [(body.x + 9, body.y + 1), (body.x + 6, body.y + 5), (body.x + 8, body.y + 5), (body.x + 7, body.y + 8), (body.x + 11, body.y + 3), (body.x + 9, body.y + 3)])
        t = font.render("%d%%" % b, True, (220, 220, 220))
        screen.blit(t, t.get_rect(midright=(body.x - 3, 7)))
        x = body.x - 3 - t.get_width() - 4
    else:
        x = body.x - 4
    # wifi: 4 bars
    sig = _STATUS["sig"]
    for i in range(4):
        h = 3 + i * 2
        on = sig >= 0 and sig > i * 25
        col = acc if on else (70, 70, 70)
        pygame.draw.rect(screen, col, (x - 14 + i * 3, 11 - h, 2, h))
    if sig < 0:
        pygame.draw.line(screen, (230, 60, 60), (x - 14, 3), (x - 4, 11), 1)


def theme_color():
    """Theme colour (icons / ring / accents). Red unless theme.conf says so."""
    try:
        for ln in open(THEME_FILE):
            if ln.strip().startswith("color="):
                r, g, b = [int(v) for v in ln.split("=", 1)[1].split(",")[:3]]
                return (r, g, b)
    except Exception:
        pass
    return RED


def read_theme_hues():
    t = {"icons": 0, "bg": 0, "splash": 0}
    try:
        for ln in open(THEME_FILE):
            ln = ln.strip()
            for k in t:
                if ln.startswith(k + "_hue="):
                    t[k] = int(float(ln.split("=", 1)[1])) % 360
    except Exception:
        pass
    return t


def hue_rgb(h, s=0.82, v=0.84):
    import colorsys
    r, g, b = colorsys.hsv_to_rgb((h % 360) / 360.0, s, v)
    return (int(r * 255), int(g * 255), int(b * 255))


HUE_NAMES = [(0, "Red"), (30, "Orange"), (55, "Yellow"), (120, "Green"),
             (180, "Cyan"), (240, "Blue"), (275, "Purple"), (300, "Magenta"),
             (330, "Pink")]


def hue_name(h):
    h %= 360
    return min(HUE_NAMES, key=lambda t: min(abs(t[0] - h), 360 - abs(t[0] - h)))[1]


def lighten(c, k=0.35):
    return tuple(min(255, int(v + (255 - v) * k)) for v in c)


def load_icons(pygame, size):
    """sheet of white masks -> {name: (normal, highlighted)} tinted surfaces"""
    import json
    out = {}
    try:
        idx = json.load(open(ICONS_IDX))
        sheet = pygame.image.load(ICONS).convert_alpha()
        n = idx["size"]
        base, hi = theme_color(), lighten(theme_color())
        for i, name in enumerate(idx["order"]):
            ic = sheet.subsurface(pygame.Rect(i * n, 0, n, n)).copy()
            if size != n:
                ic = pygame.transform.smoothscale(ic, (size, size))
            pair = []
            for col in (base, hi):
                t = ic.copy()
                t.fill(col + (255,), special_flags=pygame.BLEND_RGBA_MULT)
                pair.append(t)
            out[name] = tuple(pair)
    except Exception:
        pass
    return out
WHITE = (235, 235, 235)
DIM = (150, 150, 150)
PANEL = (18, 12, 14)
RING = (70, 40, 40)


# Cardputer keyboard: the arrow legends need Fn, so these plain keys ARE the
# arrows here (Charles's layout): F=up  Z=left  X=down  C=right
def is_back(pygame, e):
    """Esc, or the Cardputer's ESC key which sends a backtick without Fn"""
    return e.key in (pygame.K_ESCAPE, pygame.K_BACKQUOTE) or e.unicode == "`"


def nav_key(pygame, e):
    """-> 'up' | 'down' | 'left' | 'right' | None"""
    k = e.key
    if k in (pygame.K_UP, pygame.K_f):
        return "up"
    if k in (pygame.K_DOWN, pygame.K_x):
        return "down"
    if k in (pygame.K_LEFT, pygame.K_z):
        return "left"
    if k in (pygame.K_RIGHT, pygame.K_c):
        return "right"
    return None


def tui_cmd():
    return [TUI_FALLBACK] if os.access(TUI_FALLBACK, os.X_OK) else list(TUI)


def term_cmd(title, argv):
    """Wrap a command so it runs inside the themed terminal (wallpaper behind the
    text).  Falls back to the raw command if tr-term isn't present."""
    if os.path.exists(TERM_APP):
        return ["/usr/bin/python3", TERM_APP, "--title", title, "--"] + list(argv)
    return list(argv)


def term_available():
    return os.path.exists(TERM_APP)


_FOLDER_CACHE = {}


# HOME-native entries that sit at the top of a folder (not TUI items)
NATIVE = {"System": ["Wi-Fi network", "Bluetooth headphones", "Volume", "Theme / colors", "Burn the house down",
                     "Burn: set duress code", "Burn: dry run (flames test)"]}


def folder_items(section):
    """[label, ...] for a TUI section (what the TUI itself would show),
    with any HOME-native entries first."""
    if section in _FOLDER_CACHE:
        return _FOLDER_CACHE[section]
    items = list(NATIVE.get(section, []))
    try:
        import json
        out = subprocess.check_output(tui_cmd() + ["--list", section],
                                      stderr=subprocess.DEVNULL, timeout=20)
        data = json.loads(out.decode("utf-8", "replace") or "{}")
        for k, v in data.items():
            if k.lower() == section.lower():
                items += list(v)
    except Exception:
        pass
    _FOLDER_CACHE[section] = items
    return items


def games_list():
    """[(key, label, ready, note)] from the games launcher"""
    out = []
    try:
        txt = subprocess.check_output([GAMES, "status"], stderr=subprocess.DEVNULL,
                                      timeout=15).decode("utf-8", "replace")
        for ln in txt.splitlines():
            parts = ln.strip().split("|")
            if len(parts) >= 3:
                out.append((parts[0], parts[1], parts[2] == "ready",
                            parts[3] if len(parts) > 3 else ""))
    except Exception:
        pass
    return out


def run_game(key):
    import pygame
    pygame.display.quit()
    pygame.quit()
    blank_panel(graphics=False)        # the launcher may need to print a "not ready" note
    try:
        subprocess.call([GAMES, key])
    except Exception:
        pass
    finally:
        os.system("stty sane 2>/dev/null")
        blank_panel(graphics=True)


def run_item(section, label):
    """Run one TUI menu entry on the panel, inside the themed terminal (wallpaper
    stays behind the text), then return."""
    import pygame
    pygame.display.quit()
    pygame.quit()
    use_term = term_available() and section in TERM_SECTIONS
    blank_panel(graphics=use_term)     # tr-term draws graphics; raw curses needs text
    try:
        inner = tui_cmd() + ["--item", section, label]
        subprocess.call(term_cmd(label, inner) if use_term else inner)
    except Exception:
        pass
    finally:
        os.system("stty sane 2>/dev/null")
        blank_panel(graphics=True)


# --- panel handoff: whenever pygame lets go of the panel, fbcon paints tty1's
# text buffer (banners, leftovers) on it. Blank the console AND the framebuffer
# and hold graphics mode so the user sees black (or the app), never text.
KDSETMODE, KD_TEXT, KD_GRAPHICS = 0x4B3A, 0x00, 0x01

def panel_mode(graphics):
    for ttypath in ("/dev/tty1", "/dev/tty0"):
        try:
            t = os.open(ttypath, os.O_RDWR)
            fcntl.ioctl(t, KDSETMODE, KD_GRAPHICS if graphics else KD_TEXT)
            os.close(t)
        except Exception:
            pass

def blank_panel(graphics=True):
    """clear tty1's text, paint fb0 black, optionally hold graphics mode"""
    try:
        sys.stdout.write("\033[?25l\033[2J\033[H"); sys.stdout.flush()
    except Exception:
        pass
    try:
        fd = os.open("/dev/fb0", os.O_WRONLY)
        try:
            os.write(fd, bytes(320 * 170 * 2))
        finally:
            os.close(fd)
    except Exception:
        pass
    panel_mode(graphics)


def run_app(kind, key):
    """Drop DRM, run the chosen app on the panel, then come back."""
    import pygame
    pygame.display.quit()
    pygame.quit()
    use_term = term_available() and kind == "tui" and key in TERM_SECTIONS
    blank_panel(graphics=(kind not in ("media", "cap", "camera", "qr", "mic", "imu", "info", "trapcam", "gallery", "ipcam", "bundle", "jamdet") and (use_term or kind not in ("tui",))))
    try:
        if kind == "tui":
            inner = (tui_cmd() if os.access(TUI_FALLBACK, os.X_OK) else TUI) + ["--section", key]
            if use_term:
                subprocess.call(term_cmd(key.upper(), inner))
            else:
                subprocess.call(inner)
        elif kind == "media":
            subprocess.call(MEDIA)
        elif kind == "camera":
            subprocess.call(CAMERA)
        elif kind == "qr":
            subprocess.call(QR)
        elif kind == "mic":
            subprocess.call(MIC)
        elif kind == "imu":
            subprocess.call(IMU)
        elif kind == "trapcam":
            subprocess.call(TRAPCAM)
        elif kind == "gallery":
            subprocess.call(GALLERY)
        elif kind == "ipcam":
            subprocess.call(IPCAM)
        elif kind == "bundle":
            subprocess.call(BUNDLE)
        elif kind == "jamdet":
            subprocess.call(["sudo", "-n", JAMDET_SH])
        elif kind == "info":
            subprocess.call(INFO)
        elif kind == "pipack":
            subprocess.call(PIPACK)
        elif kind == "cap":
            binp = CAP.get(key)
            if binp and os.path.exists(binp):
                subprocess.call(["sudo", "-n", binp, ""])
        # "soon": nothing to run yet - draw() shows the note
    except Exception:
        pass
    finally:
        os.system("stty sane 2>/dev/null")
        blank_panel(graphics=True)


_T0 = time.time()
def _mark(what):
    """startup timing to stderr (-> /dev/shm/tr-home.err via the console launcher)"""
    try:
        sys.stderr.write("[home +%6.2fs] %s\n" % (time.time() - _T0, what)); sys.stderr.flush()
    except Exception:
        pass


def main():
    try:
        import pygame
    except ImportError:
        sys.exit(3)                      # launcher falls back to the TUI
    _mark("pygame imported")
    pygame.init()
    _mark("pygame.init done")
    try:
        pygame.mouse.set_visible(False)
    except Exception:
        pass

    _bg_cache = []          # scaled background, loaded from disk once

    def new_screen():
        scr = pygame.display.set_mode((W, H))
        if not _bg_cache:
            try:
                b = pygame.image.load(BG)
                b = pygame.transform.smoothscale(b, (W, H))
            except Exception:
                b = pygame.Surface((W, H)); b.fill((20, 8, 8))
            _bg_cache.append(b)
        try:
            bg = _bg_cache[0].convert()     # re-bind to the fresh display, cheap
        except Exception:
            bg = _bg_cache[0]
        return scr, bg

    screen, bg = new_screen()
    _mark("display up (modeset) + background loaded")
    threading.Thread(target=status_loop, daemon=True).start()
    ACC = theme_color()
    ACC_HI = lighten(ACC)
    icons = load_icons(pygame, 26)
    _mark("icons tinted")
    big = pygame.font.Font(None, 26)
    small = pygame.font.Font(None, 15)
    tiny = pygame.font.Font(None, 14)

    n = len(APPS)
    per_page = ROWS * COLS
    pages = (n + per_page - 1) // per_page
    tile = 38
    gapx = 10
    total_w = COLS * tile + (COLS - 1) * gapx
    x0 = (W - total_w) // 2
    row_h = tile + 15                       # tile + label
    grid_h = ROWS * row_h
    y0 = TOP + max(0, (H - 8 - TOP - grid_h) // 2)
    sel = 0
    note = ""                               # one-line toast (placeholders)
    clock = pygame.time.Clock()

    def page_of(i):
        return i // per_page

    def cell(i):
        k = i % per_page
        c = k // ROWS                       # column-major within the page
        r = k % ROWS
        x = x0 + c * (tile + gapx)
        y = y0 + r * row_h
        return pygame.Rect(x, y, tile, tile)

    def draw():
        screen.blit(bg, (0, 0))
        pg = page_of(sel)
        for i in range(pg * per_page, min(n, (pg + 1) * per_page)):
            label, glyph, kind, key = APPS[i]
            r = cell(i)
            on = (i == sel)
            pygame.draw.rect(screen, PANEL, r, border_radius=7)
            pygame.draw.rect(screen, ACC_HI if on else RING,
                             r, width=2 if on else 1, border_radius=7)
            ic = icons.get(glyph)
            if ic:
                im = ic[1] if on else ic[0]
                screen.blit(im, im.get_rect(center=r.center))
            else:
                g = big.render(GLYPH.get(glyph, "?"), True, ACC_HI if on else ACC)
                screen.blit(g, g.get_rect(center=(r.centerx, r.centery - 1)))
            lab = small.render(label, True, WHITE if on else DIM)
            screen.blit(lab, lab.get_rect(center=(r.centerx, r.bottom + 7)))
        # page dots (bottom centre) + page-edge arrows
        if pages > 1:
            cx = W // 2 - (pages - 1) * 5
            for p in range(pages):
                pygame.draw.circle(screen, ACC_HI if p == pg else RING,
                                   (cx + p * 10, H - 5), 2 if p == pg else 1)
            if pg > 0:
                a = tiny.render("<", True, DIM); screen.blit(a, (4, H // 2 + 8))
            if pg < pages - 1:
                a = tiny.render(">", True, DIM); screen.blit(a, (W - 9, H // 2 + 8))
        if note:
            t = tiny.render(note, True, ACC_HI)
            screen.blit(t, t.get_rect(center=(W // 2, H - 14)))
        if os.path.exists(HDMI_FLAG):
            # HDMI desktop is up: the keyboard belongs to the big screen
            pygame.draw.rect(screen, (0, 0, 0), (0, H - 26, W, 26))
            pygame.draw.rect(screen, ACC_HI, (0, H - 26, W, 26), width=1)
            t = small.render("HDMI MODE - desktop on the big screen", True, WHITE)
            screen.blit(t, t.get_rect(center=(W // 2, H - 17)))
            t = tiny.render("unplug HDMI to use the panel again", True, DIM)
            screen.blit(t, t.get_rect(center=(W // 2, H - 6)))
        draw_status(pygame, screen, tiny, W, ACC_HI)
        pygame.display.flip()

    def term_view(title, argv):
        """Run a text command in a PTY and render it over the wallpaper, in-process
        (no second pygame start -> no cold-start lag). Returns when the child exits."""
        import pty, select as _sel, struct, termios, errno, signal
        try:
            import pyte
        except Exception:
            pyte = None
        tfont = pygame.font.SysFont("dejavusansmono", 11)
        cw = tfont.size("M")[0] or 6
        chh = tfont.get_linesize()
        TB = 15
        cols = max(20, W // cw); rows_ = max(6, (H - TB) // chh)
        shade = pygame.Surface((W, H)); shade.fill((0, 0, 0)); shade.set_alpha(165)
        tt = pygame.font.SysFont("dejavusansmono", 9)
        if pyte:
            vt = pyte.Screen(cols, rows_); st = pyte.ByteStream(vt)
        else:
            vt = None; st = None; logbuf = []
        pid, fd = pty.fork()
        if pid == 0:
            os.environ["TERM"] = "linux"; os.environ["COLUMNS"] = str(cols); os.environ["LINES"] = str(rows_)
            try: os.execvp(argv[0], argv)
            except Exception: os.write(2, b"cannot run\n"); os._exit(127)
        try: fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows_, cols, W, H))
        except Exception: pass
        def send(b):
            try: os.write(fd, b)
            except OSError: pass
        KM = {pygame.K_RETURN: b"\r", pygame.K_KP_ENTER: b"\r", pygame.K_BACKSPACE: b"\x7f",
              pygame.K_TAB: b"\t", pygame.K_UP: b"\x1b[A", pygame.K_DOWN: b"\x1b[B",
              pygame.K_RIGHT: b"\x1b[C", pygame.K_LEFT: b"\x1b[D"}
        tsurf = tt.render(title[:40], True, ACC_HI)
        clock2 = pygame.time.Clock(); alive = True; partial = b""
        while alive:
            for e in pygame.event.get():
                if e.type == pygame.QUIT: alive = False
                elif e.type == pygame.KEYDOWN:
                    mods = pygame.key.get_mods()
                    if (mods & pygame.KMOD_CTRL) and e.key == pygame.K_c: send(b"\x03")
                    elif e.key == pygame.K_ESCAPE or e.key == pygame.K_BACKQUOTE: send(b"`")
                    elif e.key in KM: send(KM[e.key])
                    elif e.unicode and 32 <= ord(e.unicode[0]) < 127: send(e.unicode.encode())
            try:
                r, _, _ = _sel.select([fd], [], [], 0)
                if r:
                    data = os.read(fd, 4096)
                    if not data: alive = False
                    elif pyte: st.feed(data)
                    else:
                        partial += data
                        while b"\n" in partial:
                            ln, partial = partial.split(b"\n", 1)
                            logbuf.append(ln.decode("utf-8", "replace").replace("\r", ""))
            except OSError as ex:
                if ex.errno == errno.EIO: alive = False
            try:
                wp, _ = os.waitpid(pid, os.WNOHANG)
                if wp == pid: alive = False
            except ChildProcessError: alive = False
            screen.blit(bg, (0, 0)); screen.blit(shade, (0, 0))
            pygame.draw.rect(screen, (0, 0, 0), (0, 0, W, TB))
            pygame.draw.line(screen, ACC, (0, TB - 1), (W, TB - 1), 1)
            screen.blit(tsurf, (4, 2))
            hint = tt.render("Esc back", True, (120, 125, 120)); screen.blit(hint, hint.get_rect(topright=(W - 3, 2)))
            y = TB
            if pyte:
                for li in range(rows_):
                    buf = vt.buffer[li]; rx = 0; rtxt = ""; rrev = False; rsx = 0
                    def fl(sx, txt, rev):
                        if not txt: return
                        if rev:
                            pygame.draw.rect(screen, ACC, (sx * cw, y, len(txt) * cw, chh))
                            screen.blit(tfont.render(txt, True, (10, 10, 10)), (sx * cw, y))
                        else:
                            screen.blit(tfont.render(txt, True, (220, 225, 220)), (sx * cw, y))
                    for cx in range(cols):
                        cell = buf[cx]; rev = bool(getattr(cell, "reverse", False)); c = cell.data or " "
                        if rev != rrev: fl(rsx, rtxt, rrev); rtxt = c; rrev = rev; rsx = cx
                        else: rtxt += c
                    fl(rsx, rtxt, rrev); y += chh
            else:
                for line in logbuf[-rows_:]:
                    screen.blit(tfont.render(line[:cols], True, (220, 225, 220)), (0, y)); y += chh
            pygame.display.flip(); clock2.tick(30)
        try: os.kill(pid, signal.SIGTERM); os.waitpid(pid, 0)
        except Exception: pass

    def folder(i):
        label, glyph, kind, section = APPS[i]
        return open_section(label, glyph, kind, section)

    def open_section(label, glyph, kind, section):
        """Panel-drawn folder for a TUI section, a HUB (sub-folders), or GAMES."""
        nonlocal screen, bg, note
        games = None
        hub = HUBS.get(section)
        if hub is not None:
            items = [d for d, _ in hub]
        elif kind == "games":
            games = games_list()
            items = [("%s" % g[1]) + ("" if g[2] else "   (not installed)") for g in games]
            if not items:
                note = "Games: launcher missing - run the games installer"
                return screen, bg
        else:
            items = folder_items(section)
        if not items:
            note = label.title() + ": no tools found"
            return screen, bg
        fsel, top = 0, 0
        ROWH = 16
        HEAD_Y = TOP + 8                        # header row sits under the title art
        LIST_Y = TOP + 19
        VIS = (H - LIST_Y - 6) // ROWH          # visible rows
        ic = icons.get(glyph)
        head = pygame.font.Font(None, 22)
        item_f = pygame.font.Font(None, 17)
        item_b = pygame.font.SysFont("dejavusans", 14, bold=True)
        CARD_X, CARD_W = 6, W - 12

        def fdraw():
            nonlocal top
            screen.blit(bg, (0, 0))
            # translucent card over the art: rat stays visible, text stays readable
            panel = pygame.Surface((W, H - TOP), pygame.SRCALPHA)
            panel.fill((0, 0, 0, 96))
            pygame.draw.rect(panel, (10, 12, 14, 150),
                             (CARD_X, 11, CARD_W, H - TOP - 15), border_radius=7)
            screen.blit(panel, (0, TOP))
            # header: icon + folder name + accent underline + position
            hx = 14
            if ic:
                im = pygame.transform.smoothscale(ic[1], (16, 16))
                screen.blit(im, im.get_rect(midleft=(hx, HEAD_Y)))
                hx += 22
            t = head.render(label.title(), True, WHITE)
            screen.blit(t, t.get_rect(midleft=(hx, HEAD_Y)))
            cnt = tiny.render("%d/%d" % (fsel + 1, len(items)), True, ACC_HI)
            screen.blit(cnt, cnt.get_rect(midright=(W - 14, HEAD_Y)))
            pygame.draw.line(screen, ACC, (14, HEAD_Y + 9), (W - 14, HEAD_Y + 9), 1)
            if fsel < top:
                top = fsel
            elif fsel >= top + VIS:
                top = fsel - VIS + 1
            y = LIST_Y
            for j in range(top, min(len(items), top + VIS)):
                on = (j == fsel)
                r = pygame.Rect(CARD_X + 4, y, CARD_W - 8, ROWH - 1)
                if on:
                    sel = pygame.Surface((r.w, r.h), pygame.SRCALPHA)
                    sel.fill(ACC + (70,))
                    screen.blit(sel, (r.x, r.y))
                    pygame.draw.rect(screen, ACC_HI, r, width=1, border_radius=4)
                    pygame.draw.rect(screen, ACC_HI, pygame.Rect(r.x, y + 2, 3, ROWH - 5))
                    screen.blit(tiny.render(">", True, ACC_HI), (r.x + 7, r.centery - 5))
                    t = item_b.render(items[j], True, WHITE)
                else:
                    t = item_f.render(items[j], True, DIM)
                    pygame.draw.line(screen, (255, 255, 255, 20), (r.x + 6, y + ROWH - 1), (r.right - 6, y + ROWH - 1), 1)
                screen.blit(t, t.get_rect(midleft=(r.x + 16, r.centery)))
                y += ROWH
            if top > 0:
                a = tiny.render("^ more", True, ACC_HI); screen.blit(a, a.get_rect(midtop=(W // 2, LIST_Y - 3)))
            if top + VIS < len(items):
                a = tiny.render("v more", True, ACC_HI); screen.blit(a, a.get_rect(midbottom=(W // 2, H - 1)))
            draw_status(pygame, screen, tiny, W, ACC_HI)
            pygame.display.flip()

        fdraw()
        while True:
            for e in pygame.event.get():
                if e.type == pygame.QUIT:
                    return screen, bg
                if e.type != pygame.KEYDOWN:
                    continue
                k = e.key
                d = nav_key(pygame, e)
                if d == "down" or k == pygame.K_TAB:
                    fsel = (fsel + 1) % len(items); fdraw()
                elif d == "up":
                    fsel = (fsel - 1) % len(items); fdraw()
                elif d == "left" or is_back(pygame, e) or k in (pygame.K_BACKSPACE, pygame.K_q):
                    return screen, bg
                elif d == "right" or k in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
                    if hub is not None:
                        _, tgt = hub[fsel]
                        open_section(hub[fsel][0], glyph, "tui", tgt)
                        fdraw(); continue
                    if games is not None:
                        gkey, glabel, gready, gnote = games[fsel]
                        if not gready:
                            note = gnote[:60] if gnote else (glabel + ": not installed")
                            return screen, bg
                        run_game(gkey)
                        pygame.init()
                        screen, bg = new_screen()
                    elif items[fsel] in NATIVE_RUN:
                        NATIVE_RUN[items[fsel]]()
                    elif section in TERM_SECTIONS:
                        term_view(items[fsel], tui_cmd() + ["--item", section, items[fsel]])
                    else:
                        run_item(section, items[fsel])
                        pygame.init()
                        screen, bg = new_screen()
                    fdraw()
            clock.tick(30)

    def theme_screen():
        """Theme page: ALL / ICONS / WALLPAPER / SPLASH hue rows.
        F/X = row   Z/C = hue -/+ (10 deg)   Enter = apply   Backspace/q = back"""
        nonlocal screen, bg
        hues = read_theme_hues()
        rows = ["ALL", "ICONS", "WALLPAPER", "SPLASH"]
        keys = {"ICONS": "icons", "WALLPAPER": "bg", "SPLASH": "splash"}
        rsel = 0
        status = "Z/C color  F/X row  Enter apply  R reset"
        head = pygame.font.Font(None, 22)
        lab_f = pygame.font.Font(None, 17)
        BAR_X, BAR_W, BAR_H = 82, 150, 9
        # hue bar (rainbow) drawn once
        bar = pygame.Surface((BAR_W, BAR_H))
        for x in range(BAR_W):
            pygame.draw.line(bar, hue_rgb(x * 360 // BAR_W, 0.9, 0.9), (x, 0), (x, BAR_H))

        def all_hue():
            return hues["icons"]

        def tdraw():
            screen.blit(bg, (0, 0))
            shade = pygame.Surface((W, H - TOP), pygame.SRCALPHA)
            shade.fill((0, 0, 0, 140)); screen.blit(shade, (0, TOP))
            t = head.render("THEME", True, WHITE)
            screen.blit(t, t.get_rect(midleft=(12, TOP + 8)))
            st = tiny.render(status, True, DIM)
            screen.blit(st, st.get_rect(midright=(W - 10, TOP + 8)))
            y = TOP + 22
            for i, name in enumerate(rows):
                on = (i == rsel)
                h = all_hue() if name == "ALL" else hues[keys[name]]
                col = hue_rgb(h)
                r = pygame.Rect(8, y - 2, W - 16, 21)
                if on:
                    pygame.draw.rect(screen, PANEL, r, border_radius=4)
                    pygame.draw.rect(screen, lighten(col), r, width=1, border_radius=4)
                t = lab_f.render(name, True, WHITE if on else DIM)
                screen.blit(t, t.get_rect(midleft=(14, y + 9)))
                pygame.draw.rect(screen, (30, 30, 30), (BAR_X - 1, y + 3, BAR_W + 2, BAR_H + 2))
                screen.blit(bar, (BAR_X, y + 4))
                mx = BAR_X + int((h % 360) * BAR_W / 360)
                pygame.draw.polygon(screen, WHITE, [(mx, y + 2), (mx - 4, y - 3), (mx + 4, y - 3)])
                pygame.draw.polygon(screen, WHITE, [(mx, y + BAR_H + 6), (mx - 4, y + BAR_H + 11), (mx + 4, y + BAR_H + 11)])
                pygame.draw.rect(screen, col, (W - 76, y + 1, 13, 13), border_radius=3)
                nm = tiny.render(hue_name(h), True, WHITE if on else DIM)
                screen.blit(nm, nm.get_rect(midleft=(W - 59, y + 8)))
                y += 24
            pygame.display.flip()

        def bump(d):
            name = rows[rsel]
            if name == "ALL":
                v = (all_hue() + d) % 360
                for k in hues:
                    hues[k] = v
            else:
                hues[keys[name]] = (hues[keys[name]] + d) % 360

        def apply_theme():
            nonlocal status
            status = "applying ..."; tdraw()
            cmd = ["sudo", "-n", THEME_ENGINE, "apply",
                   "--icons", str(hues["icons"]), "--bg", str(hues["bg"]),
                   "--splash", str(hues["splash"])]
            try:
                out = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
                ok = (out.returncode == 0)
                status = "applied - splash on next boot" if ok else \
                         ("failed: " + (out.stderr or out.stdout).strip()[-60:])
            except Exception as e:
                ok = False
                status = "failed: %r" % (e,)
            if ok:
                # reload HOME so icons / wallpaper pick up the new colour
                pygame.quit()
                os.execv(sys.executable, [sys.executable] + sys.argv)
            tdraw()

        tdraw()
        while True:
            for e in pygame.event.get():
                if e.type == pygame.QUIT:
                    return
                if e.type != pygame.KEYDOWN:
                    continue
                k = e.key
                d = nav_key(pygame, e)
                if d == "down" or k == pygame.K_TAB:
                    rsel = (rsel + 1) % len(rows); tdraw()
                elif d == "up":
                    rsel = (rsel - 1) % len(rows); tdraw()
                elif d == "left":
                    bump(-10); tdraw()
                elif d == "right":
                    bump(+10); tdraw()
                elif is_back(pygame, e) or k in (pygame.K_BACKSPACE, pygame.K_q):
                    return
                elif k == pygame.K_r:
                    for kk in hues: hues[kk] = 0
                    tdraw()
                elif k in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
                    apply_theme()
            clock.tick(30)

    def text_entry(title, prompt, mask=True):
        """panel-drawn line input. Returns the string, or None on Esc/Backspace-on-empty."""
        buf = ""
        head = pygame.font.Font(None, 22)
        f = pygame.font.Font(None, 20)
        while True:
            screen.blit(bg, (0, 0))
            shade = pygame.Surface((W, H - TOP), pygame.SRCALPHA)
            shade.fill((0, 0, 0, 170)); screen.blit(shade, (0, TOP))
            t = head.render(title, True, ACC_HI); screen.blit(t, t.get_rect(midleft=(12, TOP + 8)))
            t = small.render(prompt, True, DIM); screen.blit(t, t.get_rect(midleft=(12, TOP + 30)))
            box = pygame.Rect(12, TOP + 42, W - 24, 24)
            pygame.draw.rect(screen, PANEL, box, border_radius=4)
            pygame.draw.rect(screen, ACC_HI, box, width=1, border_radius=4)
            shown = ("*" * len(buf)) if mask else buf
            t = f.render(shown + ("_" if int(time.time() * 2) % 2 else " "), True, WHITE)
            screen.blit(t, t.get_rect(midleft=(box.x + 8, box.centery)))
            t = tiny.render("Enter = ok    Esc / Backspace on empty = cancel", True, DIM)
            screen.blit(t, t.get_rect(midleft=(12, TOP + 78)))
            pygame.display.flip()
            for e in pygame.event.get():
                if e.type == pygame.QUIT:
                    return None
                if e.type != pygame.KEYDOWN:
                    continue
                if e.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                    return buf
                if is_back(pygame, e):
                    return None
                if e.key == pygame.K_BACKSPACE:
                    if not buf:
                        return None
                    buf = buf[:-1]
                elif e.unicode and 32 <= ord(e.unicode) < 127 and len(buf) < 64:
                    buf += e.unicode
            clock.tick(30)

    def burn_run(args, stdin_text=None, wait_msg=None):
        """run the burn script as root; returns (rc, output)"""
        try:
            out = subprocess.run(["sudo", "-n", BURN] + args, input=stdin_text,
                                 capture_output=True, text=True, timeout=120)
            return out.returncode, (out.stdout + out.stderr).strip()
        except Exception as e:
            return 1, repr(e)

    def burn_set_code():
        nonlocal note
        has = (subprocess.call(["sudo", "-n", BURN, "--has-code"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) == 0)
        lines = []
        if has:
            old = text_entry("DURESS CODE", "current code:")
            if old is None: return
            lines.append(old)
        n1 = text_entry("DURESS CODE", "new code (4+ chars):")
        if n1 is None: return
        n2 = text_entry("DURESS CODE", "repeat new code:")
        if n2 is None: return
        rc, out = burn_run(["--set-code"], "\n".join(lines + [n1, n2]) + "\n")
        note = "duress code set" if rc == 0 else ("failed: " + out[-50:])

    def burn_dry_run():
        nonlocal note, screen, bg
        pygame.display.quit(); pygame.quit()
        blank_panel(graphics=True)
        rc, out = burn_run(["--dry-run"])
        os.system("stty sane 2>/dev/null"); blank_panel(graphics=True)
        pygame.init(); screen, bg = new_screen()
        note = "dry run done - flames ok" if rc == 0 else ("dry run failed: " + out[-40:])

    def burn_house():
        """the real thing: code -> flames -> scorched earth. No undo."""
        nonlocal note, screen, bg
        has = (subprocess.call(["sudo", "-n", BURN, "--has-code"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) == 0)
        if not has:
            note = "set a duress code first"; return
        code = text_entry("BURN THE HOUSE DOWN", "duress code - THIS DESTROYS THE DEVICE:")
        if code is None:
            return
        pygame.display.quit(); pygame.quit()
        # hand the panel over; the script verifies the code and either refuses
        # (wrong code -> we come back) or never returns
        try:
            p = subprocess.run(["sudo", "-n", BURN, "--armed"], input=code + "\n",
                               capture_output=True, text=True)
            out = (p.stdout + p.stderr).strip()
        except Exception as e:
            out = repr(e)
        os.system("stty sane 2>/dev/null"); blank_panel(graphics=True)
        pygame.init(); screen, bg = new_screen()
        note = "wrong code" if "wrong code" in out else (out[-50:] or "aborted")

    def nmcli(*args, timeout=45):
        """nmcli as the user, falling back to sudo -n (sudoers rule from the installer)"""
        for pre in ([], ["sudo", "-n"]):
            try:
                out = subprocess.run(pre + ["nmcli"] + list(args), capture_output=True, text=True, timeout=timeout)
                if out.returncode == 0:
                    return True, out.stdout
                err = (out.stderr or out.stdout).strip()
                if "not authorized" not in err.lower() and "permission" not in err.lower() and pre:
                    return False, err
            except Exception as e:
                err = repr(e)
        return False, err

    def wifi_scan():
        ok, out = nmcli("-t", "-f", "ACTIVE,SIGNAL,SECURITY,SSID", "dev", "wifi", "list", "--rescan", "yes", timeout=40)
        nets, seen = [], set()
        if ok:
            for ln in out.splitlines():
                parts = ln.split(":", 3)
                if len(parts) < 4 or not parts[3]:
                    continue
                active, sig, sec, ssid = parts[0] == "yes", int(parts[1] or 0), parts[2], parts[3]
                if ssid in seen:
                    continue
                seen.add(ssid); nets.append({"ssid": ssid, "sig": sig, "sec": sec, "active": active})
        nets.sort(key=lambda n: (-int(n["active"]), -n["sig"]))
        ok2, saved = nmcli("-t", "-f", "NAME,TYPE", "con", "show")
        known = {ln.split(":")[0] for ln in saved.splitlines() if ln.endswith(":802-11-wireless")} if ok2 else set()
        for n in nets:
            n["saved"] = n["ssid"] in known
        return nets

    def wifi_screen():
        """Settings -> Wi-Fi: scan, pick, password, connect, forget."""
        nonlocal note
        nets = None; sel = 0; msg = "scanning ..."; top = 0
        ROWH, LIST_Y = 16, TOP + 20
        VIS = (H - LIST_Y - 14) // ROWH
        def refresh():
            nonlocal nets, msg, sel, top
            msg = "scanning ..."; wdraw(); nets = wifi_scan(); sel = min(sel, max(0, len(nets) - 1)); top = 0
            msg = "%d networks" % len(nets) if nets else "no networks found (R = rescan)"
        def wdraw():
            nonlocal top
            screen.blit(bg, (0, 0))
            shade = pygame.Surface((W, H - TOP), pygame.SRCALPHA); shade.fill((0, 0, 0, 150)); screen.blit(shade, (0, TOP))
            t = pygame.font.Font(None, 22).render("Wi-Fi", True, WHITE); screen.blit(t, t.get_rect(midleft=(12, TOP + 8)))
            cur = _STATUS["ssid"]
            t = tiny.render(("on %s  %s" % (cur, _STATUS["ip"])) if cur else "not connected", True, DIM)
            screen.blit(t, t.get_rect(midright=(W - 8, TOP + 8)))
            if nets:
                if sel < top: top = sel
                elif sel >= top + VIS: top = sel - VIS + 1
                y = LIST_Y
                for i in range(top, min(len(nets), top + VIS)):
                    n = nets[i]; on = (i == sel)
                    r = pygame.Rect(8, y - 1, W - 16, ROWH)
                    if on:
                        pygame.draw.rect(screen, PANEL, r, border_radius=4); pygame.draw.rect(screen, ACC_HI, r, width=1, border_radius=4)
                    for b in range(4):
                        h = 3 + b * 2; lit = n["sig"] > b * 25
                        pygame.draw.rect(screen, ACC_HI if lit else (60, 60, 60), (14 + b * 3, y + 11 - h, 2, h))
                    lab = n["ssid"][:22] + ("  *" if n["active"] else "") + ("  (saved)" if n["saved"] and not n["active"] else "")
                    t = small.render(lab, True, WHITE if on else DIM); screen.blit(t, (32, y + 1))
                    t = tiny.render("open" if not n["sec"] or n["sec"] == "--" else "lock", True, DIM if n["sec"] and n["sec"] != "--" else (90, 220, 110))
                    screen.blit(t, t.get_rect(midright=(W - 14, y + 7)))
                    y += ROWH
            t = tiny.render(msg + "   Enter connect  D forget  R rescan  Esc back", True, DIM)
            screen.blit(t, t.get_rect(midbottom=(W // 2, H - 1)))
            draw_status(pygame, screen, tiny, W, ACC_HI)
            pygame.display.flip()
        refresh(); wdraw()
        while True:
            for e in pygame.event.get():
                if e.type == pygame.QUIT:
                    return
                if e.type != pygame.KEYDOWN:
                    continue
                d = nav_key(pygame, e)
                if is_back(pygame, e) or d == "left" or e.key in (pygame.K_BACKSPACE, pygame.K_q):
                    return
                if not nets:
                    if e.key == pygame.K_r: refresh(); wdraw()
                    continue
                if d == "down" or e.key == pygame.K_TAB:
                    sel = (sel + 1) % len(nets); wdraw()
                elif d == "up":
                    sel = (sel - 1) % len(nets); wdraw()
                elif e.key == pygame.K_r:
                    refresh(); wdraw()
                elif e.key == pygame.K_d:
                    n = nets[sel]
                    if n["saved"]:
                        ok, out = nmcli("con", "delete", n["ssid"]); msg = ("forgot " + n["ssid"]) if ok else ("failed: " + out[-40:])
                        refresh()
                    else:
                        msg = "not a saved network"
                    wdraw()
                elif d == "right" or e.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
                    n = nets[sel]
                    if n["active"]:
                        msg = "already connected"; wdraw(); continue
                    secured = bool(n["sec"] and n["sec"] != "--")
                    if n["saved"]:
                        msg = "connecting to %s ..." % n["ssid"]; wdraw()
                        ok, out = nmcli("con", "up", n["ssid"], timeout=60)
                    else:
                        pw = text_entry("Wi-Fi: " + n["ssid"][:20], "password:" if secured else "open network - Enter to join:", mask=True) if secured else ""
                        if pw is None:
                            wdraw(); continue
                        msg = "connecting to %s ..." % n["ssid"]; wdraw()
                        args = ["dev", "wifi", "connect", n["ssid"]] + (["password", pw] if pw else [])
                        ok, out = nmcli(*args, timeout=60)
                    msg = ("connected to " + n["ssid"]) if ok else ("failed: " + out.strip().splitlines()[-1][-44:] if out.strip() else "failed")
                    time.sleep(1.0); refresh(); wdraw()
            clock.tick(30)

    def audio_sh(*args, timeout=40):
        """root audio helper (sudoers: tunnel-rat-audio) -> (ok, stdout)"""
        try:
            out = subprocess.run(["sudo", "-n", AUDIO_SH] + list(args), capture_output=True, text=True, timeout=timeout)
            return out.returncode == 0, (out.stdout or out.stderr).strip()
        except Exception as e:
            return False, repr(e)

    def volume_screen():
        """Settings -> Volume: one bar, Z/C -5/+5, F/X -1/+1, Enter = test beep. Saved for boot."""
        ok, v = audio_sh("volume")
        vol = int(v) if ok and v.isdigit() else 78
        head = pygame.font.Font(None, 22)
        msg = "Z/C -/+5   F/X -/+1   Enter test   Esc back"
        BAR_X, BAR_W, BAR_H = 30, W - 60, 12
        def vdraw():
            screen.blit(bg, (0, 0))
            shade = pygame.Surface((W, H - TOP), pygame.SRCALPHA); shade.fill((0, 0, 0, 150)); screen.blit(shade, (0, TOP))
            t = head.render("VOLUME", True, WHITE); screen.blit(t, t.get_rect(midleft=(12, TOP + 8)))
            ok2, dev = audio_sh("dev", timeout=10)
            t = tiny.render(("headphones" if "bluealsa" in dev else "speaker") + " - saved for boot too", True, DIM)
            screen.blit(t, t.get_rect(midright=(W - 8, TOP + 8)))
            y = TOP + 44
            pygame.draw.rect(screen, (30, 30, 30), (BAR_X - 1, y - 1, BAR_W + 2, BAR_H + 2), border_radius=3)
            pygame.draw.rect(screen, ACC_HI, (BAR_X, y, int(BAR_W * vol / 100), BAR_H), border_radius=3)
            big = pygame.font.Font(None, 34).render("%d%%" % vol, True, WHITE)
            screen.blit(big, big.get_rect(center=(W // 2, y + 36)))
            t = tiny.render(msg, True, DIM); screen.blit(t, t.get_rect(midbottom=(W // 2, H - 1)))
            draw_status(pygame, screen, tiny, W, ACC_HI); pygame.display.flip()
        vdraw()
        while True:
            for e in pygame.event.get():
                if e.type == pygame.QUIT:
                    return
                if e.type != pygame.KEYDOWN:
                    continue
                d = nav_key(pygame, e)
                if is_back(pygame, e) or e.key in (pygame.K_BACKSPACE, pygame.K_q):
                    return
                step = {"left": -5, "right": 5, "down": -1, "up": 1}.get(d)
                if step:
                    vol = max(0, min(100, vol + step)); audio_sh("volume", str(vol), timeout=10); vdraw()
                elif e.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
                    msg = "testing ..."; vdraw(); ok2, out = audio_sh("test", timeout=15)
                    msg = out[-40:] if out else "tested"; vdraw()
            clock.tick(30)

    def bt_screen():
        """Settings -> Bluetooth headphones: scan, pick, connect (pairs), S = back to speaker, D = forget."""
        devs = None; sel = 0; top = 0; msg = "scanning (8 s) ..."
        ROWH, LIST_Y = 16, TOP + 20
        VIS = (H - LIST_Y - 14) // ROWH
        head = pygame.font.Font(None, 22)
        def status_line():
            ok, st = audio_sh("bt", "status", timeout=10)
            return st if ok else "bluetooth helper missing (rerun installer)"
        def refresh():
            nonlocal devs, msg, sel, top
            msg = "scanning (8 s) ..."; bdraw()
            ok, out = audio_sh("bt", "scan", timeout=30)
            devs = []
            for ln in out.splitlines():
                if "\t" in ln:
                    mac, name = ln.split("\t", 1); devs.append((mac, name))
            sel = min(sel, max(0, len(devs) - 1)); top = 0
            msg = "%d devices   Enter connect  D forget  S speaker  R rescan" % len(devs) if devs else "nothing found - put headphones in pairing mode, R rescan"
        def bdraw():
            nonlocal top
            screen.blit(bg, (0, 0))
            shade = pygame.Surface((W, H - TOP), pygame.SRCALPHA); shade.fill((0, 0, 0, 150)); screen.blit(shade, (0, TOP))
            t = head.render("BLUETOOTH", True, WHITE); screen.blit(t, t.get_rect(midleft=(12, TOP + 8)))
            st = status_line()
            t = tiny.render(st[:46], True, (90, 220, 110) if st.startswith("connected") else DIM)
            screen.blit(t, t.get_rect(midright=(W - 8, TOP + 8)))
            cur = st.split()[1] if st.startswith(("connected", "saved")) and len(st.split()) > 1 else ""
            if devs:
                if sel < top: top = sel
                elif sel >= top + VIS: top = sel - VIS + 1
                y = LIST_Y
                for i in range(top, min(len(devs), top + VIS)):
                    mac, name = devs[i]; on = (i == sel)
                    r = pygame.Rect(8, y - 1, W - 16, ROWH)
                    if on:
                        pygame.draw.rect(screen, PANEL, r, border_radius=4); pygame.draw.rect(screen, ACC_HI, r, width=1, border_radius=4)
                    t = small.render(name[:24] + ("  *" if mac == cur else ""), True, WHITE if on else DIM); screen.blit(t, (14, y + 1))
                    t = tiny.render(mac, True, DIM); screen.blit(t, t.get_rect(midright=(W - 14, y + 7)))
                    y += ROWH
            t = tiny.render(msg, True, DIM); screen.blit(t, t.get_rect(midbottom=(W // 2, H - 1)))
            draw_status(pygame, screen, tiny, W, ACC_HI); pygame.display.flip()
        refresh(); bdraw()
        while True:
            for e in pygame.event.get():
                if e.type == pygame.QUIT:
                    return
                if e.type != pygame.KEYDOWN:
                    continue
                d = nav_key(pygame, e)
                if is_back(pygame, e) or d == "left" or e.key in (pygame.K_BACKSPACE, pygame.K_q):
                    return
                if e.key == pygame.K_r:
                    refresh(); bdraw(); continue
                if e.key == pygame.K_s:
                    msg = "back to speaker"; audio_sh("bt", "disconnect", timeout=15); bdraw(); continue
                if not devs:
                    continue
                if d == "down" or e.key == pygame.K_TAB:
                    sel = (sel + 1) % len(devs); bdraw()
                elif d == "up":
                    sel = (sel - 1) % len(devs); bdraw()
                elif e.key == pygame.K_d:
                    mac, name = devs[sel]; audio_sh("bt", "forget", mac, timeout=20); msg = "forgot " + name[:20]; refresh(); bdraw()
                elif d == "right" or e.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
                    mac, name = devs[sel]
                    msg = "pairing + connecting %s ..." % name[:18]; bdraw()
                    ok, out = audio_sh("bt", "connect", mac, timeout=70)
                    msg = ("connected - %s" % name[:20]) if ok else ("failed: " + out[-40:])
                    bdraw()
            clock.tick(30)

    NATIVE_RUN = {"Wi-Fi network": wifi_screen,
                  "Bluetooth headphones": bt_screen,
                  "Volume": volume_screen,
                  "Theme / colors": theme_screen,
                  "Burn the house down": burn_house,
                  "Burn: set duress code": burn_set_code,
                  "Burn: dry run (flames test)": burn_dry_run}

    def launch(i):
        nonlocal note
        label, glyph, kind, key = APPS[i]
        if kind == "soon":
            note = label.title() + ": coming soon"
            draw()
            return screen, bg
        if kind in ("tui", "games"):
            return folder(i)
        if kind == "mailapp" and term_available():
            term_view("RAT MAIL", ["/usr/bin/python3", RATMAIL]); return screen, bg
        run_app(kind, key)
        pygame.init()
        s, b = new_screen()
        return s, b

    def move(d):
        """right/left step one column = ROWS indices (column-major order);
        wrapping off the last tile goes back to the first (and turns pages)."""
        nonlocal sel
        sel = (sel + d) % n

    draw()
    _mark("first frame on the panel")
    try:
        os.makedirs(os.path.dirname(UP_FLAG), exist_ok=True)
        open(UP_FLAG, "w").close()
    except Exception:
        pass
    # and make sure no boot hiss outlives us (sudoers lets pi run pkill on it)
    subprocess.Popen(["sudo", "-n", "pkill", "-f", "tr-static-cardputerzero.wav"],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    running = True
    hdmi_was = False
    while running:
        hdmi_now = os.path.exists(HDMI_FLAG)
        if hdmi_now != hdmi_was:
            hdmi_was = hdmi_now; draw()
        for e in pygame.event.get():
            if e.type == pygame.QUIT:
                running = False
            elif e.type == pygame.KEYDOWN and hdmi_now:
                continue                 # keys go to the HDMI desktop while it's up
            elif e.type == pygame.KEYDOWN:
                k = e.key
                note = ""
                d = nav_key(pygame, e)
                if d == "right":
                    move(+ROWS); draw()
                elif d == "left":
                    move(-ROWS); draw()
                elif d == "down":
                    if sel % ROWS < ROWS - 1 and sel + 1 < n:
                        sel += 1
                    draw()
                elif d == "up":
                    if sel % ROWS > 0:
                        sel -= 1
                    draw()
                elif k == pygame.K_TAB:
                    sel = ((page_of(sel) + 1) % pages) * per_page; draw()
                elif pygame.K_1 <= k <= pygame.K_9 or k == pygame.K_0:
                    idx = 9 if k == pygame.K_0 else k - pygame.K_1
                    i = page_of(sel) * per_page + idx
                    if i < n:
                        sel = i
                        screen, bg = launch(sel); draw()
                elif k in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
                    screen, bg = launch(sel); draw()
                elif k == pygame.K_q and (e.mod & pygame.KMOD_SHIFT):
                    running = False
        clock.tick(30)
    pygame.quit()


if __name__ == "__main__":
    try:
        main()
    except Exception as ex:
        # never leave the panel dead: fall back to the TUI
        sys.stderr.write("tr-home error: %r\n" % (ex,))
        os.system("stty sane 2>/dev/null; clear")
        if os.access(TUI_FALLBACK, os.X_OK):
            os.execv("/bin/sh", ["/bin/sh", TUI_FALLBACK])
        else:
            os.execv(TUI[0], TUI)
