"""Five-layer snapshot (model) and its text (view): honest statuses, scopes, meanings.

The raw collector data used here is SYNTHETIC (shaped like the real collector output);
see test_system_network.py for the note about fixtures."""
import json
import unittest

from screenshare import netstack_model as nm
from screenshare import netstack_view as nv
from screenshare import system_network as sn
from screenshare import telemetry as tm
from tests.test_system_network import LINK

WIN_TCP = {"source": "windows", "rtt_ms": 1.5, "cwnd": 14600, "snd_wnd": 65535, "in_flight": 2048,
           "retrans": 1460, "retrans_unit": "bytes", "fast_retrans": 1, "dup_acks": 3, "timeouts": 0,
           "state": 4, "mss": 1460, "conn_ms": 5000, "timestamps": True, "min_rtt_ms": 0.9,
           "rcv_wnd": 131072, "rcv_buf": 65536, "bytes_out": 9000, "bytes_in": 400, "reordered": 0,
           "syn_retrans": 0}
LINUX_TCP = dict(WIN_TCP, source="linux", rtt_ms=2.0, state=None, snd_wnd=None, rcv_wnd=None, rcv_buf=None,
                 fast_retrans=None, dup_acks=None, timeouts=None, conn_ms=None, timestamps=None,
                 min_rtt_ms=None, bytes_out=None, bytes_in=None, reordered=None, syn_retrans=None,
                 retrans_unit="segments")
ROW = {"id": "v1", "name": "Laptop B", "peer": "192.168.1.9:50321", "seconds": 12.0, "frames": 60,
       "bytes": 600000, "skipped": 2, "rtt_ms": 2.5, "tcp": WIN_TCP}


def raw_windows(wlan=True):
    link = sn.parse_link(LINK)
    cfg = sn.parse_config({
        "addresses": [{"IPAddress": "192.168.1.5", "InterfaceIndex": 12, "InterfaceAlias": "Wi-Fi",
                       "PrefixLength": 24, "Family": "IPv4", "State": "Preferred"}],
        "ipif": [{"InterfaceIndex": 12, "InterfaceAlias": "Wi-Fi", "NlMtu": 1500, "InterfaceMetric": 35,
                  "Family": "IPv4", "Dhcp": "Enabled", "Forwarding": "Disabled", "Connection": "Connected"}],
        "routes": [{"DestinationPrefix": "224.0.0.0/4", "NextHop": "0.0.0.0", "InterfaceIndex": 12,
                    "RouteMetric": 256, "InterfaceMetric": 35, "Family": "IPv4", "Protocol": "Local"},
                   {"DestinationPrefix": "0.0.0.0/0", "NextHop": "192.168.1.1", "InterfaceIndex": 12,
                    "RouteMetric": 0, "InterfaceMetric": 35, "Family": "IPv4", "Protocol": "NetMgmt"}],
        "neighbors": [{"IPAddress": "192.168.1.1", "LinkLayerAddress": "11-22-33-44-55-66", "InterfaceIndex": 12,
                       "Family": "IPv4", "State": "Reachable"},
                      {"IPAddress": "224.0.0.22", "LinkLayerAddress": "01-00-5E-00-00-16", "InterfaceIndex": 12,
                       "Family": "IPv4", "State": "Permanent"}],
        "dns": [{"InterfaceIndex": 12, "InterfaceAlias": "Wi-Fi", "Family": "IPv4", "ServerAddresses": ["8.8.8.8"]}],
        "udp": [{"LocalAddress": "0.0.0.0", "LocalPort": 5353, "OwningProcess": 9, "Process": "svchost"}],
        "errors": {}})
    sections = {k: dict(v, t=100.0) for k, v in {**link, **cfg}.items()}
    sections["ip"] = sn.section("ok", {"IPv4": {"in_receives": 1000, "out_requests": 900, "in_delivers": 990,
                                                 "forw_datagrams": 0, "in_hdr_errors": 0, "in_addr_errors": 0,
                                                 "in_unknown_protos": 0, "in_discards": 0, "out_discards": 0,
                                                 "out_no_routes": 0, "reasm_oks": 0, "reasm_fails": 0,
                                                 "frag_oks": 0, "frag_fails": 0}}, now=100.0)
    sections["tcp_stats"] = sn.section("ok", {"IPv4": {"curr_estab": 12, "in_segs": 5000, "out_segs": 4000,
                                                        "retrans_segs": 7, "active_opens": 1, "passive_opens": 2,
                                                        "attempt_fails": 0, "estab_resets": 0, "in_errs": 0,
                                                        "out_rsts": 1}}, now=100.0)
    sections["udp_stats"] = sn.section("ok", {"IPv4": {"in_datagrams": 10, "out_datagrams": 9, "no_ports": 0,
                                                       "in_errors": 0}}, now=100.0)
    sections["wlan"] = sn.section("ok", [{"description": "Intel(R) Wi-Fi 6 AX201", "state": "connected",
                                          "ssid": "Home", "phy": "802.11ax (HE)", "signal_quality": 80,
                                          "rx_kbps": 433300, "tx_kbps": 286700, "channel": 36}], now=100.0) \
        if wlan else sn.section(tm.UNSUPPORTED, reason="no wireless interface on this computer")
    rates = {("if", "Intel(R) Wi-Fi 6 AX201"): {"rx_bytes": 2048.0, "tx_bytes": 512.0, "rx_packets": 10.0, "tx_packets": None},
             ("tcp_stats", "IPv4"): {"in_segs": 50.0, "out_segs": 40.0, "retrans_segs": 0.0}}
    return {"platform": "windows", "mono": 102.0, "sections": sections, "rates": rates, "jobs": {}, "running": True}


