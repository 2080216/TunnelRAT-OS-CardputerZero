#!/usr/bin/env python3
"""
Tunnel R.A.T. - CardputerZero full-color LCD radar.

Draws straight to the framebuffer. Beacons from four scanners, refreshed on a
3-second cadence, every one NAMED on the scope:

  1 WiFi      green    nmcli scan (SSID)
  2 Bluetooth blue     BLE scan (name/addr; AirTag/Tile/SmartTag flip RED)
  3 Sub-GHz   amber    rtl_433 on an RTL dongle today; the CC1101 cap feeds the
                       same layer once its Linux driver exists. TPMS = diamonds.
  4 ADS-B     cyan     dump1090 aircraft (callsign), real bearing/distance with a
                       GPS fix or config/home_latlon; ORBIT + watchlist flags
  Tripwire / RF hunt-by-frequency live under keys 6 / 7 (SDR extras).

SELECT = HUNT: step the cursor onto a beacon with the arrow keys and the Geiger
counter starts on it at once - clicks get faster and higher-pitched as that
signal gets stronger (walk toward it). No extra key.

Keys:  Z / C  (or <- ->)  previous / next beacon around the ring
       F / X  (or up/down) stronger / weaker beacon
       Backspace  clear selection (Geiger off)     g  big Geiger meter
       1-7 toggle layers   [ ] / h  frequency Geiger when nothing is selected
       Esc or `  (or q)  exit
"""
import os, sys, time, math, struct, fcntl, select, termios, subprocess, threading, hashlib

# ---------------------------------------------------------------- framebuffer
FBIOGET_VSCREENINFO = 0x4600
FBIOGET_FSCREENINFO = 0x4602

