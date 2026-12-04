#!/usr/bin/env python3
"""
Tunnel R.A.T. - native NFC on the CC1101+NFC cap's ST25R3916 (CardputerZero).
Clean, scriptable read / write / clone / messaging off the cap - no vendor app,
no USB dongle. Register map ported from ST / Flipper's st25r3916 driver.

Wiring (from the vendor app's log):
  SPI /dev/spidev0.2 mode=1 5MHz (SPI0 kernel CS2=GPIO22)  PWR GPIO26 + ext_5v LED
  node created on demand by dtoverlay spi0-spidev2-gpio22-overlay

  tr-nfccap.py probe            power cap + confirm the ST25R3916 answers
  tr-nfccap.py poll [secs]      field on, read the first tag's UID + SAK + type
"""
import os, sys, time, subprocess

SPI_BUS, SPI_DEV = 0, 2
SPI_NODE = "/dev/spidev%d.%d" % (SPI_BUS, SPI_DEV)
SPI_MODE, SPI_HZ = 1, 5000000
PWR_LINE = 26
LED_5V = "/sys/class/leds/ext_5v_out/brightness"
GPIOCHIP = "/dev/gpiochip0"
OVERLAY_DIR = "/boot/firmware/overlays"
OVERLAY = "spi0-spidev2-gpio22-overlay"

WRITE, READ, FIFO_LOAD, FIFO_READ = 0x00, 0x40, 0x80, 0x9F

# registers (ST25R3916)
R_IO_CONF1, R_IO_CONF2, R_OP_CONTROL, R_MODE, R_BIT_RATE = 0x00, 0x01, 0x02, 0x03, 0x04
R_ISO14443A, R_AUX = 0x05, 0x0A
R_RX_CONF1, R_RX_CONF2, R_RX_CONF3, R_RX_CONF4 = 0x0B, 0x0C, 0x0D, 0x0E
R_MASK_RX_TIMER, R_NRT1, R_NRT2, R_EMV, R_GPT1, R_GPT2 = 0x0F, 0x10, 0x11, 0x12, 0x13, 0x14
R_IRQ_MASK_MAIN = 0x16
R_IRQ_MAIN, R_IRQ_TIMER, R_IRQ_ERR, R_IRQ_TGT = 0x1A, 0x1B, 0x1C, 0x1D
R_FIFO_STATUS1, R_FIFO_STATUS2, R_COLLISION = 0x1E, 0x1F, 0x20
R_NUM_TX1, R_NUM_TX2, R_AUX_DISPLAY, R_IC_IDENTITY = 0x22, 0x23, 0x31, 0x3F
# direct commands
C_SET_DEFAULT, C_STOP, C_CLEAR_FIFO = 0xC1, 0xC2, 0xDB
C_TX_CRC, C_TX_NOCRC, C_TX_REQA, C_TX_WUPA = 0xC4, 0xC5, 0xC6, 0xC7
C_RESET_RXGAIN, C_ADJUST_REG, C_MEASURE_VDD = 0xD5, 0xD6, 0xDF
# main IRQ bits
I_OSC, I_WL, I_RXS, I_RXE, I_TXE, I_COL = 0x80, 0x40, 0x20, 0x10, 0x08, 0x04
# NFC-A anticollision
SEL_CL = (0x93, 0x95, 0x97)
CT = 0x88


def _ensure_node():
    if os.path.exists(SPI_NODE):
        return True
    try:
        subprocess.run(["dtoverlay", "-d", OVERLAY_DIR, OVERLAY],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=6)
    except Exception:
        pass
    for _ in range(20):
        if os.path.exists(SPI_NODE):
            return True
        time.sleep(0.1)
    return os.path.exists(SPI_NODE)


