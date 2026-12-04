#!/usr/bin/env python3
"""
Tunnel R.A.T. - HOME icon generator (Cardputer Zero)

Draws the 17 tool icons procedurally (PIL) as WHITE-on-transparent masks into a
sprite sheet + JSON index. The HOME launcher tints the sheet with the theme
colour at load (red by default), so a theme change never needs a redraw.

Output: tr-icons-cardputerzero.png  (strip, ICON px squares, in ORDER)
        tr-icons-cardputerzero.json ({"size": ICON, "order": [...]})
Drawn at 4x and downsampled for clean anti-aliasing on the 320x170 panel.
"""
import json, math
from PIL import Image, ImageDraw

ICON = 32
S = 4                      # supersample
N = ICON * S
ORDER = ["wifi", "bt", "radar", "subghz", "sdr", "nfc", "ir", "lora", "gps",
         "wardrive", "blue", "red", "capture", "comms", "voice", "youtube",
         "mail", "osint", "pipack", "games", "settings",
         "nrf", "media", "camera", "qr", "gallery", "ipcam", "mic", "imu",
         "trapcam", "info", "bundle", "jamdet"]
WH = (255, 255, 255, 255)
LW = int(2.2 * S)          # stroke


def canvas():
    im = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    return im, ImageDraw.Draw(im)


def arc(d, cx, cy, r, a0, a1, w=LW):
    d.arc([cx - r, cy - r, cx + r, cy + r], a0, a1, fill=WH, width=w)


def dot(d, cx, cy, r):
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=WH)


def line(d, pts, w=LW):
    d.line(pts, fill=WH, width=w, joint="curve")


def poly(d, pts):
    d.polygon(pts, fill=WH)


def rrect(d, box, r, w=LW, fill=None):
    d.rounded_rectangle(box, radius=r, outline=WH, width=w, fill=fill)


def P(x, y):               # 0..32 design grid -> supersampled px
    return (x * S, y * S)


def i_wifi(d):
    cx, cy = 16, 24
    for r in (5, 10, 15):
        arc(d, cx * S, cy * S, r * S, 225, 315)
    dot(d, cx * S, (cy - 1) * S, 2.2 * S)


def i_bt(d):
    pts = [P(10, 10), P(21, 20), P(16, 25), P(16, 6), P(21, 11), P(10, 21)]
    line(d, pts)


def i_radar(d):
    cx, cy = 16, 17
    for r in (5, 9, 13):
        arc(d, cx * S, cy * S, r * S, 0, 360, w=int(1.1 * S))
    line(d, [P(cx, cy), P(cx + 11, cy - 7)])
    dot(d, cx * S, cy * S, 1.6 * S)
    dot(d, (cx - 6) * S, (cy - 5) * S, 2 * S)


def i_subghz(d):
    line(d, [P(16, 28), P(16, 14)])
    line(d, [P(11, 28), P(21, 28)], w=int(1.6 * S))
    dot(d, 16 * S, 13 * S, 2 * S)
    for r in (5, 9):
        arc(d, 16 * S, 13 * S, r * S, 200, 250)
        arc(d, 16 * S, 13 * S, r * S, 290, 340)


def i_sdr(d):
    rrect(d, [P(4, 9), P(28, 25)], 3 * S)
    # sine
    pts = []
    for i in range(0, 41):
        x = 8 + i * 0.4
        y = 17 - 3.5 * math.sin(i / 40 * math.pi * 3)
        pts.append(P(x, y))
    line(d, pts, w=int(1.8 * S))
    line(d, [P(23, 9), P(27, 3)], w=int(1.6 * S))


def i_nfc(d):
    rrect(d, [P(5, 8), P(27, 24)], 3 * S)
    for r in (3, 6, 9):
        arc(d, 11 * S, 16 * S, r * S, 300, 60, w=int(1.6 * S))


def i_ir(d):
    rrect(d, [P(5, 7), P(13, 27)], 2 * S)
    dot(d, 9 * S, 11 * S, 1.3 * S)
    dot(d, 9 * S, 16 * S, 1.3 * S)
    dot(d, 9 * S, 21 * S, 1.3 * S)
    for r in (5, 9, 13):
        arc(d, 13 * S, 12 * S, r * S, 315, 45, w=int(1.6 * S))


