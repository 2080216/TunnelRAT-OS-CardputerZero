#!/usr/bin/env python3
"""
Tunnel R.A.T. - evidence bundle (CardputerZero).

Zips everything under captures/ into a timestamped evidence_*.zip with a
MANIFEST: RTC date/time, device info, a one-shot GPS fix (off the cap's UART if
present), file list and a SHA-256 of every file + the manifest itself. Chain-of-
custody-ish: timestamped, geotagged, hashed.

  tr-bundle-cardputerzero.py make    # build a bundle (CLI)
  tr-bundle-cardputerzero.py         # panel UI: OK = build, ESC = quit

Output: /opt/tunnel-rat/evidence/evidence_<stamp>.zip
"""
import os, sys, time, glob, hashlib, zipfile, socket, platform, datetime

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
os.environ.setdefault("SDL_VIDEODRIVER", "kmsdrm")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("SDL_KMSDRM_DEVICE_INDEX", "1")

W, H = 320, 170
CAPTURES = "/opt/tunnel-rat/captures"
OUT = "/opt/tunnel-rat/evidence"
UART = os.environ.get("TR_GPS_UART", "/dev/ttyS0")


def _theme():
    try:
        for ln in open("/opt/tunnel-rat/theme.conf"):
            if ln.startswith("color="):
                return tuple(int(x) for x in ln.split("=", 1)[1].split(","))
    except Exception:
        pass
    return (235, 60, 60)