class ST25R3916:
    def __init__(self):
        import spidev
        self.gpreq = None
        try:
            open(LED_5V, "w").write("255")
        except Exception:
            pass
        try:
            import gpiod
            from gpiod.line import Direction, Value
            self.gpreq = gpiod.request_lines(GPIOCHIP, consumer="tr-nfccap", config={
                PWR_LINE: gpiod.LineSettings(direction=Direction.OUTPUT, output_value=Value.ACTIVE)})
        except Exception:
            self.gpreq = None
        time.sleep(0.15)
        if not _ensure_node():
            raise RuntimeError("%s missing; overlay '%s' did not create it" % (SPI_NODE, OVERLAY))
        self.spi = spidev.SpiDev()
        self.spi.open(SPI_BUS, SPI_DEV)
        self.spi.max_speed_hz = SPI_HZ
        self.spi.mode = SPI_MODE

    # --- low level ---------------------------------------------------------
    def cmd(self, c):            self.spi.xfer2([c])
    def rd(self, reg):           return self.spi.xfer2([READ | (reg & 0x3F), 0x00])[1]
    def wr(self, reg, val):      self.spi.xfer2([WRITE | (reg & 0x3F), val & 0xFF])
    def fifo_write(self, data):  self.spi.xfer2([FIFO_LOAD] + list(data))
    def fifo_read(self, n):      return self.spi.xfer2([FIFO_READ] + [0x00] * n)[1:] if n else []
    def wr_b(self, reg, val):    self.spi.xfer2([0xFB, WRITE | (reg & 0x3F), val & 0xFF])  # space-B write

    def measure_amplitude(self):
        self.cmd(0xD3)              # CMD_MEASURE_AMPLITUDE
        time.sleep(0.0015)
        a = self.rd(0x25)           # AD_RESULT
        if a == 0:
            a = self.rd(0x36)       # AMPLITUDE_MEASURE_RESULT (fallback)
        return a

    def measure_amplitude_avg(self, n=6):
        """Median-ish average of n measurements: drop the high+low outlier, mean the rest.
        The single-shot reading jitters ~2-3 counts, which is the same size as a tag's
        loading, so averaging is what makes the hunter track distance instead of noise."""
        vals = sorted(self.measure_amplitude() for _ in range(n))
        mid = vals[1:-1] if n >= 4 else vals
        return sum(mid) / len(mid)

    def irqs(self):
        # burst-read the 4 interrupt status regs (reading clears them)
        return self.spi.xfer2([READ | R_IRQ_MAIN, 0, 0, 0, 0])[1:]

    def wait_irq(self, mask, timeout):
        acc = 0
        t0 = time.time()
        while time.time() - t0 < timeout:
            m = self.irqs()[0]
            acc |= m
            if acc & mask:
                return acc
            time.sleep(0.0003)
        return acc

    # --- NFC-A reader ------------------------------------------------------
    def field_on(self):
        self.cmd(C_SET_DEFAULT); time.sleep(0.005)
        self.wr_b(0x04, 0x10)                # space-B: overheat-protection errata (3916 non-B)
        self.wr(R_IO_CONF2, 0x3C)            # MISO pulls + aat_en + sup3V=0 (cap VDD = +5V)
        self.wr(R_OP_CONTROL, 0x80)          # en=1 -> oscillator on
        time.sleep(0.01)                     # osc settle
        self.wr(R_MODE, 0x08)                # om=0001 ISO14443A initiator, targ=0
        self.wr(R_BIT_RATE, 0x00)            # 106 kbps tx + rx
        self.wr(R_ISO14443A, 0x00)
        self.cmd(C_RESET_RXGAIN)
        self.irqs()                          # clear
        self.wr(R_OP_CONTROL, 0x80 | 0x40 | 0x08)   # en | rx_en | tx_en -> field ON
        time.sleep(0.003)
        self.cmd(C_ADJUST_REG); time.sleep(0.005)   # adjust regulators UNDER field load
        time.sleep(0.004)                    # guard time

    def field_off(self):
        try:
            self.wr(R_OP_CONTROL, 0x00)
        except Exception:
            pass

    def transceive(self, data=None, direct=None, with_crc=False, rxmax=32, timeout=0.02):
        self.cmd(C_STOP)
        self.cmd(C_CLEAR_FIFO)
        self.irqs()
        if direct is not None:
            self.cmd(direct)
        else:
            self.fifo_write(data)
            nbits = len(data) * 8
            self.wr(R_NUM_TX1, (nbits >> 8) & 0xFF)
            self.wr(R_NUM_TX2, nbits & 0xFF)
            self.cmd(C_TX_CRC if with_crc else C_TX_NOCRC)
        got = self.wait_irq(I_RXE, timeout)
        if not (got & I_RXE):
            return None
        n = self.rd(R_FIFO_STATUS1)
        n = min(n, rxmax)
        if n == 0:
            return None
        return self.fifo_read(n)

    def poll_once(self):
        """one NFC-A poll -> dict(uid, sak, atqa) or None."""
        atqa = self.transceive(direct=C_TX_REQA, rxmax=2, timeout=0.01)
        if not atqa:
            return None
        uid = []
        for lvl in range(3):
            sel = SEL_CL[lvl]
            resp = self.transceive(data=[sel, 0x20], with_crc=False, rxmax=5, timeout=0.01)
            if not resp or len(resp) < 5:
                break
            cl, bcc = resp[:4], resp[4]
            sak = self.transceive(data=[sel, 0x70] + cl + [bcc], with_crc=True, rxmax=3, timeout=0.01)
            if cl[0] == CT:                  # cascade tag -> 3 UID bytes here, continue
                uid += cl[1:4]
                continue
            uid += cl[:4]
            return {"uid": uid, "sak": (sak[0] if sak else None), "atqa": atqa}
        return {"uid": uid, "sak": None, "atqa": atqa} if uid else None


