"""v4 dashboard: consistent wording, IPv6 / TTL / forwarding counters, derived address columns,
honest header and same-computer notice, live-graph history, and the table-width fix.

The raw collector data is SYNTHETIC (shaped like the real collector output) exactly as in
test_netstack_model_view.py; the app itself never fabricates values."""
import copy
import json
import os
import tempfile
import time
import unittest

try:
    import tkinter as tk
    _r = tk.Tk()
    _r.destroy()
    HAVE_TK = True
except Exception:
    HAVE_TK = False

from screenshare import netstack_model as nm
from screenshare import netstack_view as nv
from screenshare import system_network as sn
from screenshare import telemetry as tm
from screenshare import trends
from tests.test_netstack_model_view import HOST_APP, ROW, VIEW_APP, by_id, raw_windows
from tests.test_stack_dashboard_gui import Dashboard as GuiBase, walk, texts

V4 = {"in_receives": 1000, "out_requests": 900, "in_delivers": 990, "forw_datagrams": 0, "in_hdr_errors": 0,
      "in_addr_errors": 0, "in_unknown_protos": 0, "in_discards": 0, "out_discards": 0, "out_no_routes": 0,
      "reasm_oks": 0, "reasm_fails": 0, "frag_oks": 0, "frag_fails": 0, "default_ttl": 128, "forwarding": 2}
V6 = {"in_receives": 200, "out_requests": 150, "in_delivers": 190, "forw_datagrams": 0, "in_hdr_errors": 1,
      "in_addr_errors": 2, "in_discards": 0, "out_discards": 0, "out_no_routes": 3, "frag_oks": 0, "reasm_oks": 0,
      "default_ttl": 64, "forwarding": 2}


def raw_with_ip(ipv4=V4, ipv6=V6):
    raw = copy.deepcopy(raw_windows())
    data = {"IPv4": dict(ipv4)}
    if ipv6 is not None:
        data["IPv6"] = dict(ipv6)
    raw["sections"]["ip"] = sn.section("ok", data, now=100.0)
    raw["rates"][("ip", "IPv6")] = {"in_receives": 3.5, "out_requests": 2.0}
    return raw


def network(raw, **kw):
    snap = nm.build_snapshot("host", raw, HOST_APP, 102.0, kw.get("primary", "192.168.1.5"), kw.get("peer", "192.168.1.9"))
    return snap["layers"]["network"]


class Wording(unittest.TestCase):
    def test_encapsulation_uses_the_textbook_unit_names(self):
        self.assertEqual(nv.ENCAPSULATION, ("Application message", "TCP segment", "IP datagram",
                                            "Data-link frame", "Bits on the medium"))
        self.assertNotIn("IP packet", nv.ENCAPSULATION)

    def test_layer_table_matches_the_strip_and_never_prints_course_names(self):
        pdus = {l[0]: l[2] for l in nv.LAYERS}
        self.assertEqual(pdus["network"], "IP datagram")
        text = repr(nv.LAYERS) + repr(nv.ENCAPSULATION) + repr(nv.METRIC_INFO)
        for word in ("Module", "BCS502", "VTU", "syllabus", "Lab "):
            self.assertNotIn(word, text)

    def test_application_tab_names_the_protocols_it_does_not_use(self):
        cannot = {l[0]: l[4] for l in nv.LAYERS}["application"]
        for name in ("HTTP", "FTP", "DNS", "TELNET", "SSH"):
            self.assertIn(name, cannot)

    def test_new_metrics_have_meanings(self):
        for mid in ("ip4.default_ttl", "ip4.forwarding", "ip6.default_ttl", "ip6.forwarding", "ip6.in_receives",
                    "ip6.in_receives_rate", "ip6.out_no_routes"):
            self.assertTrue(nv.meaning(mid), mid)


