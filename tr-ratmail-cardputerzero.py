#!/usr/bin/env python3
"""
Tunnel R.A.T. - Rat Mail  (CardputerZero)
PGP keyring + WiFi encrypted messaging between Tunnel R.A.T. devices, on the LCD.
Curses UI (runs in the themed terminal). gpg does the crypto; messages travel as
PGP ciphertext over HTTP to each contact's Rat Mail listener (port 8765).

Flow: generate a key -> add a contact by IP (auto-fetches + imports their public
key) -> compose (encrypted to them) -> they read it in their inbox, and vice-versa.
Keys/contacts live under /opt/tunnel-rat/pgp and /opt/tunnel-rat/comms.
"""
import os, sys, json, time, curses, subprocess, textwrap
import urllib.request

GNUPGHOME = os.environ.get("TR_GNUPGHOME", "/opt/tunnel-rat/pgp/gnupg")
COMMS = os.environ.get("TR_COMMS", "/opt/tunnel-rat/comms")
INBOX = os.path.join(COMMS, "inbox")
CONTACTS = os.path.join(COMMS, "contacts.json")
NAMEF = os.path.join(COMMS, "myname")
MYPUB = "/opt/tunnel-rat/pgp/mypub.asc"
PORT = int(os.environ.get("TR_MAIL_PORT", "8765"))
for d in (GNUPGHOME, COMMS, INBOX):
    os.makedirs(d, exist_ok=True)
try:
    os.chmod(GNUPGHOME, 0o700)
except Exception:
    pass


def genv():
    return dict(os.environ, GNUPGHOME=GNUPGHOME)


def gpg(args, stdin=None, timeout=60):
    try:
        r = subprocess.run(["gpg", "--batch", "--yes"] + args, env=genv(),
                           input=stdin, capture_output=True, timeout=timeout)
        return r.returncode, r.stdout, r.stderr
    except Exception as e:
        return 1, b"", str(e).encode()


def my_fpr():
    _, out, _ = gpg(["--list-secret-keys", "--with-colons"])
    for ln in out.decode("utf-8", "replace").splitlines():
        if ln.startswith("fpr:"):
            return ln.split(":")[9]
    return ""


def load_contacts():
    try:
        return json.load(open(CONTACTS))
    except Exception:
        return []


def save_contacts(c):
    json.dump(c, open(CONTACTS, "w"), indent=1)


def myname():
    try:
        return open(NAMEF).read().strip() or "TunnelRat"
    except Exception:
        return "TunnelRat"


# ------------------------------------------------------------------ curses ---
def draw(stdscr, title, lines, foot):
    stdscr.erase()
    h, w = stdscr.getmaxyx()
    stdscr.addnstr(0, 0, (" " + title).ljust(w - 1), w - 1, curses.A_REVERSE)
    y = 2
    for ln in lines[:h - 4]:
        stdscr.addnstr(y, 1, ln, w - 2); y += 1
    stdscr.addnstr(h - 1, 0, (" " + foot).ljust(w - 1), w - 1, curses.A_REVERSE)
    stdscr.refresh()


def menu(stdscr, title, items, foot="F/X or arrows move  Enter pick  Esc/` back"):
    sel = 0
    while True:
        h, w = stdscr.getmaxyx()
        lines = []
        for i, it in enumerate(items):
            lines.append(("> " if i == sel else "  ") + it)
        draw(stdscr, title, lines, foot)
        c = stdscr.getch()
        if c in (curses.KEY_DOWN, ord('x'), ord('j')):
            sel = (sel + 1) % len(items)
        elif c in (curses.KEY_UP, ord('f'), ord('k')):
            sel = (sel - 1) % len(items)
        elif c in (curses.KEY_ENTER, 10, 13, ord('c')):
            return sel
        elif c in (27, ord('`'), ord('q')):
            return -1


def prompt(stdscr, label, secret=False):
    curses.echo()
    h, w = stdscr.getmaxyx()
    stdscr.addnstr(h - 2, 1, (label + ": ").ljust(w - 2), w - 2)
    stdscr.refresh()
    try:
        s = stdscr.getstr(h - 2, len(label) + 3, 256).decode("utf-8", "replace")
    except Exception:
        s = ""
    curses.noecho()
    return s.strip()


