#!/usr/bin/env python3
"""
Tunnel R.A.T. - IP camera viewer + discovery (CardputerZero).

Saved presets + type-a-URL + network scan; plays RTSP/HTTP streams to the
panel via mpv (DRM card1), audio through PipeWire.

Discovery (S key): ONVIF WS-Discovery multicast probe + a threaded TCP sweep
of the local /24 for RTSP (554/8554) and HTTP cam ports (80/8080/88). Found
hosts get a candidate URL you can add + play straight from the results.

Keys (list):  F/X move   OK play   A add   S scan   D delete   ESC quit
Keys (scan):  F/X move   OK add+play   S rescan   ESC back
Keys (add) :  type URL   Enter play+save   TAB cancel

Presets: /opt/tunnel-rat/ipcam/streams.txt   ("name|url" per line)
"""
import os, sys, time, subprocess, threading

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
os.environ.setdefault("SDL_VIDEODRIVER", "kmsdrm")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("SDL_KMSDRM_DEVICE_INDEX", "1")

W, H = 320, 170
IPCAM_DIR = "/opt/tunnel-rat/ipcam"
STREAMS = IPCAM_DIR + "/streams.txt"

SWEEP_PORTS = (554, 8554, 80, 8080, 88)   # rtsp, rtsp-alt, http, http-alt, onvif-http
WORKERS = 64
CONNECT_TIMEOUT = 0.4


def _theme():
    try:
        for ln in open("/opt/tunnel-rat/theme.conf"):
            if ln.startswith("color="):
                return tuple(int(x) for x in ln.split("=", 1)[1].split(","))
    except Exception:
        pass
    return (235, 60, 60)


def _mpv_base():
    import pwd
    user = os.environ.get("SUDO_USER") or "pi"
    try:
        uid = pwd.getpwnam(user).pw_uid
    except Exception:
        uid = int(os.environ.get("SUDO_UID") or 1000)
    if os.geteuid() == uid:
        return ["mpv"]
    rt = "/run/user/%d" % uid
    return ["sudo", "-u", user, "env", "XDG_RUNTIME_DIR=%s" % rt,
            "PULSE_RUNTIME_PATH=%s/pulse" % rt, "mpv"]


def _load():
    out = []
    try:
        for ln in open(STREAMS):
            ln = ln.strip()
            if not ln or ln.startswith("#"):
                continue
            name, _, url = ln.partition("|")
            out.append((name.strip() or url.strip(), (url or name).strip()))
    except Exception:
        pass
    return out


def _save(streams):
    os.makedirs(IPCAM_DIR, exist_ok=True)
    with open(STREAMS, "w") as fh:
        for n, u in streams:
            fh.write("%s|%s\n" % (n, u))


def _name_from(url):
    s = url.split("://", 1)[-1]
    return s.split("/", 1)[0].split("@")[-1][:22] or url[:22]


# ---------- discovery ----------
def _local_ip():
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
    except Exception:
        ip = ""
    finally:
        s.close()
    return ip


def _port_open(host, port):
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(CONNECT_TIMEOUT)
    try:
        return s.connect_ex((host, port)) == 0
    except Exception:
        return False
    finally:
        try:
            s.close()
        except Exception:
            pass


def _onvif_probe(timeout=2.5):
    """WS-Discovery multicast probe -> set of responder IPs."""
    import socket, uuid, re
    body = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<e:Envelope xmlns:e="http://www.w3.org/2003/05/soap-envelope" '
        'xmlns:w="http://schemas.xmlsoap.org/ws/2004/08/addressing" '
        'xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery" '
        'xmlns:dn="http://www.onvif.org/ver10/network/wsdl">'
        '<e:Header><w:MessageID>uuid:%s</w:MessageID>'
        '<w:To e:mustUnderstand="true">urn:schemas-xmlsoap-org:ws:2005:04:discovery</w:To>'
        '<w:Action e:mustUnderstand="true">'
        'http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</w:Action>'
        '</e:Header><e:Body><d:Probe>'
        '<d:Types>dn:NetworkVideoTransmitter</d:Types></d:Probe></e:Body></e:Envelope>'
    ) % uuid.uuid4()
    hosts = set()
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
        s.settimeout(timeout)
        s.sendto(body.encode(), ("239.255.255.250", 3702))
        end = time.time() + timeout
        while time.time() < end:
            try:
                data, addr = s.recvfrom(65535)
            except socket.timeout:
                break
            except Exception:
                break
            hosts.add(addr[0])
            for m in re.findall(r'https?://([0-9]{1,3}(?:\.[0-9]{1,3}){3})',
                                data.decode("utf-8", "ignore")):
                hosts.add(m)
    except Exception:
        pass
    finally:
        try:
            s.close()
        except Exception:
            pass
    return hosts


