# Changelog — Tunnel R.A.T. OS (CardputerZero Edition)

All notable changes to this project are documented here.
Format loosely follows [Keep a Changelog](https://keepachangelog.com/).

## [1.0.0] — 2026-12-04

First public release. A full-Linux RF recon / pentest deck that installs on top
of M5's stock CardputerZero image and boots straight into the HOME launcher.

### Added — camera & vision
- **Camera** (IMX219 via libcamera/picamera2): live preview, photo, video, grid,
  correct color (BGR888) and 180° mount orientation.
- **Document scan** — capture + on-device OCR (tesseract) to `captures/docs`.
- **Face unlock** — LBPH recognizer boot gate (`tr-lock`), enroll/verify/PIN
  fallback, fail-open on error so a bad model never bricks boot.
- **QR** — scanner (pyzbar) + generator (type text → QR on the panel).
- **PHOTOS** — gallery browser with live preview + full-screen JPG viewer.
- **TRAP** — motion-triggered trap-cam (camera + IMU fused), photo burst + alarm.

### Added — sensors & field tools
- **MIC** — one-touch audio recorder (PipeWire → `captures/audio`).
- **IMU** — BMI270/BMM150 bubble level, pitch/roll, compass, motion tripwire.
- **JAMWATCH** — passive 2.4 GHz interference detector: nRF24 RPD wideband
  sweep + `iw` WiFi survey (noise floor + busy%) + BLE advertisement rate; flags
  the broadband-carrier signature of abnormal interference. Listen-only,
  transmits nothing.
- **EVIDENCE** — geotagged evidence bundler: zips `captures/` with a manifest
  (RTC timestamp, device model, one-shot GPS fix, per-file SHA-256).
- **Scheduler** — systemd-timer job runner (`tr-sched`) for unattended scans.

### Added — media & viewers
- **MEDIA** — SD-card jukebox fixed: audio out via PipeWire, full Cardputer
  transport keymap (F/X/Z/C + Q/W/E + A/S/D).
- **IPCAM** — RTSP/HTTP stream viewer with **network discovery**: ONVIF
  WS-Discovery probe + threaded RTSP/HTTP port sweep of the local /24, and a
  per-brand RTSP path resolver (Reolink/Hikvision/Dahua/Axis/Tapo/ONVIF).

### Added — platform
- **tr_keymap** — shared device-wide keymap module; single source of truth for
  the M5 silkscreen → key mapping, imported with a safe inline fallback.
- **INFO** — rewritten as a 9-chapter walkthrough guide (keys, first scan,
  lock-down, camera, tag hunt, scheduler, files, tips & limits).
- Procedural tool icons regenerated (33 icons) for all new tiles.

### Fixed
- Root-vs-`pi` permission class across camera/mic/face/trap/evidence (apps run
  as `pi`; captures dirs made user-writable; `chown pi` not `pi:pi`).
- NFC **Tag Hunter** geiger audio — streaming PipeWire player, peak-hold
  baseline (direction), low-latency tick loop.
- Gallery up/down inversion + viewer blank-image bug.
- INFO scroll direction aligned to the silkscreen (F = up, X = down).
- Camera exit crash (libcamera log level) and blue tint (BGR byte order).

### Known limitations (parked / bench)
- Native NFC **write / NDEF messaging** (ST25R3916 analog-config port) — WIP.
- Grove WS1850S RFID — power / detection unresolved.
- CC1101 waterfall.
- Face recognition struggles to separate close family members (LBPH).

[1.0.0]: https://github.com/CyberChuck01/TunnelRAT-OS-CardputerZero/releases/tag/v1.0.0
