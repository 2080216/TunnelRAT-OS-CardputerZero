#!/usr/bin/env python3
"""
Tunnel R.A.T. - themed terminal (CardputerZero)
Runs any command in a PTY and renders its text over the TUNNEL R.A.T. wallpaper,
so tools no longer drop to a black console.  Keys are forwarded to the child;
the child (TUI / helper) exits on its own 'q'/backtick and we come back to HOME.

    tr-term-cardputerzero.py [--title TEXT] -- CMD [ARG...]
"""
import os, sys, pty, select, signal, struct, fcntl, termios, errno
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
os.environ.setdefault("SDL_VIDEODRIVER", "kmsdrm")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("SDL_KMSDRM_DEVICE_INDEX", "1")
import pygame

INSTALL = "/opt/tunnel-rat"
BG_IMG = INSTALL + "/web/tr-home-bg-cardputerzero.png"
W, H = 320, 170

# ---- args ----
title = "TUNNEL R.A.T."
argv = sys.argv[1:]
if argv and argv[0] == "--title":
    title = argv[1]; argv = argv[2:]
if argv and argv[0] == "--":
    argv = argv[1:]
if not argv:
    argv = ["/bin/sh"]


def theme_color():
    try:
        for ln in open(INSTALL + "/theme.conf"):
            if ln.startswith("color="):
                r, g, b = [int(x) for x in ln.split("=", 1)[1].split(",")]
                return (r, g, b)
    except Exception:
        pass
    return (235, 60, 60)


def lighten(c, f=0.5):
    return tuple(min(255, int(v + (255 - v) * f)) for v in c)


ACC = theme_color()
ACC_HI = lighten(ACC)
FG = (220, 225, 220)
DIM = (120, 125, 120)


def main():
    pygame.display.init(); pygame.font.init()
    screen = pygame.display.set_mode((W, H))
    pygame.mouse.set_visible(False)
    try:
        bg = pygame.image.load(BG_IMG).convert()
        bg = pygame.transform.smoothscale(bg, (W, H))
    except Exception:
        bg = pygame.Surface((W, H)); bg.fill((10, 12, 10))
    # darken the wallpaper so text stays legible but the rat still shows through
    shade = pygame.Surface((W, H)); shade.fill((0, 0, 0)); shade.set_alpha(165)

    font = pygame.font.SysFont("dejavusansmono", 11)
    cw = font.size("M")[0] or 6
    ch = font.get_linesize()
    TOPBAR = 15
    cols = max(20, W // cw)
    rows = max(6, (H - TOPBAR) // ch)

    # pyte gives us a proper VT screen; fall back to a plain scrolling log
    try:
        import pyte
        vt = pyte.Screen(cols, rows); stream = pyte.ByteStream(vt)
        use_pyte = True
    except Exception:
        vt = None; stream = None; use_pyte = False
        log = []

    pid, fd = pty.fork()
    if pid == 0:                     # child
        os.environ["TERM"] = "linux"
        os.environ["COLUMNS"] = str(cols); os.environ["LINES"] = str(rows)
        try:
            os.execvp(argv[0], argv)
        except Exception:
            os.write(2, ("cannot run %r\n" % argv).encode()); os._exit(127)
    # parent
    try:
        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, W, H))
    except Exception:
        pass

    def send(b):
        try:
            os.write(fd, b)
        except OSError:
            pass

    KEYMAP = {pygame.K_RETURN: b"\r", pygame.K_KP_ENTER: b"\r",
              pygame.K_BACKSPACE: b"\x7f", pygame.K_TAB: b"\t",
              pygame.K_UP: b"\x1b[A", pygame.K_DOWN: b"\x1b[B",
              pygame.K_RIGHT: b"\x1b[C", pygame.K_LEFT: b"\x1b[D",
              pygame.K_ESCAPE: b"`"}     # Cardputer ESC -> backtick (TUI 'back')

    tiny = pygame.font.SysFont("dejavusansmono", 9)
    clock = pygame.time.Clock()
    alive = True
    title_s = tiny.render(title[:40], True, ACC_HI)

    def draw():
        screen.blit(bg, (0, 0)); screen.blit(shade, (0, 0))
        pygame.draw.rect(screen, (0, 0, 0), (0, 0, W, TOPBAR))
        pygame.draw.line(screen, ACC, (0, TOPBAR - 1), (W, TOPBAR - 1), 1)
        screen.blit(title_s, (4, 2))
        hint = tiny.render("Esc/` back", True, DIM)
        screen.blit(hint, hint.get_rect(topright=(W - 3, 2)))
        if use_pyte:
            y = TOPBAR
            for li, line in enumerate(vt.display):
                x = 0
                # per-cell so reverse-video (menu selection) shows as an accent bar
                buf = vt.buffer[li]
                run_txt = ""; run_rev = False; run_x = 0
                def flush(rx, txt, rev):
                    if not txt:
                        return
                    if rev:
                        pygame.draw.rect(screen, ACC, (rx * cw, y, len(txt) * cw, ch))
                        screen.blit(font.render(txt, True, (10, 10, 10)), (rx * cw, y))
                    else:
                        screen.blit(font.render(txt, True, FG), (rx * cw, y))
                for cx in range(cols):
                    cell = buf[cx]
                    rev = bool(getattr(cell, "reverse", False))
                    chr_ = cell.data or " "
                    if rev != run_rev:
                        flush(run_x, run_txt, run_rev)
                        run_txt = chr_; run_rev = rev; run_x = cx
                    else:
                        run_txt += chr_
                flush(run_x, run_txt, run_rev)
                y += ch
        else:
            y = TOPBAR
            for line in log[-rows:]:
                screen.blit(font.render(line[:cols], True, FG), (0, y)); y += ch
        pygame.display.flip()

    partial = b""
    while alive:
        for e in pygame.event.get():
            if e.type == pygame.QUIT:
                alive = False
            elif e.type == pygame.KEYDOWN:
                mods = pygame.key.get_mods()
                if (mods & pygame.KMOD_CTRL) and e.key == pygame.K_c:
                    send(b"\x03")
                elif e.key in KEYMAP:
                    send(KEYMAP[e.key])
                elif e.unicode and 32 <= ord(e.unicode[0]) < 127:
                    send(e.unicode.encode())
        # pump the child
        try:
            r, _, _ = select.select([fd], [], [], 0)
            if r:
                data = os.read(fd, 4096)
                if not data:
                    alive = False
                elif use_pyte:
                    stream.feed(data)
                else:
                    partial += data
                    while b"\n" in partial:
                        ln, partial = partial.split(b"\n", 1)
                        log.append(ln.decode("utf-8", "replace").replace("\r", ""))
        except OSError as ex:
            if ex.errno == errno.EIO:
                alive = False
        # has the child exited?
        try:
            wpid, _ = os.waitpid(pid, os.WNOHANG)
            if wpid == pid:
                alive = False
        except ChildProcessError:
            alive = False
        draw()
        clock.tick(30)

    try:
        os.kill(pid, signal.SIGTERM); os.waitpid(pid, 0)
    except Exception:
        pass
    pygame.quit()


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        sys.stderr.write("tr-term: %r\n" % e)
        sys.exit(1)
