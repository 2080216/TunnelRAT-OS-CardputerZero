#!/usr/bin/env python3
"""
Tunnel R.A.T. - face recognition (CardputerZero IMX219 + OpenCV LBPH).

  tr-face-cardputerzero.py probe     # check deps + model, exit
  tr-face-cardputerzero.py enroll    # capture face samples + train the model
  tr-face-cardputerzero.py verify    # live match test (match / no-match + score)

LBPH is a CONVENIENCE recognizer - light enough for the CM0, but it can be
fooled by a printed photo and is less accurate than phone Face ID. The lock
gate (built later) always keeps a PIN/password fallback so this can never lock
you out.

Enroll keys:  hold still, turn head slowly - auto-captures.  OK = grab now.  ESC = abort
Verify keys:  ESC = quit
"""
import os, sys, time

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
os.environ.setdefault("SDL_VIDEODRIVER", "kmsdrm")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("SDL_KMSDRM_DEVICE_INDEX", "1")
os.environ.setdefault("LIBCAMERA_LOG_LEVELS", "*:ERROR")

W, H = 320, 170
FACE_DIR = "/opt/tunnel-rat/face"
MODEL = FACE_DIR + "/model.yml"
THRESH_FILE = FACE_DIR + "/threshold"      # LBPH distance below this = match
PREVIEW = (640, 480)
SAMPLES = 25
FACE_SZ = (200, 200)
DEFAULT_THRESH = 70.0                       # LBPH distance; lower = stricter


def _theme():
    try:
        for ln in open("/opt/tunnel-rat/theme.conf"):
            if ln.startswith("color="):
                r, g, b = [int(x) for x in ln.split("=", 1)[1].split(",")]
                return (r, g, b)
    except Exception:
        pass
    return (235, 60, 60)


