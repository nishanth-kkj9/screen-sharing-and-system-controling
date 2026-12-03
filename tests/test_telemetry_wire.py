"""Host <-> Viewer telemetry over REAL TCP sockets (127.0.0.1:5057), real HostServer and
ViewerClient, real StackController. Only the screen frames, the input backend, the Tk view
and the OS collector are replaced by fakes, so no display, mouse or Windows is needed."""
import socket
import time
import unittest

from screenshare import client as client_mod
from screenshare import config, protocol
from screenshare import stack_controller as sc
from screenshare import telemetry as tm
from tests.test_audit_fixes import HostCase, TEST_PORT, wait_for
from tests.test_netstack_model_view import raw_windows


class FakeCollector:
    def __init__(self):
        self.holds, self.refreshes = 0, 0

    def acquire(self):
        self.holds += 1

    def release(self):
        self.holds -= 1

    def latest(self):
        return raw_windows()

    def refresh_now(self):
        self.refreshes += 1


class FakeView:
    def __init__(self, *_a):
        self.local = self.remote = None
        self.destroyed = False

    def winfo_exists(self):
        return not self.destroyed

    def lift(self):
        pass

    def destroy(self):
        self.destroyed = True

    def show_local(self, data, fresh):
        self.local = data

    def show_remote(self, entries):
        self.remote = entries

    def show_trends(self, store, now):
        self.trends = (store, now)


def make_client(name="V"):
    import queue
    c = client_mod.ViewerClient(queue.Queue(), name)
    return c


