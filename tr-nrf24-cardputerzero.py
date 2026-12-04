#!/usr/bin/env python3
"""
Tunnel R.A.T. - nRF24L01+ 2.4 GHz  (CardputerZero, external nRF24 PA/LNA module)

Shares the hardware SPI0 bus with the caps on /dev/spidev0.1 (SPI0 CE1 = GPIO7).
USE WITH NO CAP ATTACHED - the nRF and the CC1101 / LoRa / GPS caps share this exact
bus and chip-select, so only one may be plugged in at a time. The kernel SPI core
serialises nRF transfers with the LCD panel (SPI0 CE0), so the screen keeps working.

Wiring (nRF24 8-pin module -> CardputerZero header, using the G-labels on the case):
  VCC -> 3V3        GND -> GND
  SCK -> G11 (CLK)  MOSI -> G10 (MO)  MISO -> G9 (MI)  CSN -> G7 (CS1)
  CE  -> 3V3 (tie high)              IRQ -> leave open
Optional pulsed CE: wire CE -> G22 and run with TR_NRF_CE=22.
Overridable env: TR_NRF_BUS TR_NRF_CS TR_NRF_CE TR_NRF_CHIP

  tr-nrf24.py probe             confirm the module answers (register write/readback)
  tr-nrf24.py scan              2.4 GHz channel activity map (RPD carrier detect)
  tr-nrf24.py sniff [ch]        promiscuous nRF packet capture
  tr-nrf24.py mousejack         hunt for nRF24 wireless keyboards/mice
  tr-nrf24.py jam [ch] [secs]   constant-carrier jam on a channel (authorized only)
"""
import os, sys, time

SPI_BUS = int(os.environ.get("TR_NRF_BUS", "0"))
SPI_DEV = int(os.environ.get("TR_NRF_CS",  "1"))
CE_LINE = int(os.environ.get("TR_NRF_CE",  "-1"))   # -1 = CE tied high to 3V3 (no GPIO)
GPIOCHIP = os.environ.get("TR_NRF_CHIP", "/dev/gpiochip0")

# registers
CONFIG, EN_AA, EN_RXADDR, SETUP_AW, SETUP_RETR = 0x00, 0x01, 0x02, 0x03, 0x04
RF_CH, RF_SETUP, STATUS, RPD = 0x05, 0x06, 0x07, 0x09
RX_ADDR_P0, TX_ADDR, RX_PW_P0, FIFO_STATUS = 0x0A, 0x10, 0x11, 0x17
DYNPD, FEATURE = 0x1C, 0x1D
# commands
R_RX_PAYLOAD, W_TX_PAYLOAD = 0x61, 0xA0
FLUSH_TX, FLUSH_RX, R_RX_PL_WID, NOP = 0xE1, 0xE2, 0x60, 0xFF


class NRF24:
    def __init__(self):
        import spidev
        self.spi = spidev.SpiDev()
        self.spi.open(SPI_BUS, SPI_DEV)
        self.spi.max_speed_hz = 4000000
        self.spi.mode = 0
        self.req = None
        self._A = self._I = None
        if CE_LINE >= 0:
            import gpiod
            from gpiod.line import Direction, Value
            self._A, self._I = Value.ACTIVE, Value.INACTIVE
            self.req = gpiod.request_lines(GPIOCHIP, consumer="tr-nrf24", config={
                CE_LINE: gpiod.LineSettings(direction=Direction.OUTPUT, output_value=Value.ACTIVE)})

    def ce(self, on):
        if self.req is not None:
            self.req.set_value(CE_LINE, self._A if on else self._I)
        # else: CE is hard-wired high -> always enabled

    def wr(self, reg, val):        self.spi.xfer2([0x20 | reg, val & 0xFF])
    def wr_multi(self, reg, data): self.spi.xfer2([0x20 | reg] + list(data))
    def rd(self, reg):             return self.spi.xfer2([reg & 0x1F, 0xFF])[1]
    def rd_multi(self, reg, n):    return self.spi.xfer2([reg & 0x1F] + [0xFF] * n)[1:]
    def strobe(self, c):           return self.spi.xfer2([c])[0]
    def read_payload(self, n):     return self.spi.xfer2([R_RX_PAYLOAD] + [0xFF] * n)[1:]  # full cmd, no mask

    def power_up(self, prx=True, crc=True):
        cfg = 0x02 | (0x01 if prx else 0x00) | (0x08 if crc else 0x00)
        self.wr(CONFIG, cfg)
        time.sleep(0.005)

    def close(self):
        try:
            if self.req is not None:
                self.req.release()
        except Exception:
            pass
        try:
            self.spi.close()
        except Exception:
            pass


