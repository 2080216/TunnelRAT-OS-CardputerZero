# Tunnel R.A.T. OS — CardputerZero

The CardputerZero as a purpose-built Tunnel R.A.T. device, same DNA as the
NanoPi hub and the uConsole build: Debian 13 underneath, the dashboard as a
service, the same tool stack sized for 512 MB — and the device **boots into
Tunnel R.A.T.**, not into M5's app launcher.

```
power on → rat splash → STATUS SCREEN            (IPs · dashboard URL · GPS · battery)
                            Enter → menu (TUI)   r → radar   q → shell   d → start dashboard
```

M5's APPLaunch stays on disk and is one keypress away (**System → M5
launcher**), it just doesn't own the screen any more.

## What's in this bundle

| File | Role |
| --- | --- |
| `tunnel-rat-os-install-cardputerzero.sh` | **The OS installer.** Fresh stock-image → Tunnel R.A.T. OS. Idempotent. |
| `dashboard-cardputerzero.py` | **Matched dashboard** — NanoPi 3-column layout + telemetry strip, Intel, PGP, OS tab. |
| `tunnelrat-tui-cardputerzero.py` | LCD menu (now with Media, status screen, boot target, M5 launcher entries). |
| `tr-status-cardputerzero.py` | The boot status screen (framebuffer). |
| `tr-os-session-cardputerzero.sh` | tty1 session loop: status ⇄ menu ⇄ radar ⇄ shell. |
| `tr-splash-cardputerzero.py`, `tr-radar-…`, `tr-comms-…`, `tr-voice-…`, `tr-nfc-…`, `tr-ir-…`, `tr-media-…`, `tr-selftest-…` | Engines from the previous rounds (unchanged; IR round merged in). |
| `art/` | Splash / wallpaper / emblems + the NanoPi dashboard backgrounds per theme. |
| `tunnel-rat-os-mkimage-cardputerzero.sh` | Turns the finished SD into a release `.img.xz`. |
| `deploy-os-cardputerzero.bat` | Windows one-click: scp everything + run the installer. |

Restore point = the installer + the dashboard. Everything else ships beside them.

## Base image

The **stock M5 CardputerZero image** (Debian 13 trixie + M5's LCD / keyboard /
audio / IR drivers). Nothing is reflashed; the installer converts that image.
This keeps every driver M5 hasn't open-sourced yet. Flash the stock image with
Raspberry Pi Imager, boot once, get it on your network, then:

## Install

**Windows:** edit the IP at the top of `deploy-os-cardputerzero.bat`, double-click.

**Manual:**
```
cd C:\Users\cgese\Downloads\TRfull\TrCardputerZero      (cd first — bare names, scp hates C:)
scp -r . pi@10.0.0.58:~/tunnel-rat-os/
ssh pi@10.0.0.58
cd ~/tunnel-rat-os && sudo bash tunnel-rat-os-install-cardputerzero.sh
sudo reboot
```

Options: `--hostname NAME` (default `tunnelrat-cz` → `tunnelrat-cz.local`),
`--boot-target status|menu|radar`, `--no-os` (install everything but leave
APPLaunch as the boot target), plus the old `--tier`, `--ssid`, `--psk`, `--port`.

Running it on the device that already has the previous (app) build is fine —
it upgrades in place; the old `.bashrc` TUI hook and the APPLaunch icon are
superseded, not broken.

## What the OS layer does (step 14 of the installer)

- **Hostname + mDNS**: `tunnelrat-cz.local` (avahi) — the NanoPi keeps its own name.
- **Plug-and-play Ethernet**: NetworkManager profile with DHCP (20 s timeout)
  and link-local fallback, `wait-online` disabled so a missing cable never
  stalls boot. Plug a laptop straight in and the status screen shows the
  169.254.x.x address; the dashboard is reachable on it.
- **Console → LCD**: a root oneshot (`tunnel-rat-os-prep`) maps console 1 to
  the `fb_lcd` framebuffer (`con2fbmap`), kills the fbcon cursor blink and
  opens the fb for the session user. Quiet boot + `disable_splash=1`
  (backups: `*.tr-os.bak`).
- **tty1 autologin** as `pi` → `.bash_profile` execs the session loop on tty1
  only. SSH logins are untouched.