class FB:
    def __init__(self):
        dev = "/dev/fb_lcd" if os.path.exists("/dev/fb_lcd") else "/dev/fb0"
        self.dev = dev
        self.fd = os.open(dev, os.O_RDWR)
        v = fcntl.ioctl(self.fd, FBIOGET_VSCREENINFO, bytes(160))
        self.w, self.h = struct.unpack_from("II", v, 0)
        self.bpp = struct.unpack_from("I", v, 24)[0]
        self.r_off, self.r_len = struct.unpack_from("II", v, 32)
        self.g_off, self.g_len = struct.unpack_from("II", v, 44)
        self.b_off, self.b_len = struct.unpack_from("II", v, 56)
        f = fcntl.ioctl(self.fd, FBIOGET_FSCREENINFO, bytes(80))
        self.stride = struct.unpack_from("I", f, 48)[0]
        if not self.stride:
            self.stride = self.w * (self.bpp // 8)
        import mmap
        self.size = self.stride * self.h
        self.mm = mmap.mmap(self.fd, self.size, mmap.MAP_SHARED,
                            mmap.PROT_READ | mmap.PROT_WRITE)

    def blit(self, img):
        """img: PIL RGB image sized (w,h). Packs to the detected format."""
        import numpy as np
        a = np.asarray(img, dtype=np.uint32)          # h x w x 3
        r, g, b = a[:, :, 0], a[:, :, 1], a[:, :, 2]
        if self.bpp == 16:
            packed = (((r >> (8 - self.r_len)) << self.r_off) |
                      ((g >> (8 - self.g_len)) << self.g_off) |
                      ((b >> (8 - self.b_len)) << self.b_off)).astype('<u2')
            row = packed.tobytes()
            bpr = self.w * 2
        else:  # treat as 32bpp
            packed = (((r >> (8 - self.r_len)) << self.r_off) |
                      ((g >> (8 - self.g_len)) << self.g_off) |
                      ((b >> (8 - self.b_len)) << self.b_off)).astype('<u4')
            row = packed.tobytes()
            bpr = self.w * 4
        if self.stride == bpr:
            self.mm.seek(0); self.mm.write(row)
        else:  # padded stride: write row by row
            mv = memoryview(row)
            for y in range(self.h):
                self.mm.seek(y * self.stride)
                self.mm.write(mv[y * bpr:(y + 1) * bpr])

    def close(self):
        try: self.mm.close()
        except Exception: pass
        try: os.close(self.fd)
        except Exception: pass


# ---------------------------------------------------------------- tracker IDs
# BLE advertising manufacturer company IDs / service UUIDs that mark trackers.
APPLE = 0x004C      # AirTag / Find My
TILE_SVC = "0000feed"     # Tile
SAMSUNG = 0x0075    # SmartTag
CHIPOLO_SVC = "0000fe33"

def classify_ble(name, mfr, svcs):
    name = (name or "").lower()
    svcs = [str(s).lower() for s in (svcs or [])]
    if 0x004C in (mfr or {}):
        # Apple Find My network advertisements use type 0x12/0x07 in the payload
        data = mfr.get(0x004C, b"")
        if data[:1] in (b"\x12", b"\x07", b"\x19") or "airtag" in name:
            return "AirTag/FindMy"
    if SAMSUNG in (mfr or {}) or "smarttag" in name or "galaxy smarttag" in name:
        return "Samsung SmartTag"
    if any(s.startswith(TILE_SVC) for s in svcs) or "tile" in name:
        return "Tile"
    if any(s.startswith(CHIPOLO_SVC) for s in svcs) or "chipolo" in name:
        return "Chipolo"
    return None


# ---- surveillance-gear OUIs (first 3 bytes, upper, no colons) --------------
# Carried over from the T-Pager config. PLACEHOLDERS - validate as you confirm
# them; WiFi BSSIDs carry real OUIs, many BLE MACs are randomized.
OUI_SURV = {
    "FLOCK":    {"F09FC2", "207693", "E0B6F5"},
    "AXON":     {"00257F", "A4F933"},
    "MOTOROLA": {"001563", "00249C", "0023FF"},
}

def classify_oui(key):
    """key is 'w:AA:BB:..' (WiFi BSSID) or 'b:AA:BB:..' (BLE addr)."""
    mac = key[2:] if key[1:2] == ":" else key
    oui = mac.replace(":", "").replace("-", "").upper()[:6]
    for name, prefixes in OUI_SURV.items():
        if oui in prefixes:
            return name
    return None


# ---------------------------------------------------------------- scanners
class State:
    def __init__(self):
        self.lock = threading.Lock()
        self.dev = {}     # key -> dict(layer,sig,name,kind,tracker,last,first,sweeps)
        self.run = True
        self.alert = 0.0  # timestamp of last tracker alert
        # --- SDR radar job (one dongle, time-sliced) -------------------
        self.sdr_present = None     # None = not probed yet
        self.sdr_phase = ""         # which layer owns the dongle right now
        self.layers_on = {}         # mirror of the UI toggles for the job
        self.pos = None             # (lat, lon) own position
        self.trip_hits = []         # [(time, mhz, db_over)]
        self.trip_base = {}         # bin -> baseline dB (EMA)
        self.hunt_mhz = 433.92
        self.hunt_db = None         # latest max dB around hunt_mhz
        self.hunt_hist = []         # last readings
        self.geiger = False         # Geiger view: job runs hunt only, 1s slices
        self.hunt_key = None        # Geiger on a SELECTED contact (RSSI) instead of a frequency
        self.planes = {}            # hex -> dict(call,lat,lon,alt,trk,spd,last,hdg_hist,orbit,watch)
        self.watch = set()          # watchlist (ICAO hex / callsign, upper)

    def upsert(self, key, layer, sig, name="", tracker=None, extra=None):
        now = time.time()
        with self.lock:
            d = self.dev.get(key)
            if d is None:
                d = {"layer": layer, "first": now, "sweeps": 0,
                     "angle": (int(hashlib.md5(key.encode()).hexdigest(), 16) % 3600) / 10.0}
                self.dev[key] = d
                new = True
            else:
                new = True if (now - d["last"] > 1.0) else False
            d.update(layer=layer, sig=sig, name=name, tracker=tracker, last=now)
            if extra:
                d.update(extra)
            d["sweeps"] += 1
            d.setdefault("hist", [])
            d["hist"] = (d["hist"] + [sig])[-40:]
            if tracker and (new or now - self.alert > 8):
                self.alert = now
        return

    def prune(self, ttl=30):
        now = time.time()
        with self.lock:
            for k in [k for k, d in self.dev.items() if now - d["last"] > ttl]:
                del self.dev[k]

    def snapshot(self):
        with self.lock:
            return {k: dict(v) for k, v in self.dev.items()}


def wifi_loop(st):
    while st.run:
        t0 = time.time()
        try:
            out = subprocess.run(
                ["nmcli", "-t", "-f", "BSSID,SIGNAL,SSID", "dev", "wifi", "list",
                 "--rescan", "yes"],
                capture_output=True, text=True, timeout=25).stdout
            for line in out.splitlines():
                # BSSID has escaped colons: AA\:BB\:CC...:SIGNAL:SSID
                parts = line.replace("\\:", "§").split(":")
                if len(parts) < 2:
                    continue
                bssid = parts[0].replace("§", ":")
                try: sig = int(parts[1])
                except ValueError: continue
                ssid = parts[2].replace("§", ":") if len(parts) > 2 else ""
                st.upsert("w:" + bssid, "wifi", sig / 100.0, ssid)
        except Exception:
            pass
        st.prune()
        # 3-second refresh cadence (the rescan itself takes most of it)
        time.sleep(max(0.2, 3.0 - (time.time() - t0)))


def bt_loop(st):
    try:
        import asyncio
        from bleak import BleakScanner
    except Exception:
        return  # bleak not installed -> BT layer just stays empty
    async def scan():
        def cb(dev, adv):
            kind = classify_ble(adv.local_name, adv.manufacturer_data,
                                adv.service_uuids)
            rssi = adv.rssi if adv.rssi is not None else -100
            sig = max(0.0, min(1.0, (rssi + 100) / 70.0))  # -100..-30 -> 0..1
            st.upsert("b:" + dev.address, "bt", sig,
                      adv.local_name or dev.address, kind)
        scanner = BleakScanner(detection_callback=cb)
        await scanner.start()
        while st.run:
            await asyncio.sleep(1)
        await scanner.stop()
    try:
        asyncio.run(scan())
    except Exception:
        pass


# ---------------------------------------------------------------- SDR radar job
INSTALL = "/opt/tunnel-rat"
WATCHFILE = INSTALL + "/config/surveillance_aircraft.txt"
HOMEPOS = INSTALL + "/config/home_latlon"          # "lat,lon" fallback for ADS-B
HUNT_PRESETS = [433.92, 315.0, 868.3, 915.0, 462.5625, 154.57, 162.55, 1090.0]
TRIP_BAND = os.environ.get("TR_TRIP_BAND", "430M:440M:25k")

def have(cmd):
    from shutil import which
    return which(cmd) is not None

def sdr_present():
    try:
        out = subprocess.run(["lsusb"], capture_output=True, text=True, timeout=5).stdout.lower()
        return any(t in out for t in ("0bda:2838", "0bda:2832", "rtl2838", "rtl2832", "realtek semiconductor"))
    except Exception:
        return False

def load_watchlist(st):
    try:
        with open(WATCHFILE) as f:
            st.watch = {ln.strip().upper() for ln in f if ln.strip() and not ln.startswith("#")}
    except Exception:
        st.watch = set()

def own_position(st):
    """GPS fix via gpsd (gpspipe) else config/home_latlon."""
    try:
        import json
        out = subprocess.run(["timeout", "6", "gpspipe", "-w", "-n", "12"],
                             capture_output=True, text=True, timeout=8).stdout
        for ln in out.splitlines():
            if '"class":"TPV"' in ln:
                j = json.loads(ln)
                if "lat" in j and "lon" in j:
                    st.pos = (float(j["lat"]), float(j["lon"])); return
    except Exception:
        pass
    if st.pos is None:
        try:
            a, b = open(HOMEPOS).read().strip().split(",")[:2]
            st.pos = (float(a), float(b))
        except Exception:
            pass

def bearing_dist(lat1, lon1, lat2, lon2):
    """-> (bearing deg from north, km)"""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    brg = (math.degrees(math.atan2(y, x)) + 360) % 360
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    km = 6371.0 * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return brg, km

def run_for(argv, seconds, on_line=None, env=None):
    """run argv for `seconds`, feeding stdout lines to on_line; always kills it."""
    try:
        p = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             text=True, env=env)
    except Exception:
        return False
    end = time.time() + seconds
    try:
        while time.time() < end:
            r, _, _ = select.select([p.stdout], [], [], 0.25)
            if r:
                ln = p.stdout.readline()
                if not ln:
                    break
                if on_line:
                    try: on_line(ln)
                    except Exception: pass
            if p.poll() is not None:
                break
    finally:
        try: p.terminate(); p.wait(timeout=2)
        except Exception:
            try: p.kill()
            except Exception: pass
    return True

