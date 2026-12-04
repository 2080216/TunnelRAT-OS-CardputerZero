#!/usr/bin/env python3
"""
Tunnel R.A.T. - CC1101 sub-GHz driver (CardputerZero CC1101-NFC hat)
Direct Linux driver for the hat the M5 cap owns:
  SPI   /dev/spidev0.1  (mode 0, 500 kHz, kernel CS)
  GPIO  /dev/gpiochip0  GDO0=line15  RF_SW0=line14  power=GPIO26 + ext_5v_out LED
  reset software SRES

  tr-cc1101.py probe              power on, open SPI, print VERSION/PARTNUM (0x14/0x00 = OK)
  tr-cc1101.py scan [band]        RSSI sweep across a band (315/433/868/915/<MHzlo-hi>)
  tr-cc1101.py jam <mhz> [secs]   transmit an unmodulated carrier (blocks a frequency)
  tr-cc1101.py off                power the hat down

RX (scan) is safe. jam transmits - authorized testing only, and only legal on
bands/power you're permitted to use.
"""
import os, sys, time, subprocess

SPI_BUS, SPI_DEV = 0, 1            # /dev/spidev0.1
GPIOCHIP = "gpiochip0"
GDO0_LINE, RFSW_LINE, PWR_LINE = 15, 14, 26
LED_5V = "/sys/class/leds/ext_5v_out/brightness"
XTAL = 26_000_000

# --- CC1101 registers / strobes ---
SRES, SRX, STX, SIDLE, SFRX, SFTX, SNOP = 0x30, 0x34, 0x35, 0x36, 0x3A, 0x3B, 0x3D
PARTNUM, VERSION, RSSI, MARCSTATE = 0x30, 0x31, 0x34, 0x35
FREQ2, FREQ1, FREQ0 = 0x0D, 0x0E, 0x0F
WRITE_BURST, READ_SINGLE, READ_BURST = 0x40, 0x80, 0xC0

# base config: OOK/ASK, 433-ready, RX; freq is overwritten per call. (SmartRF-style)
BASE_CFG = {
    0x00: 0x0D,  # IOCFG2
    0x02: 0x0D,  # IOCFG0 -> GDO0 = async serial data (RX) / data in (TX)
    0x03: 0x47,  # FIFOTHR
    0x08: 0x32,  # PKTCTRL0: async serial, no CRC, infinite len
    0x0B: 0x06,  # FSCTRL1
    0x10: 0xC8,  # MDMCFG4: ~58 kHz BW
    0x11: 0x93,  # MDMCFG3: ~4.8 kBaud
    0x12: 0x30,  # MDMCFG2: ASK/OOK, no sync
    0x13: 0x22,  # MDMCFG1
    0x14: 0xF8,  # MDMCFG0
    0x15: 0x15,  # DEVIATN
    0x18: 0x18,  # MCSM0: auto-cal
    0x19: 0x16,  # FOCCFG
    0x1B: 0x43,  # AGCCTRL2
    0x1C: 0x40,  # AGCCTRL1 (hat uses sync 0x12AD for FSK; OOK uses carrier-sense)
    0x1D: 0x91,  # AGCCTRL0
    0x21: 0x56,  # FREND1
    0x22: 0x11,  # FREND0: OOK PA
    0x23: 0xE9,  # FSCAL3
    0x24: 0x2A,  # FSCAL2
    0x25: 0x00,  # FSCAL1
    0x26: 0x1F,  # FSCAL0
    0x2C: 0x81,  # TEST2
    0x2D: 0x35,  # TEST1
    0x2E: 0x09,  # TEST0
}
PATABLE_OOK = [0x00, 0xC0]        # off / full power