SIGJAM_SHEET = "/opt/tunnel-rat/tr-sigjam-cardputerzero.jpg"
SIGJAM_FW, SIGJAM_FH, SIGJAM_COLS, SIGJAM_N = 320, 170, 12, 96


def _theme():
    try:
        for ln in open("/opt/tunnel-rat/theme.conf"):
            if ln.startswith("color="):
                r, g, b = [int(x) for x in ln.split("=", 1)[1].split(",")]
                return (r, g, b)
    except Exception:
        pass
    return (235, 60, 60)


def _jam_panel(ch, secs):
    """Full-panel rat-tesla jam animation + live telemetry. Returns False if no panel."""
    if not os.path.exists(SIGJAM_SHEET):
        return False
    os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
    os.environ.setdefault("SDL_VIDEODRIVER", "kmsdrm")
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    os.environ.setdefault("SDL_KMSDRM_DEVICE_INDEX", "1")
    try:
        import pygame
        pygame.display.init(); pygame.font.init()
        scr = pygame.display.set_mode((320, 170))
    except Exception:
        return False
    try:
        pygame.mouse.set_visible(False)
        acc = _theme()
        sheet = pygame.image.load(SIGJAM_SHEET).convert()
        frames = []
        for i in range(SIGJAM_N):
            x = (i % SIGJAM_COLS) * SIGJAM_FW
            y = (i // SIGJAM_COLS) * SIGJAM_FH
            frames.append(sheet.subsurface((x, y, SIGJAM_FW, SIGJAM_FH)))
        big = pygame.font.SysFont("dejavusansmono", 30, bold=True)
        med = pygame.font.SysFont("dejavusansmono", 15, bold=True)
        sml = pygame.font.SysFont("dejavusansmono", 11)
        mhz = 2400 + ch
        clock = pygame.time.Clock()
        start = time.time()
        fi = 0
        while True:
            now = time.time()
            rem = secs - (now - start)
            if rem <= 0:
                break
            for e in pygame.event.get():
                if e.type == pygame.QUIT:
                    return True
                if e.type == pygame.KEYDOWN and e.key in (pygame.K_ESCAPE, pygame.K_BACKQUOTE, pygame.K_q):
                    return True
            scr.blit(frames[fi % SIGJAM_N], (0, 0)); fi += 1
            puls = 120 + int(135 * abs(((now * 2) % 2) - 1))
            hdr = pygame.Surface((320, 20), pygame.SRCALPHA); hdr.fill((0, 0, 0, 150)); scr.blit(hdr, (0, 0))
            scr.blit(med.render(">> JAMMING 2.4GHz", True, (255, puls // 3, puls // 3)), (4, 2))
            scr.blit(sml.render("CH%d  %d MHz" % (ch, mhz), True, (235, 235, 235)), (212, 4))
            ft = pygame.Surface((320, 30), pygame.SRCALPHA); ft.fill((0, 0, 0, 150)); scr.blit(ft, (0, 140))
            scr.blit(big.render("%4.1fs" % rem, True, acc), (4, 138))
            scr.blit(sml.render("Esc = stop", True, (180, 180, 180)), (250, 154))
            pygame.draw.rect(scr, (255, puls // 2, puls // 2), (0, 0, 320, 170), 2)
            pygame.display.flip()
            clock.tick(12)
        return True
    finally:
        try:
            pygame.quit()
        except Exception:
            pass


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "probe"
    try:
        import spidev  # noqa
    except Exception:
        sys.exit("need python3-spidev")
    node = "/dev/spidev%d.%d" % (SPI_BUS, SPI_DEV)
    if not os.path.exists(node):
        sys.exit("%s missing - SPI0 should already be on (dtparam=spi=on); check config.txt" % node)
    try:
        nrf = NRF24()
    except Exception as e:
        sys.exit("open %s failed: %r  (a cap may be using this bus - detach it)" % (node, e))
    try:
        if cmd == "probe":
            nrf.power_up(prx=True, crc=True)
            nrf.wr(RF_CH, 0x4C)
            nrf.wr_multi(TX_ADDR, [0xE7, 0xC2, 0xA3, 0xB1, 0xD5])
            ch = nrf.rd(RF_CH)
            addr = nrf.rd_multi(TX_ADDR, 5)
            ok = (ch == 0x4C and addr == [0xE7, 0xC2, 0xA3, 0xB1, 0xD5])
            print("nRF24 RF_CH readback=0x%02X  TX_ADDR=%s  STATUS=0x%02X"
                  % (ch, "".join("%02X" % b for b in addr), nrf.rd(STATUS)))
            print("<- module is wired and answering!" if ok else
                  "<- no/garbled readback - check 3V3, GND, SCK=G11 MOSI=G10 MISO=G9 CSN=G7, CE->3V3")
            return
        # shared radio setup for scan / sniff / jam
        nrf.power_up(prx=True, crc=False)
        nrf.ce(1)                  # ensure enabled if CE is on a GPIO
        nrf.wr(EN_AA, 0x00)        # no auto-ack
        nrf.wr(RF_SETUP, 0x0E)     # 2 Mbps, 0 dBm

        if cmd == "scan":
            print("2.4 GHz activity (ch 0-125 = 2400-2525 MHz) - Ctrl-C to stop")
            counts = [0] * 126
            try:
                while True:
                    for _ in range(20):
                        for ch in range(126):
                            nrf.wr(RF_CH, ch)
                            time.sleep(0.00022)          # PLL settle, RPD valid (>170us)
                            if nrf.rd(RPD) & 1:
                                counts[ch] += 1
                    line = "".join("#" if c > 14 else ("+" if c > 6 else ("." if c else " ")) for c in counts)
                    peak = max(range(126), key=lambda i: counts[i])
                    print("  2400|%s|2525  peak ch%d (%d MHz)" % (line, peak, 2400 + peak))
                    counts = [0] * 126
            except KeyboardInterrupt:
                print()

        elif cmd == "jam":
            ch = 45
            secs = 6.0
            nums = [a for a in sys.argv[2:] if a.replace(".", "").isdigit()]
            if nums:
                ch = int(float(nums[0])) % 126
            if len(nums) > 1:
                secs = float(nums[1])
            nrf.ce(0)
            nrf.wr(RF_SETUP, 0x90 | 0x0E)    # CONT_WAVE | PLL_LOCK | 2Mbps 0dBm
            nrf.wr(RF_CH, ch)
            nrf.wr(CONFIG, 0x02)             # PWR_UP, PRIM_RX=0 (TX)
            nrf.ce(1)                        # carrier ON (autonomous during the animation)
            print("JAMMING 2.4 GHz ch%d (%d MHz) for %.0fs - authorized testing only"
                  % (ch, 2400 + ch, secs))
            try:
                if not _jam_panel(ch, secs):     # rat-tesla FX on the panel; False = no panel (SSH)
                    time.sleep(secs)
            except KeyboardInterrupt:
                pass
            nrf.ce(0)
            nrf.wr(RF_SETUP, 0x0E)           # clear CONT_WAVE
            nrf.wr(CONFIG, 0x03)
            print("stopped.")

        elif cmd in ("sniff", "mousejack"):
            ch = 2
            for a in sys.argv[2:]:
                if a.isdigit():
                    ch = int(a) % 126
            nrf.ce(0)
            nrf.wr(SETUP_AW, 0x00)           # illegal 2-byte address width -> promiscuous
            nrf.wr(EN_RXADDR, 0x01)
            nrf.wr_multi(RX_ADDR_P0, [0x00, 0xAA])
            nrf.wr(RX_PW_P0, 32)
            nrf.wr(RF_CH, ch)
            nrf.wr(CONFIG, 0x03)             # PWR_UP, PRIM_RX, CRC off
            nrf.ce(1)
            time.sleep(0.003)
            mj = (cmd == "mousejack")
            print(("MouseJack hunt" if mj else "promiscuous sniff")
                  + " ch%d (%d MHz) - Ctrl-C to stop" % (ch, 2400 + ch))
            seen = 0
            try:
                while True:
                    if nrf.rd(STATUS) & 0x40:            # RX_DR
                        pl = nrf.read_payload(32)
                        nrf.wr(STATUS, 0x40)
                        seen += 1
                        hexs = "".join("%02X" % b for b in pl[:16])
                        tag = "  <- possible HID" if (mj and pl and pl[0] in (0x00, 0x05, 0x07, 0x0F) and len(pl) > 4) else ""
                        print("  [%s] ch%d %s%s" % (time.strftime("%H:%M:%S"), ch, hexs, tag))
                        if nrf.rd(FIFO_STATUS) & 0x02:   # RX FIFO full -> flush
                            nrf.strobe(FLUSH_RX)
                    if mj:
                        ch = (ch + 3) % 82 + 2
                        nrf.wr(RF_CH, ch)
                    time.sleep(0.0008)
            except KeyboardInterrupt:
                print()
                print("%d frame(s)" % seen)
        else:
            print("usage: probe | scan | sniff [ch] | mousejack | jam [ch] [secs]")
    finally:
        nrf.close()


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        sys.stderr.write("nrf24: %r\n" % e)
        sys.exit(1)
