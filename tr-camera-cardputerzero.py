#!/usr/bin/env python3
"""
Tunnel R.A.T. - camera (CardputerZero IMX219 8MP / CSI via libcamera).

The CardputerZero has a Sony IMX219 on the CM0 CSI port. This drives it with
picamera2 (libcamera) and previews straight to the 320x170 SPI panel (card1),
the same direct-to-DRM path HOME and the media player use. Snap full-res stills
and record video to the captures folder.

  tr-camera-cardputerzero.py probe   # report camera detection + exit (no panel)
  tr-camera-cardputerzero.py snap     # one still to captures, no preview (headless)
  tr-camera-cardputerzero.py          # interactive viewfinder on the panel

Keys on the panel:  OK/Space = photo   R = record video (toggle)   G = grid
                    ESC/` = quit
"""
import os, sys, time, subprocess, datetime

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
os.environ.setdefault("SDL_VIDEODRIVER", "kmsdrm")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("SDL_KMSDRM_DEVICE_INDEX", "1")   # card1 = SPI panel
os.environ.setdefault("LIBCAMERA_LOG_LEVELS", "*:ERROR")  # keep libcamera INFO off the panel tty

W, H = 320, 170
SAVE_DIR = "/opt/tunnel-rat/captures/camera"
DOC_DIR = "/opt/tunnel-rat/captures/docs"
PREVIEW = (1296, 972)       # main stream: 4:3 binned IMX219 mode (~1.3MP photos), downscaled for preview
STILL = None                # None -> sensor full resolution (IMX219 = 3280x2464)


def _ocr(path):
    """OCR an image to text if pytesseract is present; '' otherwise (graceful)."""
    try:
        import pytesseract
        from PIL import Image
        return pytesseract.image_to_string(Image.open(path)) or ""
    except Exception:
        return ""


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
    """Report what libcamera/picamera2 see. Never touches the panel."""
    print("== Tunnel R.A.T. camera probe (IMX219 expected) ==")
    # 1) picamera2 / libcamera
    try:
        from picamera2 import Picamera2
        cams = Picamera2.global_camera_info()
        if cams:
            print("picamera2: OK - %d camera(s)" % len(cams))
            for i, c in enumerate(cams):
                print("   [%d] %s" % (i, c.get("Model", c)))
        else:
            print("picamera2: imported but NO cameras found "
                  "(check the imx219 dtoverlay in /boot/firmware/config.txt)")
    except ImportError:
        print("picamera2: NOT installed  ->  sudo apt install -y python3-picamera2")
    except Exception as e:
        print("picamera2: error -> %r" % e)
    # 2) libcamera CLI
    for tool in ("rpicam-hello", "libcamera-hello"):
        p = subprocess.run(["bash", "-lc", "command -v %s" % tool],
                           capture_output=True, text=True)
        if p.stdout.strip():
            r = subprocess.run([tool, "--list-cameras"], capture_output=True,
                               text=True, timeout=10)
            print("-- %s --list-cameras --\n%s%s" % (tool, r.stdout, r.stderr))
            break
    else:
        print("libcamera CLI: rpicam-/libcamera- tools not found")
    # 3) kernel video nodes
    vids = sorted([n for n in os.listdir("/dev") if n.startswith("video")]) \
        if os.path.isdir("/dev") else []
    print("/dev/video*: %s" % (", ".join(vids) or "none"))
    # 4) overlay hint
    for cfg in ("/boot/firmware/config.txt", "/boot/config.txt"):
        if os.path.exists(cfg):
            hit = [l.strip() for l in open(cfg) if "imx219" in l or "camera" in l.lower()]
            print("%s camera lines: %s" % (cfg, hit or "(none - may need dtoverlay=imx219)"))
            break


