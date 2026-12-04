#!/bin/bash

# Tunnel R.A.T. - Port Terminator
# Forcefully kill connections on specific ports

USAGE="Usage: $0 --port PORT [--protocol PROTOCOL]"

PORT=""
PROTOCOL="tcp"

while [[ $# -gt 0 ]]; do
    case $1 in
        --port)
            PORT="$2"
            shift 2
            ;;
        --protocol)
            PROTOCOL="$2"
            shift 2
            ;;
        *)
            echo "$USAGE"
            exit 1
            ;;
    esac
done

if [ -z "$PORT" ]; then
    echo "$USAGE"
    exit 1
fi

echo "[*] Terminating $PROTOCOL connections on port $PORT..."

# Get all connections on the port
CONNECTIONS=$(ss -tulpn | grep ":$PORT " | awk '{print $5}' | cut -d: -f1 | sort -u)

if [ -z "$CONNECTIONS" ]; then
    echo "[!] No connections found on port $PORT"
    exit 0
fi

# Kill each connection
for IP in $CONNECTIONS; do
    echo "[+] Killing connections from $IP:$PORT"
    iptables -A OUTPUT -p "$PROTOCOL" -d "$IP" --dport "$PORT" -j DROP
    iptables -A OUTPUT -p "$PROTOCOL" -d "$IP" --sport "$PORT" -j DROP
done

# Flush rules after 30 seconds (temporary block)
echo "[*] Blocking for 30 seconds..."
sleep 30
iptables -D OUTPUT -p "$PROTOCOL" -d "$CONNECTIONS" --dport "$PORT" -j DROP
iptables -D OUTPUT -p "$PROTOCOL" -d "$CONNECTIONS" --sport "$PORT" -j DROP

echo "[✓] Port terminator complete"