class AddressDescription(unittest.TestCase):
    def test_ipv4_cases(self):
        cases = {
            ("192.168.164.112", 24): ("255.255.255.0", "192.168.164.0/24", "C", "private"),
            ("127.0.0.1", 8): ("255.0.0.0", "127.0.0.0/8", "A", "loopback"),
            ("169.254.126.95", 16): ("255.255.0.0", "169.254.0.0/16", "B", "link-local"),
            ("172.20.0.1", 20): ("255.255.240.0", "172.20.0.0/20", "B", "private"),
            ("8.8.8.8", 32): ("255.255.255.255", "8.8.8.8/32", "A", "public"),
            ("224.0.0.251", 4): ("240.0.0.0", "224.0.0.0/4", "D", "multicast"),
            ("0.0.0.0", 0): ("0.0.0.0", "0.0.0.0/0", "A", "unspecified"),
            ("100.64.1.1", 10): ("255.192.0.0", "100.64.0.0/10", "A", "special use"),
        }
        for (ip, prefix), want in cases.items():
            self.assertEqual(nm.describe_address(ip, prefix, "IPv4"), want, ip)

    def test_class_boundaries(self):
        letters = [nm.describe_address(ip, 8, "IPv4")[2] for ip in
                   ("127.255.0.1", "128.0.0.1", "191.255.0.1", "192.0.0.1", "223.255.0.1", "224.0.0.1", "239.0.0.1",
                    "240.0.0.1", "255.0.0.1")]
        self.assertEqual(letters, ["A", "B", "B", "C", "C", "D", "D", "E", "E"])

    def test_ipv6_cases_have_no_mask_or_class(self):
        cases = {
            "fe80::419c:c5fa:d4bc:81f8%16": ("fe80::/64", "link-local"),
            "::1": ("::1/128", "loopback"),
            "fd12:3456::1": ("fd12:3456::/64", "private (unique local)"),
            "2409:4071:4e8c:4a5a::35": ("2409:4071:4e8c:4a5a::/64", "public"),
        }
        for ip, (network_, kind) in cases.items():
            prefix = 128 if ip == "::1" else 64
            mask, net, cls, got = nm.describe_address(ip, prefix, "IPv6")
            self.assertIsNone(mask)
            self.assertIsNone(cls)
            self.assertEqual((net, got), (network_, kind), ip)

    def test_bad_input_gives_nothing_instead_of_a_guess(self):
        for ip, prefix in (("not an ip", 24), ("192.168.1.1", "x"), ("192.168.1.1", 99), (None, 24), ("", 8)):
            self.assertEqual(nm.describe_address(ip, prefix, "IPv4"), (None, None, None, None), (ip, prefix))

    def test_address_table_carries_the_derived_columns(self):
        layer = network(raw_with_ip())
        tab = layer["tables"]["addresses"]
        self.assertEqual(tab["columns"], ["Interface", "Address", "Prefix", "Subnet mask", "Network", "Class",
                                          "Type", "Family", "State", "Used by app"])
        row = next(r for r in tab["rows"] if r[1] == "192.168.1.5")
        self.assertEqual(row[2:8], [24, "255.255.255.0", "192.168.1.0/24", "C", "private", "IPv4"])
        self.assertEqual(row[-1], "yes")
        self.assertTrue(any("worked out from each address" in n for n in layer["notes"]))


