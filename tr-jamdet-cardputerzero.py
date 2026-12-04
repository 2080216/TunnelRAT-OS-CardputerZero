#!/usr/bin/env python3
"""
Tunnel R.A.T. - Jam / Interference Detector  (CardputerZero).

Passive RF watch for the 2.4 GHz band. Detects broadband jamming and
deauth/BT-spam floods - the DEFENSIVE inverse of a jammer. Emits nothing;
it only listens. Great paired with a passive Faraday pouch to see whether
your bubble (and the air around you) is clean.

Three sensors, each optional - the app runs on whatever is present:
  * nRF24 RPD sweep   -> true wideband occupancy across all 126 channels.
                         A jammer lights the WHOLE band at once; normal
                         WiFi/BT is clustered. (external nRF24 on spidev0.1)
  * iw WiFi survey    -> noise floor (dBm) + instantaneous channel busy%.
                         A jam shows noise floor spiking + busy ~100% while
                         beacons stop decoding.
  * BLE advert rate   -> advertisement flood / BT-spam detection.

Runs as root (SPI + iw + hci); beeps drop to the login user's PipeWire.

Keys:  OK rebaseline   A alarm on/off   ESC quit
Log :  /opt/tunnel-rat/captures/jamdet/events.log
"""
import os, sys, time, subprocess, threading, re, wave, struct, math

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
os.environ.setdefault("SDL_VIDEODRIVER", "kmsdrm")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("SDL_KMSDRM_DEVICE_INDEX", "1")

W, H = 320, 170
INSTALL = "/opt/tunnel-rat"
LOG_DIR = INSTALL + "/captures/jamdet"
BEEP_WAV = "/tmp/tr_jam_beep.wav"

NRF_BUS = int(os.environ.get("TR_NRF_BUS", "0"))
NRF_CS = int(os.environ.get("TR_NRF_CS", "1"))
N_CH = 126
RF_CH, CONFIG, EN_AA, STATUS, RPD = 0x05, 0x00, 0x01, 0x07, 0x09

# detection thresholds
HOT = 0.12                 # per-channel occupancy that counts as "active"
JAM_BAND = 0.55            # fraction of band hot at once -> broadband carrier
JAM_HOLD = 3              # consecutive cycles before we call it a jam
NOISE_JUMP = 12            # dB over baseline noise floor = suspicious
BUSY_HI = 70               # wifi busy% considered saturated
BLE_FLOOD = 60             # BLE adverts/sec considered a spam flood


def _theme():
    try:
        for ln in open(INSTALL + "/theme.conf"):
            if ln.startswith("color="):
                return tuple(int(x) for x in ln.split("=", 1)[1].split(","))
    except Exception:
        pass
    return (235, 60, 60)


# ---------- beep (root -> login user's PipeWire) ----------
def _make_beep():
    try:
        sr = 16000
        fr = []
        for i in range(int(sr * 0.08)):
            fr.append(int(9000 * math.sin(2 * math.pi * 1180 * i / sr)))
        w = wave.open(BEEP_WAV, "wb")
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
        w.writeframes(b"".join(struct.pack("<h", s) for s in fr))
        w.close()
    except Exception:
        pass


def _login_user():
    try:
        who = subprocess.check_output(["loginctl", "list-sessions", "--no-legend"],
                                      text=True, timeout=2)
        for ln in who.splitlines():
            parts = ln.split()
            if len(parts) >= 3 and parts[2] != "root":
                return parts[2]
    except Exception:
        pass
    return "pi"


_BEEP_PREFIX = None


