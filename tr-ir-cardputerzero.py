#!/usr/bin/env python3
# Tunnel R.A.T. - IR (CardputerZero)
# Onboard IR: TX on GPIO12, RX on GPIO13 (gpio-ir-tx / gpio-ir overlays -> lirc).
# Universal-remote learn/replay + NEC send + experimental IR text messaging.
#
#   tr-ir-cardputerzero.py info             show IR devices (tx/rx) + GPIO
#   tr-ir-cardputerzero.py learn <name>     record a remote button to a file
#   tr-ir-cardputerzero.py send  <name>     replay a saved button
#   tr-ir-cardputerzero.py list             saved captures
#   tr-ir-cardputerzero.py del   <name>     delete a capture
#   tr-ir-cardputerzero.py nec <addr> <cmd> send a raw NEC scancode (hex ok)
#   tr-ir-cardputerzero.py msg <text>       send text over IR (NEC byte frames)
#   tr-ir-cardputerzero.py listen [secs]    show incoming IR scancodes / bytes
import os, sys, glob, time, subprocess, shutil, pathlib

INSTALL_DIR = pathlib.Path(os.environ.get("TR_INSTALL_DIR", "/opt/tunnel-rat"))
IRDIR = INSTALL_DIR / "ir"
TX_GPIO, RX_GPIO = 12, 13
MSG_ADDR = 0x52          # 'R' - Tunnel R.A.T. IR-message address byte
LISTEN_SECS = 20


def have(c):
    return shutil.which(c) is not None


def _features(dev):
    try:
        return subprocess.run(["ir-ctl", "-d", dev, "--features"],
                              capture_output=True, text=True).stdout.lower()
    except Exception:
        return ""


def lirc_devices():
    out = {}
    for d in sorted(glob.glob("/dev/lirc*")):
        f = _features(d)
        out[d] = {"rx": "receive" in f, "tx": "send" in f}
    return out


def rx_dev():
    for d, c in lirc_devices().items():
        if c["rx"]:
            return d
    return None


def tx_dev():
    for d, c in lirc_devices().items():
        if c["tx"]:
            return d
    return None


def _need(tool="ir-ctl"):
    if not have(tool):
        sys.exit(f"{tool} missing - run the installer (installs v4l-utils).")


# --- commands ----------------------------------------------------------------
def cmd_info(_):
    print(f"IR GPIO: TX=GPIO{TX_GPIO}  RX=GPIO{RX_GPIO}")
    devs = lirc_devices()
    if not devs:
        print("no /dev/lirc* devices - add the overlays + reboot:")
        print(f"  dtoverlay=gpio-ir,gpio_pin={RX_GPIO}")
        print(f"  dtoverlay=gpio-ir-tx,gpio_pin={TX_GPIO}")
        return
    for d, c in devs.items():
        tags = []
        if c["tx"]: tags.append("TX")
        if c["rx"]: tags.append("RX")
        print(f"  {d}: {'/'.join(tags) or '?'}")


def cmd_learn(args):
    _need()
    name = args[0] if args else input("name for this button: ").strip()
    if not name:
        print("need a name"); return
    args = [name]
    rx = rx_dev()
    if not rx:
        print("no IR receiver found (RX overlay on? rebooted?)"); return
    IRDIR.mkdir(parents=True, exist_ok=True)
    f = IRDIR / (args[0] + ".ir")
    print(f"point the remote at the Cardputer and press the button ... (10s)")
    try:
        subprocess.run(["timeout", "10", "ir-ctl", "-d", rx, "-r", str(f)])
    except Exception as e:
        print("record failed:", e); return
    if f.exists() and f.stat().st_size > 0:
        print(f"saved: {args[0]}  ({f.stat().st_size} bytes)")
    else:
        print("nothing captured (no signal / wrong RX device)")
        f.unlink(missing_ok=True)


def cmd_send(args):
    _need()
    name = args[0] if args else input("button name to send: ").strip()
    if not name:
        print("need a name"); return
    tx = tx_dev()
    if not tx:
        print("no IR transmitter found (TX overlay on? rebooted?)"); return
    f = IRDIR / (name + ".ir")
    if not f.exists():
        print("no such capture:", name); return
    subprocess.run(["ir-ctl", "-d", tx, "-s", str(f)])
    print("sent:", name)


def cmd_list(_):
    IRDIR.mkdir(parents=True, exist_ok=True)
    caps = sorted(IRDIR.glob("*.ir"))
    if not caps:
        print("no captures yet (learn one first)"); return
    for c in caps:
        print(f"  {c.stem:<20} {c.stat().st_size}B")


def cmd_del(args):
    if not args:
        print("usage: del <name>"); return
    f = IRDIR / (args[0] + ".ir")
    if f.exists():
        f.unlink(); print("deleted:", args[0])
    else:
        print("no such capture:", args[0])


def _nec_scancode(addr, cmd):
    """8-bit addr + 8-bit cmd -> NEC 16-bit scancode (addr high byte)."""
    return (addr & 0xFF) << 8 | (cmd & 0xFF)


def cmd_nec(args):
    _need()
    tx = tx_dev()
    if not tx:
        print("no IR transmitter"); return
    if len(args) < 2:
        print("usage: nec <addr> <cmd>   (hex like 0x04 ok)"); return
    try:
        addr = int(args[0], 0); cmd = int(args[1], 0)
    except Exception:
        print("addr/cmd must be numbers"); return
    sc = _nec_scancode(addr, cmd)
    subprocess.run(["ir-ctl", "-d", tx, "-S", f"nec:0x{sc:04x}"])
    print(f"sent NEC addr=0x{addr:02x} cmd=0x{cmd:02x} (scancode 0x{sc:04x})")


