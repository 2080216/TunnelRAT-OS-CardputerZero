#!/bin/bash

# Tunnel R.A.T. - Isolate on Regex
# Block traffic matching specific patterns

RULES_FILE="/opt/tunnel-rat/config/isolation-rules.txt"
USAGE="Usage: $0 --action [block|whitelist|show|clear] --type [domain|ip|port] --pattern PATTERN"

ACTION=""
TYPE=""
PATTERN=""

while [[ $# -gt 0 ]]; do
    case $1 in
        --action)
            ACTION="$2"
            shift 2
            ;;
        --type)
            TYPE="$2"
            shift 2
            ;;
        --pattern)
            PATTERN="$2"
            shift 2
            ;;
        *)
            echo "$USAGE"
            exit 1
            ;;
    esac
done

if [ "$EUID" -ne 0 ]; then 
    echo "Error: Isolation requires root"
    exit 1
fi

mkdir -p "$(dirname "$RULES_FILE")"

log_message() {
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] $1"
}

block_domain() {
    log_message "[*] Adding domain block rule: $PATTERN"
    
    # Add to rules file
    echo "block:domain:$PATTERN" >> "$RULES_FILE"
    
    # Add iptables rules for known IPs matching domain
    # This would require DNS lookups - for now just log the rule
    
    log_message "[✓] Domain block added: $PATTERN"
}

block_ip() {
    log_message "[*] Adding IP block rule: $PATTERN"
    
    # Add to rules file
    echo "block:ip:$PATTERN" >> "$RULES_FILE"
    
    # Apply iptables rule
    iptables -A FORWARD -d "$PATTERN" -j DROP
    iptables -A FORWARD -s "$PATTERN" -j DROP
    
    log_message "[✓] IP blocked: $PATTERN"
}

block_port() {
    log_message "[*] Adding port block rule: $PATTERN"
    
    # Add to rules file
    echo "block:port:$PATTERN" >> "$RULES_FILE"
    
    # Apply iptables rule
    iptables -A FORWARD -p tcp --dport "$PATTERN" -j DROP
    iptables -A FORWARD -p udp --dport "$PATTERN" -j DROP
    
    log_message "[✓] Port blocked: $PATTERN"
}

whitelist_domain() {
    log_message "[*] Whitelist domain: $PATTERN"
    echo "whitelist:domain:$PATTERN" >> "$RULES_FILE"
    log_message "[✓] Domain whitelisted: $PATTERN"
}

whitelist_ip() {
    log_message "[*] Whitelist IP: $PATTERN"
    echo "whitelist:ip:$PATTERN" >> "$RULES_FILE"
    iptables -A FORWARD -s "$PATTERN" -j ACCEPT
    iptables -A FORWARD -d "$PATTERN" -j ACCEPT
    log_message "[✓] IP whitelisted: $PATTERN"
}

show_rules() {
    log_message "[*] Active isolation rules:"
    echo ""
    
    if [ ! -f "$RULES_FILE" ]; then
        echo "No rules configured"
        return
    fi
    
    echo "Block Rules:"
    grep "^block:" "$RULES_FILE" | while IFS=: read -r action type pattern; do
        echo "  - Block $type: $pattern"
    done
    
    echo ""
    echo "Whitelist Rules:"
    grep "^whitelist:" "$RULES_FILE" | while IFS=: read -r action type pattern; do
        echo "  - Whitelist $type: $pattern"
    done
    
    echo ""
    echo "Active iptables rules:"
    iptables -L FORWARD -n -v
}

clear_rules() {
    echo "WARNING: This will clear all isolation rules"
    read -p "Type 'CLEAR' to confirm: " CONFIRM
    
    if [ "$CONFIRM" != "CLEAR" ]; then
        log_message "[!] Clear cancelled"
        exit 0
    fi
    
    log_message "[*] Clearing all rules..."
    
    # Flush iptables
    iptables -F FORWARD
    iptables -X FORWARD
    
    # Clear rules file
    > "$RULES_FILE"
    
    log_message "[✓] All rules cleared"
}

case "$ACTION" in
    block)
        if [ -z "$TYPE" ] || [ -z "$PATTERN" ]; then
            echo "$USAGE"
            exit 1
        fi
        
        case "$TYPE" in
            domain)
                block_domain
                ;;
            ip)
                block_ip
                ;;
            port)
                block_port
                ;;
            *)
                echo "Unknown type: $TYPE"
                exit 1
                ;;
        esac
        ;;
    whitelist)
        if [ -z "$TYPE" ] || [ -z "$PATTERN" ]; then
            echo "$USAGE"
            exit 1
        fi
        
        case "$TYPE" in
            domain)
                whitelist_domain
                ;;
            ip)
                whitelist_ip
                ;;
            *)
                echo "Unknown type: $TYPE"
                exit 1
                ;;
        esac
        ;;
    show)
        show_rules
        ;;
    clear)
        clear_rules
        ;;
    *)
        echo "$USAGE"
        exit 1
        ;;
esac
