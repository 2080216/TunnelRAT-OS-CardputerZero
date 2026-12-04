#!/usr/bin/env python3
"""
Tunnel R.A.T. - PiPack remote (Cardputer Zero)

Native reimplementation of the PicoCalc PiPack app: talks to the same
PiPack_remote_server.py on the PiPack (over its hotspot, default
10.3.141.1:8787, X-API-Key) - nothing changes on the PiPack side.

Screens:  MAIN (status, refreshes every 5 s)  L live packets/signals
          A adapters   U uploads   G WiGLE me + team   O Orbic/mesh
          P power (shutdown/reboot)   N join PiPack hotspot   K settings
Keys:     F/X move   Enter select   W wardrive on/off   R refresh
          Esc or ` back / exit     (Z/C also back / forward)
Settings live in /opt/tunnel-rat/config/pipack.json
"""
import os, sys, json, time, subprocess, threading

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
os.environ.setdefault("SDL_VIDEODRIVER", "kmsdrm")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("SDL_KMSDRM_DEVICE_INDEX", "1")

INSTALL = "/opt/tunnel-rat"
CFG_PATH = INSTALL + "/config/pipack.json"
BG = INSTALL + "/web/tr-home-bg-cardputerzero.png"
THEME = INSTALL + "/theme.conf"
ICONS = INSTALL + "/web/tr-icons-cardputerzero.png"
ICONS_IDX = INSTALL + "/web/tr-icons-cardputerzero.json"
W, H = 320, 170
TOP = 46
WHITE, DIM, PANEL = (235, 235, 235), (150, 150, 150), (18, 12, 14)
GOOD, BAD, WARN = (90, 220, 110), (255, 70, 70), (240, 190, 50)

CFG = {"host": "10.3.141.1", "port": 8787, "api_key": "", "ssid": "PiPack", "pass": ""}


def load_cfg():
    try:
        CFG.update(json.load(open(CFG_PATH)))
    except Exception:
        pass


def save_cfg():
    try:
        os.makedirs(os.path.dirname(CFG_PATH), exist_ok=True)
        json.dump(CFG, open(CFG_PATH, "w"), indent=1)
        os.chmod(CFG_PATH, 0o600)
    except Exception:
        pass


def theme_color():
    try:
        for ln in open(THEME):
            if ln.startswith("color="):
                return tuple(int(v) for v in ln.strip().split("=", 1)[1].split(",")[:3])
    except Exception:
        pass
    return (210, 40, 40)


def lighten(c, k=0.35):
    return tuple(min(255, int(v + (255 - v) * k)) for v in c)


# ---------------------------------------------------------------- API
def api(method, path, body=None, timeout=6):
    """-> (ok, dict). Never raises."""
    import urllib.request, urllib.error
    url = "http://%s:%d%s" % (CFG["host"], int(CFG["port"]), path)
    data = json.dumps(body or {}).encode() if method == "POST" else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"X-API-Key": CFG["api_key"], "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            j = json.loads(r.read().decode() or "{}")
            return bool(j.get("ok", True)), j
    except urllib.error.HTTPError as e:
        try:
            j = json.loads(e.read().decode() or "{}")
        except Exception:
            j = {}
        return False, {"msg": j.get("msg") or ("HTTP %d" % e.code)}
    except Exception as e:
        return False, {"msg": "no link: %s" % (str(e).split("]")[-1].strip()[:40] or e.__class__.__name__)}


def join_hotspot():
    """connect wlan to the PiPack hotspot via NetworkManager (as user, else sudo -n)"""
    if not CFG.get("ssid"):
        return False, "no hotspot SSID in settings"
    cmd = ["nmcli", "dev", "wifi", "connect", CFG["ssid"]] + (["password", CFG["pass"]] if CFG.get("pass") else [])
    for pre in ([], ["sudo", "-n"]):
        try:
            out = subprocess.run(pre + cmd, capture_output=True, text=True, timeout=40)
            if out.returncode == 0:
                return True, "joined " + CFG["ssid"]
            err = (out.stderr or out.stdout).strip()
        except Exception as e:
            err = str(e)
    return False, err[-60:] if err else "nmcli failed"


