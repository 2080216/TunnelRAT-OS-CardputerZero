"""Export scan results as HTML, CSV, JSON and plain text."""

import csv
import html
import json
import os
import socket
import time

REPORT_DIR = os.environ.get("GHOSTSCAN_REPORTS", os.path.expanduser("~/ghostscan/reports"))

SECTIONS = [("lan", "LAN devices"), ("wifi", "Wi-Fi networks"), ("bt", "Bluetooth devices")]

# Columns per section: (header, getter)
def _x(key):
    return lambda d: d["extra"].get(key, "")


def _via(d):
    i, l = d["extra"].get("iface", ""), d["extra"].get("link", "")
    return "%s (%s)" % (i, l) if i and l else i


def _yn(key):
    return lambda d: "yes" if d["extra"].get(key) else ""


COLUMNS = {
    "lan": [("IP", lambda d: d["ip"]), ("Name", lambda d: d["name"]),
            ("MAC", lambda d: d["mac"]), ("Manufacturer", lambda d: d["vendor"]),
            ("Role", _x("role")), ("Via", lambda d: _via(d))],
    "wifi": [("SSID", lambda d: d["name"]), ("BSSID", lambda d: d["mac"]),
             ("Manufacturer", lambda d: d["vendor"]), ("Ch", _x("channel")),
             ("Band", _x("band")), ("Signal", _x("signal")),
             ("Security", _x("security")), ("Connected", _yn("connected"))],
    "bt": [("Name", lambda d: d["name"]), ("MAC", lambda d: d["mac"]),
           ("Manufacturer", lambda d: d["vendor"]), ("Type", _x("type")),
           ("RSSI", _x("rssi")), ("Addr", _x("addr_type")),
           ("Paired", _yn("paired")), ("Services", _x("services"))],
}

CSV_FIELDS = ["source", "name", "ip", "mac", "vendor", "random_mac", "seen",
              "role", "iface", "link", "channel", "band", "signal", "security", "connected",
              "rssi", "type", "addr_type", "paired", "company_id", "services"]


def flat(d):
    row = {k: d.get(k, "") for k in ("source", "name", "ip", "mac", "vendor", "random_mac", "seen")}
    for k in CSV_FIELDS:
        if k not in row:
            row[k] = d["extra"].get(k, "")
    return row


def export(results, formats=("html", "csv", "json", "txt"), outdir=None):
    """results = {"lan": {"devices": [...], "notes": [...], "time": ...}, ...}

    Returns the list of files written.
    """
    outdir = outdir or REPORT_DIR
    os.makedirs(outdir, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    base = os.path.join(outdir, "ghostscan-%s" % stamp)
    meta = {"host": socket.gethostname(), "generated": time.strftime("%Y-%m-%d %H:%M:%S %Z")}
    written = []
    if "json" in formats:
        p = base + ".json"
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"meta": meta, "results": results}, f, indent=2)
        written.append(p)
    if "csv" in formats:
        p = base + ".csv"
        with open(p, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=CSV_FIELDS)
            w.writeheader()
            for key, _ in SECTIONS:
                for d in results.get(key, {}).get("devices", []):
                    w.writerow(flat(d))
        written.append(p)
    if "txt" in formats:
        p = base + ".txt"
        with open(p, "w", encoding="utf-8") as f:
            f.write(to_text(results, meta))
        written.append(p)
    if "html" in formats:
        p = base + ".html"
        with open(p, "w", encoding="utf-8") as f:
            f.write(to_html(results, meta))
        written.append(p)
    return written


def to_text(results, meta):
    lines = ["GhostScan report  %s  (%s)" % (meta["generated"], meta["host"]), ""]
    for key, title in SECTIONS:
        r = results.get(key)
        if not r:
            continue
        devs = r.get("devices", [])
        lines.append("== %s (%d) ==" % (title, len(devs)))
        for n in r.get("notes", []):
            lines.append("  note: " + n)
        cols = COLUMNS[key]
        rows = [[str(g(d)) for _, g in cols] for d in devs]
        widths = [min(30, max([len(h)] + [len(r_[i]) for r_ in rows])) for i, (h, _) in enumerate(cols)]
        lines.append("  " + "  ".join(h.ljust(widths[i]) for i, (h, _) in enumerate(cols)))
        for r_ in rows:
            lines.append("  " + "  ".join(c[:30].ljust(widths[i]) for i, c in enumerate(r_)))
        lines.append("")
    return "\n".join(lines) + "\n"


