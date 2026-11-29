"""Local collection: parsers, rates, structures, collector lifecycle.

FIXTURE NOTE: the PowerShell JSON below is SYNTHETIC. It follows the documented property
names of Get-NetAdapter, Get-NetAdapterStatistics, Get-NetTCPConnection, Get-NetIPAddress,
Get-NetIPInterface, Get-NetRoute, Get-NetNeighbor and Get-DnsClientServerAddress, but it was
not captured from a real Windows laptop. Running the real scripts is listed as a manual
check in docs/DASHBOARD_RESEARCH.md."""
import base64
import ctypes
import sys
import time
import unittest

from screenshare import system_network as sn
from screenshare import telemetry as tm

LINK = {
    "adapters": [
        {"Name": "Wi-Fi", "InterfaceDescription": "Intel(R) Wi-Fi 6 AX201", "InterfaceIndex": 12,
         "InterfaceGuid": "{AAAA}", "MacAddress": "AA-BB-CC-00-11-22", "LinkSpeed": "433.3 Mbps",
         "ReceiveLinkSpeed": 433300000, "TransmitLinkSpeed": 433300000, "HardwareInterface": True,
         "Virtual": False, "MtuSize": 1500, "FullDuplex": True, "Medium": "9", "Status": "Up",
         "MediaState": "Connected"},
        {"Name": "vEthernet (WSL)", "InterfaceDescription": "Hyper-V Virtual Ethernet Adapter",
         "InterfaceIndex": 30, "MacAddress": "00-15-5D-00-00-01", "LinkSpeed": "10 Gbps",
         "ReceiveLinkSpeed": 10000000000, "TransmitLinkSpeed": 10000000000, "HardwareInterface": False,
         "Virtual": True, "MtuSize": 1500, "Medium": "0", "Status": "Up", "MediaState": "Connected"},
        {"Name": "Ethernet", "InterfaceDescription": "Realtek PCIe GbE", "InterfaceIndex": 7,
         "Medium": "14", "Status": "Disconnected", "MediaState": "Disconnected", "LinkSpeed": "0 bps",
         "ReceiveLinkSpeed": 0, "TransmitLinkSpeed": 0, "HardwareInterface": True, "Virtual": False},
    ],
    "counters": [
        {"Name": "Wi-Fi", "InterfaceDescription": "Intel(R) Wi-Fi 6 AX201", "ReceivedBytes": 5000000,
         "SentBytes": 1000000, "ReceivedUnicastPackets": 4000, "SentUnicastPackets": 3000,
         "ReceivedMulticastPackets": 100, "ReceivedBroadcastPackets": 50, "SentMulticastPackets": 10,
         "SentBroadcastPackets": 5, "ReceivedDiscardedPackets": 2, "ReceivedPacketErrors": 1,
         "OutboundDiscardedPackets": 0, "OutboundPacketErrors": 0},
    ],
    "tcp": {"LocalAddress": "192.168.1.5", "LocalPort": 5000, "RemoteAddress": "192.168.1.9",
            "RemotePort": 50321, "OwningProcess": 4242, "State": "Established", "Process": "python"},
    "errors": {},
}