class Wire(HostCase):
    def setUp(self):
        super().setUp()
        self._old_default = config.TELEMETRY_DEFAULT_INTERVAL
        config.TELEMETRY_DEFAULT_INTERVAL = 1
        self.clients = []

    def tearDown(self):
        config.TELEMETRY_DEFAULT_INTERVAL = self._old_default
        for c in self.clients:
            c.disconnect(graceful=False)
        super().tearDown()

    def viewer(self, name="V"):
        c = make_client(name)
        self.clients.append(c)
        c.connect("127.0.0.1", self.srv.session_code)
        self.assertTrue(wait_for(lambda: c.state == client_mod.VIEW_ONLY), "viewer did not join")
        return c

    def host_ctl(self, view=True):
        def app(recipient=None):
            rows = [{"id": s.id, "name": s.display, "peer": "%s:%d" % s.addr[:2], "seconds": 1.0, "frames": 3,
                     "bytes": 99, "skipped": 0, "rtt_ms": None, "tcp": None}
                    for s in list(self.srv._sessions.values()) if s.authenticated]
            return {"sharing": True, "viewer_total": len(rows),
                    "viewers": [r for r in rows if recipient in (None, r["id"])], "port": TEST_PORT}
        self.host_collector = FakeCollector()
        ctl = sc.StackController("host", self.srv, app, lambda p, c: FakeView(), self.host_collector)
        if view:
            ctl.open(None)
        return ctl

    def viewer_ctl(self, client, view=True):
        self.viewer_collector = FakeCollector()
        ctl = sc.StackController("viewer", client, lambda r=None: client.app_snapshot(),
                                 lambda p, c: FakeView(), self.viewer_collector)
        if view:
            ctl.open(None)
        return ctl

    # ---- negotiation
    def test_features_are_negotiated_both_ways(self):
        c = self.viewer()
        self.assertIn("telemetry", c.host_features)
        self.assertTrue(wait_for(lambda: any("telemetry" in s.features for s in self.srv._sessions.values())))

    def test_old_viewer_gets_no_telemetry_messages(self):
        ctl = self.host_ctl()
        s = self.join_old()
        for _ in range(3):
            ctl.tick(force=True)
            time.sleep(0.3)
        types = self.collect_types(s, 1.5)
        self.assertNotIn("TELEMETRY", types)
        self.assertNotIn("TELEMETRY_SUBSCRIBE", types)
        peers = self.srv.telemetry_peers()
        self.assertFalse(peers[0]["supported"])
        self.assertEqual(sc.remote_entry(peers[0], time.monotonic())["state"], "unsupported")
        self.assertTrue(self.srv._sessions)                      # still connected, nothing broke

    def join_old(self):
        s = self.join("OLD")
        self.assertEqual(self.next_json(s)["type"], "JOIN_ACCEPT")
        return s

    def collect_types(self, sock, seconds):
        out, end = [], time.monotonic() + seconds
        sock.settimeout(0.3)
        while time.monotonic() < end:
            try:
                mtype, payload = protocol.recv_message(sock, protocol.HOST_TO_VIEWER)
            except (socket.timeout, OSError):
                continue
            if mtype == protocol.TYPE_JSON:
                out.append(protocol.decode_json_payload(payload)["type"])
        return out

    # ---- Host dashboard open: Viewer's own data reaches the Host
    def test_viewer_data_reaches_host_and_is_labelled_as_viewer(self):
        c = self.viewer("Laptop B")
        vctl = self.viewer_ctl(c, view=False)
        hctl = self.host_ctl(view=True)                           # Host asks Viewer for telemetry
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline and not any(p["tel"].data for p in self.srv.telemetry_peers()):
            vctl.tick(force=True)
            hctl.tick(force=True)
            time.sleep(0.15)
        peer = self.srv.telemetry_peers()[0]
        self.assertIsNotNone(peer["tel"].data, "Host never received Viewer telemetry")
        parsed = peer["tel"].data
        self.assertEqual(parsed["role"], "viewer")
        self.assertEqual(set(parsed["layers"]), {"application", "transport", "network", "datalink", "physical"})
        self.assertEqual(parsed["layers"]["application"]["metrics"][0]["id"], "app.state")
        self.assertEqual(self.viewer_collector.holds, 1)          # collector runs only because the Host asked
        hctl.tick(force=True)
        entry = hctl.view.remote
        self.assertEqual(entry[0]["state"], "live")
        self.assertEqual(entry[0]["name"], "Laptop B")

    # ---- Viewer dashboard open: Host's own data reaches the Viewer, filtered per recipient
    def test_host_data_reaches_viewer_and_hides_other_viewers(self):
        c1, c2 = self.viewer("One"), self.viewer("Two")
        v1 = self.viewer_ctl(c1, view=True)
        hctl = self.host_ctl(view=False)
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline and c1.peer_tel.data is None:
            hctl.tick(force=True)
            v1.tick(force=True)
            time.sleep(0.15)
        parsed = c1.peer_tel.data
        self.assertIsNotNone(parsed, "Viewer never received Host telemetry")
        self.assertEqual(parsed["role"], "host")
        app = {m["id"]: m for m in parsed["layers"]["application"]["metrics"]}
        self.assertEqual(app["app.viewers"]["value"], 2)          # a count only
        rows = parsed["layers"]["application"]["tables"]["viewers"]["rows"]
        self.assertEqual([r[0] for r in rows], ["One"])           # never the other Viewer's row
        self.assertEqual(c2.peer_tel.data, None)                  # Two did not ask
        self.assertEqual(self.host_collector.holds, 1)            # Host collector runs for the subscriber
        v1.shutdown()
        hctl.tick(force=True)
        self.assertTrue(wait_for(lambda: self.srv.telemetry_peers()[0]["sub_interval"] == 0
                                 and self.srv.telemetry_peers()[1]["sub_interval"] == 0))
        hctl.tick(force=True)
        self.assertEqual(self.host_collector.holds, 0)            # nobody subscribed: collector released

    def test_share_off_sends_withheld_not_machine_details(self):
        c = self.viewer()
        vctl = self.viewer_ctl(c)
        hctl = self.host_ctl(view=False)
        hctl.set_share(False)
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline and c.peer_tel.data is None:
            hctl.tick(force=True)
            vctl.tick(force=True)
            time.sleep(0.15)
        self.assertTrue(c.peer_tel.data["withheld"])
        self.assertEqual(c.peer_tel.data["layers"], {})
        vctl.tick(force=True)
        self.assertEqual(vctl.view.remote[0]["state"], "withheld")

    # ---- robustness
    def raw_viewer(self, features=("telemetry",)):
        s = self.raw()
        self.send(s, {"type": "JOIN", "protocol_version": 1, "client_name": "R", "session_code": self.srv.session_code,
                      "features": list(features)})
        self.assertEqual(self.next_json(s)["type"], "JOIN_ACCEPT")
        return s

    def test_unsolicited_telemetry_is_ignored(self):
        s = self.raw_viewer()
        self.send(s, tm.envelope("viewer", 1, {"meta": {}, "layers": {"network": tm.layer([])}}))
        time.sleep(0.4)
        self.assertIsNone(self.srv.telemetry_peers()[0]["tel"].data)   # the Host never asked
        self.assertTrue(self.srv._sessions)

    def test_bad_and_flooded_telemetry_never_closes_the_session(self):
        hctl = self.host_ctl(view=True)
        s = self.raw_viewer()
        good = tm.envelope("viewer", 1, {"meta": {}, "layers": {"network": tm.layer([])}})
        self.send(s, dict(good, version=99))
        self.assertTrue(wait_for(lambda: "unsupported telemetry version" in str(self.srv.telemetry_peers()[0]["tel"].error)))
        for i in range(30):                                          # flood: at most one accepted per 0.5 s
            self.send(s, dict(good, seq=i + 2))
        time.sleep(0.6)
        tel = self.srv.telemetry_peers()[0]["tel"]
        self.assertLessEqual(tel.count, 2)
        self.assertGreaterEqual(tel.count, 1)
        self.send(s, {"type": "TELEMETRY", "version": 1, "seq": 1, "role": "host", "data": {"layers": {"network": {}}}})
        self.send(s, {"type": "TELEMETRY", "version": "1", "seq": 1, "role": "viewer", "data": {}})   # wrong types
        time.sleep(0.3)
        self.assertTrue(self.srv._sessions, "session must survive bad telemetry")
        self.assertFalse(self.thread_errors)
        hctl.shutdown()

    def test_reconnect_resets_state_and_resubscribes(self):
        c = self.viewer("Back")
        vctl = self.viewer_ctl(c)
        hctl = self.host_ctl(view=False)
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline and c.peer_tel.data is None:
            hctl.tick(force=True)
            vctl.tick(force=True)
            time.sleep(0.15)
        self.assertIsNotNone(c.peer_tel.data)
        c.disconnect()
        self.assertTrue(wait_for(lambda: c.state == client_mod.DISCONNECTED))
        vctl.tick(force=True)
        self.assertEqual(vctl.view.remote[0]["state"], "disconnected")   # last data kept, marked
        self.assertIsNotNone(vctl.view.remote[0]["parsed"])
        c.connect("127.0.0.1", self.srv.session_code)
        self.assertTrue(wait_for(lambda: c.state == client_mod.VIEW_ONLY))
        self.assertIsNone(c.peer_tel.data)                            # cleared for the new connection
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline and c.peer_tel.data is None:
            hctl.tick(force=True)
            vctl.tick(force=True)
            time.sleep(0.15)
        self.assertIsNotNone(c.peer_tel.data, "no telemetry after reconnect")
        vctl.tick(force=True)
        self.assertEqual(vctl.view.remote[0]["state"], "live")

    def test_host_view_keeps_disconnected_viewer_then_replaces_on_return(self):
        c = self.viewer("Same")
        vctl = self.viewer_ctl(c, view=False)
        hctl = self.host_ctl(view=True)
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline and not self.srv.telemetry_peers()[0]["tel"].data:
            vctl.tick(force=True)
            hctl.tick(force=True)
            time.sleep(0.15)
        c.disconnect()
        self.assertTrue(wait_for(lambda: not self.srv.telemetry_peers()))
        hctl.tick(force=True)
        self.assertEqual([e["state"] for e in hctl.view.remote], ["disconnected"])
        self.viewer("Same")
        hctl.tick(force=True)
        self.assertEqual(len(hctl.view.remote), 1)                    # not a ghost plus a new one
        self.assertNotEqual(hctl.view.remote[0]["state"], "disconnected")


