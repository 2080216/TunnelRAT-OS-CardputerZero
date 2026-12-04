#!/usr/bin/env python3
"""
Tunnel R.A.T. - IMU (CardputerZero BMI270 accel+gyro / BMM150 magnetometer).

Reads the IMU straight from the kernel IIO sysfs (drivers already loaded).

  tr-imu-cardputerzero.py probe     # list IIO devices + sample readings, exit
  tr-imu-cardputerzero.py           # live: level/tilt, compass heading, motion

Keys:  W = arm motion tripwire (beeps when moved)   C = zero the level   ESC = quit
"""
import os, sys, time, glob, math

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
os.environ.setdefault("SDL_VIDEODRIVER", "kmsdrm")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("SDL_KMSDRM_DEVICE_INDEX", "1")

W, H = 320, 170


def _theme():
    try:
        for ln in open("/opt/tunnel-rat/theme.conf"):
            if ln.startswith("color="):
                r, g, b = [int(x) for x in ln.split("=", 1)[1].split(",")]
                return (r, g, b)
    except Exception:
        pass
    return (235, 60, 60)


def _find_iio(name):
    for d in glob.glob("/sys/bus/iio/devices/iio:device*"):
        try:
            if open(os.path.join(d, "name")).read().strip() == name:
                return d
        except Exception:
            pass
    return None


def _rd(path, default=0.0):
    try:
        return float(open(path).read().strip())
    except Exception:
        return default


def _axis(dev, kind, ax, scale):
    """kind: accel|anglvel|magn. Returns raw*scale (per-axis scale if present)."""
    raw = _rd("%s/in_%s_%s_raw" % (dev, kind, ax))
    sc = _rd("%s/in_%s_%s_scale" % (dev, kind, ax), None) if os.path.exists(
        "%s/in_%s_%s_scale" % (dev, kind, ax)) else scale
    return raw * (sc if sc else 1.0)


def _accel(dev):
    s = _rd("%s/in_accel_scale" % dev, 1.0)
    return (_axis(dev, "accel", "x", s), _axis(dev, "accel", "y", s), _axis(dev, "accel", "z", s))


def _gyro(dev):
    s = _rd("%s/in_anglvel_scale" % dev, 1.0)
    return (_axis(dev, "anglvel", "x", s), _axis(dev, "anglvel", "y", s), _axis(dev, "anglvel", "z", s))


def _magn(dev):
    s = _rd("%s/in_magn_scale" % dev, 1.0) if dev else 1.0
    if not dev:
        return (0.0, 0.0, 0.0)
    return (_axis(dev, "magn", "x", s), _axis(dev, "magn", "y", s), _axis(dev, "magn", "z", s))


