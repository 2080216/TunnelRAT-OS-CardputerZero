"""Small helpers shared by the scanners."""

import os
import shutil
import subprocess
import time


def now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def have(cmd):
    return shutil.which(cmd) is not None


def is_root():
    return hasattr(os, "geteuid") and os.geteuid() == 0


def run(cmd, timeout=20, sudo=False, input_text=None):
    """Run a command and return (returncode, stdout, stderr). Never raises.

    With sudo=True and not already root, tries `sudo -n` (non-interactive),
    so it only works when passwordless sudo is set up for that command.
    """
    if sudo and not is_root() and have("sudo"):
        cmd = ["sudo", "-n"] + list(cmd)
    try:
        p = subprocess.run(
            cmd,
            input=input_text,
            capture_output=True,
            text=True,
            timeout=timeout,
            errors="replace",
        )
        return p.returncode, p.stdout, p.stderr
    except FileNotFoundError:
        return 127, "", "%s: not found" % cmd[0]
    except subprocess.TimeoutExpired as e:
        out = e.stdout or ""
        if isinstance(out, bytes):
            out = out.decode("utf-8", "replace")
        return 124, out, "timeout"
    except OSError as e:
        return 1, "", str(e)


def device(source, mac="", name="", ip="", vendor="", **extra):
    """The one record shape every scanner returns."""
    return {
        "source": source,  # "lan" | "wifi" | "bt"
        "mac": (mac or "").upper(),
        "name": name or "",
        "ip": ip or "",
        "vendor": vendor or "",
        "random_mac": False,
        "extra": extra,
        "seen": now_iso(),
    }
