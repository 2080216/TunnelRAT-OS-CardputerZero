#!/usr/bin/env python3
"""
Tunnel R.A.T. - media player (CardputerZero panel). Browse + play video/music
from the SD card. Music plays through mpv (routed to the ES8389 / Bluetooth via
tr-audio) with a now-playing screen; video hands the panel to mpv on DRM card1.
Replaces the old YouTube tile - fully offline, SD-card only.
"""
import os, sys, time, json, socket, subprocess

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
os.environ.setdefault("SDL_VIDEODRIVER", "kmsdrm")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("SDL_KMSDRM_DEVICE_INDEX", "1")

W, H = 320, 170
AUDIO_EXT = (".mp3", ".flac", ".wav", ".ogg", ".m4a", ".aac", ".opus", ".wma")
VIDEO_EXT = (".mp4", ".mkv", ".avi", ".webm", ".mov", ".m4v", ".mpg", ".mpeg", ".h264")
ROOTS = ["~/Media", "~/Music", "~/Videos", "~/Movies", "~/Downloads", "~/media", "~"]
GLOB_ROOTS = ["/media", "/mnt"]
AUDIO_SH = "/opt/tunnel-rat/tr-audio-cardputerzero.sh"


def _theme():
    try:
        for ln in open("/opt/tunnel-rat/theme.conf"):
            if ln.startswith("color="):
                r, g, b = [int(x) for x in ln.split("=", 1)[1].split(",")]
                return (r, g, b)
    except Exception:
        pass
    return (235, 60, 60)


def _opt(mod, *names):
    """Collect the pygame key constants that exist in this build (media keys vary)."""
    out = set()
    for n in names:
        v = getattr(mod, n, None)
        if v is not None:
            out.add(v)
    return out


def _user_prefix():
    """Command prefix to run as the login user through their PipeWire session.
    The player runs as root (launched from HOME) but root has no PipeWire session;
    audio + volume only reach the speaker/BT via the login user."""
    import pwd
    user = os.environ.get("SUDO_USER") or "pi"
    try:
        uid = pwd.getpwnam(user).pw_uid
    except Exception:
        uid = int(os.environ.get("SUDO_UID") or 1000)
    if os.geteuid() == uid:
        return []
    rt = "/run/user/%d" % uid
    return ["sudo", "-u", user, "env",
            "XDG_RUNTIME_DIR=%s" % rt, "PULSE_RUNTIME_PATH=%s/pulse" % rt]


def _mpv_base():
    """mpv prefix that plays through the login user's PipeWire (follows the active
    sink - ES8389 speaker or Bluetooth - automatically via --ao=pipewire)."""
    return _user_prefix() + ["mpv"]


def vol_change(what):
    """what: '5%+', '5%-' or 'mute'. Adjusts the PipeWire default sink as the login user."""
    try:
        if what == "mute":
            cmd = ["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"]
        else:
            cmd = ["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", what]
        subprocess.run(_user_prefix() + cmd, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=3)
    except Exception:
        pass


def vol_get():
    """returns (0..1 float or None, muted bool) for the default sink."""
    try:
        import re
        out = subprocess.run(_user_prefix() + ["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"],
                             capture_output=True, text=True, timeout=3).stdout
        m = re.search(r"([0-9]+\.[0-9]+)", out)
        return (float(m.group(1)) if m else None), ("MUTED" in out)
    except Exception:
        return None, False


def _volmsg():
    v, m = vol_get()
    if v is None:
        return "volume n/a"
    return "MUTED" if m else "Vol %d%%" % int(round(v * 100))


