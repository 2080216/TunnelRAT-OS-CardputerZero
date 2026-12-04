#!/usr/bin/env bash
# =============================================================================
#  Tunnel R.A.T. OS - CardputerZero : push the release to GitHub
#  Run from the repo folder (WSL / Linux / the Pi). Needs git + GitHub auth
#  (gh auth login, an SSH key, or a credential helper).
# =============================================================================
set -e
REMOTE="https://github.com/CyberChuck01/TunnelRAT-OS-CardputerZero.git"
VER="$(cat VERSION 2>/dev/null || echo 1.0.0)"

echo "=== Tunnel R.A.T. OS release v$VER -> $REMOTE"

git rev-parse --is-inside-work-tree >/dev/null 2>&1 || git init
git remote get-url origin >/dev/null 2>&1 || git remote add origin "$REMOTE"
git branch -M main

git add -A
git commit -m "Release v$VER" || echo "(nothing new to commit - continuing)"
git tag -f -a "v$VER" -m "Tunnel R.A.T. OS CardputerZero v$VER"

echo "=== pushing branch + tag (you may be prompted to sign in) ==="
git push -u origin main
git push -f origin "v$VER"

echo
echo "=== DONE. Pushed main + tag v$VER."
echo "    Create the GitHub Release from the tag and attach the .img.xz"
echo "    (see docs/BUILDING-THE-IMAGE.md)."