# ---------------------------------------------------------------- UI
def main():
    import pygame
    load_cfg()
    pygame.init()
    try: pygame.mouse.set_visible(False)
    except Exception: pass
    screen = pygame.display.set_mode((W, H))
    try:
        bg = pygame.transform.smoothscale(pygame.image.load(BG).convert(), (W, H))
    except Exception:
        bg = pygame.Surface((W, H)); bg.fill((20, 8, 8))
    ACC = theme_color(); ACC_HI = lighten(ACC)
    head = pygame.font.Font(None, 22)
    f = pygame.font.Font(None, 17)
    tiny = pygame.font.Font(None, 14)
    clock = pygame.time.Clock()
    icon = None
    try:
        idx = json.load(open(ICONS_IDX)); sheet = pygame.image.load(ICONS).convert_alpha(); n = idx["size"]
        i = idx["order"].index("pipack"); icon = sheet.subsurface(pygame.Rect(i * n, 0, n, n)).copy()
        icon = pygame.transform.smoothscale(icon, (18, 18)); icon.fill(ACC_HI + (255,), special_flags=pygame.BLEND_RGBA_MULT)
    except Exception:
        pass

    def is_back(e):
        return e.key in (pygame.K_ESCAPE, pygame.K_BACKQUOTE) or e.unicode == "`"

    def frame(title, status=""):
        screen.blit(bg, (0, 0))
        sh = pygame.Surface((W, H - TOP), pygame.SRCALPHA); sh.fill((0, 0, 0, 165)); screen.blit(sh, (0, TOP))
        x = 10
        if icon:
            screen.blit(icon, icon.get_rect(midleft=(x, TOP + 8))); x += 24
        t = head.render(title, True, WHITE); screen.blit(t, t.get_rect(midleft=(x, TOP + 8)))
        if status:
            t = tiny.render(status[:40], True, DIM); screen.blit(t, t.get_rect(midright=(W - 8, TOP + 8)))

    def line(y, text, col=WHITE, x=12, font=None):
        t = (font or f).render(text, True, col); screen.blit(t, (x, y)); return t.get_width()

    def hint(text):
        t = tiny.render(text, True, DIM); screen.blit(t, t.get_rect(midbottom=(W // 2, H - 2)))

    def text_entry(title, prompt, initial="", mask=False):
        buf = initial
        while True:
            frame(title)
            line(TOP + 24, prompt, DIM)
            box = pygame.Rect(12, TOP + 40, W - 24, 24)
            pygame.draw.rect(screen, PANEL, box, border_radius=4); pygame.draw.rect(screen, ACC_HI, box, width=1, border_radius=4)
            shown = ("*" * len(buf)) if mask else buf
            t = f.render(shown[-34:] + ("_" if int(time.time() * 2) % 2 else " "), True, WHITE)
            screen.blit(t, t.get_rect(midleft=(box.x + 8, box.centery)))
            hint("Enter = ok   Esc = cancel")
            pygame.display.flip()
            for e in pygame.event.get():
                if e.type == pygame.QUIT: return None
                if e.type != pygame.KEYDOWN: continue
                if e.key in (pygame.K_RETURN, pygame.K_KP_ENTER): return buf
                if is_back(e): return None
                if e.key == pygame.K_BACKSPACE: buf = buf[:-1]
                elif e.unicode and 32 <= ord(e.unicode) < 127 and len(buf) < 80: buf += e.unicode
            clock.tick(30)

    def menu(title, items, status=""):
        """items: [(label, key)] -> key or None"""
        sel = 0
        while True:
            frame(title, status)
            y = TOP + 22
            for i, (lab, _k) in enumerate(items):
                on = i == sel
                r = pygame.Rect(10, y - 2, W - 20, 17)
                if on:
                    pygame.draw.rect(screen, PANEL, r, border_radius=4); pygame.draw.rect(screen, ACC_HI, r, width=1, border_radius=4)
                line(y, lab, WHITE if on else DIM, 16); y += 18
            hint("F/X move   Enter select   Esc back")
            pygame.display.flip()
            for e in pygame.event.get():
                if e.type == pygame.QUIT: return None
                if e.type != pygame.KEYDOWN: continue
                if e.key in (pygame.K_f, pygame.K_UP): sel = (sel - 1) % len(items)
                elif e.key in (pygame.K_x, pygame.K_DOWN, pygame.K_TAB): sel = (sel + 1) % len(items)
                elif e.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_c, pygame.K_RIGHT): return items[sel][1]
                elif is_back(e) or e.key in (pygame.K_z, pygame.K_LEFT, pygame.K_BACKSPACE): return None
            clock.tick(30)

    def show_lines(title, rows, status="", refresh=None, period=3.0):
        """scrollable text page; refresh() -> new rows every `period` s if given"""
        top = 0; last = time.time()
        while True:
            frame(title, status)
            VIS = (H - TOP - 30) // 15
            y = TOP + 22
            for txt, col in rows[top:top + VIS]:
                line(y, txt[:46], col); y += 15
            if len(rows) > VIS:
                hint("F/X scroll   R refresh   Esc back")
            else:
                hint("R refresh   Esc back")
            pygame.display.flip()
            for e in pygame.event.get():
                if e.type == pygame.QUIT: return
                if e.type != pygame.KEYDOWN: continue
                if is_back(e) or e.key in (pygame.K_z, pygame.K_LEFT, pygame.K_BACKSPACE, pygame.K_q): return
                if e.key in (pygame.K_x, pygame.K_DOWN): top = min(max(0, len(rows) - VIS), top + 1)
                if e.key in (pygame.K_f, pygame.K_UP): top = max(0, top - 1)
                if e.key == pygame.K_r and refresh: rows = refresh(); last = time.time()
            if refresh and time.time() - last > period:
                rows = refresh(); last = time.time()
            clock.tick(20)

    def toast(msg, col=WHITE, secs=1.6):
        frame("PiPack")
        t = f.render(msg[:44], True, col); screen.blit(t, t.get_rect(center=(W // 2, H // 2 + 10)))
        pygame.display.flip(); time.sleep(secs)

    # ---- screens ---------------------------------------------------------
    def rows_status(j):
        out = []
        wd = j.get("wd", {}); up = j.get("up", {}); gps = j.get("gps", {})
        on = wd.get("on")
        out.append(("WARDRIVE: %s%s" % ("ON  %dm%02ds  obs %d" % (wd.get("secs", 0) // 60, wd.get("secs", 0) % 60, wd.get("obs", 0)) if on else "off",
                    "" if not on or wd.get("kismet") else "  (kismet down!)"), GOOD if on else DIM))
        fix = gps.get("fix", 0)
        out.append(("GPS: %s  sats %s%s" % ("3D" if fix >= 3 else "2D" if fix == 2 else "NO FIX", gps.get("sats", "?"),
                    "  %.4f,%.4f" % (gps["lat"], gps["lon"]) if gps.get("lat") is not None else ""), GOOD if fix >= 2 else BAD))
        b = j.get("bat")
        out.append(("BATTERY: %s%s%s" % ("%d%%" % b if b is not None else "n/a", "  LOW VOLTAGE" if j.get("uv") else "", "  ext power" if j.get("vin") else ""),
                    BAD if (b is not None and b < 20) or j.get("uv") else WHITE))
        out.append(("UPLINK: %s %s%s" % (up.get("iface", "?"), up.get("ssid") or up.get("state", ""), "  net OK" if up.get("net") else "  no internet"),
                    GOOD if up.get("net") else WARN))
        ad = j.get("ad", [])
        if ad:
            out.append(("ADAPTERS: " + "  ".join("%s%s" % (a["n"][:6], "+" if a["ok"] else "x") for a in ad),
                        GOOD if all(a["ok"] for a in ad) else WARN))
        pend = j.get("pend", {})
        if pend:
            out.append(("TO UPLOAD: " + "  ".join("%s %d" % (k, v) for k, v in pend.items()) + ("  (uploading)" if j.get("job") else ""), WHITE))
        orb = j.get("orb")
        if orb:
            out.append(("ORBIC: link %s  cells %s  stingrays %s" % (orb.get("link"), orb.get("cells"), orb.get("str")),
                        BAD if orb.get("str") else WHITE))
        mesh = j.get("mesh")
        if mesh and not mesh.get("off"):
            out.append(("MESH: %s  nodes %s  pkts %s" % ("link" if mesh.get("link") else "no link", mesh.get("nodes"), mesh.get("pkts")), WHITE))
        if j.get("disk_mb") is not None:
            out.append(("disk free: %d MB" % j["disk_mb"], DIM))
        return out

    def screen_live():
        def get():
            ok, j = api("GET", "/live", timeout=8)
            if not ok: return [(j.get("msg", "error"), BAD)]
            rows = [("WARDRIVE %s  %ds" % ("on" if j.get("wd") else "off", j.get("secs", 0)), GOOD if j.get("wd") else DIM)]
            if j.get("kismet"):
                rows.append(("PACKETS %d   %s pps   peak %s" % (j.get("pk", 0), j.get("pps", "?"), j.get("peak", "?")), WHITE))
                rows.append(("devices %s   active %s" % (j.get("dev", "?"), j.get("active", "?")), WHITE))
                for s in j.get("src", []):
                    rows.append(("  %-8s %7d pk  %5s pps %s" % (s["n"][:8], s["pk"], s["pps"], "" if s["ok"] else "ERR"), GOOD if s["ok"] else BAD))
                for t in j.get("top", [])[:5]:
                    rows.append(("  %4d dBm %-5s %s" % (t.get("sig", 0), t.get("type", "")[:5], t.get("name", "")[:20]), DIM))
            else:
                rows.append((j.get("msg", "")[:46], WARN))
            lg = j.get("log")
            if lg:
                rows.append(("log: %s" % str(lg)[:40], DIM))
            return rows
        show_lines("LIVE", get(), refresh=get, period=2.0)

    def screen_adapters():
        def get():
            ok, j = api("GET", "/adapters")
            if not ok: return [(j.get("msg", "error"), BAD)]
            rows = []
            for a in j.get("adapters", []):
                rows.append(("%-10s %s  %s" % (a.get("n", "?")[:10], "OK " if a.get("ok") else "FAIL", str(a.get("d", a.get("detail", "")))[:28]),
                             GOOD if a.get("ok") else BAD))
            if j.get("note"): rows.append((j["note"][:46], WARN))
            return rows
        show_lines("ADAPTERS", get(), refresh=get, period=5.0)

    def screen_upload():
        while True:
            ok, j = api("GET", "/files")
            files = j.get("files", []) if ok else []
            items = [("Upload all new -> WiGLE + WDGWars", "all"), ("Upload new -> WiGLE", "wigle"),
                     ("Upload new -> WDGWars", "wdgwars"), ("Upload status", "status")]
            for fl in files[:8]:
                items.append(("%s%s %dKB %s%s" % ("* " if fl.get("live") else "", fl["n"][:18], fl.get("kb", 0),
                                                    "W" if fl.get("w") else "-", "D" if fl.get("d") else "-"), None))
            k = menu("UPLOADS", items, "" if ok else j.get("msg", ""))
            if k is None: return
            if k == "status":
                ok, j = api("GET", "/upload/status")
                rows = [("running" if j.get("running") else "idle: %s/%s" % (j.get("done"), j.get("total")), WHITE)] + [(l[:46], DIM) for l in j.get("log", [])]
                show_lines("UPLOAD STATUS", rows)
            elif k in ("all", "wigle", "wdgwars"):
                ok, j = api("POST", "/upload", {"target": k}, timeout=15)
                toast(j.get("msg", "started" if ok else "failed"), GOOD if ok else BAD, 2.2)

    def screen_wigle():
        def get():
            ok, j = api("GET", "/wigle", timeout=10)
            if not ok: return [(j.get("msg", "error"), BAD)]
            snap = j.get("snap") or {}
            me = snap.get("me") or {}; team = snap.get("team") or {}
            rows = [("ME: %s  rank %s (month %s)" % (me.get("name", "?"), me.get("rank", "?"), me.get("mrank", "?")), WHITE),
                    ("  wifi %s  bt %s  cell %s  gps %s%%" % (me.get("wifi"), me.get("bt"), me.get("cell"), me.get("gps_pct")), GOOD)]
            if team:
                rows.append(("TEAM %s: rank %s/%s  disc %s  members %s" % (team.get("name", "?")[:12], team.get("rank"), team.get("of"), team.get("disc"), team.get("members")), WHITE))
                for u in (team.get("list") or [])[:8]:
                    rows.append(("  %-12s %7s  m %5s  %s" % (str(u.get("n", ""))[:12], u.get("d"), u.get("m"), u.get("last", "")), DIM))
            up = snap.get("up") or {}
            if up.get("list"):
                rows.append(("UPLOADS q=%s" % up.get("queue"), WHITE))
                for u in up["list"][:4]:
                    rows.append(("  %-16s %3s%% %s" % (u.get("f", "")[:16], u.get("pct"), "done" if u.get("done") else u.get("st", "")), DIM))
            if j.get("busy"): rows.append(("refreshing...", WARN))
            if j.get("err"): rows.append((str(j["err"])[:46], BAD))
            rows.append(("age %ss   R = refresh now" % j.get("age"), DIM))
            return rows
        show_lines("WiGLE", get(), refresh=lambda: (api("POST", "/wigle/refresh") and get()), period=30.0)

    def screen_orbic():
        ok, j = api("GET", "/orbic")
        rows = [("orbic: " + j.get("msg", "no data"), WARN)] if not ok or not j.get("have") else \
               [("%s: %s" % (k, str(v)[:36]), WHITE) for k, v in j.items() if k not in ("ok", "have")]
        ok2, m = api("GET", "/mesh")
        if ok2:
            rows.append(("--- mesh ---", DIM))
            rows += [("%s: %s" % (k, str(v)[:36]), WHITE) for k, v in m.items() if k != "ok"]
        show_lines("ORBIC / MESH", rows)

    def screen_power():
        k = menu("POWER", [("Shut down the PiPack", "poweroff"), ("Reboot the PiPack", "reboot"), ("Cancel", None)])
        if k:
            sure = menu("REALLY %s?" % k.upper(), [("No", None), ("Yes - do it", "yes")])
            if sure == "yes":
                ok, j = api("POST", "/system/power", {"action": k}, timeout=12)
                toast(j.get("msg", "sent" if ok else "failed"), GOOD if ok else BAD, 2.5)

    def screen_settings():
        while True:
            k = menu("SETTINGS", [("API key: %s" % ("set (%s...)" % CFG["api_key"][:4] if CFG["api_key"] else "NOT SET"), "key"),
                                  ("PiPack host: %s:%s" % (CFG["host"], CFG["port"]), "host"),
                                  ("Hotspot SSID: %s" % CFG["ssid"], "ssid"),
                                  ("Hotspot password: %s" % ("set" if CFG["pass"] else "none"), "pass"),
                                  ("Test connection", "test")])
            if k is None: return
            if k == "key":
                v = text_entry("API KEY", "from PiPack_remote_install.sh output:", CFG["api_key"])
                if v is not None: CFG["api_key"] = v.strip(); save_cfg()
            elif k == "host":
                v = text_entry("HOST:PORT", "e.g. 10.3.141.1:8787", "%s:%s" % (CFG["host"], CFG["port"]))
                if v:
                    h, _, p = v.partition(":"); CFG["host"] = h.strip() or CFG["host"]
                    try: CFG["port"] = int(p) if p else CFG["port"]
                    except ValueError: pass
                    save_cfg()
            elif k == "ssid":
                v = text_entry("HOTSPOT SSID", "the PiPack's WiFi name", CFG["ssid"])
                if v is not None: CFG["ssid"] = v.strip(); save_cfg()
            elif k == "pass":
                v = text_entry("HOTSPOT PASSWORD", "leave empty for open", "", mask=True)
                if v is not None: CFG["pass"] = v; save_cfg()
            elif k == "test":
                ok, j = api("GET", "/ping")
                toast("PiPack answers: %s" % j.get("msg", "ok") if ok else j.get("msg", "no answer"), GOOD if ok else BAD, 2)

    # ---- main loop -------------------------------------------------------
    status = {"j": None, "ok": False, "msg": "connecting...", "t": 0}

    def poll():
        while True:
            ok, j = api("GET", "/status")
            status.update(j=j if ok else status["j"], ok=ok, msg="" if ok else j.get("msg", "no link"), t=time.time())
            time.sleep(5)
    threading.Thread(target=poll, daemon=True).start()

    if not CFG["api_key"]:
        toast("No API key yet - set it under K", WARN, 1.5)
    running = True
    while running:
        frame("PiPack", "live" if status["ok"] else status["msg"])
        y = TOP + 20
        j = status["j"]
        if j:
            for txt, col in rows_status(j)[:6]:
                line(y, txt[:46], col); y += 14
            if not status["ok"]:
                line(y, "(stale - %s)" % status["msg"], WARN); y += 15
        else:
            line(y, status["msg"] or "waiting for the PiPack...", WARN)
            line(y + 18, "N = join hotspot %s   K = settings" % CFG["ssid"], DIM)
        hint("W wardrive  L live  A adapt  U upload  G wigle  O orbic  P power")
        pygame.display.flip()
        for e in pygame.event.get():
            if e.type == pygame.QUIT: running = False
            if e.type != pygame.KEYDOWN: continue
            if is_back(e) or e.key == pygame.K_q: running = False
            elif e.key == pygame.K_w:
                on = bool(j and j.get("wd", {}).get("on"))
                ok, r = api("POST", "/wardrive/stop" if on else "/wardrive/start", timeout=40)
                toast(r.get("msg", ("stopped" if on else "started") if ok else "failed"), GOOD if ok else BAD, 2.2)
                status["t"] = 0
            elif e.key == pygame.K_l: screen_live()
            elif e.key == pygame.K_a: screen_adapters()
            elif e.key == pygame.K_u: screen_upload()
            elif e.key == pygame.K_g: screen_wigle()
            elif e.key == pygame.K_o: screen_orbic()
            elif e.key == pygame.K_p: screen_power()
            elif e.key == pygame.K_k: screen_settings()
            elif e.key == pygame.K_n:
                toast("joining %s ..." % CFG["ssid"], WHITE, 0.5)
                ok, msg = join_hotspot(); toast(msg, GOOD if ok else BAD, 2.2)
            elif e.key == pygame.K_r:
                ok, jj = api("GET", "/status"); status.update(j=jj if ok else status["j"], ok=ok, msg="" if ok else jj.get("msg", ""))
        clock.tick(20)
    pygame.quit()


if __name__ == "__main__":
    try:
        main()
    except Exception as ex:
        sys.stderr.write("pipack app error: %r\n" % (ex,))
        sys.exit(1)
