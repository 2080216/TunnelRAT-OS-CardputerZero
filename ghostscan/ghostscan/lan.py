"""LAN discovery: who is on the networks this device is connected to.

Discovery only, no port scanning, and no root needed:
  1. Send one tiny UDP packet to every address in the local subnet. The
     kernel has to ARP for each one, which fills the neighbour table with
     every host that answers ARP (even ones that ignore ping).
  2. Read the neighbour table (`ip neigh`) for IP + MAC.
  3. Look up names: reverse DNS, mDNS (.local) and NetBIOS, all in parallel.
"""

import ipaddress
import json
import os
import random
import socket
import struct
import time
from concurrent.futures import ThreadPoolExecutor

from . import oui
from .util import device, have, run

MAX_HOSTS = 1024  # bigger subnets are trimmed to the /22 around us
SKIP_PREFIXES = ("docker", "veth", "br-", "virbr", "tailscale", "wg", "tun", "zt")
GOOD_STATES = {"REACHABLE", "STALE", "DELAY", "PROBE", "PERMANENT", "NOARP"}


# ---------------------------------------------------------------- interfaces

def interfaces():
    """[{name, ip, prefix, mac}] for up, non-loopback interfaces with IPv4."""
    rc, out, _ = run(["ip", "-j", "addr", "show"])
    if rc != 0 or not out.strip():
        return []
    return parse_ip_addr(out)


def parse_ip_addr(out):
    res = []
    for itf in json.loads(out):
        name = itf.get("ifname", "")
        if name == "lo" or itf.get("link_type") in ("loopback", "none"):
            continue  # loopback and VPN tunnels (no ARP on those)
        if name.startswith(SKIP_PREFIXES):
            continue
        if "UP" not in itf.get("flags", []):
            continue
        for a in itf.get("addr_info", []):
            if a.get("family") == "inet" and a.get("scope", "global") != "host":
                res.append({
                    "name": name,
                    "ip": a["local"],
                    "prefix": int(a.get("prefixlen", 24)),
                    "mac": (itf.get("address") or "").upper(),
                    "link": link_kind(name),
                })
    return res


def link_kind(name):
    """'wifi', 'wired' or 'other' for a network interface name."""
    base = os.path.join("/sys/class/net", name)
    if os.path.isdir(os.path.join(base, "wireless")) or os.path.exists(os.path.join(base, "phy80211")):
        return "wifi"
    if name.startswith(("eth", "en", "usb")):
        return "wired"
    try:
        with open(os.path.join(base, "type")) as f:
            if f.read().strip() == "1" and os.path.exists(os.path.join(base, "device")):
                return "wired"
    except OSError:
        pass
    return "other"


def default_gateways():
    rc, out, _ = run(["ip", "-j", "-4", "route", "show", "default"])
    gws = set()
    if rc == 0 and out.strip():
        try:
            for r in json.loads(out):
                if r.get("gateway"):
                    gws.add(r["gateway"])
        except ValueError:
            pass
    return gws


def targets(ip, prefix):
    net = ipaddress.ip_interface("%s/%d" % (ip, prefix)).network
    if net.num_addresses > MAX_HOSTS:
        net = ipaddress.ip_interface("%s/22" % ip).network
    me = ipaddress.ip_address(ip)
    return [str(h) for h in net.hosts() if h != me]


# ------------------------------------------------------------------ discovery

