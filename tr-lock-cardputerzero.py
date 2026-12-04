#!/usr/bin/env python3
"""
Tunnel R.A.T. - lock gate (CardputerZero). Face-unlock with PIN fallback.

  tr-lock-cardputerzero.py setpin    # set/replace the unlock PIN (required to enable)
  tr-lock-cardputerzero.py test      # run the lock screen NOW (ignores enable flag) - for trying it
  tr-lock-cardputerzero.py status    # show lock state
  tr-lock-cardputerzero.py enable    # turn the lock ON at boot (needs a model + a PIN)
  tr-lock-cardputerzero.py disable   # turn the lock OFF
  tr-lock-cardputerzero.py run       # boot hook: locks ONLY if enabled, else passes through (exit 0)

FAIL-SAFE by design:
  * face match OR correct PIN unlocks; the PIN always works even if the camera dies.
  * 'run' is a no-op unless you've enabled the lock, so it can't surprise you at boot.
  * if anything in here throws, the boot launcher is told to pass through (fail-open) so
    you are never locked out of your own device - ssh in and `disable` any time.
"""
import os, sys, time, hashlib

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
os.environ.setdefault("SDL_VIDEODRIVER", "kmsdrm")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("SDL_KMSDRM_DEVICE_INDEX", "1")
os.environ.setdefault("LIBCAMERA_LOG_LEVELS", "*:ERROR")

W, H = 320, 170
FACE_DIR = "/opt/tunnel-rat/face"
MODEL = FACE_DIR + "/model.yml"
THRESH_FILE = FACE_DIR + "/threshold"
PIN_FILE = FACE_DIR + "/pin.sha256"
ENABLE_FILE = FACE_DIR + "/lock-enabled"
PREVIEW = (640, 480)
FACE_SZ = (200, 200)
DEFAULT_THRESH = 45.0
MATCH_FRAMES = 3                 # consecutive good frames needed to unlock by face


def _theme():
    try:
        for ln in open("/opt/tunnel-rat/theme.conf"):
            if ln.startswith("color="):
                r, g, b = [int(x) for x in ln.split("=", 1)[1].split(",")]
                return (r, g, b)
    except Exception:
        pass
    return (235, 60, 60)


def _read_thresh():
    try:
        return float(open(THRESH_FILE).read().strip())
    except Exception:
        return DEFAULT_THRESH


def _play_prefix():
    import pwd
    user = os.environ.get("SUDO_USER") or "pi"
    try:
        uid = pwd.getpwnam(user).pw_uid
    except Exception:
        uid = int(os.environ.get("SUDO_UID") or 1000)
    if os.geteuid() == uid:
        return []
    rt = "/run/user/%d" % uid
    return ["sudo", "-u", user, "env", "XDG_RUNTIME_DIR=%s" % rt, "PULSE_RUNTIME_PATH=%s/pulse" % rt]


def _tone(freqs, ms=95, vol=0.7):
    import math, struct, subprocess
    sr = 22050
    buf = b"".join(b"".join(struct.pack("<h", int(vol * 13000 * math.sin(2 * math.pi * fr * i / sr) * (1.0 - i / int(sr * ms / 1000))))
                            for i in range(int(sr * ms / 1000))) for fr in freqs)
    for cmd in (_play_prefix() + ["paplay", "--raw", "--format=s16le", "--rate=22050", "--channels=1"],
                _play_prefix() + ["pw-play", "--rate=22050", "--channels=1", "--format=s16", "-"],
                ["aplay", "-q", "-f", "S16_LE", "-r", "22050", "-c", "1", "-D", "default"]):
        try:
            if subprocess.run(cmd, input=buf, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=2).returncode == 0:
                return
        except Exception:
            pass


def _beep(kind):
    import threading
    spec = {"ok": ([1320, 1760], 110), "no": ([196, 196], 200), "unlock": ([880, 1320, 1760], 90)}
    freqs, ms = spec.get(kind, ([880], 70))
    threading.Thread(target=_tone, args=(freqs,), kwargs={"ms": ms}, daemon=True).start()