def _beep(n=1):
    global _BEEP_PREFIX
    if not os.path.exists(BEEP_WAV):
        return
    if _BEEP_PREFIX is None:
        import pwd
        user = _login_user()
        try:
            uid = pwd.getpwnam(user).pw_uid
        except Exception:
            uid = 1000
        rt = "/run/user/%d" % uid
        env = ["env", "XDG_RUNTIME_DIR=%s" % rt, "PULSE_RUNTIME_PATH=%s/pulse" % rt]
        base = ["sudo", "-u", user] + env if os.geteuid() == 0 else env
        for player in (["paplay", BEEP_WAV], ["pw-play", BEEP_WAV],
                       ["aplay", "-q", BEEP_WAV]):
            if subprocess.call(["which", player[0]], stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL) == 0:
                _BEEP_PREFIX = base + player
                break
        if _BEEP_PREFIX is None:
            _BEEP_PREFIX = False
    if not _BEEP_PREFIX:
        return
    for _ in range(n):
        try:
            subprocess.call(_BEEP_PREFIX, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, timeout=2)
        except Exception:
            return


# ---------- nRF24 wideband RPD sweep ----------
class NRF:
    def __init__(self):
        import spidev
        self.spi = spidev.SpiDev()
        self.spi.open(NRF_BUS, NRF_CS)
        self.spi.max_speed_hz = 4000000
        self.spi.mode = 0
        self._wr(CONFIG, 0x03)      # PWR_UP, PRIM_RX, CRC off (CE tied high)
        self._wr(EN_AA, 0x00)       # no auto-ack -> RPD reflects any carrier
        time.sleep(0.002)

    def _wr(self, reg, val):
        self.spi.xfer2([0x20 | reg, val & 0xFF])

    def _rd(self, reg):
        return self.spi.xfer2([reg & 0x1F, 0xFF])[1]

    def present(self):
        self._wr(RF_CH, 0x4C)
        return self._rd(RF_CH) == 0x4C

    def sweep(self, hits):
        for ch in range(N_CH):
            self._wr(RF_CH, ch)
            time.sleep(0.00022)         # PLL settle; RPD valid > 170us
            if self._rd(RPD) & 1:
                hits[ch] += 1

    def close(self):
        try:
            self._wr(CONFIG, 0x00)
            self.spi.close()
        except Exception:
            pass


# ---------- WiFi survey via iw ----------
def _wifi_iface():
    try:
        out = subprocess.check_output(["iw", "dev"], text=True, timeout=3)
        m = re.search(r"Interface\s+(\S+)", out)
        return m.group(1) if m else None
    except Exception:
        return None


def _wifi_survey(iface):
    """Return (noise_dbm, active_ms, busy_ms) for the in-use channel, or None."""
    try:
        out = subprocess.check_output(["iw", "dev", iface, "survey", "dump"],
                                      text=True, timeout=4)
    except Exception:
        return None
    block, inuse = [], None
    for ln in out.splitlines():
        if ln.startswith("Survey data"):
            block = []
        block.append(ln)
        if "[in use]" in ln:
            inuse = block
    if not inuse:
        return None
    noise = active = busy = None
    txt = "\n".join(inuse)
    mn = re.search(r"noise:\s*(-?\d+)", txt)
    ma = re.search(r"channel active time:\s*(\d+)", txt)
    mb = re.search(r"channel busy time:\s*(\d+)", txt)
    if mn:
        noise = int(mn.group(1))
    if ma:
        active = int(ma.group(1))
    if mb:
        busy = int(mb.group(1))
    return (noise, active, busy)


