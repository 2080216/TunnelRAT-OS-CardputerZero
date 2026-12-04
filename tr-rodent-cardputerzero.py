#!/usr/bin/env python3
"""Tunnel R.A.T. - RAT'S REVENGE  (Rodent's-Revenge-style puzzle, original code/art)
320x170 panel, pygame on KMSDRM.  Keys: F/Z/X/C or arrows = move/push,
Enter = start/next, Esc or backtick = quit.
A rat pushes crates around; trap a cat so it cannot move and it turns into
cheese - eat the cheese.  Clear every cat to finish the level.  Cats that
reach you cost a life.
"""
import os, sys, random, time
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
os.environ.setdefault("SDL_VIDEODRIVER", "kmsdrm")
os.environ.setdefault("SDL_KMSDRM_DEVICE_INDEX", "1")
import pygame

W, H = 320, 170
CELL = 12
COLS, ROWS = 25, 13                     # 300x156 board, centred
OX, OY = (W - COLS * CELL) // 2, 12
EMPTY, WALL, CRATE, CHEESE = 0, 1, 2, 3
FPS = 30


def theme_color():
    try:
        for ln in open("/opt/tunnel-rat/theme.conf"):
            if ln.startswith("color="):
                r, g, b = [int(x) for x in ln.split("=", 1)[1].split(",")]
                return (r, g, b)
    except Exception:
        pass
    return (255, 60, 60)


ACC = theme_color()
BG = (8, 8, 12)
CRATE_C = (150, 120, 70)
CRATE_E = (90, 70, 40)
WALL_C = (60, 60, 70)
CHEESE_C = (250, 210, 60)
CAT_C = (120, 170, 255)
RAT_C = ACC
TXT = (230, 230, 230)


