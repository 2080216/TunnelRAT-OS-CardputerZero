#!/usr/bin/env python3
"""
Tunnel R.A.T. - LoRa SX1262 driver (CardputerZero LoRa-1262 cap)
Native Linux driver for the hat the M5 cap owns:
  SPI   /dev/spidev0.1  (mode 0, kernel CS = NSS)
  GPIO  gpiochip0  BUSY=22  DIO1=23  power=26 (+ ext_5v_out LED)  reset = power cycle
Built in-process on python3-libgpiod (fast BUSY polling) + python3-spidev.

  tr-lora.py probe                 power on, confirm the SX1262 answers (+ device errors)
  tr-lora.py send <msg> [mhz]      transmit a LoRa packet
  tr-lora.py listen [mhz]          receive packets (RSSI/SNR), Ctrl-C to stop
Defaults: 915 MHz (US), SF7 BW125 CR4/5. Both ends must match. TCXO on if the
module needs it (set TR_LORA_TCXO=0 to force a plain crystal).
"""
import os, sys, time

SPI_BUS, SPI_DEV = 0, 1
GPIOCHIP = "/dev/gpiochip0"
BUSY_LINE = int(os.environ.get("TR_LORA_BUSY", "22"))
DIO1_LINE = int(os.environ.get("TR_LORA_DIO1", "23"))
PWR_LINE = 26
LED_5V = "/sys/class/leds/ext_5v_out/brightness"
USE_TCXO = os.environ.get("TR_LORA_TCXO", "1") == "1"
FREQ_HZ = int(float(os.environ.get("TR_LORA_FREQ", "915.0")) * 1e6)

# SX126x opcodes
C_SETSTANDBY = 0x80
C_SETPACKETTYPE = 0x8A
C_SETRF = 0x86
C_SETPACONFIG = 0x95
C_SETTXPARAMS = 0x8E
C_SETMODPARAMS = 0x8B
C_SETPKTPARAMS = 0x8C
C_SETBUFBASE = 0x8F
C_WRITEBUF = 0x0E
C_READBUF = 0x1E
C_SETDIOIRQ = 0x08
C_GETIRQ = 0x12
C_CLRIRQ = 0x02
C_SETTX = 0x83
C_SETRX = 0x82
C_GETSTATUS = 0xC0
C_GETRXBUFSTATUS = 0x13
C_GETPKTSTATUS = 0x14
C_GETDEVERR = 0x17
C_SETDIO2RF = 0x9D
C_SETDIO3TCXO = 0x97
C_CALIBRATE = 0x89
C_SETREGMODE = 0x96
C_CLRDEVERR = 0x07
C_SETTXCW = 0xD1