RTSP_PATHS = [
    "",                                  # root (some cams)
    "/stream1", "/stream2",              # TP-Link/Tapo, generic
    "/h264Preview_01_main", "/h264Preview_01_sub",   # Reolink
    "/Streaming/Channels/101", "/Streaming/Channels/102",  # Hikvision
    "/cam/realmonitor?channel=1&subtype=0",          # Dahua main
    "/cam/realmonitor?channel=1&subtype=1",          # Dahua sub
    "/live", "/live.sdp", "/live/ch0", "/live/ch00_0",
    "/axis-media/media.amp",             # Axis
    "/11", "/12", "/0", "/1",            # Amcrest/XM/generic
    "/videoMain", "/video1", "/onvif1",
    "/profile0", "/ch0_0.h264", "/MediaInput/h264",
]


def _rtsp_describe(host, port, path, timeout=1.2):
    """Return the RTSP status code for DESCRIBE on this path, or None."""
    import socket
    url = "rtsp://%s:%d%s" % (host, port, path)
    req = ("DESCRIBE %s RTSP/1.0\r\nCSeq: 1\r\n"
           "User-Agent: TunnelRat\r\nAccept: application/sdp\r\n\r\n") % url
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect((host, port))
        s.sendall(req.encode())
        data = s.recv(1024).decode("latin-1", "ignore")
        line = data.split("\r\n", 1)[0].split()
        if len(line) >= 2 and line[1].isdigit():
            return int(line[1])
    except Exception:
        return None
    finally:
        try:
            s.close()
        except Exception:
            pass
    return None


def _resolve_rtsp(url):
    """Bare rtsp root -> probe common brand paths; return (best_url, note)."""
    if not url.startswith("rtsp://"):
        return url, ""
    rest = url[len("rtsp://"):]
    hostport, _, path = rest.partition("/")
    if path:                       # already has a path -> trust it
        return url, ""
    host, _, p = hostport.partition(":")
    port = int(p) if p.isdigit() else 554
    best_auth = None
    for pth in RTSP_PATHS:
        code = _rtsp_describe(host, port, pth)
        if code == 200:
            return "rtsp://%s:%d%s" % (host, port, pth), pth or "/"
        if code in (401, 403) and best_auth is None:
            best_auth = pth            # path exists but needs login
    if best_auth is not None:
        return "rtsp://%s:%d%s" % (host, port, best_auth), (best_auth or "/")
    return url, ""


def _candidate(host, ports, onvif):
    if 554 in ports:
        return "RTSP", "rtsp://%s:554/" % host
    if 8554 in ports:
        return "RTSP", "rtsp://%s:8554/" % host
    if onvif:
        return "ONVIF", "rtsp://%s:554/" % host
    if 80 in ports:
        return "HTTP", "http://%s/" % host
    if 8080 in ports:
        return "HTTP", "http://%s:8080/" % host
    if 88 in ports:
        return "HTTP", "http://%s:88/" % host
    return None, None