def _play_cmd():
    """Return a command list that plays raw s16le mono 22050Hz from stdin.
    The tool runs as root (sudo) for SPI access, but root has no PipeWire
    session - the speaker belongs to the login user's PipeWire. So we drop
    back to that user and use paplay/pw-play, which also follows the active
    sink (Bluetooth included). Probe candidates with a silence buffer and
    cache the first that opens."""
    import os, struct
    user = os.environ.get("SUDO_USER") or "pi"
    uid  = os.environ.get("SUDO_UID") or "1000"
    rt   = "/run/user/%s" % uid
    pre  = ["sudo", "-u", user, "env",
            "XDG_RUNTIME_DIR=%s" % rt,
            "PULSE_RUNTIME_PATH=%s/pulse" % rt]
    cands = [
        pre + ["paplay", "--raw", "--format=s16le", "--rate=22050", "--channels=1", "--latency-msec=60"],
        pre + ["pw-play", "--rate=22050", "--channels=1", "--format=s16", "--latency=60ms", "-"],
        ["aplay", "-q", "-f", "S16_LE", "-r", "22050", "-c", "1",
         "--buffer-time=120000", "--period-time=20000", "-D", "default"],
    ]
    silence = struct.pack("<h", 0) * 256
    for cmd in cands:
        try:
            r = subprocess.run(cmd, input=silence, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=3)
            if r.returncode == 0:
                return cmd
        except Exception:
            pass
    return cands[0]


class Geiger:
    """Background geiger engine: set .intensity in 0..1 -> clicks stream faster + higher.
    Uses ONE persistent player process (paplay/pw-play/aplay reading raw s16le mono PCM
    from stdin) instead of spawning a process per click. The player blocking on a full
    buffer paces the stream to real time, so the click RATE tracks intensity live - the
    per-click spawn latency that pinned the rate at ~0.6s is gone."""
    SR = 22050
    def __init__(self, cmd):
        import threading
        self.cmd = cmd
        self.intensity = 0.0
        self.run = True
        self.proc = None
        try:
            self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE,
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            self.proc = None
        threading.Thread(target=self._loop, daemon=True).start()

    def _sil(self, secs):
        return b"\x00\x00" * max(0, int(self.SR * secs))

    def _click_buf(self, pitch, ms=16, vol=0.85):
        import math, struct
        n = int(self.SR * ms / 1000)
        return b"".join(struct.pack("<h", int(vol * 13000 * math.sin(2 * math.pi * pitch * i / self.SR) * (1.0 - i / n)))
                        for i in range(n))

    def _loop(self):
        if not (self.proc and self.proc.stdin):
            return
        TICK = 0.03                       # re-read intensity every ~30ms -> low reaction lag
        acc = 0.0                         # seconds since last click
        try:
            while self.run:
                r = self.intensity
                if r <= 0.02:
                    buf = self._sil(TICK); acc = 0.0              # idle: keep stream warm, no clicks
                else:
                    period = max(0.05, 0.55 - 0.5 * r)            # closer -> faster
                    if acc >= period:
                        click = self._click_buf(700 + int(1900 * r))  # closer -> higher
                        pad = TICK - len(click) / 2 / self.SR
                        buf = click + (self._sil(pad) if pad > 0 else b"")
                        acc = 0.0
                    else:
                        buf = self._sil(TICK); acc += TICK
                self.proc.stdin.write(buf)
                self.proc.stdin.flush()                           # player blocks when full => realtime pacing
        except Exception:
            pass

    def stop(self):
        self.run = False
        try:
            if self.proc:
                self.proc.stdin.close(); self.proc.terminate()
        except Exception:
            pass


