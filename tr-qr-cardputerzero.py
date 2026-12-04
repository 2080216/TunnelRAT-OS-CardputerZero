#!/usr/bin/env python3
"""
Tunnel R.A.T. - QR / barcode scanner + generator (CardputerZero IMX219).

SCAN:  live camera preview on the 320x170 panel; decodes QR + 1D barcodes with
       pyzbar. Hits are logged to captures/qr/qr-log.txt and shown on screen.
GEN:   type text on the keyboard and render a QR to the panel to hand a payload,
       URL, or WiFi creds off screen-to-screen.

  tr-qr-cardputerzero.py probe        # check deps + camera, exit (no panel)
  tr-qr-cardputerzero.py gen "text"   # render a QR to the panel, no camera
  tr-qr-cardputerzero.py              # scanner (press G for generator)

Keys (scan):  OK/Space rescan   S save frame   G generator   ESC quit
Keys (gen) :  type text   Enter render   Bksp edit   G back to scan   ESC quit
"""
import os, sys, time, subprocess, datetime

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
os.environ.setdefault("SDL_VIDEODRIVER", "kmsdrm")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("SDL_KMSDRM_DEVICE_INDEX", "1")
os.environ.setdefault("LIBCAMERA_LOG_LEVELS", "*:ERROR")

W, H = 320, 170
SAVE_DIR = "/opt/tunnel-rat/captures/qr"
PREVIEW = (640, 480)
DECODE_EVERY = 3           # decode 1 of N frames (CM0 is not fast)


def _theme():
    try:
        for ln in open("/opt/tunnel-rat/theme.conf"):
            if ln.startswith("color="):
                r, g, b = [int(x) for x in ln.split("=", 1)[1].split(",")]
                return (r, g, b)
    except Exception:
        pass
    return (235, 60, 60)


def _stamp():
    return datetime.datetime.now().strftime("%Y%m%d_%H%M%S")


def _probe():
    print("== Tunnel R.A.T. QR probe ==")
    for mod, hint in (("pyzbar.pyzbar", "sudo apt install -y python3-zbar libzbar0  (or pip install pyzbar)"),
                      ("qrcode", "sudo apt install -y python3-qrcode  (or pip install qrcode)"),
                      ("PIL", "sudo apt install -y python3-pil"),
                      ("picamera2", "sudo apt install -y python3-picamera2")):
        try:
            __import__(mod)
            print("  %-16s OK" % mod)
        except Exception as e:
            print("  %-16s MISSING -> %s   (%r)" % (mod, hint, e))


def _make_qr_surface(text, box_px):
    """text -> pygame surface (square, side ~box_px)."""
    import qrcode
    import pygame
    qr = qrcode.QRCode(border=2, error_correction=qrcode.constants.ERROR_CORRECT_M)
    qr.add_data(text)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white").convert("RGB")
    surf = pygame.image.frombuffer(img.tobytes(), img.size, "RGB")
    return pygame.transform.scale(surf, (box_px, box_px))


