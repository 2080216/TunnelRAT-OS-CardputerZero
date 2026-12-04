#!/usr/bin/env python3
"""
Tunnel R.A.T. - INFO / walkthrough guide (CardputerZero).

A chaptered, step-by-step guide. Page left/right between chapters, scroll
up/down within one.

Keys:  Z/<- prev chapter   C/-> next chapter   F/X up/down scroll   ESC quit
"""
import os, sys

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
os.environ.setdefault("SDL_VIDEODRIVER", "kmsdrm")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("SDL_KMSDRM_DEVICE_INDEX", "1")

W, H = 320, 170

# Each chapter: (short title, body). Body lines starting with a digit+')' are
# steps (highlighted); '>' lines are tips.
CHAPTERS = [
    ("Welcome", """This is Tunnel R.A.T. OS - a pocket Linux
recon + pentest deck on the M5 CardputerZero.

It boots straight into this launcher, not a
desktop. Everything runs on-device; no phone
or laptop needed.

This guide walks you through it chapter by
chapter. Page with the LEFT / RIGHT arrows
(Z and C), scroll with UP / DOWN (F and X).

> New here? Just keep paging right.
> Reminder: authorized testing only."""),

    ("The Keys", """The whole deck runs off the printed keys:

1) ARROWS are the red glyphs:
   F = up   X = down   Z = left   C = right
2) OK (or Enter) opens the selected tile.
3) ESC backs out of anything / quits a tool.
4) The red media glyphs work in the player:
   Q play/pause  W/E track  A/S/D volume.

> On HOME: arrow to a tile, press OK.
> Tiles run past SETTINGS on the next page -
  arrow right to reach Camera, QR, Mic, etc."""),

    ("First Scan", """Let's find some WiFi.

1) From HOME, arrow to the WiFi tile, OK.
2) Pick 'scan' - it lists nearby networks
   with signal and security.
3) Back out with ESC any time.

Try the same with BT (Bluetooth) and, if you
have an RTL-SDR dongle, SDR.

> RADAR tile shows WiFi + Bluetooth live on a
  map; trackers (AirTags etc.) flash RED."""),

    ("Lock It Down", """Set up face-unlock (face OR PIN at boot).
Do this over SSH once:

1) Enroll your face (look at the cam, turn
   head slowly - it beeps per sample):
   sudo python3 /opt/tunnel-rat/\\
     tr-face-cardputerzero.py enroll
2) Set a PIN (always works, even in the dark):
   sudo .../tr-lock-cardputerzero.py setpin
3) Test it (face + PIN both unlock):
   sudo .../tr-lock-cardputerzero.py test
4) Turn it on at boot:
   sudo .../tr-lock-cardputerzero.py enable

> SSH is never locked - you can't lock yourself
  out. Turn it off any time: tr-lock disable."""),

    ("Camera", """Open the CAMERA tile:

1) OK  = take a photo (saved to captures).
2) R   = start / stop video.
3) D   = DOCUMENT SCAN: snaps the page and
         OCRs the text to a .txt beside it.
4) G   = framing grid.  ESC = quit.

Photos/clips land in captures/camera, docs in
captures/docs - all viewable later.

> PHOTOS tile: browse + full-screen anything
  you've shot.  TRAP: a camera + motion alarm.
> QR: decode a code, or G to GENERATE one.
> IPCAM: view RTSP/HTTP cams - press S to SCAN
  the network and auto-find them."""),

    ("RF Watch", """JAMWATCH is a passive 2.4 GHz watchdog - it
only listens, never transmits.

1) Open JAMWATCH (run with NO cap attached).
2) It shows band occupancy, WiFi noise floor,
   busy %, and the BLE advert rate.
3) Status reads CLEAR / BUSY / JAM. A real
   jammer lights the WHOLE band at once and
   spikes the noise floor - that trips a red
   JAM alarm + beep, logged to captures/jamdet.
4) OK re-baselines the quiet floor; A mutes.

> The legal, defensive flip-side of a jammer:
  spot interference, never cause it."""),

    ("Hunt Tags", """The NFC tile has a TAG HUNTER - a geiger for
RFID/NFC tags:

1) Open NFC, choose the Tag Hunter.
2) Sweep the cap slowly over a surface.
3) The beeps get FASTER and HIGHER the closer
   you are to a tag - zero in by ear.

Great for finding hidden tags, skimmers, or
checking what's embedded in a card/poster."""),

    ("Set & Forget", """Two ways to leave it working on its own:

SCHEDULED SCANS (RTC-backed, survives offline):
1) tr-sched add nightwifi 30 wifi
     -> WiFi scan every 30 min
2) tr-sched list        (see jobs)
3) tr-sched log nightwifi   (read results)
   types: wifi net arp ports temp uptime
Logs: captures/sched/<name>.log

MOTION TRIPWIRE (IMU tile):
1) Open IMU, press W to ARM.
2) Set it down. If it's moved, it BEEPS and
   flashes red - a tamper/trap alarm."""),

    ("Evidence", """EVIDENCE bundles everything you've captured
into one signed zip - a clean chain of custody.

1) Open EVIDENCE, press OK.
2) It grabs a GPS fix, stamps the RTC time and
   device model, hashes every file (SHA-256),
   and zips it to /opt/tunnel-rat/evidence/.
3) The MANIFEST lists times, coords + a maps
   link, and a hash for every file.

> Indoors GPS may read 'no fix' - the time and
  hashes still make the bundle tamper-evident."""),

    ("Your Files", """Everything you capture is under:
   /opt/tunnel-rat/captures/
   (camera, docs, audio, sched, ...)

GET FILES OFF:
> Dashboard: http://<device-ip>:8080 - browse
  and download from the Files tab.
> SSH/SCP:  scp pi@<ip>:/opt/tunnel-rat/\\
     captures/... .
> HDMI: plug a screen for a full desktop with
  a terminal, Wireshark and a file analyzer.

MEDIA tile plays your recordings + SD media."""),

    ("Tips & Limits", """> 512 MB RAM: keep sessions short, run ONE
  heavy tool at a time. Long wardrives belong
  on a bigger board.
> Charge it - a tool left looping for hours
  will drain the battery.
> SDR needs an RTL-SDR dongle (+ one reboot).
> NFC / Sub-GHz need the M5 cap seated.
> Themes: Settings changes the whole look.

That's the tour. Page left to revisit any
chapter. ESC to get back to HOME. Happy
hunting.  - cyberchuck01"""),
]


