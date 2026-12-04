#!/usr/bin/env python3
"""
Tunnel R.A.T. - Rat Mail listener (CardputerZero)
Tiny HTTP service so other Tunnel R.A.T. devices can:
  GET  /pubkey  -> this device's PGP public key (for auto key-exchange)
  GET  /ping    -> pong + this device's mail name
  POST /msg     -> {"from":name,"armored":PGP MESSAGE}  (stored in the inbox)
Runs as tunnel-rat-ratmail.service on port 8765. Messages are already PGP
ciphertext on the wire; only the holder of the private key can read them.
"""
import os, json, time, subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

GNUPGHOME = os.environ.get("TR_GNUPGHOME", "/opt/tunnel-rat/pgp/gnupg")
INBOX = os.environ.get("TR_MAIL_INBOX", "/opt/tunnel-rat/comms/inbox")
NAMEF = os.environ.get("TR_MAIL_NAME", "/opt/tunnel-rat/comms/myname")
PORT = int(os.environ.get("TR_MAIL_PORT", "8765"))
os.makedirs(INBOX, exist_ok=True)


def _env():
    return dict(os.environ, GNUPGHOME=GNUPGHOME)


def my_name():
    try:
        return open(NAMEF).read().strip()[:40] or "TunnelRat"
    except Exception:
        return "TunnelRat"


def my_pub():
    try:
        ids = subprocess.run(["gpg", "--list-secret-keys", "--with-colons"],
                             env=_env(), capture_output=True, text=True).stdout
        fpr = ""
        for ln in ids.splitlines():
            if ln.startswith("fpr:"):
                fpr = ln.split(":")[9]; break
        if not fpr:
            return b""
        return subprocess.run(["gpg", "--armor", "--export", fpr],
                              env=_env(), capture_output=True).stdout
    except Exception:
        return b""


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="text/plain"):
        if isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except Exception:
            pass

    def do_GET(self):
        if self.path == "/ping":
            self._send(200, "pong " + my_name())
        elif self.path == "/pubkey":
            self._send(200, my_pub() or b"(no key generated yet)")
        else:
            self._send(404, "no")

    def do_POST(self):
        if self.path != "/msg":
            return self._send(404, "no")
        try:
            n = int(self.headers.get("Content-Length", "0"))
            d = json.loads(self.rfile.read(n) or b"{}")
            frm = str(d.get("from", "?"))[:40]
            arm = d.get("armored", "")
            if "BEGIN PGP MESSAGE" not in arm:
                return self._send(400, "not a PGP message")
            ts = time.strftime("%Y%m%d-%H%M%S")
            safe = "".join(c for c in frm if c.isalnum()) or "x"
            fn = os.path.join(INBOX, f"{ts}_{safe}.asc")
            with open(fn, "w") as f:
                f.write("X-From: %s\nX-Time: %s\n%s" % (frm, ts, arm))
            self._send(200, "ok")
        except Exception as e:
            self._send(500, str(e))


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()