def i_lora(d):
    # tower
    line(d, [P(11, 28), P(16, 8), P(21, 28)])
    line(d, [P(13, 21), P(19, 21)], w=int(1.4 * S))
    line(d, [P(12, 25), P(20, 25)], w=int(1.4 * S))
    dot(d, 16 * S, 7 * S, 1.8 * S)
    arc(d, 16 * S, 7 * S, 5 * S, 190, 260, w=int(1.6 * S))
    arc(d, 16 * S, 7 * S, 5 * S, 280, 350, w=int(1.6 * S))


def i_gps(d):
    # pin
    cx, cy, r = 16, 12, 8
    d.ellipse([P(cx - r, cy - r), P(cx + r, cy + r)], outline=WH, width=LW)
    poly(d, [P(cx - 6.2, cy + 5), P(cx + 6.2, cy + 5), P(cx, cy + 16)])
    dot(d, cx * S, cy * S, 2.6 * S)
    d.ellipse([P(cx - 3.2, cy - 3.2), P(cx + 3.2, cy + 3.2)], fill=(0, 0, 0, 0))
    dot(d, cx * S, cy * S, 2.4 * S)


def i_wardrive(d):
    # car body + wheels + signal
    rrect(d, [P(4, 16), P(26, 24)], 2 * S, fill=WH)
    poly(d, [P(8, 16), P(11, 10), P(20, 10), P(23, 16)])
    d.rectangle([P(12, 12), P(19, 15)], fill=(0, 0, 0, 0))
    dot(d, 9 * S, 25 * S, 2.6 * S); dot(d, 21 * S, 25 * S, 2.6 * S)
    arc(d, 26 * S, 8 * S, 4 * S, 200, 290, w=int(1.5 * S))
    arc(d, 26 * S, 8 * S, 7 * S, 200, 290, w=int(1.5 * S))


def i_blue(d):
    # defensive shield + check mark
    line(d, [P(16, 3), P(27, 7), P(27, 16), P(16, 29), P(5, 16), P(5, 7), P(16, 3)], w=int(1.8 * S))
    line(d, [P(11, 16), P(15, 21), P(23, 11)], w=int(2.2 * S))


def i_red(d):
    # offensive skull
    rrect(d, [P(7, 5), P(25, 21)], 7 * S, fill=WH)
    poly(d, [P(12, 20), P(20, 20), P(19, 27), P(13, 27)])
    d.ellipse([P(10, 11), P(15, 17)], fill=(0, 0, 0, 0))
    d.ellipse([P(17, 11), P(22, 17)], fill=(0, 0, 0, 0))
    for x in (13, 16, 19):
        line(d, [P(x, 23), P(x, 27)], w=int(1.2 * S))


def i_mail(d):
    # envelope
    rrect(d, [P(4, 8), P(28, 25)], 2 * S)
    line(d, [P(4, 9), P(16, 18), P(28, 9)], w=int(1.8 * S))


def i_osint(d):
    # magnifier over an eye (open-source intel)
    dot_r = 7 * S
    arc(d, 13 * S, 13 * S, dot_r, 0, 360, w=int(1.8 * S))
    line(d, [P(18, 18), P(26, 26)], w=int(2.4 * S))
    dot(d, 13 * S, 13 * S, 2.2 * S)


def i_capture(d):
    # packet/file with corner fold + lines
    line(d, [P(8, 4), P(19, 4), P(25, 10), P(25, 28), P(8, 28), P(8, 4)])
    line(d, [P(19, 4), P(19, 10), P(25, 10)], w=int(1.5 * S))
    for y in (15, 19, 23):
        line(d, [P(12, y), P(21, y)], w=int(1.5 * S))


def i_comms(d):
    # speech bubble + padlock
    rrect(d, [P(4, 5), P(28, 21)], 4 * S)
    poly(d, [P(9, 20), P(15, 20), P(8, 27)])
    d.rectangle([P(13, 12), P(19, 17)], fill=WH)
    arc(d, 16 * S, 12 * S, 2.6 * S, 180, 360, w=int(1.4 * S))


