#!/usr/bin/env python3
"""
Tunnel R.A.T. - shared Cardputer keymap (CardputerZero).

Single source of truth for the M5 silkscreen -> pygame keycodes, so every tile
app navigates identically. Installed to /opt/tunnel-rat/ as both
tr-keymap-cardputerzero.py and tr_keymap.py (the importable name).

M5 silkscreen (red layer)          role
  F  = up arrow     (top-left)     UP      / scroll up
  X  = down arrow                  DOWN    / scroll down
  Z  = left arrow                  LEFT    / prev page
  C  = right arrow                 RIGHT   / next page
  Enter / Space                    OK      / select / confirm
  `  or ESC                        BACK    / quit
  Q = play/pause   W = prev   E = next
  A = mute   S = vol-   D = vol+

Hardware sends the LETTER keycode (K_f, K_x, ...); some builds also emit the
real arrow/media keycode. Every set binds BOTH so it works either way.

Usage (import-with-fallback so an old /opt path never breaks an app):

    import sys
    sys.path.insert(0, "/opt/tunnel-rat")
    try:
        import tr_keymap as KM
        UP, DOWN, LEFT, RIGHT = KM.UP, KM.DOWN, KM.LEFT, KM.RIGHT
        OK, BACK = KM.OK, KM.BACK
    except Exception:            # keep working even if the module is missing
        import pygame as _p
        UP   = {_p.K_UP, _p.K_f}
        DOWN = {_p.K_DOWN, _p.K_x}
        ...
"""
import pygame as _pg


def _k(*names):
    """Build a frozenset of whichever of these pygame keycodes exist."""
    s = set()
    for n in names:
        v = getattr(_pg, n, None)
        if v is not None:
            s.add(v)
    return frozenset(s)


# --- direction / navigation -------------------------------------------------
UP    = _k("K_UP", "K_f")
DOWN  = _k("K_DOWN", "K_x")
LEFT  = _k("K_LEFT", "K_z")
RIGHT = _k("K_RIGHT", "K_c")

# --- confirm / cancel -------------------------------------------------------
OK    = _k("K_RETURN", "K_KP_ENTER", "K_SPACE")   # menu select / confirm
ENTER = _k("K_RETURN", "K_KP_ENTER")              # confirm on text-entry screens
BACK  = _k("K_ESCAPE", "K_BACKQUOTE")             # back / quit
QUIT  = _k("K_ESCAPE", "K_BACKQUOTE", "K_q")      # viewers/readers that also take Q

# --- media transport (Q/W/E + A/S/D) ---------------------------------------
PLAY  = _k("K_SPACE", "K_q", "K_AUDIOPLAY", "K_MEDIASELECT")
NEXTK = _k("K_e", "K_n", "K_AUDIONEXT")
PREVK = _k("K_w", "K_p", "K_AUDIOPREV")
MUTEK = _k("K_a", "K_AUDIOMUTE")
VOLDN = _k("K_s", "K_VOLUMEDOWN")
VOLUP = _k("K_d", "K_VOLUMEUP")


# --- predicates (for inline event handlers) ---------------------------------
def is_up(k):    return k in UP
def is_down(k):  return k in DOWN
def is_left(k):  return k in LEFT
def is_right(k): return k in RIGHT
def is_ok(k):    return k in OK
def is_back(k):  return k in BACK


# human-readable key roles, for help/footer lines
SILK = {
    "F": "up", "X": "down", "Z": "left", "C": "right",
    "OK": "select", "`": "back",
    "Q": "play", "W": "prev", "E": "next",
    "A": "mute", "S": "vol-", "D": "vol+",
}

__all__ = ["UP", "DOWN", "LEFT", "RIGHT", "OK", "ENTER", "BACK", "QUIT",
           "PLAY", "NEXTK", "PREVK", "MUTEK", "VOLDN", "VOLUP",
           "is_up", "is_down", "is_left", "is_right", "is_ok", "is_back", "SILK"]


if __name__ == "__main__":
    # self-test: print the resolved sets (run on the device to verify)
    import pygame
    pygame.init()
    for name in __all__:
        v = globals()[name]
        if isinstance(v, frozenset):
            print("%-7s" % name, sorted(v))
