#!/bin/bash
# ============================================================================
#  Tunnel R.A.T. — shared shell helpers
# ----------------------------------------------------------------------------
#  Source this from the other scripts:  source /opt/tunnel-rat/tr-lib.sh
#  One place for logic that would otherwise be copy-pasted (and go stale).
# ============================================================================

# The onboard AP card — the one radio we must never repurpose. Override with
# TR_AP_IFACE if your board names it differently.
TR_AP_IFACE="${TR_AP_IFACE:-wlp1s0}"

# ---------------------------------------------------------------------------
# tr_find_adapter — echo the USB WiFi adapter's interface name, or nothing.
#
# "The adapter" = a WiFi interface that is NOT the onboard AP card. Detection
# order: explicit override, then a wlx* / wlan* device that isn't the AP card,
# then any nl80211 wifi device that isn't the AP card. Prints nothing and
# returns 1 if none is found, so callers can fail gracefully.
# ---------------------------------------------------------------------------
tr_find_adapter() {
    # 1. Explicit override always wins. (:- guards for scripts using set -u.)
    if [ -n "${TR_ROGUE_IFACE:-}" ]; then
        echo "$TR_ROGUE_IFACE"; return 0
    fi
    if [ -n "${TR_ADAPTER:-}" ]; then
        echo "$TR_ADAPTER"; return 0
    fi

    local ap="$TR_AP_IFACE"
    local candidates=""

    # 2. Prefer USB-style names (wlx..., then wlan...), excluding the AP card.
    for pat in 'wlx' 'wlan' 'wl'; do
        for dev in $(ls /sys/class/net 2>/dev/null | grep "^$pat"); do
            [ "$dev" = "$ap" ] && continue
            # Must be a wireless device (has a phy80211 link).
            [ -e "/sys/class/net/$dev/phy80211" ] || continue
            echo "$dev"; return 0
        done
    done

    # 3. Fall back to iw: any wifi interface that isn't the AP card.
    if command -v iw >/dev/null 2>&1; then
        for dev in $(iw dev 2>/dev/null | awk '/Interface/{print $2}'); do
            [ "$dev" = "$ap" ] && continue
            echo "$dev"; return 0
        done
    fi

    return 1   # nothing found
}

# tr_require_adapter — like tr_find_adapter but prints a friendly error and
# returns 1 when no adapter is present. Usage:
#   IFACE="$(tr_require_adapter)" || exit 1
tr_require_adapter() {
    local dev
    dev="$(tr_find_adapter)"
    if [ -z "$dev" ]; then
        echo "ERROR: no USB WiFi adapter found." >&2
        echo "Plug in a USB WiFi adapter (the onboard $TR_AP_IFACE is reserved for the AP)." >&2
        echo "Or set TR_ADAPTER=<iface> to force one." >&2
        return 1
    fi
    echo "$dev"
}

# ---------------------------------------------------------------------------
# tr_target_subnet — echo the CIDR subnet of the network the NanoPi is
# connected TO (as a client), e.g. 10.0.0.0/24 — NOT the tunnel-rat AP.
#
# Picks the interface that carries the default route (the uplink), so scans
# target whatever network you've joined. Falls back to the AP subnet only if
# no uplink is found. Override with TR_TARGET_SUBNET.
# ---------------------------------------------------------------------------
tr_target_subnet() {
    [ -n "${TR_TARGET_SUBNET:-}" ] && { echo "$TR_TARGET_SUBNET"; return 0; }
    # The interface with the default route is the network we're connected to.
    local dev
    dev="$(ip route show default 2>/dev/null | awk '/default/{print $5; exit}')"
    if [ -n "$dev" ]; then
        # Get that interface's IPv4 CIDR and turn it into a network address.
        local cidr
        cidr="$(ip -o -4 addr show dev "$dev" 2>/dev/null | awk '{print $4; exit}')"
        if [ -n "$cidr" ]; then
            # Derive the network base (e.g. 10.0.0.37/24 -> 10.0.0.0/24).
            local ip="${cidr%/*}" bits="${cidr#*/}"
            IFS=. read -r a b c d <<EOF
$ip
EOF
            case "$bits" in
                24) echo "$a.$b.$c.0/24" ;;
                16) echo "$a.$b.0.0/16" ;;
                8)  echo "$a.0.0.0/8" ;;
                *)  echo "$a.$b.$c.0/24" ;;   # sane default
            esac
            return 0
        fi
    fi
    echo "192.168.50.0/24"   # fallback: the AP's own subnet
}

# tr_has_monitor — returns 0 if the given interface's driver can do monitor
# mode, 1 otherwise. Lets capture tools warn instead of failing cryptically.
tr_has_monitor() {
    local dev="$1"
    [ -z "$dev" ] && return 1
    local phy
    phy="$(cat /sys/class/net/$dev/phy80211/name 2>/dev/null)"
    [ -z "$phy" ] && return 1
    iw phy "$phy" info 2>/dev/null | grep -q "\* monitor"
}
