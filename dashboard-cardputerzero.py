#!/usr/bin/env python3
# =============================================================================
#  TUNNEL R.A.T. — Dashboard  ·  CardputerZero Edition
#  Matched half of the install + dashboard restore pair.
#  Five sections (Offensive / Defensive / Bluetooth / SDR / Wardriving) + CLI +
#  Live Feeds + Files + WiFi + Pineapple + Themes + remote-sensor API.
#
#  Theming: RED by default (matches the NanoPi dashboard), with a live Themes
#  tab that recolors the UI instantly, persists the choice, and switches the
#  Cardputer's LCD splash/wallpaper to match (via set-theme-cardputerzero.sh).
#
#  This is a CONTROL SURFACE: it launches already-installed tools and the
#  feature scripts pulled from your Tunnel-R.A.T. repo. Authorized testing only.
# =============================================================================
import os, json, shlex, subprocess, time, secrets
from pathlib import Path
from functools import wraps
from flask import (Flask, request, session, redirect, url_for, Response,
                   jsonify, render_template_string, abort, send_file)

try:
    import psutil
except Exception:
    psutil = None

# -----------------------------------------------------------------------------
#  Config
# -----------------------------------------------------------------------------
DEVICE       = os.environ.get("TR_DEVICE", "cardputerzero")
INSTALL_DIR  = Path(os.environ.get("TR_INSTALL_DIR", "/opt/tunnel-rat"))
PORT         = int(os.environ.get("TR_PORT", "8080"))
SCRIPTS_DIR  = INSTALL_DIR / "scripts"
CAPTURES_DIR = INSTALL_DIR / "captures"
LOG_DIR      = INSTALL_DIR / "logs"
THEMES_DIR   = INSTALL_DIR / "web" / "themes"
CONFIG_DIR   = INSTALL_DIR / "config"
COMMS_DIR    = INSTALL_DIR / "comms"
MEDIA_DIR    = INSTALL_DIR / "media"
MEDIA_WRAP   = INSTALL_DIR / "tr-media.sh"   # drops root->user so audio hits PipeWire
NFC_CLI      = INSTALL_DIR / f"tr-nfc-{DEVICE}.py"
IR_CLI       = INSTALL_DIR / f"tr-ir-{DEVICE}.py"
VENV_PY      = INSTALL_DIR / "venv" / "bin" / "python"
AP_IFACE     = os.environ.get("TR_AP_IFACE", "wlan0")
UPLINK_IFACE = os.environ.get("TR_UPLINK_IFACE", "wlan1")

ADMIN_USER   = os.environ.get("TR_USER", "admin")
ADMIN_PASS   = os.environ.get("TR_PASS", "changeme")          # CHANGE THIS

for d in (CAPTURES_DIR, LOG_DIR, CONFIG_DIR, THEMES_DIR):
    try: d.mkdir(parents=True, exist_ok=True)
    except Exception: pass

_key_file = CONFIG_DIR / "remote_api.key"
try:
    REMOTE_API_KEY = _key_file.read_text().strip() if _key_file.exists() \
        else (_key_file.write_text(secrets.token_hex(16)) or _key_file.read_text().strip())
except Exception:
    REMOTE_API_KEY = os.environ.get("TR_REMOTE_API_KEY", "changeme-remote-key")

# -----------------------------------------------------------------------------
#  Themes.  'art': True => has an LCD splash/wallpaper set shipped by the
#  installer; web-only themes recolor the browser UI but leave the LCD on the
#  nearest art theme.
# -----------------------------------------------------------------------------
THEMES = {
    "red":   dict(label="Red (default)", bg="#0a0506", fg="#ff2a2a", dim="#7a1a1a",
                  card="#140809", line="#2a1012", acc="#ff3b3b", art=True),
    "green": dict(label="Green",         bg="#0a0d0b", fg="#37e27a", dim="#1f7a46",
                  card="#0f160f", line="#1c2a1c", acc="#2bbf6a", art=True),
    "amber": dict(label="Amber",         bg="#0d0a04", fg="#ffb000", dim="#7a5410",
                  card="#15110a", line="#2a2110", acc="#ffc63b", art=False),
    "ice":   dict(label="Ice",           bg="#05090d", fg="#38b6ff", dim="#164a6a",
                  card="#0a1016", line="#12202a", acc="#3bc6ff", art=False),
    "mono":  dict(label="Mono",          bg="#0a0a0a", fg="#cfcfcf", dim="#555555",
                  card="#141414", line="#262626", acc="#e0e0e0", art=False),
}
THEME_FILE = CONFIG_DIR / "theme"

def active_theme():
    try:
        t = THEME_FILE.read_text().strip()
        if t in THEMES: return t
    except Exception:
        pass
    return "red"