class IpCounters(unittest.TestCase):
    def test_ttl_forwarding_and_ipv6_are_real_values_from_the_ip_statistics(self):
        m = by_id(network(raw_with_ip()))
        self.assertEqual((m["ip4.default_ttl"]["value"], m["ip4.default_ttl"]["unit"]), (128, "hops"))
        self.assertEqual(m["ip4.forwarding"]["value"], "disabled")
        self.assertEqual(m["ip6.default_ttl"]["value"], 64)
        self.assertEqual(m["ip6.in_receives"]["value"], 200)
        self.assertEqual(m["ip6.in_receives"]["scope"], "host_wide")
        self.assertEqual(m["ip6.in_receives_rate"]["value"], 3.5)
        self.assertEqual(m["ip6.out_no_routes"]["value"], 3)
        self.assertEqual(m["ip6.in_addr_errors"]["value"], 2)

    def test_forwarding_on_is_reported_as_enabled(self):
        m = by_id(network(raw_with_ip(ipv4=dict(V4, forwarding=1))))
        self.assertEqual(m["ip4.forwarding"]["value"], "enabled")

    def test_unknown_forwarding_value_or_missing_ttl_is_left_out_not_invented(self):
        v4 = {k: v for k, v in V4.items() if k != "default_ttl"}
        m = by_id(network(raw_with_ip(ipv4=dict(v4, forwarding=0))))
        self.assertNotIn("ip4.default_ttl", m)
        self.assertNotIn("ip4.forwarding", m)

    def test_without_ipv6_data_there_are_no_ipv6_cards_and_a_note_says_why(self):
        layer = network(raw_with_ip(ipv6=None))
        self.assertFalse([m for m in layer["metrics"] if m["id"].startswith("ip6.")])
        self.assertTrue(any(n.startswith("IPv6 counters:") for n in layer["notes"]))

    def test_ip_section_unavailable_adds_no_ipv6_note_and_no_zeros(self):
        raw = copy.deepcopy(raw_windows())
        raw["sections"]["ip"] = sn.section(tm.PERMISSION, reason="access denied")
        layer = network(raw)
        self.assertFalse([m for m in layer["metrics"] if m["id"].startswith("ip6.")])
        self.assertFalse(any(n.startswith("IPv6 counters:") for n in layer["notes"]))
        self.assertEqual(by_id(layer)["ip4.in_receives"]["status"], tm.PERMISSION)

    def test_honesty_rules_hold_with_the_new_metrics(self):
        for role, app, ip, peer in (("host", HOST_APP, "192.168.1.5", "192.168.1.9"),
                                    ("viewer", VIEW_APP, "192.168.1.9", "192.168.1.5"),
                                    ("host", HOST_APP, "127.0.0.1", "127.0.0.1")):
            snap = nm.build_snapshot(role, raw_with_ip(), app, 102.0, ip, peer)
            for layer in snap["layers"].values():
                for m in layer["metrics"]:
                    if m["status"] == tm.AVAILABLE:
                        self.assertIsNotNone(m["value"], m["id"])
                    else:
                        self.assertIsNone(m["value"], m["id"])
                        self.assertTrue(m.get("reason"), m["id"])
                    self.assertTrue(nv.meaning(m["id"]), m["id"])
            msg = tm.fit(tm.envelope(role, 1, snap))
            self.assertLessEqual(tm.encoded_size(msg), 40 * 1024)
            tm.parse_message(json.loads(json.dumps(msg)))


class LinuxSnmp6(unittest.TestCase):
    SAMPLE = ("Ip6InReceives                   \t1234\nIp6InHdrErrors                  \t1\n"
              "Ip6InAddrErrors                 \t2\nIp6OutRequests                  \t900\n"
              "Ip6OutNoRoutes                  \t3\nIp6OutForwDatagrams             \t0\n"
              "Icmp6InMsgs                     \t55\nnot a counter line\nIp6InDelivers                   \tabc\n")

    def write(self, text):
        tmp = tempfile.NamedTemporaryFile("w", suffix=".snmp6", delete=False)
        tmp.write(text)
        tmp.close()
        self.addCleanup(os.unlink, tmp.name)
        return tmp.name

    def test_parses_the_kernel_format(self):
        data = sn.linux_snmp6(self.write(self.SAMPLE))
        self.assertEqual(data, {"in_receives": 1234, "in_hdr_errors": 1, "in_addr_errors": 2, "out_requests": 900,
                                "out_no_routes": 3, "forw_datagrams": 0})

    def test_missing_or_empty_file_means_no_ipv6_data(self):
        self.assertIsNone(sn.linux_snmp6("/nonexistent/snmp6"))
        self.assertIsNone(sn.linux_snmp6(self.write("")))
        self.assertIsNone(sn.linux_snmp6(self.write("Icmp6InMsgs 5\n")))

    def test_linux_snmp_leaves_ipv6_out_when_the_stack_reports_none(self):
        if not os.path.exists("/proc/net/snmp"):
            self.skipTest("Linux only")
        found = sn.linux_snmp(0.0)["ip"]
        self.assertEqual(found["state"], "ok")
        self.assertIn("IPv4", found["data"])
        if not os.path.exists("/proc/net/snmp6"):
            self.assertNotIn("IPv6", found["data"])