def _pin_hash(pin):
    return hashlib.sha256(("tr-lock:" + pin).encode()).hexdigest()


def set_pin():
    import getpass
    os.makedirs(FACE_DIR, exist_ok=True)
    a = getpass.getpass("New unlock PIN: ")
    if len(a) < 4:
        print("PIN must be at least 4 characters"); return 1
    b = getpass.getpass("Confirm PIN: ")
    if a != b:
        print("PINs did not match"); return 1
    with open(PIN_FILE, "w") as fh:
        fh.write(_pin_hash(a))
    os.chmod(PIN_FILE, 0o600)
    # the lock runs as the session user, so make sure it can READ its own PIN file
    if os.geteuid() == 0:
        import pwd
        u = os.environ.get("SUDO_USER") or "pi"
        try:
            pw = pwd.getpwnam(u)
            os.chown(PIN_FILE, pw.pw_uid, pw.pw_gid)
            for f in (THRESH_FILE, ENABLE_FILE, MODEL):
                if os.path.exists(f):
                    os.chown(f, pw.pw_uid, pw.pw_gid)
            os.chown(FACE_DIR, pw.pw_uid, pw.pw_gid)
        except Exception:
            pass
    print("PIN set.")
    return 0


def _cascade():
    import cv2, glob
    cands = []
    try:
        cands.append(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    except Exception:
        pass
    cands += ["/usr/share/opencv4/haarcascades/haarcascade_frontalface_default.xml"]
    cands += glob.glob("/usr/share/opencv*/**/haarcascade_frontalface_default.xml", recursive=True)
    for p in cands:
        if p and os.path.exists(p):
            c = cv2.CascadeClassifier(p)
            if not c.empty():
                return c
    return None


def _open_camera():
    from picamera2 import Picamera2
    from libcamera import Transform
    tf = Transform(hflip=int(os.environ.get("TR_CAM_HFLIP", "1")),
                   vflip=int(os.environ.get("TR_CAM_VFLIP", "1")))
    picam2 = Picamera2()
    cfg = picam2.create_preview_configuration(main={"size": PREVIEW, "format": "BGR888"},
                                              transform=tf, buffer_count=4)
    picam2.configure(cfg)
    picam2.start(); time.sleep(0.4)
    return picam2


def lock_screen():
    """Blocks until unlocked (face match or correct PIN). Returns 0 when unlocked."""
    import pygame
    acc = _theme()
    have_pin = os.path.exists(PIN_FILE)
    pin_hash = None
    if have_pin:
        try:
            pin_hash = open(PIN_FILE).read().strip()
        except Exception:
            have_pin = False          # can't read PIN (perms) -> face-only, never crash the lock
    thresh = _read_thresh()

    # Face stack is best-effort - if any of it fails, we fall back to PIN only.
    cam = rec = casc = None
    try:
        import cv2
        if os.path.exists(MODEL):
            casc = _cascade()
            if casc is not None:
                rec = cv2.face.LBPHFaceRecognizer_create(); rec.read(MODEL)
                cam = _open_camera()
    except Exception:
        cam = rec = casc = None

    pygame.display.init(); pygame.font.init()
    screen = pygame.display.set_mode((W, H)); pygame.mouse.set_visible(False)
    f_big = pygame.font.SysFont("dejavusansmono", 16, bold=True)
    f_med = pygame.font.SysFont("dejavusansmono", 12)
    f_sml = pygame.font.SysFont("dejavusansmono", 10)
    clock = pygame.time.Clock()

    pin_buf = ""
    good = 0
    unlocked = False
    try:
        import cv2  # noqa (only used if cam set)
        while not unlocked:
            # ---- face check ----
            score = None
            if cam is not None:
                try:
                    arr = cam.capture_array()
                    gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
                    faces = casc.detectMultiScale(gray, 1.2, 5, minSize=(70, 70))
                    if len(faces):
                        x, y, w, h = max(faces, key=lambda f: f[2] * f[3])
                        _, score = rec.predict(cv2.resize(gray[y:y + h, x:x + w], FACE_SZ))
                        if score <= thresh:
                            good += 1
                            if good >= MATCH_FRAMES:
                                unlocked = True
                        else:
                            good = 0
                    else:
                        good = 0
                    surf = pygame.transform.scale(
                        pygame.image.frombuffer(arr.tobytes(), (arr.shape[1], arr.shape[0]), "RGB"), (W, H))
                    screen.blit(surf, (0, 0))
                    screen.fill((0, 0, 0, 0))
                except Exception:
                    cam = None
            if cam is None:
                screen.fill((8, 8, 10))

            # ---- overlay ----
            screen.fill(acc, (0, 0, W, 16))
            screen.blit(f_big.render("LOCKED", True, (0, 0, 0)), (6, -1))
            if pin_buf:
                screen.blit(f_med.render("PIN: " + "*" * len(pin_buf), True, (235, 235, 235)), (8, H - 44))
            hint = "look at camera" if cam is not None else "camera off"
            if have_pin:
                hint += "  -  or type PIN + Enter"
            screen.blit(f_sml.render(hint[:46], True, (210, 210, 210)), (6, H - 13))
            if score is not None:
                screen.blit(f_sml.render("d=%.0f/%.0f" % (score, thresh), True, (140, 140, 140)), (W - 70, 3))
            pygame.display.flip()

            # ---- keys (PIN) ----
            for e in pygame.event.get():
                if e.type == pygame.KEYDOWN and have_pin:
                    if e.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                        if _pin_hash(pin_buf) == pin_hash:
                            unlocked = True
                        else:
                            _beep("no"); pin_buf = ""
                    elif e.key == pygame.K_BACKSPACE:
                        pin_buf = pin_buf[:-1]
                    elif e.unicode and e.unicode.isprintable():
                        pin_buf += e.unicode
            clock.tick(15)
    finally:
        try:
            if cam is not None:
                cam.stop(); cam.close()
        except Exception:
            pass
        # success cue + flash before handing the panel to HOME
        try:
            _beep("unlock")
            screen.fill((20, 40, 20))
            screen.blit(f_big.render("UNLOCKED", True, (120, 235, 140)), (90, H // 2 - 8))
            pygame.display.flip(); time.sleep(0.5)
        except Exception:
            pass
        try:
            pygame.display.quit(); pygame.quit()
        except Exception:
            pass
    return 0


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "run"
    if cmd == "setpin":
        return set_pin()
    if cmd == "status":
        print("model:  ", "yes" if os.path.exists(MODEL) else "no (run tr-face enroll)")
        print("PIN:    ", "set" if os.path.exists(PIN_FILE) else "not set (run setpin)")
        print("enabled:", "YES - locks at boot" if os.path.exists(ENABLE_FILE) else "no")
        print("thresh: ", _read_thresh())
        return 0
    if cmd == "enable":
        if not os.path.exists(PIN_FILE):
            print("refusing: set a PIN first (setpin) so you can't be locked out"); return 1
        if not os.path.exists(MODEL):
            print("note: no face model - lock will be PIN-only until you enroll")
        os.makedirs(FACE_DIR, exist_ok=True); open(ENABLE_FILE, "w").write("1")
        print("lock ENABLED - it will run at boot. disable any time: tr-lock disable"); return 0
    if cmd == "disable":
        try:
            os.remove(ENABLE_FILE)
        except FileNotFoundError:
            pass
        print("lock disabled."); return 0
    if cmd == "test":
        return lock_screen()
    if cmd == "run":                     # boot hook
        if not os.path.exists(ENABLE_FILE):
            return 0                     # not enabled -> pass straight through
        return lock_screen()
    print("usage: tr-lock-cardputerzero.py [setpin|test|status|enable|disable|run]"); return 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        # FAIL-OPEN: never block boot on a crash. ssh in and investigate.
        sys.stderr.write("lock: %r (failing open)\n" % e)
        sys.exit(0)