class Parsers(unittest.TestCase):
    def test_link_parse(self):
        out = sn.parse_link(LINK)
        ads = out["adapters"]["data"]
        wifi = ads[0]
        self.assertEqual(wifi["medium"], "wireless LAN (802.11)")     # Native802_11 = 9
        self.assertEqual(wifi["link_rx_bps"], 433300000)
        self.assertEqual(wifi["counters"]["rx_packets"], 4150)       # unicast + multicast + broadcast
        self.assertEqual(wifi["counters"]["tx_packets"], 3015)
        self.assertEqual(wifi["counters"]["rx_errors"], 1)
        self.assertIsNone(ads[1]["counters"])                         # no counters row: None, not 0
        self.assertIsNone(ads[2]["link_rx_bps"])                      # 0 bps reported = no rate
        self.assertEqual(out["tcp"]["data"][0]["state"], "Established")   # one object, not a list
        self.assertEqual(out["tcp"]["data"][0]["remote"], "192.168.1.9:50321")

    def test_listening_row_has_no_remote(self):
        out = sn.parse_link({"tcp": [{"LocalAddress": "0.0.0.0", "LocalPort": 5000, "RemoteAddress": "0.0.0.0",
                                      "RemotePort": 0, "State": "Listen", "OwningProcess": 5}], "errors": {}})
        self.assertEqual(out["tcp"]["data"][0]["remote"], "-")

    def test_medium_words(self):
        self.assertEqual(sn.medium_text("1"), "wireless LAN (802.11)")
        self.assertEqual(sn.medium_text(14), "Ethernet (802.3)")
        self.assertEqual(sn.medium_text("Native802_11"), "wireless LAN (802.11)")
        self.assertEqual(sn.medium_text("802.3"), "Ethernet (802.3)")
        self.assertEqual(sn.medium_text(None), "unknown")
        self.assertEqual(sn.medium_text("9"), "wireless LAN (802.11)")
        self.assertEqual(sn.medium_text("8"), "wireless WAN (mobile broadband)")
        self.assertEqual(sn.medium_text("77"), "NDIS medium 77")
        self.assertEqual(sn.medium_text("0"), "unspecified (software)")

    def test_errors_map_to_states(self):
        out = sn.parse_link({"errors": {"adapters": "Access is denied.",
                                        "tcp": "The term 'Get-NetTCPConnection' is not recognized as a name of a cmdlet"}})
        self.assertEqual(out["adapters"]["state"], tm.PERMISSION)
        self.assertEqual(out["tcp"]["state"], tm.UNSUPPORTED)
        self.assertEqual(sn.state_from_error("something odd"), tm.ERROR)

    def test_config_parse(self):
        res = {"addresses": [{"IPAddress": "192.168.1.5", "InterfaceIndex": 12, "InterfaceAlias": "Wi-Fi",
                              "PrefixLength": 24, "Family": "IPv4", "State": "Preferred"},
                             {"IPAddress": "fe80::1", "InterfaceIndex": 12, "InterfaceAlias": "Wi-Fi",
                              "PrefixLength": 64, "Family": "IPv6", "State": "Preferred"}],
               "ipif": {"InterfaceIndex": 12, "InterfaceAlias": "Wi-Fi", "NlMtu": 1500, "InterfaceMetric": 35,
                        "Family": "IPv4", "Dhcp": "Enabled", "Forwarding": "Disabled", "Connection": "Connected"},
               "routes": [{"DestinationPrefix": "0.0.0.0/0", "NextHop": "192.168.1.1", "InterfaceIndex": 12,
                           "RouteMetric": 0, "InterfaceMetric": 35, "Family": "IPv4", "Protocol": "NetMgmt"}],
               "neighbors": [{"IPAddress": "192.168.1.1", "LinkLayerAddress": "11-22-33-44-55-66",
                              "InterfaceIndex": 12, "Family": "IPv4", "State": "Reachable"}],
               "dns": [{"InterfaceIndex": 12, "InterfaceAlias": "Wi-Fi", "Family": "IPv4",
                        "ServerAddresses": "192.168.1.1"}],
               "udp": [{"LocalAddress": "0.0.0.0", "LocalPort": 5353, "OwningProcess": 9, "Process": None}],
               "errors": {"udp": None}}
        out = sn.parse_config(res)
        self.assertEqual(out["addresses"]["data"][1]["family"], "IPv6")
        self.assertEqual(out["ipif"]["data"][0]["mtu"], 1500)
        self.assertEqual(out["routes"]["data"][0]["protocol"], "NetMgmt")
        self.assertEqual(out["dns"]["data"][0]["servers"], ["192.168.1.1"])     # bare string -> list
        self.assertEqual(out["udp"]["data"][0]["process"], "pid 9")

    def test_missing_properties_become_none(self):
        out = sn.parse_config({"addresses": [{"IPAddress": "10.0.0.1"}], "errors": {}})
        row = out["addresses"]["data"][0]
        self.assertIsNone(row["prefix"])
        self.assertIsNone(row["state"])

    def test_ps_output_tolerance(self):
        data, err = sn.parse_ps_output("﻿warning line\n{\"a\": 1}\n".encode("utf-8"), b"", 0)
        self.assertEqual((data, err), ({"a": 1}, None))
        data, err = sn.parse_ps_output(b"", b"Access is denied\r\n", 1)
        self.assertIsNone(data)
        self.assertIn("denied", err)
        data, err = sn.parse_ps_output(b"not json", b"", 3)
        self.assertIsNone(data)
        self.assertIn("exit 3", err)


class Scripts(unittest.TestCase):
    def test_scripts_are_read_only_and_bounded(self):
        for script in (sn.link_script(5000), sn.config_script()):
            low = script.lower()
            for forbidden in ("set-", "new-", "remove-", "start-", "stop-", "invoke-", "restart-", "disable-", "enable-"):
                self.assertNotIn(forbidden, low)
            self.assertIn("convertto-json", low)
        self.assertIn("$p=5000;", sn.link_script(5000))

    def test_port_must_be_int(self):
        with self.assertRaises(ValueError):
            sn.link_script("5000; Remove-Item x")

    def test_encoded_command_roundtrip(self):
        text = "Get-NetAdapter | Select Name # é"
        self.assertEqual(base64.b64decode(sn.encode_command(text)).decode("utf-16-le"), text)