class HeaderAndNotice(unittest.TestCase):
    def snap(self, ip, peer, raw=None):
        return nm.build_snapshot("host", raw or raw_windows(), HOST_APP, 102.0, ip, peer)

    def test_header_names_the_interface_when_one_carries_the_connection(self):
        self.assertEqual(nv.connection_path(self.snap("192.168.1.5", "192.168.1.9")), "Interface: Wi-Fi")

    def test_header_says_loopback_instead_of_not_identified(self):
        data = self.snap("127.0.0.1", "127.0.0.1")
        self.assertEqual(nv.connection_path(data), "Connection: this computer (loopback)")

    def test_header_without_a_connection(self):
        data = nm.build_snapshot("host", raw_windows(), {"sharing": True, "viewers": []}, 102.0)
        self.assertEqual(nv.connection_path(data), "Interface: no connection yet")

    def test_header_when_the_adapter_cannot_be_matched(self):
        data = self.snap("10.9.9.9", "10.9.9.8")                 # an address no adapter owns
        self.assertEqual(nv.connection_path(data), "Interface: not identified")

    def test_same_computer_notice_only_for_loopback(self):
        self.assertIsNone(nv.same_computer_note(self.snap("192.168.1.5", "192.168.1.9")))
        self.assertIsNone(nv.same_computer_note(nm.build_snapshot("host", raw_windows(), {"viewers": []}, 102.0)))
        note = nv.same_computer_note(self.snap("127.0.0.1", "127.0.0.1"))
        self.assertIn("same computer", note)
        self.assertIn("second computer", note)

    def test_unavailable_loopback_ip_never_triggers_the_notice(self):
        data = self.snap("127.0.0.1", "127.0.0.1")
        for m in data["layers"]["network"]["metrics"]:
            if m["id"] == "net.local_ip":
                m.update(status=tm.UNAVAILABLE, value=None, reason="x")
        self.assertIsNone(nv.same_computer_note(data))

    def test_age_text(self):
        self.assertEqual(nv.age_text({"age_s": 12.6}), "; oldest reading 13 s old")
        self.assertEqual(nv.age_text({"age_s": None}), "")
        self.assertEqual(nv.age_text({}), "")


class ShortReasons(unittest.TestCase):
    def test_loopback_cards_get_one_line_and_the_notes_keep_the_full_text(self):
        snap = nm.build_snapshot("host", raw_windows(False), HOST_APP, 102.0, "127.0.0.1", "127.0.0.1")
        for layer, mid in (("datalink", "dl.adapter"), ("physical", "phy.medium"), ("network", "net.mtu")):
            m = by_id(snap["layers"][layer])[mid]
            self.assertEqual(m["reason"], nm.LOOPBACK_SHORT, mid)
            self.assertLess(len(m["reason"]), 70)
            self.assertIn(nm.LOOPBACK_NOTE, snap["layers"][layer]["notes"])

    def test_other_reasons_are_unchanged(self):
        self.assertEqual(nm.short_reason("No adapter owns the address 1.2.3.4."), "No adapter owns the address 1.2.3.4.")
        self.assertIsNone(nm.short_reason(None))


