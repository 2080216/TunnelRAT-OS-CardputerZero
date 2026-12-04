#!/usr/bin/env python3
"""
Tunnel R.A.T. - trap-cam (CardputerZero). IMU motion tripwire + camera.

Arm it and set it down. If the device is moved/picked up (BMI270 accel+gyro),
it snaps a photo burst, logs the event (RTC timestamp), beeps, and flashes.
A physical-security / honeypot / "who touched my deck" tool.

  tr-trapcam-cardputerzero.py probe   # deps check
  tr-trapcam-cardputerzero.py         # viewfinder; OK arms/disarms, ESC quit

Saves to captures/trapcam/ and logs to captures/trapcam/events.log.
"""
import os, sys, time, glob, math, datetime, subprocess

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
os.environ.setdefault("SDL_VIDEODRIVER", "kmsdrm")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("SDL_KMSDRM_DEVICE_INDEX", "1")
os.environ.setdefault("LIBCAMERA_LOG_LEVELS", "*:ERROR")

W, H = 320, 170
SAVE_DIR = "/opt/tunnel-rat/captures/trapcam"
PREVIEW = (640, 480)
MOTION_THRESH = 0.8        # accel-deviation + gyro magnitude
BURST = 3                  # photos per trigger
COOLDOWN = 3.0             # seconds between triggers


def _theme():
    try:
        for ln in open("/opt/tunnel-rat/theme.conf"):
            if ln.startswith("color="):
                return tuple(int(x) for x in ln.split("=", 1)[1].split(","))
    except Exception:
        pass
    return (235, 60, 60)


def _stamp():
    return datetime.datetime.now().strftime("%Y%m%d_%H%M%S")


def _find_iio(name):
    for d in glob.glob("/sys/bus/iio/devices/iio:device*"):
        try:
            if open(os.path.join(d, "name")).read().strip() == name:
                return d
        except Exception:
            pass
    return None


def _rd(p, d=0.0):
    try:
        return float(open(p).read().strip())
    except Exception:
        return d


def _vec(dev, kind):
    s = _rd("%s/in_%s_scale" % (dev, kind), 1.0)
    return tuple(_rd("%s/in_%s_%s_raw" % (dev, kind, a)) * s for a in "xyz")


def _open_camera():
    from picamera2 import Picamera2
    from libcamera import Transform
    tf = Transform(hflip=int(os.environ.get("TR_CAM_HFLIP", "1")),
                   vflip=int(os.environ.get("TR_CAM_VFLIP", "1")))
    p = Picamera2()
    p.configure(p.create_preview_configuration(main={"size": PREVIEW, "format": "BGR888"},
                                               transform=tf, buffer_count=4))
    p.start(); time.sleep(0.4)
    return p


def _beep(kind):
    import threading, struct, pwd
    user = os.environ.get("SUDO_USER") or "pi"
    try:
        uid = pwd.getpwnam(user).pw_uid
    except Exception:
        uid = 1000
    rt = "/run/user/%d" % uid
    pre = [] if os.geteuid() == uid else ["sudo", "-u", user, "env",
                                          "XDG_RUNTIME_DIR=%s" % rt, "PULSE_RUNTIME_PATH=%s/pulse" % rt]
    fr, ms = (1760, 160) if kind == "alert" else (988, 70)
    sr = 22050; n = int(sr * ms / 1000)
    buf = b"".join(struct.pack("<h", int(0.75 * 13000 * math.sin(2 * math.pi * fr * i / sr) * (1 - i / n)))
                   for i in range(n))

    def _go():
        for c in (pre + ["paplay", "--raw", "--format=s16le", "--rate=22050", "--channels=1"],
                  ["aplay", "-q", "-f", "S16_LE", "-r", "22050", "-c", "1", "-D", "default"]):
            try:
                if subprocess.run(c, input=buf, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL, timeout=2).returncode == 0:
                    return
            except Exception:
                pass
    threading.Thread(target=_go, daemon=True).start()


