#!/usr/bin/env python3
"""
Tunnel R.A.T. - Sub-GHz Waterfall / Analyzer  (CardputerZero)
RTL-SDR spectrum sweep + scrolling waterfall on the 320x170 panel, for the ISM
bands (315 / 433 / 868 / 915 MHz) and any custom range. RX only - finds and
measures signals; it does not transmit (no jam/replay - that needs a TX radio).

Keys:  F/X band   Z/C gain -/+   [ / ] narrow / widen span   p log peak
       g pause    Esc/` quit
"""
import os, sys, subprocess, time, collections
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
os.environ.setdefault("SDL_VIDEODRIVER", "kmsdrm")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("SDL_KMSDRM_DEVICE_INDEX", "1")
import pygame

W, H = 320, 170
INSTALL = "/opt/tunnel-rat"
LOGDIR = INSTALL + "/captures/subghz"
BANDS = [("433.92", 433.92), ("315", 315.00), ("868.3", 868.30), ("915", 915.00)]
SPANS = [1.0, 2.0, 4.0]            # MHz total width around the centre


def theme():
    try:
        for ln in open(INSTALL + "/theme.conf"):
            if ln.startswith("color="):
                r, g, b = [int(x) for x in ln.split("=", 1)[1].split(",")]
                return (r, g, b)
    except Exception:
        pass
    return (235, 60, 60)


ACC = theme()


def have(c):
    from shutil import which
    return which(c) is not None


def db_color(db, lo=-50, hi=0):
    """map dB to a heat colour tinted toward the theme accent."""
    t = max(0.0, min(1.0, (db - lo) / (hi - lo)))
    # dark -> accent -> white
    if t < 0.5:
        k = t / 0.5
        return (int(ACC[0] * k), int(ACC[1] * k), int(ACC[2] * k))
    k = (t - 0.5) / 0.5
    return (int(ACC[0] + (255 - ACC[0]) * k),
            int(ACC[1] + (255 - ACC[1]) * k),
            int(ACC[2] + (255 - ACC[2]) * k))


def sweep(center, span, gain):
    """one rtl_power pass -> list of (mhz, db) across the span."""
    lo = center - span / 2.0
    hi = center + span / 2.0
    step_khz = max(2, int(span * 1000 / 200))   # ~200 bins across the span
    cmd = ["rtl_power", "-f", "%.3fM:%.3fM:%dk" % (lo, hi, step_khz),
           "-g", str(gain), "-i", "1", "-1", "-"]
    pts = []
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=8)
        for line in r.stdout.splitlines():
            f = [x.strip() for x in line.split(",")]
            if len(f) < 7:
                continue
            f_lo = float(f[2]); f_step = float(f[4])
            dbs = f[6:]
            for i, d in enumerate(dbs):
                try:
                    pts.append(((f_lo + i * f_step) / 1e6, float(d)))
                except ValueError:
                    pass
    except Exception:
        pass
    return pts


def to_columns(pts, lo, hi, n):
    """bin (mhz,db) points into n columns -> max dB per column."""
    cols = [-120.0] * n
    if hi <= lo:
        return cols
    for mhz, db in pts:
        x = int((mhz - lo) / (hi - lo) * n)
        if 0 <= x < n and db > cols[x]:
            cols[x] = db
    # fill gaps
    last = -90.0
    for i in range(n):
        if cols[i] < -110:
            cols[i] = last
        else:
            last = cols[i]
    return cols


