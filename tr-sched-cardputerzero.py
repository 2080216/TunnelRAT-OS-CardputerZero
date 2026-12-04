#!/usr/bin/env python3
"""
Tunnel R.A.T. - scheduler (CardputerZero). Unattended timed scans, RTC-backed.

A systemd timer fires `run` every 5 min; the dispatcher runs any job whose
interval has elapsed and appends timestamped output to captures/sched/<name>.log.
Your RX8130CE RTC keeps the clock accurate with no network, so schedules hold
on a shelf, in a drawer, wherever you stash it.

  tr-sched-cardputerzero.py add <name> <minutes> <type>   # schedule a scan
  tr-sched-cardputerzero.py list                          # show jobs + last run
  tr-sched-cardputerzero.py remove <name>
  tr-sched-cardputerzero.py log <name>                    # tail that job's log
  tr-sched-cardputerzero.py types                         # list scan types
  tr-sched-cardputerzero.py run                           # dispatcher (timer calls this)
"""
import os, sys, json, time, subprocess, datetime

SCHED_DIR = "/opt/tunnel-rat/sched"
JOBS = SCHED_DIR + "/jobs.json"
LOG_DIR = "/opt/tunnel-rat/captures/sched"

JOB_TYPES = {
    "wifi":   ["nmcli", "-t", "-f", "SSID,BSSID,CHAN,SIGNAL,SECURITY", "dev", "wifi", "list", "--rescan", "yes"],
    "net":    ["ip", "-br", "addr"],
    "arp":    ["ip", "neigh"],
    "ports":  ["bash", "-lc", "ss -tulnp 2>/dev/null"],
    "temp":   ["bash", "-lc", "awk '{printf \"%.1fC\\n\",$1/1000}' /sys/class/thermal/thermal_zone0/temp"],
    "uptime": ["uptime"],
}


def _load():
    try:
        return json.load(open(JOBS))
    except Exception:
        return []


def _save(jobs):
    os.makedirs(SCHED_DIR, exist_ok=True)
    json.dump(jobs, open(JOBS, "w"), indent=2)


def cmd_add(name, every, jtype):
    if jtype not in JOB_TYPES:
        print("unknown type %r - choose from: %s" % (jtype, ", ".join(JOB_TYPES))); return 1
    try:
        every = max(1, int(every))
    except ValueError:
        print("minutes must be a number"); return 1
    jobs = [j for j in _load() if j["name"] != name]
    jobs.append({"name": name, "every_min": every, "type": jtype, "last": 0})
    _save(jobs)
    print("scheduled '%s': every %d min -> %s  (logs: %s/%s.log)" % (name, every, jtype, LOG_DIR, name))
    return 0


def cmd_list():
    jobs = _load()
    if not jobs:
        print("no scheduled jobs.  add one:  tr-sched add <name> <minutes> <type>")
        print("types:", ", ".join(JOB_TYPES)); return 0
    print("%-14s %-9s %-8s %s" % ("NAME", "EVERY", "TYPE", "LAST RUN"))
    for j in jobs:
        last = datetime.datetime.fromtimestamp(j["last"]).strftime("%m-%d %H:%M") if j.get("last") else "never"
        print("%-14s %5d min %-8s %s" % (j["name"], j["every_min"], j["type"], last))
    return 0


def cmd_remove(name):
    jobs = _load(); n = len(jobs)
    _save([j for j in jobs if j["name"] != name])
    print("removed '%s'" % name if len(_load()) < n else "no job named '%s'" % name)
    return 0


def cmd_run():
    """Dispatcher: run any due job, append its output. Called by the systemd timer."""
    os.makedirs(LOG_DIR, exist_ok=True)
    jobs = _load(); now = time.time(); changed = False
    for j in jobs:
        if now - j.get("last", 0) >= j["every_min"] * 60:
            try:
                out = subprocess.run(JOB_TYPES[j["type"]], capture_output=True, text=True, timeout=90).stdout
            except Exception as e:
                out = "ERROR %r" % e
            stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            try:
                with open(os.path.join(LOG_DIR, j["name"] + ".log"), "a") as fh:
                    fh.write("===== %s =====\n%s\n\n" % (stamp, out.strip()))
            except Exception:
                pass
            j["last"] = now; changed = True
    if changed:
        _save(jobs)
    return 0


def cmd_log(name):
    p = os.path.join(LOG_DIR, name + ".log")
    if os.path.exists(p):
        print(subprocess.run(["tail", "-40", p], capture_output=True, text=True).stdout)
    else:
        print("no log yet for '%s'" % name)
    return 0


def main():
    a = sys.argv
    if len(a) >= 5 and a[1] == "add":
        return cmd_add(a[2], a[3], a[4])
    if len(a) >= 2 and a[1] == "list":
        return cmd_list()
    if len(a) >= 3 and a[1] == "remove":
        return cmd_remove(a[2])
    if len(a) >= 2 and a[1] == "run":
        return cmd_run()
    if len(a) >= 3 and a[1] == "log":
        return cmd_log(a[2])
    if len(a) >= 2 and a[1] == "types":
        print("scan types:", ", ".join(JOB_TYPES)); return 0
    print("usage: tr-sched [add <name> <min> <type> | list | remove <name> | log <name> | types | run]")
    print("types:", ", ".join(JOB_TYPES))
    return 0


if __name__ == "__main__":
    sys.exit(main())