def set_active_theme(name):
    THEME_FILE.write_text(name)
    # best-effort: switch the LCD splash/wallpaper to match
    script = SCRIPTS_DIR / "set-theme-cardputerzero.sh"
    if script.exists():
        try:
            subprocess.Popen([str(script), name],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            pass

def art_theme_for(name):
    """Which theme's emblem/art to use (web-only themes fall back)."""
    return name if THEMES.get(name, {}).get("art") else "red"

app = Flask(__name__)
app.secret_key = secrets.token_hex(32)

# -----------------------------------------------------------------------------
#  Command model (unchanged across themes)
# -----------------------------------------------------------------------------
def repo_script(name, *args):
    return {"type": "script", "name": name, "argv": [str(SCRIPTS_DIR / name), *args]}
def cmd(*argv): return {"type": "cmd", "argv": list(argv)}
def svc(action, unit): return {"type": "cmd", "argv": ["systemctl", action, unit]}
def media(*a): return {"type": "cmd", "argv": [str(MEDIA_WRAP), *a]}
def nfc(sub):  return {"type": "cmd", "argv": [str(VENV_PY), str(NFC_CLI), sub]}
def ir(sub):   return {"type": "cmd", "argv": [str(VENV_PY), str(IR_CLI), sub]}

SECTIONS = {
    "Offensive": [
        ("Network recon (nmap -sn AP subnet)", cmd("nmap", "-sn", "-T3",
            "--max-parallelism", "24", "--max-retries", "1", "192.168.50.0/24")),
        ("Service scan (nmap -sV, 1 host)",    {"type": "prompt",
            "template": ["nmap", "-sV", "-T2", "-F", "--version-intensity", "2",
                         "--max-parallelism", "16", "--max-retries", "1",
                         "--host-timeout", "90s", "{target}"], "fields": ["target"]}),
        ("Bettercap (recon caplet)",           cmd("bettercap", "-iface", AP_IFACE,
                                                   "-caplet", str(INSTALL_DIR / "caplets" / "recon.cap"))),
        ("ARP table",                          cmd("arp", "-a")),
        ("— your feature scripts —",           None),
        ("port-terminator (repo)",             repo_script("port-terminator.sh")),
        ("stream-killer (repo)",               repo_script("stream-killer.sh")),
        ("isolate-regex (repo)",               repo_script("isolate-regex.sh")),
    ],
    "Defensive": [
        ("Suricata: start",   svc("start", "suricata")),
        ("Suricata: stop",    svc("stop",  "suricata")),
        ("Suricata: status",  cmd("systemctl", "--no-pager", "status", "suricata")),
        ("Zeek: start",       svc("start", "zeek")),
        ("Zeek: stop",        svc("stop",  "zeek")),
        ("ClamAV quick scan (home)", cmd("clamscan", "-r", "--bell", "-i",
                                         os.path.expanduser("~"))),
        ("fail2ban status",   cmd("fail2ban-client", "status")),
    ],
    "Bluetooth": [
        ("BT adapter info",    cmd("hciconfig", "-a")),
        ("LE scan (10s)",      cmd("timeout", "10", "bluetoothctl", "--", "scan", "on")),
        ("Paired devices",     cmd("bluetoothctl", "devices")),
    ],
    "SDR": [
        ("RTL-SDR: probe dongle", cmd("rtl_test", "-t")),
        ("ADS-B: start dump1090",  svc("start", "dump1090-fa")),
        ("ADS-B: stop dump1090",   svc("stop",  "dump1090-fa")),
        ("HackRF: info (H4M)",     cmd("hackrf_info")),
    ],
    "Wardriving": [
        ("Kismet: start",   svc("start", "kismet")),
        ("Kismet: stop",    svc("stop",  "kismet")),
        ("GPS: sample (5s)", cmd("timeout", "5", "gpspipe", "-w", "-n", "10")),
        ("WiFi scan (iw)",  cmd("iw", "dev", UPLINK_IFACE, "scan")),
        ("airodump start (monitor)", {"type": "prompt",
            "template": ["airodump-ng", "{iface}"], "fields": ["iface"]}),
    ],
    "System": [
        ("Self-test (all tools)", cmd(str(INSTALL_DIR / f"tr-selftest-{DEVICE}.sh"))),
        ("Memory / swap",         cmd("free", "-h")),
        ("Dashboard service",     cmd("systemctl", "--no-pager", "status",
                                      "tunnel-rat-dashboard")),
        ("Uptime / load",         cmd("uptime")),
    ],
    "Comms": [
        ("Inbox message count", cmd("sh", "-c",
            f"wc -l < {COMMS_DIR / 'inbox.jsonl'} 2>/dev/null || echo 0")),
        ("Comms help", cmd("sh", "-c",
            "echo 'Encrypted messages: unlock + read/send from the LCD Comms "
            "menu. The dashboard only receives ciphertext; it never sees text.'")),
    ],
    "Voice": [
        ("Voice clips received", cmd("sh", "-c",
            f"wc -l < {COMMS_DIR / 'voice-inbox.jsonl'} 2>/dev/null || echo 0")),
        ("Voice help", cmd("sh", "-c",
            "echo 'Push-to-talk: record+send and playback live on the LCD Voice "
            "menu (needs the vault unlocked). Clips are <=10s Opus, NaCl-encrypted; "
            "the dashboard only stores the opaque blob.'")),
    ],
    "NFC": [
        ("Reader status",    nfc("info")),
        ("Read a tag (15s)", nfc("poll")),
        ("NFC help", cmd("sh", "-c",
            "echo 'Tag read/write + tap-to-exchange-contact via the CC1101 & NFC "
            "cap (ST25R3916). Share-my-contact and grab-from-tag live on the LCD "
            "NFC menu (they use your unlocked vault).'")),
    ],
    "IR": [
        ("IR devices",       ir("info")),
        ("Saved captures",   ir("list")),
        ("Learn a button (10s)", {"type": "prompt",
            "template": [str(VENV_PY), str(IR_CLI), "learn", "{name}"], "fields": ["name"]}),
        ("Send a button", {"type": "prompt",
            "template": [str(VENV_PY), str(IR_CLI), "send", "{name}"], "fields": ["name"]}),
        ("Send IR message", {"type": "prompt",
            "template": [str(VENV_PY), str(IR_CLI), "msg", "{text}"], "fields": ["text"]}),
    ],
    "Cap RF": [
        ("Cap apps installed", cmd("sh", "-c",
            "for b in /usr/share/APPLaunch/bin/M5CardputerZero-Cap-CC1101-NFC "
            "/usr/share/APPLaunch/bin/M5CardputerZero-Cap-CC1101-SubG-Chat "
            "/usr/share/Cap-LoRa-1262/bin/Cap-LoRa-1262 "
            "/usr/share/APPLaunch/bin/M5CardputerZero-Cap-LoRa-1262-GPS; do "
            "[ -x \"$b\" ] && echo \"OK  $(basename $b)\" || echo \"--  $(basename $b)\"; done")),
        ("Cap RF help", cmd("sh", "-c",
            "echo 'NFC / Sub-GHz / LoRa / GPS run as full-screen apps on the LCD "
            "(Cap RF menus), driving the M5 cap with its real pins. Attach the cap "
            "first. These are interactive LCD apps and cannot run from the web.'")),
    ],
}

CLI_WHITELIST = {
    "nmap","arp","ip","iw","iwconfig","ifconfig","ping","tcpdump","bettercap",
    "kismet","airodump-ng","aircrack-ng","hcxdumptool","gpspipe","rtl_test",
    "rtl_power","hackrf_info","bluetoothctl","hciconfig","systemctl","journalctl",
    "cat","ls","df","free","uptime","dmesg","iptables","clamscan","fail2ban-client",
    "theHarvester","dnsrecon","whois","host","dig","ps","top","who","uname",
}

# -----------------------------------------------------------------------------
#  Auth / exec
# -----------------------------------------------------------------------------
def login_required(f):
    @wraps(f)
    def w(*a, **k):
        if not session.get("auth"): return redirect(url_for("login"))
        return f(*a, **k)
    return w

def require_api_key():
    key = request.headers.get("X-API-Key") or request.args.get("key", "")
    if not secrets.compare_digest(key, REMOTE_API_KEY): abort(401)

def run_capture(argv, timeout=120):
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return (p.stdout or "") + (p.stderr or "") or "(no output)"
    except subprocess.TimeoutExpired: return f"[timed out after {timeout}s]"
    except FileNotFoundError:        return f"[not installed / not found: {argv[0]}]"
    except Exception as e:           return f"[error: {e}]"

# -----------------------------------------------------------------------------
#  UI
# -----------------------------------------------------------------------------
PAGE = r"""
<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Tunnel R.A.T. — {{device}}</title>
<style>
  :root{
    --bg:{{th.bg}}; --fg:{{th.fg}}; --dim:{{th.dim}}; --acc:{{th.acc}};
    --card:{{th.card}}; --line:{{th.line}};
  }
  *{box-sizing:border-box}
  body{margin:0;background:var(--bg);color:var(--fg);
       font:14px/1.4 ui-monospace,Menlo,Consolas,monospace;min-height:100vh}
  /* faint emblem watermark, like the NanoPi dashboard */
  body::before{content:"";position:fixed;inset:0;z-index:-1;opacity:.06;
    background:center/46% no-repeat url("/theme-asset/emblem");filter:saturate(1.2)}
  header{padding:10px 14px;border-bottom:1px solid var(--line);display:flex;gap:12px;align-items:center;flex-wrap:wrap}
  header b{color:var(--acc);letter-spacing:2px}
  .pill{border:1px solid var(--dim);border-radius:10px;padding:2px 8px;color:var(--dim);font-size:12px}
  nav{display:flex;flex-wrap:wrap;gap:6px;padding:8px 14px;border-bottom:1px solid var(--line)}
  nav button{background:var(--card);color:var(--fg);border:1px solid var(--line);padding:6px 10px;border-radius:8px;cursor:pointer}
  nav button.active{border-color:var(--acc);color:var(--acc)}
  main{padding:12px 14px}
  .tab{display:none}.tab.active{display:block}
  .grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:8px}
  .act{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:8px}
  .act button{width:100%;background:transparent;color:var(--fg);border:1px solid var(--dim);border-radius:6px;padding:8px;cursor:pointer;text-align:left}
  .act button:hover{border-color:var(--acc);color:var(--acc)}
  .hdr{color:var(--dim);margin:6px 0;font-size:12px;text-transform:uppercase;letter-spacing:1px}
  pre{background:rgba(0,0,0,.55);border:1px solid var(--line);border-radius:8px;padding:10px;max-height:46vh;overflow:auto;white-space:pre-wrap}
  input,select{background:rgba(0,0,0,.5);color:var(--fg);border:1px solid var(--dim);border-radius:6px;padding:7px}
  .row{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:8px}
  .btn{background:var(--card);color:var(--fg);border:1px solid var(--dim);border-radius:6px;padding:7px 12px;cursor:pointer}
  .btn:hover{border-color:var(--acc);color:var(--acc)}
  a{color:var(--acc)}
  /* Themes swatches */
  .themes{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:10px}
  .sw{border:1px solid var(--line);border-radius:10px;padding:10px;cursor:pointer}
  .sw.cur{border-color:var(--acc)}
  .sw .dots{display:flex;gap:6px;margin-bottom:8px}
  .sw .dot{width:16px;height:16px;border-radius:50%}
  @media (max-width:520px){.grid{grid-template-columns:1fr 1fr}}
</style></head>
<body>
<header>
  <b>TUNNEL&nbsp;R.A.T.</b>
  <span class="pill">CardputerZero</span>
  <span class="pill" id="stat">loading…</span>
  <span class="pill" id="themepill">theme: {{active}}</span>
  <label class="pill" style="cursor:pointer;margin-left:auto"><input type="checkbox" id="confirmchk" checked style="vertical-align:middle"> confirm commands</label>
  <button class="btn" id="startstack" onclick="startStack()" title="Start the Tunnel R.A.T. stack (WiFi AP + DHCP + dashboard)" style="border-color:#44cc44;color:#66dd66;font-weight:bold">&#9654; START&nbsp;AP</button>
  <button class="btn" id="stopall" onclick="stopAll()" title="Stop ALL Tunnel R.A.T. activity and return to Gh0st OS" style="border-color:#ff4444;color:#ff6666;font-weight:bold">&#9632; STOP&nbsp;ALL</button>
  <span><a href="{{url_for('logout')}}">logout</a></span>
</header>
<nav id="nav"></nav>
<main>
  {% for name in sections %}
  <section class="tab" data-tab="{{name}}">
    <div class="grid">
    {% for label, action in sections[name] %}
      {% if action is none %}
        <div class="hdr" style="grid-column:1/-1">{{label}}</div>
      {% elif action.type == 'prompt' %}
        <div class="act">
          <div style="margin-bottom:6px">{{label}}</div>
          {% for fld in action.fields %}<input placeholder="{{fld}}" data-field="{{fld}}" style="width:100%;margin-bottom:6px">{% endfor %}
          <button onclick="runPrompt(this,'{{name}}',{{loop.index0}})">run</button>
        </div>
      {% else %}
        <div class="act"><button onclick="runAction('{{name}}',{{loop.index0}})">{{label}}</button></div>
      {% endif %}
    {% endfor %}
    </div>
  </section>
  {% endfor %}

  <section class="tab" data-tab="Themes">
    <div class="hdr">pick a theme — recolors the UI instantly, and switches the Cardputer's LCD splash/wallpaper to match (red &amp; green have LCD art; others recolor the web UI only)</div>
    <div class="themes" id="themes"></div>
  </section>

  <section class="tab" data-tab="CLI">
    <div class="row">
      <input id="cli" placeholder="e.g. nmap -sn 192.168.50.0/24" style="flex:1" onkeydown="if(event.key=='Enter')cli()">
      <button class="btn" onclick="cli()">run</button>
    </div>
    <div class="hdr">whitelisted binaries only · one command per run</div>
  </section>

  <section class="tab" data-tab="Live Feeds">
    <div class="row"><select id="feedsel"></select>
      <button class="btn" onclick="startFeed()">tail</button>
      <button class="btn" onclick="stopFeed()">stop</button></div>
  </section>

  <section class="tab" data-tab="Files"><div class="hdr">captures/</div><div id="files"></div></section>

  <section class="tab" data-tab="WiFi">
    <div class="row">
      <button class="btn" onclick="wifiScan()">scan networks ({{uplink}})</button>
      <button class="btn" onclick="wifiStatus()">status</button>
    </div>
    <div id="wifilist" class="grid"></div>
    <div class="hdr">manual join</div>
    <div class="row">
      <input id="ssid" placeholder="SSID"><input id="wpass" placeholder="password" type="password">
      <button class="btn" onclick="wifiJoin()">join</button>
    </div>
  </section>

  <section class="tab" data-tab="SDR Live">
    <div class="hdr">RTL-SDR dongle on the uplink USB</div>
    <div class="row">
      <button class="btn" onclick="sdrDo('test','GET')">rtl test</button>
      <button class="btn" onclick="sdrDo('adsb','POST')">ADS-B start</button>
      <button class="btn" onclick="sdrFM()">FM listen</button>
      <button class="btn" onclick="sdrDo('stop','POST')">stop</button>
    </div>
    <div class="row">
      <input id="swlo" value="430" style="width:90px"> MHz to
      <input id="swhi" value="440" style="width:90px"> MHz
      <button class="btn" onclick="sdrSweep()">power sweep</button>
    </div>
  </section>

  <section class="tab" data-tab="PGP">
    <div class="hdr">local, offline crypto - keys and text never leave this page</div>
    <div class="act" style="max-width:640px">
      <div style="color:var(--acc);margin:4px 0">1 &middot; generate key pair</div>
      <input id="pgp-name" placeholder="Name" style="width:100%;margin-bottom:5px">
      <input id="pgp-email" placeholder="Email" style="width:100%;margin-bottom:5px">
      <select id="pgp-type" style="width:100%;margin-bottom:5px">
        <option value="ecc">ECC (Curve25519) - fast</option>
        <option value="rsa4096">RSA 4096 - slower, broader support</option>
      </select>
      <input id="pgp-pass" type="password" placeholder="Passphrase (protects private key)" style="width:100%;margin-bottom:6px">
      <button class="btn" onclick="pgpGenerate()">generate</button>
      <div id="pgp-genstatus" style="font-size:12px;color:var(--dim);margin-top:6px"></div>
      <div style="color:var(--acc);margin:12px 0 4px">2 &middot; keys</div>
      <label style="font-size:11px;color:var(--dim)">public key (share this)</label>
      <textarea id="pgp-pub" style="width:100%;height:84px;margin-bottom:6px" placeholder="public key, or paste a recipient's"></textarea>
      <label style="font-size:11px;color:var(--dim)">private key (keep secret)</label>
      <textarea id="pgp-priv" style="width:100%;height:84px" placeholder="your private key"></textarea>
      <div style="color:var(--acc);margin:12px 0 4px">3 &middot; encrypt / decrypt</div>
      <textarea id="pgp-text" style="width:100%;height:90px" placeholder="Plaintext to encrypt, or PGP message to decrypt"></textarea>
      <div class="row" style="margin-top:6px">
        <button class="btn" onclick="pgpEncrypt()">encrypt</button>
        <button class="btn" onclick="pgpDecrypt()">decrypt</button>
      </div>
      <div id="pgp-status" style="font-size:12px;color:var(--dim);margin:6px 0"></div>
      <textarea id="pgp-out" style="width:100%;height:100px" placeholder="result" readonly></textarea>
    </div>
  </section>

  <section class="tab" data-tab="Pineapple">
    <div class="hdr">WiFi Pineapple Pager recon uploads land here</div>
    <div class="act"><button onclick="runRaw('pineapple_log')">show latest recon log</button></div>
  </section>

  <pre id="out">ready.</pre>
</main>
<script>
const SECTIONS={{sections_json|safe}};
const THEMES={{themes_json|safe}};
let ACTIVE="{{active}}";
const TABS=Object.keys(SECTIONS).concat(["WiFi","SDR Live","PGP","Themes","CLI","Live Feeds","Files","Pineapple"]);
const nav=document.getElementById('nav'), out=document.getElementById('out');
TABS.forEach((t,i)=>{const b=document.createElement('button');b.textContent=t;b.onclick=()=>show(t,b);nav.appendChild(b);if(i==0){b.classList.add('active');show(t,b);}});
function show(t,btn){document.querySelectorAll('.tab').forEach(s=>s.classList.toggle('active',s.dataset.tab===t));
  document.querySelectorAll('nav button').forEach(b=>b.classList.remove('active'));btn.classList.add('active');
  if(t==='Files')loadFiles(); if(t==='Live Feeds')loadFeeds(); if(t==='Themes')renderThemes(); if(t==='PGP')pgpEnsureLib();}
function P(o){out.textContent=typeof o==='string'?o:JSON.stringify(o,null,2);}
function needConfirm(){const c=document.getElementById('confirmchk');return c?c.checked:false;}
async function runAction(sec,idx){if(needConfirm()&&!confirm('Run: '+SECTIONS[sec][idx][0]+' ?'))return;P('running…');const r=await fetch('/api/action',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({section:sec,index:idx})});P(await r.text());}
async function runPrompt(btn,sec,idx){const card=btn.closest('.act');const fields={};card.querySelectorAll('[data-field]').forEach(i=>fields[i.dataset.field]=i.value);if(needConfirm()&&!confirm('Run: '+SECTIONS[sec][idx][0]+' ?'))return;P('running…');const r=await fetch('/api/action',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({section:sec,index:idx,fields})});P(await r.text());}
async function cli(){const v=document.getElementById('cli').value;if(!v)return;if(needConfirm()&&!confirm('Run: '+v+' ?'))return;P('running…');const r=await fetch('/api/cli',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({cmd:v})});P(await r.text());}
async function runRaw(name){P('…');const r=await fetch('/api/raw/'+name);P(await r.text());}
async function wifiJoin(){const ssid=document.getElementById('ssid').value,psk=document.getElementById('wpass').value;P('joining…');const r=await fetch('/api/wifi/join',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({ssid,psk})});P(await r.text());}
async function loadFiles(){const r=await fetch('/api/files');const j=await r.json();document.getElementById('files').innerHTML=j.map(f=>`<div>• <a href="/api/file?path=${encodeURIComponent(f.path)}">${f.path}</a> <span style="color:var(--dim)">${f.size}b</span></div>`).join('')||'(no captures yet)';}
let es=null;
async function loadFeeds(){const r=await fetch('/api/feeds');const j=await r.json();const s=document.getElementById('feedsel');s.innerHTML=j.map(f=>`<option value="${f.id}">${f.label}</option>`).join('');}
function startFeed(){const id=document.getElementById('feedsel').value;if(!id)return;if(es)es.close();out.textContent='';es=new EventSource('/api/stream?id='+id);es.onmessage=e=>{out.textContent+=e.data+"\n";out.scrollTop=out.scrollHeight;};}
function stopFeed(){if(es){es.close();es=null;P('feed stopped.');}}
function applyTheme(t){const v=THEMES[t];if(!v)return;const r=document.documentElement.style;
  r.setProperty('--bg',v.bg);r.setProperty('--fg',v.fg);r.setProperty('--dim',v.dim);
  r.setProperty('--acc',v.acc);r.setProperty('--card',v.card);r.setProperty('--line',v.line);
  document.getElementById('themepill').textContent='theme: '+t;ACTIVE=t;}
function renderThemes(){const box=document.getElementById('themes');box.innerHTML='';
  Object.keys(THEMES).forEach(t=>{const v=THEMES[t];const d=document.createElement('div');
    d.className='sw'+(t===ACTIVE?' cur':'');
    d.innerHTML=`<div class="dots"><span class="dot" style="background:${v.fg}"></span>
      <span class="dot" style="background:${v.acc}"></span>
      <span class="dot" style="background:${v.dim}"></span>
      <span class="dot" style="background:${v.card};border:1px solid ${v.line}"></span></div>
      <b style="color:${v.fg}">${v.label}</b> ${v.art?'<span style="color:var(--dim)">· LCD art</span>':''}`;
    d.onclick=()=>setTheme(t);box.appendChild(d);});}
async function setTheme(t){applyTheme(t);renderThemes();
  // refresh watermark + persist + switch LCD
  document.body.style.setProperty('--_x',Math.random());  // nudge repaint
  await fetch('/api/theme',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name:t})});
  // reload emblem watermark for themes that have their own art
  const css="center/46% no-repeat url('/theme-asset/emblem?t="+Date.now()+"')";
  document.body.style.setProperty('background','');}

// ---- WiFi (scan / connect / forget / status) ----
function escH(x){return (x||'').replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));}
let WIFINETS=[];
async function wifiScan(){P('scanning…');const r=await fetch('/api/wifi/scan');WIFINETS=await r.json();
  document.getElementById('wifilist').innerHTML=WIFINETS.map((n,i)=>`<div class="act"><button onclick="wifiConnect(${i})">${n.active?'● ':''}${escH(n.ssid)} <span style="color:var(--dim)">${n.sig}% · ${escH(n.sec||'open')}</span></button></div>`).join('')||'<div class="hdr">no networks</div>';
  P('click a network to join, or use manual join below');}
async function wifiConnect(i){const n=WIFINETS[i];let psk='';const secured=n.sec&&n.sec!=='open'&&n.sec!=='--';
  if(secured){psk=prompt('Password for '+n.ssid);if(psk===null)return;}
  P('connecting to '+n.ssid+'…');const r=await fetch('/api/wifi/connect',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({ssid:n.ssid,psk})});P(await r.text());}
async function wifiStatus(){P('…');const r=await fetch('/api/wifi/status');P(await r.json());}
// ---- SDR ----
async function sdrDo(a,m){P('…');const r=await fetch('/api/sdr/'+a,{method:m,headers:{'Content-Type':'application/json'}});P(await r.text());}
async function sdrSweep(){const lo=document.getElementById('swlo').value,hi=document.getElementById('swhi').value;P('sweeping '+lo+'-'+hi+' MHz (14s)…');const r=await fetch('/api/sdr/sweep',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({lo,hi})});P(await r.text());}
async function sdrFM(){const f=prompt('FM frequency MHz','100.1');if(!f)return;P('tuning '+f+'…');const r=await fetch('/api/sdr/fm',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({freq:f})});P(await r.text());}
// ---- PGP (local, offline; openpgp.js served from the device) ----
let _pgpLoaded=false,_pgpLoading=false;
function pgpEnsureLib(){if(_pgpLoaded||_pgpLoading)return;_pgpLoading=true;const s=document.getElementById('pgp-genstatus');if(s)s.textContent='Loading crypto library…';
  const el=document.createElement('script');el.src='/vendor/openpgp.min.js';
  el.onload=()=>{_pgpLoaded=true;_pgpLoading=false;if(s)s.textContent='Ready. Generate a key pair to begin.';};
  el.onerror=()=>{_pgpLoading=false;if(s)s.textContent='Could not load openpgp.min.js — is it installed on the device?';};
  document.head.appendChild(el);}
function pgpSt(id,msg,ok){const e=document.getElementById(id);if(e){e.textContent=msg;e.style.color=ok?'#4caf50':'var(--acc)';}}
async function pgpGenerate(){if(!_pgpLoaded){pgpSt('pgp-genstatus','Library still loading…');return;}
  const name=(document.getElementById('pgp-name').value||'TunnelRat').trim();
  const email=(document.getElementById('pgp-email').value||'user@tunnel.rat').trim();
  const type=document.getElementById('pgp-type').value;const pass=document.getElementById('pgp-pass').value||'';
  pgpSt('pgp-genstatus','Generating '+(type==='rsa4096'?'RSA 4096 (30s+)':'ECC key')+'…');
  try{const opts=(type==='rsa4096')?{type:'rsa',rsaBits:4096,userIDs:[{name,email}],passphrase:pass}:{type:'ecc',curve:'curve25519',userIDs:[{name,email}],passphrase:pass};
    const {privateKey,publicKey}=await openpgp.generateKey(opts);
    document.getElementById('pgp-pub').value=publicKey;document.getElementById('pgp-priv').value=privateKey;
    pgpSt('pgp-genstatus','Key pair generated. Public key is safe to share.',true);
  }catch(e){pgpSt('pgp-genstatus','Error: '+e.message);}}
async function pgpEncrypt(){if(!_pgpLoaded){pgpSt('pgp-status','Library still loading…');return;}
  const pub=document.getElementById('pgp-pub').value.trim();const text=document.getElementById('pgp-text').value;
  if(!pub){pgpSt('pgp-status','Need a public key to encrypt to.');return;}if(!text){pgpSt('pgp-status','Nothing to encrypt.');return;}
  pgpSt('pgp-status','Encrypting…');
  try{const publicKey=await openpgp.readKey({armoredKey:pub});
    const enc=await openpgp.encrypt({message:await openpgp.createMessage({text}),encryptionKeys:publicKey});
    document.getElementById('pgp-out').value=enc;pgpSt('pgp-status','Encrypted. Copy the message below.',true);
  }catch(e){pgpSt('pgp-status','Error: '+e.message);}}
async function pgpDecrypt(){if(!_pgpLoaded){pgpSt('pgp-status','Library still loading…');return;}
  const priv=document.getElementById('pgp-priv').value.trim();const text=document.getElementById('pgp-text').value.trim();const pass=document.getElementById('pgp-pass').value||'';
  if(!priv){pgpSt('pgp-status','Need your private key to decrypt.');return;}if(!text){pgpSt('pgp-status','Paste a PGP message to decrypt.');return;}
  pgpSt('pgp-status','Decrypting…');
  try{let privateKey=await openpgp.readPrivateKey({armoredKey:priv});
    if(!privateKey.isDecrypted()){privateKey=await openpgp.decryptKey({privateKey,passphrase:pass});}
    const message=await openpgp.readMessage({armoredMessage:text});
    const {data}=await openpgp.decrypt({message,decryptionKeys:privateKey});
    document.getElementById('pgp-out').value=data;pgpSt('pgp-status','Decrypted.',true);
  }catch(e){pgpSt('pgp-status','Error: '+e.message+' (wrong passphrase or key?)');}}

async function startStack(){
  if(!confirm('Start the Tunnel R.A.T. stack?\n\nThis brings up the WiFi AP + DHCP (claims wlan0) and the dashboard service. If you are connected over a different network this is safe; if wlan0 is your current uplink it will switch to AP mode.'))return;
  P('starting stack…');
  try{const r=await fetch('/api/start-stack',{method:'POST'});P(await r.text());}
  catch(e){P('start request failed: '+e);}
}
async function stopAll(){
  if(!confirm('STOP ALL Tunnel R.A.T. activity and return to Gh0st OS?\n\nThis stops every service and tool, drops the WiFi AP, reverts network changes, and shuts the dashboard down — so this page will stop responding.'))return;
  P('stopping everything — returning to Gh0st OS…');
  try{const r=await fetch('/api/stop-all',{method:'POST'});P(await r.text());}
  catch(e){P('The dashboard went down as part of the stop — that is expected.\nThe CardputerZero is back on Gh0st OS.');}
}
async function stat(){const r=await fetch('/api/status');const j=await r.json();document.getElementById('stat').textContent=j.summary;}
stat();setInterval(stat,5000);
</script>
</body></html>
"""

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        if (request.form.get("u") == ADMIN_USER and
                secrets.compare_digest(request.form.get("p", ""), ADMIN_PASS)):
            session["auth"] = True
            return redirect(url_for("index"))
        return _login_form("invalid credentials")
    return _login_form()

def _login_form(msg=""):
    th = THEMES[active_theme()]
    return render_template_string(
        """<!doctype html><body style="background:{{t.bg}};color:{{t.fg}};font-family:monospace;
        display:flex;height:100vh;align-items:center;justify-content:center">
        <form method="post" style="border:1px solid {{t.line}};padding:24px;border-radius:10px;background:{{t.card}}">
        <div style="color:{{t.acc}};letter-spacing:2px;margin-bottom:12px">TUNNEL R.A.T. · CardputerZero</div>
        <input name="u" placeholder="user" style="display:block;margin:6px 0;padding:8px;background:#000;color:{{t.fg}};border:1px solid {{t.dim}};border-radius:6px">
        <input name="p" type="password" placeholder="pass" style="display:block;margin:6px 0;padding:8px;background:#000;color:{{t.fg}};border:1px solid {{t.dim}};border-radius:6px">
        <button style="margin-top:8px;padding:8px 14px;background:{{t.card}};color:{{t.acc}};border:1px solid {{t.acc}};border-radius:6px">login</button>
        <div style="color:#ff6666;margin-top:8px">{{msg}}</div></form></body>""",
        t=th, msg=msg)

@app.route("/logout")
def logout():
    session.clear(); return redirect(url_for("login"))

@app.route("/")
@login_required
def index():
    act = active_theme()
    return render_template_string(
        PAGE, device=DEVICE, sections=SECTIONS, uplink=UPLINK_IFACE,
        th=THEMES[act], active=act, themes_json=json.dumps(THEMES),
        sections_json=json.dumps({k: [[l, (a or {})] for l, a in v]
                                  for k, v in SECTIONS.items()}))

# --- Start stack / Stop all (Gh0st launcher web twins) ----------------------
@app.route("/api/start-stack", methods=["POST"])
@login_required
def api_start_stack():
    # Web twin of the launcher's start step: bring up the AP + DHCP + dashboard.
    # Starting services doesn't stop this dashboard, so it's safe to run inline
    # and return the real output. The dashboard already runs as root (User=root).
    script = INSTALL_DIR / "tr-stack-start.sh"
    if not script.exists():
        return ("[tr-stack-start.sh not installed yet — run "
                "install-gh0st-launcher.sh on the device.]", 404)
    out = run_capture(["/usr/bin/env", "bash", str(script), "--with-ap"], timeout=60)
    status = run_capture(["systemctl", "is-active",
                          "tunnel-rat-ap", "hostapd", "dnsmasq",
                          "tunnel-rat-dashboard"], timeout=10)
    return (f"{out}\n\nservice state (tunnel-rat-ap / hostapd / dnsmasq / "
            f"dashboard):\n{status}")

@app.route("/api/stop-all", methods=["POST"])
@login_required
def api_stop_all():
    # The web twin of the Gh0st OS "Stop Tunnel R.A.T." icon: run the same
    # teardown the launcher fires on close. The dashboard already runs as root
    # (User=root), so no sudo is needed here.
    script = INSTALL_DIR / "tr-stop-all.sh"
    if not script.exists():
        return ("[tr-stop-all.sh not installed yet — run "
                "install-gh0st-launcher.sh on the device to add the Gh0st OS "
                "launcher + stop-all.]", 404)
    base = ["/usr/bin/env", "bash", str(script)]
    try:
        # Launch as a transient systemd unit so the teardown runs OUTSIDE this
        # dashboard's cgroup. Otherwise `systemctl stop tunnel-rat-dashboard`
        # (an early step of the teardown) would kill the teardown along with it.
        subprocess.Popen(["systemd-run", "--quiet", "--collect", *base],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except FileNotFoundError:
        # No systemd-run — fall back to a detached session (teardown stops the
        # dashboard last, so this still completes in practice).
        subprocess.Popen(base, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except Exception as e:
        return (f"[could not launch stop-all: {e}]", 500)
    return ("Stopping ALL Tunnel R.A.T. activity — services, tools, radios and "
            "network changes.\n\nThe dashboard and WiFi AP go down as part of "
            "this, so this page will stop responding in a few seconds. That is "
            "expected: the CardputerZero is back on Gh0st OS.")

# --- Themes -----------------------------------------------------------------
@app.route("/api/theme", methods=["POST"])
@login_required
def api_theme():
    name = (request.get_json(force=True) or {}).get("name", "")
    if name not in THEMES: return "unknown theme", 400
    set_active_theme(name)
    return jsonify({"ok": True, "theme": name, "lcd": THEMES[name]["art"]})

@app.route("/theme-asset/emblem")
@login_required
def theme_emblem():
    name = art_theme_for(active_theme())
    p = THEMES_DIR / f"tr-emblem-{name}.png"
    if p.exists(): return send_file(str(p), mimetype="image/png")
    abort(404)

# --- Actions / CLI ----------------------------------------------------------
@app.route("/api/action", methods=["POST"])
@login_required
def api_action():
    d = request.get_json(force=True)
    sec, idx = d.get("section"), int(d.get("index", -1))
    items = SECTIONS.get(sec, [])
    if not (0 <= idx < len(items)): return "bad action", 400
    label, action = items[idx]
    if action is None: return "(divider)"
    if action["type"] == "prompt":
        if any(v.strip() == "" for v in d.get("fields", {}).values()):
            return "fill in the field first", 400
        argv = [p.format(**{k: shlex.quote(v) for k, v in d.get("fields", {}).items()})
                if "{" in p else p for p in action["template"]]
        return run_capture(argv)
    argv = action["argv"]
    if action["type"] == "script" and not Path(argv[0]).exists():
        return (f"[{Path(argv[0]).name} not present yet — it's pulled from your "
                f"Tunnel-R.A.T. repo. scp it into {SCRIPTS_DIR} or re-run the "
                f"installer with --repo.]")
    return run_capture(argv)

@app.route("/api/cli", methods=["POST"])
@login_required
def api_cli():
    raw = request.get_json(force=True).get("cmd", "").strip()
    if not raw: return "empty", 400
    try: argv = shlex.split(raw)
    except ValueError as e: return f"parse error: {e}", 400
    if argv[0] not in CLI_WHITELIST:
        return (f"[blocked] '{argv[0]}' is not in the CLI whitelist.\n"
                f"allowed: {', '.join(sorted(CLI_WHITELIST))}")
    return run_capture(argv)

@app.route("/api/raw/<name>")
@login_required
def api_raw(name):
    if name == "wifi_scan":
        return run_capture(["iw", "dev", UPLINK_IFACE, "scan"], timeout=30)
    if name == "pineapple_log":
        logs = sorted((CAPTURES_DIR / "sighting").glob("pineapple*.json"),
                      key=lambda p: p.stat().st_mtime, reverse=True)
        return logs[0].read_text()[:8000] if logs else "(no pineapple uploads yet)"
    return "unknown", 404

@app.route("/api/wifi/join", methods=["POST"])
@login_required
def api_wifi_join():
    d = request.get_json(force=True)
    ssid, psk = d.get("ssid", "").strip(), d.get("psk", "")
    if not ssid: return "ssid required", 400
    if subprocess.run(["which", "nmcli"], capture_output=True).returncode == 0:
        argv = ["nmcli", "dev", "wifi", "connect", ssid, "ifname", UPLINK_IFACE]
        if psk: argv += ["password", psk]
        return run_capture(argv, timeout=40)
    return "nmcli not available; configure wpa_supplicant manually", 500

# --- Files ------------------------------------------------------------------
@app.route("/api/files")
@login_required
def api_files():
    out = []
    if CAPTURES_DIR.exists():
        for p in sorted(CAPTURES_DIR.rglob("*")):
            if p.is_file():
                out.append({"path": str(p.relative_to(CAPTURES_DIR)), "size": p.stat().st_size})
    return jsonify(out[:500])

@app.route("/api/file")
@login_required
def api_file():
    rel = request.args.get("path", "")
    target = (CAPTURES_DIR / rel).resolve()
    if not str(target).startswith(str(CAPTURES_DIR.resolve())) or not target.is_file():
        abort(404)
    data = target.read_bytes()[:200000]
    return Response(data, mimetype="application/octet-stream",
                    headers={"Content-Disposition": f'attachment; filename="{target.name}"'})

# --- Live feeds (SSE) -------------------------------------------------------
@app.route("/api/feeds")
@login_required
def api_feeds():
    feeds = []
    for label, path in [("syslog", "/var/log/syslog"),
                        ("suricata fast.log", "/var/log/suricata/fast.log"),
                        ("kismet", str(LOG_DIR / "kismet.log"))]:
        if Path(path).exists(): feeds.append({"id": "file:" + path, "label": label})
    return jsonify(feeds)

@app.route("/api/stream")
@login_required
def api_stream():
    fid = request.args.get("id", "")
    if not fid.startswith("file:"): return "no such feed", 404
    path = Path(fid[5:])
    def gen():
        with open(path, "r", errors="replace") as f:
            f.seek(0, os.SEEK_END)
            try: f.seek(max(0, f.tell() - 2000))
            except Exception: pass
            while True:
                line = f.readline()
                if line: yield f"data: {line.rstrip()}\n\n"
                else:
                    time.sleep(0.5); yield ": keep-alive\n\n"
    return Response(gen(), mimetype="text/event-stream")

# --- Status -----------------------------------------------------------------
@app.route("/api/status")
@login_required
def api_status():
    info = {}
    try:
        if psutil:
            vm = psutil.virtual_memory(); sw = psutil.swap_memory()
            info["ram"] = f"{vm.used//(1024*1024)}/{vm.total//(1024*1024)}MB"
            info["swap"] = f"{sw.used//(1024*1024)}MB"
            info["load"] = f"{os.getloadavg()[0]:.2f}"
        t = Path("/sys/class/thermal/thermal_zone0/temp")
        if t.exists(): info["temp"] = f"{int(t.read_text())/1000:.0f}°C"
    except Exception: pass
    info["summary"] = " · ".join(f"{k}:{v}" for k, v in info.items()) or "ok"
    return jsonify(info)

# --- Remote-sensor API ------------------------------------------------------
@app.route("/api/remote/sighting", methods=["POST"])
def remote_sighting():
    require_api_key()
    rec = request.get_json(force=True, silent=True) or {}
    rec["_received"] = time.time()
    out = CAPTURES_DIR / "sighting" / f"sighting-{time.strftime('%Y%m%d')}.ndjson"
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "a") as f: f.write(json.dumps(rec) + "\n")
    return jsonify({"ok": True})

@app.route("/api/remote/ble-audit-log", methods=["POST"])
def remote_ble():
    require_api_key()
    rec = request.get_json(force=True, silent=True) or {}
    out = CAPTURES_DIR / "bluetooth" / f"ble-{time.strftime('%Y%m%d')}.ndjson"
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "a") as f: f.write(json.dumps({**rec, "_received": time.time()}) + "\n")
    return jsonify({"ok": True})

# --- Comms: receive an E2E-encrypted message (ciphertext only; decrypted on
#     the LCD/CLI with the recipient's vault key - the server never sees text) -
@app.route("/api/msg", methods=["POST"])
def api_msg():
    require_api_key()
    m = request.get_json(force=True, silent=True) or {}
    if not all(k in m for k in ("from", "nonce", "cipher")):
        abort(400)
    COMMS_DIR.mkdir(parents=True, exist_ok=True)
    rec = {"from": m["from"], "nonce": m["nonce"], "cipher": m["cipher"],
           "ts": int(m.get("ts", time.time()))}
    with open(COMMS_DIR / "inbox.jsonl", "a") as f:
        f.write(json.dumps(rec) + "\n")
    return jsonify({"ok": True})

# --- Voice: receive an E2E-encrypted voice clip (opus/wav bytes are the
#     ciphertext; decrypted + played on the LCD with the recipient's key) ------
@app.route("/api/voice", methods=["POST"])
def api_voice():
    require_api_key()
    m = request.get_json(force=True, silent=True) or {}
    if not all(k in m for k in ("from", "nonce", "cipher")):
        abort(400)
    COMMS_DIR.mkdir(parents=True, exist_ok=True)
    rec = {"from": m["from"], "nonce": m["nonce"], "cipher": m["cipher"],
           "fmt": m.get("fmt", "opus"), "kind": "voice",
           "ts": int(m.get("ts", time.time()))}
    with open(COMMS_DIR / "voice-inbox.jsonl", "a") as f:
        f.write(json.dumps(rec) + "\n")
    return jsonify({"ok": True})

# -----------------------------------------------------------------------------

# ===== ported from the NanoPi hub: PGP vendor, WiFi scan/connect, SDR control =====
import shutil as _shutil

@app.route("/vendor/openpgp.min.js")
def vendor_openpgp():
    for pth in (INSTALL_DIR / "vendor" / "openpgp.min.js", Path("/opt/tunnel-rat/vendor/openpgp.min.js")):
        if pth.exists():
            return send_file(str(pth), mimetype="application/javascript")
    return Response("/* openpgp.min.js not installed on device */",
                    mimetype="application/javascript", status=404)

def _nmcli(args, timeout=40):
    try:
        r = subprocess.run(["nmcli"] + args, capture_output=True, text=True, timeout=timeout)
        return r.returncode == 0, (r.stdout or r.stderr)
    except Exception as e:
        return False, str(e)

@app.route("/api/wifi/status")
@login_required
def api_wifi_status():
    _, out = _nmcli(["-t", "-f", "DEVICE,STATE,CONNECTION", "dev", "status"])
    _, act = _nmcli(["-t", "-f", "NAME", "con", "show", "--active"])
    return jsonify({"iface": UPLINK_IFACE, "status": out.strip(), "active": act.strip()})

@app.route("/api/wifi/scan")
@login_required
def api_wifi_scan():
    _, out = _nmcli(["-t", "-f", "ACTIVE,SIGNAL,SECURITY,SSID", "dev", "wifi",
                     "list", "--rescan", "yes"], timeout=40)
    nets, seen = [], set()
    for ln in out.splitlines():
        parts = ln.split(":", 3)
        if len(parts) < 4 or not parts[3] or parts[3] in seen:
            continue
        seen.add(parts[3])
        try: sig = int(parts[1] or 0)
        except Exception: sig = 0
        nets.append({"active": parts[0] == "yes", "sig": sig,
                     "sec": parts[2] or "open", "ssid": parts[3]})
    nets.sort(key=lambda n: -n["sig"])
    return jsonify(nets)

@app.route("/api/wifi/connect", methods=["POST"])
@login_required
def api_wifi_connect():
    d = request.get_json(force=True); ssid = d.get("ssid", "").strip(); psk = d.get("psk", "")
    if not ssid: return "ssid required", 400
    argv = ["dev", "wifi", "connect", ssid, "ifname", UPLINK_IFACE]
    if psk: argv += ["password", psk]
    ok, out = _nmcli(argv, timeout=60); return out, (200 if ok else 500)

@app.route("/api/wifi/forget", methods=["POST"])
@login_required
def api_wifi_forget():
    d = request.get_json(force=True); ssid = d.get("ssid", "").strip()
    if not ssid: return "ssid required", 400
    ok, out = _nmcli(["con", "delete", ssid]); return out, (200 if ok else 500)

# ---- SDR control (one dongle, one job at a time) ----
_sdr = {"proc": None, "mode": None}
def _sdr_stop():
    if _sdr["proc"]:
        try: _sdr["proc"].terminate()
        except Exception: pass
    _sdr["proc"] = None; _sdr["mode"] = None

@app.route("/api/sdr/status")
@login_required
def api_sdr_status():
    return jsonify({"rtl": _shutil.which("rtl_test") is not None, "running": _sdr["mode"]})

@app.route("/api/sdr/test")
@login_required
def api_sdr_test():
    if not _shutil.which("rtl_test"): return "rtl-sdr not installed (run the SDR installer)", 500
    return run_capture(["rtl_test", "-t"], timeout=12)

@app.route("/api/sdr/sweep", methods=["POST"])
@login_required
def api_sdr_sweep():
    d = request.get_json(force=True) or {}; lo = str(d.get("lo", "430")); hi = str(d.get("hi", "440"))
    if not _shutil.which("rtl_power"): return "rtl_power not installed", 500
    try:
        r = subprocess.run(["timeout", "14", "rtl_power", "-f", f"{lo}M:{hi}M:50k",
                            "-g", "25", "-1", "-"], capture_output=True, text=True, timeout=20)
        return (r.stdout or r.stderr) or "(no output)"
    except Exception as e:
        return f"error: {e}", 500

@app.route("/api/sdr/adsb", methods=["POST"])
@login_required
def api_sdr_adsb():
    _sdr_stop()
    dump = _shutil.which("dump1090") or _shutil.which("dump1090-fa")
    if not dump: return "dump1090 not installed (run the SDR installer)", 500
    try:
        _sdr["proc"] = subprocess.Popen([dump, "--net"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        _sdr["mode"] = "adsb"; return "dump1090 started - aircraft on SBS port 30003"
    except Exception as e:
        return f"error: {e}", 500

@app.route("/api/sdr/fm", methods=["POST"])
@login_required
def api_sdr_fm():
    _sdr_stop()
    d = request.get_json(force=True) or {}; freq = str(d.get("freq", "100.1"))
    if not _shutil.which("rtl_fm"): return "rtl_fm not installed", 500
    try:
        _sdr["proc"] = subprocess.Popen(
            f"rtl_fm -f {float(freq)}M -M wbfm -s 200000 -r 48000 - | aplay -r 48000 -f S16_LE",
            shell=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        _sdr["mode"] = "fm"; return f"FM {freq} MHz playing - press Stop to end"
    except Exception as e:
        return f"error: {e}", 500

@app.route("/api/sdr/stop", methods=["POST"])
@login_required
def api_sdr_stop_route():
    _sdr_stop(); return "stopped"


if __name__ == "__main__":
    print(f"[tunnel-rat] dashboard ({DEVICE}) on :{PORT}  theme={active_theme()}")
    print(f"[tunnel-rat] remote-sensor API key: {REMOTE_API_KEY}")
    app.run(host="0.0.0.0", port=PORT, threaded=True)
