"""Bluetooth discovery (classic + BLE) through BlueZ's bluetoothctl.

Runs as a normal user. It does not power the adapter on or change any
setting: if Bluetooth is off, the scan says so and stops.
"""

import re
import subprocess
import time

from . import oui
from .util import device, have, run

MAC_RE = r"([0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5})"


def controller_state():
    rc, out, _ = run(["bluetoothctl", "show"], timeout=8)
    if rc != 0 or "Controller" not in out:
        return None
    m = re.search(r"Powered:\s*(yes|no)", out)
    return {"powered": bool(m and m.group(1) == "yes")}


def parse_scan_output(out):
    """MACs (and last RSSI) seen during `scan on`."""
    seen = {}
    for line in out.splitlines():
        line = re.sub(r"\x1b\[[0-9;]*m", "", line)  # strip colour codes
        m = re.search(r"\[(NEW|CHG)\]\s+Device\s+" + MAC_RE + r"\s*(.*)$", line)
        if not m:
            continue
        mac, rest = m.group(2).upper(), m.group(3)
        rec = seen.setdefault(mac, {})
        r = re.search(r"RSSI:\s*(?:0x[0-9a-fA-F]+\s*\()?(-?\d+)\)?", rest)
        if r:
            rec["rssi"] = int(r.group(1))
        elif m.group(1) == "NEW" and rest and not rest.startswith(mac.replace(":", "-")):
            rec.setdefault("name", rest.strip())
    return seen


def parse_info(out):
    info = {"uuids": []}
    first = out.splitlines()[0] if out.strip() else ""
    m = re.match(r"Device\s+" + MAC_RE + r"\s*\((\w+)\)", first)
    if m:
        info["addr_type"] = m.group(2)
    for line in out.splitlines()[1:]:
        s = line.strip()
        if ":" not in s:
            continue
        k, v = s.split(":", 1)
        v = v.strip()
        if k in ("Name", "Alias", "Icon", "Class", "Paired", "Connected", "Trusted"):
            info[k.lower()] = v
        elif k == "RSSI":
            r = re.search(r"(-?\d+)\)?$", v)
            if r:
                info["rssi"] = int(r.group(1))
        elif k == "TxPower":
            r = re.search(r"(-?\d+)\)?$", v)
            if r:
                info["txpower"] = int(r.group(1))
        elif k.startswith("ManufacturerData") and "Key" in k:
            r = re.search(r"0x([0-9a-fA-F]{4})", v)
            if r:
                info["company_id"] = "0x" + r.group(1).upper()
        elif k == "UUID":
            info["uuids"].append(v.split("(")[0].strip())
    return info


def _scan_on(seconds):
    """Run discovery for `seconds`; returns bluetoothctl's output text."""
    rc, out, err = run(["bluetoothctl", "--timeout", str(seconds), "scan", "on"],
                       timeout=seconds + 10)
    if rc in (0, 124) and ("Discovery started" in out or "Device" in out
                           or "InProgress" in out + err):
        return out + "\n" + err
    # Older BlueZ without --timeout: drive it interactively.
    try:
        p = subprocess.Popen(["bluetoothctl"], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, errors="replace")
        p.stdin.write("scan on\n")
        p.stdin.flush()
        time.sleep(seconds)
        out2, _ = p.communicate("scan off\nquit\n", timeout=10)
        return out + out2
    except (OSError, subprocess.SubprocessError):
        return out


def kind(info):
    icon = info.get("icon", "")
    if icon:
        return icon
    return "BLE" if info.get("addr_type") == "random" else ""


def scan(seconds=12, progress=lambda msg: None):
    if not have("bluetoothctl"):
        return [], ["bluetoothctl not installed (package: bluez)"]
    st = controller_state()
    if st is None:
        return [], ["No Bluetooth controller found"]
    if not st["powered"]:
        return [], ["Bluetooth is powered off. Turn it on (bluetoothctl power on) and rescan"]

    progress("BT: discovering for %ds" % seconds)
    out = _scan_on(seconds)
    seen = parse_scan_output(out)
    notes = []
    if "InProgress" in out:  # Kismet or another tool owns discovery
        notes.append("another app is already scanning; using its results")

    # Include devices BlueZ saw recently (they carry an RSSI), even if the
    # discovery events scrolled past before we attached.
    rc, listing, _ = run(["bluetoothctl", "devices"], timeout=8)
    known = re.findall(r"Device\s+" + MAC_RE, listing) if rc == 0 else []

    progress("BT: reading details for %d devices" % len(set(known) | set(seen)))
    devices = []
    for mac in sorted(set(m.upper() for m in known) | set(seen)):
        rc, iout, _ = run(["bluetoothctl", "info", mac], timeout=6)
        info = parse_info(iout) if rc == 0 else {"uuids": []}
        rssi = info.get("rssi", seen.get(mac, {}).get("rssi"))
        paired = info.get("paired") == "yes"
        if mac not in seen and rssi is None and not paired:
            continue  # stale cache entry, not around now
        name = info.get("name") or seen.get(mac, {}).get("name") or ""
        vendor = ""
        if info.get("addr_type") != "random":
            vendor = oui.lookup(mac)
        if not vendor and info.get("company_id"):
            vendor = oui.bt_company(info["company_id"])
        d = device("bt", mac=mac, name=name or "(no name)", vendor=vendor,
                   rssi=rssi if rssi is not None else "", type=kind(info),
                   addr_type=info.get("addr_type", ""), bt_class=info.get("class", ""),
                   paired=paired, connected=info.get("connected") == "yes",
                   company_id=info.get("company_id", ""), txpower=info.get("txpower", ""),
                   services=", ".join(info.get("uuids", [])[:6]),
                   present=mac in seen or rssi is not None)
        d["random_mac"] = info.get("addr_type") == "random" or oui.is_random(mac)
        devices.append(d)
    devices.sort(key=lambda d: d["extra"]["rssi"] if d["extra"]["rssi"] != "" else -999,
                 reverse=True)
    return devices, notes
