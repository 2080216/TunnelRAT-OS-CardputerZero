#!/usr/bin/env python3
"""
Tunnel R.A.T. - CardputerZero splash shower.
Blits a PNG straight to the LCD framebuffer (self-detected), holds it, exits.
More reliable than fbi, which needs a free VT at boot.

Usage: tr-splash-cardputerzero.py <image.png> [seconds]
"""
import os, sys, struct, fcntl, mmap, time

FBIOGET_VSCREENINFO = 0x4600
FBIOGET_FSCREENINFO = 0x4602


class FB:
    def __init__(self):
        dev = "/dev/fb_lcd" if os.path.exists("/dev/fb_lcd") else "/dev/fb0"
        self.fd = os.open(dev, os.O_RDWR)
        v = fcntl.ioctl(self.fd, FBIOGET_VSCREENINFO, bytes(160))
        self.w, self.h = struct.unpack_from("II", v, 0)
        self.bpp = struct.unpack_from("I", v, 24)[0]
        self.r_off, self.r_len = struct.unpack_from("II", v, 32)
        self.g_off, self.g_len = struct.unpack_from("II", v, 44)
        self.b_off, self.b_len = struct.unpack_from("II", v, 56)
        f = fcntl.ioctl(self.fd, FBIOGET_FSCREENINFO, bytes(80))
        self.stride = struct.unpack_from("I", f, 48)[0] or self.w * (self.bpp // 8)
        self.mm = mmap.mmap(self.fd, self.stride * self.h, mmap.MAP_SHARED,
                            mmap.PROT_READ | mmap.PROT_WRITE)

    def blit(self, img):
        import numpy as np
        a = np.asarray(img, dtype=np.uint32)
        r, g, b = a[:, :, 0], a[:, :, 1], a[:, :, 2]
        val = (((r >> (8 - self.r_len)) << self.r_off) |
               ((g >> (8 - self.g_len)) << self.g_off) |
               ((b >> (8 - self.b_len)) << self.b_off))
        if self.bpp == 16:
            row = val.astype('<u2').tobytes(); bpr = self.w * 2
        else:
            row = val.astype('<u4').tobytes(); bpr = self.w * 4
        if self.stride == bpr:
            self.mm.seek(0); self.mm.write(row)
        else:
            mv = memoryview(row)
            for y in range(self.h):
                self.mm.seek(y * self.stride)
                self.mm.write(mv[y * bpr:(y + 1) * bpr])

    def close(self):
        try: self.mm.close()
        except Exception: pass
        try: os.close(self.fd)
        except Exception: pass


def main():
    from PIL import Image
    path = sys.argv[1] if len(sys.argv) > 1 else "/opt/tunnel-rat/web/active-splash.png"
    secs = float(sys.argv[2]) if len(sys.argv) > 2 else 5.0
    fb = FB()
    img = Image.open(path).convert("RGB").resize((fb.w, fb.h), Image.LANCZOS)
    fb.blit(img)
    time.sleep(secs)
    fb.close()


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        sys.stderr.write(f"splash error: {e}\n")
        sys.exit(1)