def main():
    os.makedirs(IPCAM_DIR, exist_ok=True)
    import pygame
    acc = _theme()
    pygame.display.init(); pygame.font.init()
    screen = pygame.display.set_mode((W, H)); pygame.mouse.set_visible(False)
    f_b = pygame.font.SysFont("dejavusansmono", 13, bold=True)
    f = pygame.font.SysFont("dejavusansmono", 10)
    clock = pygame.time.Clock()

    streams = _load()
    sel = 0
    mode = "list"
    buf = ""
    msg = ""

    # scan shared state
    scan = {"run": False, "done": 0, "total": 0, "phase": "", "sel": 0}
    seen = {}            # host -> (tag, url)
    found = []           # ordered [(host, tag, url)]
    lock = threading.Lock()

    def play(url):
        nonlocal screen, msg
        pygame.display.quit()
        cmd = _mpv_base() + ["--vo=drm", "--drm-device=/dev/dri/card1", "--fullscreen",
                             "--rtsp-transport=tcp", "--profile=low-latency", "--no-cache",
                             "--network-timeout=12", "--really-quiet", "--ao=pipewire",
                             "--osd-level=0", url]
        try:
            subprocess.call(cmd)
        except Exception as e:
            msg = "mpv error: %s" % e.__class__.__name__
        pygame.display.init()
        screen = pygame.display.set_mode((W, H)); pygame.mouse.set_visible(False)

    def _rebuild():
        found[:] = sorted(((h, t, u) for h, (t, u) in seen.items()),
                          key=lambda r: tuple(int(x) for x in r[0].split(".")))

    def _add(host, tag, url):
        with lock:
            cur = seen.get(host)
            # prefer a real RTSP hit over an ONVIF guess
            if cur and cur[0] == "RTSP" and tag != "RTSP":
                return
            seen[host] = (tag, url)
            _rebuild()

    def do_scan():
        ip = _local_ip()
        if not ip or ip.startswith("127."):
            scan.update(run=False, phase="no network")
            return
        base = ip.rsplit(".", 1)[0]
        scan.update(run=True, done=0, total=254, phase="ONVIF probe")
        onvif_hosts = _onvif_probe()
        for h in onvif_hosts:
            _add(h, "ONVIF", "rtsp://%s:554/" % h)
        scan["phase"] = "sweep %s.x" % base
        hosts = ["%s.%d" % (base, i) for i in range(1, 255)]
        import concurrent.futures as cf

        def probe(h):
            op = [p for p in SWEEP_PORTS if _port_open(h, p)]
            return h, op

        try:
            with cf.ThreadPoolExecutor(max_workers=WORKERS) as ex:
                for h, op in ex.map(probe, hosts):
                    scan["done"] += 1
                    if op:
                        tag, url = _candidate(h, op, h in onvif_hosts)
                        if url:
                            _add(h, tag, url)
        except Exception:
            pass
        scan.update(run=False, phase="done")

    def start_scan():
        with lock:
            seen.clear(); found[:] = []
        scan.update(run=True, done=0, total=254, phase="starting", sel=0)
        threading.Thread(target=do_scan, daemon=True).start()

    def draw_list():
        screen.fill((8, 8, 10))
        screen.fill(acc, (0, 0, W, 15))
        screen.blit(f_b.render("IP CAM", True, (0, 0, 0)), (5, -1))
        rows = streams + [("[+] add stream", None), ("[>] scan network", None)]
        y = 20
        for i, (n, u) in enumerate(rows):
            on = i == sel
            if on:
                screen.fill((40, 40, 48), (2, y - 1, W - 4, 13))
                screen.fill(acc, (2, y - 1, 2, 13))
            col = (255, 255, 255) if on else (170, 170, 170)
            if u is None:
                col = (150, 210, 170) if on else (110, 160, 120)
            screen.blit(f.render(n[:46], True, col), (8, y))
            y += 14
        foot = msg or "OK play  A add  S scan  D del  ESC quit"
        screen.blit(f.render(foot[:52], True, (150, 150, 150)), (6, H - 12))
        pygame.display.flip()

    def draw_scan():
        screen.fill((8, 8, 10))
        screen.fill(acc, (0, 0, W, 15))
        screen.blit(f_b.render("CAM SCAN", True, (0, 0, 0)), (5, -1))
        with lock:
            rows = list(found)
            s_sel = scan["sel"]
        if scan["run"]:
            pct = int(100 * scan["done"] / max(1, scan["total"]))
            head = "%s  %d%%  (%d found)" % (scan["phase"], pct, len(rows))
        else:
            head = "%s  -  %d found" % (scan["phase"] or "idle", len(rows))
        screen.blit(f.render(head[:52], True, (200, 200, 120)), (6, 18))
        y = 34
        if not rows and not scan["run"]:
            screen.blit(f.render("no cameras found. S = rescan", True, (150, 150, 150)), (8, y))
        for i, (host, tag, url) in enumerate(rows[:9]):
            on = i == s_sel
            if on:
                screen.fill((40, 40, 48), (2, y - 1, W - 4, 13))
                screen.fill(acc, (2, y - 1, 2, 13))
            col = (255, 255, 255) if on else (175, 175, 175)
            screen.blit(f.render(("%-15s %s" % (host, tag))[:46], True, col), (8, y))
            y += 14
        foot = "OK add+play   S rescan   ESC back" if not scan["run"] else "scanning..."
        screen.blit(f.render(foot[:52], True, (150, 150, 150)), (6, H - 12))
        pygame.display.flip()

    def draw_add():
        screen.fill((8, 8, 10))
        screen.fill(acc, (0, 0, W, 15))
        screen.blit(f_b.render("ADD STREAM", True, (0, 0, 0)), (5, -1))
        screen.blit(f.render("URL (rtsp:// or http://):", True, (200, 200, 200)), (8, 36))
        shown = buf[-44:]
        screen.blit(f.render(shown + "_", True, (255, 255, 255)), (8, 54))
        screen.blit(f.render("Enter = play+save   TAB = cancel", True, (150, 150, 150)), (6, H - 12))
        pygame.display.flip()

    draw_list()
    try:
        while True:
            if mode == "list":
                rows_n = len(streams) + 2
                for e in pygame.event.get():
                    if e.type == pygame.QUIT:
                        raise KeyboardInterrupt
                    if e.type != pygame.KEYDOWN:
                        continue
                    if e.key in (pygame.K_ESCAPE, pygame.K_BACKQUOTE):
                        raise KeyboardInterrupt
                    elif e.key in (pygame.K_DOWN, pygame.K_x):
                        sel = (sel + 1) % rows_n; msg = ""; draw_list()
                    elif e.key in (pygame.K_UP, pygame.K_f):
                        sel = (sel - 1) % rows_n; msg = ""; draw_list()
                    elif e.key == pygame.K_s:
                        mode = "scan"; start_scan(); draw_scan()
                    elif e.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
                        if sel == len(streams):
                            mode = "add"; buf = ""; draw_add()
                        elif sel == len(streams) + 1:
                            mode = "scan"; start_scan(); draw_scan()
                        else:
                            msg = "connecting..."; draw_list()
                            play(streams[sel][1]); draw_list()
                    elif e.key == pygame.K_a:
                        mode = "add"; buf = ""; draw_add()
                    elif e.key == pygame.K_d and sel < len(streams):
                        streams.pop(sel); _save(streams)
                        sel = min(sel, len(streams) + 1); draw_list()

            elif mode == "scan":
                for e in pygame.event.get():
                    if e.type == pygame.QUIT:
                        raise KeyboardInterrupt
                    if e.type != pygame.KEYDOWN:
                        continue
                    if e.key in (pygame.K_ESCAPE, pygame.K_BACKQUOTE, pygame.K_TAB):
                        mode = "list"; msg = ""; draw_list()
                    elif e.key in (pygame.K_DOWN, pygame.K_x):
                        with lock:
                            n = len(found)
                            if n:
                                scan["sel"] = (scan["sel"] + 1) % n
                        draw_scan()
                    elif e.key in (pygame.K_UP, pygame.K_f):
                        with lock:
                            n = len(found)
                            if n:
                                scan["sel"] = (scan["sel"] - 1) % n
                        draw_scan()
                    elif e.key == pygame.K_s and not scan["run"]:
                        start_scan(); draw_scan()
                    elif e.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
                        with lock:
                            row = found[scan["sel"]] if found and scan["sel"] < len(found) else None
                        if row:
                            host, tag, url = row
                            if url.startswith("rtsp://"):
                                screen.fill((8, 8, 10)); screen.fill(acc, (0, 0, W, 15))
                                screen.blit(f_b.render("CAM SCAN", True, (0, 0, 0)), (5, -1))
                                screen.blit(f.render("probing paths on %s ..." % host,
                                                     True, (200, 200, 120)), (8, 44))
                                pygame.display.flip()
                                url, _note = _resolve_rtsp(url)
                            if url not in [u for _, u in streams]:
                                streams.append((host, url)); _save(streams)
                            mode = "list"; sel = len(streams) - 1
                            msg = "connecting..."; draw_list()
                            play(url); draw_list()
                # live refresh while scanning
                if scan["run"]:
                    draw_scan()

            else:  # add
                for e in pygame.event.get():
                    if e.type == pygame.QUIT:
                        raise KeyboardInterrupt
                    if e.type != pygame.KEYDOWN:
                        continue
                    if e.key == pygame.K_TAB or e.key == pygame.K_ESCAPE:
                        mode = "list"; draw_list()
                    elif e.key == pygame.K_BACKSPACE:
                        buf = buf[:-1]; draw_add()
                    elif e.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                        if buf.strip():
                            url = buf.strip()
                            streams.append((_name_from(url), url)); _save(streams)
                            sel = len(streams) - 1
                            mode = "list"; msg = "connecting..."; draw_list()
                            play(url); draw_list()
                        else:
                            mode = "list"; draw_list()
                    elif e.unicode and e.unicode.isprintable():
                        buf += e.unicode; draw_add()
            clock.tick(15)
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
        sys.stderr.write("ipcam: %r\n" % e)
        sys.exit(1)
