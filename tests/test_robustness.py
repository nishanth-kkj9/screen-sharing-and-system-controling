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
        self.big_font = None

    def tearDown(self):
        for w in self.windows:
            w._alive = False
            w.stack.shutdown()
            for name in ("_after_id", "_frames_after_id"):
                after_id = getattr(w, name, None)
                if after_id is not None:
                    self.root.after_cancel(after_id)
        self.big_font = None                         # release Tk objects on THIS thread, not in a GC pass
        import gc
        gc.collect()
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

    def test_legacy_tables_are_never_narrower_than_their_headings(self):
        """U1: fixed pixel widths clipped headings once the heading font is larger (Windows
        display scaling). A big heading font reproduces that on any machine."""
        from tkinter import font as tkfont, ttk
        big = tkfont.Font(root=self.root, family=tkfont.nametofont("TkDefaultFont").actual("family"), size=16, weight="bold")
        self.big_font = big                          # keep a reference: Tk drops unreferenced fonts
        ttk.Style(self.root).configure("Treeview.Heading", font=big)
        w = self.host()
        w.on_dashboard()
        dash = w.dashboard
        head = big
        clipped = []
        for name in ("table", "explain"):
            tree = getattr(dash, name)
            for col in ["#0"] + list(tree["columns"]):
                text = tree.heading(col, "text")
                # minwidth too: ttk shrinks columns down to it when the panel is narrow,
                # so a width-only check passes while the heading is still clipped.
                width = min(tree.column(col, "width"), tree.column(col, "minwidth"))
                if head.measure(text) + 20 > width:
                    clipped.append((name, text, width))
        dash.destroy()
        self.assertEqual(clipped, [])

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


def nested_json_frame(depth=30000):
    """A well-framed JSON message nested far deeper than the interpreter can parse."""
    body = ("[" * depth + "]" * depth).encode()
    return protocol.encode_message(protocol.TYPE_JSON, body)


class NestedJsonIsRejectedNotFatal(HostCase):
    """S8: json.loads raises RecursionError (not ValueError) on deeply nested input. It used
    to escape the reader thread as an uncaught exception."""

    def test_host_closes_a_peer_that_sends_nested_json_before_joining(self):
        s = self.raw()
        s.sendall(nested_json_frame())
        self.assertTrue(wait_for(lambda: len(self.srv._sessions) == 0))
        time.sleep(0.3)                    # the thread's excepthook runs after its finally block
        self.assertEqual(self.thread_errors, [])

    def test_host_closes_a_joined_viewer_that_sends_nested_json(self):
        s = self.join("Real")
        self.assertIsNotNone(self.next_json(s, "JOIN_ACCEPT"))
        s.sendall(nested_json_frame())
        self.assertTrue(wait_for(lambda: len(self.srv._sessions) == 0))
        time.sleep(0.3)                    # the thread's excepthook runs after its finally block
        self.assertEqual(self.thread_errors, [])

    def test_viewer_client_drops_nested_json_from_a_host_and_stays_connected(self):
        from screenshare import client as client_mod
        from tests.test_telemetry_wire import make_client
        c = make_client("V")
        try:
            c.connect("127.0.0.1", self.srv.session_code)
            self.assertTrue(wait_for(lambda: c.state == client_mod.VIEW_ONLY))
            session = next(iter(self.srv._sessions.values()))
            session.sock.sendall(nested_json_frame())
            time.sleep(0.5)
            self.assertEqual(self.thread_errors, [])
            self.assertEqual(c.state, client_mod.VIEW_ONLY)
        finally:
            c.disconnect(graceful=False)


class SetupFailureKeepsAcceptingViewers(HostCase):
    """F1: an error while setting up one accepted socket used to end the accept loop, so the
    Host kept showing 'listening' but nobody could join again."""

    def test_a_failed_setup_gives_the_slot_back_and_the_next_viewer_joins(self):
        real_start = threading.Thread.start
        calls = []

        def flaky_start(thread):
            if thread.name.startswith("writer-") and not calls:
                calls.append(1)
                raise RuntimeError("can't start new thread")
            return real_start(thread)
        threading.Thread.start = flaky_start
        try:
            self.raw()                               # setup of this one fails
            self.assertTrue(wait_for(lambda: calls and len(self.srv._sessions) == 0))
            good = self.join("Real")
            self.assertIsNotNone(self.next_json(good, "JOIN_ACCEPT"))
        finally:
            threading.Thread.start = real_start
        self.assertEqual(self.thread_errors, [])


class BigFrames:
    """1 MB frames: large enough to fill the loopback socket buffers of a peer that stops reading."""
    blob = b"\xff\xd8" + b"\x00" * (1024 * 1024)

    def __call__(self):
        return self.blob, (64, 48)

    def close(self):
        pass


