"""Tests that run anywhere: system tools are replaced by scripts in fakebin/."""

import os
import struct
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
os.environ["PATH"] = os.path.join(HERE, "fakebin") + os.pathsep + os.environ["PATH"]

from ghostscan import bt, lan, oui, report, wifi  # noqa: E402


def use_fixture_oui():
    oui.SYSTEM_DBS = [os.path.join(HERE, "oui-fixture.txt")]
    oui.LOCAL_CSV = "/nonexistent/oui.csv"
    oui.LOCAL_MANUF = "/nonexistent/manuf"
    oui.load(force=True)


class OuiTest(unittest.TestCase):
    def setUp(self):
        use_fixture_oui()

    def test_lookup(self):
        self.assertEqual(oui.lookup("f0:9f:c2:aa:bb:cc"), "Ubiquiti Inc")
        self.assertEqual(oui.lookup("F09FC2AABBCC"), "Ubiquiti Inc")
        self.assertEqual(oui.lookup("00:00:00:00:00:01"), "")

    def test_random(self):
        self.assertTrue(oui.is_random("DA:11:22:33:44:55"))
        self.assertFalse(oui.is_random("D8:11:22:33:44:55"))
        self.assertEqual(oui.lookup("7A:1B:2C:3D:4E:5F"), "(random MAC)")

    def test_ieee_csv_and_manuf(self):
        db = {}
        oui._parse_ieee_csv('Registry,Assignment,Organization Name,Organization Address\n'
                            'MA-L,286FB9,"Nokia Shanghai Bell Co., Ltd.",addr\n', db)
        self.assertEqual(db[24]["286FB9"], "Nokia Shanghai Bell Co., Ltd.")
        db = {}
        oui._parse_text("/x/manuf", "00:00:0C\tCisco\tCisco Systems, Inc\n"
                                    "00:1B:C5:00:00/36\tConverging\tConverging Systems\n", db)
        self.assertEqual(db[24]["00000C"], "Cisco Systems, Inc")
        self.assertEqual(db[36]["001BC5000"], "Converging Systems")

    def test_update_falls_back_to_wireshark(self):
        manuf = "".join("%06X\tV%d\tVendor %d\n" % (i, i, i) for i in range(1500))
        manuf = "".join("%s:%s:%s\t%s\n" % (l[0:2], l[2:4], l[4:6], l[7:]) for l in manuf.splitlines())

        def fake(url, timeout):
            if "ieee" in url:
                raise OSError("blocked")
            return manuf
        with tempfile.TemporaryDirectory() as d, \
             mock.patch.object(oui, "_fetch", side_effect=fake), \
             mock.patch.object(oui, "DATA_DIR", d), \
             mock.patch.object(oui, "LOCAL_MANUF", os.path.join(d, "manuf")):
            self.assertEqual(oui.update(), 1500)
            self.assertEqual(oui.lookup("00:00:0A:00:00:01"), "Vendor 10")
        use_fixture_oui()

    def test_bt_company(self):
        self.assertEqual(oui.bt_company("0x004C"), "Apple")
        self.assertEqual(oui.bt_company(0xFFFE), "BT company 0xFFFE")


class LanTest(unittest.TestCase):
    def setUp(self):
        use_fixture_oui()

    def test_targets(self):
        t = lan.targets("192.168.1.50", 24)
        self.assertEqual(len(t), 253)
        self.assertNotIn("192.168.1.50", t)
        self.assertEqual(len(lan.targets("10.0.0.5", 8)), 1021)  # trimmed to /22

    def test_interfaces_skip_lo_and_vpn(self):
        names = [i["name"] for i in lan.interfaces()]
        self.assertEqual(names, ["eth0", "wlan0"])

    def test_scan_wired_and_wifi(self):
        with mock.patch.object(lan, "poke"), \
             mock.patch.object(lan, "names_for", side_effect=lambda ip: {"mdns": "nas.local"} if ip.endswith(".20") else {}), \
             mock.patch.object(lan.time, "sleep"), \
             mock.patch.object(lan, "link_kind", side_effect=lambda n: "wired" if n == "eth0" else "wifi"):
            devs, notes = lan.scan()
        by_ip = {d["ip"]: d for d in devs}
        self.assertIn("192.168.1.1", by_ip)
        self.assertEqual(by_ip["192.168.1.1"]["extra"]["role"], "gateway")
        self.assertEqual(by_ip["192.168.1.1"]["vendor"], "Ubiquiti Inc")
        self.assertEqual(by_ip["192.168.1.1"]["extra"]["link"], "wired")
        self.assertEqual(by_ip["192.168.1.20"]["name"], "nas.local")
        self.assertTrue(by_ip["192.168.1.33"]["random_mac"])
        self.assertEqual(by_ip["10.0.0.1"]["extra"]["link"], "wifi")
        self.assertNotIn("192.168.1.99", by_ip)  # FAILED entry
        self.assertNotIn("172.17.0.2", by_ip)  # docker bridge
        self.assertEqual(sum(1 for d in devs if d["extra"].get("role") == "this device"), 2)
        self.assertTrue(any("eth0 (wired)" in n for n in notes))

    def test_mdns_roundtrip(self):
        tid, q = lan.mdns_query_packet("192.168.1.20")
        qname = q[12:]
        # answer: header, question copy, PTR answer pointing at question name
        rdata = b"\x03nas\x05local\x00"
        ans = b"\xc0\x0c" + struct.pack(">HHIH", 12, 1, 120, len(rdata)) + rdata
        reply = struct.pack(">HHHHHH", tid, 0x8400, 1, 1, 0, 0) + qname + ans
        self.assertEqual(lan.parse_mdns_reply(reply), "nas.local")

    def test_nbstat(self):
        name = b"\x20" + b"CK" + b"A" * 30 + b"\x00"
        entries = [(b"DESKTOP-ABC    ", 0x00, 0x0400), (b"WORKGROUP      ", 0x00, 0x8400)]
        rdata = bytes([len(entries)]) + b"".join(n + bytes([s]) + struct.pack(">H", f) for n, s, f in entries)
        pkt = struct.pack(">HHHHHH", 1, 0x8400, 0, 1, 0, 0) + name + \
            struct.pack(">HHIH", 0x21, 1, 0, len(rdata)) + rdata
        self.assertEqual(lan.parse_nbstat(pkt), "DESKTOP-ABC")