def _probe():
    print("== trap-cam probe ==")
    try:
        import picamera2  # noqa
        print("  picamera2  OK")
    except Exception as e:
        print("  picamera2  MISSING", e)
    print("  bmi270     %s" % (_find_iio("bmi270") or "NOT FOUND"))


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "probe":
        return _probe() or 0

    os.makedirs(SAVE_DIR, exist_ok=True)
    if os.geteuid() == 0:
        import pwd
        try:
            pw = pwd.getpwnam(os.environ.get("SUDO_USER") or "pi")
            os.chown(SAVE_DIR, pw.pw_uid, pw.pw_gid)
        except Exception:
            pass

    acc_dev = _find_iio("bmi270")
    import pygame
    acc = _theme()
    try:
        cam = _open_camera()
    except Exception as e:
        sys.stderr.write("trapcam: camera failed (%r)\n" % e); return 1

    pygame.display.init(); pygame.font.init()
    screen = pygame.display.set_mode((W, H)); pygame.mouse.set_visible(False)
    f_big = pygame.font.SysFont("dejavusansmono", 15, bold=True)
    f_sml = pygame.font.SysFont("dejavusansmono", 10)
    clock = pygame.time.Clock()

    armed = False
    base = None
    triggers = 0
    last_trig = 0.0
    arm_grace = 0.0
    flash = 0.0
    msg = "OK to arm"

    def logline(t):
        try:
            with open(os.path.join(SAVE_DIR, "events.log"), "a") as fh:
                fh.write(t + "\n")
        except Exception:
            pass

    try:
        while True:
            req = cam.capture_request()
            try:
                arr = req.make_array("main")
                motion = 0.0
                if acc_dev:
                    ax, ay, az = _vec(acc_dev, "accel")
                    gx, gy, gz = _vec(acc_dev, "anglvel")
                    amag = math.sqrt(ax * ax + ay * ay + az * az)
                    gmag = math.sqrt(gx * gx + gy * gy + gz * gz)
                    if base is None:
                        base = amag
                    base = base * 0.98 + amag * 0.02
                    motion = abs(amag - base) + gmag

                now = time.time()
                if armed and now > arm_grace and motion > MOTION_THRESH and now - last_trig > COOLDOWN:
                    last_trig = now; triggers += 1; flash = now + 0.5
                    _beep("alert")
                    stamp = _stamp()
                    saved = 0
                    for b in range(BURST):
                        p = os.path.join(SAVE_DIR, "TRAP_%s_%d.jpg" % (stamp, b))
                        try:
                            if b == 0:
                                req.save("main", p)          # the frame we're holding
                            else:
                                r2 = cam.capture_request()
                                try:
                                    r2.save("main", p)
                                finally:
                                    r2.release()             # must release or the pool starves
                            saved += 1
                        except Exception:
                            pass
                    logline("%s  TRIGGER motion=%.1f  %d photo(s)" %
                            (datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), motion, saved))
                    msg = "TRIGGER #%d - %d shots" % (triggers, saved)

                # draw (dim preview when armed to save nothing-but-looks-armed)
                surf = pygame.transform.scale(
                    pygame.image.frombuffer(arr.tobytes(), (arr.shape[1], arr.shape[0]), "RGB"), (W, H))
                screen.blit(surf, (0, 0))
                screen.fill(acc, (0, 0, W, 15))
                screen.blit(f_big.render("TRAP CAM", True, (0, 0, 0)), (5, -1))
                screen.blit(f_sml.render("ARMED" if armed else "safe", True,
                                         (235, 70, 70) if armed else (0, 0, 0)), (W - 54, 2))
                # motion bar
                pygame.draw.rect(screen, (40, 40, 48), (6, H - 26, W - 12, 6))
                pygame.draw.rect(screen, (235, 90, 90) if motion > MOTION_THRESH else acc,
                                 (6, H - 26, int(min(1.0, motion / 4.0) * (W - 12)), 6))
                foot = ("hits:%d  OK disarm  ESC quit" % triggers) if armed else "OK = arm   ESC = quit"
                screen.blit(f_sml.render(msg + "   " + foot, True, (210, 210, 210)), (6, H - 13))
                if now < flash:
                    pygame.draw.rect(screen, (235, 40, 40), (0, 0, W, H), 6)
                pygame.display.flip()

                for e in pygame.event.get():
                    if e.type == pygame.QUIT:
                        raise KeyboardInterrupt
                    if e.type != pygame.KEYDOWN:
                        continue
                    if e.key in (pygame.K_ESCAPE, pygame.K_BACKQUOTE):
                        raise KeyboardInterrupt
                    elif e.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
                        armed = not armed
                        if armed:
                            arm_grace = time.time() + 2.0; base = None
                            msg = "ARMED - set it down"; _beep("tick")
                        else:
                            msg = "disarmed"
            finally:
                req.release()
            clock.tick(20)
    except KeyboardInterrupt:
        pass
    finally:
        try:
            cam.stop(); cam.close()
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
        sys.stderr.write("trapcam: %r\n" % e)
        sys.exit(1)