HOST_APP = {"sharing": True, "viewers": [ROW], "fps": 5.0, "kbps": 12.0, "controller": None, "pending": None,
            "frame_size": (1280, 720), "port": 5000}
VIEW_APP = {"state": "view_only", "connected": True, "host": "192.168.1.5:5000", "local": None, "seconds": 30.0,
            "frames": 150, "bytes": 3000000, "fps": 5.0, "kbps": 100.0, "bad_frames": 0,
            "frame_size": (1280, 720), "tcp": WIN_TCP}


def by_id(layer):
    return {m["id"]: m for m in layer["metrics"]}


class Honesty(unittest.TestCase):
    def snapshots(self):
        yield nm.build_snapshot("host", raw_windows(), HOST_APP, 102.0, "192.168.1.5", "192.168.1.9")
        yield nm.build_snapshot("viewer", raw_windows(), VIEW_APP, 102.0, "192.168.1.9", "192.168.1.5")
        yield nm.build_snapshot("host", None, {"sharing": False, "viewers": []}, 0.0)
        yield nm.build_snapshot("viewer", None, {"connected": False, "state": "disconnected"}, 0.0)
        yield nm.build_snapshot("host", raw_windows(False), HOST_APP, 102.0, "127.0.0.1", "127.0.0.1")

    def test_available_always_has_a_value_and_unavailable_a_reason(self):
        for snap in self.snapshots():
            for lname, layer in snap["layers"].items():
                for m in layer["metrics"]:
                    if m["status"] == tm.AVAILABLE:
                        self.assertIsNotNone(m["value"], m["id"])
                    else:
                        self.assertIsNone(m["value"], m["id"])
                        self.assertTrue(m.get("reason"), "%s has no reason" % m["id"])
                    self.assertTrue(m["source"] and m["scope"], m["id"])
                    self.assertIn(m["scope"], nv.SCOPE_TEXT, m["id"])

    def test_every_metric_has_a_meaning(self):
        for snap in self.snapshots():
            for layer in snap["layers"].values():
                for m in layer["metrics"]:
                    self.assertTrue(nv.meaning(m["id"]), "no meaning for " + m["id"])

    def test_snapshot_survives_the_wire_and_fits(self):
        for snap in self.snapshots():
            msg = tm.fit(tm.envelope("host", 1, snap))
            self.assertLessEqual(tm.encoded_size(msg), 40 * 1024)
            parsed = tm.parse_message(json.loads(json.dumps(msg)))
            self.assertEqual(set(parsed["layers"]), set(nv.LAYER_ORDER))
            for key, layer in snap["layers"].items():       # nothing lost or invented by the wire
                self.assertEqual([m["id"] for m in parsed["layers"][key]["metrics"]],
                                 [m["id"] for m in layer["metrics"]])


