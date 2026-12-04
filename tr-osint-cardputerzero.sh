#!/usr/bin/env bash
# =============================================================================
#  Tunnel R.A.T. - OSINT toolkit (CardputerZero)   root not required
#  Open-source-intel recon on a domain / host / username / email. Runs in the
#  themed terminal; each tool prompts for its target. Needs internet.
#  Authorized / lawful research only.
#    tr-osint.sh whois|dns|dnsrecon|harvest|sherlock|holehe|whatweb|sslscan|nmap|meta
# =============================================================================
set -u
OUT=/opt/tunnel-rat/captures/osint; mkdir -p "$OUT" 2>/dev/null
pause(){ echo; printf '  --- done. Enter to go back ---'; read -r _ 2>/dev/null || true; }
have(){ command -v "$1" >/dev/null 2>&1; }
ask(){ printf '  %s: ' "$1" >&2; read -r REPLY 2>/dev/null; echo "$REPLY"; }
hdr(){ clear 2>/dev/null; echo; echo "  == OSINT - $1 =="; echo "  lawful research only"; printf '  %s\n' "------------------------------------------"; }
miss(){ echo "  '$1' not installed - run:  sudo bash /opt/tunnel-rat/tr-osint-install-cardputerzero.sh"; pause; exit 1; }

case "${1:-}" in
  whois)
    hdr "whois"; have whois || miss whois
    d="$(ask 'domain or IP')"; [ -n "$d" ] && whois "$d" 2>&1 | sed 's/^/  /' | head -80; pause ;;
  dns)
    hdr "DNS records"; have dig || miss dnsutils
    d="$(ask 'domain')"; [ -n "$d" ] || exit 0
    for t in A AAAA MX NS TXT SOA CNAME; do
      echo "  --- $t ---"; dig +short "$t" "$d" 2>/dev/null | sed 's/^/    /'; done
    pause ;;
  dnsrecon)
    hdr "subdomain enum (dnsrecon)"; have dnsrecon || miss dnsrecon
    d="$(ask 'domain')"; [ -n "$d" ] && dnsrecon -d "$d" 2>&1 | sed 's/^/  /' | tee "$OUT/dnsrecon-$d.txt" | head -120; pause ;;
  harvest)
    hdr "theHarvester (emails/subdomains)"; have theHarvester || miss theHarvester
    d="$(ask 'domain')"; [ -n "$d" ] || exit 0
    theHarvester -d "$d" -b duckduckgo,crtsh,bing,otx 2>&1 | sed 's/^/  /' | tee "$OUT/harvest-$d.txt" | head -140; pause ;;
  sherlock)
    hdr "username hunt (sherlock)"; have sherlock || miss sherlock
    u="$(ask 'username')"; [ -n "$u" ] && sherlock --no-color --timeout 10 "$u" 2>&1 | sed 's/^/  /' | tee "$OUT/sherlock-$u.txt" | head -140; pause ;;
  holehe)
    hdr "email -> accounts (holehe)"; have holehe || miss holehe
    e="$(ask 'email')"; [ -n "$e" ] && holehe --only-used "$e" 2>&1 | sed 's/^/  /' | tee "$OUT/holehe-$e.txt" | head -120; pause ;;
  whatweb)
    hdr "web fingerprint (whatweb)"; have whatweb || miss whatweb
    u="$(ask 'url or host')"; [ -n "$u" ] && whatweb -a 1 "$u" 2>&1 | sed 's/^/  /' | head -80; pause ;;
  sslscan)
    hdr "TLS/cert scan (sslscan)"; have sslscan || miss sslscan
    h="$(ask 'host[:port]')"; [ -n "$h" ] && sslscan "$h" 2>&1 | sed 's/^/  /' | head -120; pause ;;
  nmap)
    hdr "service scan (nmap -sV)"; have nmap || miss nmap
    h="$(ask 'host/IP')"; [ -n "$h" ] && nmap -T3 -F -sV --version-intensity 2 "$h" 2>&1 | sed 's/^/  /' | tee "$OUT/nmap-$h.txt" | head -120; pause ;;
  meta)
    hdr "file metadata (exiftool)"; have exiftool || miss libimage-exiftool-perl
    f="$(ask 'file path')"; [ -n "$f" ] && [ -f "$f" ] && exiftool "$f" 2>&1 | sed 's/^/  /' | head -120 || echo "  no such file"; pause ;;
  *) echo "usage: $0 whois|dns|dnsrecon|harvest|sherlock|holehe|whatweb|sslscan|nmap|meta"; exit 2 ;;
esac