class SX1262:
    def __init__(self):
        import spidev, gpiod
        from gpiod.line import Direction, Value
        self.V = Value
        self.spi = spidev.SpiDev()
        self.spi.open(SPI_BUS, SPI_DEV)
        self.spi.max_speed_hz = 2000000
        self.spi.mode = 0
        self.req = gpiod.request_lines(
            GPIOCHIP, consumer="tr-lora",
            config={
                PWR_LINE: gpiod.LineSettings(direction=Direction.OUTPUT, output_value=Value.INACTIVE),
                BUSY_LINE: gpiod.LineSettings(direction=Direction.INPUT),
                DIO1_LINE: gpiod.LineSettings(direction=Direction.INPUT),
            })

    def power(self, on):
        try:
            open(LED_5V, "w").write("1" if on else "0")
        except Exception:
            pass
        self.req.set_value(PWR_LINE, self.V.ACTIVE if on else self.V.INACTIVE)

    def busy(self):
        return self.req.get_value(BUSY_LINE) == self.V.ACTIVE

    def dio1(self):
        return self.req.get_value(DIO1_LINE) == self.V.ACTIVE

    def wait_busy(self, timeout=0.5):
        end = time.time() + timeout
        while self.busy() and time.time() < end:
            time.sleep(0.0002)
        return not self.busy()

    def cmd(self, op, data=None):
        self.wait_busy()
        self.spi.xfer2([op] + list(data or []))

    def cmd_read(self, op, n):
        self.wait_busy()
        return self.spi.xfer2([op] + [0x00] * (n + 1))[1:]

    # --- bring-up ---
    def reset(self):
        self.power(False); time.sleep(0.05)
        self.power(True); time.sleep(0.05)
        self.wait_busy(1.0)

    def get_status(self):
        return self.cmd_read(C_GETSTATUS, 1)[0]

    def dev_errors(self):
        b = self.cmd_read(C_GETDEVERR, 2)   # b = [status, errMSB, errLSB]
        return ((b[1] << 8) | b[2]) & 0x01FF

    def standby(self, rc=True):
        self.cmd(C_SETSTANDBY, [0x00 if rc else 0x01])

    def config_radio(self, freq_hz, sf=7, bw=0x04, cr=0x01):
        self.cmd(C_SETREGMODE, [0x01])                 # DC-DC
        if USE_TCXO:
            # DIO3 -> TCXO 1.8V, 5 ms start
            self.cmd(C_SETDIO3TCXO, [0x02, 0x00, 0x01, 0x40])
            self.cmd(C_CLRDEVERR, [0x00, 0x00])
            self.cmd(C_CALIBRATE, [0x7F])
            time.sleep(0.02); self.wait_busy()
        self.standby(rc=True)
        self.cmd(C_SETPACKETTYPE, [0x01])              # LoRa
        self.cmd(C_SETDIO2RF, [0x01])                  # DIO2 drives the RF switch
        frf = int(freq_hz * (1 << 25) / 32000000)
        self.cmd(C_SETRF, [(frf >> 24) & 0xFF, (frf >> 16) & 0xFF, (frf >> 8) & 0xFF, frf & 0xFF])
        self.cmd(C_SETPACONFIG, [0x04, 0x07, 0x00, 0x01])   # SX1262 +22 dBm
        self.cmd(C_SETTXPARAMS, [0x16, 0x02])               # 22 dBm, ramp 40us
        # SF7, BW125, CR4/5, LDRO off
        ldro = 0x01 if (sf >= 11) else 0x00
        self.cmd(C_SETMODPARAMS, [sf & 0xFF, bw & 0xFF, cr & 0xFF, ldro])
        self.cmd(C_SETBUFBASE, [0x00, 0x00])
        # sync word 0x1424 (private)
        self._wr_reg(0x0740, 0x14); self._wr_reg(0x0741, 0x24)

    def _wr_reg(self, addr, val):
        self.cmd(0x0D, [(addr >> 8) & 0xFF, addr & 0xFF, val])

    def _pkt_params(self, plen):
        # preamble 8, explicit header, len, CRC on, IQ standard
        self.cmd(C_SETPKTPARAMS, [0x00, 0x08, 0x00, plen & 0xFF, 0x01, 0x00])

    def send(self, payload):
        data = payload.encode() if isinstance(payload, str) else payload
        self._pkt_params(len(data))
        self.cmd(C_WRITEBUF, [0x00] + list(data))
        self.cmd(C_SETDIOIRQ, [0x00, 0x01, 0x00, 0x01, 0x00, 0x00, 0x00, 0x00])  # TxDone->DIO1
        self.cmd(C_CLRIRQ, [0xFF, 0xFF])
        self.cmd(C_SETTX, [0x00, 0x00, 0x00])          # no timeout
        end = time.time() + 5
        while time.time() < end:
            if self.dio1():
                irq = self.cmd_read(C_GETIRQ, 2)
                self.cmd(C_CLRIRQ, [0xFF, 0xFF])
                return True
            time.sleep(0.005)
        return False

    def recv_setup(self):
        self._pkt_params(0xFF)
        self.cmd(C_SETDIOIRQ, [0x00, 0x02, 0x00, 0x02, 0x00, 0x00, 0x00, 0x00])  # RxDone->DIO1
        self.cmd(C_CLRIRQ, [0xFF, 0xFF])
        self.cmd(C_SETRX, [0xFF, 0xFF, 0xFF])          # continuous

    def poll_rx(self):
        if not self.dio1():
            return None
        irq = self.cmd_read(C_GETIRQ, 2)
        self.cmd(C_CLRIRQ, [0xFF, 0xFF])
        st = self.cmd_read(C_GETRXBUFSTATUS, 2)
        plen, start = st[0], st[1]
        self.wait_busy()
        data = self.spi.xfer2([C_READBUF, start, 0x00] + [0x00] * plen)[3:]
        ps = self.cmd_read(C_GETPKTSTATUS, 3)
        rssi = -ps[0] / 2.0
        snr = (ps[1] if ps[1] < 128 else ps[1] - 256) / 4.0
        return bytes(data), rssi, snr

    def tx_cw(self, on):
        if on:
            self.req.set_value(PWR_LINE, self.V.ACTIVE)
            self.cmd(C_SETTXCW)
        else:
            self.standby(rc=True)

    def close(self):
        try:
            self.power(False)
        except Exception:
            pass
        try:
            self.req.release()
        except Exception:
            pass
        try:
            self.spi.close()
        except Exception:
            pass



LCAP = "/opt/tunnel-rat/captures/lora"