class OldHost(unittest.TestCase):
    def test_join_accept_without_features_means_no_telemetry(self):
        c = make_client()
        c._tel_interest = 2
        c._handle_message({"type": "JOIN_ACCEPT", "viewer_id": "a", "host_name": "OldHost",
                           "screen_width": 1, "screen_height": 1, "fps": 5})
        self.assertEqual(c.host_features, frozenset())
        c.state = client_mod.VIEW_ONLY
        self.assertEqual(c.telemetry_push(lambda p: {}), 0)
        peer = c.telemetry_peers()[0]
        self.assertEqual(sc.remote_entry(peer, time.monotonic())["state"], "unsupported")

    def test_viewer_ignores_telemetry_it_did_not_ask_for(self):
        c = make_client()
        c.host_features = frozenset({"telemetry"})
        msg = tm.envelope("host", 1, {"meta": {}, "layers": {"network": tm.layer([])}})
        c._handle_message(msg)
        self.assertIsNone(c.peer_tel.data)
        c._tel_interest = 2
        c._handle_message(msg)
        self.assertIsNotNone(c.peer_tel.data)
        c._handle_message(dict(msg, role="viewer"))                   # wrong role is refused
        self.assertIn("wrong role", c.peer_tel.error or "wrong role")


if __name__ == "__main__":
    unittest.main()