class Rates(unittest.TestCase):
    def test_first_sample_has_no_rate_then_rate(self):
        r = sn.RateTracker()
        self.assertEqual(r.update("a", {"x": 100}, 10.0), {"x": None})
        self.assertAlmostEqual(r.update("a", {"x": 300}, 12.0)["x"], 100.0)

    def test_counter_decrease_resets_baseline(self):
        r = sn.RateTracker()
        r.update("a", {"x": 1000}, 0.0)
        self.assertIsNone(r.update("a", {"x": 10}, 1.0)["x"])          # reset, no negative rate
        self.assertAlmostEqual(r.update("a", {"x": 60}, 2.0)["x"], 50.0)

    def test_interfaces_are_separate_and_none_values_safe(self):
        r = sn.RateTracker()
        r.update("a", {"x": 0, "y": None}, 0.0)
        r.update("b", {"x": 0}, 0.0)
        out = r.update("a", {"x": 10, "y": 5}, 1.0)
        self.assertEqual(out["x"], 10.0)
        self.assertIsNone(out["y"])
        self.assertIsNone(r.update("b", {"x": 0}, 0.0)["x"])           # zero elapsed

    def test_forget_missing(self):
        r = sn.RateTracker()
        r.update("a", {"x": 1}, 0.0)
        r.forget_missing(set())
        self.assertEqual(r.update("a", {"x": 5}, 1.0), {"x": None})


class Structures(unittest.TestCase):
    """Sizes follow the documented C structures (DWORD = 4 bytes)."""

    def test_ip_helper_sizes(self):
        self.assertEqual(ctypes.sizeof(sn.MibIpStats), 23 * 4)
        self.assertEqual(ctypes.sizeof(sn.MibTcpStats), 15 * 4)
        self.assertEqual(ctypes.sizeof(sn.MibUdpStats), 5 * 4)

    def test_ip_helper_mapping_fields_exist(self):
        for struct, mapping in ((sn.MibIpStats, sn._IP_MAP), (sn.MibTcpStats, sn._TCP_MAP), (sn.MibUdpStats, sn._UDP_MAP)):
            names = {f[0] for f in struct._fields_}
            self.assertTrue(set(mapping.values()) <= names)

    def test_struct_to_dict(self):
        s = sn.MibTcpStats()
        s.dwInSegs, s.dwRetransSegs = 77, 3
        d = sn.struct_to_dict(s, sn._TCP_MAP)
        self.assertEqual((d["in_segs"], d["retrans_segs"]), (77, 3))

    def test_wlan_layout_matches_derivation(self):
        """Offsets derived from the documented fields (4+4+512 bytes before the SSID)."""
        self.assertEqual(sn._WlanConnAttrs.wlanAssociationAttributes.offset, 520)
        self.assertEqual(sn._WlanAssoc.dot11Bssid.offset, 40)
        self.assertEqual(sn._WlanAssoc.dot11PhyType.offset, 48)
        self.assertEqual(sn._WlanAssoc.wlanSignalQuality.offset, 56)
        self.assertEqual(sn._WlanAssoc.ulTxRate.offset, 64)

    def test_wlan_parse_synthetic_buffer(self):
        attrs = sn._WlanConnAttrs()
        attrs.isState = 1
        a = attrs.wlanAssociationAttributes
        a.dot11Ssid.uSSIDLength = 4
        for i, b in enumerate(b"Home"):
            a.dot11Ssid.ucSSID[i] = b
        a.dot11PhyType, a.wlanSignalQuality, a.ulRxRate, a.ulTxRate = 10, 80, 433300, 286700
        out = sn.parse_wlan_connection(bytes(attrs), channel=36)
        self.assertEqual((out["state"], out["ssid"], out["phy"]), ("connected", "Home", "802.11ax (HE)"))
        self.assertEqual((out["signal_quality"], out["rx_kbps"], out["channel"]), (80, 433300, 36))
        self.assertIsNone(sn.parse_wlan_connection(b"short"))
        attrs.wlanAssociationAttributes.wlanSignalQuality = 999            # out of range: not shown
        self.assertIsNone(sn.parse_wlan_connection(bytes(attrs))["signal_quality"])

    @unittest.skipIf(sys.platform == "win32", "checks the non-Windows fallback")
    def test_ip_helper_unavailable_off_windows(self):
        out = sn.read_ip_helper(0.0)
        self.assertEqual({v["state"] for v in out.values()}, {tm.UNSUPPORTED})


