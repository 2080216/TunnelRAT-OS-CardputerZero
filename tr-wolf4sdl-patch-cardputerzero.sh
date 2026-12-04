#!/usr/bin/env bash
# Tunnel R.A.T. Wolf4SDL patches for the Cardputer Zero (run inside the source dir)
set -e
# shareware v1.4 data (WL1): UPLOAD + CARMACIZED, not the full-game GOODTIMES build
sed -i 's|^//#define UPLOAD|#define UPLOAD|; s|^#define GOODTIMES|//#define GOODTIMES|' version.h
# SPI panel: plain window (no OpenGL), let SDL pick a renderer (software is fine at 320x170)
sed -i 's/(fullscreen ? SDL_WINDOW_FULLSCREEN : 0) | SDL_WINDOW_OPENGL/(fullscreen ? SDL_WINDOW_FULLSCREEN : 0)/' id_vl.c
sed -i 's/SDL_CreateRenderer(window, -1, SDL_RENDERER_ACCELERATED | SDL_RENDERER_PRESENTVSYNC)/SDL_CreateRenderer(window, -1, 0)/' id_vl.c
# Cardputer keys, no Fn: F=up C=right X=down Z=left ; Enter=fire, Space=use (Alt strafe, Shift run as stock)
sed -i 's/int dirscan\[4\] = { sc_UpArrow, sc_RightArrow, sc_DownArrow, sc_LeftArrow };/int dirscan[4] = { sc_F, sc_C, sc_X, sc_Z };/' wl_play.c
sed -i 's/int buttonscan\[NUMBUTTONS\] = { sc_Control, sc_Alt, sc_LShift, sc_Space, sc_1, sc_2, sc_3, sc_4 };/int buttonscan[NUMBUTTONS] = { sc_Enter, sc_Alt, sc_LShift, sc_Space, sc_1, sc_2, sc_3, sc_4 };/' wl_play.c
grep -q "^#define UPLOAD" version.h && grep -q "sc_F, sc_C" wl_play.c && ! grep -q "SDL_WINDOW_OPENGL" id_vl.c && echo "[ok] wolf4sdl patched"
