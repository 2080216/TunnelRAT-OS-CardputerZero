#!/usr/bin/env python3
"""
Tunnel R.A.T. - photo gallery / JPG viewer (CardputerZero).

Browse every image under captures/ (camera, trapcam, docs, qr...) with a live
preview, then open one full-screen. Newest first.

Keys (list):    F/X up-down   OK view   D delete   ESC quit
Keys (viewer):  Z/<- prev   C/-> next   F fit/1:1   ESC back to list
"""
import os, sys, glob, datetime

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
os.environ.setdefault("SDL_VIDEODRIVER", "kmsdrm")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("SDL_KMSDRM_DEVICE_INDEX", "1")

W, H = 320, 170
ROOT = "/opt/tunnel-rat/captures"
EXT = (".jpg", ".jpeg", ".png", ".bmp")


def _theme():
    try:
        for ln in open("/opt/tunnel-rat/theme.conf"):
            if ln.startswith("color="):
                return tuple(int(x) for x in ln.split("=", 1)[1].split(","))
    except Exception:
        pass
    return (235, 60, 60)


def scan():
    out = []
    for p in glob.glob(os.path.join(ROOT, "**", "*"), recursive=True):
        if os.path.splitext(p)[1].lower() in EXT and os.path.isfile(p):
            try:
                out.append((p, os.path.getmtime(p)))
            except Exception:
                pass
    out.sort(key=lambda t: t[1], reverse=True)       # newest first
    return [p for p, _ in out]


def _load(pygame, path, box):
    try:
        img = pygame.image.load(path)
    except Exception:
        try:
            from PIL import Image
            im = Image.open(path).convert("RGB")
            img = pygame.image.frombuffer(im.tobytes(), im.size, "RGB")
        except Exception:
            return None
    iw, ih = img.get_size()
    bw, bh = box
    s = min(bw / iw, bh / ih)
    try:
        return pygame.transform.smoothscale(img, (max(1, int(iw * s)), max(1, int(ih * s))))
    except Exception:
        return pygame.transform.scale(img, (max(1, int(iw * s)), max(1, int(ih * s))))


def main():
    import pygame
    acc = _theme()
    pygame.display.init(); pygame.font.init()
    screen = pygame.display.set_mode((W, H)); pygame.mouse.set_visible(False)
    f_b = pygame.font.SysFont("dejavusansmono", 13, bold=True)
    f = pygame.font.SysFont("dejavusansmono", 10)
    clock = pygame.time.Clock()

    files = scan()
    sel, top = 0, 0
    ROWH = 12
    VIS = (H - 20) // ROWH
    mode = "list"
    prev_cache = {}
    full_cache = {}

    def tag(p):
        return os.path.basename(os.path.dirname(p))[:6]

    def draw_list(msg=""):
        nonlocal top
        screen.fill((8, 8, 10))
        screen.fill(acc, (0, 0, W, 15))
        screen.blit(f_b.render("GALLERY", True, (0, 0, 0)), (5, -1))
        screen.blit(f.render("%d" % len(files), True, (0, 0, 0)), (W - 30, 2))
        if not files:
            screen.blit(f.render("no images in captures/ yet", True, (210, 210, 210)), (8, 40))
            pygame.display.flip(); return
        if sel < top:
            top = sel
        elif sel >= top + VIS:
            top = sel - VIS + 1
        y = 18
        for i in range(top, min(len(files), top + VIS)):
            on = i == sel
            if on:
                screen.fill((40, 40, 48), (2, y - 1, 158, ROWH))
            nm = os.path.basename(files[i])
            screen.blit(f.render("[%s]" % tag(files[i]), True, acc if on else (110, 110, 110)), (5, y))
            screen.blit(f.render(nm[:16], True, (255, 255, 255) if on else (170, 170, 170)), (46, y))
            y += ROWH
        # live preview of the selected image on the right
        p = files[sel]
        if p not in prev_cache:
            prev_cache[p] = _load(pygame, p, (152, H - 34))
        pv = prev_cache[p]
        if pv:
            screen.blit(pv, (164 + (152 - pv.get_width()) // 2, 18 + (H - 34 - pv.get_height()) // 2))
        else:
            screen.blit(f.render("(can't load)", True, (200, 120, 120)), (170, 80))
        screen.blit(f.render(msg or "OK view  D del  ESC quit", True, (150, 150, 150)), (164, H - 12))
        pygame.display.flip()

    def draw_view(fit=True):
        p = files[sel]
        key = (p, fit)
        if key not in full_cache:
            full_cache[key] = _load(pygame, p, (W, H) if fit else (W * 2, H * 2))
        img = full_cache[key]
        screen.fill((0, 0, 0))
        if img:
            screen.blit(img, ((W - img.get_width()) // 2, (H - img.get_height()) // 2))
        else:
            screen.blit(f.render("can't load image", True, (220, 120, 120)), (90, 80))
        screen.blit(f.render("%d/%d  %s" % (sel + 1, len(files), os.path.basename(p)[:30]),
                             True, (235, 235, 235)), (4, 2))
        screen.blit(f.render("Z/C prev-next  ESC back", True, (150, 150, 150)), (4, H - 12))
        pygame.display.flip()

    draw_list()
    fit = True
    try:
        while True:
            if mode == "list":
                for e in pygame.event.get():
                    if e.type == pygame.QUIT:
                        raise KeyboardInterrupt
                    if e.type != pygame.KEYDOWN:
                        continue
                    if e.key in (pygame.K_ESCAPE, pygame.K_BACKQUOTE, pygame.K_q):
                        raise KeyboardInterrupt
                    if not files:
                        continue
                    if e.key in (pygame.K_DOWN, pygame.K_x):
                        sel = (sel + 1) % len(files); draw_list()
                    elif e.key in (pygame.K_UP, pygame.K_f):
                        sel = (sel - 1) % len(files); draw_list()
                    elif e.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
                        mode = "view"; fit = True; draw_view(fit)
                    elif e.key == pygame.K_d:
                        try:
                            os.remove(files[sel]); prev_cache.pop(files[sel], None)
                            files.pop(sel); sel = min(sel, len(files) - 1)
                        except Exception:
                            pass
                        draw_list("deleted")
            else:
                for e in pygame.event.get():
                    if e.type == pygame.QUIT:
                        raise KeyboardInterrupt
                    if e.type != pygame.KEYDOWN:
                        continue
                    if e.key in (pygame.K_ESCAPE, pygame.K_BACKQUOTE):
                        mode = "list"; draw_list()
                    elif e.key in (pygame.K_RIGHT, pygame.K_c, pygame.K_DOWN):
                        sel = (sel + 1) % len(files); fit = True; draw_view(fit)
                    elif e.key in (pygame.K_LEFT, pygame.K_z, pygame.K_UP):
                        sel = (sel - 1) % len(files); fit = True; draw_view(fit)
                    elif e.key == pygame.K_f:
                        fit = not fit; draw_view(fit)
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
        sys.stderr.write("gallery: %r\n" % e)
        sys.exit(1)