class WifiTest(unittest.TestCase):
    def setUp(self):
        use_fixture_oui()

    def test_split_nmcli(self):
        self.assertEqual(wifi.split_nmcli(r"AA\:BB:My\:SSID:6"), ["AA:BB", "My:SSID", "6"])

    def test_nmcli_scan(self):
        with mock.patch.object(wifi, "wireless_ifaces", return_value=["wlan0", "wlan1"]):
            devs, notes = wifi.scan()
        self.assertEqual([d["name"] for d in devs], ["HomeNet", "Neighbor:5G", "(hidden)"])
        home = devs[0]
        self.assertEqual(home["vendor"], "Ubiquiti Inc")
        self.assertTrue(home["extra"]["connected"])
        self.assertEqual(home["extra"]["band"], "2.4G")
        self.assertEqual(devs[2]["extra"]["security"], "Open")
        self.assertTrue(any("wlan1 is in monitor mode" in n for n in notes))

    def test_iw_fallback(self):
        with mock.patch.object(wifi, "wireless_ifaces", return_value=["wlan0"]), \
             mock.patch.dict(os.environ, {"FAKE_NO_NM": "1"}):
            devs, notes = wifi.scan()
        self.assertEqual(len(devs), 2)
        home = [d for d in devs if d["name"] == "HomeNet"][0]
        self.assertEqual(home["extra"]["security"], "WPA3")
        self.assertEqual(home["extra"]["channel"], "6")
        hidden = [d for d in devs if d["name"] == "(hidden)"][0]
        self.assertEqual(hidden["extra"]["channel"], "36")
        self.assertEqual(hidden["extra"]["band"], "5G")

    def test_channels(self):
        self.assertEqual(wifi.freq_to_channel(2412), "1")
        self.assertEqual(wifi.freq_to_channel(5745), "149")
        self.assertEqual(wifi.freq_to_channel(5975), "5")


class BtTest(unittest.TestCase):
    def setUp(self):
        use_fixture_oui()

    def test_scan(self):
        devs, notes = bt.scan(seconds=1)
        macs = [d["mac"] for d in devs]
        self.assertEqual(macs, ["4C:87:5D:12:34:56", "7A:1B:2C:3D:4E:5F"])  # stale one dropped
        jbl, apple = devs
        self.assertEqual(jbl["name"], "JBL Flip 5")
        self.assertEqual(jbl["vendor"], "Bose Corporation")
        self.assertEqual(jbl["extra"]["rssi"], -58)
        self.assertEqual(apple["vendor"], "Apple")  # from manufacturer data
        self.assertTrue(apple["random_mac"])
        self.assertEqual(apple["extra"]["rssi"], -75)

    def test_powered_off(self):
        with mock.patch.dict(os.environ, {"FAKE_BT_POWER": "no"}):
            devs, notes = bt.scan(seconds=1)
        self.assertEqual(devs, [])
        self.assertIn("powered off", notes[0])


class ReportTest(unittest.TestCase):
    def test_export_all(self):
        use_fixture_oui()
        with mock.patch.object(wifi, "wireless_ifaces", return_value=["wlan0"]):
            w = wifi.scan()
        b = bt.scan(seconds=1)
        res = {"wifi": {"devices": w[0], "notes": w[1]}, "bt": {"devices": b[0], "notes": b[1]}}
        with tempfile.TemporaryDirectory() as d:
            files = report.export(res, outdir=d)
            self.assertEqual(sorted(os.path.splitext(f)[1] for f in files),
                             [".csv", ".html", ".json", ".txt"])
            with open([f for f in files if f.endswith(".html")][0]) as f:
                html = f.read()
            self.assertIn("HomeNet", html)
            self.assertIn("7A:1B:2C:3D:4E:5F <span class='rand'>random</span>", html)
            with open([f for f in files if f.endswith(".csv")][0]) as f:
                csv_text = f.read()
            self.assertEqual(len(csv_text.strip().splitlines()), 1 + 3 + 2)


if __name__ == "__main__":
    unittest.main()
