#!/usr/bin/env python3
"""
Tunnel R.A.T. - mic recorder (CardputerZero, ES8389 mic via PipeWire).

  tr-mic-cardputerzero.py probe     # list capture devices/sources, exit
  tr-mic-cardputerzero.py           # recorder UI on the panel

Records WAV to /opt/tunnel-rat/captures/audio/ (shows up in the media player).
Audio runs as the login user through PipeWire (root has no PipeWire session).

Keys:  OK/Space = start/stop   ESC/` = quit
"""
import os, sys, time, subprocess, datetime

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
os.environ.setdefault("SDL_VIDEODRIVER", "kmsdrm")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("SDL_KMSDRM_DEVICE_INDEX", "1")

W, H = 320, 170
SAVE_DIR = "/opt/tunnel-rat/captures/audio"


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


def _user_prefix():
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


def _have(tool):
    return bool(subprocess.run(["bash", "-lc", "command -v %s" % tool],
                               capture_output=True, text=True).stdout.strip())


def _rec_cmd(path):
    pre = _user_prefix()
    if _have("pw-record"):
        return pre + ["pw-record", "--rate", "44100", "--channels", "1", path]
    return pre + ["arecord", "-q", "-f", "S16_LE", "-r", "44100", "-c", "1", "-D", "default", path]


def _probe():
    print("== Tunnel R.A.T. mic probe ==")
    print("-- arecord -l --")
    print(subprocess.run(_user_prefix() + ["arecord", "-l"], capture_output=True, text=True).stdout.strip()
          or "(none / arecord missing)")
    print("-- pipewire sources --")
    out = subprocess.run(_user_prefix() + ["pactl", "list", "short", "sources"],
                         capture_output=True, text=True).stdout.strip()
    print(out or "(pactl unavailable)")
    print("-- recorder tool --")
    print("pw-record" if _have("pw-record") else ("arecord" if _have("arecord") else "NONE - install pipewire-bin or alsa-utils"))


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "probe":
        return _probe() or 0

    os.makedirs(SAVE_DIR, exist_ok=True)
    # recording runs as the login user (PipeWire), so the save dir must be theirs
    if os.geteuid() == 0:
        import pwd
        u = os.environ.get("SUDO_USER") or "pi"
        try:
            pw = pwd.getpwnam(u)
            os.chown(SAVE_DIR, pw.pw_uid, pw.pw_gid)
        except Exception:
            pass
    import pygame
    acc = _theme()
    pygame.display.init(); pygame.font.init()
    screen = pygame.display.set_mode((W, H)); pygame.mouse.set_visible(False)
    f_big = pygame.font.SysFont("dejavusansmono", 20, bold=True)
    f_med = pygame.font.SysFont("dejavusansmono", 12)
    f_sml = pygame.font.SysFont("dejavusansmono", 10)
    clock = pygame.time.Clock()

    proc = None
    rec_path = None
    rec_start = 0.0
    last = ""

    def start():
        nonlocal proc, rec_path, rec_start
        rec_path = os.path.join(SAVE_DIR, "REC_%s.wav" % _stamp())
        try:
            proc = subprocess.Popen(_rec_cmd(rec_path), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            rec_start = time.time()
        except Exception:
            proc = None

    def stop():
        nonlocal proc, last
        if proc:
            try:
                proc.terminate(); proc.wait(2)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
            last = os.path.basename(rec_path) if rec_path else ""
            proc = None

    try:
        while True:
            recording = proc is not None and proc.poll() is None
            screen.fill((8, 8, 10))
            screen.fill(acc, (0, 0, W, 16))
            screen.blit(f_big.render("MIC", True, (0, 0, 0)), (6, -2))
            if recording:
                t = int(time.time() - rec_start)
                # pulsing record dot
                if int(time.time() * 2) % 2 == 0:
                    pygame.draw.circle(screen, (235, 40, 40), (W // 2 - 60, H // 2), 10)
                screen.blit(f_big.render("REC %d:%02d" % (t // 60, t % 60), True, (235, 90, 90)),
                            (W // 2 - 40, H // 2 - 14))
                screen.blit(f_sml.render("OK/Space = stop", True, (200, 200, 200)), (6, H - 13))
            else:
                screen.blit(f_med.render("OK/Space = record", True, (235, 235, 235)), (W // 2 - 70, H // 2 - 8))
                if last:
                    screen.blit(f_sml.render("saved " + last[:40], True, (120, 200, 120)), (6, H - 26))
                screen.blit(f_sml.render("ESC = quit", True, (200, 200, 200)), (6, H - 13))
            pygame.display.flip()

            for e in pygame.event.get():
                if e.type == pygame.QUIT:
                    raise KeyboardInterrupt
                if e.type != pygame.KEYDOWN:
                    continue
                if e.key in (pygame.K_ESCAPE, pygame.K_BACKQUOTE):
                    raise KeyboardInterrupt
                elif e.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
                    if recording:
                        stop()
                    else:
                        start()
            clock.tick(15)
    except KeyboardInterrupt:
        pass
    finally:
        stop()
        try:
            pygame.display.quit(); pygame.quit()
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        sys.stderr.write("mic: %r\n" % e)
        sys.exit(1)
