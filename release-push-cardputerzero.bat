@echo off
REM ===========================================================================
REM  Tunnel R.A.T. OS - CardputerZero : push the release to GitHub
REM  Run this from the repo folder on your PC (the one with this file in it).
REM  You need git + a signed-in GitHub (gh auth login, or a credential helper).
REM ===========================================================================
setlocal enabledelayedexpansion

set "REMOTE=https://github.com/CyberChuck01/TunnelRAT-OS-CardputerZero.git"
set "VER="
if exist VERSION (for /f "usebackq delims=" %%v in ("VERSION") do set "VER=%%v")
if "!VER!"=="" set "VER=1.0.0"

echo === Tunnel R.A.T. OS release v!VER! -^> %REMOTE%

git rev-parse --is-inside-work-tree >nul 2>&1 || git init
git remote get-url origin >nul 2>&1 || git remote add origin %REMOTE%
git branch -M main

git add -A
git commit -m "Release v!VER!" || echo (nothing new to commit - continuing)
git tag -f -a v!VER! -m "Tunnel R.A.T. OS CardputerZero v!VER!"

echo === pushing branch + tag (you may be prompted to sign in) ===
git push -u origin main
git push -f origin v!VER!

echo.
echo === DONE. Pushed main + tag v!VER!.
echo     Create the GitHub Release from the tag and attach the .img.xz
echo     (see docs\BUILDING-THE-IMAGE.md).
endlocal
pause