def tag_kind(sak):
    if sak is None:
        return "?"
    if sak & 0x20:
        return "ISO14443-4 (DESFire/Type4)"
    if sak & 0x08:
        return "MIFARE Classic"
    if sak == 0x00:
        return "NTAG / Ultralight (Type 2)"
    return "unknown (SAK 0x%02X)" % sak


# ---- NFC-A Type 2 (NTAG / MIFARE Ultralight) read / write + NDEF text ----
def t2_read(nfc, page):
    """READ (0x30): returns 16 bytes (pages page..page+3) or None."""
    r = nfc.transceive(data=[0x30, page & 0xFF], with_crc=True, rxmax=18, timeout=0.02)
    if not r or len(r) < 16:
        return None
    return r[:16]


def t2_write(nfc, page, four):
    """WRITE (0xA2) one 4-byte page. True on ACK (0x0A)."""
    four = (list(four) + [0, 0, 0, 0])[:4]
    r = nfc.transceive(data=[0xA2, page & 0xFF] + four, with_crc=True, rxmax=2, timeout=0.03)
    if r is None:
        return False
    return (r[0] & 0x0F) == 0x0A if r else True


def t2_dump(nfc, pages=40):
    mem, p = [], 0
    while p < pages:
        blk = t2_read(nfc, p)
        if not blk:
            break
        mem += blk; p += 4
    return mem


def ndef_find(mem):
    """Find the NDEF-message TLV (0x03) value in the Type-2 data area (from page 4)."""
    i, n = 16, len(mem)
    while i < n:
        t = mem[i]
        if t == 0x00:
            i += 1; continue
        if t == 0xFE or i + 1 >= n:
            break
        ln = mem[i + 1]
        if ln == 0xFF:
            if i + 3 >= n:
                break
            ln = (mem[i + 2] << 8) | mem[i + 3]; val = i + 4
        else:
            val = i + 2
        if t == 0x03:
            return mem[val:val + ln]
        i = val + ln
    return None


def ndef_texts(msg):
    """Extract text (and URI) record payloads from an NDEF message byte list."""
    out, i, n = [], 0, len(msg)
    while i < n:
        hdr = msg[i]; i += 1
        if i >= n:
            break
        tnf, sr, il = hdr & 0x07, hdr & 0x10, hdr & 0x08
        tlen = msg[i]; i += 1
        if sr:
            plen = msg[i]; i += 1
        else:
            plen = (msg[i] << 24) | (msg[i+1] << 16) | (msg[i+2] << 8) | msg[i+3]; i += 4
        idlen = 0
        if il:
            idlen = msg[i]; i += 1
        rtype = msg[i:i + tlen]; i += tlen + idlen
        payload = msg[i:i + plen]; i += plen
        if tnf == 0x01 and rtype == [0x54]:
            status = payload[0] if payload else 0
            out.append(bytes(payload[1 + (status & 0x3F):]).decode("utf-8", "replace"))
        elif tnf == 0x01 and rtype == [0x55]:
            out.append("(uri) " + bytes(payload[1:]).decode("utf-8", "replace"))
        if hdr & 0x40:          # ME: message end
            break
    return out