class GpioHold:
    """hold gpiochip0 lines at fixed values for the life of the process (gpioset -m signal)."""
    def __init__(self):
        self.p = None

    def set(self, lines):
        """hold lines across libgpiod v1 and v2 (trixie) - whichever blocks wins."""
        self.release()
        pairs = ["%d=%d" % (ln, v) for ln, v in lines.items()]
        templates = [
            ["gpioset", "-m", "signal", GPIOCHIP] + pairs,   # libgpiod v1
            ["gpioset", "--chip", GPIOCHIP] + pairs,         # libgpiod v2 (blocks/holds)
            ["gpioset", GPIOCHIP] + pairs,                   # positional fallback
        ]
        for t in templates:
            try:
                proc = subprocess.Popen(t, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except FileNotFoundError:
                sys.exit("gpioset missing - install:  sudo apt install gpiod")
            time.sleep(0.15)
            if proc.poll() is None:       # still running = holding the lines
                self.p = proc
                return
        # none held (set-and-exit build); power mostly comes from the ext_5v_out LED anyway

    def release(self):
        if self.p:
            self.p.terminate()
            try:
                self.p.wait(1)
            except Exception:
                pass
            self.p = None


def gpioget(line):
    try:
        out = subprocess.run(["gpioget", GPIOCHIP, str(line)], capture_output=True, text=True, timeout=2).stdout.strip()
        return int(out) if out else 0
    except Exception:
        return 0


class CC1101:
    def __init__(self):
        import spidev
        self.spi = spidev.SpiDev()
        self.spi.open(SPI_BUS, SPI_DEV)
        self.spi.max_speed_hz = 500000
        self.spi.mode = 0
        self.gpio = GpioHold()

    def power_on(self):
        # ext_5v_out LED class + GPIO26 high enable the cap's 5V; RF switch to RX (line14=0)
        try:
            open(LED_5V, "w").write("1")
        except Exception:
            pass
        self.gpio.set({PWR_LINE: 1, RFSW_LINE: 0})
        time.sleep(0.15)

    def power_off(self):
        for step in (lambda: self.strobe(SIDLE), self.gpio.release,
                     lambda: open(LED_5V, "w").write("0")):
            try:
                step()
            except Exception:
                pass

    def strobe(self, cmd):
        return self.spi.xfer2([cmd])[0]

    def wr(self, addr, val):
        self.spi.xfer2([addr, val])

    def rd(self, addr):
        return self.spi.xfer2([addr | READ_SINGLE, 0x00])[1]

    def rd_status(self, addr):
        return self.spi.xfer2([addr | READ_BURST, 0x00])[1]

    def reset(self):
        self.strobe(SRES)
        time.sleep(0.01)

    def version(self):
        return self.rd_status(VERSION), self.rd_status(PARTNUM)

    def apply_base(self):
        for a, v in BASE_CFG.items():
            self.wr(a, v)
        self.spi.xfer2([0x3E | WRITE_BURST] + PATABLE_OOK)  # PATABLE

    def set_freq(self, mhz):
        f = int(mhz * 1e6 / (XTAL / 65536.0))
        self.wr(FREQ2, (f >> 16) & 0xFF)
        self.wr(FREQ1, (f >> 8) & 0xFF)
        self.wr(FREQ0, f & 0xFF)

    def rssi_dbm(self):
        raw = self.rd_status(RSSI)
        r = raw - 256 if raw >= 128 else raw
        return r / 2.0 - 74.0

    def rx(self):
        self.strobe(SIDLE); self.strobe(SRX); time.sleep(0.003)

    def measure(self, mhz, dwell=0.01):
        self.set_freq(mhz)
        self.rx()
        time.sleep(dwell)
        return self.rssi_dbm()



def _theme():
    try:
        for ln in open("/opt/tunnel-rat/theme.conf"):
            if ln.startswith("color="):
                r, g, b = [int(x) for x in ln.split("=", 1)[1].split(",")]
                return (r, g, b)
    except Exception:
        pass
    return (235, 60, 60)


def _heat(acc, db, lo=-100, hi=-30):
    t = max(0.0, min(1.0, (db - lo) / (hi - lo)))
    if t < 0.5:
        k = t / 0.5
        return (int(acc[0] * k), int(acc[1] * k), int(acc[2] * k))
    k = (t - 0.5) / 0.5
    return tuple(int(acc[i] + (255 - acc[i]) * k) for i in range(3))


def cmd_spectrum(radio, band):
    """live CC1101 RSSI spectrum + scrolling waterfall on the panel."""
    import os as _os
    _os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
    _os.environ.setdefault("SDL_VIDEODRIVER", "kmsdrm")
    _os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    _os.environ.setdefault("SDL_KMSDRM_DEVICE_INDEX", "1")
    import pygame
    W, H = 320, 170
    acc = _theme()
    pygame.display.init(); pygame.font.init()
    scr = pygame.display.set_mode((W, H))
    pygame.mouse.set_visible(False)
    f9 = pygame.font.SysFont("dejavusansmono", 9)
    clock = pygame.time.Clock()
    presets = [("315", 314.0, 316.0), ("433.92", 433.0, 435.0),
               ("868", 867.0, 869.0), ("915", 914.0, 916.0)]
    bi = {"315": 0, "433": 1, "868": 2, "915": 3}.get(str(band).split(".")[0], 1)
    gain = 30
    STEPS = 80
    TOP, SPEC_H = 14, 58
    WF_Y = TOP + SPEC_H + 2
    wf = pygame.Surface((W, H - WF_Y)); wf.fill((6, 6, 8))
    cols = [-110.0] * W
    running = True
    radio.apply_base()
    while running:
        for e in pygame.event.get():
            if e.type == pygame.QUIT:
                running = False
            elif e.type == pygame.KEYDOWN:
                if e.key in (pygame.K_ESCAPE, pygame.K_BACKQUOTE, pygame.K_q):
                    running = False
                elif e.key in (pygame.K_f, pygame.K_UP):
                    bi = (bi - 1) % len(presets)
                elif e.key in (pygame.K_x, pygame.K_DOWN):
                    bi = (bi + 1) % len(presets)
                elif e.key in (pygame.K_z, pygame.K_LEFT):
                    gain = max(0, gain - 3)
                elif e.key in (pygame.K_c, pygame.K_RIGHT):
                    gain = min(49, gain + 3)
        name, lo, hi = presets[bi]
        raw = []
        for i in range(STEPS):
            fmhz = lo + (hi - lo) * i / (STEPS - 1)
            raw.append(radio.measure(fmhz, dwell=0.004))
        # expand STEPS -> W columns
        cols = [raw[int(x / W * STEPS)] for x in range(W)]
        # waterfall row
        row = pygame.Surface((W, 1))
        for x in range(W):
            row.set_at((x, 0), _heat(acc, cols[x]))
        wf.scroll(0, 1); wf.blit(row, (0, 0))
        # draw
        scr.fill((6, 6, 8))
        pygame.draw.rect(scr, (0, 0, 0), (0, 0, W, TOP))
        pygame.draw.line(scr, acc, (0, TOP - 1), (W, TOP - 1), 1)
        scr.blit(f9.render("CC1101  %s MHz  g%d" % (name, gain), True, acc), (3, 2))
        pk = max(range(W), key=lambda x: cols[x])
        pkf = lo + (pk / W) * (hi - lo)
        scr.blit(f9.render("peak %.3f  %.0fdBm" % (pkf, cols[pk]), True, (235, 235, 235)), (W - 150, 2))
        base = TOP + SPEC_H
        for x in range(W):
            h = int(max(0, min(SPEC_H, (cols[x] + 110) / 80 * SPEC_H)))
            pygame.draw.line(scr, _heat(acc, cols[x]), (x, base), (x, base - h))
        pygame.draw.line(scr, (255, 255, 255), (pk, TOP), (pk, base), 1)
        scr.blit(wf, (0, WF_Y))
        scr.blit(f9.render("F/X band  Z/C gain  Esc quit", True, (150, 150, 150)), (3, H - 11))
        pygame.display.flip()
        clock.tick(30)
    pygame.quit()


CAPDIR = "/opt/tunnel-rat/captures/subghz"


def _gpiod():
    try:
        import gpiod
        from gpiod.line import Edge, Direction, Value
        return gpiod, Edge, Direction, Value
    except Exception:
        sys.exit("python3-libgpiod (v2) missing - install:  sudo apt install python3-libgpiod")


def cmd_capture(radio, freqmhz, name):
    """record an OOK burst as edge timings -> a file (fixed-code devices)."""
    import json
    gpiod, Edge, Direction, Value = _gpiod()
    radio.apply_base()
    radio.set_freq(freqmhz)
    radio.rx()
    req = gpiod.request_lines("/dev/gpiochip0", consumer="cc1101-rx",
                              config={GDO0_LINE: gpiod.LineSettings(edge_detection=Edge.BOTH)})
    print("listening on %.3f MHz - trigger the remote now (8s window)..." % freqmhz)
    stamps = []
    t_end = time.time() + 8
    while time.time() < t_end and len(stamps) < 6000:
        if req.wait_edge_events(0.4):
            for ev in req.read_edge_events():
                stamps.append(ev.timestamp_ns)
    req.release()
    if len(stamps) < 8:
        print("no signal (try the other band, or hold the remote closer)"); return
    durs = [max(1, (stamps[i + 1] - stamps[i]) // 1000) for i in range(len(stamps) - 1)]
    os.makedirs(CAPDIR, exist_ok=True)
    fn = os.path.join(CAPDIR, (name or time.strftime("sig-%H%M%S")) + ".json")
    json.dump({"freq": freqmhz, "durs_us": durs}, open(fn, "w"))
    tot = sum(durs) / 1000.0
    print("captured %d transitions, %.1f ms -> %s" % (len(durs), tot, fn))
    print("replay with:  tr-cc1101.sh replay %s" % os.path.basename(fn).rsplit(".", 1)[0])


def _busy_us(us):
    end = time.perf_counter_ns() + us * 1000
    while time.perf_counter_ns() < end:
        pass


def cmd_replay(radio, name):
    """re-transmit a captured OOK burst (fixed-code only; rolling codes won't work)."""
    import json, glob
    gpiod, Edge, Direction, Value = _gpiod()
    files = sorted(glob.glob(os.path.join(CAPDIR, "*.json")))
    pick = None
    for f in files:
        if name and name in os.path.basename(f):
            pick = f; break
    if pick is None and files:
        pick = files[-1]
    if not pick:
        print("no captures (use 'capture' first)"); return
    d = json.load(open(pick))
    freq, durs = d["freq"], d["durs_us"]
    radio.apply_base()
    radio.set_freq(freq)
    radio.wr(0x08, 0x12)                                   # async serial TX
    radio.gpio.set({PWR_LINE: 1, RFSW_LINE: 1})            # RF switch -> TX
    tx = gpiod.request_lines("/dev/gpiochip0", consumer="cc1101-tx",
                             config={GDO0_LINE: gpiod.LineSettings(direction=Direction.OUTPUT)})
    print("replaying %s (%d edges) on %.3f MHz x3 ..." % (os.path.basename(pick), len(durs), freq))
    for _ in range(3):
        radio.strobe(STX)
        level = 1
        for us in durs:
            tx.set_value(GDO0_LINE, Value.ACTIVE if level else Value.INACTIVE)
            _busy_us(us)
            level ^= 1
        tx.set_value(GDO0_LINE, Value.INACTIVE)
        radio.strobe(SIDLE)
        time.sleep(0.25)
    tx.release()
    print("done.")


def cmd_list(_r, _n):
    import glob
    files = sorted(glob.glob(os.path.join(CAPDIR, "*.json")))
    if not files:
        print("no captures yet"); return
    import json
    for f in files:
        try:
            d = json.load(open(f))
            print("  %s  %.3f MHz  %d edges" % (os.path.basename(f), d["freq"], len(d["durs_us"])))
        except Exception:
            print("  " + os.path.basename(f))


def _band(arg):
    presets = {"315": (314.0, 316.0), "433": (433.0, 435.0),
               "868": (867.0, 869.0), "915": (914.0, 916.0)}
    if arg in presets:
        return presets[arg]
    if arg and "-" in arg:
        lo, hi = arg.split("-", 1)
        return float(lo), float(hi)
    return (433.0, 435.0)


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "probe"
    try:
        import spidev  # noqa
    except Exception:
        sys.exit("python3-spidev missing - install:  sudo apt install python3-spidev")

    radio = CC1101()
    try:
        radio.power_on()
        radio.reset()
        ver, part = radio.version()
        if cmd == "probe":
            ok = (ver in (0x14, 0x04, 0x17))
            print("CC1101 VERSION=0x%02X  PARTNUM=0x%02X  %s" %
                  (ver, part, "<- radio is talking!" if ok else "<- no/wrong response (check power/SPI)"))
            return
        if ver not in (0x14, 0x04, 0x17):
            print("warning: VERSION=0x%02X (expected 0x14) - radio may not be powered; continuing" % ver)
        radio.apply_base()

        if cmd == "scan":
            lo, hi = _band(sys.argv[2] if len(sys.argv) > 2 else "433")
            steps = 64
            print("scanning %.2f-%.2f MHz (RSSI, Ctrl-C to stop)" % (lo, hi))
            try:
                while True:
                    best_f, best = lo, -200
                    line = ""
                    for i in range(steps):
                        f = lo + (hi - lo) * i / (steps - 1)
                        d = radio.measure(f)
                        if d > best:
                            best, best_f = d, f
                        line += "#" if d > -70 else ("." if d > -85 else " ")
                    print("  [%s] peak %.3f MHz %.0f dBm" % (line, best_f, best))
                    time.sleep(0.2)
            except KeyboardInterrupt:
                print()
        elif cmd == "jam":
            mhz = float(sys.argv[2]) if len(sys.argv) > 2 else 433.92
            secs = float(sys.argv[3]) if len(sys.argv) > 3 else 5.0
            radio.set_freq(mhz)
            radio.gpio.set({PWR_LINE: 1, RFSW_LINE: 1})   # RF switch -> TX path
            radio.wr(0x08, 0x12)                            # async TX, continuous
            radio.strobe(STX)
            print("JAMMING %.3f MHz for %.1fs (authorized testing only)..." % (mhz, secs))
            try:
                time.sleep(secs)
            except KeyboardInterrupt:
                pass
            radio.strobe(SIDLE)
            print("stopped.")
        elif cmd == "spectrum":
            cmd_spectrum(radio, sys.argv[2] if len(sys.argv) > 2 else "433")
        elif cmd == "capture":
            fr = float(sys.argv[2]) if len(sys.argv) > 2 else 315.0
            cmd_capture(radio, fr, sys.argv[3] if len(sys.argv) > 3 else "")
        elif cmd == "replay":
            cmd_replay(radio, sys.argv[2] if len(sys.argv) > 2 else "")
        elif cmd == "captures":
            cmd_list(radio, "")
        elif cmd == "off":
            print("powering hat down")
        else:
            print("usage: probe | scan [band] | spectrum [band] | capture <mhz> [name] | replay [name] | captures | jam <mhz> [secs] | off")
    finally:
        radio.power_off()
        try:
            radio.spi.close()
        except Exception:
            pass


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        sys.stderr.write("cc1101: %r\n" % e)
        sys.exit(1)
