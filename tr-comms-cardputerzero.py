#!/usr/bin/env python3
"""
Tunnel R.A.T. // CardputerZero - Contacts + Comms vault.

Encrypted contacts at rest (AES-256-GCM, key via PBKDF2-HMAC-SHA256, same scheme
as the T-Pager vault) + end-to-end messaging (NaCl/Curve25519 box) between
Tunnel R.A.T. devices over the network (each device runs the dashboard's
/api/msg receiver).

Vault lives in  <INSTALL_DIR>/comms/contacts.vault
Inbox          <INSTALL_DIR>/comms/inbox.jsonl   (dashboard appends ciphertext)
Unlock state   /dev/shm/tr-vault-<uid>.key       (0600, cleared on reboot = re-lock)

Commands:
  init                 create the vault + your own message keypair
  unlock | lock        cache / clear the decrypted vault (re-locks on reboot)
  status | whoami      lock state; your public key to share
  add                  add a contact (name + their pubkey + host/IP)
  contacts             list contacts
  rm <name>            remove a contact
  send [name] [msg]    encrypt to a contact's key, POST to their device
  inbox                decrypt + show received messages
"""
import os, sys, json, base64, getpass, time, pathlib, urllib.request

INSTALL_DIR = pathlib.Path(os.environ.get("TR_HOME", "/opt/tunnel-rat"))
COMMS   = INSTALL_DIR / "comms"
VAULT   = COMMS / "contacts.vault"
INBOX   = COMMS / "inbox.jsonl"
KEYCACHE = pathlib.Path(f"/dev/shm/tr-vault-{os.getuid()}.key")
ITERS   = 120000
PORT    = os.environ.get("TR_PORT", "8080")
# share the dashboard's auto-generated key so local send/receive matches.
# (cross-device: set the same key on both, or we add per-contact keys later.)
_keyf = INSTALL_DIR / "config" / "remote_api.key"
try:
    API_KEY = (_keyf.read_text().strip() if _keyf.exists()
               else os.environ.get("TUNNEL_RAT_API_KEY", "tunnelrat-change-me"))
except Exception:
    API_KEY = os.environ.get("TUNNEL_RAT_API_KEY", "tunnelrat-change-me")

def b(x):  return base64.b64encode(x).decode()
def ub(s): return base64.b64decode(s)

# ---------------------------------------------------------------- crypto deps
try:
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from nacl.public import PrivateKey, PublicKey, Box
except Exception:
    sys.exit("comms deps missing - run: sudo /opt/tunnel-rat/venv/bin/pip "
             "install cryptography pynacl")

def _derive(passphrase, salt):
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt,
                     iterations=ITERS)
    return kdf.derive(passphrase.encode())

def vault_write(data, passphrase):
    salt, nonce = os.urandom(16), os.urandom(12)
    ct = AESGCM(_derive(passphrase, salt)).encrypt(
        nonce, json.dumps(data).encode(), None)
    COMMS.mkdir(parents=True, exist_ok=True)
    VAULT.write_bytes(salt + nonce + ct)
    os.chmod(VAULT, 0o600)

def vault_read(passphrase):
    raw = VAULT.read_bytes()
    salt, nonce, ct = raw[:16], raw[16:28], raw[28:]
    return json.loads(AESGCM(_derive(passphrase, salt)).decrypt(nonce, ct, None))

# ---------------------------------------------------------------- unlock state
def cache_write(data):
    KEYCACHE.write_text(json.dumps(data)); os.chmod(KEYCACHE, 0o600)

def cache_read():
    try: return json.loads(KEYCACHE.read_text())
    except Exception: return None

def need_unlocked():
    c = cache_read()
    if not c:
        sys.exit("vault is locked - run:  comms unlock")
    return c

# ---------------------------------------------------------------- commands
def cmd_init(_):
    if VAULT.exists() and input("vault exists - overwrite? (yes/no) ") != "yes":
        return
    p1 = getpass.getpass("new passphrase: ")
    if len(p1) < 6:
        sys.exit("passphrase too short (min 6)")
    if p1 != getpass.getpass("confirm: "):
        sys.exit("passphrases don't match")
    priv = PrivateKey.generate()
    data = {"own": {"pub": b(bytes(priv.public_key)), "priv": b(bytes(priv))},
            "contacts": []}
    vault_write(data, p1)
    KEYCACHE.unlink(missing_ok=True)
    print("vault created. your public key (share it):\n  " + data["own"]["pub"])