class Application(unittest.TestCase):
    def test_host_values_come_from_the_given_counters(self):
        m = by_id(nm.application_layer("host", dict(HOST_APP, viewer_total=2)))
        self.assertEqual((m["app.viewers"]["value"], m["app.frames"]["value"], m["app.bytes"]["value"]), (2, 60, 600000))
        self.assertEqual(m["app.rtt"]["value"], 2.5)
        self.assertEqual(m["app.frame_size"]["value"], "1280 x 720")

    def test_idle_host_has_no_numbers_instead_of_zeros(self):
        m = by_id(nm.application_layer("host", {"sharing": False, "viewers": []}))
        for key in ("app.frames", "app.fps", "app.rtt", "app.port"):
            self.assertIsNone(m[key]["value"], key)
        self.assertEqual(m["app.viewers"]["value"], 0)       # a real count of zero Viewers

    def test_disconnected_viewer(self):
        m = by_id(nm.application_layer("viewer", {"connected": False, "state": "disconnected"}))
        self.assertEqual(m["app.frames"]["status"], tm.DISCONNECTED)
        self.assertEqual(m["app.state"]["value"], "disconnected")


class Transport(unittest.TestCase):
    def test_host_tcp_table_and_hostwide_scope(self):
        lay = nm.transport_layer("host", HOST_APP, raw_windows(), 102.0)
        row = lay["tables"]["viewer_tcp"]["rows"][0]
        self.assertEqual((row[1], row[2], row[5]), ("ESTABLISHED", 1460, 14600))
        m = by_id(lay)
        self.assertEqual(m["tcpw.in_segs"]["scope"], "host_wide")
        self.assertEqual(m["tcpw.in_segs_rate"]["value"], 50.0)
        self.assertEqual(m["tcpw.curr_estab"]["value"], 12)
        self.assertEqual(lay["tables"]["os_tcp"]["rows"][0][2], "Established")

    def test_viewer_windows_tcp_info(self):
        m = by_id(nm.transport_layer("viewer", VIEW_APP, raw_windows(), 102.0))
        self.assertEqual((m["tcp.cwnd"]["value"], m["tcp.rtt"]["value"], m["tcp.state"]["value"]),
                         (14600, 1.5, "ESTABLISHED"))
        self.assertEqual(m["tcp.cwnd"]["scope"], "per_connection")

    def test_linux_tcp_info_missing_fields_are_unsupported_not_zero(self):
        m = by_id(nm.transport_layer("viewer", dict(VIEW_APP, tcp=LINUX_TCP), raw_windows(), 102.0))
        self.assertEqual(m["tcp.rtt"]["value"], 2.0)
        for key in ("tcp.snd_wnd", "tcp.dup_acks", "tcp.retrans", "tcp.state"):
            self.assertEqual(m[key]["status"], tm.UNSUPPORTED, key)
            self.assertIsNone(m[key]["value"])

    def test_no_tcp_info_and_not_connected(self):
        m = by_id(nm.transport_layer("viewer", dict(VIEW_APP, tcp=None), raw_windows(), 102.0))
        self.assertEqual(m["tcp.rtt"]["status"], tm.UNAVAILABLE)
        m = by_id(nm.transport_layer("viewer", {"connected": False}, raw_windows(), 102.0))
        self.assertEqual(m["tcp.rtt"]["status"], tm.DISCONNECTED)

    def test_second_sample_needed_for_rate(self):
        raw = raw_windows()
        raw["rates"] = {}
        m = by_id(nm.transport_layer("host", HOST_APP, raw, 102.0))
        self.assertEqual(m["tcpw.in_segs_rate"]["status"], tm.PENDING)
        self.assertIsNone(m["tcpw.in_segs_rate"]["value"])

    def test_collector_not_running_is_pending_not_zero(self):
        m = by_id(nm.transport_layer("host", HOST_APP, None, 0.0))
        self.assertEqual(m["tcpw.in_segs"]["status"], tm.PENDING)


class Adapters(unittest.TestCase):
    def test_selection_by_local_ip(self):
        ad, note = nm.select_adapter(raw_windows(), "192.168.1.5", "192.168.1.9")
        self.assertEqual(ad["name"], "Wi-Fi")
        self.assertIsNone(note)

    def test_self_connection_selects_no_adapter(self):
        for local, peer in (("127.0.0.1", "127.0.0.1"), ("192.168.1.5", "192.168.1.5")):
            ad, note = nm.select_adapter(raw_windows(), local, peer)
            self.assertIsNone(ad)
            self.assertIn("inside this computer", note)

    def test_unknown_address_and_no_connection(self):
        ad, note = nm.select_adapter(raw_windows(), "10.9.9.9", "10.9.9.8")
        self.assertIsNone(ad)
        self.assertIn("10.9.9.9", note)
        self.assertIn("No connection", nm.select_adapter(raw_windows(), None, None)[1])

    def test_guess_is_labelled(self):
        ad, note = nm.select_adapter(raw_windows(), "192.168.1.5", None, guess=True)
        self.assertEqual(ad["name"], "Wi-Fi")
        self.assertIn("No Viewer is connected", note)


