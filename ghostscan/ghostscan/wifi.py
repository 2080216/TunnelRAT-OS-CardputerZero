"""Wi-Fi access point discovery.

Uses NetworkManager (nmcli) when it is running, which needs no root and
leaves the connection up. Falls back to the kernel's cached scan results
(`iw dev <if> scan dump`). Interfaces in monitor mode (for example the one
Kismet is using) are skipped and never touched: this module never changes
an interface's mode, channel or power state.
"""

import os
import re

from . import oui
from .util import device, have, run


def wireless_ifaces():
    base = "/sys/class/net"
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return []
    return [n for n in names if os.path.isdir(os.path.join(base, n, "wireless"))
            or os.path.exists(os.path.join(base, n, "phy80211"))]


def iface_type(name):
    rc, out, _ = run(["iw", "dev", name, "info"], timeout=5)
    m = re.search(r"^\s*type\s+(\S+)", out, re.M) if rc == 0 else None
    return m.group(1) if m else ""


def freq_to_channel(mhz):
    try:
        f = int(float(mhz))
    except (TypeError, ValueError):
        return ""
    if f == 2484:
        return "14"
    if 2412 <= f <= 2472:
        return str((f - 2407) // 5)
    if 5000 <= f <= 5900:
        return str((f - 5000) // 5)
    if 5955 <= f <= 7115:
        return str((f - 5950) // 5)
    return ""


def band(mhz):
    try:
        f = int(float(mhz))
    except (TypeError, ValueError):
        return ""
    return "2.4G" if f < 3000 else "5G" if f < 5925 else "6G"


# --------------------------------------------------------------------- nmcli

def split_nmcli(line):
    """Split one `nmcli -t` line on unescaped colons."""
    fields, cur, esc = [], [], False
    for ch in line:
        if esc:
            cur.append(ch)
            esc = False
        elif ch == "\\":
            esc = True
        elif ch == ":":
            fields.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    fields.append("".join(cur))
    return fields


NM_FIELDS = ["BSSID", "SSID", "CHAN", "FREQ", "SIGNAL", "SECURITY", "DEVICE", "IN-USE"]


def parse_nmcli(out):
    aps = []
    for line in out.splitlines():
        if not line.strip():
            continue
        f = split_nmcli(line)
        if len(f) < len(NM_FIELDS):
            continue
        r = dict(zip(NM_FIELDS, f))
        freq = re.sub(r"\D", "", r["FREQ"])
        aps.append({
            "bssid": r["BSSID"].upper(),
            "ssid": r["SSID"],
            "channel": r["CHAN"],
            "freq": freq,
            "signal": (r["SIGNAL"] + "%") if r["SIGNAL"] else "",
            "security": r["SECURITY"] or "Open",
            "iface": r["DEVICE"],
            "connected": r["IN-USE"].strip() == "*",
        })
    return aps


def scan_nmcli(rescan=True):
    rc, _, _ = run(["nmcli", "-t", "-f", "RUNNING", "general"], timeout=5)
    if rc != 0:
        return None
    def listing(mode):
        return run(["nmcli", "-t", "-e", "yes", "-f", ",".join(NM_FIELDS),
                    "device", "wifi", "list", "--rescan", mode], timeout=30)
    rc, out, err = listing("yes" if rescan else "no")
    if rc != 0 and rescan:
        # A fresh scan can be refused (polkit, or NM rate-limits rescans);
        # NetworkManager's own recent results are still worth showing.
        rc, out, err = listing("no")
    if rc != 0:
        return None
    return parse_nmcli(out)


# ------------------------------------------------------------------------ iw

def parse_iw(out, iface=""):
    aps, cur = [], None
    for line in out.splitlines():
        m = re.match(r"^BSS ([0-9a-fA-F:]{17})", line)
        if m:
            cur = {"bssid": m.group(1).upper(), "ssid": "", "channel": "", "freq": "",
                   "signal": "", "security": "Open", "iface": iface,
                   "connected": "associated" in line, "_priv": False,
                   "_rsn": False, "_wpa": False, "_sae": False}
            aps.append(cur)
            continue
        if cur is None:
            continue
        s = line.strip()
        if s.startswith("freq:"):
            cur["freq"] = re.sub(r"[^\d.]", "", s.split(":", 1)[1]).split(".")[0]
        elif s.startswith("signal:"):
            cur["signal"] = s.split(":", 1)[1].strip().replace(" ", "")
        elif s.startswith("SSID:"):
            cur["ssid"] = s.split(":", 1)[1].strip()
        elif s.startswith("DS Parameter set: channel"):
            cur["channel"] = s.rsplit(" ", 1)[-1]
        elif s.startswith("* primary channel:"):
            cur["channel"] = cur["channel"] or s.rsplit(" ", 1)[-1]
        elif s.startswith("capability:") and "Privacy" in s:
            cur["_priv"] = True
        elif s.startswith("RSN:"):
            cur["_rsn"] = True
        elif s.startswith("WPA:"):
            cur["_wpa"] = True
        elif "Authentication suites:" in s and "SAE" in s:
            cur["_sae"] = True
    for ap in aps:
        sec = []
        if ap.pop("_wpa"):
            sec.append("WPA")
        rsn = ap.pop("_rsn")
        sae = ap.pop("_sae")
        if rsn:
            sec.append("WPA3" if sae else "WPA2")
        priv = ap.pop("_priv")
        if not sec and priv:
            sec.append("WEP")
        ap["security"] = " ".join(sec) or "Open"
        if not ap["channel"]:
            ap["channel"] = freq_to_channel(ap["freq"])
    return aps


def scan_iw(iface):
    rc, out, _ = run(["iw", "dev", iface, "scan", "dump"], timeout=15)
    if rc != 0:
        return []
    return parse_iw(out, iface)


# ---------------------------------------------------------------------- scan

def scan(progress=lambda msg: None):
    notes = []
    ifaces = wireless_ifaces()
    if not ifaces:
        return [], ["No Wi-Fi interface found"]
    managed = []
    for name in ifaces:
        t = iface_type(name) if have("iw") else ""
        if t == "monitor":
            notes.append("%s is in monitor mode (Kismet?): left alone" % name)
        else:
            managed.append(name)
    if not managed:
        return [], notes + ["No managed-mode Wi-Fi interface to scan with"]

    aps = None
    if have("nmcli"):
        progress("Wi-Fi: scanning (NetworkManager)")
        aps = scan_nmcli()
        if aps is not None:
            aps = [a for a in aps if not a["iface"] or a["iface"] in managed]
            notes.append("via nmcli on " + ", ".join(managed))
    if aps is None and have("iw"):
        progress("Wi-Fi: reading cached scan (iw)")
        aps = []
        for name in managed:
            aps.extend(scan_iw(name))
        notes.append("via iw scan dump (cached results; NetworkManager not running)")
    if aps is None:
        return [], notes + ["Neither nmcli nor iw is installed"]

    seen, devices = set(), []
    for a in aps:
        if a["bssid"] in seen:
            continue
        seen.add(a["bssid"])
        d = device("wifi", mac=a["bssid"], name=a["ssid"] or "(hidden)",
                   channel=a["channel"], band=band(a["freq"]), freq=a["freq"],
                   signal=a["signal"], security=a["security"], iface=a["iface"],
                   connected=a["connected"])
        d["vendor"] = oui.lookup(d["mac"])
        d["random_mac"] = oui.is_random(d["mac"])
        devices.append(d)
    devices.sort(key=lambda d: _sig(d["extra"]["signal"]), reverse=True)
    return devices, notes


def _sig(s):
    m = re.search(r"-?\d+(\.\d+)?", s or "")
    if not m:
        return -999
    v = float(m.group(0))
    return v if "%" in s else (v + 100) * 2  # rough dBm -> percent-ish for sorting
