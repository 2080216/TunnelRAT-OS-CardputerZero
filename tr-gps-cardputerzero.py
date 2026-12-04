#!/usr/bin/env python3
"""
Tunnel R.A.T. - GPS  (CardputerZero LoRa-1262 GPS cap)
Reads NMEA straight off the cap's UART (/dev/ttyS0, 8N1) and shows a live fix on
the panel: lat/lon, fix quality, satellites used/in view with signal bars,
altitude, speed, HDOP and UTC. 'g' logs the current fix (wardriving/track).
Power comes from the EXT5V rail (ext_5v_out LED), same as the CC1101 hat.
"""
import os, sys, time, threading
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
os.environ.setdefault("SDL_VIDEODRIVER", "kmsdrm")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("SDL_KMSDRM_DEVICE_INDEX", "1")
import pygame

W, H = 320, 170
UART = os.environ.get("TR_GPS_UART", "/dev/ttyS0")
BAUD = int(os.environ.get("TR_GPS_BAUD", "9600"))
LED_5V = "/sys/class/leds/ext_5v_out/brightness"
LOGDIR = "/opt/tunnel-rat/captures/gps"

ST = {"fix": 0, "lat": None, "lon": None, "alt": None, "sats_used": 0,
      "hdop": None, "speed": None, "utc": "", "sats": {}, "last": 0}


def theme():
    try:
        for ln in open("/opt/tunnel-rat/theme.conf"):
            if ln.startswith("color="):
                r, g, b = [int(x) for x in ln.split("=", 1)[1].split(",")]
                return (r, g, b)
    except Exception:
        pass
    return (235, 60, 60)