class Lower(unittest.TestCase):
    def snap(self, local="192.168.1.5", peer="192.168.1.9", raw=None):
        return nm.build_snapshot("host", raw or raw_windows(), HOST_APP, 102.0, local, peer)["layers"]

    def test_network_layer(self):
        lay = self.snap()["network"]
        m = by_id(lay)
        self.assertEqual((m["net.gateway"]["value"], m["net.mtu"]["value"], m["net.dns"]["value"]),
                         ("192.168.1.1", 1500, "8.8.8.8"))
        self.assertEqual(m["ip4.in_receives"]["scope"], "host_wide")
        prefixes = [r[0] for r in lay["tables"]["routes"]["rows"]]
        self.assertEqual(prefixes, ["0.0.0.0/0"])                  # multicast route filtered out
        self.assertEqual(len(lay["tables"]["neighbors"]["rows"]), 1)
        self.assertTrue(any("does not prove" in n for n in lay["notes"]))

    def test_route_metric_without_interface_metric_is_not_zero(self):
        raw = raw_windows()
        for r in raw["sections"]["routes"]["data"]:
            if r["prefix"] == "0.0.0.0/0":
                r["if_metric"] = None              # the source did not report it
        lay = self.snap(raw=raw)["network"]
        row = next(r for r in lay["tables"]["routes"]["rows"] if r[0] == "0.0.0.0/0")
        self.assertIsNone(row[3])                  # unknown metric -> dash, never 0
        self.assertEqual(nv.table_cell(row[3]), nv.DASH)
        self.assertEqual(by_id(lay)["net.gateway"]["value"], "192.168.1.1")

    def test_datalink_layer(self):
        lay = self.snap()["datalink"]
        m = by_id(lay)
        self.assertEqual(m["dl.mac"]["value"], "AA-BB-CC-00-11-22")
        self.assertEqual(m["dl.rx_bytes"]["value"], 5000000)
        self.assertEqual(m["dl.rx_bytes_rate"]["value"], 2048.0)
        self.assertEqual(m["dl.tx_packets_rate"]["status"], tm.PENDING)
        self.assertEqual(m["dl.rx_errors"]["scope"], "interface")
        self.assertEqual(len(lay["tables"]["adapters"]["rows"]), 3)
        self.assertTrue(any("link-layer error check" in n for n in lay["notes"]))

    def test_self_connection_has_no_interface_metrics(self):
        lay = self.snap("127.0.0.1", "127.0.0.1")
        self.assertNotIn("dl.rx_bytes", by_id(lay["datalink"]))
        self.assertEqual(by_id(lay["datalink"])["dl.adapter"]["status"], tm.UNAVAILABLE)
        self.assertEqual(by_id(lay["physical"])["phy.medium"]["status"], tm.UNAVAILABLE)

    def test_virtual_adapter_without_counters_says_so(self):
        raw = raw_windows()
        raw["sections"]["addresses"]["data"].append(
            {"ip": "172.20.0.1", "index": 30, "alias": "vEthernet (WSL)", "prefix": 20, "family": "IPv4", "state": "Preferred"})
        m = by_id(self.snap("172.20.0.1", "172.20.0.9", raw)["datalink"])
        self.assertEqual(m["dl.rx_bytes"]["status"], tm.UNAVAILABLE)
        self.assertIsNone(m["dl.rx_bytes"]["value"])

    def test_physical_wifi(self):
        m = by_id(self.snap()["physical"])
        self.assertEqual((m["phy.ssid"]["value"], m["phy.phy"]["value"], m["phy.channel"]["value"]),
                         ("Home", "802.11ax (HE)", 36))
        self.assertEqual(m["phy.quality"]["value"], 80)
        self.assertEqual(m["phy.rssi"]["value"], -60)              # -100 + 80/2, flagged as derived
        self.assertIn("derived", m["phy.rssi"]["source"])
        self.assertEqual(m["phy.rx_rate"]["value"], 433.3)
        self.assertEqual(m["phy.rx_rate"]["unit"], "Mbit/s")
        self.assertEqual(m["phy.kind"]["value"], "physical hardware")

    def test_physical_wired_selected_has_no_wifi_claims(self):
        raw = raw_windows()
        raw["sections"]["adapters"]["data"][0]["medium"] = "Ethernet (802.3)"
        m = by_id(self.snap(raw=raw)["physical"])
        self.assertEqual(m["phy.ssid"]["status"], tm.UNSUPPORTED)
        self.assertNotIn("phy.quality", m)

    def test_no_wireless_interface(self):
        raw = raw_windows(wlan=False)
        raw["sections"]["adapters"]["data"][0]["medium"] = "wireless LAN (802.11)"
        m = by_id(self.snap(raw=raw)["physical"])
        self.assertEqual(m["phy.ssid"]["status"], tm.UNSUPPORTED)

    def test_failed_source_status_is_carried(self):
        raw = raw_windows()
        raw["sections"]["ip"] = sn.section(tm.PERMISSION, reason="access denied")
        m = by_id(self.snap(raw=raw)["network"])
        self.assertEqual(m["ip4.in_receives"]["status"], tm.PERMISSION)
        self.assertEqual(m["ip4.in_receives"]["reason"], "access denied")