class TrendHistory(unittest.TestCase):
    def layers(self, cwnd=None, rtt=None, kibs=None, retrans=None, status=tm.AVAILABLE, table=False):
        def m(mid, value, unit):
            return tm.metric(mid, mid, value, unit, "src", "per_connection") if status == tm.AVAILABLE else \
                tm.unavailable(mid, mid, unit, "src", "per_connection", status, "why")
        transport = [m("tcp.cwnd", cwnd, "bytes"), m("tcp.rtt", rtt, "ms"), m("tcpw.retrans_segs_rate", retrans, "segments/s")]
        tables = {}
        if table:
            transport = [m("tcpw.retrans_segs_rate", retrans, "segments/s")]
            tables["viewer_tcp"] = tm.table(["Connection", "Cwnd (B)", "TCP RTT (ms)"], [["v1", cwnd, rtt], ["v2", 1, 1]])
        return {"transport": {"metrics": transport, "tables": tables, "notes": []},
                "application": {"metrics": [m("app.kibs", kibs, "KiB/s")], "tables": {}, "notes": []}}

    def test_extractors_read_the_values_the_tabs_show(self):
        layers = self.layers(cwnd=655360, rtt=1.5, kibs=340.0, retrans=2.5)
        self.assertEqual(trends.cwnd_kib(layers), 640.0)
        self.assertEqual(trends.tcp_rtt_ms(layers), 1.5)
        self.assertEqual(trends.data_rate_kibs(layers), 340.0)
        self.assertEqual(trends.retransmitted_per_s(layers), 2.5)

    def test_host_values_come_from_the_first_viewer_row(self):
        layers = self.layers(cwnd=20480, rtt=0.14, kibs=1.0, retrans=0.0, table=True)
        self.assertEqual(trends.cwnd_kib(layers), 20.0)
        self.assertEqual(trends.tcp_rtt_ms(layers), 0.14)

    def test_unavailable_or_missing_values_are_none_never_zero(self):
        for status in (tm.UNSUPPORTED, tm.UNAVAILABLE, tm.PENDING, tm.DISCONNECTED, tm.PERMISSION, tm.ERROR):
            layers = self.layers(status=status)
            for fn in (trends.cwnd_kib, trends.tcp_rtt_ms, trends.data_rate_kibs, trends.retransmitted_per_s):
                self.assertIsNone(fn(layers), (status, fn.__name__))
        for fn in (trends.cwnd_kib, trends.tcp_rtt_ms, trends.data_rate_kibs, trends.retransmitted_per_s):
            self.assertIsNone(fn(None))
            self.assertIsNone(fn({}))

    def test_booleans_and_text_are_not_numbers(self):
        layers = self.layers(cwnd=True, rtt="fast", kibs=False, retrans=None)
        self.assertIsNone(trends.cwnd_kib(layers))
        self.assertIsNone(trends.tcp_rtt_ms(layers))
        self.assertIsNone(trends.data_rate_kibs(layers))

    def test_store_keeps_series_per_side_and_peer_in_time_order(self):
        store = trends.TrendStore()
        for t in range(5):
            store.add("local", None, float(t), self.layers(kibs=10.0 + t))
            store.add("remote", "v1", float(t), self.layers(kibs=100.0 + t))
        local = store.series("local", None, "rate", 4.0)
        self.assertEqual([v for _a, v in local], [10.0, 11.0, 12.0, 13.0, 14.0])
        self.assertEqual([a for a, _v in local], [4.0, 3.0, 2.0, 1.0, 0.0])
        self.assertEqual(store.series("remote", "v1", "rate", 4.0)[-1][1], 104.0)
        self.assertEqual(store.series("remote", "other", "rate", 4.0), [])

    def test_a_missing_sample_is_a_gap_not_a_zero(self):
        store = trends.TrendStore()
        store.add("remote", "v1", 0.0, self.layers(kibs=5.0))
        store.add("remote", "v1", 1.0, None)
        store.add("remote", "v1", 2.0, self.layers(kibs=6.0))
        self.assertEqual([v for _a, v in store.series("remote", "v1", "rate", 2.0)], [5.0, None, 6.0])

    def test_window_and_retention_limits(self):
        store = trends.TrendStore(keep=10.0)
        for t in range(30):
            store.add("local", None, float(t), self.layers(kibs=1.0))
        self.assertLessEqual(len(store._data[("local", None, "rate")]), 11)
        self.assertEqual(len(store.series("local", None, "rate", 29.0, window=5.0)), 6)

    def test_forget_peer_clears_only_that_peer(self):
        store = trends.TrendStore()
        store.add("remote", "a", 0.0, self.layers(kibs=1.0))
        store.add("remote", "b", 0.0, self.layers(kibs=2.0))
        store.add("local", None, 0.0, self.layers(kibs=3.0))
        store.forget_peer("a")
        self.assertEqual(store.series("remote", "a", "rate", 0.0), [])
        self.assertEqual(len(store.series("remote", "b", "rate", 0.0)), 1)
        self.assertEqual(len(store.series("local", None, "rate", 0.0)), 1)

    def test_runs_break_at_gaps_and_long_silences(self):
        self.assertEqual(trends.runs([(10, 1), (9, 2), (8, None), (7, 3), (2, 4), (1, 5)]),
                         [[(10, 1), (9, 2)], [(7, 3)], [(2, 4), (1, 5)]])
        self.assertEqual(trends.runs([]), [])
        self.assertEqual(trends.runs([(5, None)]), [])

    def test_axis_helpers(self):
        ceil = [trends.nice_ceiling(v) for v in (0, -3, 0.07, 0.5, 1, 1.5, 2.6, 10, 11, 99, 639.6, 5000)]
        self.assertEqual(ceil, [1.0, 1.0, 0.1, 0.5, 1.0, 2.0, 5.0, 10.0, 20.0, 100.0, 1000.0, 5000.0])
        for v in (0.07, 1.5, 7, 63, 639.6, 12345):
            self.assertGreaterEqual(trends.nice_ceiling(v), v)
        self.assertEqual([trends.tick_text(v) for v in (0, 0.025, 2.5, 10, 100, 1500)],
                         ["0", "0.025", "2.5", "10", "100", "1,500"])


