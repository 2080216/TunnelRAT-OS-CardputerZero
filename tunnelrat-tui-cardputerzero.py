#!/usr/bin/env python3
# =============================================================================
#  TUNNEL R.A.T. — Local TUI  ·  CardputerZero Edition
#  Runs on the built-in LCD via the M5 APPLaunch launcher (TERM=vt100, mono)
#  or over SSH (color). Self-detecting: only shows actions whose tool is
#  actually installed, and picks whatever WiFi interface exists.
#
#  Controls:  ↑/↓ or j/k move · Enter select · q/Backspace back · Q quit
#  Authorized testing only.
# =============================================================================
import curses, os, re, subprocess, textwrap, shutil, time
from pathlib import Path

INSTALL_DIR = Path(os.environ.get("TR_INSTALL_DIR", "/opt/tunnel-rat"))
SCRIPTS_DIR = INSTALL_DIR / "scripts"
CAPTURES_DIR = INSTALL_DIR / "captures"
CAPTURE_WRAP = INSTALL_DIR / "tr-capture.sh"
DEVICE      = os.environ.get("TR_DEVICE", "cardputerzero")
DASH_PORT   = os.environ.get("TR_PORT", "8080")
AP_ADDR     = os.environ.get("TR_AP_ADDR", "192.168.50.1")
THEME_FILE  = INSTALL_DIR / "config" / "theme"
CONFIRM_FILE = INSTALL_DIR / "config" / "confirm"
RADAR_WRAP   = INSTALL_DIR / "tr-radar.sh"
SUBGHZ_WRAP  = INSTALL_DIR / "tr-subghz.sh"
GPS_WRAP     = INSTALL_DIR / "tr-gps.sh"
LORA_WRAP    = INSTALL_DIR / "tr-lora.sh"
NRF_WRAP     = INSTALL_DIR / "tr-nrf24.sh"
CC1101_WRAP  = INSTALL_DIR / "tr-cc1101.sh"
WIFI_SH      = INSTALL_DIR / "tr-wifi-cardputerzero.sh"
VENV_PY      = INSTALL_DIR / "venv" / "bin" / "python"
COMMS_CLI    = INSTALL_DIR / f"tr-comms-{DEVICE}.py"
MEDIA_CLI    = INSTALL_DIR / f"tr-media-{DEVICE}.py"
VOICE_CLI    = INSTALL_DIR / f"tr-voice-{DEVICE}.py"
NFC_CLI      = INSTALL_DIR / f"tr-nfc-{DEVICE}.py"
NFCCAP_WRAP  = INSTALL_DIR / "tr-nfccap.sh"
IR_CLI       = INSTALL_DIR / f"tr-ir-{DEVICE}.py"
# M5Stack cap apps (full-screen LCD GUIs that drive the CC1101/NFC + LoRa caps)
CAP_APPS = {
    "nfc":  "/usr/share/APPLaunch/bin/M5CardputerZero-Cap-CC1101-NFC",
    "subg": "/usr/share/APPLaunch/bin/M5CardputerZero-Cap-CC1101-SubG-Chat",
    "lora": "/usr/share/Cap-LoRa-1262/bin/Cap-LoRa-1262",
    "gps":  "/usr/share/APPLaunch/bin/M5CardputerZero-Cap-LoRa-1262-GPS",
}

BANNER = "TUNNEL R.A.T. · CardputerZero"

def have(cmd):
    return shutil.which(cmd) is not None

def wlan_iface():
    """First WiFi interface present; prefer a USB adapter (wlan1) over onboard."""
    try:
        nets = sorted(os.listdir("/sys/class/net"))
    except Exception:
        nets = []
    wl = [n for n in nets if n.startswith("wlan")]
    for pref in ("wlan1", "wlan0"):
        if pref in wl:
            return pref
    return wl[0] if wl else "wlan0"

WIFI = wlan_iface()

def read_theme():
    """'red' / 'green' (legacy) or 'color=R,G,B' (theme engine) -> curses colour name"""
    try:
        t = THEME_FILE.read_text().strip()
    except Exception:
        return "red"
    if t in ("red", "green"):
        return t
    for ln in t.splitlines():
        if ln.startswith("color="):
            try:
                import colorsys
                r, g, b = [int(v) / 255.0 for v in ln.split("=", 1)[1].split(",")[:3]]
                h, s, v = colorsys.rgb_to_hsv(r, g, b)
                if s < 0.15: return "white"
                h *= 360
                if h < 20 or h >= 330: return "red"
                if h < 70: return "yellow"
                if h < 165: return "green"
                if h < 200: return "cyan"
                if h < 265: return "blue"
                return "magenta"
            except Exception:
                return "red"
    return "red"

THEME = read_theme()
def theme_color():
    return {"red": curses.COLOR_RED, "green": curses.COLOR_GREEN,
            "yellow": curses.COLOR_YELLOW, "cyan": curses.COLOR_CYAN,
            "blue": curses.COLOR_BLUE, "magenta": curses.COLOR_MAGENTA,
            "white": curses.COLOR_WHITE}.get(THEME, curses.COLOR_RED)

def read_confirm():
    """Command-confirmation toggle (default ON): ask before each command runs."""
    try:
        return CONFIRM_FILE.read_text().strip() != "off"
    except Exception:
        return True
CONFIRM = read_confirm()

