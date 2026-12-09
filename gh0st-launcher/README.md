# Tunnel R.A.T. — Gh0st OS clickable launcher

Makes Tunnel R.A.T. a **single clickable app** on the CardputerZero running
**Gh0st OS**. Opening it starts Tunnel R.A.T.; **closing it stops ALL Tunnel
R.A.T. activity** (services, tools, radios, network changes) and returns you to
a clean Gh0st OS.

Gh0st OS uses the **same APPLaunch app store** as the stock M5Stack Cardputer
Zero, so this drops in as a normal `.desktop` app.

## Why this is needed

Closing the Tunnel R.A.T. TUI by itself does **not** stop Tunnel R.A.T. — the
dashboard, AP, and tools like `bettercap` / `kismet` / `tcpdump` run as systemd
services or detached processes **outside** the app's process group, so Gh0st
OS's hold-Esc (SIGTERM → SIGKILL on the group) never touches them. This launcher
traps that close and runs a full **stop-all**, fired detached so it finishes
even after Gh0st OS kills the app.

## Install (on the device)

1. Install Tunnel R.A.T. first (from the parent folder):
   ```bash
   sudo bash tunnel-rat-install-cardputerzero.sh
   ```
2. Then install this launcher, from inside this folder:
   ```bash
   sudo bash install-gh0st-launcher.sh
   ```
   If your device user isn't auto-detected, pass it: `--user <name>` (default `pager`).

## On the home screen

| Icon | Does |
|------|------|
| **Tunnel R.A.T.** | Start it — opens the LCD TUI; dashboard comes up on `:8080`. |
| **Stop Tunnel R.A.T.** | Panic button — stops everything, back to Gh0st OS. |

**Closing** the Tunnel R.A.T. app — TUI *Quit*, or hold **Esc** ~3s — runs the
stop-all automatically. The Stop icon is just a safety net.

**From the dashboard** (`http://<ip>:8080`), two top-bar buttons:

- Green **START AP** — brings up the WiFi AP + DHCP + dashboard
  (`tr-stack-start.sh --with-ap`). Runs inline and shows the resulting service
  state. Note it claims `wlan0` for the AP.
- Red **STOP ALL** — fires the full teardown remotely (e.g. from your phone on
  the AP). It runs as a transient `systemd-run` unit so stopping the dashboard
  service itself doesn't cut the teardown short; the page then goes quiet, which
  means it worked.

The installer refreshes the installed dashboard and restarts it so both buttons
appear on an already-flashed device.

## Files

| File | Role |
|------|------|
| `install-gh0st-launcher.sh` | Installs everything + scoped NOPASSWD sudoers + `.desktop` entries. |
| `tr-ghost-launch.sh` | Supervisor the app icon runs. Starts stack, runs TUI, stop-all on exit. |
| `tr-stack-start.sh` | Root wrapper — starts dashboard (and AP with `--with-ap`). |
| `tr-stop-all.sh` | Root wrapper — the full teardown. Idempotent; safe to run anytime. |
| `tr-stop-click.sh` | What the Stop icon runs. |
| `tr-icon-rat.png`, `tr-icon-stop.png` | Square app-store icons. |

## Defaults & tuning

- On open: **dashboard ON, WiFi AP OFF** (so it won't drop your Wi-Fi link).
  To auto-start the AP, edit `tr-ghost-launch.sh` → `START_AP="yes"`
  (that takes `wlan0` for the AP).
- `tr-stop-all.sh` stops these services if active: `tunnel-rat-dashboard`,
  `tunnel-rat-ap`, `hostapd`, `dnsmasq`, `suricata`, `zeek`, `clamav-*`,
  `kismet`, `gpsd`; kills toolkit tool processes by name; returns `wlan1` from
  monitor to managed; removes the AP IP; and clears `ip_forward` + NAT/forward
  rules. It matches processes by explicit name, so it never touches Gh0st OS or
  your SSH session. Teardown is logged to `/opt/tunnel-rat/logs/stop-all.log`.

Authorized security testing, research and education only.
