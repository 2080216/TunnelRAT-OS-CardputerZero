"""MAC address -> manufacturer lookup.

Uses whatever OUI database is already on the system (ieee-data, nmap,
arp-scan, wireshark), or a copy fetched with `ghostscan --update-oui`.
Nothing is bundled, so the app stays small.
"""

import csv
import io
import os
import re
import urllib.request

DATA_DIR = os.path.join(
    os.environ.get("XDG_DATA_HOME", os.path.expanduser("~/.local/share")), "ghostscan"
)
LOCAL_CSV = os.path.join(DATA_DIR, "oui.csv")
LOCAL_MANUF = os.path.join(DATA_DIR, "manuf")
IEEE_URL = "https://standards-oui.ieee.org/oui/oui.csv"
WIRESHARK_URL = "https://www.wireshark.org/download/automated/data/manuf"

SYSTEM_DBS = [
    "/usr/share/ieee-data/oui.txt",
    "/var/lib/ieee-data/oui.txt",
    "/usr/share/nmap/nmap-mac-prefixes",
    "/usr/share/arp-scan/ieee-oui.txt",
    "/usr/share/wireshark/manuf",
    "/usr/share/misc/oui.txt",
]

_HEX = re.compile(r"[^0-9A-Fa-f]")
_db = None  # {prefix_len_bits: {hexprefix: vendor}}


def norm(mac):
    h = _HEX.sub("", mac or "").upper()
    return h if len(h) == 12 else ""


def is_random(mac):
    """True for locally administered (randomized / private) addresses."""
    h = norm(mac)
    return bool(h) and (int(h[1], 16) & 0x2) != 0


def _add(db, bits, prefix, vendor):
    vendor = vendor.strip()
    if prefix and vendor:
        db.setdefault(bits, {})[prefix.upper()] = vendor


def _parse_ieee_csv(text, db):
    # Registry,Assignment,Organization Name,Organization Address
    for row in csv.reader(io.StringIO(text)):
        if len(row) >= 3 and re.fullmatch(r"[0-9A-Fa-f]{6,9}", row[1] or ""):
            _add(db, len(row[1]) * 4, row[1], row[2])


def _parse_text(path, text, db):
    if path.endswith("manuf"):  # wireshark: 00:00:0C  Cisco  Cisco Systems, Inc
        for line in text.splitlines():
            if not line or line[0] == "#":
                continue
            parts = line.split("\t")
            if len(parts) < 2:
                continue
            pfx, bits = parts[0], 24
            if "/" in pfx:
                pfx, b = pfx.split("/", 1)
                bits = int(b) if b.isdigit() else 24
            h = _HEX.sub("", pfx)[: bits // 4]
            name = parts[2] if len(parts) > 2 and parts[2].strip() else parts[1]
            _add(db, bits, h, name)
        return
    for line in text.splitlines():
        # ieee oui.txt: "00-00-0C   (hex)\t\tCisco Systems, Inc"
        m = re.match(r"^\s*([0-9A-Fa-f]{2}-[0-9A-Fa-f]{2}-[0-9A-Fa-f]{2})\s+\(hex\)\s+(.+)$", line)
        if m:
            _add(db, 24, m.group(1).replace("-", ""), m.group(2))
            continue
        # nmap / arp-scan: "00000C Cisco Systems" or "00000C\tCisco Systems"
        m = re.match(r"^([0-9A-Fa-f]{6})\s+(.+)$", line)
        if m:
            _add(db, 24, m.group(1), m.group(2))


def load(force=False):
    global _db
    if _db is not None and not force:
        return _db
    db = {}
    if os.path.exists(LOCAL_CSV):
        try:
            with open(LOCAL_CSV, encoding="utf-8", errors="replace") as f:
                _parse_ieee_csv(f.read(), db)
        except OSError:
            pass
    for path in [LOCAL_MANUF] + SYSTEM_DBS:
        if os.path.exists(path):
            try:
                with open(path, encoding="utf-8", errors="replace") as f:
                    text = f.read()
            except OSError:
                continue
            tmp = {}
            _parse_text(path, text, tmp)
            for bits, entries in tmp.items():  # earlier sources win
                tgt = db.setdefault(bits, {})
                for k, v in entries.items():
                    tgt.setdefault(k, v)
    _db = db
    return db


def size():
    return sum(len(v) for v in load().values())


def lookup(mac):
    h = norm(mac)
    if not h:
        return ""
    if is_random(h):
        return "(random MAC)"
    db = load()
    for bits in sorted(db.keys(), reverse=True):  # longest prefix first
        v = db[bits].get(h[: bits // 4])
        if v:
            return v
    return ""


def _fetch(url, timeout):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (ghostscan)"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def _save(path, text):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def update(timeout=60):
    """Download a manufacturer list (IEEE, else Wireshark's). Returns entry count."""
    os.makedirs(DATA_DIR, exist_ok=True)
    errors = []
    for url, path, parse in ((IEEE_URL, LOCAL_CSV, lambda t, db: _parse_ieee_csv(t, db)),
                             (WIRESHARK_URL, LOCAL_MANUF, lambda t, db: _parse_text("manuf", t, db))):
        try:
            text = _fetch(url, timeout)
        except Exception as e:  # network errors, HTTP errors
            errors.append("%s: %s" % (url.split("/")[2], e))
            continue
        db = {}
        parse(text, db)
        n = sum(len(v) for v in db.values())
        if n < 1000:
            errors.append("%s: download looked wrong (%d entries)" % (url.split("/")[2], n))
            continue
        _save(path, text)
        load(force=True)
        return n
    raise RuntimeError("; ".join(errors))


# Bluetooth SIG company identifiers seen in BLE manufacturer data. A short
# list of the ones you meet most often; unknown ids are shown as hex.
BT_COMPANIES = {
    0x0002: "Intel", 0x0006: "Microsoft", 0x000A: "Qualcomm (CSR)", 0x000F: "Broadcom",
    0x001D: "Qualcomm", 0x0030: "STMicroelectronics", 0x0046: "MediaTek", 0x004C: "Apple",
    0x0059: "Nordic Semiconductor", 0x0075: "Samsung", 0x0087: "Garmin", 0x009E: "Bose",
    0x00C4: "LG Electronics", 0x00E0: "Google", 0x012D: "Sony", 0x0131: "Cypress",
    0x0157: "Huami", 0x0171: "Amazon", 0x01DA: "Logitech", 0x027D: "Huawei",
    0x02E5: "Espressif", 0x038F: "Xiaomi", 0x0499: "Ruuvi", 0x05A7: "Sonos",
}


def bt_company(cid):
    try:
        cid = int(cid, 16) if isinstance(cid, str) else int(cid)
    except (TypeError, ValueError):
        return ""
    return BT_COMPANIES.get(cid, "BT company 0x%04X" % cid)