@unittest.skipUnless(HAVE_TK, "needs tkinter and a display")
class DashboardV4(GuiBase):
    def open_dashboard(self):
        w = self.host()
        w.events.put(("stats", {"viewers": [ROW], "fps": 5.0, "kbps": 10.0}))
        w._poll()
        w.on_dashboard()
        self.root.update()
        return w, w.dashboard

    def test_table_columns_are_wide_enough_for_the_font_the_table_draws(self):
        w, dash = self.open_dashboard()
        from tkinter import ttk
        checked = 0
        for key in nv.LAYER_ORDER:
            panel = dash.panels[key]["local"]
            body, head = panel._table_fonts()
            for frame, tree, columns, rows in panel._tables.values():
                for i, col in enumerate(columns):
                    need = max([head.measure(str(col))] + [body.measure(str(r[i])) for r in rows if i < len(r)])
                    self.assertGreaterEqual(int(tree.column(i, "width")), min(need + 18, 420), (key, col))
                    checked += 1
        self.assertGreater(checked, 20)

    def test_table_font_is_the_treeview_font_not_the_smaller_card_font(self):
        w, dash = self.open_dashboard()
        from tkinter import font as tkfont, ttk
        body, _head = dash.panels["network"]["local"]._table_fonts()
        wanted = tkfont.Font(root=dash, font=ttk.Style(dash).lookup("Treeview", "font") or "TkDefaultFont")
        self.assertEqual(body.actual(), wanted.actual())
        self.assertEqual(body.measure("wireless LAN (802.11)"), wanted.measure("wireless LAN (802.11)"))

    def test_panel_titles_use_the_same_separator_on_both_sides(self):
        w, dash = self.open_dashboard()
        self.assertEqual(dash.panels["application"]["local"].title.cget("text").split(":")[0], "This computer (Host)")
        entry = {"id": "v1", "name": "PC-B", "connected": True, "state": "live", "age": 1.0, "note": None,
                 "parsed": tm.parse_message(tm.envelope("viewer", 1, nm.build_snapshot(
                     "viewer", raw_windows(), VIEW_APP, 102.0, "192.168.1.9", "192.168.1.5"))), "freshness": "live"}
        dash.show_remote([entry])
        self.assertEqual(dash.panels["application"]["remote"].title.cget("text"), "Remote computer (Viewer): PC-B")
        self.assertRegex(dash.panels["application"]["local"].title.cget("text"), r"^This computer \(Host\): \S")

    def test_header_and_same_computer_notice_follow_the_connection(self):
        w, dash = self.open_dashboard()
        loop = nm.build_snapshot("host", raw_windows(False), HOST_APP, 102.0, "127.0.0.1", "127.0.0.1")
        dash.show_local(loop, "x")
        if w._after_id is not None:      # the live poll would overwrite the injected snapshot
            self.root.after_cancel(w._after_id)
            w._after_id = None
        self.root.update()
        self.assertIn("Connection: this computer (loopback)", dash.sub.cget("text"))
        self.assertNotIn("not identified", dash.sub.cget("text"))
        self.assertTrue(dash.same_label.winfo_ismapped())
        self.assertIn("same computer", dash.same_label.cget("text"))
        lan = nm.build_snapshot("host", raw_windows(), HOST_APP, 102.0, "192.168.1.5", "192.168.1.9")
        dash.show_local(lan, "x")
        self.root.update()
        self.assertIn("Interface: Wi-Fi", dash.sub.cget("text"))
        self.assertFalse(dash.same_label.winfo_ismapped())
        dash.show_local(loop, "x")
        self.root.update()
        self.assertTrue(dash.same_label.winfo_ismapped())

    def test_graphs_tab_has_four_charts_and_a_plain_explanation(self):
        w, dash = self.open_dashboard()
        self.assertEqual(sorted(dash.charts), sorted(trends.CHART_IDS))
        shown = " ".join(texts(dash))
        self.assertIn("nothing is drawn as 0", shown)
        self.assertNotIn("Module", shown)

    def test_controller_records_real_values_each_tick_and_gaps_for_missing_ones(self):
        w, dash = self.open_dashboard()
        w.stack.tick(force=True)
        now = w.stack._clock()
        rate = w.stack.trends.series("local", None, "rate", now + 0.5)
        self.assertTrue(rate)
        self.assertEqual(rate[-1][1], 10.0)                      # the Host stats window value, not invented
        retrans = w.stack.trends.series("local", None, "retrans", now + 0.5)
        self.assertEqual(retrans[-1][1], 0.0)                    # the (synthetic) real counter rate 0.0 is a value
        cwnd = w.stack.trends.series("local", None, "cwnd", now + 0.5)[-1][1]
        self.assertAlmostEqual(cwnd, 14600 / 1024.0)             # the Viewer row's own cwnd (ROW["tcp"]), in KiB

    def test_remote_samples_only_while_live_otherwise_a_gap_or_nothing(self):
        w, dash = self.open_dashboard()
        parsed = tm.parse_message(tm.envelope("viewer", 1, nm.build_snapshot(
            "viewer", raw_windows(), VIEW_APP, 102.0, "192.168.1.9", "192.168.1.5")))

        def entry(state, connected=True):
            return {"id": "v1", "name": "B", "connected": connected, "state": state, "parsed": parsed}
        stack = w.stack
        results = {}
        for step, (state, connected) in enumerate((("live", True), ("stale", True), ("withheld", True),
                                                   ("live", False), ("live", True))):
            stack.remote = {"v1": entry(state, connected)}
            stack._sample_trends(100.0 + step)
        series = stack.trends.series("remote", "v1", "rate", 104.0)
        self.assertEqual([(round(a), v) for a, v in series], [(4, 100.0), (3, None), (2, None), (0, 100.0)])

    def test_chart_draws_solid_and_dashed_lines_and_distinct_markers(self):
        from screenshare.stack_dashboard import TrendChart
        w, dash = self.open_dashboard()
        chart = TrendChart(dash, dash.fonts, "T", "KiB")
        chart.pack(fill="both", expand=True)
        self.root.update()
        local = [(10.0 - i, 100.0 + i) for i in range(10)]
        remote = [(10.0 - i, 50.0 + i) for i in range(10)]
        chart.set_series(local, remote, True, True)
        lines = [chart.itemcget(i, "dash") for i in self.data_lines(chart)]
        self.assertIn("", lines)                                   # solid (this computer)
        self.assertTrue(any(d for d in lines))                     # dashed (remote)
        types = [chart.type(i) for i in chart.find_all()]
        self.assertIn("oval", types)
        self.assertIn("rectangle", types)
        chart.set_series(local, remote, True, False)
        self.assertFalse(any(chart.itemcget(i, "dash") for i in self.data_lines(chart)))

    def test_chart_without_values_says_so_and_draws_no_line(self):
        from screenshare.stack_dashboard import TrendChart
        w, dash = self.open_dashboard()
        chart = TrendChart(dash, dash.fonts, "T", "KiB")
        chart.pack(fill="both", expand=True)
        self.root.update()
        chart.set_series([(5.0, None), (4.0, None)], [], True, True)
        labels = [chart.itemcget(i, "text") for i in chart.find_all() if chart.type(i) == "text"]
        self.assertTrue(any("No values yet" in t for t in labels))
        self.assertTrue(any("not available" in t for t in labels))
        self.assertEqual(self.data_lines(chart), [])

    def data_lines(self, chart):
        """The plotted data lines (not the legend samples at the top, not the grid)."""
        return [i for i in chart.find_all() if chart.type(i) == "line" and chart.itemcget(i, "width") == "2.0"
                and chart.coords(i)[1] > chart.TOP]

    def test_chart_never_draws_a_line_across_a_gap(self):
        from screenshare.stack_dashboard import TrendChart
        w, dash = self.open_dashboard()
        chart = TrendChart(dash, dash.fonts, "T", "KiB")
        chart.pack(fill="both", expand=True)
        self.root.update()
        chart.set_series([(10.0, 5.0), (9.0, 6.0), (8.0, None), (7.0, 5.0), (6.0, 6.0)], [], True, False)
        segments = sorted(chart.coords(i) for i in self.data_lines(chart))
        self.assertEqual(len(segments), 2)                        # two separate segments, none over the gap
        self.assertLess(segments[0][2], segments[1][0])           # the first ends before the second starts

    def test_show_option_controls_which_lines_the_graphs_draw(self):
        w, dash = self.open_dashboard()
        w.stack.tick(force=True)
        dash.tabs.select(dash.tabs.index("end") - 1)               # charts only lay out when their tab is shown
        dash.mode.set("remote")
        dash._apply_mode()
        self.root.update()
        chart = dash.charts["rate"]
        labels = [chart.itemcget(i, "text") for i in chart.find_all() if chart.type(i) == "text"]
        self.assertTrue(any(t.startswith("Remote computer") for t in labels))
        self.assertFalse(any(t.startswith("This computer") for t in labels))