class Game:
    def __init__(self):
        self.level = 1
        self.score = 0
        self.lives = 3
        self.new_level()

    def new_level(self):
        self.grid = [[EMPTY] * COLS for _ in range(ROWS)]
        for x in range(COLS):
            self.grid[0][x] = self.grid[ROWS - 1][x] = WALL
        for y in range(ROWS):
            self.grid[y][0] = self.grid[y][COLS - 1] = WALL
        # crate block in the middle, with a clearing for the rat
        for y in range(2, ROWS - 2):
            for x in range(3, COLS - 3):
                if random.random() < 0.82:
                    self.grid[y][x] = CRATE
        cx, cy = COLS // 2, ROWS // 2
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                self.grid[cy + dy][cx + dx] = EMPTY
        self.rat = [cx, cy]
        self.cats = []
        ncats = min(2 + self.level, 7)
        corners = [(1, 1), (COLS - 2, 1), (1, ROWS - 2), (COLS - 2, ROWS - 2),
                   (COLS // 2, 1), (COLS // 2, ROWS - 2), (1, ROWS // 2)]
        random.shuffle(corners)
        for i in range(ncats):
            x, y = corners[i % len(corners)]
            self.grid[y][x] = EMPTY
            self.cats.append({"x": x, "y": y, "stuck": 0, "move": 0.0})
        self.msg = "LEVEL %d" % self.level
        self.msg_t = time.time() + 1.5
        self.cat_speed = max(0.22, 0.55 - 0.05 * self.level)   # seconds per cat step
        self.dead_t = 0

    # --- movement -------------------------------------------------------
    def cat_at(self, x, y):
        for c in self.cats:
            if c["x"] == x and c["y"] == y:
                return c
        return None

    def move_rat(self, dx, dy):
        nx, ny = self.rat[0] + dx, self.rat[1] + dy
        t = self.grid[ny][nx]
        if t == WALL or self.cat_at(nx, ny):
            return
        if t == CHEESE:
            self.grid[ny][nx] = EMPTY
            self.score += 100
        elif t == CRATE:
            # find the end of the crate run; push only into an empty cell
            ex, ey = nx, ny
            while self.grid[ey][ex] == CRATE:
                ex += dx; ey += dy
            if self.grid[ey][ex] != EMPTY or self.cat_at(ex, ey):
                return
            self.grid[ey][ex] = CRATE
            self.grid[ny][nx] = EMPTY
        self.rat = [nx, ny]

    def cat_options(self, c):
        opts = []
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (-1, -1), (1, -1), (-1, 1)):
            x, y = c["x"] + dx, c["y"] + dy
            if self.grid[y][x] == EMPTY and not self.cat_at(x, y):
                opts.append((x, y))
        return opts

    def step_cats(self, now):
        for c in list(self.cats):
            if now < c["move"]:
                continue
            c["move"] = now + self.cat_speed
            opts = self.cat_options(c)
            if not opts:
                c["stuck"] += 1
                if c["stuck"] >= 6:                 # ~boxed in for a few beats -> cheese
                    self.grid[c["y"]][c["x"]] = CHEESE
                    self.cats.remove(c)
                    self.score += 250
                continue
            c["stuck"] = 0
            rx, ry = self.rat
            # chase: pick the option closest to the rat, with a little noise
            if random.random() < 0.8:
                x, y = min(opts, key=lambda p: abs(p[0] - rx) + abs(p[1] - ry))
            else:
                x, y = random.choice(opts)
            c["x"], c["y"] = x, y
            if [x, y] == self.rat:
                self.caught(now)
                return

    def caught(self, now):
        self.lives -= 1
        self.dead_t = now + 1.2
        self.msg = "CAUGHT!" if self.lives > 0 else "GAME OVER"
        self.msg_t = now + 1.2

    def respawn(self):
        cx, cy = COLS // 2, ROWS // 2
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if self.grid[cy + dy][cx + dx] == CRATE:
                    self.grid[cy + dy][cx + dx] = EMPTY
        self.rat = [cx, cy]
        for c in self.cats:
            if abs(c["x"] - cx) <= 2 and abs(c["y"] - cy) <= 2:
                c["x"], c["y"] = 1, 1
                self.grid[1][1] = EMPTY


# --- drawing -------------------------------------------------------------
def draw(scr, g, font, big):
    scr.fill(BG)
    for y in range(ROWS):
        for x in range(COLS):
            t = g.grid[y][x]
            px, py = OX + x * CELL, OY + y * CELL
            if t == WALL:
                pygame.draw.rect(scr, WALL_C, (px, py, CELL, CELL))
            elif t == CRATE:
                pygame.draw.rect(scr, CRATE_C, (px + 1, py + 1, CELL - 2, CELL - 2))
                pygame.draw.rect(scr, CRATE_E, (px + 1, py + 1, CELL - 2, CELL - 2), 1)
            elif t == CHEESE:
                pygame.draw.polygon(scr, CHEESE_C, [(px + 2, py + CELL - 2), (px + CELL - 2, py + CELL - 2), (px + CELL - 2, py + 3)])
    for c in g.cats:
        px, py = OX + c["x"] * CELL, OY + c["y"] * CELL
        pygame.draw.circle(scr, CAT_C, (px + CELL // 2, py + CELL // 2 + 1), 4)
        pygame.draw.polygon(scr, CAT_C, [(px + 2, py + 5), (px + 4, py + 1), (px + 6, py + 5)])
        pygame.draw.polygon(scr, CAT_C, [(px + 6, py + 5), (px + 8, py + 1), (px + 10, py + 5)])
    rx, ry = g.rat
    px, py = OX + rx * CELL, OY + ry * CELL
    pygame.draw.ellipse(scr, RAT_C, (px + 2, py + 3, CELL - 4, CELL - 5))
    pygame.draw.circle(scr, RAT_C, (px + CELL - 3, py + CELL // 2), 2)
    pygame.draw.line(scr, RAT_C, (px + 2, py + CELL // 2 + 1), (px - 2, py + CELL - 2), 1)
    # status line
    s = font.render("RAT'S REVENGE  L%d  %d pts" % (g.level, g.score), True, ACC)
    scr.blit(s, (4, 1))
    lv = font.render("x%d" % g.lives, True, TXT)
    scr.blit(lv, (W - lv.get_width() - 6, 1))
    if time.time() < g.msg_t:
        m = big.render(g.msg, True, TXT)
        bx, by = (W - m.get_width()) // 2, (H - m.get_height()) // 2
        pygame.draw.rect(scr, BG, (bx - 6, by - 3, m.get_width() + 12, m.get_height() + 6))
        pygame.draw.rect(scr, ACC, (bx - 6, by - 3, m.get_width() + 12, m.get_height() + 6), 1)
        scr.blit(m, (bx, by))


def main():
    pygame.display.init()
    pygame.font.init()
    scr = pygame.display.set_mode((W, H))
    pygame.mouse.set_visible(False)
    font = pygame.font.SysFont("dejavusansmono", 9, bold=True)
    big = pygame.font.SysFont("dejavusansmono", 14, bold=True)
    clock = pygame.time.Clock()
    g = Game()
    held = {}
    rep_t = 0
    running = True
    while running:
        now = time.time()
        for ev in pygame.event.get():
            if ev.type == pygame.QUIT:
                running = False
            elif ev.type == pygame.KEYDOWN:
                k = ev.key
                if k in (pygame.K_ESCAPE, pygame.K_BACKQUOTE, pygame.K_q):
                    running = False
                elif g.lives <= 0 and k in (pygame.K_RETURN, pygame.K_KP_ENTER):
                    g = Game()
                else:
                    d = {pygame.K_f: (0, -1), pygame.K_UP: (0, -1), pygame.K_x: (0, 1), pygame.K_DOWN: (0, 1),
                         pygame.K_z: (-1, 0), pygame.K_LEFT: (-1, 0), pygame.K_c: (1, 0), pygame.K_RIGHT: (1, 0)}.get(k)
                    if d:
                        held[k] = d
                        rep_t = now + 0.25
                        if g.lives > 0 and now >= g.dead_t:
                            g.move_rat(*d)
            elif ev.type == pygame.KEYUP:
                held.pop(ev.key, None)
        if held and now >= rep_t and g.lives > 0 and now >= g.dead_t:
            g.move_rat(*list(held.values())[-1])
            rep_t = now + 0.09
        if g.lives > 0:
            if g.dead_t and now >= g.dead_t:
                g.dead_t = 0
                g.respawn()
            elif not g.dead_t:
                g.step_cats(now)
                if not g.cats and not any(CHEESE in row for row in g.grid):
                    g.level += 1
                    g.new_level()
        draw(scr, g, font, big)
        pygame.display.flip()
        clock.tick(FPS)
    pygame.quit()


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("rodent:", e, file=sys.stderr)
        sys.exit(1)
