# Building the Tunnel R.A.T. OS image (Cardputer Zero)

Turns your working SD into a branded, flashable **Tunnel R.A.T. OS** image that
anyone can write to a card and boot straight into Tunnel R.A.T. Built on the M5
CardputerZero base, so NFC / Sub-GHz / LoRa / GPS and the LCD all keep working.

> ⚠️ **Licensing note:** the image includes M5Stack's base OS and cap apps.
> Keep this for personal use / backups freely. Before distributing it publicly,
> check M5Stack's terms on redistributing their image.

---

## 1. Brand + sanitize the master (on the device)

SSH in and make sure branding is applied, then strip per-device secrets so the
image doesn't ship your vault/keys:

```bash
# branding (skip if the installer already did it)
sudo bash /opt/tunnel-rat/tr-os-brand-cardputerzero.sh

# sanitize for distribution  (DESTRUCTIVE - makes this the master image)
sudo bash /opt/tunnel-rat/tr-os-prep-image-cardputerzero.sh

sudo poweroff
```

Then pull the microSD and put it in your Windows PC's card reader.

## 2. Read the card to an .img (Windows)

Use **Win32 Disk Imager** (free):

1. Pick an empty `tunnel-rat-os-cardputerzero.img` as the Image File.
2. Select the SD card's drive letter.
3. Click **Read** → it dumps the whole card to the .img (full card size,
   e.g. ~32 GB — that's expected; step 3 shrinks it).

*(Alternatives: USB Image Tool, or `dd if=/dev/sdX of=tunnel-rat-os.img bs=4M`
in WSL / on any Linux box.)*

## 3. Shrink + compress (WSL or any Linux)

A full-card image is huge and won't fit a smaller card. **PiShrink** shrinks the
root partition, sets it to auto-expand on first boot, and can xz-compress:

```bash
# in WSL Ubuntu (wsl --install, then open Ubuntu)
wget https://raw.githubusercontent.com/Drewsif/PiShrink/master/pishrink.sh
chmod +x pishrink.sh
sudo ./pishrink.sh -z tunnel-rat-os-cardputerzero.img
```

Output: `tunnel-rat-os-cardputerzero.img.xz` — typically a few GB, shrinks to the
data actually used, and expands to fill whatever card it's flashed to.

## 4. Flash + verify

Flash with **Raspberry Pi Imager** (choose "Use custom" → the `.img.xz`),
balenaEtcher, or Win32 Disk Imager (decompress the `.xz` first for the latter).

On first boot the image will:
- auto-expand the root partition to fill the card,
- regenerate unique SSH host keys + machine-id,
- show the **Tunnel R.A.T. OS** banner and boot into the menu,
- serve the dashboard on `http://<ip>:8080`.

## 5. Distribute

Share `tunnel-rat-os-cardputerzero.img.xz` (rename with a version, e.g.
`tunnel-rat-os-cardputerzero-v1.0.img.xz`). Publish a SHA-256 so people can
verify:

```bash
sha256sum tunnel-rat-os-cardputerzero-v1.0.img.xz
```

---

### What "Tunnel R.A.T. OS" changes vs a plain install
- hostname → `tunnelrat`
- `/etc/os-release` branded + `/etc/tunnel-rat-os-release` added
- CyberChuck login banner (MOTD + issue)
- boots into the Tunnel R.A.T. menu, red CyberChuck splash first
- first-boot identity regen so every flashed card is unique

Part of the **cyberchuck01** Tunnel R.A.T. project.
