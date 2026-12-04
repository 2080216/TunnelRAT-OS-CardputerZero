#!/usr/bin/env python3
"""
Tunnel R.A.T. OS - CardputerZero boot status screen.

This is what the device shows the moment it finishes booting: the rat badge,
hostname, every interface's IP (Ethernet / WiFi / tunnel-rat AP), the
dashboard URL, GPS fix/sats/coords, battery and CPU temp. It redraws every
2 s and waits for a key:

    Enter / m     -> Tunnel R.A.T. menu (TUI)        [exit code 10]
    r             -> Radar                           [exit code 11]
    d             -> start the dashboard if stopped  (stays here)
    q             -> shell                           [exit code 12]
    Ctrl-C / x    -> stay on the status screen until the session restarts it

Draws straight to the LCD framebuffer (/dev/fb_lcd, falls back to /dev/fb0)
using the same ioctl-detected packing as tr-radar / tr-splash.  Needs pillow
+ numpy from the Tunnel R.A.T. venv.

    --png FILE    render one frame to a PNG instead of the LCD (for testing)
    --once        draw a single frame and exit
"""
import os, sys, time, struct, fcntl, mmap, json, socket, subprocess, select, termios, tty

INSTALL_DIR = os.environ.get("TR_INSTALL_DIR", "/opt/tunnel-rat")
DEVICE      = os.environ.get("TR_DEVICE", "cardputerzero")
DASH_PORT   = os.environ.get("TR_PORT", "8080")
AP_ADDR     = os.environ.get("TR_AP_ADDR", "192.168.50.1")
THEME_FILE  = os.path.join(INSTALL_DIR, "config", "theme")
EMBLEM      = os.path.join(INSTALL_DIR, "web", "themes", "tr-icon-rat.png")

FBIOGET_VSCREENINFO = 0x4600
FBIOGET_FSCREENINFO = 0x4602

PALETTE = {
    "red":   dict(fg=(255, 42, 42),  dim=(140, 30, 30),  bg=(10, 5, 6),    acc=(255, 120, 120)),
    "green": dict(fg=(55, 226, 122), dim=(31, 122, 70),  bg=(8, 13, 11),   acc=(170, 255, 200)),
}