def ndef_build_text(text):
    """Full Type-2 TLV bytes for one UTF-8 'en' text record, padded to 4-byte pages."""
    data = list(text.encode("utf-8"))
    payload = [0x02] + list(b"en") + data          # status byte: UTF-8 + lang-len 2
    rec = [0xD1, 0x01, len(payload) & 0xFF, 0x54] + payload
    tlv = [0x03, len(rec)] + rec + [0xFE]
    while len(tlv) % 4:
        tlv.append(0x00)
    return tlv


def _wait_tag(nfc, tries=20):
    for _ in range(tries):
        r = nfc.poll_once()
        if r and r["uid"]:
            return r
        time.sleep(0.1)
    return None


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "probe"
    try:
        import spidev  # noqa
    except Exception:
        sys.exit("need python3-spidev")
    if not _ensure_node() and not os.path.exists(SPI_NODE):
        pass  # ST25R3916.__init__ will try the overlay too
    try:
        nfc = ST25R3916()
    except Exception as e:
        sys.exit("cap NFC init failed: %s" % e)
    try:
        if cmd == "probe":
            nfc.cmd(C_SET_DEFAULT); time.sleep(0.005)
            ident = nfc.rd(R_IC_IDENTITY)
            ic_type, rev = (ident >> 3) & 0x1F, ident & 0x07
            print("ST25R3916 IC_IDENTITY=0x%02X (ic_type=0x%02X rev=%d)" % (ident, ic_type, rev))
            print("<- cap NFC chip is alive on %s!" % SPI_NODE if ic_type == 0x05 else
                  "<- unexpected identity - reseat the cap")
            return
        if cmd == "poll":
            secs = float(sys.argv[2]) if len(sys.argv) > 2 else 15.0
            nfc.field_on()
            print("NFC-A field on - present a tag (%.0fs, Ctrl-C to stop)" % secs)
            seen = None
            t0 = time.time()
            try:
                while time.time() - t0 < secs:
                    r = nfc.poll_once()
                    if r and r["uid"]:
                        uid = "".join("%02X" % b for b in r["uid"])
                        if uid != seen:
                            seen = uid
                            atqa = "".join("%02X" % b for b in r["atqa"])
                            print("  UID %s  SAK 0x%02X  ATQA %s  -> %s"
                                  % (uid, r["sak"] or 0, atqa, tag_kind(r["sak"])))
                    else:
                        seen = None
                    time.sleep(0.1)
            except KeyboardInterrupt:
                pass
            nfc.field_off()
            print("stopped.")
            return
        if cmd == "hunt":
            play_cmd = _play_cmd()
            geiger = Geiger(play_cmd)
            player = next((a for a in play_cmd if a in ("paplay", "pw-play", "aplay")), "aplay")
            nfc.field_on()
            # Calibrate the UNLOADED baseline. A tag can only pull amplitude DOWN (it loads
            # the antenna), never push it above the bare-reader level - so baseline is the
            # PEAK, and we only ever track it upward (plus an ultra-slow thermal relax).
            # That is what stops the old bug where holding a tag dragged the baseline down
            # and inverted the detector.
            cal = [nfc.measure_amplitude_avg() for _ in range(24)]
            baseline = max(cal)
            noise = max(1.5, max(cal) - min(cal))     # measurement jitter span
            deadband = noise + 1.0                     # ignore wobble below this
            maxload = 4.0                              # auto-gain: closest approach -> full speed
            print("NFC TAG HUNTER  (baseline=%.0f  noise=%.1f  audio=%s)" % (baseline, noise, player))
            print("sweep the cap over tags - clicks speed up and rise in pitch as you close in. Ctrl-C to stop.")
            try:
                while True:
                    amp = nfc.measure_amplitude_avg()
                    if amp > baseline:                 # unloaded level can only be the peak
                        baseline = amp                 # track up instantly
                    else:
                        baseline = baseline * 0.9997 + amp * 0.0003   # ultra-slow thermal relax only
                    load = baseline - amp              # >= 0 : how hard the antenna is loaded
                    if load > maxload:
                        maxload = load                 # remember the strongest coupling seen
                    else:
                        maxload = max(maxload * 0.999, 4.0)           # relax the gain slowly
                    usable = max(maxload - deadband, 3.0)
                    prox = (load - deadband) / usable  # closest approach maps to 1.0
                    prox = 0.0 if prox < 0 else (1.0 if prox > 1 else prox)
                    geiger.intensity = prox
                    bar = "#" * int(prox * 28)
                    sys.stdout.write("\r amp=%5.1f  load=%4.1f  [%-28s] %s " %
                                     (amp, load, bar, "** TAG **" if prox > 0.6 else "         "))
                    sys.stdout.flush()
                    time.sleep(0.02)
            except KeyboardInterrupt:
                print()
            geiger.stop()
            nfc.field_off()
            print("stopped.")
            return
        if cmd == "diag":
            nfc.field_on()
            print("OP_CONTROL=0x%02X AUX_DISPLAY=0x%02X IO_CONF2=0x%02X MODE=0x%02X"
                  % (nfc.rd(R_OP_CONTROL), nfc.rd(R_AUX_DISPLAY), nfc.rd(R_IO_CONF2), nfc.rd(R_MODE)))
            print("present a tag, then watch REQA attempts:")
            for i in range(8):
                nfc.cmd(C_STOP); nfc.cmd(C_CLEAR_FIFO); nfc.irqs()
                nfc.cmd(C_TX_REQA)
                a = [0, 0, 0, 0]
                t0 = time.time()
                while time.time() - t0 < 0.02:
                    m = nfc.irqs()
                    for k in range(4):
                        a[k] |= m[k]
                    if a[0] & I_RXE:
                        break
                    time.sleep(0.0003)
                n = nfc.rd(R_FIFO_STATUS1)
                data = nfc.fifo_read(min(n, 8)) if n else []
                print("  REQA #%d  MAIN=0x%02X TIMER=0x%02X ERR=0x%02X  FIFO=%d ATQA=%s"
                      % (i, a[0], a[1], a[2], n, "".join("%02X" % b for b in data) or "-"))
                time.sleep(0.25)
            nfc.field_off()
            return
        if cmd == "read":
            nfc.field_on()
            r = _wait_tag(nfc)
            if not r:
                print("no tag"); return
            print("tag %s  %s" % ("".join("%02X" % b for b in r["uid"]), tag_kind(r["sak"])))
            if r["sak"] not in (0x00, None):
                print("read/write supports NTAG / Ultralight (Type 2) tags only"); return
            mem = t2_dump(nfc)
            if not mem:
                print("could not read tag memory (move it flat on the cap, try again)"); return
            msg = ndef_find(mem)
            if msg is None:
                print("no NDEF message stored on this tag")
            else:
                texts = ndef_texts(msg)
                if texts:
                    for t in texts:
                        print("MSG: %s" % t)
                else:
                    print("NDEF present but no text record (%d bytes)" % len(msg))
            return
        if cmd == "write":
            text = sys.argv[2] if len(sys.argv) > 2 else ""
            if not text:
                print('usage: write "your message"'); return
            tlv = ndef_build_text(text)
            if len(tlv) > 144:
                print("message too long (%d bytes; NTAG213 holds ~144)" % len(tlv)); return
            nfc.field_on()
            r = _wait_tag(nfc)
            if not r:
                print("no tag"); return
            if r["sak"] not in (0x00, None):
                print("write supports NTAG / Ultralight (Type 2) tags only"); return
            page, ok = 4, True
            for off in range(0, len(tlv), 4):
                if not t2_write(nfc, page, tlv[off:off + 4]):
                    ok = False; print("write failed at page %d" % page); break
                page += 1; time.sleep(0.004)
            print("wrote %d bytes / %d pages - %s" % (len(tlv), (len(tlv) + 3) // 4,
                                                      "OK" if ok else "FAILED"))
            if ok:
                print('read it back:  sudo %s read' % os.path.basename(sys.argv[0]))
            return
        print("usage: probe | poll [secs] | read | write \"msg\" | hunt | diag")
    finally:
        try:
            nfc.field_off()
        except Exception:
            pass
        try:
            nfc.spi.close()
        except Exception:
            pass
        try:
            if nfc.gpreq is not None:
                nfc.gpreq.release()
        except Exception:
            pass
        try:
            open(LED_5V, "w").write("0")
        except Exception:
            pass


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        sys.stderr.write("nfccap: %r\n" % e)
        sys.exit(1)