- **Scoped sudo** (`/etc/sudoers.d/tunnel-rat-os`): the LCD session can
  start/stop services, reboot/poweroff, and run the capture/scan tools without
  a password. Nothing else.
- **APPLaunch demoted**: its autostart unit/hooks are disabled (backed up),
  the binary stays; `System → M5 launcher` hands it the screen for a session.
- **Boot target** in `/opt/tunnel-rat/config/boot-target` (`status` default) —
  change it from the TUI (System), the dashboard (OS tab) or `echo menu > …`.
- **Pause the loop** (plain console on tty1): `touch /opt/tunnel-rat/config/no-session`.

## Dashboard (`http://tunnelrat-cz.local:8080`, admin / changeme)

NanoPi look: bracketed header, tab bar, tools left · rat + output centre ·
system status right, pulsing status bar. On top of the previous tabs:

- **Telemetry strip** — CPU / RAM / swap / disk / temp / load / net / battery / GPS / uptime.
- **Intel** — live neighbours, listening ports, connections, routes/DNS, gentle on-demand nmap.
- **PGP** — keygen (ed25519+cv25519), import/export, encrypt/decrypt (own keyring in `/opt/tunnel-rat/pgp`).
- **OS** — boot target, pause/resume/restart the LCD session, self-test, journal, reboot/poweroff.
- **Media** — library / play / pause / next / volume (plays out the speaker).
- **Files → Bundle this session** zips `captures/` for the evidence-bundle workflow.
- Theme tab switches dashboard palette **and** background art; red/green also swap the LCD art.

Remote APIs are unchanged (`/api/remote/sighting`, `/api/remote/ble-audit-log`,
`/api/msg`, `/api/voice`) and `/api/remote/status` was added for the PicoCalc /
T-Pager / P4 remotes. Same key file: `/opt/tunnel-rat/config/remote_api.key`.

## Release image

```
# on the Cardputer, once a boot is verified:
sudo bash tunnel-rat-os-mkimage-cardputerzero.sh --prep     # scrubs personal data, first-boot service
sudo poweroff                                               # pull the SD, don't boot it again
# on a Linux PC / WSL2:
sudo bash tunnel-rat-os-mkimage-cardputerzero.sh --capture /dev/sdX
#   or, Windows: Win32DiskImager "Read" → cz.img, then in WSL2:
sudo bash tunnel-rat-os-mkimage-cardputerzero.sh --shrink /mnt/c/Users/cgese/Downloads/cz.img
```
Output: `tunnel-rat-os-cardputerzero-YYYYMMDD.img.xz` + `.sha256`, ready for
GitHub releases. First boot of a flashed card regenerates SSH keys and
machine-id, expands the rootfs, and the dashboard mints a new API key.

## Things to verify on the first boot (the honest list)

1. **Does the console land on the LCD?** If after the splash you see the
   status screen — done. If the LCD goes dark/blank after the splash, the text
   console is on another fb: run `cat /sys/class/graphics/fb*/name` over SSH
   and tell me which index is the LCD; `con2fbmap 1 <n>` is the fix and
   `tr-os-prep.sh` only needs that index.
2. **Keys on the status screen**: Enter/r/q/d. If keys don't register, the
   session isn't on tty1 — `tty` in the shell should say `/dev/tty1`.
3. **Battery %** reads `/sys/class/power_supply/*/capacity` (BQ27220). If it
   shows `—`, send me `ls /sys/class/power_supply`.
4. **APPLaunch**: if M5's launcher still appears first, send me the output of
   `systemctl list-unit-files | grep -i -E 'app|m5'` — the installer disables
   anything matching `applaunch|m5launch|m5stack`; M5 may have named it something else.

## Everyday

- `ssh pi@tunnelrat-cz.local` — login banner is the red rat.
- Captures: `/opt/tunnel-rat/captures/<tool>/`; bundle from the dashboard, sync to the NanoPi.
- 512 MB rule: Suricata/Zeek installed but stopped; start one at a time. Short wardrives.
- Update a single file later: scp it, `sudo install -m0755 file /opt/tunnel-rat/`, then
  `OS → Restart LCD session` (or `systemctl restart tunnel-rat-dashboard`).

*Part of the Tunnel R.A.T. ecosystem — cyberchuck01. Authorized testing only.*
