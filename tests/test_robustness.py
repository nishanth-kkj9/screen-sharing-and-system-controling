"""Robustness regressions found by the post-v5 audit (each one was reproduced before it was fixed).
Real TCP on 127.0.0.1:5057 where a socket is needed; fake frames and input; no real mouse.
GUI tests are skipped when Tk or a display is missing."""
import logging
import os
import queue
import socket
import tempfile
import threading
import time
import unittest

try:
    import tkinter as tk
    _r = tk.Tk()
    _r.destroy()
    HAVE_TK = True
except Exception:
    HAVE_TK = False

from screenshare import config, protocol
from tests.test_audit_fixes import HostCase, TEST_PORT, wait_for
from tests.test_permissions import FakeFrameSource, FakeInputBackend
from tests.test_telemetry_wire import FakeCollector


@unittest.skipUnless(HAVE_TK, "needs tkinter and a display")
class PollLoopSurvivesErrors(unittest.TestCase):
    """An error in the optional dashboard or in one event handler must not stop the window's
    polling loop (it also carries the sharing events)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["SCREENSHARE_SETTINGS"] = os.path.join(self.tmp.name, "s.json")
        self.root = tk.Tk()
        self.root.withdraw()
        self.windows = []

    def tearDown(self):
        for w in self.windows:
            w._alive = False
            w.stack.shutdown()
            for name in ("_after_id", "_frames_after_id"):
                after_id = getattr(w, name, None)
                if after_id is not None:
                    self.root.after_cancel(after_id)
        self.root.destroy()
        del os.environ["SCREENSHARE_SETTINGS"]
        self.tmp.cleanup()

    def host(self):
        from screenshare import gui
        from screenshare.server import HostServer
        w = gui.HostWindow(self.root, lambda ev: HostServer(ev, input_backend=FakeInputBackend(),
                                                            frame_factory=FakeFrameSource))
        w.stack.collector = FakeCollector()
        self.windows.append(w)
        return w

    def viewer(self):
        from screenshare import gui
        from screenshare.client import ViewerClient
        w = gui.ViewerWindow(self.root, lambda ev: ViewerClient(ev, "t"))
        w.stack.collector = FakeCollector()
        self.windows.append(w)
        return w

    def break_peers(self, w, exc):
        """Make the dashboard's own data source raise, as a real bug in it would."""
        def boom():
            raise exc
        w.stack.endpoint.telemetry_peers = boom
        w.stack._last_tick = None            # the once-a-second throttle must not hide the failure

    def _log_text(self, w):
        return w.log_text.get("1.0", "end")

    def test_host_loop_rearms_and_keeps_handling_events_after_a_tick_error(self):
        w = self.host()
        self.break_peers(w, KeyError("odd value"))
        w.events.put(("log", "first-event"))
        w._poll()                                              # must not raise
        self.assertIsNotNone(w._after_id)                      # the next poll is scheduled
        self.assertIn("first-event", self._log_text(w))
        w.events.put(("log", "second-event"))
        w._poll()
        self.assertIn("second-event", self._log_text(w))

    def test_viewer_loop_rearms_after_a_tick_error(self):
        w = self.viewer()
        self.break_peers(w, RuntimeError("boom"))
        w._poll()
        self.assertIsNotNone(w._after_id)

    def test_one_failing_event_handler_does_not_block_the_next_event(self):
        w = self.host()
        w._on_stats = lambda data: (_ for _ in ()).throw(ValueError("bad stats"))
        w.events.put(("stats", {}))
        w.events.put(("log", "after-the-bad-one"))
        with self.assertLogs("screenshare.gui", level="ERROR"):
            w._poll()
        self.assertIn("after-the-bad-one", self._log_text(w))
        self.assertIsNotNone(w._after_id)

    def test_controller_tick_never_raises_and_logs_a_repeating_error_once(self):
        w = self.host()
        self.break_peers(w, KeyError("same error"))
        with self.assertLogs("screenshare.dashboard", level="ERROR") as logs:
            w.stack.tick(now=1000.0, force=True)
            w.stack.tick(now=1001.0, force=True)
            w.stack.tick(now=1002.0, force=True)
        self.assertEqual(len(logs.records), 1)                 # not three
        self.assertIn("KeyError", logs.output[0])


class JoinDeadline(HostCase):
    """F2: JOIN_TIMEOUT used to be a per-recv timeout, so one byte at a time kept a pending
    slot for ever and six such sockets locked every real Viewer out."""

    def setUp(self):
        self._old_timeout = config.JOIN_TIMEOUT
        config.JOIN_TIMEOUT = 0.6
        super().setUp()

    def tearDown(self):
        super().tearDown()
        config.JOIN_TIMEOUT = self._old_timeout

    def trickle(self, seconds):
        """A valid JOIN sent one byte every 0.2 s: each recv succeeds, the message never ends."""
        sock = self.raw()
        data = protocol.encode_json_message({
            "type": "JOIN", "protocol_version": 1, "client_name": "Slow",
            "session_code": self.srv.session_code})

        def run():
            stop = time.monotonic() + seconds
            for byte in data:
                if time.monotonic() > stop:
                    return
                try:
                    sock.sendall(bytes([byte]))
                except OSError:
                    return
                time.sleep(0.2)
        threading.Thread(target=run, daemon=True).start()
        return sock

    def test_a_trickling_connection_is_dropped_at_the_deadline(self):
        self.trickle(2.5)
        self.assertTrue(wait_for(lambda: len(self.srv._sessions) == 1))
        time.sleep(config.JOIN_TIMEOUT + 0.5)
        self.assertEqual(len(self.srv._sessions), 0, "pending slot still held after the deadline")

    def test_real_viewers_get_in_after_the_pending_slots_were_held_by_tricklers(self):
        count = config.MAX_VIEWERS + config.MAX_PENDING_JOINS
        for _ in range(count):
            self.trickle(3.0)
        self.assertTrue(wait_for(lambda: len(self.srv._sessions) == count))
        time.sleep(config.JOIN_TIMEOUT + 0.5)
        self.assertEqual(len(self.srv._sessions), 0)
        good = self.join("Real")
        self.assertEqual(self.next_json(good, "JOIN_ACCEPT")["type"], "JOIN_ACCEPT")

    def test_a_viewer_that_joined_in_time_is_not_cut_by_the_deadline(self):
        good = self.join("Real")
        self.assertIsNotNone(self.next_json(good, "JOIN_ACCEPT"))
        time.sleep(config.JOIN_TIMEOUT + 0.8)
        self.assertEqual(len(self.srv._sessions), 1)
        self.srv._send_pings()                              # still a working connection
        self.assertEqual(self.thread_errors, [])