if __name__ == "__main__":
    unittest.main()


class AuditV5(unittest.TestCase):
    """Items added or removed after checking every layer against the course topics."""

    def _snap(self, role="host"):
        app = HOST_APP if role == "host" else VIEW_APP
        return nm.build_snapshot(role, raw_with_ip(), app, 102.0, "192.168.1.5", "192.168.1.9")

    def _ids(self, snap, layer):
        return {m["id"]: m for m in snap["layers"][layer]["metrics"]}

    def test_role_is_server_for_host_and_client_for_viewer(self):
        self.assertEqual(self._ids(self._snap("host"), "application")["app.role"]["value"], "server (Host)")
        self.assertEqual(self._ids(self._snap("viewer"), "application")["app.role"]["value"], "client (Viewer)")

    def test_derived_signal_strength_is_gone_driver_quality_stays(self):
        ids = self._ids(self._snap(), "physical")
        self.assertNotIn("phy.rssi", ids)
        self.assertIn("phy.quality", ids)

    def test_frame_type_counters_are_real_or_marked_unsupported(self):
        raw = raw_with_ip()
        for ad in raw["sections"]["adapters"]["data"]:
            if ad.get("counters"):
                ad["counters"].update(rx_multicast=7, rx_broadcast=3, tx_multicast=None, tx_broadcast=2)
        snap = nm.build_snapshot("host", raw, HOST_APP, 102.0, "192.168.1.5", "192.168.1.9")
        ids = self._ids(snap, "datalink")
        self.assertIn("dl.rx_multicast", ids)
        self.assertEqual(ids["dl.rx_multicast"]["value"], 7)
        self.assertEqual(ids["dl.rx_broadcast"]["value"], 3)
        self.assertEqual(ids["dl.tx_broadcast"]["value"], 2)
        self.assertIsNone(ids["dl.tx_multicast"]["value"])
        self.assertNotEqual(ids["dl.tx_multicast"]["status"], "available")

    def test_ssthresh_note_present_and_no_invented_metric(self):
        snap = self._snap()
        self.assertTrue(any("ssthresh" in n for n in snap["layers"]["transport"]["notes"]))
        self.assertNotIn("tcp.ssthresh", self._ids(snap, "transport"))