def main():
    pygame.display.init(); pygame.font.init()
    scr = pygame.display.set_mode((W, H))
    pygame.mouse.set_visible(False)
    f9 = pygame.font.SysFont("dejavusansmono", 9)
    f12 = pygame.font.SysFont("dejavusansmono", 12, bold=True)
    clock = pygame.time.Clock()

    if not have("rtl_power"):
        scr.fill((8, 8, 10))
        scr.blit(f12.render("rtl_power not installed", True, ACC), (10, 60))
        scr.blit(f9.render("run: sudo bash tr-sdr-install-cardputerzero.sh", True, (200, 200, 200)), (10, 84))
        scr.blit(f9.render("Esc to exit", True, (120, 120, 120)), (10, 104))
        pygame.display.flip()
        _wait_exit()
        return

    bi, si, gain = 0, 1, 30
    TOP = 14
    SPEC_H = 58
    WF_Y = TOP + SPEC_H + 2
    WF_H = H - WF_Y
    wf = pygame.Surface((W, WF_H))
    wf.fill((6, 6, 8))
    peaks = collections.deque(maxlen=4)
    paused = False
    cols = [-90.0] * W

    def center_span():
        return BANDS[bi][1], SPANS[si]

    def draw():
        scr.fill((6, 6, 8))
        center, span = center_span()
        lo, hi = center - span / 2, center + span / 2
        # header
        pygame.draw.rect(scr, (0, 0, 0), (0, 0, W, TOP))
        pygame.draw.line(scr, ACC, (0, TOP - 1), (W, TOP - 1), 1)
        scr.blit(f9.render("SUB-GHZ  %s MHz  +/-%.1f  g%d%s" %
                 (BANDS[bi][0], span / 2, gain, "  PAUSED" if paused else ""), True, ACC), (3, 2))
        # peak readout
        if cols:
            pk = max(range(W), key=lambda x: cols[x])
            pkf = lo + (pk / W) * (hi - lo)
            scr.blit(f9.render("peak %.3f MHz  %.0f dB" % (pkf, cols[pk]), True, (235, 235, 235)),
                     (W - 150, 2))
            pygame.draw.line(scr, (255, 255, 255), (pk, TOP), (pk, TOP + SPEC_H), 1)
        # spectrum (top)
        base = TOP + SPEC_H
        for x in range(W):
            db = cols[x]
            h = int(max(0, min(SPEC_H, (db + 60) / 60 * SPEC_H)))
            pygame.draw.line(scr, db_color(db), (x, base), (x, base - h))
        # waterfall (scrolling)
        scr.blit(wf, (0, WF_Y))
        # band scale ticks
        for frac, lab in ((0, "%.1f" % lo), (0.5, "%.2f" % center), (1.0, "%.1f" % hi)):
            x = int(frac * (W - 1))
            t = f9.render(lab, True, (150, 150, 150))
            scr.blit(t, t.get_rect(midbottom=(min(max(14, x), W - 14), H - 1)))
        pygame.display.flip()

    def push_waterfall():
        row = pygame.Surface((W, 1))
        for x in range(W):
            row.set_at((x, 0), db_color(cols[x]))
        wf.scroll(0, 1)
        wf.blit(row, (0, 0))

    draw()
    last = 0
    running = True
    while running:
        for e in pygame.event.get():
            if e.type == pygame.QUIT:
                running = False
            elif e.type == pygame.KEYDOWN:
                k = e.key
                if k in (pygame.K_ESCAPE, pygame.K_BACKQUOTE, pygame.K_q):
                    running = False
                elif k in (pygame.K_f, pygame.K_UP):
                    bi = (bi - 1) % len(BANDS); draw()
                elif k in (pygame.K_x, pygame.K_DOWN):
                    bi = (bi + 1) % len(BANDS); draw()
                elif k in (pygame.K_z, pygame.K_LEFT):
                    gain = max(0, gain - 3); draw()
                elif k in (pygame.K_c, pygame.K_RIGHT):
                    gain = min(49, gain + 3); draw()
                elif k == pygame.K_LEFTBRACKET:
                    si = max(0, si - 1); draw()
                elif k == pygame.K_RIGHTBRACKET:
                    si = min(len(SPANS) - 1, si + 1); draw()
                elif k == pygame.K_g:
                    paused = not paused; draw()
                elif k == pygame.K_p:
                    center, span = center_span()
                    lo, hi = center - span / 2, center + span / 2
                    pk = max(range(W), key=lambda x: cols[x])
                    pkf = lo + (pk / W) * (hi - lo)
                    try:
                        os.makedirs(LOGDIR, exist_ok=True)
                        open(os.path.join(LOGDIR, "peaks.log"), "a").write(
                            "%s  %.4f MHz  %.0f dB\n" % (time.strftime("%F %T"), pkf, cols[pk]))
                    except Exception:
                        pass
        if not paused and time.time() - last > 0.2:
            center, span = center_span()
            lo, hi = center - span / 2, center + span / 2
            pts = sweep(center, span, gain)
            if pts:
                cols = to_columns(pts, lo, hi, W)
                push_waterfall()
            last = time.time()
            draw()
        clock.tick(30)
    pygame.quit()


def _wait_exit():
    while True:
        for e in pygame.event.get():
            if e.type == pygame.KEYDOWN or e.type == pygame.QUIT:
                return
        time.sleep(0.05)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        sys.stderr.write("subghz: %r\n" % e)
        sys.exit(1)
