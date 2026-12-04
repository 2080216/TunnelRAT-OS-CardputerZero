#!/bin/bash

# Tunnel R.A.T. - Stream Killer
# Terminate active data streams and downloads

USAGE="Usage: $0 [--target IP] [--protocol PROTOCOL] [--monitor]"

TARGET=""
PROTOCOL="tcp"
MONITOR=0

while [[ $# -gt 0 ]]; do
    case $1 in
        --target)
            TARGET="$2"
            shift 2
            ;;
        --protocol)
            PROTOCOL="$2"
            shift 2
            ;;
        --monitor)
            MONITOR=1
            shift
            ;;
        *)
            echo "$USAGE"
            exit 1
            ;;
    esac
done

echo "[*] Stream Killer - Terminating active streams"

if [ -z "$TARGET" ]; then
    echo "[*] No target specified, killing all streams..."
    TARGETS=$(ss -tulpn | grep ESTAB | awk '{print $5}' | cut -d: -f1 | sort -u)
else
    TARGETS="$TARGET"
fi

kill_streams() {
    for IP in $TARGETS; do
        echo "[+] Killing streams for $IP"
        
        # Get PIDs of processes with connections to this IP
        PIDS=$(ss -tulpn | grep "$IP" | grep ESTAB | awk '{print $7}' | cut -d, -f1 | grep -oP '\d+' | sort -u)
        
        if [ -z "$PIDS" ]; then
            continue
        fi
        
        for PID in $PIDS; do
            echo "  [-] Killing PID $PID"
            kill -9 "$PID" 2>/dev/null || true
        done
    done
}

if [ $MONITOR -eq 1 ]; then
    echo "[*] Monitoring mode - killing streams continuously..."
    while true; do
        kill_streams
        sleep 5
    done
else
    kill_streams
    echo "[✓] Streams terminated"
fi