class StalledViewerIsReaped(HostCase):
    """F3: a Viewer that stops reading (closed lid, dead Wi-Fi) while its TCP connection stays
    open wedged its writer in sendall for ever: no error, no log, a slot held for good."""

    def setUp(self):
        self._old_stall = getattr(config, "SEND_STALL_TIMEOUT", None)
        config.SEND_STALL_TIMEOUT = 1.5
        super().setUp()
        self.srv.stop_sharing()
        self.srv._frame_factory = BigFrames
        self.assertIsNone(self.srv.start_sharing())

    def tearDown(self):
        super().tearDown()
        if self._old_stall is None:
            del config.SEND_STALL_TIMEOUT
        else:
            config.SEND_STALL_TIMEOUT = self._old_stall

    def test_a_viewer_that_stops_reading_is_disconnected_and_the_slot_freed(self):
        s = self.join("Frozen")
        self.assertIsNotNone(self.next_json(s, "JOIN_ACCEPT"))
        # ... and now it never reads again.
        self.assertTrue(wait_for(lambda: len(self.srv._sessions) == 0, timeout=15.0),
                        "wedged Viewer still holds its slot")
        self.assertEqual(self.thread_errors, [])
        logs = []
        while not self.events.empty():
            kind, data = self.events.get_nowait()
            if kind == "log":
                logs.append(data)
        self.assertEqual(sum("stopped reading" in line for line in logs), 1)   # logged once, not per frame
        again = self.join("Again")                       # the freed slot is usable
        self.assertIsNotNone(self.next_json(again, "JOIN_ACCEPT"))

    def test_a_slow_but_reading_viewer_is_not_disconnected(self):
        s = self.join("Slow")
        self.assertIsNotNone(self.next_json(s, "JOIN_ACCEPT"))
        s.settimeout(1.0)
        stop = time.monotonic() + 6.0
        while time.monotonic() < stop:                   # about 1.3 MB/s: slow, but moving
            try:
                s.recv(65536)
            except socket.timeout:
                pass
            time.sleep(0.05)
        self.assertEqual(len(self.srv._sessions), 1)


class CaptureRecovers(HostCase):
    """F5: after repeated capture failures the loop kept retrying the same broken source for
    ever (mss on Windows can stay broken after a display change)."""

    def test_a_broken_source_is_replaced_and_frames_resume(self):
        self.srv.stop_sharing()
        made = []

        class Source:
            """made[0] is start_sharing()'s one-shot probe, made[1] is the capture loop's source:
            that one works once and then breaks for good; any later one works."""

            def __init__(inner):
                inner.n = len(made)
                made.append(inner)
                inner.good = FakeFrameSource()
                inner.closed = False
                inner.calls = 0

            def __call__(inner):
                inner.calls += 1
                if inner.n == 1 and inner.calls > 1:
                    raise OSError("GetDIBits failed")
                return inner.good()

            def close(inner):
                inner.closed = True
        self.srv._frame_factory = Source
        self.assertIsNone(self.srv.start_sharing())
        s = self.join("V")
        self.assertIsNotNone(self.next_json(s, "JOIN_ACCEPT"))
        frames_before = next(iter(self.srv._sessions.values())).frames_sent
        self.assertTrue(wait_for(
            lambda: next(iter(self.srv._sessions.values())).frames_sent > frames_before + 2, timeout=10.0),
            "frames never resumed after the source broke")
        self.assertTrue(made[1].closed)
        self.assertEqual(self.thread_errors, [])

    def test_the_old_source_is_kept_when_the_factory_fails(self):
        old = object()
        self.srv._frame_factory = lambda: (_ for _ in ()).throw(RuntimeError("no display"))
        with self.assertLogs("screenshare.server", level="ERROR"):
            self.assertIs(self.srv._recreate_source(old), old)


class PowerShellPath(unittest.TestCase):
    """S4: a bare 'powershell.exe' is resolved by CreateProcess from the current directory
    before System32. The fixed System32 path is used when it exists."""

    def test_uses_the_system32_path_when_it_exists(self):
        from screenshare import system_network as sn
        root = os.path.join("C:" + os.sep, "Windows")
        want = os.path.join(root, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
        self.assertEqual(sn.powershell_path({"SystemRoot": root}, isfile=lambda p: p == want), want)
        self.assertEqual(sn.PowerShellRunner(exe=None).exe, sn.powershell_path())

    def test_falls_back_to_the_bare_name(self):
        from screenshare import system_network as sn
        self.assertEqual(sn.powershell_path({}, isfile=lambda p: True), "powershell.exe")
        self.assertEqual(sn.powershell_path({"SystemRoot": "C:\\Windows"}, isfile=lambda p: False),
                         "powershell.exe")

    def test_an_explicit_exe_is_still_honoured(self):
        from screenshare import system_network as sn
        self.assertEqual(sn.PowerShellRunner(exe="custom.exe").exe, "custom.exe")