def _dm_to_deg(v, hemi):
    if not v:
        return None
    try:
        v = float(v)
    except ValueError:
        return None
    d = int(v // 100)
    m = v - d * 100
    deg = d + m / 60.0
    if hemi in ("S", "W"):
        deg = -deg
    return deg


def parse(line):
    try:
        if "*" in line:
            line = line.split("*")[0]
        f = line.split(",")
        t = f[0][-3:]
        if t == "GGA":
            ST["utc"] = f[1][:6]
            ST["fix"] = int(f[6] or 0)
            ST["sats_used"] = int(f[7] or 0)
            ST["hdop"] = f[8] or None
            ST["lat"] = _dm_to_deg(f[2], f[3])
            ST["lon"] = _dm_to_deg(f[4], f[5])
            ST["alt"] = f[9] or None
            ST["last"] = time.time()
        elif t == "RMC":
            if f[7]:
                try:
                    ST["speed"] = float(f[7]) * 1.852   # knots -> km/h
                except ValueError:
                    pass
            if not ST["lat"] and f[3]:
                ST["lat"] = _dm_to_deg(f[3], f[4])
                ST["lon"] = _dm_to_deg(f[5], f[6])
        elif t == "GSV":
            # satellites in view: groups of (prn, elev, az, snr)
            for i in range(4, len(f) - 3, 4):
                prn = f[i]
                snr = f[i + 3].split("*")[0] if i + 3 < len(f) else ""
                if prn:
                    ST["sats"][prn] = int(snr) if snr.isdigit() else 0
    except Exception:
        pass


def reader():
    try:
        open(LED_5V, "w").write("1")   # power the cap
    except Exception:
        pass
    time.sleep(0.3)
    ser = None
    try:
        import serial
        ser = serial.Serial(UART, BAUD, timeout=1)
        rd = lambda: ser.readline().decode("ascii", "replace")
    except Exception:
        # raw fallback: set baud with stty, read lines
        os.system("stty -F %s %d raw -echo 2>/dev/null" % (UART, BAUD))
        fh = open(UART, "r", errors="replace")
        rd = fh.readline
    buf = ""
    while True:
        try:
            line = rd()
            if not line:
                continue
            if line.startswith("$"):
                parse(line.strip())
        except Exception:
            time.sleep(0.2)


def main():
    threading.Thread(target=reader, daemon=True).start()
    acc = theme()
    pygame.display.init(); pygame.font.init()
    scr = pygame.display.set_mode((W, H))
    pygame.mouse.set_visible(False)
    f9 = pygame.font.SysFont("dejavusansmono", 9)
    f12 = pygame.font.SysFont("dejavusansmono", 12, bold=True)
    f18 = pygame.font.SysFont("dejavusansmono", 16, bold=True)
    clock = pygame.time.Clock()
    note = ""
    FIX = {0: "NO FIX", 1: "GPS 2D/3D", 2: "DGPS", 4: "RTK", 5: "RTK-float", 6: "DEAD-RECK"}
    running = True
    while running:
        for e in pygame.event.get():
            if e.type == pygame.QUIT:
                running = False
            elif e.type == pygame.KEYDOWN:
                if e.key in (pygame.K_ESCAPE, pygame.K_BACKQUOTE, pygame.K_q):
                    running = False
                elif e.key == pygame.K_g and ST["lat"] is not None:
                    try:
                        os.makedirs(LOGDIR, exist_ok=True)
                        open(os.path.join(LOGDIR, "track.csv"), "a").write(
                            "%s,%.6f,%.6f,%s\n" % (time.strftime("%F %T"), ST["lat"], ST["lon"], ST["alt"] or ""))
                        note = "logged"
                    except Exception:
                        note = "log failed"
        scr.fill((6, 8, 10))
        pygame.draw.rect(scr, (0, 0, 0), (0, 0, W, 15))
        pygame.draw.line(scr, acc, (0, 14), (W, 14), 1)
        live = (time.time() - ST["last"]) < 4
        fixname = FIX.get(ST["fix"], "?") if (ST["fix"] and live) else "NO FIX"
        scr.blit(f9.render("GPS  %s  UTC %s" % (fixname, ST["utc"]), True, acc), (3, 2))
        scr.blit(f9.render(("sats %d/%d" % (ST["sats_used"], len(ST["sats"]))), True, (235, 235, 235)),
                 (W - 70, 2))
        y = 22
        if ST["lat"] is not None and ST["fix"]:
            scr.blit(f18.render("%.5f" % ST["lat"], True, (235, 235, 235)), (8, y))
            scr.blit(f9.render("LAT", True, (150, 150, 150)), (W - 30, y + 3)); y += 20
            scr.blit(f18.render("%.5f" % ST["lon"], True, (235, 235, 235)), (8, y))
            scr.blit(f9.render("LON", True, (150, 150, 150)), (W - 30, y + 3)); y += 22
            row = "alt %sm   spd %s   hdop %s" % (
                ST["alt"] or "-", ("%.0f km/h" % ST["speed"]) if ST["speed"] is not None else "-", ST["hdop"] or "-")
            scr.blit(f9.render(row, True, (190, 190, 190)), (8, y)); y += 16
        else:
            scr.blit(f12.render("searching for satellites..." if live else "no data on %s" % UART,
                     True, (200, 200, 200)), (8, 40))
            scr.blit(f9.render("(needs sky view - try a window or outside)", True, (140, 140, 140)), (8, 62))
            y = 84
        # satellite SNR bars
        scr.blit(f9.render("satellites (SNR):", True, (150, 150, 150)), (8, y)); y += 12
        bx = 8
        for prn, snr in sorted(ST["sats"].items(), key=lambda kv: -kv[1])[:22]:
            bh = int(max(1, min(26, snr / 50 * 26)))
            col = acc if snr >= 25 else (90, 90, 90)
            pygame.draw.rect(scr, col, (bx, y + 26 - bh, 10, bh))
            bx += 13
            if bx > W - 14:
                break
        scr.blit(f9.render("g log fix   Esc quit   " + note, True, (150, 150, 150)), (3, H - 11))
        pygame.display.flip()
        clock.tick(10)
    pygame.quit()


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        sys.stderr.write("gps: %r\n" % e)
        sys.exit(1)
