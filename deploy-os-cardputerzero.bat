@echo off
REM Tunnel R.A.T. OS - CardputerZero deploy helper (Windows)
REM Copies the OS bundle to the Cardputer and runs the OS installer over SSH.
REM Edit the two lines below if your device IP / user differ.
set HOST=10.0.0.58
set USER=pi
cd /d "%~dp0"
echo [*] copying Tunnel R.A.T. OS files to %USER%@%HOST%:~/tunnel-rat-os/ ...
ssh %USER%@%HOST% "mkdir -p ~/tunnel-rat-os/art"
scp tunnel-rat-os-install-cardputerzero.sh dashboard-cardputerzero.py tunnelrat-tui-cardputerzero.py ^
    tr-status-cardputerzero.py tr-os-session-cardputerzero.sh tr-splash-cardputerzero.py ^
    tr-radar-cardputerzero.py tr-comms-cardputerzero.py tr-voice-cardputerzero.py ^
    tr-nfc-cardputerzero.py tr-media-cardputerzero.py tr-ir-cardputerzero.py tr-selftest-cardputerzero.sh ^
    tunnel-rat-os-mkimage-cardputerzero.sh %USER%@%HOST%:~/tunnel-rat-os/
scp art\* %USER%@%HOST%:~/tunnel-rat-os/art/
echo [*] running the OS installer (this takes a while on the CM0) ...
ssh -t %USER%@%HOST% "cd ~/tunnel-rat-os && sudo bash tunnel-rat-os-install-cardputerzero.sh"
echo.
echo [*] done. Reboot the Cardputer:  ssh %USER%@%HOST% sudo reboot
pause