def poke(hosts, rounds=2, gap=0.0015):
    """UDP to the discard port on each host, to make the kernel ARP them."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        for _ in range(rounds):
            for h in hosts:
                try:
                    s.sendto(b"\x00", (h, 9))
                except OSError:
                    pass
                if gap:
                    time.sleep(gap)
            time.sleep(1.0)
    finally:
        s.close()


def neighbours():
    rc, out, _ = run(["ip", "-j", "-4", "neigh", "show"])
    if rc != 0 or not out.strip():
        return []
    return parse_ip_neigh(out)


def parse_ip_neigh(out):
    res = []
    for n in json.loads(out):
        states = set(n.get("state", []))
        mac = n.get("lladdr")
        if not mac or not (states & GOOD_STATES):
            continue
        res.append({"ip": n["dst"], "mac": mac.upper(), "dev": n.get("dev", ""),
                    "state": ",".join(sorted(states))})
    return res


# --------------------------------------------------------------- name lookup

def rdns(ip):
    try:
        return socket.gethostbyaddr(ip)[0]
    except (OSError, socket.herror):
        return ""


def _dns_name(buf, off):
    labels, jumped, end = [], False, off
    for _ in range(64):
        ln = buf[off]
        if ln == 0:
            off += 1
            break
        if ln & 0xC0 == 0xC0:
            ptr = struct.unpack_from(">H", buf, off)[0] & 0x3FFF
            if not jumped:
                end = off + 2
            jumped, off = True, ptr
            continue
        labels.append(buf[off + 1: off + 1 + ln].decode("utf-8", "replace"))
        off += 1 + ln
    return ".".join(labels), (end if jumped else off)


def mdns_query_packet(ip):
    qname = ".".join(reversed(ip.split("."))) + ".in-addr.arpa"
    q = b"".join(bytes([len(p)]) + p.encode() for p in qname.split(".")) + b"\x00"
    tid = random.randint(0, 0xFFFF)
    return tid, struct.pack(">HHHHHH", tid, 0, 1, 0, 0, 0) + q + struct.pack(">HH", 12, 1)


def parse_mdns_reply(data):
    qd, an = struct.unpack_from(">HH", data, 4)
    off = 12
    for _ in range(qd):
        _, off = _dns_name(data, off)
        off += 4
    for _ in range(an):
        _, off = _dns_name(data, off)
        rtype, _, _, rdlen = struct.unpack_from(">HHIH", data, off)
        off += 10
        if rtype == 12:
            name, _ = _dns_name(data, off)
            return name.rstrip(".")
        off += rdlen
    return ""


def mdns(ip, timeout=0.8):
    """Ask the host itself, on 5353, for its .local name (legacy unicast)."""
    tid, pkt = mdns_query_packet(ip)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    try:
        s.sendto(pkt, (ip, 5353))
        data, _ = s.recvfrom(2048)
        return parse_mdns_reply(data)
    except (OSError, struct.error, IndexError, ValueError):
        return ""
    finally:
        s.close()


NBSTAT = (b"\x00\x00\x00\x01\x00\x00\x00\x00\x00\x00"
          b"\x20CKAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA\x00\x00\x21\x00\x01")


def parse_nbstat(data):
    qd, an = struct.unpack_from(">HH", data, 4)
    if an < 1:
        return ""
    off = 12
    for _ in range(qd):
        _, off = _dns_name(data, off)
        off += 4
    _, off = _dns_name(data, off)  # answer name
    off += 10  # type, class, ttl, rdlength
    count = data[off]
    off += 1
    names = []
    for _ in range(count):
        raw = data[off: off + 15].decode("ascii", "replace").strip()
        suffix, flags = data[off + 15], struct.unpack_from(">H", data, off + 16)[0]
        off += 18
        group = bool(flags & 0x8000)
        names.append((raw, suffix, group))
    for raw, suffix, group in names:  # workstation name
        if suffix == 0x00 and not group and raw:
            return raw
    for raw, suffix, group in names:
        if not group and raw:
            return raw
    return ""


def netbios(ip, timeout=0.8):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    try:
        s.sendto(NBSTAT, (ip, 137))
        data, _ = s.recvfrom(2048)
        return parse_nbstat(data)
    except (OSError, struct.error, IndexError):
        return ""
    finally:
        s.close()


def names_for(ip):
    out = {}
    for key, fn in (("mdns", mdns), ("netbios", netbios), ("dns", rdns)):
        v = fn(ip)
        if v:
            out[key] = v
    return out


def best_name(names):
    for k in ("mdns", "netbios", "dns"):
        if names.get(k):
            return names[k]
    return ""


# ----------------------------------------------------------------------- scan

def scan(progress=lambda msg: None, resolve=True):
    """Return (devices, notes)."""
    notes = []
    if not have("ip"):
        return [], ["`ip` command not found (install iproute2)"]
    itfs = interfaces()
    if not itfs:
        return [], ["No network connection (no interface with an IPv4 address)"]

    gws = default_gateways()
    for itf in itfs:
        hosts = targets(itf["ip"], itf["prefix"])
        progress("LAN: probing %d addrs on %s" % (len(hosts), itf["name"]))
        poke(hosts)
        notes.append("%s (%s) %s/%d" % (itf["name"], itf["link"], itf["ip"], itf["prefix"]))

    time.sleep(1.0)
    ours = {i["name"] for i in itfs}
    links = {i["name"]: i["link"] for i in itfs}
    found = {}
    for n in neighbours():
        if n["dev"] in ours:
            found[n["ip"]] = n

    if resolve and found:
        progress("LAN: looking up names for %d hosts" % len(found))
        with ThreadPoolExecutor(max_workers=24) as ex:
            for ip, names in zip(found, ex.map(names_for, list(found))):
                found[ip]["names"] = names

    devices = []
    for itf in itfs:  # this device too, so the report is complete
        d = device("lan", mac=itf["mac"], ip=itf["ip"], name=socket.gethostname(),
                   iface=itf["name"], link=itf["link"], role="this device")
        devices.append(d)
    for ip, n in sorted(found.items(), key=lambda kv: ipaddress.ip_address(kv[0])):
        names = n.get("names", {})
        extra = {"iface": n["dev"], "link": links.get(n["dev"], ""), "state": n["state"]}
        extra.update({"name_" + k: v for k, v in names.items()})
        if ip in gws:
            extra["role"] = "gateway"
        devices.append(device("lan", mac=n["mac"], ip=ip, name=best_name(names), **extra))
    for d in devices:
        d["vendor"] = oui.lookup(d["mac"])
        d["random_mac"] = oui.is_random(d["mac"])
    return devices, notes