def cmd_unlock(_):
    data = vault_read(getpass.getpass("passphrase: "))
    cache_write(data)
    print("unlocked. (re-locks on reboot, or: comms lock)")

def cmd_lock(_):
    KEYCACHE.unlink(missing_ok=True)
    print("locked.")

def cmd_status(_):
    c = cache_read()
    print("vault: " + ("UNLOCKED" if c else "locked"))
    if c:
        print("your public key:\n  " + c["own"]["pub"])
        print(f"contacts: {len(c['contacts'])}   inbox: "
              f"{sum(1 for _ in open(INBOX)) if INBOX.exists() else 0} msgs")

def cmd_add(_):
    p = getpass.getpass("passphrase: ")
    data = vault_read(p)
    name = input("contact name: ").strip()
    pub  = input("their public key (base64): ").strip()
    host = input("their host/IP [blank=none]: ").strip()
    try: PublicKey(ub(pub))
    except Exception: sys.exit("that isn't a valid public key")
    data["contacts"] = [c for c in data["contacts"] if c["name"] != name]
    data["contacts"].append({"name": name, "pub": pub, "host": host})
    vault_write(data, p); cache_write(data)
    print(f"added {name}.")

def cmd_contacts(_):
    c = need_unlocked()
    if not c["contacts"]:
        print("no contacts yet (comms add)"); return
    for k in c["contacts"]:
        print(f"  {k['name']:<16} {k.get('host','') or '-':<15} {k['pub'][:16]}...")

def cmd_rm(args):
    name = args[0] if args else input("remove which contact? ").strip()
    p = getpass.getpass("passphrase: ")
    data = vault_read(p)
    n0 = len(data["contacts"])
    data["contacts"] = [c for c in data["contacts"] if c["name"] != name]
    vault_write(data, p); cache_write(data)
    print("removed." if len(data["contacts"]) < n0 else "no such contact.")

def cmd_send(args):
    c = need_unlocked()
    name = args[0] if args else input("send to (contact name): ").strip()
    con = next((k for k in c["contacts"] if k["name"] == name), None)
    if not con: sys.exit("no such contact")
    if not con.get("host"): sys.exit(f"{name} has no host/IP set")
    msg = " ".join(args[1:]) if len(args) > 1 else input("message: ")
    box = Box(PrivateKey(ub(c["own"]["priv"])), PublicKey(ub(con["pub"])))
    enc = box.encrypt(msg.encode())
    body = json.dumps({"from": c["own"]["pub"], "nonce": b(enc.nonce),
                       "cipher": b(enc.ciphertext), "ts": int(time.time())}).encode()
    url = f"http://{con['host']}:{PORT}/api/msg"
    req = urllib.request.Request(url, data=body, method="POST",
            headers={"Content-Type": "application/json", "X-API-Key": API_KEY})
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            print(f"sent to {name} ({r.status})")
    except Exception as e:
        sys.exit(f"send failed: {e}")

def cmd_inbox(_):
    c = need_unlocked()
    if not INBOX.exists():
        print("inbox empty"); return
    priv = PrivateKey(ub(c["own"]["priv"]))
    by_pub = {k["pub"]: k["name"] for k in c["contacts"]}
    shown = 0
    for line in open(INBOX):
        try:
            m = json.loads(line)
            box = Box(priv, PublicKey(ub(m["from"])))
            txt = box.decrypt(ub(m["cipher"]), ub(m["nonce"])).decode()
            who = by_pub.get(m["from"], m["from"][:12] + "..")
            t = time.strftime("%m-%d %H:%M", time.localtime(m.get("ts", 0)))
            print(f"[{t}] {who}: {txt}"); shown += 1
        except Exception:
            continue
    if not shown:
        print("no messages you can decrypt (none addressed to this key yet)")

CMDS = {"init": cmd_init, "unlock": cmd_unlock, "lock": cmd_lock,
        "status": cmd_status, "whoami": cmd_status, "add": cmd_add,
        "contacts": cmd_contacts, "rm": cmd_rm, "send": cmd_send,
        "inbox": cmd_inbox}

if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    fn = CMDS.get(cmd)
    if not fn:
        sys.exit(f"unknown command '{cmd}'. one of: {', '.join(CMDS)}")
    try:
        fn(sys.argv[2:])
    except KeyboardInterrupt:
        print()
    except SystemExit:
        raise
    except Exception as e:
        sys.exit(f"error: {e}")
