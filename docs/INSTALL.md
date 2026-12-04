# Tunnel R.A.T. — CardputerZero — Install Guide

Step-by-step from a fresh device to a working Tunnel R.A.T.

---

## 0. What you need

- An **M5Stack CardputerZero** running **Raspberry Pi OS / Debian 13 "trixie"**
  with M5's **APPLaunch** launcher (the stock image). Flashing the base OS is
  covered in M5Stack's own CardputerZero docs — this guide picks up once the
  device boots and is on your network.
- The device reachable over **SSH** (default user `pi`). Note its IP — the
  examples use `10.0.0.58`.
- A computer on the **same network** to copy the files over.
- Optional hardware: an **RTL-SDR** dongle (NooElec Nano 3 or similar) for the
  SDR features, a **USB-to-Ethernet** adapter for inline-tap mode, the M5
  **CC1101 cap** for the sub-GHz/NFC radar layers (future).

> The device has **512 MB RAM**. The installer adds a 2 GB swapfile and tunes
> the tools to stay within it — keep heavy/long jobs on the NanoPi or uConsole.

---

## 1. Get the files onto the device

Pick **one** of these.

### A) Windows helper (easiest)
Edit the IP at the top of `deploy-cardputerzero.bat`, then double-click it (or
run it from a terminal). It scp's everything over and runs the installer.

### B) Manual scp
From the folder that contains these files:

```
cd path\to\TrCardputerZero
scp -r . pi@10.0.0.58:~/tunnel-rat-src/
```

> **Windows gotcha:** always `cd` into the folder first and use bare filenames.
> `scp C:\Users\...\file pi@...` fails because scp reads the `C:` as a
> hostname. The `cd` + relative path avoids it.

### C) git clone (if you've pushed it to GitHub)
On the device:
```bash
git clone https://github.com/CyberChuck01/Tunnel-R.A.T.git ~/tunnel-rat-src
```

---

## 2. Run the installer

On the device, from wherever the files landed:

```bash
cd ~/tunnel-rat-src        # or wherever you copied them
sudo bash tunnel-rat-install-cardputerzero.sh
```

It's **idempotent** — safe to re-run any time. It will:
- add a 2 GB swapfile (512 MB RAM mitigation),
- install the tool stack (nmap, tcpdump/tshark, bluez, rtl-sdr/hackrf, kismet
  from Kismet's own APT repo, aircrack-ng, etc.),
- blacklist the DVB-T kernel driver so an RTL-SDR dongle is usable as an SDR,
- install the web dashboard as a service on **:8080**,
- register the **Tunnel R.A.T.** launcher icon + the CyberChuck boot splash,
- install the radar, capture helper, and self-test with scoped `sudo` rules.

Takes a while on the CM0 (the Python deps for the radar — pillow/numpy/bleak —
pull aarch64 wheels).

---

## 3. Reboot

```bash
sudo reboot
```

A reboot is needed to pick up: the **RTL-SDR blacklist**, the **kismet group**
membership, the **launcher icon**, and the **boot splash**. You should see the
**CyberChuck logo** for a few seconds at boot, then the launcher.

---

## 4. Verify it works

Run the self-test (lists PASS/FAIL for every tool and service):

```bash
/opt/tunnel-rat/tr-selftest-cardputerzero.sh
```
(or on the LCD: **System → self-test**, or the dashboard's **System** tab.)

Then:
- **LCD:** tap the **Tunnel R.A.T.** icon on the home launcher.
- **Web UI:** browse to `http://10.0.0.58:8080` — login `admin` / `changeme`.
  **Change this** in `dashboard-cardputerzero.py` before sharing the device.

The SDR line will read FAIL until you plug in the RTL-SDR dongle (and reboot
once so the blacklist takes effect).

---

## 5. Everyday use

- **Menu actions show a confirm screen** with the exact command before running
  (toggle under **System → confirm commands**).
- **Radar:** Radar section → open radar. `1`–`4` toggle WiFi/BT/sub-GHz/NFC,
  `q` quits. Trackers show red with a beep.
- **Listen:** SDR → listen NFM (scanner) or listen WFM (broadcast) out the
  speaker.
- **Captures** land in `/opt/tunnel-rat/captures/` — open them in Wireshark or
  grab them from the dashboard's Files tab.

---

## 6. Updating a single file later

No need to re-run the whole installer for a one-file change:

```bash
# from your PC (cd into the folder first!)
scp tunnelrat-tui-cardputerzero.py pi@10.0.0.58:~/
# on the device
sudo install -m0755 ~/tunnelrat-tui-cardputerzero.py /opt/tunnel-rat/tunnelrat-tui-cardputerzero.py
sudo pkill -f tunnelrat-tui       # clear any running LCD instance
sudo systemctl restart tunnel-rat-dashboard   # if you changed the dashboard
```

---

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| **scp "did nothing" on Windows** | `cd` into the folder first, use bare filenames (the `C:\` colon is read as a host). |
| **nmap froze the device** | Already fixed — subnet options are light ping-sweeps, single-host scans are throttled to top-100 ports. Use the menu entries, not a raw full scan. |
| **Launcher icon does nothing** | Reboot (APPLaunch caches the `.desktop`). The entry runs the venv Python directly — no `sudo` wrapper. |
| **LCD shows "press any key to exit"** | The TUI crashed at startup; check `/tmp/tui.log`. Usually a stale/old TUI file — re-copy the current one. |
| **Kismet FAIL in self-test** | Kismet's repo may not carry your Debian codename yet; re-run the installer or build from source. |
| **Splash doesn't show** | It uses the framebuffer shower service (`tunnel-rat-splash`), not fbi. `systemctl is-enabled tunnel-rat-splash` should say `enabled`. |
| **No speaker audio** | Audio is PipeWire → ES8389; the radio features use `pw-play`. Check `pw-play` is present in the self-test. |

---

*Questions / updates: cyberchuck01. Part of the Tunnel R.A.T. ecosystem.*