def _dm(v, hemi):
    try:
        v = float(v)
    except Exception:
        return None
    d = int(v // 100); m = v - d * 100
    dec = d + m / 60.0
    return -dec if hemi in ("S", "W") else dec


def gps_fix(timeout=4.0):
    """Read a few NMEA sentences off the GPS cap UART; (lat,lon,fix) or None."""
    try:
        import serial
        s = serial.Serial(UART, 9600, timeout=1)
    except Exception:
        return None
    lat = lon = None; fix = 0
    end = time.time() + timeout
    try:
        while time.time() < end:
            ln = s.readline().decode("ascii", "ignore").strip()
            if not ln.startswith("$"):
                continue
            f = ln.split(",")
            t = f[0][-3:]
            if t == "GGA" and len(f) > 6:
                try:
                    fix = int(f[6] or 0)
                except Exception:
                    fix = 0
                if fix and f[2]:
                    lat, lon = _dm(f[2], f[3]), _dm(f[4], f[5]); break
            elif t == "RMC" and len(f) > 6 and f[2] == "A" and f[3]:
                lat, lon = _dm(f[3], f[4]), _dm(f[5], f[6]); fix = fix or 1
    except Exception:
        pass
    finally:
        try:
            s.close()
        except Exception:
            pass
    return (lat, lon, fix) if lat is not None else None


def _device_model():
    try:
        return open("/proc/device-tree/model").read().strip("\x00").strip()
    except Exception:
        return platform.machine()


def make_bundle(progress=None):
    os.makedirs(OUT, exist_ok=True)
    if os.geteuid() == 0:
        import pwd
        try:
            pw = pwd.getpwnam(os.environ.get("SUDO_USER") or "pi")
            os.chown(OUT, pw.pw_uid, pw.pw_gid)
        except Exception:
            pass
    if progress:
        progress("reading GPS...")
    gps = gps_fix()
    if progress:
        progress("hashing files...")
    files = [p for p in glob.glob(os.path.join(CAPTURES, "**", "*"), recursive=True) if os.path.isfile(p)]
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    zpath = os.path.join(OUT, "evidence_%s.zip" % stamp)

    man = []
    man.append("TUNNEL R.A.T. EVIDENCE BUNDLE")
    man.append("created   : %s (local)" % datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S %z"))
    man.append("utc       : %s" % datetime.datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC"))
    man.append("device    : %s" % _device_model())
    man.append("hostname  : %s" % socket.gethostname())
    if gps:
        lat, lon, fix = gps
        man.append("gps       : %.6f, %.6f  (fix=%d)" % (lat, lon, fix))
        man.append("gps_maps  : https://maps.google.com/?q=%.6f,%.6f" % (lat, lon))
    else:
        man.append("gps       : no fix (indoors / no GPS cap)")
    man.append("files     : %d" % len(files))
    man.append("")
    man.append("SHA-256                                                           FILE")

    total = 0
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for i, p in enumerate(files):
            try:
                h = hashlib.sha256()
                with open(p, "rb") as fh:
                    for chunk in iter(lambda: fh.read(65536), b""):
                        h.update(chunk)
                rel = os.path.relpath(p, CAPTURES)
                man.append("%s  captures/%s" % (h.hexdigest(), rel))
                z.write(p, "captures/" + rel)
                total += os.path.getsize(p)
            except Exception:
                pass
            if progress and i % 5 == 0:
                progress("zipping %d/%d" % (i + 1, len(files)))
        manifest = "\n".join(man) + "\n"
        z.writestr("MANIFEST.txt", manifest)
        z.writestr("MANIFEST.sha256", hashlib.sha256(manifest.encode()).hexdigest() + "  MANIFEST.txt\n")
    return zpath, len(files), total, gps


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "make":
        zp, n, tot, gps = make_bundle(lambda m: print(m))
        print("bundle: %s  (%d files, %.1f MB)" % (zp, n, tot / 1e6))
        print("gps: %s" % ("%.6f,%.6f" % gps[:2] if gps else "none"))
        return 0

    import pygame
    acc = _theme()
    pygame.display.init(); pygame.font.init()
    screen = pygame.display.set_mode((W, H)); pygame.mouse.set_visible(False)
    f_b = pygame.font.SysFont("dejavusansmono", 15, bold=True)
    f = pygame.font.SysFont("dejavusansmono", 10)
    result = None
    note = ""

    def draw(busy=False):
        screen.fill((8, 8, 10))
        screen.fill(acc, (0, 0, W, 16))
        screen.blit(f_b.render("EVIDENCE BUNDLE", True, (0, 0, 0)), (6, -1))
        if result:
            zp, n, tot, gps = result
            screen.blit(f.render("saved:", True, (150, 210, 170)), (8, 30))
            screen.blit(f.render(os.path.basename(zp), True, (235, 235, 235)), (8, 44))
            screen.blit(f.render("%d files   %.1f MB" % (n, tot / 1e6), True, (210, 210, 210)), (8, 62))
            screen.blit(f.render("GPS: " + ("%.5f, %.5f" % gps[:2] if gps else "no fix"),
                                 True, (180, 200, 220)), (8, 80))
            screen.blit(f.render("OK = another   ESC = quit", True, (150, 150, 150)), (6, H - 12))
        elif busy:
            screen.blit(f_b.render("bundling...", True, acc), (90, 70))
            screen.blit(f.render(note, True, (200, 200, 200)), (8, 95))
        else:
            screen.blit(f.render("Zips captures/ with a hashed, timestamped,", True, (210, 210, 210)), (8, 34))
            screen.blit(f.render("geotagged manifest -> evidence/*.zip", True, (210, 210, 210)), (8, 48))
            screen.blit(f.render("OK = build bundle    ESC = quit", True, (150, 150, 150)), (6, H - 12))
        pygame.display.flip()

    draw()
    try:
        while True:
            for e in pygame.event.get():
                if e.type == pygame.QUIT:
                    raise KeyboardInterrupt
                if e.type != pygame.KEYDOWN:
                    continue
                if e.key in (pygame.K_ESCAPE, pygame.K_BACKQUOTE):
                    raise KeyboardInterrupt
                elif e.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
                    result = None

                    def _p(m):
                        nonlocal note
                        note = m
                        draw(busy=True)

                    draw(busy=True)
                    try:
                        result = make_bundle(_p)
                    except Exception as ex:
                        note = "error: %s" % ex.__class__.__name__
                        draw(busy=True); time.sleep(1.5)
                    draw()
            time.sleep(0.03)
    except KeyboardInterrupt:
        pass
    finally:
        try:
            pygame.display.quit(); pygame.quit()
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        sys.stderr.write("bundle: %r\n" % e)
        sys.exit(1)