def _theme():
    try:
        for ln in open("/opt/tunnel-rat/theme.conf"):
            if ln.startswith("color="):
                r, g, b = [int(x) for x in ln.split("=", 1)[1].split(",")]
                return (r, g, b)
    except Exception:
        pass
    return (235, 60, 60)


def main():
    import pygame
    acc = _theme()
    pygame.display.init(); pygame.font.init()
    screen = pygame.display.set_mode((W, H)); pygame.mouse.set_visible(False)
    f_hdr = pygame.font.SysFont("dejavusansmono", 13, bold=True)
    f = pygame.font.SysFont("dejavusansmono", 10)
    clock = pygame.time.Clock()

    ch = 0
    top = 0
    LH = 11
    view = (H - 30) // LH

    def body_lines():
        return CHAPTERS[ch][1].split("\n")

    try:
        while True:
            lines = body_lines()
            maxtop = max(0, len(lines) - view)
            top = min(top, maxtop)

            screen.fill((8, 8, 10))
            screen.fill(acc, (0, 0, W, 16))
            screen.blit(f_hdr.render("%d/%d  %s" % (ch + 1, len(CHAPTERS), CHAPTERS[ch][0]),
                                     True, (0, 0, 0)), (6, 0))
            y = 20
            for i in range(top, min(len(lines), top + view)):
                ln = lines[i]
                s = ln.strip()
                if s[:2] in ("1)", "2)", "3)", "4)", "5)"):
                    col = (255, 230, 150)
                elif s.startswith(">"):
                    col = (150, 210, 170)
                elif ln.startswith("  "):
                    col = (150, 180, 210)
                else:
                    col = (220, 220, 220)
                screen.blit(f.render(ln[:52], True, col), (6, y))
                y += LH
            # footer nav
            pygame.draw.rect(screen, (18, 18, 22), (0, H - 13, W, 13))
            nav = "Z/C chapter   F/X scroll   ESC quit"
            if maxtop and top < maxtop:
                nav = "F/X scroll (more v)   Z/C chapter   ESC"
            screen.blit(f.render(nav, True, (150, 150, 150)), (6, H - 12))
            # chapter dots
            for i in range(len(CHAPTERS)):
                cx = W - 8 - (len(CHAPTERS) - 1 - i) * 7
                pygame.draw.circle(screen, acc if i == ch else (70, 70, 80), (cx, 8), 2)
            pygame.display.flip()

            for e in pygame.event.get():
                if e.type == pygame.QUIT:
                    raise KeyboardInterrupt
                if e.type != pygame.KEYDOWN:
                    continue
                if e.key in (pygame.K_ESCAPE, pygame.K_BACKQUOTE, pygame.K_q):
                    raise KeyboardInterrupt
                elif e.key in (pygame.K_UP, pygame.K_f):
                    top = max(0, top - 1)
                elif e.key in (pygame.K_DOWN, pygame.K_x):
                    top = min(maxtop, top + 1)
                elif e.key in (pygame.K_RIGHT, pygame.K_c):
                    ch = min(len(CHAPTERS) - 1, ch + 1); top = 0
                elif e.key in (pygame.K_LEFT, pygame.K_z):
                    ch = max(0, ch - 1); top = 0
                elif e.key == pygame.K_SPACE:
                    if top < maxtop:
                        top = min(maxtop, top + view)
                    elif ch < len(CHAPTERS) - 1:
                        ch += 1; top = 0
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
        sys.stderr.write("info: %r\n" % e)
        sys.exit(1)