class FakeRunner:
    def __init__(self, link=None, config=None, error=None, delay=0.0):
        self.link, self.config, self.error, self.delay = link, config, error, delay
        self.calls, self.killed = [], False

    def run(self, script, timeout):
        self.calls.append(script)
        time.sleep(self.delay)
        if self.error:
            return None, self.error
        return (self.link if "Get-NetAdapter " in script else self.config), None

    def kill(self):
        self.killed = True


def wait_until(pred, timeout=4.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.02)
    return pred()


class Collector(unittest.TestCase):
    FAST = {"link": 0.05, "config": 0.05, "api": 0.05}

    def test_windows_path_with_fake_runner_and_refcount(self):
        runner = FakeRunner(LINK, {"addresses": [], "errors": {}})
        c = sn.LocalCollector(runner=runner, platform="windows", periods=self.FAST, enable_wlan=False)
        self.assertFalse(c.running)
        c.acquire()
        c.acquire()
        self.assertTrue(wait_until(lambda: c.latest()["sections"].get("adapters", {}).get("state") == "ok"))
        raw = c.latest()
        self.assertEqual(raw["sections"]["adapters"]["data"][0]["name"], "Wi-Fi")
        self.assertIn(("if", "Intel(R) Wi-Fi 6 AX201"), raw["rates"])
        thread = c._thread
        c.release()
        self.assertTrue(c.running)                       # one holder left
        c.release()
        self.assertFalse(c.running)
        self.assertTrue(runner.killed)
        self.assertFalse(thread.is_alive())              # this collector's own thread has ended

    def test_failure_reasons_reach_sections(self):
        runner = FakeRunner(error="PowerShell did not finish within 12 s")
        c = sn.LocalCollector(runner=runner, platform="windows", periods=self.FAST, enable_wlan=False)
        c.acquire()
        try:
            self.assertTrue(wait_until(lambda: "adapters" in c.latest()["sections"]))
            sec = c.latest()["sections"]["adapters"]
            self.assertEqual(sec["state"], tm.UNAVAILABLE)
            self.assertIn("did not finish", sec["reason"])
        finally:
            c.release()

    def test_permission_error_is_reported(self):
        runner = FakeRunner(error="Access is denied")
        c = sn.LocalCollector(runner=runner, platform="windows", periods=self.FAST, enable_wlan=False)
        c.acquire()
        try:
            self.assertTrue(wait_until(lambda: "adapters" in c.latest()["sections"]))
            self.assertEqual(c.latest()["sections"]["adapters"]["state"], tm.PERMISSION)
        finally:
            c.release()

    def test_slow_job_backs_off(self):
        runner = FakeRunner(LINK, {"errors": {}}, delay=0.15)
        c = sn.LocalCollector(runner=runner, platform="windows", periods={"link": 0.01, "config": 0.01, "api": 0.01},
                              enable_wlan=False)
        c.acquire()
        try:
            time.sleep(1.2)
        finally:
            c.release()
        link_calls = sum(1 for s in runner.calls if "Get-NetAdapter " in s)
        self.assertLessEqual(link_calls, 3)              # waits >= 4x the 0.15 s job, not every 0.01 s

    def test_unknown_platform_is_unsupported_not_empty(self):
        c = sn.LocalCollector(platform="plan9", periods=self.FAST)
        c.acquire()
        try:
            self.assertTrue(wait_until(lambda: "adapters" in c.latest()["sections"]))
            self.assertEqual(c.latest()["sections"]["adapters"]["state"], tm.UNSUPPORTED)
        finally:
            c.release()

    @unittest.skipUnless(sys.platform.startswith("linux"), "development platform fallback")
    def test_linux_fallback_reads_real_counters_and_rates(self):
        c = sn.LocalCollector(periods={"link": 0.1, "config": 0.2, "api": 0.1})
        c.acquire()
        try:
            self.assertTrue(wait_until(lambda: any(v for k, v in c.latest()["rates"].items() if k[0] == "if"
                                                   and v.get("rx_bytes") is not None), 6))
            raw = c.latest()
            self.assertEqual(raw["sections"]["adapters"]["state"], "ok")
            self.assertEqual(raw["sections"]["wlan"]["state"], tm.UNSUPPORTED)
            self.assertIn("IPv4", raw["sections"]["ip"]["data"])
        finally:
            c.release()


if __name__ == "__main__":
    unittest.main()