def scan():
    import glob
    seen, out = set(), []
    roots = [os.path.expanduser(r) for r in ROOTS]
    # HOME may run as root, so ~ is /root - also scan every real user's home
    for home in ["/root"] + glob.glob("/home/*"):
        roots.append(home)
        for sub in ("Media", "Music", "Videos", "Movies", "Downloads", "media"):
            roots.append(os.path.join(home, sub))
    for g in GLOB_ROOTS:
        try:
            for d in os.listdir(g):
                roots.append(os.path.join(g, d))
        except Exception:
            pass
    # camera / tool captures (recorded video + photos show up in the library)
    roots += ["/opt/tunnel-rat/captures/camera", "/opt/tunnel-rat/captures"]
    roots = list(dict.fromkeys(roots))
    for root in roots:
        if not os.path.isdir(root):
            continue
        base_depth = root.rstrip("/").count("/")
        for dirpath, dirs, files in os.walk(root):
            if dirpath.rstrip("/").count("/") - base_depth > 4:
                dirs[:] = []
                continue
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            for f in files:
                ext = os.path.splitext(f)[1].lower()
                kind = "audio" if ext in AUDIO_EXT else "video" if ext in VIDEO_EXT else None
                if not kind:
                    continue
                if f.startswith("tr-"):          # skip boot/intro/static system assets
                    continue
                p = os.path.realpath(os.path.join(dirpath, f))
                if p in seen or not os.path.exists(p):
                    continue
                seen.add(p)
                out.append((kind, p, f))
            if len(out) > 800:
                break
    out.sort(key=lambda t: (t[0], t[2].lower()))
    return out


