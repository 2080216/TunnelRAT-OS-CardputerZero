# GhostScan

One small app for the **M5Stack CardputerZero running Gh0st OS** that finds
what's around you and on your network, and saves a report:

- **LAN**: every host on each connected network. That includes the **wired
  Ethernet jack** (eth0 or a USB adapter) and Wi-Fi, and each one is labelled.
  You get IP, MAC, manufacturer, hostname (mDNS `.local`, NetBIOS, reverse DNS),
  and which one is the gateway.
- **Wi-Fi**: nearby access points with SSID, BSSID, manufacturer, channel,
  band, signal, security, and the one you're connected to.
- **Bluetooth**: classic and BLE devices with name, MAC, manufacturer (from
  the OUI list, or the BLE company id for randomized addresses), RSSI, type,
  and services.
- **Export**: HTML (dark, searchable), CSV, JSON and TXT, saved together.

No GPS. No root. Discovery only: it doesn't port scan, attack, or change any
radio settings.

## Safe alongside Kismet / KWDriver

- It never touches `/etc/kismet`, `~/.kismet` or gpsd, and never stops a service.
- Wi-Fi interfaces in **monitor mode** (the one Kismet is using) are detected
  and left alone. The scan uses a managed-mode interface through
  NetworkManager, or the kernel's cached results.
- It never powers Bluetooth on or off. If Kismet is already running BT
  discovery, GhostScan reads those results instead of fighting it.
- The installer runs no `apt` and writes no sudoers rules.

## Install on the CardputerZero

```bash
git clone -b ghostscan https://github.com/2080216/TunnelRAT-OS-CardputerZero.git
cd TunnelRAT-OS-CardputerZero/ghostscan
sudo bash install.sh --user pager
```

Then open **GhostScan** from the Gh0st OS home screen. Reports go to
`/home/pager/ghostscan/reports/`. Remove it with `sudo bash uninstall.sh`
(reports are kept).

The installer copies the app to `/opt/ghostscan` and adds the tile
(`/usr/share/APPLaunch/applications/ghostscan.desktop`, 256x256 icon). It also
adds `pager` to the `bluetooth`/`netdev` groups if needed (reboot once), and
downloads the manufacturer list. If the device was offline, run
`ghostscan --update-oui` later. Without that list it still uses any OUI file
already on the system (nmap, arp-scan, ieee-data, wireshark).

## Using it

The app scans everything as soon as it opens.

| Key | Action |
| --- | --- |
| up/down or `;` `.` | move |
| left/right, `,` `/` or Tab, `1`-`4` | tabs: ALL, LAN, WIFI, BT |
| Enter | device details |
| Esc / Backspace | back |
| `s` | scan everything again |
| `r` | rescan only this tab |
| `e` | export report (HTML + CSV + JSON + TXT) |
| `q` | quit (or hold Esc in APPLaunch) |

Rows start with `L`, `W` or `B` for the source. `(me)` is the Cardputer and
`(gw)` is the router. A `*` in the tab bar means that scan is still running.

## Command line

```bash
ghostscan --scan                    # scan all, print a table
ghostscan --scan lan -e html        # wired/Wi-Fi LAN only, save HTML
ghostscan --scan wifi,bt -e all -o /tmp/reports
ghostscan --update-oui              # refresh the manufacturer list
```

## How each scan works

- **LAN**: one UDP packet goes to each address in the local subnet (up to a
  /22 per interface), so the kernel ARPs them all. Then it reads `ip neigh`
  and looks names up in parallel. Devices that ignore ping still show up.
  VPN and container interfaces are skipped.
- **Wi-Fi**: `nmcli device wifi list --rescan yes`, falling back to NM's
  recent results, then to `iw dev <if> scan dump`.
- **Bluetooth**: `bluetoothctl --timeout 12 scan on`, then `bluetoothctl info`
  for each device seen. Old cached devices that aren't around now are dropped.

Only scan networks you own or have permission to scan.

## Tests

```bash
python3 -m unittest discover -s tests
```

The tests replace `ip`, `iw`, `nmcli` and `bluetoothctl` with fake scripts
in `tests/fakebin/`, so they run on any machine.