# ---------------------------------------------------------------------------
#  Menu model.  Each entry: (label, argv, need)
#    need = a program that must exist for the entry to show (None = always).
#    argv[0] of "__script__" runs SCRIPTS_DIR/<name>; other __tokens__ are verbs.
#  At launch the menu is filtered to what's installed, so missing tools
#  (kismet/zeek/dump1090/… on repos that lack them) simply don't appear.
# ---------------------------------------------------------------------------
RAW_MENU = {
    "Offensive": [
        ("nmap my subnet (ping)", ["__nmap_self__"], "nmap"),
        ("nmap AP subnet (ping)", ["__nmap_ap__"], "nmap"),
        ("nmap services (1 host)", ["__nmap_host__", "sv"], "nmap"),
        ("nmap top-ports (1 host)", ["__nmap_host__", "ports"], "nmap"),
        ("arp table",      ["arp", "-a"], "arp"),
        ("port-terminator",["__script__", "port-terminator.sh"], "__script__"),
        ("stream-killer",  ["__script__", "stream-killer.sh"], "__script__"),
        ("isolate-regex",  ["__script__", "isolate-regex.sh"], "__script__"),
    ],
    "Defensive": [
        ("suricata start", ["systemctl", "start", "suricata"], "suricata"),
        ("suricata stop",  ["systemctl", "stop", "suricata"], "suricata"),
        ("suricata status",["systemctl", "--no-pager", "status", "suricata"], "suricata"),
        ("zeek start",     ["systemctl", "start", "zeek"], "zeek"),
        ("zeek stop",      ["systemctl", "stop", "zeek"], "zeek"),
        ("clamav scan ~",  ["clamscan", "-r", "-i", os.path.expanduser("~")], "clamscan"),
        ("fail2ban status",["fail2ban-client", "status"], "fail2ban-client"),
    ],
    "BT Scan": [
        ("controllers",     ["bluetoothctl", "list"], "bluetoothctl"),
        ("adapter info",    ["bluetoothctl", "show"], "bluetoothctl"),
        ("power on",        ["bluetoothctl", "power", "on"], "bluetoothctl"),
        ("scan 15s (all)",  ["__btscan__", "auto"], "bluetoothctl"),
        ("scan 15s (LE)",   ["__btscan__", "le"], "bluetoothctl"),
        ("scan 15s (classic)", ["__btscan__", "bredr"], "bluetoothctl"),
        ("known devices",   ["bluetoothctl", "devices"], "bluetoothctl"),
        ("device info (MAC)", ["__btinfo__"], "bluetoothctl"),
    ],
    "BT Red": [
        ("spam all popups",  ["__btspam__", "all"], "__btspam__"),
        ("Apple swarm",      ["__btspam__", "apple"], "__btspam__"),
        ("Swift Pair swarm", ["__btspam__", "swift"], "__btspam__"),
        ("Fast Pair swarm",  ["__btspam__", "fastpair"], "__btspam__"),
    ],
    "SDR": [
        ("rtl probe",         ["rtl_test", "-t"], "rtl_test"),
        ("scan FM 88-108",    ["__sdr_scan__", "88M", "108M"], "rtl_power"),
        ("scan EMS/PS VHF 150-174", ["__sdr_scan__", "150M", "174M"], "rtl_power"),
        ("scan EMS/PS UHF 450-470", ["__sdr_scan__", "450M", "470M"], "rtl_power"),
        ("scan EMS Med 462-468", ["__sdr_scan__", "462M", "468M"], "rtl_power"),
        ("scan 433 band",     ["__sdr_scan__", "430M", "440M"], "rtl_power"),
        ("scan (enter MHz)",  ["__sdr_scan2__"], "rtl_power"),
        ("listen NFM (enter MHz)", ["__listen__"], "rtl_fm"),
        ("listen WFM broadcast (enter MHz)", ["__listen_wfm__"], "rtl_fm"),
        ("ADS-B start",       ["systemctl", "start", "dump1090-fa"], "dump1090-fa"),
        ("hackrf info",       ["hackrf_info"], "hackrf_info"),
    ],
    "Radar": [
        ("open radar (WiFi+BT+SDR)", ["__radar__"], "nmcli"),
        ("RF geiger counter",    ["__radar__", "--geiger"], "nmcli"),
        ("radar help",           ["__radarhelp__"], None),
    ],
    "Comms": [
        ("init vault",      ["__comms__", "init"],    "__comms__"),
        ("unlock",          ["__comms__", "unlock"],  "__comms__"),
        ("my key (whoami)", ["__comms__", "whoami"],  "__comms__"),
        ("contacts",        ["__comms__", "contacts"],"__comms__"),
        ("add contact",     ["__comms__", "add"],     "__comms__"),
        ("inbox",           ["__comms__", "inbox"],   "__comms__"),
        ("send message",    ["__comms__", "send"],    "__comms__"),
        ("lock",            ["__comms__", "lock"],    "__comms__"),
    ],
    "Voice": [
        ("record + send (10s)", ["__voice__", "send"],  "__voice__"),
        ("voice inbox",         ["__voice__", "inbox"], "__voice__"),
        ("play a clip",         ["__voice__", "play"],  "__voice__"),
        ("mic test (rec+play)", ["__voice__", "rec"],   "__voice__"),
    ],
    "NFC": [
        ("NFC reader (cap)",    ["__cap__", "nfc"],   "__cap__"),
        ("Tag Hunter (beeps)",  ["__nfccap__", "hunt"],  "__nfccap__"),
        ("cap chip probe",      ["__nfccap__", "probe"], "__nfccap__"),
    ],
    "Sub-GHz": [
        ("waterfall / analyzer", ["__subghz__"],       "__subghz__"),
        ("CC1101 probe (hat)",  ["__cc1101__", "probe"], "__cc1101__"),
        ("CC1101 spectrum (panel)", ["__cc1101__", "spectrum", "433"], "__cc1101__"),
        ("CC1101 RSSI scan 433", ["__cc1101__", "scan", "433"], "__cc1101__"),
        ("CC1101 RSSI scan 315", ["__cc1101__", "scan", "315"], "__cc1101__"),
        ("CC1101 capture 315",  ["__cc1101__", "capture", "315"], "__cc1101__"),
        ("CC1101 capture 433",  ["__cc1101__", "capture", "433.92"], "__cc1101__"),
        ("CC1101 replay last",  ["__cc1101__", "replay"], "__cc1101__"),
        ("CC1101 jam 433.92",   ["__cc1101__", "jam", "433.92", "6"], "__cc1101__"),
        ("SubG chat (cap)",     ["__cap__", "subg"],  "__cap__"),
    ],
    "LoRa": [
        ("LoRa probe (SX1262)", ["__lora__", "probe"], "__lora__"),
        ("sniff airspace",      ["__lora__", "sniff"], "__lora__"),
        ("scan channels",       ["__lora__", "scan"], "__lora__"),
        ("secure chat (AES)",   ["__lora__", "chat"], "__lora__"),
        ("GPS beacon (track)",  ["__lora__", "beacon"], "__lora__"),
        ("track beacons",       ["__lora__", "track"], "__lora__"),
        ("send ping",           ["__lora__", "send", "Tunnel R.A.T. ping"], "__lora__"),
        ("listen",              ["__lora__", "listen"], "__lora__"),
        ("jam (DoS)",           ["__lora__", "jam", "8"], "__lora__"),
        ("LoRa cap GUI (M5)",   ["__cap__", "lora"],  "__cap__"),
    ],
    "nRF24": [
        ("nRF24 probe",         ["__nrf__", "probe"], "__nrf__"),
        ("2.4GHz scanner",      ["__nrf__", "scan"], "__nrf__"),
        ("promiscuous sniff",   ["__nrf__", "sniff"], "__nrf__"),
        ("MouseJack hunt",      ["__nrf__", "mousejack"], "__nrf__"),
        ("jam + rat-storm FX",  ["__nrf__", "jam", "45", "8"], "__nrf__"),
    ],
    "GPS": [
        ("GPS display (panel)", ["__gps__"],          "__gps__"),
        ("GPS (cap)",           ["__cap__", "gps"],   "__cap__"),
    ],
    "IR": [
        ("ir devices (info)",   ["__ir__", "info"],   "__ir__"),
        ("learn a button",      ["__ir__", "learn"],  "__ir__"),
        ("send a button",       ["__ir__", "send"],   "__ir__"),
        ("universal remote",    ["__ir__", "lib"],    "__ir__"),
        ("TV-B-Gone (blast)",   ["__ir__", "blastoff"], "__ir__"),
        ("saved captures",      ["__ir__", "list"],   "__ir__"),
        ("send IR message",     ["__ir__", "msg"],    "__ir__"),
        ("listen for IR",       ["__ir__", "listen"], "__ir__"),
    ],
    "Wardriving": [
        ("kismet start",   ["systemctl", "start", "kismet"], "kismet"),
        ("kismet stop",    ["systemctl", "stop", "kismet"], "kismet"),
        ("gps sample",     ["timeout", "5", "gpspipe", "-w", "-n", "8"], "gpspipe"),
        ("wifi scan",      ["__wifiscan__"], "iw"),
        ("monitor mode",   ["__monitor__"], "airmon-ng"),
    ],
    "Capture": [
        ("tcpdump 30s (iface)",   ["__pcap__"], "tcpdump"),
        ("BT HCI capture 30s",    ["__btcap__", "hci"], "btmon"),
        ("BLE scan+capture 30s",  ["__btcap__", "le"], "btmon"),
        ("wifi monitor (how-to)", ["__wmonhelp__"], None),
        ("list captures",         ["__caps__"], None),
    ],
    "Blue Team": [
        ("AP survey (open/weak)",   ["__wifi__", "blue", "survey"], "iw"),
        ("rogue / evil-twin scan",  ["__wifi__", "blue", "rogue"], "iw"),
        ("deauth-frame watch",      ["__wifi__", "blue", "deauth-watch"], "tshark"),
        ("beacon-flood detector",   ["__wifi__", "blue", "beacon-watch"], "tshark"),
        ("who's on my LAN",         ["__wifi__", "blue", "lan"], None),
        ("my own exposure",         ["__wifi__", "blue", "exposure"], None),
    ],
    "Red Team": [
        ("monitor mode toggle",     ["__wifi__", "red", "mon"], "iw"),
        ("AP + client recon",       ["__wifi__", "red", "recon"], "airodump-ng"),
        ("probe-request sniff",     ["__wifi__", "red", "probes"], "tshark"),
        ("WPA handshake capture",   ["__wifi__", "red", "handshake"], "airodump-ng"),
        ("deauth a client/AP",      ["__wifi__", "red", "deauth"], "aireplay-ng"),
        ("PMKID capture",           ["__wifi__", "red", "pmkid"], "hcxdumptool"),
        ("beacon flood (fake APs)", ["__wifi__", "red", "beacon-flood"], "mdk4"),
        ("evil twin (clone SSID)",  ["__wifi__", "red", "eviltwin"], "hostapd"),
        ("rogue AP (passthrough)",  ["__wifi__", "red", "rogueap"], "hostapd"),
        ("karma (probe responder)", ["__wifi__", "red", "karma"], "hostapd"),
        ("captive portal",          ["__wifi__", "red", "portal"], "hostapd"),
    ],
    "Network": [
        ("ip addr",        ["ip", "-brief", "addr"], None),
        ("show route",     ["ip", "route"], None),
        ("AP on (drops wlan0 wifi!)",  ["__confirm_ap_on__"],  "hostapd"),
        ("AP off",         ["systemctl", "stop", "hostapd", "dnsmasq", "tunnel-rat-ap"], "hostapd"),
    ],
    "OSINT": [
        ("whois lookup",      ["__osint__", "whois"], "whois"),
        ("DNS records",       ["__osint__", "dns"], "dig"),
        ("subdomain enum",    ["__osint__", "dnsrecon"], "dnsrecon"),
        ("theHarvester",      ["__osint__", "harvest"], "theHarvester"),
        ("username hunt",     ["__osint__", "sherlock"], "sherlock"),
        ("email to accounts", ["__osint__", "holehe"], "holehe"),
        ("web fingerprint",   ["__osint__", "whatweb"], "whatweb"),
        ("TLS/cert scan",     ["__osint__", "sslscan"], "sslscan"),
        ("service scan",      ["__osint__", "nmap"], "nmap"),
        ("file metadata",     ["__osint__", "meta"], "exiftool"),
    ],
    "System": [
        ("status",         ["__status__"], None),
        ("self-test (all tools)", ["__selftest__"], None),
        ("confirm commands: toggle", ["__toggle_confirm__"], None),
        ("dashboard info", ["__dash__"], None),
        ("start dashboard",["systemctl", "start", "tunnel-rat-dashboard"], None),
        ("shell",          ["__shell__"], None),
        ("reboot",         ["__confirm__", "reboot"], None),
        ("power off",      ["__confirm__", "poweroff"], None),
    ],
}