def i_voice(d):
    rrect(d, [P(12, 4), P(20, 18)], 4 * S, fill=WH)
    arc(d, 16 * S, 15 * S, 7 * S, 0, 180)
    line(d, [P(16, 22), P(16, 27)])
    line(d, [P(11, 27), P(21, 27)])


def i_youtube(d):
    rrect(d, [P(3, 8), P(29, 24)], 5 * S)
    poly(d, [P(13, 11.5), P(13, 20.5), P(21, 16)])


def i_pipack(d):
    # backpack: body + flap + strap
    rrect(d, [P(8, 10), P(24, 28)], 4 * S)
    arc(d, 16 * S, 10 * S, 5 * S, 180, 360)
    rrect(d, [P(11, 17), P(21, 24)], 2 * S, w=int(1.5 * S))
    line(d, [P(8, 16), P(24, 16)], w=int(1.5 * S))


def i_games(d):
    rrect(d, [P(3, 10), P(29, 23)], 6 * S)
    line(d, [P(10, 13.5), P(10, 19.5)], w=int(1.8 * S))
    line(d, [P(7, 16.5), P(13, 16.5)], w=int(1.8 * S))
    dot(d, 22 * S, 14.5 * S, 1.5 * S); dot(d, 25 * S, 17.5 * S, 1.5 * S)


def i_settings(d):
    cx, cy = 16, 16
    pts = []
    for i in range(16):
        a = i * math.pi / 8
        r = 12 if i % 2 == 0 else 9
        pts.append(P(cx + r * math.cos(a), cy + r * math.sin(a)))
    poly(d, pts)
    d.ellipse([P(cx - 4, cy - 4), P(cx + 4, cy + 4)], fill=(0, 0, 0, 0))


def i_nrf(d):                       # 2.4GHz transceiver: chip + antenna + waves
    rrect(d, [P(8, 16), P(24, 26)], 2 * S)
    for i in range(4):
        line(d, [P(11 + i * 4, 26), P(11 + i * 4, 28)], w=int(1.3 * S))
    line(d, [P(16, 16), P(16, 11)], w=int(1.8 * S))
    arc(d, 16 * S, 11 * S, 5 * S, 210, 330)
    arc(d, 16 * S, 11 * S, 9 * S, 220, 320)


def i_media(d):                     # play triangle
    poly(d, [P(11, 7), P(11, 25), P(26, 16)])


def i_camera(d):
    poly(d, [P(10, 11), P(13, 8), P(19, 8), P(22, 11)])
    rrect(d, [P(4, 11), P(28, 26)], 3 * S)
    d.ellipse([P(11, 13), P(21, 23)], outline=WH, width=LW)
    dot(d, 24.5 * S, 14 * S, 1.2 * S)


def i_qr(d):
    for ox, oy in ((4, 4), (20, 4), (4, 20)):
        rrect(d, [P(ox, oy), P(ox + 8, oy + 8)], 1 * S, w=int(1.6 * S))
        d.rectangle([P(ox + 3, oy + 3), P(ox + 5, oy + 5)], fill=WH)
    for x, y in ((21, 14), (24, 17), (21, 20), (26, 21), (18, 24), (23, 24), (26, 26)):
        d.rectangle([P(x, y), P(x + 2, y + 2)], fill=WH)


def i_gallery(d):                   # framed photo: sun + mountains
    rrect(d, [P(4, 7), P(28, 25)], 2 * S)
    dot(d, 11 * S, 13 * S, 2 * S)
    poly(d, [P(6, 24), P(13, 15), P(18, 20), P(22, 15), P(26, 24)])


def i_ipcam(d):                     # CCTV cam on a mount + waves
    rrect(d, [P(6, 11), P(23, 19)], 3 * S)
    d.ellipse([P(18, 12), P(25, 18)], outline=WH, width=LW)
    line(d, [P(10, 19), P(10, 25)], w=int(1.8 * S))
    line(d, [P(5, 25), P(15, 25)], w=int(1.8 * S))
    arc(d, 21.5 * S, 15 * S, 7 * S, 305, 55)


