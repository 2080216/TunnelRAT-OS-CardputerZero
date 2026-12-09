"""GhostScan: LAN, Wi-Fi and Bluetooth discovery in one app.

  ghostscan                      open the on-screen app (scans on start)
  ghostscan --scan               headless scan of everything, print a table
  ghostscan --scan lan,bt -e html,csv   scan some sources and save a report
  ghostscan --update-oui         download the IEEE manufacturer list
"""

import argparse
import socket
import sys
import time

from . import __version__, bt, lan, oui, report, wifi

SCANNERS = {"lan": lan.scan, "wifi": wifi.scan, "bt": bt.scan}


def headless(sources, formats, outdir, quiet):
    results = {}
    for src in sources:
        def progress(msg):
            if not quiet:
                print("..", msg, file=sys.stderr)
        try:
            devices, notes = SCANNERS[src](progress=progress)
        except Exception as e:
            devices, notes = [], ["%s scan failed: %s" % (src, e)]
        results[src] = {"devices": devices, "notes": notes}
    meta = {"host": socket.gethostname(), "generated": time.strftime("%Y-%m-%d %H:%M:%S %Z")}
    if not quiet:
        print(report.to_text(results, meta))
    if formats:
        for p in report.export(results, formats, outdir):
            print("saved", p)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="ghostscan", description="LAN + Wi-Fi + Bluetooth discovery")
    ap.add_argument("--scan", nargs="?", const="lan,wifi,bt", metavar="SOURCES",
                    help="headless scan: comma list of lan,wifi,bt (default all)")
    ap.add_argument("-e", "--export", default="", metavar="FORMATS",
                    help="with --scan: save report as html,csv,json,txt (or 'all')")
    ap.add_argument("-o", "--outdir", default=None, help="report folder (default ~/ghostscan/reports)")
    ap.add_argument("-q", "--quiet", action="store_true")
    ap.add_argument("--no-autoscan", action="store_true", help="app: wait for 's' before scanning")
    ap.add_argument("--update-oui", action="store_true", help="download the IEEE OUI list")
    ap.add_argument("--version", action="version", version="ghostscan " + __version__)
    a = ap.parse_args(argv)

    if a.update_oui:
        try:
            n = oui.update()
            print("saved %d manufacturer prefixes to %s" % (n, oui.LOCAL_CSV))
            return 0
        except Exception as e:
            print("OUI update failed: %s" % e, file=sys.stderr)
            return 1
    if a.scan:
        srcs = [s.strip() for s in a.scan.split(",") if s.strip()]
        bad = [s for s in srcs if s not in SCANNERS]
        if bad:
            ap.error("unknown source(s): %s" % ", ".join(bad))
        fmts = ["html", "csv", "json", "txt"] if a.export == "all" else \
            [f.strip() for f in a.export.split(",") if f.strip()]
        return headless(srcs, fmts, a.outdir, a.quiet)

    from . import tui
    tui.run(autoscan=not a.no_autoscan)
    return 0


if __name__ == "__main__":
    sys.exit(main())