def gps_fix(timeout=8):
    """read a lat/lon/alt from the cap's GPS UART (same board as LoRa)."""
    import glob
    try:
        import serial
        ser = serial.Serial("/dev/ttyS0", 9600, timeout=1)
        rd = lambda: ser.readline().decode("ascii", "replace")
    except Exception:
        os.system("stty -F /dev/ttyS0 9600 raw -echo 2>/dev/null")
        fh = open("/dev/ttyS0", "r", errors="replace"); rd = fh.readline
    end = time.time() + timeout
    while time.time() < end:
        try:
            ln = rd()
        except Exception:
            continue
        if "GGA" in ln:
            f = ln.split(",")
            if len(f) > 9 and f[6] not in ("", "0") and f[2]:
                def dm(v, h):
                    v = float(v); d = int(v // 100); deg = d + (v - d * 100) / 60.0
                    return -deg if h in ("S", "W") else deg
                return dm(f[2], f[3]), dm(f[4], f[5]), f[9]
    return None


def gpg_enc(msg, pw):
    import subprocess
    r = subprocess.run(["gpg", "--batch", "--yes", "--symmetric", "--cipher-algo", "AES256",
                        "--passphrase", pw, "-o", "-"], input=msg.encode(), capture_output=True)
    return r.stdout


def gpg_dec(data, pw):
    import subprocess
    r = subprocess.run(["gpg", "--batch", "--yes", "--passphrase", pw, "-d"],
                       input=data, capture_output=True)
    return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else None


ERR_BITS = {0: "RC64K_CALIB", 1: "RC13M_CALIB", 2: "PLL_CALIB", 3: "ADC_CALIB",
            4: "IMG_CALIB", 5: "XOSC_START", 6: "PLL_LOCK", 8: "PA_RAMP"}



def _rx_loop(radio, log=None):
    try:
        while True:
            r = radio.poll_rx()
            if r:
                data, rssi, snr = r
                try:
                    txt = data.decode("utf-8")
                except Exception:
                    txt = data.hex()
                line = "[%s] RSSI %.0f dBm SNR %.1f len=%d | %s" % (
                    time.strftime("%H:%M:%S"), rssi, snr, len(data), txt)
                print("  " + line)
                if log:
                    log.write(line + " | " + data.hex() + "\n"); log.flush()
            time.sleep(0.01)
    except KeyboardInterrupt:
        print()


def _lora_chat(radio, pw, freq, sf):
    """AES-encrypted off-grid LoRa chat (gpg symmetric). Type to send; received
    messages print decrypted. Both devices need the same passphrase + freq/SF."""
    import threading, select
    radio.recv_setup()
    print("SECURE LoRa chat up (%.1f MHz SF%d, AES-256). Type a line + Enter to send; Ctrl-C quits.\n" % (freq / 1e6, sf))
    stop = {"v": False}

    def rxer():
        while not stop["v"]:
            r = radio.poll_rx()
            if r:
                data, rssi, snr = r
                txt = gpg_dec(data, pw)
                if txt is not None:
                    print("\r  <- (%.0f dBm) %s\n> " % (rssi, txt.strip()), end="", flush=True)
                radio.recv_setup()
            time.sleep(0.02)
    threading.Thread(target=rxer, daemon=True).start()
    try:
        while True:
            print("> ", end="", flush=True)
            line = sys.stdin.readline()
            if not line:
                break
            line = line.strip()
            if not line:
                continue
            ct = gpg_enc(line, pw)
            if len(ct) > 250:
                print("  (message too long for one LoRa packet - shorten it)"); continue
            radio.send(ct)
            radio.recv_setup()
    except KeyboardInterrupt:
        pass
    stop["v"] = True
    print()


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "probe"
    try:
        import spidev, gpiod  # noqa
    except Exception:
        sys.exit("need python3-spidev + python3-libgpiod:  sudo apt install python3-spidev python3-libgpiod")
    radio = SX1262()
    try:
        radio.reset()
        radio.standby(rc=True)
        time.sleep(0.01)
        status = radio.get_status()
        mode = (status >> 4) & 0x7
        if cmd == "probe":
            radio.config_radio(FREQ_HZ)
            err = radio.dev_errors()
            errs = [n for b, n in ERR_BITS.items() if err & (1 << b)]
            print("SX1262 status=0x%02X (chipmode=%d)  busy=%d dio1=%d" %
                  (status, mode, radio.busy(), radio.dio1()))
            ok = status not in (0x00, 0xFF) and mode in (2, 3, 4, 5, 6)
            print("device errors: 0x%03X %s" % (err, ("[" + ",".join(errs) + "]") if errs else "(none)"))
            if ok and not errs:
                print("<- SX1262 is alive and configured. LoRa send/listen ready.")
            elif "XOSC_START" in errs:
                print("<- XOSC error: module likely has NO TCXO. Re-run with TR_LORA_TCXO=0")
            else:
                print("<- check wiring/BUSY pin (try TR_LORA_BUSY=23 TR_LORA_DIO1=22)")
            return
        freq = FREQ_HZ
        for a in sys.argv[2:]:
            if a.replace(".", "").isdigit() and 100 < float(a) < 2000:
                freq = int(float(a) * 1e6)
        sf = int(os.environ.get("TR_LORA_SF", "7"))
        radio.config_radio(freq, sf=sf)

        if cmd == "send":
            msg = sys.argv[2] if len(sys.argv) > 2 else "Tunnel R.A.T. ping"
            print("TX %.1f MHz: %r" % (freq / 1e6, msg))
            print("sent." if radio.send(msg) else "TX timeout")
        elif cmd == "listen":
            radio.recv_setup()
            print("listening %.1f MHz SF%d - Ctrl-C to stop" % (freq / 1e6, sf))
            _rx_loop(radio)
        elif cmd == "sniff":
            os.makedirs(LCAP, exist_ok=True)
            log = os.path.join(LCAP, time.strftime("sniff-%H%M%S.log"))
            radio.recv_setup()
            print("SNIFFING %.1f MHz SF%d -> %s  (Ctrl-C to stop)" % (freq / 1e6, sf, log))
            _rx_loop(radio, open(log, "a"))
        elif cmd == "scan":
            print("scanning US LoRa channels x SF for activity (2s each)...")
            hits = 0
            for fo in (902.0, 903.0, 904.0, 905.2, 906.0, 915.0, 916.0, 923.0):
                for s_f in (7, 9, 12):
                    radio.config_radio(int(fo * 1e6), sf=s_f)
                    radio.recv_setup()
                    end = time.time() + 2
                    seen = False
                    while time.time() < end:
                        r = radio.poll_rx()
                        if r:
                            seen = True; hits += 1
                            print("  ACTIVE %.1f MHz SF%d  RSSI %.0f  %s" % (fo, s_f, r[1], r[0][:16].hex()))
                        time.sleep(0.01)
            print("done - %d packet(s) seen" % hits)
        elif cmd == "jam":
            secs = 6.0
            for a in sys.argv[2:]:
                if a.replace(".", "").isdigit() and float(a) <= 120:
                    secs = float(a)
            print("JAMMING %.1f MHz (carrier) %.0fs - authorized testing only" % (freq / 1e6, secs))
            radio.tx_cw(True)
            try:
                time.sleep(secs)
            except KeyboardInterrupt:
                pass
            radio.tx_cw(False); print("stopped.")
        elif cmd == "beacon":
            interval = 15
            name = "RAT"
            for a in sys.argv[2:]:
                if a.isdigit():
                    interval = int(a)
                elif not (a.replace(".", "").isdigit()):
                    name = a[:12]
            print("GPS->LoRa beacon '%s' every %ds on %.1f MHz (Ctrl-C stop)" % (name, interval, freq / 1e6))
            try:
                while True:
                    fix = gps_fix(10)
                    if fix:
                        msg = "TR,%s,%.6f,%.6f,%s" % (name, fix[0], fix[1], fix[2] or "")
                        ok = radio.send(msg)
                        print("  [%s] %s  %s" % (time.strftime("%H:%M:%S"), msg, "sent" if ok else "TXfail"))
                    else:
                        print("  [%s] no GPS fix yet" % time.strftime("%H:%M:%S"))
                    time.sleep(interval)
            except KeyboardInterrupt:
                print()
        elif cmd == "track":
            os.makedirs(LCAP, exist_ok=True)
            log = open(os.path.join(LCAP, "track.csv"), "a")
            radio.recv_setup()
            print("tracking LoRa beacons on %.1f MHz (Ctrl-C stop)" % (freq / 1e6))
            try:
                while True:
                    r = radio.poll_rx()
                    if r:
                        data, rssi, snr = r
                        txt = data.decode("utf-8", "replace")
                        if txt.startswith("TR,"):
                            p2 = txt.split(",")
                            print("  %s @ %s,%s  RSSI %.0f SNR %.1f" % (p2[1], p2[2], p2[3], rssi, snr))
                            log.write("%s,%s,%.0f,%.1f\n" % (time.strftime("%F %T"), txt, rssi, snr)); log.flush()
                        else:
                            print("  (non-beacon) RSSI %.0f  %s" % (rssi, txt[:40]))
                    time.sleep(0.01)
            except KeyboardInterrupt:
                print()
        elif cmd == "chat":
            pw = sys.argv[2] if len(sys.argv) > 2 else None
            if not pw:
                try:
                    pw = input("shared passphrase (both devices must match): ").strip()
                except EOFError:
                    pw = ""
            if not pw:
                print("need a passphrase"); return
            _lora_chat(radio, pw, freq, sf)
        else:
            print("usage: probe | send <msg> | listen | sniff | scan | jam [secs] | beacon [sec] [name] | track | chat [pass]")
    finally:
        radio.close()


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        sys.stderr.write("lora: %r\n" % e)
        sys.exit(1)