def build_menu():
    out = {}
    for sec, items in RAW_MENU.items():
        keep = []
        for label, argv, need in items:
            if need is None:
                keep.append((label, argv))
            elif need == "__script__":
                if (SCRIPTS_DIR / argv[1]).exists():
                    keep.append((label, argv))
            elif need == "__btspam__":
                if (INSTALL_DIR / "tr-btspam-cardputerzero.py").exists():
                    keep.append((label, argv))
            elif need == "__subghz__":
                if SUBGHZ_WRAP.exists():
                    keep.append((label, argv))
            elif need == "__cc1101__":
                if CC1101_WRAP.exists():
                    keep.append((label, argv))
            elif need == "__gps__":
                if GPS_WRAP.exists():
                    keep.append((label, argv))
            elif need == "__lora__":
                if LORA_WRAP.exists():
                    keep.append((label, argv))
            elif need == "__nrf__":
                if NRF_WRAP.exists():
                    keep.append((label, argv))
            elif need == "__comms__":
                if COMMS_CLI.exists():
                    keep.append((label, argv))
            elif need == "__media__":
                if MEDIA_CLI.exists():
                    keep.append((label, argv))
            elif need == "__voice__":
                if VOICE_CLI.exists():
                    keep.append((label, argv))
            elif need == "__cap__":
                if Path(CAP_APPS.get(argv[1], "")).exists():
                    keep.append((label, argv))
            elif need == "__nfc__":
                if NFC_CLI.exists():
                    keep.append((label, argv))
            elif need == "__nfccap__":
                if NFCCAP_WRAP.exists():
                    keep.append((label, argv))
            elif need == "__ir__":
                if IR_CLI.exists():
                    keep.append((label, argv))
            elif have(need):
                keep.append((label, argv))
        if keep:
            out[sec] = keep
    return out

