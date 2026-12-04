#!/bin/bash
# TR-NAME: Captive Portal
# TR-DESC: Serve a landing page to devices that join the rogue AP (redirects all web traffic to it).
# TR-TARGET: rogue-ap
# ----------------------------------------------------------------------------
# For auditing your OWN network / devices you are authorized to test.
# Starts a tiny web server on the rogue AP gateway and redirects clients to it.
# Stop it with: pkill -f tr-portal

ROGUE_IP="192.168.60.1"
PORT=80
WEBROOT="/tmp/tr-portal"
mkdir -p "$WEBROOT"

# The landing page. Edit this HTML to change what connected devices see.
cat > "$WEBROOT/index.html" <<'HTML'
<!doctype html><html><head><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Network Login</title><style>
body{font-family:system-ui,sans-serif;background:#0a0a0a;color:#eee;text-align:center;padding:40px}
h1{color:#ff4444}.box{max-width:340px;margin:0 auto;background:#161616;padding:24px;border-radius:10px;border:1px solid #333}
input{width:100%;padding:10px;margin:6px 0;background:#222;border:1px solid #444;color:#eee;border-radius:4px}
button{width:100%;padding:11px;background:#ff2222;border:none;color:#fff;border-radius:4px;font-size:1em;margin-top:8px}
small{color:#888}
</style></head><body>
<div class="box">
<h1>TUNNEL R.A.T.</h1>
<p>Authorized testing portal</p>
<small>This is a demonstration captive portal running on your own test AP.</small>
</div></body></html>
HTML

# Redirect the usual captive-portal probe URLs (and everything else) to our page
# by running a tiny Python server that 302s all requests to index.
cat > "$WEBROOT/tr-portal.py" <<PY
import http.server, socketserver
ROOT="$WEBROOT"; IP="$ROGUE_IP"
class H(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path in ("/","/index.html"):
            self.send_response(200); self.send_header("Content-Type","text/html"); self.end_headers()
            self.wfile.write(open(ROOT+"/index.html","rb").read())
        else:
            self.send_response(302); self.send_header("Location","http://%s/"%IP); self.end_headers()
    def log_message(self, *a): pass
socketserver.TCPServer.allow_reuse_address=True
with socketserver.TCPServer(("",$PORT),H) as s: s.serve_forever()
PY

echo "=== Captive Portal — $(date) ==="
pkill -f tr-portal 2>/dev/null
# Send DNS + web traffic from rogue clients to us (requires the rogue AP running)
nft add rule ip rogue_nat prerouting tcp dport 80 dnat to "$ROGUE_IP:$PORT" 2>/dev/null || true
python3 "$WEBROOT/tr-portal.py" >/tmp/tr-portal.log 2>&1 &
sleep 1
if pgrep -f tr-portal >/dev/null; then
  echo "Captive portal UP at http://$ROGUE_IP/"
  echo "Connected devices will be redirected to the landing page."
  echo "Edit the page: $WEBROOT/index.html"
  echo "Stop it:  pkill -f tr-portal"
else
  echo "Portal FAILED to start — check /tmp/tr-portal.log (is port 80 free?)"
  tail -3 /tmp/tr-portal.log 2>/dev/null
fi