def _probe():
    print("== Tunnel R.A.T. IMU probe ==")
    for d in sorted(glob.glob("/sys/bus/iio/devices/iio:device*")):
        try:
            nm = open(os.path.join(d, "name")).read().strip()
        except Exception:
            nm = "?"
        print("  %s  name=%s" % (d, nm))
    acc = _find_iio("bmi270")
    mag = _find_iio("bmm150")
    print("accel/gyro (bmi270):", acc or "NOT FOUND")
    print("magnetometer (bmm150):", mag or "NOT FOUND")
    if acc:
        print("  accel m/s^2:", tuple(round(v, 2) for v in _accel(acc)))
    if mag:
        print("  magn:", tuple(round(v, 1) for v in _magn(mag)))


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "probe":
        return _probe() or 0

    acc_dev = _find_iio("bmi270")
    mag_dev = _find_iio("bmm150")
    if not acc_dev:
        sys.stderr.write("imu: bmi270 not found in /sys/bus/iio - run 'probe'\n")
        return 1

    import pygame
    from collections import deque
    acc = _theme()
    pygame.display.init(); pygame.font.init()
    screen = pygame.display.set_mode((W, H)); pygame.mouse.set_visible(False)
    f_big = pygame.font.SysFont("dejavusansmono", 14, bold=True)
    f_sml = pygame.font.SysFont("dejavusansmono", 10)
    clock = pygame.time.Clock()

    def _beep(kind):
        import threading, subprocess, pwd, struct
        user = os.environ.get("SUDO_USER") or "pi"
        try:
            uid = pwd.getpwnam(user).pw_uid
        except Exception:
            uid = 1000
        rt = "/run/user/%d" % uid
        pre = [] if os.geteuid() == uid else ["sudo", "-u", user, "env",
                                              "XDG_RUNTIME_DIR=%s" % rt, "PULSE_RUNTIME_PATH=%s/pulse" % rt]
        fr, ms = (1760, 140) if kind == "alert" else (988, 60)
        sr = 22050; n = int(sr * ms / 1000)
        buf = b"".join(struct.pack("<h", int(0.7 * 13000 * math.sin(2 * math.pi * fr * i / sr) * (1 - i / n)))
                       for i in range(n))

        def _go():
            for c in (pre + ["paplay", "--raw", "--format=s16le", "--rate=22050", "--channels=1"],
                      pre + ["pw-play", "--rate", "22050", "--channels", "1", "--format", "s16", "-"],
                      ["aplay", "-q", "-f", "S16_LE", "-r", "22050", "-c", "1", "-D", "default"]):
                try:
                    if subprocess.run(c, input=buf, stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL, timeout=2).returncode == 0:
                        return
                except Exception:
                    pass
        threading.Thread(target=_go, daemon=True).start()

    armed = False
    base_mag = None
    hist = deque(maxlen=8)
    last_alert = 0.0
    off_p = off_r = 0.0           # level zero offsets

    try:
        while True:
            ax, ay, az = _accel(acc_dev)
            gx, gy, gz = _gyro(acc_dev)
            amag = math.sqrt(ax * ax + ay * ay + az * az)
            gmag = math.sqrt(gx * gx + gy * gy + gz * gz)   # rotation (rad/s)
            hist.append(amag)
            if base_mag is None:
                base_mag = amag
            # motion = accel deviation from its slow baseline  +  rotation
            base_mag = base_mag * 0.98 + amag * 0.02
            motion = abs(amag - base_mag) + gmag

            # tilt from gravity vector
            pitch = math.degrees(math.atan2(-ax, math.sqrt(ay * ay + az * az))) - off_p
            roll = math.degrees(math.atan2(ay, az)) - off_r
            # compass heading (raw, uncalibrated)
            mx, my, mz = _magn(mag_dev)
            heading = (math.degrees(math.atan2(my, mx)) + 360) % 360 if mag_dev else None

            if armed and motion > 0.8 and time.time() - last_alert > 0.6:
                _beep("alert"); last_alert = time.time()

            # ---- draw ----
            screen.fill((8, 8, 10))
            screen.fill(acc, (0, 0, W, 14))
            screen.blit(f_big.render("IMU", True, (0, 0, 0)), (6, -1))
            screen.blit(f_sml.render("ARMED" if armed else "monitor", True,
                                     (235, 80, 80) if armed else (0, 0, 0)), (W - 60, 2))
            # bubble level (center crosshair + bubble offset by tilt)
            cx, cy, R = 80, 95, 42
            pygame.draw.circle(screen, (60, 60, 70), (cx, cy), R, 1)
            pygame.draw.line(screen, (60, 60, 70), (cx - R, cy), (cx + R, cy), 1)
            pygame.draw.line(screen, (60, 60, 70), (cx, cy - R), (cx, cy + R), 1)
            bx = cx + int(max(-R, min(R, roll / 45.0 * R)))
            by = cy + int(max(-R, min(R, pitch / 45.0 * R)))
            level = abs(pitch) < 3 and abs(roll) < 3
            pygame.draw.circle(screen, (60, 235, 90) if level else acc, (bx, by), 7)
            # text readouts
            screen.blit(f_sml.render("pitch %+5.1f" % pitch, True, (220, 220, 220)), (150, 30))
            screen.blit(f_sml.render("roll  %+5.1f" % roll, True, (220, 220, 220)), (150, 44))
            screen.blit(f_sml.render("accel %4.1f m/s2" % amag, True, (180, 180, 180)), (150, 62))
            if heading is not None:
                screen.blit(f_sml.render("head  %5.1f deg" % heading, True, (180, 200, 220)), (150, 76))
            # motion bar
            pygame.draw.rect(screen, (40, 40, 48), (150, 96, 150, 8))
            pygame.draw.rect(screen, (235, 90, 90) if motion > 0.8 else acc,
                             (150, 96, int(min(1.0, motion / 4.0) * 150), 8))
            screen.blit(f_sml.render("W arm tripwire   C zero   ESC quit", True, (150, 150, 150)), (6, H - 12))
            if armed and time.time() - last_alert < 0.4:
                pygame.draw.rect(screen, (235, 40, 40), (0, 0, W, H), 5)   # MOTION flash
            pygame.display.flip()

            for e in pygame.event.get():
                if e.type == pygame.QUIT:
                    raise KeyboardInterrupt
                if e.type != pygame.KEYDOWN:
                    continue
                if e.key in (pygame.K_ESCAPE, pygame.K_BACKQUOTE):
                    raise KeyboardInterrupt
                elif e.key == pygame.K_w:
                    armed = not armed
                    if armed:
                        last_alert = time.time() + 1.0   # grace period after arming
                elif e.key == pygame.K_c:
                    off_p += pitch; off_r += roll
            clock.tick(20)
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
        sys.stderr.write("imu: %r\n" % e)
        sys.exit(1)