# ---------------------------------------------------------------- framebuffer
class FB:
    def __init__(self):
        dev = "/dev/fb_lcd" if os.path.exists("/dev/fb_lcd") else "/dev/fb0"
        self.fd = os.open(dev, os.O_RDWR)
        v = fcntl.ioctl(self.fd, FBIOGET_VSCREENINFO, bytes(160))
        self.w, self.h = struct.unpack_from("II", v, 0)
        self.bpp = struct.unpack_from("I", v, 24)[0]
        self.r_off, self.r_len = struct.unpack_from("II", v, 32)
        self.g_off, self.g_len = struct.unpack_from("II", v, 44)
        self.b_off, self.b_len = struct.unpack_from("II", v, 56)
        f = fcntl.ioctl(self.fd, FBIOGET_FSCREENINFO, bytes(80))
        self.stride = struct.unpack_from("I", f, 48)[0] or self.w * (self.bpp // 8)
        self.mm = mmap.mmap(self.fd, self.stride * self.h, mmap.MAP_SHARED,
                            mmap.PROT_READ | mmap.PROT_WRITE)

    def blit(self, img):
        import numpy as np
        a = np.asarray(img, dtype=np.uint32)
        r, g, b = a[:, :, 0], a[:, :, 1], a[:, :, 2]
        val = (((r >> (8 - self.r_len)) << self.r_off) |
               ((g >> (8 - self.g_len)) << self.g_off) |
               ((b >> (8 - self.b_len)) << self.b_off))
        if self.bpp == 16:
            row = val.astype('<u2').tobytes(); bpr = self.w * 2
        else:
            row = val.astype('<u4').tobytes(); bpr = self.w * 4
        if self.stride == bpr:
            self.mm.seek(0); self.mm.write(row)
        else:
            mv = memoryview(row)
            for y in range(self.h):
                self.mm.seek(y * self.stride)
                self.mm.write(mv[y * bpr:(y + 1) * bpr])

    def close(self):
        try: self.mm.close()
        except Exception: pass
        try: os.close(self.fd)
        except Exception: pass


# ---------------------------------------------------------------- probes
def sh(cmd, timeout=3):
    try:
        return subprocess.run(cmd, shell=True, capture_output=True, text=True,
                              timeout=timeout).stdout
    except Exception:
        return ""


def theme():
    try:
        t = open(THEME_FILE).read().strip()
        return t if t in PALETTE else "red"
    except Exception:
        return "red"


def ifaces():
    """[(name, ip, extra)] for every non-loopback interface that is up."""
    out = []
    for line in sh("ip -o -4 addr show").splitlines():
        p = line.split()
        if len(p) < 4 or p[1] == "lo":
            continue
        name, ip = p[1], p[3].split("/")[0]
        extra = ""
        if name.startswith("wlan"):
            ssid = sh(f"iw dev {name} info 2>/dev/null | awk '/ssid/{{print $2}}'").strip()
            if ip == AP_ADDR:
                extra = "AP"
            elif ssid:
                extra = ssid[:14]
        elif name.startswith(("eth", "en")):
            extra = "ETH"
        elif name.startswith("usb"):
            extra = "USB"
        out.append((name, ip, extra))
    return out


def carrier(name):
    try:
        return open(f"/sys/class/net/{name}/carrier").read().strip() == "1"
    except Exception:
        return False


def battery():
    """(percent, status) from the first power_supply that reports capacity."""
    base = "/sys/class/power_supply"
    try:
        for ps in sorted(os.listdir(base)):
            cap = os.path.join(base, ps, "capacity")
            if os.path.exists(cap):
                pct = int(open(cap).read().strip() or 0)
                st = ""
                try: st = open(os.path.join(base, ps, "status")).read().strip()
                except Exception: pass
                return pct, st
    except Exception:
        pass
    return None, ""


def gps():
    """Quick gpsd sample: returns dict(fix, sats, lat, lon) or None."""
    try:
        s = socket.create_connection(("127.0.0.1", 2947), timeout=1.0)
        s.settimeout(2.0)
        s.sendall(b'?WATCH={"enable":true,"json":true}\n')
        buf = b""; fix = 0; sats = 0; lat = lon = None; t0 = time.time()
        while time.time() - t0 < 2.0:
            try: chunk = s.recv(4096)
            except Exception: break
            if not chunk: break
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                try: j = json.loads(line)
                except Exception: continue
                if j.get("class") == "TPV":
                    fix = j.get("mode", 0); lat = j.get("lat"); lon = j.get("lon")
                elif j.get("class") == "SKY":
                    sats = sum(1 for x in j.get("satellites", []) if x.get("used"))
        s.close()
        return dict(fix=fix, sats=sats, lat=lat, lon=lon)
    except Exception:
        return None


def temp():
    try:
        return int(open("/sys/class/thermal/thermal_zone0/temp").read()) / 1000
    except Exception:
        return None


def svc_active(name):
    return sh(f"systemctl is-active {name}").strip() == "active"


def hostname():
    try: return socket.gethostname()
    except Exception: return "tunnel-rat"


# ---------------------------------------------------------------- draw
def render(w, h):
    from PIL import Image, ImageDraw, ImageFont
    pal = PALETTE[theme()]
    img = Image.new("RGB", (w, h), pal["bg"])
    d = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf", 11)
        small = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", 10)
        big = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf", 13)
    except Exception:
        font = small = big = ImageFont.load_default()

    # emblem (left column)
    x0 = 4
    try:
        em = Image.open(EMBLEM).convert("RGBA")
        em.thumbnail((56, 56))
        img.paste(em, (x0, 4), em)
        x0 = 64
    except Exception:
        x0 = 6

    # title + hostname
    d.text((x0, 3), "TUNNEL R.A.T.", font=big, fill=pal["fg"])
    d.text((x0, 18), f"{hostname()}.local", font=small, fill=pal["dim"])

    # interfaces
    y = 34
    ifs = ifaces()
    if not ifs:
        d.text((x0, y), "no network yet…", font=font, fill=pal["dim"]); y += 13
    for name, ip, extra in ifs[:4]:
        tag = f"{name:<5}"
        d.text((x0, y), tag, font=font, fill=pal["dim"])
        d.text((x0 + 40, y), ip, font=font, fill=pal["fg"])
        if extra:
            d.text((x0 + 150, y), extra, font=small, fill=pal["acc"])
        y += 13
    if not any(n.startswith(("eth", "en")) for n, _, _ in ifs):
        eth_up = carrier("eth0")
        d.text((x0, y), "eth0 ", font=font, fill=pal["dim"])
        d.text((x0 + 40, y), "link, no IP yet" if eth_up else "no cable", font=small, fill=pal["dim"])
        y += 13

    # dashboard line
    dash = svc_active("tunnel-rat-dashboard")
    url_ip = next((ip for n, ip, _ in ifs if not n.startswith("wlan") or ip != AP_ADDR), None) \
             or next((ip for _, ip, _ in ifs), AP_ADDR)
    d.text((6, 66), "dashboard", font=small, fill=pal["dim"])
    d.text((66, 66), f"http://{url_ip}:{DASH_PORT}" if dash else "stopped  (d = start)",
           font=font, fill=pal["fg"] if dash else pal["dim"])

    # gps
    g = gps()
    d.text((6, 80), "gps", font=small, fill=pal["dim"])
    if g is None:
        d.text((66, 80), "gpsd off / no GPS", font=small, fill=pal["dim"])
    elif g["fix"] >= 2 and g["lat"] is not None:
        d.text((66, 80), f"{g['fix']}D fix  {g['sats']} sats", font=font, fill=pal["fg"])
        d.text((66, 93), f"{g['lat']:.5f}, {g['lon']:.5f}", font=small, fill=pal["acc"])
    else:
        d.text((66, 80), f"searching  {g['sats']} sats", font=small, fill=pal["dim"])

    # battery / temp / ap / services (bottom strip)
    pct, st = battery()
    t = temp()
    parts = []
    if pct is not None:
        sym = "+" if "harg" in st else ""
        parts.append(f"bat {pct}%{sym}")
    if t is not None:
        parts.append(f"{t:.0f}°C")
    parts.append("AP on" if svc_active("hostapd") else "AP off")
    if svc_active("kismet"): parts.append("kismet")
    if svc_active("suricata"): parts.append("suricata")
    d.text((6, 110), "  ·  ".join(parts), font=small, fill=pal["acc"])

    # battery bar
    if pct is not None:
        bx, by, bw, bh = w - 58, 6, 44, 14
        d.rectangle([bx, by, bx + bw, by + bh], outline=pal["dim"])
        d.rectangle([bx + bw + 1, by + 4, bx + bw + 4, by + bh - 4], fill=pal["dim"])
        fill_w = max(1, int((bw - 4) * pct / 100))
        col = pal["fg"] if pct > 20 else (255, 160, 0)
        d.rectangle([bx + 2, by + 2, bx + 2 + fill_w, by + bh - 2], fill=col)

    # key hints
    d.line([(0, h - 16), (w, h - 16)], fill=pal["dim"])
    d.text((4, h - 14), "Enter menu   r radar   q shell", font=small, fill=pal["dim"])
    d.text((w - 70, h - 14), time.strftime("%H:%M"), font=small, fill=pal["dim"])
    return img


# ---------------------------------------------------------------- input
class RawKeys:
    """Non-blocking single-key reader on the controlling tty (no echo)."""
    def __init__(self):
        self.fd = sys.stdin.fileno() if sys.stdin.isatty() else None
        self.old = None
        if self.fd is not None:
            try:
                self.old = termios.tcgetattr(self.fd); tty.setcbreak(self.fd)
            except Exception:
                self.fd = None

    def get(self, timeout):
        if self.fd is None:
            time.sleep(timeout); return None
        r, _, _ = select.select([self.fd], [], [], timeout)
        if r:
            try: return os.read(self.fd, 1).decode("utf-8", "replace")
            except Exception: return None
        return None

    def close(self):
        if self.fd is not None and self.old is not None:
            try: termios.tcsetattr(self.fd, termios.TCSADRAIN, self.old)
            except Exception: pass


def main():
    args = sys.argv[1:]
    if "--png" in args:
        out = args[args.index("--png") + 1]
        render(320, 170).save(out)
        print("wrote", out); return 0
    fb = FB()
    keys = RawKeys()
    try:
        last = 0
        while True:
            if time.time() - last >= 2.0:
                try: fb.blit(render(fb.w, fb.h))
                except Exception as e: sys.stderr.write(f"status draw: {e}\n")
                last = time.time()
                if "--once" in args: return 0
            k = keys.get(0.25)
            if k is None: continue
            if k in ("\r", "\n", "m", "M"): return 10
            if k in ("r", "R"): return 11
            if k in ("q", "Q"): return 12
            if k in ("d", "D"):
                subprocess.run(["sudo", "-n", "systemctl", "start", "tunnel-rat-dashboard"],
                               capture_output=True); last = 0
    except KeyboardInterrupt:
        return 0
    finally:
        keys.close(); fb.close()


if __name__ == "__main__":
    sys.exit(main())
