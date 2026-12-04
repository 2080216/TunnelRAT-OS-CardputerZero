#!/usr/bin/env python3
"""
Tunnel R.A.T. - game panic-quit watchdog (CardputerZero).

SDL games (Doom, Wolf, ...) grab the whole keyboard fullscreen, so a tap of
ESC only opens the in-game menu - there's no clean way back to the launcher.
This watches the raw keyboard via evdev and kills the game's process group
when ESC is HELD (~0.7s). A quick tap still passes through to the game.

  tr-gamekill <pgid>      # kill this process group when ESC is held

Needs read access to /dev/input/event* (the installer adds the user to the
'input' group). If it can't open any device it exits quietly and the game
just runs without the panic key.
"""
import os, sys, glob, struct, select, signal, time

EV_KEY = 0x01
KEY_ESC = 1
FMT = "llHHi"                      # input_event on 64-bit: timeval(16)+type+code+value
SZ = struct.calcsize(FMT)         # 24
HOLD_REPEATS = 12                 # autorepeats of ESC while held -> ~0.7s -> quit


def _is_keyboard(path):
    # cheap filter: only devices that can emit KEY_ESC. We just try to open;
    # non-keyboards simply never send our code.
    try:
        return os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except Exception:
        return None


def _killpg(pgid):
    try:
        os.killpg(pgid, signal.SIGTERM)
    except Exception:
        pass
    time.sleep(0.6)
    try:
        os.killpg(pgid, signal.SIGKILL)
    except Exception:
        pass


def main():
    if len(sys.argv) < 2:
        return 1
    try:
        pgid = int(sys.argv[1])
    except Exception:
        return 1
    devs = []
    for p in glob.glob("/dev/input/event*"):
        fd = _is_keyboard(p)
        if fd is not None:
            devs.append(fd)
    if not devs:
        sys.stderr.write("gamekill: no /dev/input access (add user to 'input' group)\n")
        return 1

    esc_down = False
    reps = 0
    try:
        while True:
            try:
                os.killpg(pgid, 0)          # target still alive?
            except Exception:
                break
            r, _, _ = select.select(devs, [], [], 0.5)
            for fd in r:
                try:
                    data = os.read(fd, SZ * 64)
                except Exception:
                    continue
                for off in range(0, len(data) - SZ + 1, SZ):
                    _, _, typ, code, val = struct.unpack(FMT, data[off:off + SZ])
                    if typ != EV_KEY or code != KEY_ESC:
                        continue
                    if val == 1:            # press
                        esc_down = True; reps = 0
                    elif val == 0:          # release -> it was a tap, let it be
                        esc_down = False; reps = 0
                    elif val == 2 and esc_down:   # autorepeat = held down
                        reps += 1
                        if reps >= HOLD_REPEATS:
                            _killpg(pgid)
                            return 0
    finally:
        for fd in devs:
            try:
                os.close(fd)
            except Exception:
                pass
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        sys.stderr.write("gamekill: %r\n" % e)
        sys.exit(1)
