# Tunnel R.A.T. OS — CardputerZero Edition

**A pocket-sized, full-Linux RF recon / wardriving / pentest deck for the
[M5Stack CardputerZero](https://docs.m5stack.com/).** It boots straight into
Tunnel R.A.T. — a direct-to-panel launcher on the 320×170 color LCD — not into
a desktop. Standalone, offline-capable, and part of the wider
[Tunnel R.A.T. ecosystem](#part-of-the-tunnel-rat-ecosystem).

> Built for the **cyberchuck01** channel. For **authorized testing and
> education only** — see [Legal & ethics](#legal--ethics).

---

## The device

| | |
| --- | --- |
| **Hardware** | M5Stack CardputerZero (Raspberry Pi Compute Module, quad-core A53, 512 MB RAM) |
| **Display** | 320×170 ST7789 SPI panel (`/dev/dri/card1`) |
| **OS** | Raspberry Pi OS / Debian 13 "trixie", aarch64 |
| **Audio** | PipeWire → ES8389 codec (speaker) + Bluetooth |
| **Keyboard** | M5 matrix QWERTY (arrows + media keys on the red fn-layer) |

Nothing is reflashed from scratch — Tunnel R.A.T. OS installs *on top of* M5's
stock CardputerZero image, so every closed-source M5 driver (LCD, keyboard,
audio, IR, the NFC / Sub-GHz caps) keeps working.

---

## Boot experience

```
power-on firmware rat  →  TV-static burst  →  rat frame  →  intro animation  →  HOME
```

The whole chain draws straight to the framebuffer (no compositor, no blue
modeset blink), so the handoff from boot to launcher is seamless. HOME is the
icon grid you drive with the Cardputer keys.

---

## What's on it

**HOME launcher tiles**

| Tile | What it does |
| --- | --- |
| **WiFi** | scan, AP control, monitor-mode helpers |
| **Sub-GHz** | CC1101 cap — scan / receive on the ISM bands |
| **NFC** | ST25R3916 cap — reader + **Tag Hunter** (geiger-style field detector) |
| **LoRa** | LoRa radio tooling |
| **GPS** | fix, NMEA, wardrive logging |
| **BT** | controllers, scan (named devices), LE / classic, device info |
| **SDR** | RTL-SDR probe, scan FM / VHF / UHF / 433, listen NFM/WFM out the speaker, ADS-B |
| **IR** | capture + replay, device library |
| **nRF24** | native 2.4 GHz — channel scan, activity map, and wireless-input research (authorized only) |
| **Radar** | full-color LCD radar — WiFi (green) + BLE (blue); trackers flag **RED** with a beep |
| **JamWatch** | passive 2.4 GHz **interference detector** — nRF24 wideband sweep + WiFi noise-floor/busy + BLE activity; flags abnormal interference. Listen-only, transmits nothing |
| **Media** | SD-card jukebox — music + video out the speaker/BT, Cardputer transport keys |
| **Camera** | IMX219 — photo / video / grid, **document scan** (OCR), feeds Face Unlock |
| **QR** | scan (decode) + generate QR codes on the panel |
| **Photos** | gallery browser + full-screen JPG viewer for everything in `captures/` |
| **IPCam** | RTSP/HTTP viewer with **network discovery** (ONVIF + port sweep) and per-brand path resolver |
| **Mic** | one-touch audio recorder → `captures/audio` |
| **IMU** | BMI270/BMM150 bubble level, pitch/roll, compass, **motion tripwire** |
| **Trap** | motion-triggered trap-cam (camera + IMU), photo burst + alarm |
| **Evidence** | geotagged bundle — zips captures with RTC time, GPS fix, per-file SHA-256 |
| **Info** | 9-chapter in-device walkthrough guide |

**Also included**

- **Web dashboard** (`http://<ip>:8080`) — 3-column NanoPi-style UI: tools,
  live output, telemetry strip (CPU/RAM/temp/battery/GPS), Intel, PGP, OS,
  Media and Files tabs.
- **HDMI desktop mode** — plug in a screen for a minimal Openbox session with
  Terminal, Wireshark, a File Analyzer (`file`/hashes/`xxd`/`strings`/`binwalk`/
  entropy/`exiftool`) and the media player.
- **Themes** — red / green / amber / ice / mono, swap LCD *and* dashboard art.
- **Games**, voice notes, OSINT helpers, and a captive-portal / recon
  hub-script kit.

### Feature maturity (honest status)

| Working | Experimental / parked |
| --- | --- |
| nRF24 (scan/analyze), BT, WiFi, SDR, IR, GPS, Radar, **JamWatch** detector, Media player, **Camera** (+ doc scan), **Face Unlock**, QR, Photos, **IPCam** (+ discovery), Mic, IMU (+ tripwire), Trap-cam, **Evidence** bundler, Scheduler, HDMI mode, Dashboard, NFC **reader** + **Tag Hunter** | NFC native **write / NDEF messaging** (ST25R3916 analog-config port in progress); Grove WS1850S RFID (power/detection); CC1101 waterfall; face recognition vs. close family (LBPH) |

---

## Install

### Path A — run the installer (on a working CardputerZero)

Flash M5's stock CardputerZero image with Raspberry Pi Imager, boot once, get
it on your network, then:

```bash
git clone https://github.com/CyberChuck01/TunnelRAT-OS-CardputerZero.git
cd TunnelRAT-OS-CardputerZero
sudo bash tr-os-console-cardputerzero.sh
sudo reboot
```

The installer is **idempotent** (safe to re-run) and sets up the tool stack, a
2 GB swapfile (512 MB RAM mitigation), the panel console, the boot animation,
the HOME launcher, the dashboard service, and scoped `sudo` rules. Full
walkthrough: **[docs/INSTALL.md](docs/INSTALL.md)** and
**[docs/OS.md](docs/OS.md)**.

Revert to M5's graphical boot any time:
```bash
sudo bash tr-os-console-cardputerzero.sh --revert
```

### Path B — flash a ready-made image

Grab the latest `tunnel-rat-os-cardputerzero-*.img.xz` from
**[Releases](../../releases)**, verify the SHA-256, and flash it with
**Raspberry Pi Imager** (*Use custom*) or **balenaEtcher**. First boot
auto-expands the card, regenerates SSH host keys + machine-id, and boots
straight into Tunnel R.A.T.

Building that image yourself: **[docs/BUILDING-THE-IMAGE.md](docs/BUILDING-THE-IMAGE.md)**.

---

## Repo layout

```
tr-os-console-cardputerzero.sh   the installer (entry point)
tr-home-cardputerzero.py         HOME launcher (LCD icon grid)
dashboard-cardputerzero.py       Flask web dashboard
tunnelrat-tui-cardputerzero.py   curses menu / section TUI
tr-<tool>-cardputerzero.py|.sh   the tool engines (nrf24, nfccap, radar, sdr, ir, gps, media, ...)
art/                             splash, wallpaper, emblem, launcher icons
hub-scripts/                     recon / captive-portal helper kit
docs/                            INSTALL, OS, BUILDING-THE-IMAGE
```

Files are **flat on purpose** — the installer loads its siblings by relative
path, so clone, `cd`, and run.

---

## Honest hardware notes

- **512 MB RAM.** Installer adds a 2 GB swapfile; keep sessions short, no live
  Zeek/Suricata, gentle `nmap`. Long wardrives belong on a bigger board.
- **SD-card media** is **not** shipped in this repo — only your own art. Drop
  your files in `~/media` on the device.
- **SDR** needs an RTL-SDR dongle; the installer blacklists the DVB-T driver
  (takes a reboot).
- **NFC/Sub-GHz** need the M5 CC1101+NFC cap seated on the device.
- The battery is small — charge it, and don't leave a tool looping for hours
  unplugged.

---

## Legal & ethics

Tunnel R.A.T. is a **defensive security-research and education** tool. Radio
capture, NFC, and network scanning are **only** lawful against equipment you
own or are explicitly authorized to test. This project does **not** provide or
condone signal jamming — the JamWatch feature is a passive, listen-only
*detector* and transmits nothing; active RF jamming is illegal in most
jurisdictions. You are responsible for complying with your local laws. The
authors provide this for **authorized testing only** and accept no liability
for misuse.

---

## Part of the Tunnel R.A.T. ecosystem

NanoPi hub · CardputerZero pocket unit · uConsole · PortaPack · Orbic · CYD ·
PicoCalc · T-Pager. Built with **cyberchuck01**.

## License

[MIT](LICENSE) © Charles Gesell (cyberchuck01)