CSS = """
body{font-family:system-ui,-apple-system,Segoe UI,sans-serif;margin:24px;background:#0d1117;color:#e6edf3}
h1{font-size:22px;margin:0 0 4px} .meta{color:#8b949e;margin-bottom:20px}
.cards{display:flex;gap:12px;margin-bottom:24px;flex-wrap:wrap}
.card{background:#161b22;border:1px solid #30363d;border-radius:8px;padding:12px 18px;min-width:120px}
.card b{display:block;font-size:26px} .card span{color:#8b949e;font-size:13px}
h2{font-size:17px;margin:28px 0 8px;border-bottom:1px solid #30363d;padding-bottom:6px}
table{border-collapse:collapse;width:100%;font-size:13px}
th,td{text-align:left;padding:6px 8px;border-bottom:1px solid #21262d;vertical-align:top}
th{color:#8b949e;font-weight:600;position:sticky;top:0;background:#0d1117}
tr:hover td{background:#161b22} td.mono{font-family:ui-monospace,Menlo,Consolas,monospace}
.note{color:#d29922;font-size:13px;margin:4px 0} .rand{color:#8b949e;font-style:italic}
input{background:#161b22;border:1px solid #30363d;color:#e6edf3;border-radius:6px;padding:6px 10px;width:260px}
@media print{body{background:#fff;color:#000}th{background:#fff}.card{border-color:#ccc}}
"""

JS = """
document.getElementById('q').addEventListener('input',function(){
 var q=this.value.toLowerCase();
 document.querySelectorAll('tbody tr').forEach(function(tr){
  tr.style.display=tr.textContent.toLowerCase().indexOf(q)>=0?'':'none';});});
"""


def to_html(results, meta):
    e = html.escape
    out = ["<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>",
           "<meta name='viewport' content='width=device-width,initial-scale=1'>",
           "<title>GhostScan report %s</title><style>%s</style></head><body>" % (e(meta["generated"]), CSS),
           "<h1>GhostScan network report</h1>",
           "<div class='meta'>%s &middot; scanned from %s</div>" % (e(meta["generated"]), e(meta["host"])),
           "<div class='cards'>"]
    for key, title in SECTIONS:
        if key in results:
            out.append("<div class='card'><b>%d</b><span>%s</span></div>"
                       % (len(results[key].get("devices", [])), e(title)))
    out.append("</div><input id='q' placeholder='Filter (name, MAC, vendor, IP)...'>")
    mono = {"IP", "MAC", "BSSID", "Ch", "RSSI", "Signal"}
    for key, title in SECTIONS:
        r = results.get(key)
        if not r:
            continue
        devs = r.get("devices", [])
        out.append("<h2>%s (%d)</h2>" % (e(title), len(devs)))
        for n in r.get("notes", []):
            out.append("<div class='note'>%s</div>" % e(n))
        if not devs:
            continue
        cols = COLUMNS[key]
        out.append("<table><thead><tr>%s</tr></thead><tbody>"
                   % "".join("<th>%s</th>" % e(h) for h, _ in cols))
        for d in devs:
            cells = []
            for h, g in cols:
                v = str(g(d))
                cls = " class='mono'" if h in mono else ""
                if h == "Manufacturer" and v == "(random MAC)":
                    cells.append("<td class='rand'>random / private MAC</td>")
                elif h in ("MAC", "BSSID") and d.get("random_mac"):
                    cells.append("<td class='mono'>%s <span class='rand'>random</span></td>" % e(v))
                else:
                    cells.append("<td%s>%s</td>" % (cls, e(v)))
            out.append("<tr>%s</tr>" % "".join(cells))
        out.append("</tbody></table>")
    out.append("<script>%s</script></body></html>" % JS)
    return "\n".join(out)