def cmd_msg(args):
    """Experimental: send text as one NEC frame per byte (addr=MSG_ADDR)."""
    _need()
    tx = tx_dev()
    if not tx:
        print("no IR transmitter"); return
    text = " ".join(args) if args else input("text: ")
    data = text.encode("utf-8", "replace")
    print(f"sending {len(data)} bytes over IR ... hold the devices facing each other")
    for b in data:
        sc = _nec_scancode(MSG_ADDR, b)
        subprocess.run(["ir-ctl", "-d", tx, "-S", f"nec:0x{sc:04x}"])
        time.sleep(0.12)
    print("done.")


def cmd_listen(args):
    _need()
    rx = rx_dev()
    if not rx:
        print("no IR receiver"); return
    secs = int(args[0]) if args and args[0].isdigit() else LISTEN_SECS
    print(f"listening for IR ... ({secs}s, Ctrl-C to stop)")
    # decoded scancodes via ir-ctl receive; TR message bytes show as [addr=52]
    try:
        p = subprocess.Popen(["timeout", str(secs), "ir-ctl", "-d", rx, "-r",
                              "--mode2"], stdout=subprocess.PIPE, text=True)
        for line in p.stdout:
            print(" ", line.rstrip())
    except KeyboardInterrupt:
        pass
    except Exception as e:
        print("listen failed:", e)



IRLIB = INSTALL_DIR / "tr-ir-library-cardputerzero.json"


def _load_lib():
    import json
    try:
        d = json.load(open(IRLIB))
        return {k: v for k, v in d.items() if not k.startswith("_")}
    except Exception:
        return {}


def _send_spec(tx, spec, label=""):
    r = subprocess.run(["ir-ctl", "-d", tx, "-S", spec], capture_output=True, text=True)
    ok = r.returncode == 0
    print(("  sent " if ok else "  FAIL ") + (label or spec) + ("" if ok else "  (" + r.stderr.strip()[:50] + ")"))
    return ok


def _ask(pmt):
    try:
        return input("  " + pmt + ": ").strip()
    except EOFError:
        return ""


def cmd_lib(args):
    _need()
    tx = tx_dev()
    if not tx:
        print("no IR transmitter (check the gpio-ir-tx overlay)"); return
    lib = _load_lib()
    if not lib:
        print("library missing: " + str(IRLIB)); return
    if len(args) >= 3:
        try:
            spec = lib[args[0]][args[1]][args[2]]
        except Exception:
            print("no such entry"); return
        _send_spec(tx, spec, "%s %s %s" % (args[0], args[1], args[2])); return
    while True:
        cats = list(lib)
        print("")
        print("  UNIVERSAL REMOTE - pick a category (q to quit):")
        for i, c in enumerate(cats):
            print("   %d) %s" % (i + 1, c))
        a = _ask("category")
        if a in ("q", ""):
            return
        try:
            cat = cats[int(a) - 1]
        except Exception:
            continue
        brands = list(lib[cat])
        print("")
        print("  %s - pick a brand:" % cat)
        for i, bn in enumerate(brands):
            print("   %d) %s" % (i + 1, bn))
        a = _ask("brand")
        try:
            brand = brands[int(a) - 1]
        except Exception:
            continue
        btns = lib[cat][brand]
        while True:
            names = list(btns)
            print("")
            print("  %s %s - press a button (b=back):" % (brand, cat))
            for i, n in enumerate(names):
                print("   %d) %s" % (i + 1, n))
            a = _ask("button")
            if a in ("b", "q", ""):
                break
            try:
                name = names[int(a) - 1]
            except Exception:
                continue
            _send_spec(tx, btns[name], "%s %s %s" % (brand, cat, name))


def cmd_blastoff(args):
    """TV-B-Gone style: fire every 'power' code in the library."""
    _need()
    tx = tx_dev()
    if not tx:
        print("no IR transmitter"); return
    lib = _load_lib()
    powers = []
    for cat in ("TV", "Soundbar", "Projector"):
        for brand, btns in lib.get(cat, {}).items():
            if "power" in btns:
                powers.append((brand + " " + cat, btns["power"]))
    if not powers:
        print("no power codes in the library"); return
    print("  BLAST-OFF - sending %d power codes (point at the screen)..." % len(powers))
    print("")
    for label, spec in powers:
        _send_spec(tx, spec, label)
        time.sleep(0.25)
    print("")
    print("  done. TVs in range should have toggled power.")


CMDS = {"info": cmd_info, "learn": cmd_learn, "send": cmd_send, "list": cmd_list,
        "del": cmd_del, "nec": cmd_nec, "msg": cmd_msg, "listen": cmd_listen, "lib": cmd_lib, "blastoff": cmd_blastoff}

if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "info"
    fn = CMDS.get(cmd)
    if not fn:
        sys.exit(f"unknown '{cmd}'. one of: {', '.join(CMDS)}")
    try:
        fn(sys.argv[2:])
    except KeyboardInterrupt:
        print()
    except SystemExit:
        raise
    except Exception as e:
        sys.exit(f"error: {e}")