class Fixes(unittest.TestCase):
    def test_tcp_state_numbers_count_from_zero(self):
        from screenshare import tcpstats
        self.assertEqual(tcpstats.TCP_STATES[0], "CLOSED")
        self.assertEqual(tcpstats.TCP_STATES[4], "ESTABLISHED")
        self.assertEqual(len(tcpstats.TCP_STATES), 11)

    def test_a_guessed_lan_address_is_labelled_as_a_guess(self):
        lay = nm.network_layer(None, None, "no connection", "192.168.1.9", 1.0, primary_is_guess=True)
        m = {x["id"]: x for x in lay["metrics"]}["net.local_ip"]
        self.assertIn("guess", m["label"])
        self.assertNotEqual(m["scope"], "per_connection")
        real = nm.network_layer(None, None, "x", "192.168.1.9", 1.0)
        self.assertEqual({x["id"]: x for x in real["metrics"]}["net.local_ip"]["scope"], "per_connection")

    def test_connected_but_unresolved_adapter_is_not_called_disconnected(self):
        snap = nm.build_snapshot("viewer", None, {"connected": True, "state": "view_only"}, 1.0,
                                 primary_ip="10.0.0.2", peer_ip="10.0.0.1")
        dl = {x["id"]: x for x in snap["layers"]["datalink"]["metrics"]}["dl.adapter"]
        self.assertNotEqual(dl["status"], "disconnected")


