"""Curses UI sized for the Cardputer Zero's terminal (about 40x10, mono).

Keys
  arrows / ; . , /   move (Cardputer fn-free arrows: ; up . down , left / right)
  Tab, left/right    switch tab: ALL LAN WIFI BT
  Enter              details for the selected device
  s                  scan everything     r  rescan this tab only
  e                  export report (HTML, CSV, JSON, TXT)
  Esc / Backspace    back                q  quit
"""

import curses
import os
import threading
import time

from . import bt, lan, oui, report, wifi

TABS = ["ALL", "LAN", "WIFI", "BT"]
TAB_SRC = {"LAN": "lan", "WIFI": "wifi", "BT": "bt"}
MARK = {"lan": "L", "wifi": "W", "bt": "B"}
SCANNERS = {"lan": lan.scan, "wifi": wifi.scan, "bt": bt.scan}


class State:
    def __init__(self):
        self.lock = threading.Lock()
        self.results = {}  # src -> {"devices", "notes", "time"}
        self.busy = set()
        self.status = "s=scan  e=export  q=quit"
        self.tab = 0
        self.sel = 0
        self.top = 0
        self.detail = None  # device dict when the detail page is open
        self.dscroll = 0

    def rows(self):
        tab = TABS[self.tab]
        with self.lock:
            if tab == "ALL":
                out = []
                for src in ("lan", "wifi", "bt"):
                    out += self.results.get(src, {}).get("devices", [])
                return out
            return list(self.results.get(TAB_SRC[tab], {}).get("devices", []))

    def count(self, tab):
        with self.lock:
            if tab == "ALL":
                return sum(len(r.get("devices", [])) for r in self.results.values())
            return len(self.results.get(TAB_SRC[tab], {}).get("devices", []))


def start_scan(st, sources):
    for src in sources:
        with st.lock:
            if src in st.busy:
                continue
            st.busy.add(src)
        threading.Thread(target=_scan_worker, args=(st, src), daemon=True).start()


def _scan_worker(st, src):
    def progress(msg):
        st.status = msg
    try:
        devices, notes = SCANNERS[src](progress=progress)
    except Exception as e:  # keep the UI alive whatever a scanner does
        devices, notes = [], ["%s scan failed: %s" % (src, e)]
    with st.lock:
        st.results[src] = {"devices": devices, "notes": notes,
                           "time": time.strftime("%H:%M:%S")}
        st.busy.discard(src)
        left = len(st.busy)
    st.status = ("%s: %d found" % (src.upper(), len(devices))) + ("" if not left else "  ...")
    if not left:
        st.status = "Scan done. e=export  Enter=info"


def summary(d):
    """(left, right) text for one list row."""
    x = d["extra"]
    if d["source"] == "lan":
        label = d["name"] or (d["vendor"] if d["vendor"] and not d["random_mac"] else d["mac"])
        if x.get("role") == "this device":
            label = "(me) " + label
        elif x.get("role") == "gateway":
            label = "(gw) " + label
        return label, "." + d["ip"].rsplit(".", 1)[-1]
    if d["source"] == "wifi":
        return d["name"], str(x.get("signal", ""))
    rssi = x.get("rssi", "")
    return d["name"] if d["name"] != "(no name)" else (d["vendor"] or d["mac"]), str(rssi)


def detail_lines(d):
    x = d["extra"]
    lines = [d["name"] or "(no name)"]
    lines.append("Type: " + {"lan": "LAN host", "wifi": "Wi-Fi AP", "bt": "Bluetooth"}[d["source"]])
    if d["ip"]:
        lines.append("IP: " + d["ip"])
    lines.append(("BSSID: " if d["source"] == "wifi" else "MAC: ") + d["mac"])
    lines.append("Maker: " + (d["vendor"] or "unknown"))
    if d["random_mac"]:
        lines.append("Random/private MAC: yes")
    order = ["role", "iface", "link", "name_mdns", "name_netbios", "name_dns",
             "channel", "band", "signal", "security", "connected",
             "rssi", "type", "addr_type", "paired", "company_id", "txpower",
             "bt_class", "services", "state"]
    labels = {"name_mdns": "mDNS", "name_netbios": "NetBIOS", "name_dns": "DNS",
              "addr_type": "Addr", "company_id": "Company", "bt_class": "Class",
              "iface": "Iface", "link": "Link"}
    for k in order:
        v = x.get(k)
        if v in ("", None, False):
            continue
        if v is True:
            v = "yes"
        lines.append("%s: %s" % (labels.get(k, k.capitalize()), v))
    lines.append("Seen: " + d["seen"])
    return lines


def wrap(lines, w):
    out = []
    for ln in lines:
        while len(ln) > w:
            out.append(ln[:w])
            ln = "  " + ln[w:]
        out.append(ln)
    return out


def put(win, y, x, text, attr=0):
    h, w = win.getmaxyx()
    if y < 0 or y >= h or x >= w:
        return
    text = text[: max(0, w - x - (1 if y == h - 1 else 0))]
    try:
        win.addstr(y, x, text, attr)
    except curses.error:
        pass