def pager(stdscr, title, text):
    lines = []
    for para in text.splitlines():
        lines += textwrap.wrap(para, stdscr.getmaxyx()[1] - 2) or [""]
    top = 0
    while True:
        h, w = stdscr.getmaxyx()
        view = lines[top:top + h - 4]
        draw(stdscr, title, view, "F/X scroll  Esc/` back")
        c = stdscr.getch()
        if c in (curses.KEY_DOWN, ord('x')):
            top = min(max(0, len(lines) - (h - 4)), top + 1)
        elif c in (curses.KEY_UP, ord('f')):
            top = max(0, top - 1)
        elif c in (27, ord('`'), ord('q'), 10, 13):
            return


def info(stdscr, title, msg):
    pager(stdscr, title, msg)


# ------------------------------------------------------------------ actions --
def ensure_key(stdscr):
    if my_fpr():
        return True
    if menu(stdscr, "No key yet", ["Generate a key pair now", "Cancel"]) != 0:
        return False
    name = prompt(stdscr, "Your name") or "TunnelRat"
    email = prompt(stdscr, "Email (any)") or "rat@tunnel.rat"
    open(NAMEF, "w").write(name)
    draw(stdscr, "Rat Mail", ["", "  Generating key (a few seconds)…"], "")
    batch = ("%no-protection\nKey-Type: eddsa\nKey-Curve: ed25519\n"
             "Subkey-Type: ecdh\nSubkey-Curve: cv25519\n"
             "Name-Real: %s\nName-Email: %s\nExpire-Date: 0\n%%commit\n" % (name, email))
    rc, _, err = gpg(["--gen-key"], stdin=batch.encode(), timeout=120)
    if rc != 0:
        info(stdscr, "Key error", err.decode("utf-8", "replace")); return False
    fpr = my_fpr()
    if fpr:
        _, pub, _ = gpg(["--armor", "--export", fpr])
        open(MYPUB, "wb").write(pub)
    info(stdscr, "Key ready", "Your key is generated.\nFingerprint:\n" + fpr +
         "\n\nOthers can add you by your IP; they'll pull this key automatically.")
    return True


def show_mykey(stdscr):
    fpr = my_fpr()
    if not fpr:
        ensure_key(stdscr); return
    _, pub, _ = gpg(["--armor", "--export", fpr])
    info(stdscr, "My public key (%s)" % myname(),
         "Fingerprint:\n" + fpr + "\n\nSaved to:\n" + MYPUB +
         "\n\n" + pub.decode("utf-8", "replace"))


def add_contact(stdscr):
    name = prompt(stdscr, "Contact name")
    ip = prompt(stdscr, "Their IP")
    if not name or not ip:
        return
    draw(stdscr, "Rat Mail", ["", "  Fetching %s's key from %s…" % (name, ip)], "")
    try:
        pub = urllib.request.urlopen("http://%s:%d/pubkey" % (ip, PORT), timeout=8).read()
    except Exception as e:
        info(stdscr, "Can't reach contact", "No answer from %s:%d\n%s\n\nIs their Rat Mail listener running and on the same WiFi?" % (ip, PORT, e))
        return
    if b"BEGIN PGP PUBLIC KEY" not in pub:
        info(stdscr, "No key", "They haven't generated a key yet."); return
    rc, out, err = gpg(["--import"], stdin=pub)
    keyid = ""
    for ln in (err or out).decode("utf-8", "replace").splitlines():
        if "key " in ln and ":" in ln:
            try:
                keyid = ln.split("key ", 1)[1].split(":")[0].strip()
            except Exception:
                pass
    if not keyid:
        _, colons, _ = gpg(["--import-options", "show-only", "--import", "--with-colons"], stdin=pub)
        for ln in colons.decode("utf-8", "replace").splitlines():
            if ln.startswith("fpr:"):
                keyid = ln.split(":")[9]; break
    c = load_contacts()
    c = [x for x in c if x.get("name") != name]
    c.append({"name": name, "ip": ip, "keyid": keyid})
    save_contacts(c)
    info(stdscr, "Contact added", "%s @ %s\nkey %s\n\nYou can now send them encrypted mail." % (name, ip, keyid))