class Mpv:
    """headless mpv controlled over a JSON IPC socket (music playback)."""
    def __init__(self):
        self.sock_path = "/tmp/tr-mpv-%d.sock" % os.getpid()
        try:
            os.unlink(self.sock_path)
        except OSError:
            pass
        self.proc = subprocess.Popen(
            _mpv_base() + ["--no-video", "--idle=yes", "--really-quiet", "--no-terminal",
             "--ao=pipewire", "--input-ipc-server=" + self.sock_path],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.s = None
        for _ in range(50):
            try:
                self.s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                self.s.connect(self.sock_path)
                self.s.settimeout(0.2)
                break
            except OSError:
                self.s = None
                time.sleep(0.05)

    def _send(self, cmd):
        if not self.s:
            return None
        try:
            self.s.send((json.dumps({"command": cmd}) + "\n").encode())
        except OSError:
            return None

    def get(self, prop):
        if not self.s:
            return None
        try:
            self.s.send((json.dumps({"command": ["get_property", prop], "request_id": 1}) + "\n").encode())
            buf = b""
            t0 = time.time()
            while time.time() - t0 < 0.25:
                try:
                    buf += self.s.recv(4096)
                except OSError:
                    break
                for line in buf.split(b"\n"):
                    if not line.strip():
                        continue
                    try:
                        m = json.loads(line)
                    except Exception:
                        continue
                    if m.get("request_id") == 1 and "data" in m:
                        return m["data"]
        except OSError:
            return None
        return None

    def load(self, paths):
        if not paths:
            return
        self._send(["loadfile", paths[0], "replace"])
        for p in paths[1:]:
            self._send(["loadfile", p, "append"])

    def pause_toggle(self):
        self._send(["cycle", "pause"])

    def seek(self, secs):
        self._send(["seek", secs])

    def next(self):
        self._send(["playlist-next", "weak"])

    def prev(self):
        self._send(["playlist-prev", "weak"])

    def stop(self):
        try:
            self._send(["quit"])
        except Exception:
            pass
        try:
            self.proc.terminate()
            self.proc.wait(2)
        except Exception:
            pass
        try:
            self.s.close()
        except Exception:
            pass
        try:
            os.unlink(self.sock_path)
        except OSError:
            pass


def fmt(t):
    if t is None or t < 0:
        return "--:--"
    t = int(t)
    return "%d:%02d" % (t // 60, t % 60)


def main():
    import pygame
    acc = _theme()
    pygame.display.init(); pygame.font.init()
    screen = pygame.display.set_mode((W, H))
    pygame.mouse.set_visible(False)
    f_big = pygame.font.SysFont("dejavusansmono", 16, bold=True)
    f_med = pygame.font.SysFont("dejavusansmono", 12)
    f_sml = pygame.font.SysFont("dejavusansmono", 10)
    clock = pygame.time.Clock()

    # Cardputer silkscreen map (red layer): F/X/Z/C arrows, Q/W/E transport, A/S/D volume.
    # Bind BOTH the letter and the real arrow/media keycode so it works whichever the
    # keyboard emits.
    K = pygame
    sys.path.insert(0, "/opt/tunnel-rat")
    try:
        import tr_keymap as KM            # shared device-wide keymap
        UP, DOWN, LEFT, RIGHT = KM.UP, KM.DOWN, KM.LEFT, KM.RIGHT
        PLAY, NEXTK, PREVK = KM.PLAY, KM.NEXTK, KM.PREVK
        MUTEK, VOLDN, VOLUP = KM.MUTEK, KM.VOLDN, KM.VOLUP
        SELK, BACK = KM.ENTER, KM.BACK
    except Exception:                     # fallback: identical inline sets
        UP    = {K.K_UP, K.K_f}
        DOWN  = {K.K_DOWN, K.K_x}
        LEFT  = {K.K_LEFT, K.K_z}
        RIGHT = {K.K_RIGHT, K.K_c}
        PLAY  = {K.K_SPACE, K.K_q} | _opt(K, "K_AUDIOPLAY", "K_MEDIASELECT")
        NEXTK = {K.K_e, K.K_n} | _opt(K, "K_AUDIONEXT")
        PREVK = {K.K_w, K.K_p} | _opt(K, "K_AUDIOPREV")
        MUTEK = {K.K_a} | _opt(K, "K_AUDIOMUTE")
        VOLDN = {K.K_s} | _opt(K, "K_VOLUMEDOWN")
        VOLUP = {K.K_d} | _opt(K, "K_VOLUMEUP")
        SELK  = {K.K_RETURN, K.K_KP_ENTER}
        BACK  = {K.K_ESCAPE, K.K_BACKQUOTE}

    items = scan()
    sel, top = 0, 0
    ROWH = 15
    VIS = (H - 34) // ROWH

    def draw_browser(msg=""):
        nonlocal top
        screen.fill((8, 8, 10))
        screen.fill(acc, (0, 0, W, 16))
        screen.blit(f_big.render("RAT JUKEBOX", True, (0, 0, 0)), (6, 0))
        screen.blit(f_sml.render("%d files" % len(items), True, (0, 0, 0)), (W - 60, 3))
        if not items:
            screen.blit(f_med.render("No media found.", True, (230, 230, 230)), (8, 40))
            screen.blit(f_sml.render("Put files in ~/Media, ~/Music, ~/Videos", True, (150, 150, 150)), (8, 58))
            screen.blit(f_sml.render("or on a USB/SD mount under /media.", True, (150, 150, 150)), (8, 70))
        else:
            if sel < top:
                top = sel
            elif sel >= top + VIS:
                top = sel - VIS + 1
            y = 20
            for i in range(top, min(len(items), top + VIS)):
                kind, path, name = items[i]
                on = (i == sel)
                if on:
                    screen.fill((40, 40, 48), (2, y - 1, W - 4, ROWH))
                    screen.fill(acc, (2, y - 1, 2, ROWH))
                tag = "music" if kind == "audio" else "video"
                col = (255, 255, 255) if on else (170, 170, 170)
                screen.blit(f_sml.render("[%s]" % tag, True, acc if on else (120, 120, 120)), (8, y))
                screen.blit(f_med.render(name[:40], True, col), (52, y - 1))
                y += ROWH
        bar = msg or "F/X pick   OK play   A/S/D vol   ESC quit"
        screen.blit(f_sml.render(bar[:52], True, (150, 150, 150)), (6, H - 12))
        pygame.display.flip()

    def now_playing(mpv, playlist, start_idx):
        """music now-playing screen; returns when user hits Esc."""
        while True:
            paused = bool(mpv.get("pause"))
            pos = mpv.get("time-pos")
            dur = mpv.get("duration")
            title = mpv.get("media-title") or os.path.basename(playlist[min(start_idx, len(playlist) - 1)])
            screen.fill((8, 8, 10))
            screen.fill(acc, (0, 0, W, 16))
            screen.blit(f_big.render("NOW PLAYING", True, (0, 0, 0)), (6, 0))
            screen.blit(f_med.render(str(title)[:38], True, (235, 235, 235)), (8, 36))
            # progress bar
            frac = (pos / dur) if (pos and dur) else 0.0
            screen.fill((40, 40, 48), (8, 78, W - 16, 8))
            screen.fill(acc, (8, 78, int((W - 16) * max(0.0, min(1.0, frac))), 8))
            screen.blit(f_sml.render("%s / %s" % (fmt(pos), fmt(dur)), True, (200, 200, 200)), (8, 92))
            screen.blit(f_big.render("|| PAUSED" if paused else "> PLAYING", True, acc), (8, 110))
            screen.blit(f_sml.render("Q pause  Z/C seek  W/E track  A/S/D vol  ESC back", True, (150, 150, 150)), (6, H - 12))
            pygame.display.flip()
            for e in pygame.event.get():
                if e.type == pygame.QUIT:
                    return
                if e.type == pygame.KEYDOWN:
                    if e.key in BACK:
                        return
                    elif e.key in PLAY:
                        mpv.pause_toggle()
                    elif e.key in LEFT:
                        mpv.seek(-10)
                    elif e.key in RIGHT:
                        mpv.seek(10)
                    elif e.key in (NEXTK | DOWN):
                        mpv.next()
                    elif e.key in (PREVK | UP):
                        mpv.prev()
                    elif e.key in VOLUP:
                        vol_change("5%+")
                    elif e.key in VOLDN:
                        vol_change("5%-")
                    elif e.key in MUTEK:
                        vol_change("mute")
            clock.tick(10)

    def play_video(path):
        nonlocal screen
        pygame.display.quit()
        subprocess.call(_mpv_base() + ["--vo=drm", "--drm-device=/dev/dri/card1", "--fullscreen",
                         "--really-quiet", "--ao=pipewire", path])
        pygame.display.init()
        screen = pygame.display.set_mode((W, H))
        pygame.mouse.set_visible(False)

    draw_browser()
    while True:
        for e in pygame.event.get():
            if e.type == pygame.QUIT:
                return
            if e.type != pygame.KEYDOWN:
                continue
            if e.key in BACK:
                return
            if e.key in VOLUP:
                vol_change("5%+"); draw_browser(_volmsg()); continue
            elif e.key in VOLDN:
                vol_change("5%-"); draw_browser(_volmsg()); continue
            elif e.key in MUTEK:
                vol_change("mute"); draw_browser(_volmsg()); continue
            if not items:
                continue
            if e.key in DOWN:
                sel = (sel + 1) % len(items); draw_browser()
            elif e.key in UP:
                sel = (sel - 1) % len(items); draw_browser()
            elif e.key in (SELK | PLAY):
                kind, path, name = items[sel]
                if kind == "video":
                    draw_browser("loading video ...")
                    play_video(path)
                    draw_browser()
                else:
                    # build a playlist of the audio files in the same folder, starting here
                    folder = os.path.dirname(path)
                    pl = [p for (k, p, n) in items if k == "audio" and os.path.dirname(p) == folder]
                    if path in pl:
                        i0 = pl.index(path)
                        pl = pl[i0:] + pl[:i0]
                    else:
                        pl = [path]
                    draw_browser("starting mpv ...")
                    mpv = Mpv()
                    mpv.load(pl)
                    now_playing(mpv, pl, 0)
                    mpv.stop()
                    draw_browser()
        clock.tick(30)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        sys.stderr.write("media: %r\n" % e)
        try:
            import pygame
            pygame.quit()
        except Exception:
            pass
        sys.exit(1)
