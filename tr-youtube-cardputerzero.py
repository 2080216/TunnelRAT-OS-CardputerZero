#!/usr/bin/env python3
"""
Tunnel R.A.T. - YouTube on the panel (Cardputer Zero)
Search or paste a link; the video streams straight to the SPI panel via
yt-dlp + `mpv --vo=drm` (no browser, no sign-in for public videos).
Capped at <=360p so the CM0 can keep up.

Runs as a text app on the console (launched from the HOME). Type a search,
pick a number to play, 'u' to paste a URL, 'q' to go back to HOME.
"""
import json
import os
import shutil
import subprocess
import sys

DRM = ["--vo=drm", "--drm-device=/dev/dri/card1"]
FMT = "bestvideo[height<=360]+bestaudio/best[height<=360]/best"
RED = "\033[1;31m"; DIM = "\033[2m"; OFF = "\033[0m"; GRN = "\033[1;32m"


def need(binname):
    return shutil.which(binname) is not None


def banner():
    os.system("clear")
    print(RED + "  TUNNEL R.A.T. // YOUTUBE" + OFF)
    print(DIM + "  search, or 'u' = paste URL, 'q' = back" + OFF)
    print()


def search(query, n=8):
    try:
        out = subprocess.run(
            ["yt-dlp", f"ytsearch{n}:{query}", "--flat-playlist",
             "--no-warnings", "-J"],
            capture_output=True, text=True, timeout=45)
        data = json.loads(out.stdout or "{}")
        res = []
        for e in data.get("entries", []) or []:
            vid = e.get("id") or ""
            title = e.get("title") or "(untitled)"
            if vid:
                res.append((title, "https://www.youtube.com/watch?v=" + vid))
        return res
    except Exception as ex:
        print("  search failed: %s" % ex)
        return []


def play(url):
    print(GRN + "  loading ..." + OFF)
    cmd = ["mpv"] + DRM + ["--ytdl-format=" + FMT,
           "--really-quiet", "--no-input-terminal", url]
    try:
        subprocess.call(cmd)
    except Exception as ex:
        print("  playback failed: %s" % ex)
    finally:
        os.system("stty sane 2>/dev/null; printf '\\033[?25l'")


def main():
    if not need("mpv") or not need("yt-dlp"):
        os.system("clear")
        print(RED + "  YouTube needs mpv + yt-dlp" + OFF)
        miss = [b for b in ("mpv", "yt-dlp") if not need(b)]
        print("  missing: " + ", ".join(miss))
        print("  install:  sudo apt-get install -y mpv && sudo pip3 install -U yt-dlp")
        input("\n  enter to go back ")
        return

    results = []
    while True:
        banner()
        for i, (title, _url) in enumerate(results[:9], 1):
            print("  %s%d%s %s" % (RED, i, OFF, title[:34]))
        if results:
            print()
        try:
            q = input("  > ").strip()
        except (EOFError, KeyboardInterrupt):
            return
        if not q:
            continue
        low = q.lower()
        if low in ("q", "quit", "exit", "back", "`", "\x1b"):
            return
        if low == "u":
            try:
                url = input("  url: ").strip()
            except (EOFError, KeyboardInterrupt):
                continue
            if url:
                play(url)
            continue
        if q.isdigit():
            idx = int(q) - 1
            if 0 <= idx < len(results):
                play(results[idx][1])
            continue
        if q.startswith("http"):
            play(q)
            continue
        # otherwise treat as a search
        print(DIM + "  searching ..." + OFF)
        results = search(q)
        if not results:
            print("  no results")
            input("  enter to continue ")


if __name__ == "__main__":
    try:
        main()
    finally:
        os.system("stty sane 2>/dev/null; clear")
