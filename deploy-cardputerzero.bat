@echo off
setlocal
set DEV=pi@10.0.0.58
cd /d "%~dp0"
echo ============================================================
echo  TUNNEL R.A.T. - CardputerZero deploy
echo  Target: %DEV%
echo  You'll be asked for the pi password (and sudo password).
echo ============================================================
echo.
echo [1/2] Copying files + theme art to the Cardputer...
scp tunnel-rat-install-cardputerzero.sh dashboard-cardputerzero.py tunnelrat-tui-cardputerzero.py %DEV%:~/
if errorlevel 1 ( echo. & echo [x] scp failed - check the device is on and SSH is up. & pause & exit /b 1 )
scp -r art %DEV%:~/
if errorlevel 1 ( echo. & echo [!] art copy failed - splash/wallpaper will be skipped, rest still installs. )
echo.
echo [2/2] Running the installer on the Cardputer...
ssh -t %DEV% "chmod +x tunnel-rat-install-cardputerzero.sh && sudo ./tunnel-rat-install-cardputerzero.sh"
echo.
echo ============================================================
echo  Finished. Scroll up to review the install output.
echo ============================================================
pause