def _cascade():
    """Locate haarcascade_frontalface_default.xml. Debian's cv2 has no cv2.data,
    so search disk (the 'opencv-data' package installs it under /usr/share)."""
    import cv2, glob
    cands = []
    try:
        cands.append(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    except Exception:
        pass
    env = os.environ.get("TR_FACE_CASCADE")
    if env:
        cands.insert(0, env)
    cands += ["/usr/share/opencv4/haarcascades/haarcascade_frontalface_default.xml",
              "/usr/share/opencv/haarcascades/haarcascade_frontalface_default.xml",
              "/usr/share/OpenCV/haarcascades/haarcascade_frontalface_default.xml"]
    cands += glob.glob("/usr/share/opencv*/**/haarcascade_frontalface_default.xml", recursive=True)
    for p in cands:
        if p and os.path.exists(p):
            c = cv2.CascadeClassifier(p)
            if not c.empty():
                return c
    raise RuntimeError("haarcascade not found - install the 'opencv-data' package")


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


def _largest_face(faces):
    return max(faces, key=lambda f: f[2] * f[3]) if len(faces) else None


def _read_thresh():
    try:
        return float(open(THRESH_FILE).read().strip())
    except Exception:
        return DEFAULT_THRESH


def _play_prefix():
    """Play audio as the login user via PipeWire (root has no PipeWire session)."""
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


def _tone(freqs, ms=90, vol=0.7):
    import math, struct, subprocess
    sr = 22050
    buf = b""
    for fr in freqs:
        n = int(sr * ms / 1000)
        buf += b"".join(struct.pack("<h", int(vol * 13000 * math.sin(2 * math.pi * fr * i / sr) * (1.0 - i / n)))
                        for i in range(n))
    for cmd in (_play_prefix() + ["paplay", "--raw", "--format=s16le", "--rate=22050", "--channels=1"],
                _play_prefix() + ["pw-play", "--rate=22050", "--channels=1", "--format=s16", "-"],
                ["aplay", "-q", "-f", "S16_LE", "-r", "22050", "-c", "1", "-D", "default"]):
        try:
            r = subprocess.run(cmd, input=buf, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=2)
            if r.returncode == 0:
                return
        except Exception:
            pass


def _beep(kind):
    """non-blocking cue: 'ok' rising ding, 'no' low buzz, 'tick' short blip."""
    import threading
    spec = {"ok": ([1320, 1760], 95), "no": ([196, 196], 190), "tick": ([1046], 35)}
    freqs, ms = spec.get(kind, ([880], 60))
    threading.Thread(target=_tone, args=(freqs,), kwargs={"ms": ms}, daemon=True).start()


def _probe():
    print("== Tunnel R.A.T. face probe ==")
    try:
        import cv2
        print("  opencv        OK  %s" % cv2.__version__)
        cv2.face
        print("  cv2.face      OK")
        c = _cascade()
        print("  cascade       %s" % ("OK" if not c.empty() else "MISSING"))
    except Exception as e:
        print("  opencv/face   PROBLEM -> %r" % e)
    try:
        import picamera2  # noqa
        print("  picamera2     OK")
    except Exception as e:
        print("  picamera2     MISSING -> %r" % e)
    print("  model         %s" % ("present (%s)" % MODEL if os.path.exists(MODEL) else "none - run enroll"))
    print("  threshold     %.1f" % _read_thresh())


def enroll():
    import cv2, numpy as np, pygame
    os.makedirs(FACE_DIR, exist_ok=True)
    acc = _theme()
    casc = _cascade()
    picam2 = _open_camera()
    pygame.display.init(); pygame.font.init()
    screen = pygame.display.set_mode((W, H)); pygame.mouse.set_visible(False)
    f_big = pygame.font.SysFont("dejavusansmono", 14, bold=True)
    f_sml = pygame.font.SysFont("dejavusansmono", 10)
    clock = pygame.time.Clock()

    samples = []
    last_grab = 0.0
    try:
        while len(samples) < SAMPLES:
            arr = picam2.capture_array()
            gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
            faces = casc.detectMultiScale(gray, 1.2, 5, minSize=(70, 70))
            face = _largest_face(faces)
            now = time.time()
            if face is not None and now - last_grab > 0.25:
                x, y, w, h = face
                crop = cv2.resize(gray[y:y + h, x:x + w], FACE_SZ)
                samples.append(crop); last_grab = now
                _beep("tick")                       # audible: a sample was grabbed

            surf = pygame.transform.scale(
                pygame.image.frombuffer(arr.tobytes(), (arr.shape[1], arr.shape[0]), "RGB"), (W, H))
            screen.blit(surf, (0, 0))
            sx, sy = W / arr.shape[1], H / arr.shape[0]
            if face is not None:
                x, y, w, h = face
                pygame.draw.rect(screen, (60, 235, 90), (int(x * sx), int(y * sy), int(w * sx), int(h * sy)), 2)
            screen.fill(acc, (0, 0, W, 14))
            screen.blit(f_big.render("ENROLL FACE", True, (0, 0, 0)), (5, -1))
            # progress bar
            pygame.draw.rect(screen, (40, 40, 48), (6, H - 12, W - 12, 7))
            pygame.draw.rect(screen, acc, (6, H - 12, int((W - 12) * len(samples) / SAMPLES), 7))
            screen.blit(f_sml.render("%d/%d  turn head slowly   ESC abort" % (len(samples), SAMPLES),
                                     True, (235, 235, 235)), (6, H - 26))
            pygame.display.flip()

            for e in pygame.event.get():
                if e.type == pygame.QUIT or (e.type == pygame.KEYDOWN and e.key == pygame.K_ESCAPE):
                    print("enroll aborted"); return 1
            clock.tick(20)
    finally:
        try:
            picam2.stop(); picam2.close()
        except Exception:
            pass
        try:
            pygame.display.quit(); pygame.quit()
        except Exception:
            pass

    if len(samples) < 8:
        print("not enough samples (%d) - try again in better light" % len(samples)); return 1
    rec = cv2.face.LBPHFaceRecognizer_create()
    rec.train(samples, np.zeros(len(samples), dtype=np.int32))  # all samples = owner (label 0)
    rec.write(MODEL)
    if not os.path.exists(THRESH_FILE):
        open(THRESH_FILE, "w").write(str(DEFAULT_THRESH))
    _beep("ok")                                     # audible: enroll complete
    print("enrolled %d samples -> %s  (threshold %.0f)" % (len(samples), MODEL, _read_thresh()))
    return 0


def verify():
    import cv2, pygame
    if not os.path.exists(MODEL):
        print("no model - run enroll first"); return 1
    acc = _theme()
    casc = _cascade()
    rec = cv2.face.LBPHFaceRecognizer_create(); rec.read(MODEL)
    thresh = _read_thresh()
    picam2 = _open_camera()
    pygame.display.init(); pygame.font.init()
    screen = pygame.display.set_mode((W, H)); pygame.mouse.set_visible(False)
    f_big = pygame.font.SysFont("dejavusansmono", 15, bold=True)
    f_sml = pygame.font.SysFont("dejavusansmono", 10)
    clock = pygame.time.Clock()
    print("verify: watching... (lower d = better match, threshold %.0f)  Ctrl-C/ESC to stop" % thresh)
    state = None            # confirmed "ok"/"no"/None
    pend = None; stable = 0
    last_print = 0.0
    try:
        while True:
            arr = picam2.capture_array()
            gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
            faces = casc.detectMultiScale(gray, 1.2, 5, minSize=(70, 70))
            face = _largest_face(faces)
            match, score = False, None
            if face is not None:
                x, y, w, h = face
                crop = cv2.resize(gray[y:y + h, x:x + w], FACE_SZ)
                label, score = rec.predict(crop)       # LBPH: lower distance = better
                match = (score <= thresh)

            # debounced state change -> audible cue + stdout
            cur = None if score is None else ("ok" if match else "no")
            if cur == pend:
                stable += 1
            else:
                pend = cur; stable = 1
            if stable >= 2 and cur != state:
                state = cur
                if cur == "ok":
                    _beep("ok")
                elif cur == "no":
                    _beep("no")
            if score is not None and time.time() - last_print > 0.4:
                sys.stdout.write("\r d=%5.0f  %-8s (thresh %.0f)   " %
                                 (score, "MATCH" if match else "no match", thresh))
                sys.stdout.flush()
                last_print = time.time()

            surf = pygame.transform.scale(
                pygame.image.frombuffer(arr.tobytes(), (arr.shape[1], arr.shape[0]), "RGB"), (W, H))
            screen.blit(surf, (0, 0))
            sx, sy = W / arr.shape[1], H / arr.shape[0]
            if face is not None:
                x, y, w, h = face
                col = (60, 235, 90) if match else (235, 60, 60)
                pygame.draw.rect(screen, col, (int(x * sx), int(y * sy), int(w * sx), int(h * sy)), 2)
            screen.fill(acc, (0, 0, W, 14))
            screen.blit(f_big.render("VERIFY", True, (0, 0, 0)), (5, -1))
            if score is None:
                stat = "no face"
            else:
                stat = ("MATCH" if match else "NO MATCH") + "  d=%.0f / %.0f" % (score, thresh)
            col = (120, 235, 140) if match else (235, 120, 120)
            screen.blit(f_big.render(stat, True, col), (6, H - 30))
            screen.blit(f_sml.render("lower d = better   ESC quit", True, (200, 200, 200)), (6, H - 13))
            pygame.display.flip()
            for e in pygame.event.get():
                if e.type == pygame.QUIT or (e.type == pygame.KEYDOWN and e.key in (pygame.K_ESCAPE, pygame.K_BACKQUOTE)):
                    raise KeyboardInterrupt
            clock.tick(15)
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


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "probe"
    if cmd == "probe":
        return _probe() or 0
    if cmd == "enroll":
        return enroll()
    if cmd == "verify":
        return verify()
    if cmd == "thresh":
        if len(sys.argv) > 2:
            os.makedirs(FACE_DIR, exist_ok=True)
            open(THRESH_FILE, "w").write(str(float(sys.argv[2])))
            print("threshold set to", sys.argv[2])
        else:
            print("current threshold:", _read_thresh())
        return 0
    print("usage: tr-face-cardputerzero.py [probe|enroll|verify|thresh <N>]"); return 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        sys.stderr.write("face: %r\n" % e)
        sys.exit(1)