def draw(scr, st):
    scr.erase()
    h, w = scr.getmaxyx()
    # tab bar
    x = 0
    for i, t in enumerate(TABS):
        busy = (t == "ALL" and st.busy) or (TAB_SRC.get(t) in st.busy)
        label = "%s%s%d" % (t, "*" if busy else ":", st.count(t))
        put(scr, 0, x, label, curses.A_REVERSE if i == st.tab else curses.A_BOLD)
        x += len(label) + 1
    body = h - 2

    if st.detail is not None:
        lines = wrap(detail_lines(st.detail), w)
        st.dscroll = max(0, min(st.dscroll, max(0, len(lines) - body)))
        for i, ln in enumerate(lines[st.dscroll: st.dscroll + body]):
            put(scr, 1 + i, 0, ln, curses.A_BOLD if i + st.dscroll == 0 else 0)
        put(scr, h - 1, 0, "Esc=back  up/down=scroll", curses.A_REVERSE)
        scr.refresh()
        return

    rows = st.rows()
    if not rows:
        tab = TABS[st.tab]
        msgs = []
        srcs = ["lan", "wifi", "bt"] if tab == "ALL" else [TAB_SRC[tab]]
        with st.lock:
            for s in srcs:
                msgs += st.results.get(s, {}).get("notes", [])
        if not msgs:
            msgs = ["Scanning..." if st.busy else "Press s to scan"]
        for i, ln in enumerate(wrap(msgs, w)[:body]):
            put(scr, 1 + i, 0, ln)
    else:
        st.sel = max(0, min(st.sel, len(rows) - 1))
        if st.sel < st.top:
            st.top = st.sel
        if st.sel >= st.top + body:
            st.top = st.sel - body + 1
        for i, d in enumerate(rows[st.top: st.top + body]):
            left, right = summary(d)
            right = str(right)[:8]
            avail = w - 2 - len(right) - 1
            line = "%s %s" % (MARK[d["source"]], (left or "?")[:avail].ljust(avail))
            line += " " + right
            attr = curses.A_REVERSE if st.top + i == st.sel else 0
            put(scr, 1 + i, 0, line.ljust(w), attr)
    put(scr, h - 1, 0, st.status.ljust(w), curses.A_REVERSE)
    scr.refresh()


UP = {curses.KEY_UP, ord(";"), ord("k")}
DOWN = {curses.KEY_DOWN, ord("."), ord("j")}
LEFT = {curses.KEY_LEFT, ord(","), curses.KEY_BTAB}
RIGHT = {curses.KEY_RIGHT, ord("/"), ord("\t")}
BACK = {27, curses.KEY_BACKSPACE, 127, 8}
ENTER = {10, 13, curses.KEY_ENTER}


def handle(st, ch):
    """Returns False to quit."""
    if ch in (ord("q"), ord("Q")):
        return False
    if st.detail is not None:
        if ch in BACK or ch in ENTER or ch in LEFT:
            st.detail = None
        elif ch in UP:
            st.dscroll = max(0, st.dscroll - 1)
        elif ch in DOWN:
            st.dscroll += 1
        return True
    if ch in UP:
        st.sel = max(0, st.sel - 1)
    elif ch in DOWN:
        st.sel += 1
    elif ch in (curses.KEY_PPAGE,):
        st.sel = max(0, st.sel - 6)
    elif ch in (curses.KEY_NPAGE,):
        st.sel += 6
    elif ch in LEFT:
        st.tab = (st.tab - 1) % len(TABS)
        st.sel = st.top = 0
    elif ch in RIGHT:
        st.tab = (st.tab + 1) % len(TABS)
        st.sel = st.top = 0
    elif ch in (ord("1"), ord("2"), ord("3"), ord("4")):
        st.tab = ch - ord("1")
        st.sel = st.top = 0
    elif ch in ENTER:
        rows = st.rows()
        if rows:
            st.detail = rows[min(st.sel, len(rows) - 1)]
            st.dscroll = 0
    elif ch == ord("s"):
        start_scan(st, ["lan", "wifi", "bt"])
        st.status = "Scanning LAN, Wi-Fi, BT..."
    elif ch == ord("r"):
        tab = TABS[st.tab]
        start_scan(st, ["lan", "wifi", "bt"] if tab == "ALL" else [TAB_SRC[tab]])
        st.status = "Rescanning %s..." % tab
    elif ch == ord("e"):
        with st.lock:
            res = dict(st.results)
        if not res:
            st.status = "Nothing to export yet"
        else:
            try:
                files = report.export(res)
                st.status = "Saved " + os.path.basename(files[-1])[:-5] + ".*"
            except OSError as e:
                st.status = "Export failed: %s" % e
    return True


def main(scr, autoscan=True):
    try:
        curses.curs_set(0)
    except curses.error:
        pass
    scr.keypad(True)
    scr.timeout(250)
    st = State()
    if oui.size() == 0:
        st.status = "No OUI db: run ghostscan --update-oui"
    if autoscan:
        start_scan(st, ["lan", "wifi", "bt"])
    while True:
        draw(scr, st)
        ch = scr.getch()
        if ch == -1 or ch == curses.KEY_RESIZE:
            continue
        if not handle(st, ch):
            break


def run(autoscan=True):
    os.environ.setdefault("ESCDELAY", "25")
    curses.wrapper(main, autoscan)