def compose(stdscr):
    c = load_contacts()
    if not c:
        info(stdscr, "No contacts", "Add a contact first (by their IP)."); return
    i = menu(stdscr, "Send to…", [x["name"] + "  (" + x["ip"] + ")" for x in c])
    if i < 0:
        return
    to = c[i]
    body = prompt(stdscr, "Message")
    if not body:
        return
    rc, ct, err = gpg(["--armor", "--encrypt", "--trust-model", "always",
                       "-r", to["keyid"]], stdin=body.encode())
    if rc != 0 or b"BEGIN PGP MESSAGE" not in ct:
        info(stdscr, "Encrypt failed", err.decode("utf-8", "replace") or "no recipient key"); return
    payload = json.dumps({"from": myname(), "armored": ct.decode()}).encode()
    try:
        req = urllib.request.Request("http://%s:%d/msg" % (to["ip"], PORT),
                                     data=payload, headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=8).read()
        info(stdscr, "Sent", "Encrypted message delivered to %s." % to["name"])
    except Exception as e:
        info(stdscr, "Send failed", "Couldn't reach %s:%d\n%s" % (to["ip"], PORT, e))


def inbox(stdscr):
    while True:
        files = sorted(os.listdir(INBOX), reverse=True)
        files = [f for f in files if f.endswith(".asc")]
        if not files:
            info(stdscr, "Inbox", "No messages yet."); return
        labels = []
        for f in files:
            frm = "?"
            try:
                for ln in open(os.path.join(INBOX, f)):
                    if ln.startswith("X-From:"):
                        frm = ln.split(":", 1)[1].strip(); break
            except Exception:
                pass
            labels.append("%s  — %s" % (frm, f.split("_")[0]))
        i = menu(stdscr, "Inbox (%d)" % len(files), labels + ["(back)"])
        if i < 0 or i >= len(files):
            return
        path = os.path.join(INBOX, files[i])
        raw = open(path).read()
        arm = raw[raw.index("-----BEGIN"):] if "-----BEGIN" in raw else raw
        rc, pt, err = gpg(["--decrypt"], stdin=arm.encode())
        if rc == 0:
            frm = next((l.split(":",1)[1].strip() for l in raw.splitlines() if l.startswith("X-From:")), "?")
            info(stdscr, "From %s" % frm, pt.decode("utf-8", "replace"))
        else:
            info(stdscr, "Can't decrypt", err.decode("utf-8", "replace"))


def main(stdscr):
    curses.curs_set(0)
    try:
        curses.use_default_colors()
    except Exception:
        pass
    while True:
        unread = len([f for f in os.listdir(INBOX) if f.endswith(".asc")]) if os.path.isdir(INBOX) else 0
        has = bool(my_fpr())
        items = ["Inbox (%d)" % unread, "Compose", "Contacts", "My key / fingerprint",
                 ("Regenerate key" if has else "Generate key"), "Quit"]
        i = menu(stdscr, "RAT MAIL  — %s" % myname(), items)
        if i in (-1, 5):
            return
        if i == 0:
            inbox(stdscr)
        elif i == 1:
            if ensure_key(stdscr): compose(stdscr)
        elif i == 2:
            c = load_contacts()
            labels = [x["name"] + "  (" + x["ip"] + ")" for x in c] + ["+ add contact"]
            j = menu(stdscr, "Contacts", labels)
            if j == len(c):
                add_contact(stdscr)
            elif 0 <= j < len(c):
                if menu(stdscr, c[j]["name"], ["Keep", "Delete contact"]) == 1:
                    c.pop(j); save_contacts(c)
        elif i == 3:
            show_mykey(stdscr)
        elif i == 4:
            ensure_key(stdscr)


if __name__ == "__main__":
    try:
        curses.wrapper(main)
    except KeyboardInterrupt:
        pass
    except Exception as e:
        sys.stderr.write("ratmail: %r\n" % e)
        sys.exit(1)