# --- layer 3: sub-GHz via rtl_433 ------------------------------------------
def slice_subghz(st, seconds):
    import json
    def on_line(ln):
        ln = ln.strip()
        if not ln.startswith("{"):
            return
        j = json.loads(ln)
        model = str(j.get("model", "?"))
        ident = str(j.get("id", j.get("channel", "")))
        key = "s:%s/%s" % (model, ident)
        snr = j.get("snr"); rssi = j.get("rssi")
        if snr is not None:
            sig = max(0.05, min(1.0, float(snr) / 30.0))
        elif rssi is not None:
            sig = max(0.05, min(1.0, (float(rssi) + 30.0) / 30.0))
        else:
            sig = 0.5
        tpms = "tpms" in model.lower() or "type" in j and "tpms" in str(j.get("type", "")).lower()
        name = model if not ident else "%s %s" % (model[:10], ident[:8])
        extra = {}
        try:
            if j.get("freq"): extra["mhz"] = float(j["freq"])
        except Exception:
            pass
        st.upsert(key, "subghz", sig, name, "TPMS" if tpms else None, extra)
    run_for(["rtl_433", "-F", "json", "-M", "level"], seconds, on_line)

# --- layer 5: ADS-B via dump1090 SBS port -----------------------------------
def slice_adsb(st, seconds):
    import socket
    exe = None
    for c in ("dump1090-fa", "dump1090-mutability", "dump1090"):
        if have(c):
            exe = c; break
    if not exe:
        return
    # most builds take --net; --quiet only on some (antirez's old one has neither
    # --quiet nor --device) -> plain --net and ignore its stdout
    p = None
    try:
        p = subprocess.Popen([exe, "--net"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        return
    end = time.time() + seconds
    sock = None
    try:
        for _ in range(20):                       # wait for :30003 to come up
            try:
                sock = socket.create_connection(("127.0.0.1", 30003), timeout=1); break
            except Exception:
                time.sleep(0.25)
        if sock is None:
            return
        sock.settimeout(0.5)
        buf = ""
        while time.time() < end and st.run:
            try:
                chunk = sock.recv(4096).decode(errors="ignore")
            except socket.timeout:
                continue
            except Exception:
                break
            if not chunk:
                break
            buf += chunk
            while "\n" in buf:
                ln, buf = buf.split("\n", 1)
                adsb_line(st, ln.strip())
    finally:
        try: sock and sock.close()
        except Exception: pass
        try: p.terminate(); p.wait(timeout=2)
        except Exception:
            try: p.kill()
            except Exception: pass

def adsb_line(st, ln):
    f = ln.split(",")
    if len(f) < 16 or f[0] != "MSG":
        return
    hx = f[4].strip().upper()
    if not hx:
        return
    now = time.time()
    with st.lock:
        pl = st.planes.setdefault(hx, {"call": "", "lat": None, "lon": None, "alt": None,
                                       "trk": None, "spd": None, "last": now, "first": now,
                                       "hdg_hist": [], "orbit": False, "watch": False,
                                       "angle": (int(hashlib.md5(hx.encode()).hexdigest(), 16) % 360)})
        pl["last"] = now
        if f[10].strip(): pl["call"] = f[10].strip()
        try:
            if f[11].strip(): pl["alt"] = int(float(f[11]))
            if f[12].strip(): pl["spd"] = int(float(f[12]))
            if f[13].strip():
                trk = float(f[13])
                if pl["trk"] is not None:
                    dh = ((trk - pl["trk"] + 180) % 360) - 180
                    pl["hdg_hist"].append((now, dh))
                    pl["hdg_hist"] = [(t, d) for t, d in pl["hdg_hist"] if now - t < 600]
                    cum = sum(d for _, d in pl["hdg_hist"])
                    pl["orbit"] = abs(cum) >= 300
                pl["trk"] = trk
            if f[14].strip() and f[15].strip():
                pl["lat"] = float(f[14]); pl["lon"] = float(f[15])
        except ValueError:
            pass
        pl["watch"] = (hx in st.watch) or (pl["call"].upper() in st.watch)

# --- layer 6: tripwire (band sweep vs baseline) -----------------------------
def slice_tripwire(st, seconds):
    rows = []
    def on_line(ln):
        rows.append(ln)
    run_for(["rtl_power", "-f", TRIP_BAND, "-i", "1", "-1", "-e", "2s", "-"], seconds, on_line)
    now = time.time()
    with st.lock:
        for ln in rows:
            f = ln.strip().split(",")
            if len(f) < 7:
                continue
            try:
                lo, hi, step = float(f[2]), float(f[3]), float(f[4])
                vals = [float(v) for v in f[6:]]
            except ValueError:
                continue
            for i, db in enumerate(vals):
                mhz = (lo + i * step) / 1e6
                b = round(mhz, 3)
                base = st.trip_base.get(b)
                if base is None:
                    st.trip_base[b] = db; continue
                if db > base + 12.0:
                    st.trip_hits.append((now, mhz, db - base))
                st.trip_base[b] = base * 0.9 + db * 0.1
        st.trip_hits = [h for h in st.trip_hits if now - h[0] < 8]

# --- layer 7: RF hunt (Geiger meter on one frequency) -----------------------
def slice_hunt(st, seconds):
    f0 = st.hunt_mhz
    rows = []
    def on_line(ln):
        rows.append(ln)
    span = "%dk:%dk:10k" % (int(f0 * 1000 - 100), int(f0 * 1000 + 100))
    run_for(["rtl_power", "-f", span, "-i", "0.5", "-1", "-e", "1s", "-"], seconds, on_line)
    mx = None
    for ln in rows:
        f = ln.strip().split(",")
        try:
            vals = [float(v) for v in f[6:]]
            m = max(vals); mx = m if mx is None else max(mx, m)
        except Exception:
            pass
    with st.lock:
        st.hunt_db = mx
        if mx is not None:
            st.hunt_hist = (st.hunt_hist + [mx])[-40:]

def sdr_loop(st):
    """the radar job: one RTL dongle, time-sliced across the SDR layers that are ON"""
    load_watchlist(st)
    last_probe = 0.0
    last_pos = 0.0
    while st.run:
        now = time.time()
        if now - last_probe > 10:
            st.sdr_present = sdr_present() and (have("rtl_433") or have("rtl_power"))
            last_probe = now
        if now - last_pos > 60:
            own_position(st); last_pos = now
        if not st.sdr_present:
            st.sdr_phase = ""
            time.sleep(1); continue
        on = st.layers_on
        plan = []
        if st.geiger:
            if st.hunt_key and not st.hunt_key.startswith("s:"):
                st.sdr_phase = "rssi"; time.sleep(0.3); continue    # WiFi/BT: RSSI, no dongle
            st.sdr_phase = "hunt"
            try: slice_hunt(st, 1)
            except Exception: time.sleep(0.5)
            continue
        if on.get("subghz"): plan.append(("subghz", slice_subghz, 10))
        if on.get("adsb"):   plan.append(("adsb",   slice_adsb,   12))
        if on.get("trip"):   plan.append(("trip",   slice_tripwire, 4))
        if on.get("hunt"):   plan.append(("hunt",   slice_hunt,   2))
        if not plan:
            st.sdr_phase = ""
            time.sleep(0.5); continue
        for name, fn, secs in plan:
            if not st.run or not st.layers_on.get(name):
                continue
            st.sdr_phase = name
            try:
                fn(st, secs if len(plan) > 1 else max(secs, 4))
            except Exception:
                time.sleep(1)
        # expire planes not heard for a while
        with st.lock:
            for hx in [h for h, p in st.planes.items() if time.time() - p["last"] > 90]:
                del st.planes[hx]


# ---------------------------------------------------------------- rendering
COL = {
    "wifi":  (40, 230, 90),    # green
    "bt":    (60, 150, 255),   # blue
    "subghz":(255, 180, 40),   # amber
    "nfc":   (190, 90, 255),   # purple
    "track": (255, 60, 60),    # red
    "surv":  (255, 0, 200),    # magenta - surveillance gear (Flock/Axon/police)
    "adsb":  (80, 220, 255),   # cyan - aircraft
    "trip":  (255, 120, 0),    # orange - tripwire
    "hunt":  (240, 240, 240),  # white - RF hunt meter
    "orbit": (255, 0, 200),    # magenta ring - circling aircraft
    "grid":  (0, 90, 40),
    "ring":  (0, 140, 60),
    "sweep": (0, 255, 120),
    "text":  (220, 255, 220),
    "warn":  (255, 70, 70),
    "bg":    (0, 8, 4),
}

# ---- sound: ONE persistent ALSA stream (aplay reading raw PCM on stdin), tones
# mixed into it by a feeder thread. One aplay per click made overlapping clicks
# fight for the exclusive plughw device and die silently; this never does.
_ALSA_DEV = None

def _alsa_dev():
    """the Cardputer's speaker is the ES8389 codec (card 1); aplay's default is
    card 0 = HDMI, which is silent with no cable. Pick the codec explicitly."""
    global _ALSA_DEV
    if _ALSA_DEV is not None:
        return _ALSA_DEV
    _ALSA_DEV = os.environ.get("TR_ALSA_DEV", "")
    if not _ALSA_DEV:
        try:
            out = subprocess.run(["aplay", "-l"], capture_output=True, text=True, timeout=5).stdout
            for ln in out.splitlines():
                if ln.startswith("card ") and ("es8389" in ln.lower() or "cardputer" in ln.lower()):
                    _ALSA_DEV = "plughw:%s,0" % ln.split(":")[0].split()[1]; break
        except Exception:
            pass
        try:   # Bluetooth headphones (Settings) -> bluealsa device; helper falls back to the speaker
            d = subprocess.run(["/opt/tunnel-rat/tr-audio-cardputerzero.sh", "dev"], capture_output=True, text=True, timeout=8).stdout.strip()
            if d.startswith(("plughw:", "bluealsa:")):
                _ALSA_DEV = d
        except Exception:
            pass
    return _ALSA_DEV


class _Sound:
    RATE = 48000
    CHUNK = 960                      # 20 ms of stereo S16 frames

    def __init__(self):
        self.q = []                  # pending tones: [freq, frames_left, phase, vol]
        self.lock = threading.Lock()
        self.p = None
        self.ok = False
        self.tones = {}
        threading.Thread(target=self._run, daemon=True).start()

    def _open(self):
        if not have("aplay"):
            return None
        dev = _alsa_dev()
        cmd = ["aplay", "-q", "-t", "raw", "-f", "S16_LE", "-r", str(self.RATE), "-c", "2"] + (["-D", dev] if dev else []) + ["-"]
        try:
            return subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            return None

    def play(self, freq, ms, vol=0.6):
        with self.lock:
            if len(self.q) < 8:
                self.q.append([float(freq), int(self.RATE * ms / 1000.0), 0, vol])

    def _run(self):
        import struct, array
        silence = bytes(self.CHUNK * 4)
        two_pi = 2 * math.pi
        while True:
            if self.p is None or self.p.poll() is not None:
                self.p = self._open()
                if self.p is None:
                    time.sleep(2); continue
                self.ok = True
            with self.lock:
                active = list(self.q)
            if not active:
                buf = silence
            else:
                acc = [0.0] * self.CHUNK
                keep = []
                for t in active:
                    f, left, ph, vol = t
                    n = min(left, self.CHUNK)
                    total = left + ph                                   # original length
                    for i in range(n):
                        k = ph + i
                        env = min(1.0, k / 120.0, (total - k) / 180.0)  # click-free edges
                        acc[i] += 32000 * vol * env * math.sin(two_pi * f * k / self.RATE)
                    t[1] -= n; t[2] += n
                    if t[1] > 0:
                        keep.append(t)
                with self.lock:
                    self.q = keep + [x for x in self.q if x not in active]
                a = array.array("h", [0] * (self.CHUNK * 2))
                for i, v in enumerate(acc):
                    v = int(max(-32767, min(32767, v)))
                    a[2 * i] = v; a[2 * i + 1] = v
                buf = a.tobytes()
            try:
                self.p.stdin.write(buf); self.p.stdin.flush()
            except Exception:
                try: self.p.kill()
                except Exception: pass
                self.p = None; time.sleep(0.5)

_SND = None

def _snd():
    global _SND
    if _SND is None:
        _SND = _Sound()
    return _SND

def tick(level=1.0):
    """short Geiger click; pitch rises with level (0..1)"""
    _snd().play(900 + 1700 * max(0.0, min(1.0, level)), 18, 0.8)

def beep():
    """alert beep (trackers / surveillance / tripwire)"""
    _snd().play(880, 180, 0.6)


def draw_geiger(d, W, H, st, font, COL):
    """full-screen RF Geiger counter: arc meter + needle + dB + click history.
    Frequency mode (rtl_power) or CONTACT mode (a selected WiFi/BT/sub-GHz
    device's signal strength - hot/cold finder)."""
    target = None
    with st.lock:
        hdb = st.hunt_db; hist = list(st.hunt_hist); mhz = st.hunt_mhz
        if st.hunt_key:
            target = st.dev.get(st.hunt_key)
            if target:
                target = dict(target)
    if target:
        hist = [v * 100.0 for v in target.get("hist", [])]
        hdb = target.get("sig", 0.0) * 100.0
    d.rectangle([0, 0, W, H], fill=(6, 6, 4))
    cx, cy, R = W // 2, H - 22, min(W // 2 - 12, H - 50)
    # arc scale: 180 deg, green -> amber -> red
    for i in range(0, 181, 2):
        a = math.radians(180 + i)
        c = (60, 220, 90) if i < 100 else (255, 190, 40) if i < 150 else (255, 60, 60)
        x0 = cx + (R - 6) * math.cos(a); y0 = cy + (R - 6) * math.sin(a)
        x1 = cx + R * math.cos(a);       y1 = cy + R * math.sin(a)
        d.line([x0, y0, x1, y1], fill=c, width=2)
    for i in range(0, 181, 30):
        a = math.radians(180 + i)
        d.line([cx + (R - 12) * math.cos(a), cy + (R - 12) * math.sin(a),
                cx + (R - 6) * math.cos(a), cy + (R - 6) * math.sin(a)], fill=(200, 200, 200))
    frac = 0.0
    if target:
        frac = max(0.0, min(1.0, (hdb or 0.0) / 100.0))      # contact: absolute strength
    elif hdb is not None and hist:
        lo = min(hist) - 2; hi = max(max(hist), lo + 15)
        frac = max(0.0, min(1.0, (hdb - lo) / (hi - lo)))
    a = math.radians(180 + 180 * frac)
    d.line([cx, cy, cx + (R - 14) * math.cos(a), cy + (R - 14) * math.sin(a)], fill=(255, 255, 255), width=2)
    d.ellipse([cx - 4, cy - 4, cx + 4, cy + 4], fill=(255, 255, 255))
    if target:
        d.text((4, 0), "HUNT " + (target.get("layer", "").upper()), fill=(255, 190, 40), font=font)
        d.text((4, 10), (target.get("name") or st.hunt_key[2:])[:24], fill=(240, 240, 240), font=font)
        age = time.time() - target.get("last", time.time())
        d.text((W - 54, 10), "%3d%%" % int(frac * 100), fill=(240, 240, 240) if age < 8 else (255, 80, 80), font=font)
        if age >= 8:
            d.text((W - 54, 0), "LOST", fill=COL["warn"], font=font)
    else:
        d.text((4, 0), "RF GEIGER", fill=(255, 190, 40), font=font)
        d.text((4, 10), "%.4f MHz" % mhz, fill=(240, 240, 240), font=font)
        if st.sdr_present is False:
            d.text((W - 48, 0), "no SDR", fill=COL["warn"], font=font)
        if hdb is not None:
            d.text((W - 54, 10), "%6.1f dB" % hdb, fill=(240, 240, 240), font=font)
    # click history strip (last readings as a bar graph)
    if hist:
        lo = min(hist) - 2; hi = max(max(hist), lo + 15); n = len(hist)
        bw = max(1, (W - 8) // 40)
        for i, v in enumerate(hist[-40:]):
            f = max(0.0, min(1.0, (v - lo) / (hi - lo)))
            x = 4 + i * bw
            d.rectangle([x, H - 2 - 12 * f, x + bw - 1, H - 2], fill=(90, 200, 120) if f < 0.6 else (255, 90, 60))
    if target:
        d.text((W - 118, 20), "c = freq mode  g back", fill=(120, 130, 150), font=font)
    else:
        d.text((W - 118, 20), "[ ] tune  h preset  g back", fill=(120, 130, 150), font=font)
    return frac


def read_key(fd):
    """-> one of: 'left','right','up','down','esc', or the lowercase char; None if nothing"""
    r, _, _ = select.select([fd], [], [], 0)
    if not r:
        return None
    ch = os.read(fd, 1).decode(errors="ignore")
    if ch == "\x1b":
        r, _, _ = select.select([fd], [], [], 0.05)
        if not r:
            return "esc"
        seq = os.read(fd, 2).decode(errors="ignore")
        return {"[A": "up", "[B": "down", "[C": "right", "[D": "left"}.get(seq, "esc")
    ch = ch.lower()
    return {"z": "left", "c": "right", "f": "up", "x": "down", "\x7f": "clear", "\x08": "clear"}.get(ch, ch)


def main():
    from PIL import Image, ImageDraw, ImageFont
    fb = FB()
    W, H = fb.w, fb.h
    try: font = ImageFont.load_default()
    except Exception: font = None
    bold = None
    for fp in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
               "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"):
        try:
            bold = ImageFont.truetype(fp, 9); break
        except Exception:
            pass
    bold = bold or font

    st = State()
    _snd()                                   # open the speaker stream now
    threading.Thread(target=wifi_loop, args=(st,), daemon=True).start()
    threading.Thread(target=bt_loop, args=(st,), daemon=True).start()
    threading.Thread(target=sdr_loop, args=(st,), daemon=True).start()

    layers_on = {"wifi": True, "bt": True, "subghz": True, "nfc": False,
                 "adsb": True, "trip": False, "hunt": False}
    st.layers_on = layers_on
    hunt_i = 0
    selected = None          # key of the selected contact (n/p to step)
    last_tick = 0.0
    if "--geiger" in sys.argv[1:]:
        st.geiger = True; layers_on["hunt"] = True

    # put the terminal keyboard into raw, non-blocking mode (if we have a tty)
    fd = sys.stdin.fileno()
    old = None
    try:
        old = termios.tcgetattr(fd)
        new = termios.tcgetattr(fd)
        new[3] = new[3] & ~(termios.ICANON | termios.ECHO)
        termios.tcsetattr(fd, termios.TCSANOW, new)
    except Exception:
        old = None

    cx, cy = W // 2, H // 2 + 8
    R = min(W, H) // 2 - 14
    sweep = 0.0
    last_beep = 0.0
    try:
        while True:
            img = Image.new("RGB", (W, H), COL["bg"])
            d = ImageDraw.Draw(img)
            if st.geiger:
                frac = draw_geiger(d, W, H, st, font, COL)
                fb.blit(img)
                # click rate follows level: ~1/s at the floor -> ~20/s pinned
                if frac > 0.05 and time.time() - last_tick > max(0.05, 1.0 - 0.95 * frac):
                    tick(); last_tick = time.time()
                if old is not None:
                    ch = read_key(fd)
                    if ch is None:
                        pass
                    elif ch == "q":
                        break
                    elif ch in ("g", "esc", "`"):            # Esc / ` = back to the radar
                        st.geiger = False
                    elif ch == "clear":
                        st.hunt_key = None; st.hunt_hist = []
                    elif ch == "[":
                        st.hunt_mhz = round(st.hunt_mhz - 0.25, 4); st.hunt_hist = []
                    elif ch == "]":
                        st.hunt_mhz = round(st.hunt_mhz + 0.25, 4); st.hunt_hist = []
                    elif ch == "h":
                        hunt_i = (hunt_i + 1) % len(HUNT_PRESETS)
                        st.hunt_mhz = HUNT_PRESETS[hunt_i]; st.hunt_hist = []
                time.sleep(0.05)
                continue
            # rings + crosshair
            for i in range(1, 4):
                rr = R * i / 3
                d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], outline=COL["ring"])
            d.line([cx - R, cy, cx + R, cy], fill=COL["grid"])
            d.line([cx, cy - R, cx, cy + R], fill=COL["grid"])
            # sweep line + faint trailing wedge
            sa = math.radians(sweep)
            d.line([cx, cy, cx + R * math.cos(sa), cy + R * math.sin(sa)],
                   fill=COL["sweep"])

            snap = st.snapshot()
            counts = {"wifi": 0, "bt": 0, "subghz": 0, "nfc": 0, "adsb": 0}
            visible = []            # [(key, x, y)] drawn this frame, for selection
            if selected is not None and selected not in snap:
                selected = None
            trackers = []
            surv_hits = []
            strongest = None
            for key, dev in snap.items():
                lyr = dev["layer"]
                counts[lyr] = counts.get(lyr, 0) + 1
                if not layers_on.get(lyr, False):
                    continue
                sig = max(0.02, min(1.0, dev.get("sig", 0.1)))
                rad = R * (1.0 - sig) + 4
                ang = math.radians(dev["angle"])
                x = cx + rad * math.cos(ang)
                y = cy + rad * math.sin(ang)
                surv = classify_oui(key)
                is_track = bool(dev.get("tracker"))
                if lyr == "subghz":
                    # TPMS sensors: amber diamond normally; only a sensor that keeps
                    # reappearing over minutes (repeat-tracker counting) goes RED
                    is_track = (dev.get("tracker") == "TPMS" and dev["sweeps"] >= 6
                                and time.time() - dev["first"] > 300)
                if surv:
                    col = COL["surv"]
                elif is_track:
                    col = COL["track"]
                else:
                    col = COL[lyr]
                # brighten blips the sweep just passed
                da = (sweep - dev["angle"]) % 360
                hot = da < 40
                sz = (4 if surv else 3 if is_track else 2) + (1 if hot else 0)
                if lyr == "subghz" and dev.get("tracker") == "TPMS":
                    s2 = sz + 1                       # TPMS = diamond
                    d.polygon([(x, y - s2), (x + s2, y), (x, y + s2), (x - s2, y)], fill=col)
                else:
                    d.ellipse([x - sz, y - sz, x + sz, y + sz], fill=col)
                if surv:
                    d.ellipse([x - 7, y - 7, x + 7, y + 7], outline=col)
                    d.text((x + 8, y - 4), surv[:5], fill=col, font=font)
                    surv_hits.append(surv)
                elif is_track:
                    following = (dev["sweeps"] >= 4 and
                                 time.time() - dev["first"] > 20)
                    ring = 6 if following else 5
                    d.ellipse([x - ring, y - ring, x + ring, y + ring], outline=col)
                    if key != selected:
                        d.text((x + 8, y - 5), (dev.get("tracker") or dev.get("name") or "")[:12], fill=col, font=font)
                    trackers.append((dev.get("tracker"), following,
                                     dev.get("name", "")))
                if strongest is None or sig > strongest[1]:
                    strongest = (dev.get("name") or key, sig, lyr)
                visible.append((key, x, y, dev["angle"], sig))
                nm = (dev.get("name") or "").strip() or (key[2:] if key[1:2] == ":" else key)
                if key == selected:
                    d.rectangle([x - 7, y - 7, x + 7, y + 7], outline=(255, 255, 255))
                    d.text((x + 9, y - 5), nm[:14], fill=(255, 255, 255), font=font)
                elif not (surv or is_track):          # those already label themselves
                    d.text((x + 5, y - 5), nm[:10], fill=col, font=font)

            # --- ADS-B aircraft (real bearing/distance when own position known)
            orbits = []; watches = []
            if layers_on["adsb"]:
                with st.lock:
                    planes = {k: dict(v) for k, v in st.planes.items()}
                counts["adsb"] = len(planes)
                for hx, pl in planes.items():
                    if st.pos and pl["lat"] is not None:
                        brg, km = bearing_dist(st.pos[0], st.pos[1], pl["lat"], pl["lon"])
                        rad = 6 + (R - 8) * min(km, 40.0) / 40.0
                        ang = math.radians(brg - 90)          # north = up
                    else:
                        rad = R * 0.75                         # unknown range: outer band
                        ang = math.radians(pl["angle"])
                    x = cx + rad * math.cos(ang); y = cy + rad * math.sin(ang)
                    col = COL["track"] if pl["watch"] else COL["adsb"]
                    hd = math.radians((pl["trk"] if pl["trk"] is not None else 0) - 90)
                    tip = (x + 5 * math.cos(hd), y + 5 * math.sin(hd))
                    l = (x + 4 * math.cos(hd + 2.5), y + 4 * math.sin(hd + 2.5))
                    r_ = (x + 4 * math.cos(hd - 2.5), y + 4 * math.sin(hd - 2.5))
                    d.polygon([tip, l, r_], fill=col)
                    if pl["orbit"]:
                        d.ellipse([x - 8, y - 8, x + 8, y + 8], outline=COL["orbit"])
                        orbits.append(pl["call"] or hx)
                    if pl["watch"]:
                        d.ellipse([x - 8, y - 8, x + 8, y + 8], outline=COL["track"])
                        watches.append(pl["call"] or hx)
                    lab = (pl["call"] or hx)[:7]
                    d.text((x + 6, y - 4), lab, fill=col, font=font)
            # --- tripwire ring flash
            trip_label = ""
            if layers_on["trip"]:
                with st.lock:
                    hits = list(st.trip_hits)
                if hits:
                    t0, mhz, over = max(hits, key=lambda h: h[2])
                    if int(time.time() * 4) % 2 == 0:
                        d.ellipse([cx - R - 2, cy - R - 2, cx + R + 2, cy + R + 2], outline=COL["trip"], width=2)
                    trip_label = "TRIP %.3fMHz +%ddB" % (mhz, over)
            # --- RF hunt meter (bottom band)
            if layers_on["hunt"]:
                with st.lock:
                    hdb = st.hunt_db; hist = list(st.hunt_hist)
                bx0, bx1, by = 60, W - 4, H - 20
                d.rectangle([bx0, by, bx1, by + 7], outline=COL["grid"])
                if hdb is not None and hist:
                    lo = min(hist) - 2; hi = max(max(hist), lo + 15)
                    frac = max(0.0, min(1.0, (hdb - lo) / (hi - lo)))
                    d.rectangle([bx0 + 1, by + 1, bx0 + 1 + (bx1 - bx0 - 2) * frac, by + 6], fill=COL["hunt"])
                    if frac > 0.75 and time.time() - last_beep > (0.3 + 1.2 * (1 - frac)):
                        beep(); last_beep = time.time()
                d.text((2, by - 1), "HUNT %.3f" % st.hunt_mhz, fill=COL["hunt"], font=font)
                if hdb is not None:
                    d.text((bx1 - 34, by - 9), "%.0fdB" % hdb, fill=COL["hunt"], font=font)

            # top strip: layer toggles as chips - FILLED in the layer colour when
            # ON (black text), grey outline + grey text when OFF
            def chip(x, label, on, c):
                try: tw = int(d.textlength(label, font=bold))
                except Exception: tw = 6 * len(label)
                w = tw + 5
                if on:
                    d.rectangle([x, 0, x + w, 11], fill=c)
                    d.text((x + 3, 0), label, fill=(0, 0, 0), font=bold)
                else:
                    d.rectangle([x, 0, x + w, 11], outline=(80, 80, 80))
                    d.text((x + 3, 0), label, fill=(130, 130, 130), font=bold)
                return w
            chips = [("1 WiFi %d" % counts["wifi"], "wifi"),
                     ("2 BT %d" % counts["bt"], "bt"),
                     ("3 SubG %d" % counts["subghz"], "subghz"),
                     ("4 ADSB %d" % counts["adsb"], "adsb"),
                     ("6 TRIP", "trip"),
                     ("7 HUNT", "hunt")]
            x = 1
            for label, k in chips:
                x += chip(x, label, layers_on[k], COL[k]) + 2
            # second line (y=13): SDR job status left, alert banners right
            if st.sdr_present is False and any(layers_on[k] for k in ("subghz", "adsb", "trip", "hunt")):
                d.text((2, 13), "no SDR dongle", fill=COL["warn"], font=font)
            elif st.sdr_phase:
                d.text((2, 13), "sdr: " + st.sdr_phase, fill=(150, 160, 170), font=font)
            if selected is not None and selected in snap:
                dv = snap[selected]
                ident = selected[2:] if selected[1:2] == ":" else selected
                lvl = max(0.0, min(1.0, dv.get("sig", 0.0)))
                lost = time.time() - dv["last"] > 8
                tag = classify_oui(selected) or dv.get("tracker") or ""
                # Geiger strip: name + strength meter + %
                d.rectangle([0, H - 24, W, H], fill=(10, 20, 14))
                d.text((2, H - 23), "HUNT %s %s %s" % (dv["layer"].upper(), (dv.get("name") or ident)[:16], tag),
                       fill=(255, 190, 40), font=font)
                d.rectangle([2, H - 11, W - 40, H - 3], outline=COL["grid"])
                mcol = (90, 220, 110) if lvl < 0.5 else (240, 190, 50) if lvl < 0.8 else (255, 60, 60)
                d.rectangle([3, H - 10, 3 + int((W - 44) * lvl), H - 4], fill=mcol)
                d.text((W - 36, H - 11), ("LOST" if lost else "%3d%%" % int(lvl * 100)),
                       fill=(255, 80, 80) if lost else (255, 255, 255), font=font)
                # the counter: faster + higher as the signal gets stronger
                if not lost and time.time() - last_tick > max(0.06, 1.2 - 1.14 * lvl):
                    tick(lvl); last_tick = time.time()
            else:
                if strongest:
                    nm = str(strongest[0])[:12]
                    d.text((2, H - 11), f"top:{nm}", fill=COL["text"], font=font)
                d.text((W - 150, H - 11), "arrows = select+hunt  Esc exit",
                       fill=(120, 130, 150), font=font)
            if trip_label:
                d.text((2, H - 18 - (10 if layers_on["hunt"] else 0)), trip_label, fill=COL["trip"], font=font)
                if time.time() - last_beep > 2:
                    beep(); last_beep = time.time()
            if orbits or watches:
                lbl = ("WATCH " + watches[0]) if watches else ("ORBIT " + orbits[0])
                d.rectangle([W - 90, 24, W, 34], fill=COL["track"] if watches else COL["orbit"])
                d.text((W - 87, 24), lbl[:14], fill=(255, 255, 255), font=font)
                if time.time() - last_beep > 5:
                    beep(); last_beep = time.time()
            following_now = any(t[1] for t in trackers)
            if surv_hits:                       # surveillance gear takes priority
                lbl = f"SURVEIL x{len(surv_hits)}"
                w = 82
                d.rectangle([W - w, 13, W, 23], fill=COL["surv"])
                d.text((W - w + 3, 13), lbl, fill=(255, 255, 255), font=font)
                if time.time() - last_beep > 3:
                    beep(); last_beep = time.time()
            elif trackers:
                lbl = "FOLLOWING!" if following_now else f"TRACKER x{len(trackers)}"
                w = 70
                d.rectangle([W - w, 13, W, 23], fill=COL["warn"])
                d.text((W - w + 3, 13), lbl, fill=(0, 0, 0), font=font)
                if time.time() - last_beep > 4:
                    beep(); last_beep = time.time()

            fb.blit(img)

            # input (non-blocking)
            if old is not None:
              try:
                ch = read_key(fd)
                if ch is None:
                    pass
                elif ch in ("q", "esc", "`"):                 # q / Esc / ` = exit radar
                    break
                elif ch in ("left", "right", "up", "down"):
                    # arrows select = hunt. left/right walk the ring clockwise,
                    # up/down walk by strength (up = stronger)
                    if visible:
                        if ch in ("left", "right"):
                            order = sorted(visible, key=lambda v: v[3])
                        else:
                            order = sorted(visible, key=lambda v: -v[4])
                        keys = [v[0] for v in order]
                        if selected in keys:
                            i = keys.index(selected) + (1 if ch in ("right", "down") else -1)
                            selected = keys[i % len(keys)]
                        else:
                            selected = keys[0]
                        st.hunt_key = selected
                        sdev = snap.get(selected, {})
                        if selected.startswith("s:") and sdev.get("mhz"):
                            st.hunt_mhz = round(sdev["mhz"], 4)
                        st.hunt_hist = []
                elif ch == "clear":
                    selected = None; st.hunt_key = None
                elif ch in "1234567" and len(ch) == 1:
                    k = {"1": "wifi", "2": "bt", "3": "subghz", "4": "adsb", "5": "adsb",
                         "6": "trip", "7": "hunt"}[ch]
                    layers_on[k] = not layers_on[k]
                elif ch == "[":
                    st.hunt_mhz = round(st.hunt_mhz - 0.25, 4); st.hunt_hist = []
                elif ch == "]":
                    st.hunt_mhz = round(st.hunt_mhz + 0.25, 4); st.hunt_hist = []
                elif ch == "h":
                    hunt_i = (hunt_i + 1) % len(HUNT_PRESETS)
                    st.hunt_mhz = HUNT_PRESETS[hunt_i]; st.hunt_hist = []
                elif ch == "g":
                    st.hunt_key = selected          # selected contact -> hunt it; none -> frequency
                    if selected and selected.startswith("s:"):
                        mhz = snap.get(selected, {}).get("mhz")
                        if mhz: st.hunt_mhz = round(mhz, 4)
                    st.geiger = True; layers_on["hunt"] = True; st.hunt_hist = []
                elif ch == "\t":
                    keys = [v[0] for v in sorted(visible, key=lambda v: v[3])]
                    if keys:
                        selected = keys[(keys.index(selected) + 1) % len(keys)] if selected in keys else keys[0]
                        st.hunt_key = selected
              except Exception:
                _log_exc("keys"); selected = None; st.hunt_key = None
            sweep = (sweep + 6) % 360
            time.sleep(0.05)
    finally:
        st.run = False
        if old is not None:
            try: termios.tcsetattr(fd, termios.TCSANOW, old)
            except Exception: pass
        # blank the screen on the way out
        try:
            from PIL import Image
            fb.blit(Image.new("RGB", (W, H), (0, 0, 0)))
        except Exception:
            pass
        fb.close()
        os.system("clear")


ERRLOG = "/dev/shm/tr-radar.err"

def _log_exc(where):
    import traceback
    try:
        with open(ERRLOG, "a") as f:
            f.write("=== %s %s\n%s\n" % (time.strftime("%H:%M:%S"), where, traceback.format_exc()))
    except Exception:
        pass


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        import traceback
        _log_exc("main")
        sys.stderr.write("radar error:\n" + traceback.format_exc())
        print("\nradar error:", e, "\n(details in %s)" % ERRLOG)
        sys.exit(1)