class View(unittest.TestCase):
    def test_value_text(self):
        def mk(v, unit, status=tm.AVAILABLE):
            return tm.metric("x", "X", v, unit, "s", "host_wide", status)
        self.assertEqual(nv.value_text(mk(1536, "bytes")), ("1.5 KiB", ""))
        self.assertEqual(nv.value_text(mk(2.0, "ms")), ("2.00", "ms"))
        self.assertEqual(nv.value_text(mk(1234567, "packets")), ("1,234,567", "packets"))
        self.assertEqual(nv.value_text(mk(90, "s")), ("1:30", ""))
        self.assertEqual(nv.value_text(mk(0, "frames")), ("0", "frames"))          # a real zero stays zero
        self.assertEqual(nv.value_text(mk(None, "ms", tm.PENDING)), ("Measuring...", ""))
        self.assertEqual(nv.value_text(mk(None, "ms", tm.PERMISSION)), ("Permission required", ""))
        self.assertEqual(nv.value_text(mk(None, "ms", tm.UNSUPPORTED)), ("Not supported", ""))
        self.assertEqual(nv.value_text(mk(None, "ms", tm.UNAVAILABLE)), ("N/A", ""))
        self.assertEqual(nv.value_text(mk(True, "")), ("yes", ""))

    def test_freshness_text(self):
        self.assertEqual(nv.freshness_text("none", None), "Waiting for first data")
        self.assertEqual(nv.freshness_text("live", 1.24), "Live - updated 1.2 s ago")
        self.assertEqual(nv.freshness_text("stale", 14.0), "Stale - last update 14 s ago")

    def test_export_lists_source_scope_unit_for_every_metric(self):
        snap = nm.build_snapshot("host", raw_windows(), HOST_APP, 102.0, "192.168.1.5", "192.168.1.9")
        text = nv.export_text("T", snap)
        for layer in snap["layers"].values():
            for m in layer["metrics"]:
                self.assertIn(m["label"], text)
        self.assertIn("scope: host_wide", text)
        self.assertIn("== Physical layer (PDU:", text)
        self.assertIn("TCP_INFO", text)

    def test_table_cells(self):
        self.assertEqual(nv.table_cell(None), "—")
        self.assertEqual(nv.table_cell(2.50), "2.5")
        self.assertEqual(nv.table_cell(1234567), "1,234,567")
        self.assertEqual(nv.table_cell(True), "yes")

    def test_five_layers_top_down(self):
        self.assertEqual(nv.LAYER_ORDER, ("application", "transport", "network", "datalink", "physical"))
        self.assertEqual([l[1] for l in nv.LAYERS], ["Application", "Transport", "Network", "Data Link", "Physical"])
        self.assertNotIn("Module", repr(nv.LAYERS))

    def test_dhcp_wording_does_not_claim_the_address_came_from_dhcp(self):
        # Get-NetIPInterface only says DHCP is enabled on the interface.
        text = nv.meaning("net.dhcp").lower()
        self.assertIn("enabled", text)
        self.assertIn("does not prove", text)

    def test_adapter_mtu_is_described_as_the_mtu_not_a_frame_payload(self):
        text = nv.meaning("dl.mtu").lower()
        self.assertIn("without fragmentation", text)
        self.assertNotIn("frame payload", text)


class DashboardRedesignView(unittest.TestCase):
    """Pure-function tests for the state-aware remote status and the honest layer summary."""

    def entry(self, state, age=2.5, parsed=True):
        return {"state": state, "age": age, "parsed": {"layers": {}} if parsed else None,
                "freshness": "live" if state == "live" else "stale"}

    def test_remote_status_is_state_aware(self):
        live = nv.remote_status(self.entry("live", 2.5))
        self.assertEqual((live["state"], live["text"]), ("live", "Live - updated 2.5 s ago"))
        gone = nv.remote_status(self.entry("disconnected", 2.5))
        self.assertNotIn("Live", gone["text"])                       # was the defect
        self.assertIn("Disconnected", gone["text"])
        self.assertIn("last data", gone["text"])
        stale = nv.remote_status(self.entry("stale", 14.0))
        self.assertEqual(stale["text"], "Stale - last update 14 s ago")
        self.assertTrue(nv.remote_status(self.entry("withheld", None, False))["text"].startswith("Withheld"))
        self.assertEqual(nv.remote_status(self.entry("waiting", None, False))["text"], "Waiting for first data")

    def test_every_state_has_a_distinct_shape_for_non_colour_cues(self):
        shapes = {s: nv.remote_status(self.entry(s))["shape"] for s in ("live", "stale", "disconnected", "error")}
        self.assertEqual(len(set(shapes.values())), 4)

    def test_layer_summary_counts_tables(self):
        layer = {"metrics": [], "tables": {"routes": {}, "neighbors": {}}}
        self.assertEqual(nv.layer_summary(layer), "2 tables, no single values")
        one = {"metrics": [], "tables": {"routes": {}}}
        self.assertEqual(nv.layer_summary(one), "1 table, no single values")
        none = {"metrics": [], "tables": {}}
        self.assertEqual(nv.layer_summary(none), "nothing to show")
        mixed = {"metrics": [{"status": tm.AVAILABLE}, {"status": tm.UNAVAILABLE}], "tables": {"a": {}}}
        self.assertEqual(nv.layer_summary(mixed), "1 of 2 values available, 1 table")

    def test_long_millisecond_values_are_shown_as_durations(self):
        m = tm.metric("tcp.conn_ms", "Connection age", 440636, "ms", "s", "per_connection", tm.AVAILABLE)
        self.assertEqual(nv.value_text(m), ("7:20", ""))              # was "440636.00 ms"
        rtt = tm.metric("tcp.rtt", "RTT", 2.0, "ms", "s", "per_connection", tm.AVAILABLE)
        self.assertEqual(nv.value_text(rtt), ("2.00", "ms"))          # small values unchanged


if __name__ == "__main__":
    unittest.main()