def gen_headless(text):
    """Render a QR full-panel with no camera (for `gen "..."`)."""
    import pygame
    pygame.display.init(); pygame.font.init()
    screen = pygame.display.set_mode((W, H))
    pygame.mouse.set_visible(False)
    f = pygame.font.SysFont("dejavusansmono", 10)
    screen.fill((255, 255, 255))
    side = H - 8
    qs = _make_qr_surface(text, side)
    screen.blit(qs, ((W - side) // 2, 4))
    screen.blit(f.render(text[:44], True, (0, 0, 0)), (6, H - 12))
    pygame.display.flip()
    try:
        while True:
            for e in pygame.event.get():
                if e.type == pygame.KEYDOWN or e.type == pygame.QUIT:
                    raise KeyboardInterrupt
            time.sleep(0.05)
    except KeyboardInterrupt:
        pass
    finally:
        pygame.display.quit(); pygame.quit()
    return 0


def _open_camera():
    from picamera2 import Picamera2
    from libcamera import Transform
    tf = Transform(hflip=int(os.environ.get("TR_CAM_HFLIP", "1")),
                   vflip=int(os.environ.get("TR_CAM_VFLIP", "1")))   # IMX219 mounted 180deg
    picam2 = Picamera2()
    cfg = picam2.create_preview_configuration(main={"size": PREVIEW, "format": "BGR888"},
                                              transform=tf)
    picam2.configure(cfg)
    picam2.start(); time.sleep(0.4)
    return picam2


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "probe":
        return _probe() or 0
    if len(sys.argv) > 2 and sys.argv[1] == "gen":
        return gen_headless(sys.argv[2])

    os.makedirs(SAVE_DIR, exist_ok=True)
    import pygame
    acc = _theme()

    try:
        from pyzbar.pyzbar import decode as zbar_decode
    except Exception as e:
        sys.stderr.write("qr: pyzbar missing (%r) - run 'tr-qr-cardputerzero.py probe'\n" % e)
        return 1
    try:
        picam2 = _open_camera()
    except Exception as e:
        sys.stderr.write("qr: camera failed (%r) - run probe to diagnose\n" % e)
        return 1

    pygame.display.init(); pygame.font.init()
    screen = pygame.display.set_mode((W, H))
    pygame.mouse.set_visible(False)
    f_big = pygame.font.SysFont("dejavusansmono", 14, bold=True)
    f_sml = pygame.font.SysFont("dejavusansmono", 10)
    clock = pygame.time.Clock()

    mode = "scan"            # or "gen"
    gentext = ""
    last = None              # last decoded (type, data)
    hold_until = 0.0
    fcount = 0

    def log_hit(sym, data):
        try:
            with open(os.path.join(SAVE_DIR, "qr-log.txt"), "a") as fh:
                fh.write("%s\t%s\t%s\n" % (_stamp(), sym, data))
        except Exception:
            pass

    def frame_surface(arr):
        s = pygame.image.frombuffer(arr.tobytes(), (arr.shape[1], arr.shape[0]), "RGB")
        return pygame.transform.smoothscale(s, (W, H))

    try:
        while True:
            if mode == "scan":
                arr = picam2.capture_array()
                screen.blit(frame_surface(arr), (0, 0))
                fcount += 1
                if fcount % DECODE_EVERY == 0 and time.time() > hold_until:
                    hits = zbar_decode(arr)
                    if hits:
                        h0 = hits[0]
                        data = h0.data.decode("utf-8", "replace")
                        sym = h0.type
                        if (sym, data) != last:
                            last = (sym, data); log_hit(sym, data)
                        hold_until = time.time() + 2.0
                        # box the hit
                        r = h0.rect
                        sx, sy = W / arr.shape[1], H / arr.shape[0]
                        pygame.draw.rect(screen, (60, 235, 90),
                                         (int(r.left * sx), int(r.top * sy),
                                          int(r.width * sx), int(r.height * sy)), 2)
                # top bar + last hit
                screen.fill(acc, (0, 0, W, 14))
                screen.blit(f_big.render("QR SCAN", True, (0, 0, 0)), (5, -1))
                if last:
                    sym, data = last
                    pygame.draw.rect(screen, (0, 0, 0), (0, H - 30, W, 30))
                    screen.blit(f_sml.render("%s:" % sym, True, (120, 235, 140)), (6, H - 29))
                    screen.blit(f_sml.render(data[:46], True, (255, 255, 255)), (6, H - 17))
                else:
                    screen.blit(f_sml.render("point at a code  -  G generator  ESC quit",
                                             True, (230, 230, 230)), (6, H - 13))
                pygame.display.flip()

                for e in pygame.event.get():
                    if e.type == pygame.QUIT:
                        raise KeyboardInterrupt
                    if e.type != pygame.KEYDOWN:
                        continue
                    if e.key in (pygame.K_ESCAPE, pygame.K_BACKQUOTE):
                        raise KeyboardInterrupt
                    elif e.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
                        last = None; hold_until = 0.0
                    elif e.key == pygame.K_s:
                        p = os.path.join(SAVE_DIR, "SCAN_%s.jpg" % _stamp())
                        try:
                            picam2.capture_request().save("main", p)
                        except Exception:
                            pass
                    elif e.key == pygame.K_g:
                        mode = "gen"
                clock.tick(30)

            else:  # gen
                screen.fill((255, 255, 255))
                if gentext:
                    side = H - 34
                    try:
                        screen.blit(_make_qr_surface(gentext, side), ((W - side) // 2, 2))
                    except Exception as ex:
                        screen.blit(f_sml.render("qr error: %r" % ex, True, (200, 0, 0)), (6, 40))
                screen.fill(acc, (0, H - 30, W, 30))
                screen.blit(f_sml.render("GEN> " + gentext[-40:], True, (0, 0, 0)), (6, H - 28))
                screen.blit(f_sml.render("type - TAB back to scan - ESC quit",
                                         True, (0, 0, 0)), (6, H - 15))
                pygame.display.flip()

                for e in pygame.event.get():
                    if e.type == pygame.QUIT:
                        raise KeyboardInterrupt
                    if e.type != pygame.KEYDOWN:
                        continue
                    if e.key == pygame.K_ESCAPE:
                        raise KeyboardInterrupt
                    elif e.key == pygame.K_TAB:
                        mode = "scan"          # TAB toggles back so every letter stays typeable
                    elif e.key == pygame.K_BACKSPACE:
                        gentext = gentext[:-1]
                    elif e.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                        pass  # already rendered live
                    elif e.unicode and e.unicode.isprintable():
                        gentext += e.unicode
                clock.tick(20)
    except KeyboardInterrupt:
        pass
    finally:
        try:
            picam2.stop(); picam2.close()
        except Exception:
            pass
        try:
            pygame.display.quit(); pygame.quit()
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        sys.stderr.write("qr: %r\n" % e)
        sys.exit(1)
