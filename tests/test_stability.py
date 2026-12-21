"""Stability regressions: the OS refusing a new thread, bad host text, and a
failing cleanup step must never leave the app stuck or crash it."""

import queue
import threading
import unittest
import unittest.mock

from screenshare import client as client_mod
from screenshare import config
from screenshare import server as server_mod


class StartSharingThreadFailure(unittest.TestCase):
    def test_start_sharing_reports_refusal_and_stays_stopped(self):
        events = queue.Queue()
        host = server_mod.HostServer(
            events, frame_factory=lambda: (lambda: (b"jpg", (64, 48)))
        )
        real_start = threading.Thread.start

        def refuse(thread):
            if thread.name in ("accept", "capture"):
                raise RuntimeError("can't start new thread")
            return real_start(thread)

        with unittest.mock.patch.object(threading.Thread, "start", refuse):
            problem = host.start_sharing()
        self.assertIsNotNone(problem)
        self.assertIn("workers", problem)
        self.assertEqual(host.state, "stopped")
        self.assertIsNone(host.listener)
        self.assertIsNone(host.session_code)
        # Nothing left listening: starting again works (the port was released).
        self.assertIsNone(host.start_sharing())
        host.stop_sharing()


class ViewerConnectErrors(unittest.TestCase):
    def test_bad_host_text_returns_to_disconnected_with_reason(self):
        events = queue.Queue()
        viewer = client_mod.ViewerClient(events, "t")
        viewer.connect("", "ABCD2345")  # socket.connect raises ValueError, not OSError
        kind, detail = events.get_nowait()
        self.assertEqual(kind, "connect_failed")
        self.assertTrue(detail)
        self.assertEqual(viewer.state, client_mod.DISCONNECTED)

    def test_refused_worker_thread_does_not_leave_client_authenticating(self):
        events = queue.Queue()
        viewer = client_mod.ViewerClient(events, "t")

        class FakeSocket:
            def settimeout(self, _t):
                pass

            def connect(self, _addr):
                pass

            def setsockopt(self, *_a):
                pass

            def close(self):
                pass

        real_socket = client_mod.socket.socket
        real_start = threading.Thread.start

        def refuse(thread):
            if thread.name.startswith("viewer-"):
                raise RuntimeError("can't start new thread")
            return real_start(thread)

        with (
            unittest.mock.patch.object(
                client_mod.socket, "socket", lambda *a, **k: FakeSocket()
            ),
            unittest.mock.patch.object(threading.Thread, "start", refuse),
        ):
            viewer.connect("127.0.0.1", "ABCD2345")
        kind, _detail = events.get_nowait()
        self.assertEqual(kind, "connect_failed")
        self.assertEqual(viewer.state, client_mod.DISCONNECTED)
        self.assertIsNone(viewer.sock)
        self.assertIsNotNone(real_socket)


if __name__ == "__main__":
    unittest.main()