# ---------- BLE advert-rate counter (background) ----------
class BLE:
    def __init__(self):
        self.rate = 0
        self._stop = False
        self.ok = subprocess.call(["which", "hcitool"], stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL) == 0
        if self.ok:
            threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while not self._stop:
            try:
                subprocess.call(["hciconfig", "hci0", "up"],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                p = subprocess.Popen(["timeout", "2", "hcitool", "lescan",
                                      "--duplicates"], stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, text=True)
                n = 0
                for _ln in p.stdout:
                    n += 1
                p.wait()
                self.rate = max(0, n - 1) // 2      # lines over the 2s window
            except Exception:
                self.rate = 0
            time.sleep(0.3)

    def stop(self):
        self._stop = True


def _log(msg):
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        with open(LOG_DIR + "/events.log", "a") as fh:
            fh.write("%s  %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    except Exception:
        pass


def main():
    _make_beep()
    acc = _theme()
    import pygame
    pygame.display.init(); pygame.font.init()
    screen = pygame.display.set_mode((W, H)); pygame.mouse.set_visible(False)
    f_b = pygame.font.SysFont("dejavusansmono", 13, bold=True)
    f = pygame.font.SysFont("dejavusansmono", 10)
    f_big = pygame.font.SysFont("dejavusansmono", 20, bold=True)
    clock = pygame.time.Clock()

    # shared keymap
    sys.path.insert(0, INSTALL)
    try:
        import tr_keymap as KM
        K_OK, K_BACK = KM.OK, KM.BACK
        K_ALARM = {pygame.K_a}
    except Exception:
        K_OK = {pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE}
        K_BACK = {pygame.K_ESCAPE, pygame.K_BACKQUOTE}
        K_ALARM = {pygame.K_a}

    # sensors
    nrf = None
    try:
        nrf = NRF()
        if not nrf.present():
            nrf.close(); nrf = None
    except Exception:
        nrf = None
    iface = _wifi_iface()
    ble = BLE()

    occ = [0.0] * N_CH           # smoothed per-channel occupancy 0..1
    base_noise = None
    prev_surv = None
    status = "LEARN"
    jam_run = 0
    alarm = True
    last_status = None
    t_learn = time.time() + 4.0

    def draw(noise, busy, band, blerate, flashing):
        screen.fill((8, 8, 10))
        col = {"CLEAR": (70, 200, 110), "BUSY": (220, 180, 70),
               "JAM": (235, 60, 60), "LEARN": (120, 160, 220)}.get(status, acc)
        screen.fill(col if flashing else (col[0] // 3, col[1] // 3, col[2] // 3),
                    (0, 0, W, 15))
        screen.blit(f_b.render("JAM WATCH", True, (0, 0, 0)), (5, -1))
        screen.blit(f_b.render(status, True, (0, 0, 0)),
                    (W - 10 - f_b.size(status)[0], -1))
        # spectrum strip (126 ch across the width)
        sx, sy, sw, sh = 6, 22, W - 12, 64
        screen.fill((16, 16, 20), (sx, sy, sw, sh))
        for ch in range(N_CH):
            x = sx + int(ch * (sw - 1) / (N_CH - 1))
            h = int(occ[ch] * sh)
            if h > 0:
                c = (235, 60, 60) if occ[ch] > 0.6 else (
                    (220, 180, 70) if occ[ch] > 0.3 else (70, 160, 110))
                screen.fill(c, (x, sy + sh - h, 2, h))
        # WiFi ch 1/6/11 ticks (nRF ch ~ 2400+ch MHz; wifi1=2412,6=2437,11=2462)
        for wc, mhz in ((1, 12), (6, 37), (11, 62)):
            x = sx + int(mhz * (sw - 1) / (N_CH - 1))
            screen.fill((90, 90, 110), (x, sy + sh, 1, 3))
            screen.blit(f.render(str(wc), True, (120, 120, 140)), (x - 3, sy + sh + 3))
        # readouts
        y = 98
        def line(txt, c=(200, 200, 200)):
            nonlocal y
            screen.blit(f.render(txt, True, c), (8, y)); y += 13
        nz = ("%d dBm" % noise) if noise is not None else "n/a"
        dnz = ""
        if noise is not None and base_noise is not None:
            d = noise - base_noise
            dnz = "  (%+d)" % d
        line("noise floor : %s%s" % (nz, dnz))
        line("wifi busy   : %s" % (("%d%%" % busy) if busy is not None else "n/a"))
        line("band occ    : %d%%  (%s)" % (int(band * 100),
             "nRF24" if nrf else "no nRF24"))
        line("BLE adverts : %s" % (("%d/s" % blerate) if ble.ok else "n/a"))
        if status == "JAM":
            screen.fill((235, 60, 60) if flashing else (90, 20, 20), (0, H - 30, W, 18))
            screen.blit(f_big.render("!! JAMMING ?", True, (255, 255, 255)), (70, H - 32))
        else:
            screen.blit(f.render("OK rebaseline   A alarm:%s   ESC quit"
                                 % ("on" if alarm else "off"),
                                 True, (150, 150, 150)), (6, H - 12))
        pygame.display.flip()

    _log("jamdet start (nrf=%s wifi=%s ble=%s)" % (bool(nrf), iface or "-", ble.ok))
    try:
        frame = 0
        while True:
            frame += 1
            # --- nRF24 sweep ---
            band = 0.0
            if nrf:
                hits = [0] * N_CH
                try:
                    for _ in range(6):
                        nrf.sweep(hits)
                    for ch in range(N_CH):
                        inst = hits[ch] / 6.0
                        occ[ch] = occ[ch] * 0.5 + inst * 0.5
                    band = sum(1 for v in occ if v >= HOT) / float(N_CH)
                except Exception:
                    pass
            # --- wifi survey (instantaneous via delta) ---
            noise = None; busy = None
            if iface:
                s = _wifi_survey(iface)
                if s:
                    noise = s[0]
                    if prev_surv and s[1] is not None and prev_surv[1] is not None:
                        da = s[1] - prev_surv[1]; db = s[2] - prev_surv[2]
                        if da > 0:
                            busy = max(0, min(100, int(100 * db / da)))
                    prev_surv = s
                    if noise is not None:
                        base_noise = noise if base_noise is None else min(base_noise, noise)
            blerate = ble.rate

            # --- classify ---
            if time.time() < t_learn:
                status = "LEARN"
            else:
                jam = False
                if nrf and band >= JAM_BAND:
                    jam = True
                if (noise is not None and base_noise is not None
                        and noise - base_noise >= NOISE_JUMP
                        and (busy is None or busy >= BUSY_HI)):
                    jam = True
                jam_run = jam_run + 1 if jam else 0
                if jam_run >= JAM_HOLD:
                    status = "JAM"
                elif (nrf and band >= HOT * 2) or (busy is not None and busy >= 40) \
                        or (ble.ok and blerate >= BLE_FLOOD):
                    status = "BUSY"
                else:
                    status = "CLEAR"

            # transitions -> log + beep
            if status != last_status:
                if status == "JAM":
                    _log("JAM suspected  band=%d%% noise=%s busy=%s ble=%d" % (
                        int(band * 100), noise, busy, blerate))
                    if alarm:
                        threading.Thread(target=_beep, args=(3,), daemon=True).start()
                elif last_status == "JAM":
                    _log("jam cleared")
                if status == "BUSY" and ble.ok and blerate >= BLE_FLOOD:
                    _log("BLE advert flood  %d/s" % blerate)
                last_status = status

            flashing = (status == "JAM" and frame % 2 == 0) or status != "JAM"
            draw(noise, busy, band, blerate, flashing)

            # input
            for e in pygame.event.get():
                if e.type == pygame.QUIT:
                    raise KeyboardInterrupt
                if e.type != pygame.KEYDOWN:
                    continue
                if e.key in K_BACK:
                    raise KeyboardInterrupt
                elif e.key in K_OK:
                    base_noise = noise; prev_surv = None
                    for i in range(N_CH):
                        occ[i] = 0.0
                    t_learn = time.time() + 3.0
                    jam_run = 0; _log("rebaselined")
                elif e.key in K_ALARM:
                    alarm = not alarm
            clock.tick(6)
    except KeyboardInterrupt:
        pass
    finally:
        try:
            ble.stop()
        except Exception:
            pass
        if nrf:
            nrf.close()
        try:
            pygame.display.quit(); pygame.quit()
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        sys.stderr.write("jamdet: %r\n" % e)
        sys.exit(1)