class UdpServiceByPort(unittest.TestCase):
    def test_known_ports_are_named_and_unknown_are_not_guessed(self):
        self.assertEqual(nm.service_for_port("0.0.0.0:53"), "DNS")
        self.assertEqual(nm.service_for_port("[::]:5353"), "mDNS")
        self.assertEqual(nm.service_for_port("fe80::1:123"), "NTP (time)")
        self.assertIsNone(nm.service_for_port("0.0.0.0:49152"))
        self.assertIsNone(nm.service_for_port("no port"))
        self.assertIsNone(nm.service_for_port("1.2.3.4:abc"))
        self.assertIsNone(nm.service_for_port(None))

    def test_udp_table_has_the_column_with_real_rows_only(self):
        raw = raw_with_ip()
        raw["sections"]["udp"] = sn.section("ok", [
            {"local": "0.0.0.0:5353", "process": "svchost"}, {"local": "0.0.0.0:50001", "process": "app"}], now=100.0)
        snap = nm.build_snapshot("host", raw, HOST_APP, 102.0, "192.168.1.5", "192.168.1.9")
        tab = snap["layers"]["transport"]["tables"]["udp_endpoints"]
        self.assertEqual(tab["columns"], ["Local endpoint", "Process", "Service (by port number)"])
        self.assertEqual(tab["rows"], [["0.0.0.0:5353", "svchost", "mDNS"], ["0.0.0.0:50001", "app", None]])
        self.assertTrue(any("IANA" in n for n in snap["layers"]["transport"]["notes"]))