def i_mic(d):
    d.rounded_rectangle([P(12, 4), P(20, 18)], radius=4 * S, fill=WH)
    arc(d, 16 * S, 14 * S, 8 * S, 20, 160)
    line(d, [P(16, 22), P(16, 27)], w=int(1.8 * S))
    line(d, [P(11, 27), P(21, 27)], w=int(1.8 * S))


def i_imu(d):                       # 3-axis motion arrows
    cx, cy = 16, 16
    line(d, [P(cx, cy), P(cx, 6)], w=int(1.8 * S)); poly(d, [P(cx - 2.5, 8.5), P(cx + 2.5, 8.5), P(cx, 5)])
    line(d, [P(cx, cy), P(26, 22)], w=int(1.8 * S)); poly(d, [P(23.5, 20), P(26.5, 23), P(22.5, 23.5)])
    line(d, [P(cx, cy), P(6, 22)], w=int(1.8 * S)); poly(d, [P(9.5, 23.5), P(5.5, 23), P(8.5, 20)])
    dot(d, cx * S, cy * S, 1.8 * S)


def i_trapcam(d):                   # lens + alert bang
    d.ellipse([P(6, 9), P(22, 25)], outline=WH, width=LW)
    dot(d, 14 * S, 17 * S, 2.4 * S)
    line(d, [P(26, 6), P(26, 14)], w=int(2 * S)); dot(d, 26 * S, 18 * S, 1.4 * S)


def i_info(d):
    d.ellipse([P(5, 5), P(27, 27)], outline=WH, width=LW)
    dot(d, 16 * S, 11 * S, 1.8 * S)
    line(d, [P(16, 15), P(16, 22)], w=int(2.2 * S))


def i_bundle(d):                    # evidence / archive box
    rrect(d, [P(5, 11), P(27, 27)], 2 * S)
    line(d, [P(5, 16), P(27, 16)], w=int(1.6 * S))
    rrect(d, [P(13, 8), P(19, 13)], 1 * S)
    line(d, [P(16, 18), P(16, 23)], w=int(1.8 * S))


def i_jamdet(d):                    # shield + listening waves (passive RF watch)
    line(d, [P(9, 7), P(23, 7)], w=int(1.8 * S))
    line(d, [P(9, 7), P(9, 15)], w=int(1.8 * S))
    line(d, [P(23, 7), P(23, 15)], w=int(1.8 * S))
    line(d, [P(9, 15), P(16, 26)], w=int(1.8 * S))
    line(d, [P(23, 15), P(16, 26)], w=int(1.8 * S))
    dot(d, 16 * S, 20 * S, 1.8 * S)
    arc(d, 16 * S, 20 * S, 5 * S, 200, 340)
    arc(d, 16 * S, 20 * S, 8 * S, 200, 340)


DRAW = {"wifi": i_wifi, "bt": i_bt, "radar": i_radar, "subghz": i_subghz,
        "sdr": i_sdr, "nfc": i_nfc, "ir": i_ir, "lora": i_lora, "gps": i_gps,
        "wardrive": i_wardrive, "blue": i_blue, "red": i_red,
        "mail": i_mail, "osint": i_osint,
        "capture": i_capture, "comms": i_comms,
        "voice": i_voice, "youtube": i_youtube, "pipack": i_pipack,
        "games": i_games, "settings": i_settings,
        "nrf": i_nrf, "media": i_media, "camera": i_camera, "qr": i_qr,
        "gallery": i_gallery, "ipcam": i_ipcam, "mic": i_mic, "imu": i_imu,
        "trapcam": i_trapcam, "info": i_info, "bundle": i_bundle,
        "jamdet": i_jamdet}

if __name__ == "__main__":
    sheet = Image.new("RGBA", (ICON * len(ORDER), ICON), (0, 0, 0, 0))
    for i, name in enumerate(ORDER):
        im, d = canvas()
        DRAW[name](d)
        im = im.resize((ICON, ICON), Image.LANCZOS)
        sheet.paste(im, (i * ICON, 0))
    sheet.save("tr-icons-cardputerzero.png")
    json.dump({"size": ICON, "order": ORDER}, open("tr-icons-cardputerzero.json", "w"))
    print("wrote tr-icons-cardputerzero.png (%d icons @ %dpx)" % (len(ORDER), ICON))