MENU = build_menu()
TOP = list(MENU.keys())

# --- exec --------------------------------------------------------------------
def run_and_show(stdscr, label, argv):
    global CONFIRM
    tok = argv[0] if argv else ""
    if tok == "__script__":
        p = SCRIPTS_DIR / argv[1]
        if not p.exists():
            return pager(stdscr, label, f"{argv[1]} isn't present.\nPull it from your "
                         f"Tunnel-R.A.T. repo into\n{SCRIPTS_DIR}")
        argv = [str(p)]
    elif tok == "__nmap_self__":
        net = _my_subnet()
        if not net:
            return pager(stdscr, label, "couldn't determine your subnet")
        # host-discovery only (-sn) + capped parallelism = light on the CM0
        argv = ["nmap", "-sn", "-T3", "--max-parallelism", "24",
                "--max-retries", "1", net]
    elif tok == "__nmap_ap__":
        argv = ["nmap", "-sn", "-T3", "--max-parallelism", "24",
                "--max-retries", "1", "192.168.50.0/24"]
    elif tok == "__wifiscan__":
        argv = ["iw", "dev", WIFI, "scan"]
    elif tok == "__nmap_host__":
        host = ask(stdscr, "host/IP:")
        if not host: return
        # CM0-safe single-host scan: slow timing, top-100 ports, capped
        # parallelism. Full/-T4 scans balloon RAM on 512MB and lock the board
        # up via swap thrash — that's what was freezing it.
        base = ["nmap", "-T2", "-F", "--max-parallelism", "16",
                "--max-retries", "1", "--host-timeout", "90s"]
        argv = base + (["-sV", "--version-intensity", "2", host]
                       if argv[1] == "sv" else [host])
    elif tok == "__sdr_scan__":
        argv = ["timeout", "12", "rtl_power", "-f", f"{argv[1]}:{argv[2]}:50k",
                "-g", "25", "-1", "/dev/stdout"]
    elif tok == "__sdr_scan2__":
        rng = ask(stdscr, "range MHz e.g. 300-350:")
        if "-" not in rng: return
        a, b = rng.split("-", 1)
        argv = ["timeout", "12", "rtl_power", "-f", f"{a.strip()}M:{b.strip()}M:50k",
                "-g", "25", "-1", "/dev/stdout"]
    elif tok == "__listen__":
        return do_listen(stdscr, wide=False)
    elif tok == "__listen_wfm__":
        return do_listen(stdscr, wide=True)
    elif tok == "__btspam__":
        sh = INSTALL_DIR / "tr-btspam-cardputerzero.py"
        if not sh.exists():
            return pager(stdscr, "bt spam", "bt spam helper missing.\nre-run the installer.")
        curses.endwin(); os.system("clear")
        os.system("sudo -n %s %s" % (sh, " ".join(argv[1:])))
        return
    elif tok == "__osint__":
        sh = INSTALL_DIR / "tr-osint-cardputerzero.sh"
        if not sh.exists():
            return pager(stdscr, "osint", "osint toolkit missing.\n"
                         "run tr-osint-install-cardputerzero.sh")
        curses.endwin(); os.system("clear")
        os.system("%s %s" % (sh, " ".join(argv[1:])))
        return
    elif tok == "__wifi__":
        if not WIFI_SH.exists():
            return pager(stdscr, "wifi", "wifi helper missing.\n"
                         "re-run the installer or push tr-wifi-cardputerzero.sh")
        curses.endwin(); os.system("clear")
        os.system("sudo -n %s %s" % (WIFI_SH, " ".join(argv[1:])))
        return
    elif tok == "__cc1101__":
        if not CC1101_WRAP.exists():
            return pager(stdscr, "cc1101", "CC1101 driver missing - re-run the installer")
        curses.endwin(); os.system("clear")
        os.system("sudo -n %s %s; printf '\n[enter to return] '; read _" % (CC1101_WRAP, " ".join(argv[1:])))
        return
    elif tok == "__nrf__":
        if not NRF_WRAP.exists():
            return pager(stdscr, "nrf24", "nRF24 driver missing - re-run the installer")
        curses.endwin(); os.system("clear")
        os.system("sudo -n %s %s; printf '\n[enter to return] '; read _" % (NRF_WRAP, " ".join(argv[1:])))
        return
    elif tok == "__lora__":
        if not LORA_WRAP.exists():
            return pager(stdscr, "lora", "LoRa driver missing - re-run the installer")
        curses.endwin(); os.system("clear")
        os.system("sudo -n %s %s; printf '\n[enter to return] '; read _" % (LORA_WRAP, " ".join(argv[1:])))
        return
    elif tok == "__gps__":
        if not GPS_WRAP.exists():
            return pager(stdscr, "gps", "GPS display missing - re-run the installer")
        curses.endwin(); os.system("clear")
        print("GPS - searching for sats (needs sky view). g logs a fix, Esc quits.\n")
        os.system("sudo -n " + str(GPS_WRAP))
        return
    elif tok == "__subghz__":
        if not SUBGHZ_WRAP.exists():
            return pager(stdscr, "sub-ghz", "sub-ghz analyzer missing - re-run the installer\n(needs rtl-sdr: tr-sdr-install-cardputerzero.sh)")
        curses.endwin(); os.system("clear")
        print("Sub-GHz waterfall - F/X band, Z/C gain, [ ] span, p log peak, Esc quit.\n")
        os.system("sudo -n " + str(SUBGHZ_WRAP))
        return
    elif tok == "__radar__":
        if not RADAR_WRAP.exists():
            return pager(stdscr, "radar", "radar helper missing.\nre-run the installer "
                         "or push tr-radar.sh + tr-radar-cardputerzero.py")
        curses.endwin(); os.system("clear")
        extra = " " + " ".join(argv[1:]) if len(argv) > 1 else ""
        if extra:
            print("Starting RF geiger counter - [ ] tune, h presets, g radar, q quit.\n")
        else:
            print("Starting radar - 1-7 toggle layers, n/p select, g geiger, q quit.\n")
        os.system("sudo -n " + str(RADAR_WRAP) + extra)
        return
    elif tok == "__comms__":
        sub = argv[1] if len(argv) > 1 else "status"
        if not COMMS_CLI.exists():
            return pager(stdscr, "comms", "comms engine missing - re-run installer")
        curses.endwin(); os.system("clear")
        os.system(f"sh -c '{VENV_PY} {COMMS_CLI} {sub}; "
                  f"printf \"\\n[enter to return] \"; read _'")
        return
    elif tok == "__media__":
        sub = " ".join(argv[1:]) if len(argv) > 1 else "menu"
        if not MEDIA_CLI.exists():
            return pager(stdscr, "media", "media engine missing - re-run installer")
        curses.endwin(); os.system("clear")
        # 'menu' is its own interactive loop; one-shot subs get a return prompt
        if argv[1] == "menu":
            os.system(f"{VENV_PY} {MEDIA_CLI} menu")
        else:
            os.system(f"sh -c '{VENV_PY} {MEDIA_CLI} {sub}; "
                      f"printf \"\\n[enter to return] \"; read _'")
        return
    elif tok == "__voice__":
        sub = argv[1] if len(argv) > 1 else "inbox"
        if not VOICE_CLI.exists():
            return pager(stdscr, "voice", "voice engine missing - re-run installer")
        curses.endwin(); os.system("clear")
        os.system(f"sh -c '{VENV_PY} {VOICE_CLI} {sub}; "
                  f"printf \"\\n[enter to return] \"; read _'")
        return
    elif tok == "__nfccap__":
        if not NFCCAP_WRAP.exists():
            return pager(stdscr, "nfccap", "native cap NFC driver missing - re-run the installer")
        curses.endwin(); os.system("clear")
        os.system("sudo -n %s %s; printf '\n[enter to return] '; read _" % (NFCCAP_WRAP, " ".join(argv[1:])))
        return
    elif tok == "__cap__":
        key = argv[1] if len(argv) > 1 else "nfc"
        binp = CAP_APPS.get(key, "")
        if not binp or not Path(binp).exists():
            return pager(stdscr, "cap", "cap app not installed - needs the M5 cap package")
        curses.endwin(); os.system("clear")
        # M5 cap apps are full-screen LCD GUIs, run as root via the gpio sudoers
        os.system(f'sudo -n "{binp}" "" >/tmp/tr-cap.log 2>&1 || '
                  f'(printf "cap app exited (see /tmp/tr-cap.log)\\n[enter] "; read _)')
        os.system("clear")
        return
    elif tok == "__nfc__":
        sub = argv[1] if len(argv) > 1 else "info"
        if not NFC_CLI.exists():
            return pager(stdscr, "nfc", "nfc engine missing - re-run installer")
        curses.endwin(); os.system("clear")
        os.system(f"sh -c '{VENV_PY} {NFC_CLI} {sub}; "
                  f"printf \"\\n[enter to return] \"; read _'")
        return
    elif tok == "__ir__":
        sub = argv[1] if len(argv) > 1 else "info"
        if not IR_CLI.exists():
            return pager(stdscr, "ir", "ir engine missing - re-run installer")
        curses.endwin(); os.system("clear")
        os.system(f"sh -c '{VENV_PY} {IR_CLI} {sub}; "
                  f"printf \"\\n[enter to return] \"; read _'")
        return
    elif tok == "__radarhelp__":
        return pager(stdscr, "radar",
            "Full-color radar on the LCD.\n\n"
            "Layers:\n 1 WiFi (green)\n 2 Bluetooth (blue)\n"
            " 3 sub-GHz (amber) - needs CC1101 cap\n 4 NFC (purple) - needs cap\n\n"
            "Trackers (AirTag/Tile/SmartTag) show RED with a beep;\n"
            "one that sticks around flips to FOLLOWING!.\n\n"
            "Signal = distance from center. Bearing is a stable\n"
            "per-device angle, not a real direction.\n\n"
            "Keys: 1-4 toggle layers, q quit.")
    elif tok == "__toggle_confirm__":
        CONFIRM = not CONFIRM
        try:
            CONFIRM_FILE.parent.mkdir(parents=True, exist_ok=True)
            CONFIRM_FILE.write_text("on" if CONFIRM else "off")
        except Exception:
            pass
        return pager(stdscr, "confirm",
                     f"command confirmation is now {'ON' if CONFIRM else 'OFF'}.\n\n"
                     "ON  = show each command and ask before it runs\n"
                     "OFF = run menu actions immediately")
    elif tok == "__btscan__":
        mode = {"le": "le", "bredr": "bredr", "auto": "on"}.get(argv[1], "on")
        subprocess.run(["bluetoothctl", "--timeout", "15", "scan", mode],
                       capture_output=True, text=True)
        r = subprocess.run(["bluetoothctl", "devices"], capture_output=True, text=True)
        return pager(stdscr, f"bt scan ({argv[1]})", r.stdout or "(nothing found)")
    elif tok == "__btinfo__":
        mac = ask(stdscr, "device MAC:")
        if not mac: return
        argv = ["bluetoothctl", "info", mac]
    elif tok == "__monitor__":
        return pager(stdscr, label, f"To put {WIFI} in monitor mode:\n\n"
                     f"  sudo airmon-ng start {WIFI}\n\nNeeds a USB adapter that supports\n"
                     f"monitor mode — the onboard radio usually doesn't.")
    elif tok == "__pcap__":
        iface = ask(stdscr, "iface e.g. eth0/wlan0:")
        if not re.fullmatch(r"[A-Za-z0-9._-]+", iface or ""):
            return pager(stdscr, "capture", "enter an interface name")
        return _cap(stdscr, "tcpdump", iface,
                    f"{CAPTURES_DIR}/tcpdump/cap-{time.strftime('%Y%m%d-%H%M%S')}.pcap")
    elif tok == "__btcap__":
        if argv[1] == "le":
            subprocess.Popen(["bluetoothctl", "--timeout", "30", "scan", "le"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return _cap(stdscr, "btmon", "-",
                    f"{CAPTURES_DIR}/bluetooth/bt-{argv[1]}-{time.strftime('%Y%m%d-%H%M%S')}.pcap")
    elif tok == "__wmonhelp__":
        return pager(stdscr, "wifi monitor",
            f"Capturing ALL wifi frames over the air needs a monitor-capable\n"
            f"adapter (the onboard radio usually can't). With a USB adapter:\n\n"
            f"  sudo airmon-ng start {WIFI}\n"
            f"  then Capture > tcpdump on {WIFI}mon\n\n"
            f"That .pcap opens in Wireshark with all 802.11 frames.")
    elif tok == "__caps__":
        r = subprocess.run(["sh", "-c",
            f"find '{CAPTURES_DIR}' -type f -printf '%f  %sb\\n' 2>/dev/null | tail -40"],
            capture_output=True, text=True)
        return pager(stdscr, "captures", r.stdout or "(none yet)")
    elif tok == "__status__":
        return pager(stdscr, "status", status_text())
    elif tok == "__selftest__":
        script = INSTALL_DIR / f"tr-selftest-{DEVICE}.sh"
        if script.exists():
            try:
                r = subprocess.run(["bash", str(script)], capture_output=True,
                                   text=True, timeout=60)
                return pager(stdscr, "self-test", (r.stdout or "") + (r.stderr or ""))
            except Exception as e:
                return pager(stdscr, "self-test", f"[error: {e}]")
        return pager(stdscr, "self-test", selftest_text())
    elif tok == "__dash__":
        return pager(stdscr, "dashboard",
                     f"Dashboard (color + themes live here):\n  http://{AP_ADDR}:{DASH_PORT}\n\n"
                     f"Reachable from any device on the same network.\nStart it: System > start dashboard")
    elif tok == "__shell__":
        curses.endwin(); os.system("clear"); os.system(os.environ.get("SHELL", "/bin/bash")); return
    elif tok == "__confirm__":
        if confirm(stdscr, f"{argv[1]}?  (y/n)"):
            curses.endwin(); subprocess.run([argv[1]])
        return
    elif tok == "__confirm_ap_on__":
        if confirm(stdscr, "AP will drop wlan0 wifi. continue? (y/n)"):
            argv = ["systemctl", "start", "tunnel-rat-ap", "hostapd", "dnsmasq"]
        else:
            return
    if CONFIRM and not confirm_run(stdscr, argv):
        return
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=120)
        out = (p.stdout or "") + (p.stderr or "")
    except FileNotFoundError: out = f"[not installed: {argv[0]}]"
    except subprocess.TimeoutExpired: out = "[timed out]"
    except Exception as e: out = f"[error: {e}]"
    pager(stdscr, label, out or "(no output)")

def _my_subnet():
    try:
        r = subprocess.run(["ip", "-o", "-f", "inet", "addr", "show"],
                           capture_output=True, text=True)
        for line in r.stdout.splitlines():
            if "127.0.0.1" in line: continue
            parts = line.split()
            if len(parts) >= 4 and "/" in parts[3]:
                import ipaddress
                return str(ipaddress.ip_network(parts[3], strict=False))
    except Exception:
        pass
    return None

def status_text():
    lines = [f"wifi iface: {WIFI}"]
    try:
        with open("/proc/loadavg") as f: lines.append("load " + f.read().split()[0])
    except Exception: pass
    try:
        mem = {}
        for l in open("/proc/meminfo"):
            k, v = l.split(":"); mem[k] = int(v.strip().split()[0])
        used = (mem["MemTotal"] - mem["MemAvailable"]) // 1024
        lines.append(f"ram {used}/{mem['MemTotal']//1024}MB")
        if mem.get("SwapTotal"):
            lines.append(f"swap {(mem['SwapTotal']-mem['SwapFree'])//1024}/{mem['SwapTotal']//1024}MB")
    except Exception: pass
    t = Path("/sys/class/thermal/thermal_zone0/temp")
    if t.exists():
        try: lines.append(f"temp {int(t.read_text())/1000:.0f}C")
        except Exception: pass
    for s in ("tunnel-rat-dashboard", "hostapd", "suricata"):
        r = subprocess.run(["systemctl", "is-active", s], capture_output=True, text=True)
        lines.append(f"{s}: {r.stdout.strip() or '?'}")
    return "\n".join(lines)

def selftest_text():
    """Inline fallback if the tr-selftest script isn't installed."""
    tools = ["nmap", "tcpdump", "tshark", "bluetoothctl", "rtl_test", "rtl_fm",
             "rtl_power", "hackrf_info", "kismet", "gpspipe", "aircrack-ng",
             "hcxdumptool", "iw", "pw-play"]
    lines = ["Tunnel R.A.T. self-test (fallback)", "-" * 34, "Tools:"]
    for t in tools:
        lines.append(f"  {'PASS' if have(t) else 'FAIL'}  {t}")
    lines.append("Capture helper:")
    lines.append(f"  {'PASS' if CAPTURE_WRAP.exists() else 'FAIL'}  {CAPTURE_WRAP}")
    lines.append(f"WiFi iface: {WIFI}")
    return "\n".join(lines)

def do_listen(stdscr, wide):
    """Tune rtl_fm and play out the speaker (PipeWire ES8389). wide=broadcast FM."""
    f = ask(stdscr, "listen WFM MHz e.g. 101.1:" if wide else "listen NFM MHz e.g. 155.34:")
    if not re.fullmatch(r"[0-9.]+", f or ""):
        return pager(stdscr, "listen", "numbers only (e.g. 101.1)")
    if wide:
        demod, rate = "-M wbfm -g 40", "32000"      # broadcast FM; rtl_fm sets 32k out
    else:
        demod, rate = "-M fm -s 24k -g 40 -l 0", "24000"
    if have("pw-play"):
        sink = (f"rtl_fm -f {{f}}M {demod} - | "
                f"pw-play --rate {rate} --channels 1 --format s16 --raw - 2>/dev/null")
    elif have("aplay"):
        sink = (f"rtl_fm -f {{f}}M {demod} - | "
                f"aplay -r {rate} -f S16_LE -t raw -c 1 2>/dev/null")
    else:
        return pager(stdscr, "listen", "no audio player (pw-play/aplay) found")
    os.system("wpctl set-volume @DEFAULT_AUDIO_SINK@ 0.85 2>/dev/null")
    curses.endwin(); os.system("clear")
    kind = "wide FM / broadcast" if wide else "narrow FM"
    print(f"Listening {f} MHz ({kind}) on the speaker — Ctrl-C to stop.\n")
    os.system(sink.format(f=f))
    return

def _cap(stdscr, mode, arg, out):
    """Run the root capture helper (scoped sudoers rule) -> pcap, then summarize."""
    os.makedirs(os.path.dirname(out), exist_ok=True)
    try:
        r = subprocess.run(["sudo", "-n", str(CAPTURE_WRAP), mode, arg, "30", out],
                           capture_output=True, text=True, timeout=55)
    except Exception as e:
        return pager(stdscr, "capture", f"[error: {e}]")
    err = (r.stderr or "")
    if "password is required" in err or "No such file" in err or r.returncode == 127:
        return pager(stdscr, "capture", "capture helper/root rule missing.\n"
                     "Re-run the installer, or run the TUI with sudo over SSH.")
    cnt = subprocess.run(["sh", "-c", f"tcpdump -r '{out}' -nn 2>/dev/null | wc -l"],
                         capture_output=True, text=True).stdout.strip() or "?"
    return pager(stdscr, mode, f"saved: {out}\npackets: {cnt}\n\n"
                 "Open in Wireshark, or download it from the dashboard Files tab.\n\n"
                 + (r.stdout or err).strip()[:300])

# --- curses helpers ----------------------------------------------------------
def apply_colors():
    try:
        if not curses.has_colors():
            return                      # M5 launcher terminal (TERM=vt100) — mono
        curses.start_color()
        try:
            curses.use_default_colors(); bg = -1
        except Exception:
            bg = curses.COLOR_BLACK
        curses.init_pair(1, theme_color(), bg)
        curses.init_pair(2, theme_color(), bg)
    except Exception:
        pass

def draw_menu(stdscr, title, items, sel):
    stdscr.erase()
    h, w = stdscr.getmaxyx()
    stdscr.addnstr(0, 0, BANNER[:w-1], w-1, curses.A_BOLD | curses.color_pair(1))
    stdscr.addnstr(1, 0, ("─"*(w-1))[:w-1], w-1, curses.color_pair(2))
    stdscr.addnstr(1, 1, f" {title} "[:w-2], w-2, curses.A_BOLD | curses.color_pair(1))
    top = 2; view = h - top - 1
    start = max(0, min(sel - view // 2, max(0, len(items) - view)))
    for i in range(start, min(len(items), start + view)):
        label = items[i][0] if isinstance(items[i], tuple) else items[i]
        y = top + (i - start)
        if i == sel:
            stdscr.addnstr(y, 0, ("> " + label).ljust(w-1)[:w-1], w-1,
                           curses.A_REVERSE | curses.A_BOLD | curses.color_pair(1))
        else:
            stdscr.addnstr(y, 2, label[:w-3], w-3, curses.color_pair(1))
    stdscr.addnstr(h-1, 0, "up/dn Enter  q:back Q:quit"[:w-1], w-1, curses.color_pair(2))
    stdscr.refresh()

def pager(stdscr, title, text):
    h, w = stdscr.getmaxyx(); lines = []
    for raw in text.splitlines() or [""]:
        lines.extend(textwrap.wrap(raw, max(1, w-1)) or [""])
    pos = 0
    while True:
        stdscr.erase()
        stdscr.addnstr(0, 0, f"[{title}]"[:w-1], w-1, curses.A_BOLD | curses.color_pair(1))
        for i in range(1, h-1):
            idx = pos + i - 1
            if idx < len(lines): stdscr.addnstr(i, 0, lines[idx][:w-1], w-1, curses.color_pair(1))
        stdscr.addnstr(h-1, 0, "up/dn scroll  q:back"[:w-1], w-1, curses.color_pair(2))
        stdscr.refresh()
        c = stdscr.getch()
        if c in (ord('q'), ord('Q'), 27, ord('`'), curses.KEY_BACKSPACE, 127): return
        if c in (curses.KEY_DOWN, ord('j')) and pos < max(0, len(lines)-(h-2)): pos += 1
        if c in (curses.KEY_UP, ord('k')) and pos > 0: pos -= 1
        if c == ord(' '): pos = min(pos + (h-3), max(0, len(lines)-(h-2)))

def confirm(stdscr, q):
    h, w = stdscr.getmaxyx()
    stdscr.addnstr(h-1, 0, q.ljust(w-1)[:w-1], w-1, curses.A_REVERSE | curses.color_pair(1))
    stdscr.refresh()
    while True:
        c = stdscr.getch()
        if c in (ord('y'), ord('Y')): return True
        if c in (ord('n'), ord('N'), 27, ord('q')): return False

def confirm_run(stdscr, argv):
    """Show the resolved command and ask before running it (Enter=run, q=cancel)."""
    h, w = stdscr.getmaxyx()
    stdscr.erase()
    stdscr.addnstr(0, 0, "About to run:"[:w-1], w-1, curses.A_BOLD | curses.color_pair(1))
    y = 2
    for line in textwrap.wrap(" ".join(argv), max(1, w-2)) or [""]:
        if y < h-2:
            stdscr.addnstr(y, 1, line[:w-2], w-2, curses.color_pair(1)); y += 1
    stdscr.addnstr(h-1, 0, "Enter=run   q=cancel"[:w-1], w-1,
                   curses.A_REVERSE | curses.A_BOLD | curses.color_pair(1))
    stdscr.refresh()
    while True:
        c = stdscr.getch()
        if c in (curses.KEY_ENTER, 10, 13, ord('y'), ord('Y')): return True
        if c in (ord('q'), ord('n'), ord('N'), 27, ord('`'), curses.KEY_BACKSPACE, 127): return False

def ask(stdscr, prompt):
    """Prompt for a line of text at the bottom of the screen."""
    h, w = stdscr.getmaxyx()
    curses.echo()
    try: curses.curs_set(1)
    except Exception: pass
    stdscr.addnstr(h-1, 0, (prompt + " ").ljust(w-1)[:w-1], w-1, curses.A_REVERSE)
    stdscr.refresh()
    try:
        s = stdscr.getstr(h-1, min(len(prompt) + 1, w-2), 48).decode("utf-8", "replace").strip()
    except Exception:
        s = ""
    curses.noecho()
    try: curses.curs_set(0)
    except Exception: pass
    return s

def nav(stdscr, title, items):
    sel = 0
    while True:
        draw_menu(stdscr, title, items, sel)
        c = stdscr.getch()
        if c in (curses.KEY_DOWN, ord('j')): sel = (sel + 1) % len(items)
        elif c in (curses.KEY_UP, ord('k')): sel = (sel - 1) % len(items)
        elif c in (ord('q'), 27, ord('`'), curses.KEY_BACKSPACE, 127): return
        elif c in (curses.KEY_ENTER, 10, 13): return ("select", sel)

def _section_arg():
    """--section NAME  -> open straight into that section (HOME launcher tiles).
    Backing out of the section returns to the caller (HOME), not the main menu."""
    import sys
    a = sys.argv[1:]
    if "--section" in a:
        i = a.index("--section")
        if i + 1 < len(a):
            want = a[i + 1].strip().lower()
            for t in TOP:
                if t.lower() == want or t.lower().startswith(want):
                    return t
    return None

def _item_arg():
    """--item SECTION LABEL -> run that one menu entry, then exit (HOME folders)."""
    import sys
    a = sys.argv[1:]
    if "--item" in a:
        i = a.index("--item")
        if i + 2 < len(a):
            sec, lab = a[i + 1], a[i + 2]
            for t in TOP:
                if t.lower() == sec.lower():
                    for label, argv in MENU[t]:
                        if label == lab:
                            return (label, argv)
    return None

def main(stdscr):
    try: curses.curs_set(0)
    except Exception: pass
    apply_colors()
    stdscr.keypad(True)
    if not TOP:
        pager(stdscr, "Tunnel R.A.T.", "No tools detected under /opt/tunnel-rat.\n"
              "Run the installer first."); return
    one = _item_arg()
    if one:
        run_and_show(stdscr, one[0], one[1]); return
    direct = _section_arg()
    if direct:
        items = MENU[direct]
        while True:
            r = nav(stdscr, direct, items)
            if not r: return
            _, idx = r
            label, argv = items[idx]
            run_and_show(stdscr, label, argv)
    sel = 0
    while True:
        draw_menu(stdscr, "main", [(t, True) for t in TOP], sel)
        c = stdscr.getch()
        if c in (curses.KEY_DOWN, ord('j')): sel = (sel + 1) % len(TOP)
        elif c in (curses.KEY_UP, ord('k')): sel = (sel - 1) % len(TOP)
        elif c in (ord('Q'), 27, ord('`')): return      # Esc / ` (Cardputer ESC key) = back to HOME
        elif c in (curses.KEY_ENTER, 10, 13):
            section = TOP[sel]; items = MENU[section]
            while True:
                r = nav(stdscr, section, items)
                if not r: break
                _, idx = r
                label, argv = items[idx]
                run_and_show(stdscr, label, argv)

if __name__ == "__main__":
    import sys, json
    if "--list" in sys.argv:
        # machine-readable menu for the HOME folders: {"Section": ["label", ...]}
        want = sys.argv[sys.argv.index("--list") + 1:] if sys.argv.index("--list") + 1 < len(sys.argv) else []
        out = {t: [lab for lab, _ in MENU[t]] for t in TOP if not want or t.lower() in [w.lower() for w in want]}
        print(json.dumps(out)); sys.exit(0)
    try: curses.wrapper(main)
    except KeyboardInterrupt: pass