def _cam_transform():
    """The IMX219 is mounted 180deg on the CardputerZero, so flip in the ISP
    (applies to preview AND captures). Override per-axis with TR_CAM_HFLIP /
    TR_CAM_VFLIP = 0/1 if yours differs."""
    from libcamera import Transform
    return Transform(hflip=int(os.environ.get("TR_CAM_HFLIP", "1")),
                     vflip=int(os.environ.get("TR_CAM_VFLIP", "1")))


def _open_camera():
    from picamera2 import Picamera2
    picam2 = Picamera2()
    prev = picam2.create_preview_configuration(
        main={"size": PREVIEW, "format": "BGR888"}, transform=_cam_transform(),
        controls={"FrameDurationLimits": (66666, 66666)}, buffer_count=4)  # ~15fps, easy on 512MB
    picam2.configure(prev)
    picam2.start()
    time.sleep(0.4)            # let AE/AWB settle
    return picam2


def snap_headless():
    """Grab one still with no panel (for scripts / self-test)."""
    os.makedirs(SAVE_DIR, exist_ok=True)
    try:
        from picamera2 import Picamera2
        picam2 = Picamera2()
        still = picam2.create_still_configuration(
            main={"size": STILL} if STILL else {}, transform=_cam_transform())
        picam2.configure(still)
        picam2.start(); time.sleep(0.6)
        path = os.path.join(SAVE_DIR, "IMG_%s.jpg" % _stamp())
        picam2.capture_file(path)
        picam2.stop(); picam2.close()
        print("saved", path)
        return 0
    except Exception as e:
        # CLI fallback
        path = os.path.join(SAVE_DIR, "IMG_%s.jpg" % _stamp())
        for tool in ("rpicam-still", "libcamera-still"):
            if subprocess.run(["bash", "-lc", "command -v %s" % tool],
                              capture_output=True, text=True).stdout.strip():
                rc = subprocess.call([tool, "-n", "-t", "800", "-o", path])
                if rc == 0:
                    print("saved", path, "(via %s)" % tool); return 0
        print("camera capture failed: %r" % e); return 1


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "probe":
        return _probe() or 0
    if len(sys.argv) > 1 and sys.argv[1] == "snap":
        return snap_headless()

    os.makedirs(SAVE_DIR, exist_ok=True)
    os.makedirs(DOC_DIR, exist_ok=True)
    import pygame
    acc = _theme()

    # bring the camera up BEFORE grabbing the panel, so a failure prints cleanly
    try:
        picam2 = _open_camera()
    except Exception as e:
        sys.stderr.write("camera: cannot start (%r)\n"
                         "run 'tr-camera-cardputerzero.py probe' to diagnose\n" % e)
        return 1

    import numpy as np
    from picamera2.encoders import H264Encoder
    from picamera2.outputs import FileOutput

    pygame.display.init(); pygame.font.init()
    screen = pygame.display.set_mode((W, H))
    pygame.mouse.set_visible(False)
    f_big = pygame.font.SysFont("dejavusansmono", 15, bold=True)
    f_sml = pygame.font.SysFont("dejavusansmono", 10)
    clock = pygame.time.Clock()

    shots = 0
    recording = False
    rec_path = None
    rec_start = 0.0
    grid = False
    pending_doc = False
    flash_until = 0.0
    msg = ""

    def toast(t):
        nonlocal msg
        msg = t

    def draw_overlay():
        # top bar
        screen.fill(acc, (0, 0, W, 14))
        screen.blit(f_big.render("CAMERA", True, (0, 0, 0)), (5, -1))
        screen.blit(f_sml.render("%d shot%s" % (shots, "" if shots == 1 else "s"),
                                 True, (0, 0, 0)), (W - 54, 2))
        if grid:
            for gx in (W // 3, 2 * W // 3):
                pygame.draw.line(screen, (255, 255, 255, 80), (gx, 14), (gx, H - 14))
            for gy in (14 + (H - 28) // 3, 14 + 2 * (H - 28) // 3):
                pygame.draw.line(screen, (255, 255, 255, 80), (0, gy), (W, gy))
        if recording:
            t = int(time.time() - rec_start)
            pygame.draw.circle(screen, (235, 40, 40), (12, H - 9), 5)
            screen.blit(f_sml.render("REC %d:%02d" % (t // 60, t % 60), True,
                                     (235, 80, 80)), (22, H - 14))
        else:
            screen.blit(f_sml.render("OK photo  R rec  D doc-scan  G grid  ESC", True,
                                     (200, 200, 200)), (6, H - 13))
        if msg and time.time() < flash_until:
            screen.blit(f_sml.render(msg[:44], True, (255, 255, 120)), (6, H - 26))

    def frame_to_surface(arr):
        # BGR888 stream delivers R,G,B byte order to the array -> pygame "RGB" is correct.
        surf = pygame.image.frombuffer(arr.tobytes(), (arr.shape[1], arr.shape[0]), "RGB")
        return pygame.transform.scale(surf, (W, H))   # plain scale: cheaper than smoothscale

    try:
        while True:
            request = picam2.capture_request()     # ONE request per frame: preview + save
            try:
                arr = request.make_array("main")
                screen.blit(frame_to_surface(arr), (0, 0))
                if time.time() < flash_until and msg == "":
                    screen.fill((255, 255, 255))
                draw_overlay()
                pygame.display.flip()

                for e in pygame.event.get():
                    if e.type == pygame.QUIT:
                        raise KeyboardInterrupt
                    if e.type != pygame.KEYDOWN:
                        continue
                    if e.key in (pygame.K_ESCAPE, pygame.K_BACKQUOTE):
                        raise KeyboardInterrupt
                    elif e.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
                        if not recording:
                            path = os.path.join(SAVE_DIR, "IMG_%s.jpg" % _stamp())
                            try:
                                request.save("main", path)   # save THIS frame - no 2nd request
                                shots += 1
                                toast("saved %s" % os.path.basename(path))
                            except Exception as ex:
                                toast("capture failed: %s" % ex.__class__.__name__)
                            flash_until = time.time() + 1.2
                    elif e.key == pygame.K_r:
                        if not recording:
                            rec_path = os.path.join(SAVE_DIR, "VID_%s.h264" % _stamp())
                            try:
                                picam2.start_encoder(H264Encoder(10_000_000),
                                                     FileOutput(rec_path))
                                recording = True; rec_start = time.time()
                                toast("recording...")
                            except Exception as ex:
                                toast("rec failed: %s" % ex.__class__.__name__)
                            flash_until = time.time() + 1.0
                        else:
                            try:
                                picam2.stop_encoder()
                            except Exception:
                                pass
                            recording = False
                            toast("saved %s" % os.path.basename(rec_path))
                            flash_until = time.time() + 1.5
                    elif e.key == pygame.K_d:
                        if not recording:
                            pending_doc = True
                    elif e.key == pygame.K_g:
                        grid = not grid
            finally:
                request.release()
            # heavy work AFTER releasing the frame (OCR freezes the preview briefly)
            if pending_doc:
                pending_doc = False
                screen.fill((0, 0, 0))
                screen.blit(f_big.render("SCANNING DOC...", True, acc), (70, H // 2 - 8))
                pygame.display.flip()
                dp = os.path.join(DOC_DIR, "DOC_%s.jpg" % _stamp())
                try:
                    picam2.capture_file(dp)            # fresh high-res frame to disk
                    txt = _ocr(dp)
                    if txt.strip():
                        with open(dp[:-4] + ".txt", "w") as fh:
                            fh.write(txt)
                        toast("doc saved + %d chars OCR" % len(txt.strip()))
                    else:
                        toast("doc saved (OCR off/empty)")
                except Exception as ex:
                    toast("doc failed: %s" % ex.__class__.__name__)
                flash_until = time.time() + 1.8
            clock.tick(30)
    except KeyboardInterrupt:
        pass
    finally:
        try:
            if recording:
                picam2.stop_encoder()
        except Exception:
            pass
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
        sys.stderr.write("camera: %r\n" % e)
        sys.exit(1)
