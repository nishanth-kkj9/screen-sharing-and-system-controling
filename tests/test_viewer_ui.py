"""Viewer window redesign: plain-words status, state-dependent buttons (including the
CONTROLLING fix), locked fields while connected, Enter to connect, empty screen text,
coloured border. The pure-text tests run without Tk; the window tests need Tk."""
import gc
import os
import tempfile
import unittest
from unittest import mock

try:
    import tkinter as tk
    _root = tk.Tk()
    _root.destroy()
    HAVE_TK = True
except Exception:
    HAVE_TK = False

from screenshare import client as C
from screenshare import settings, transport_view as tv

ALL_STATES = (C.DISCONNECTED, C.CONNECTING, C.AUTHENTICATING, C.VIEW_ONLY,
              C.REQUEST_PENDING, C.CONTROLLING)


class ViewerText(unittest.TestCase):
    def test_state_names_match_the_client_constants(self):
        self.assertEqual(
            (tv.VIEWER_DISCONNECTED, tv.VIEWER_CONNECTING, tv.VIEWER_AUTHENTICATING,
             tv.VIEWER_VIEW_ONLY, tv.VIEWER_REQUEST_PENDING, tv.VIEWER_CONTROLLING),
            ALL_STATES)

    def test_every_state_has_a_headline_and_hint(self):
        kinds = {"idle", "busy", "sharing", "request", "control"}
        for state in ALL_STATES:
            kind, headline, hint = tv.viewer_header(state, "10.0.0.5")
            self.assertIn(kind, kinds, state)
            self.assertTrue(headline and hint, state)

    def test_headline_names_the_host_and_says_who_is_in_control(self):
        self.assertEqual(tv.viewer_header(C.CONTROLLING, "10.0.0.5")[1],
                         "You are controlling 10.0.0.5")
        self.assertEqual(tv.viewer_header(C.VIEW_ONLY, "10.0.0.5")[1], "Watching 10.0.0.5")
        self.assertEqual(tv.viewer_header(C.DISCONNECTED)[1], "Not connected")
        self.assertIn("the Host", tv.viewer_header(C.VIEW_ONLY, "")[1])

    def test_colour_is_never_the_only_signal(self):
        headlines = {tv.viewer_header(s, "h")[1] for s in ALL_STATES}
        self.assertEqual(len(headlines), len(ALL_STATES))

    def test_notices(self):
        self.assertIn("took control back", tv.viewer_notice("control revoked"))
        self.assertIn("declined", tv.viewer_notice("control denied: host_rejected"))
        self.assertIn("busy", tv.viewer_notice("control denied: busy"))
        self.assertIn("ended", tv.viewer_notice("connection closed"))
        self.assertIsNone(tv.viewer_notice("control granted"))

    def test_empty_text(self):
        self.assertIn("press Connect", tv.viewer_empty_text(C.DISCONNECTED))
        self.assertIn("first picture", tv.viewer_empty_text(C.VIEW_ONLY))


@unittest.skipUnless(HAVE_TK, "needs tkinter and a display")
class ViewerWindowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["SCREENSHARE_SETTINGS"] = os.path.join(self.tmp.name, "s.json")
        self.root = tk.Tk()
        self.root.withdraw()
        from screenshare import gui
        self.gui = gui
        self.win = gui.ViewerWindow(self.root, lambda ev: C.ViewerClient(ev, "pc"))

    def tearDown(self):
        self.win._alive = False
        for after_id in (self.win._after_id, self.win._frames_after_id):
            self.root.after_cancel(after_id)
        self.root.destroy()
        os.environ.pop("SCREENSHARE_SETTINGS", None)
        self.tmp.cleanup()
        gc.collect()

    def states(self, state):
        self.win.client.state = state
        self.win._on_state(state)
        w = self.win
        return {n: str(getattr(w, n).cget("state")) for n in (
            "connect_button", "disconnect_button", "request_button", "release_button",
            "host_entry", "code_entry")}

    def test_buttons_follow_the_state(self):
        expect = {
            C.DISCONNECTED: ("normal", "disabled", "disabled", "disabled", "normal"),
            C.AUTHENTICATING: ("disabled", "normal", "disabled", "disabled", "disabled"),
            C.VIEW_ONLY: ("disabled", "normal", "normal", "disabled", "disabled"),
            C.REQUEST_PENDING: ("disabled", "normal", "disabled", "normal", "disabled"),
            C.CONTROLLING: ("disabled", "normal", "disabled", "normal", "disabled"),
        }
        for state, (conn, disc, req, rel, entry) in expect.items():
            got = self.states(state)
            self.assertEqual(
                (got["connect_button"], got["disconnect_button"], got["request_button"],
                 got["release_button"], got["host_entry"]),
                (conn, disc, req, rel, entry), state)
            self.assertEqual(got["code_entry"], entry, state)

    def test_controlling_can_disconnect_and_cannot_connect_again(self):
        """Regression: the old window left Connect enabled and Disconnect disabled
        while controlling (it compared the state with a bool)."""
        got = self.states(C.CONTROLLING)
        self.assertEqual(got["connect_button"], "disabled")
        self.assertEqual(got["disconnect_button"], "normal")

    def test_release_button_becomes_cancel_request_while_pending(self):
        self.states(C.REQUEST_PENDING)
        self.assertEqual(self.win.release_button.cget("text"), "Cancel Request")
        self.states(C.CONTROLLING)
        self.assertEqual(self.win.release_button.cget("text"), "Release Control")

    def test_header_text_and_title(self):
        self.win._host = "10.0.0.5"
        self.states(C.CONTROLLING)
        self.assertEqual(self.win.state_label.cget("text"), "You are controlling 10.0.0.5")
        self.assertIn("10.0.0.5", self.root.title())
        self.states(C.DISCONNECTED)
        self.assertEqual(self.win.state_label.cget("text"), "Not connected")
        self.assertEqual(self.root.title(), "Screen Share - Viewer")

    def test_disconnect_removes_the_last_picture_and_explains(self):
        from PIL import Image
        self.states(C.VIEW_ONLY)
        self.win.screen.set_image(Image.new("RGB", (64, 36), "red"))
        self.assertIsNotNone(self.win.screen.image)
        self.states(C.DISCONNECTED)
        self.assertIsNone(self.win.screen.image)
        self.assertIn("No screen yet", self.win.screen.message)

    def test_border_marks_pending_and_controlling_only(self):
        style = self.win.screen._style
        name = self.win.screen._style_name
        self.states(C.CONTROLLING)
        self.assertEqual(style.lookup(name, "background"), self.gui.STATE_COLORS["control"])
        self.states(C.REQUEST_PENDING)
        self.assertEqual(style.lookup(name, "background"), self.gui.STATE_COLORS["request"])
        self.states(C.VIEW_ONLY)
        self.assertEqual(style.lookup(name, "background"), self.win.screen._default_border)

    def test_enter_key_is_bound_on_both_fields(self):
        self.assertTrue(self.win.host_entry.bind("<Return>"))
        self.assertTrue(self.win.code_entry.bind("<Return>"))

    def test_connect_uppercases_the_code_and_starts_one_worker(self):
        self.win.host_entry.delete(0, "end")
        self.win.host_entry.insert(0, "192.168.1.20")
        self.win.code_entry.insert(0, "abcd2345")
        with mock.patch("screenshare.gui.threading.Thread") as worker:
            self.win.on_connect()
            self.assertEqual(worker.call_args.kwargs["args"], ("192.168.1.20", "ABCD2345"))
            self.assertEqual(self.win.code_entry.get(), "ABCD2345")
            self.assertEqual(self.win.state_label.cget("text"), "Connecting to 192.168.1.20...")
            self.assertEqual(str(self.win.connect_button.cget("state")), "disabled")

    def test_enter_while_not_disconnected_does_nothing(self):
        self.win.client.state = C.AUTHENTICATING
        with mock.patch("screenshare.gui.threading.Thread") as worker:
            self.win.on_connect()
        worker.assert_not_called()

    def test_missing_code_still_shows_the_error_and_stays_idle(self):
        with mock.patch("screenshare.gui.messagebox.showerror") as box:
            self.win.on_connect()
        box.assert_called_once()
        self.assertEqual(self.win.state_label.cget("text"), "Not connected")

    def test_failed_connect_returns_the_window_to_idle(self):
        self.win.host_entry.delete(0, "end")
        self.win.host_entry.insert(0, "10.0.0.9")
        self.win.code_entry.insert(0, "ABCD2345")
        with mock.patch("screenshare.gui.threading.Thread"):
            self.win.on_connect()
        with mock.patch("screenshare.gui.messagebox.showerror") as box:
            self.win._on_connect_failed("timed out")
        box.assert_called_once()
        self.assertEqual(str(self.win.connect_button.cget("state")), "normal")
        self.assertEqual(str(self.win.host_entry.cget("state")), "normal")
        self.assertEqual(self.win.state_label.cget("text"), "Not connected")

    def test_revoked_control_is_explained_in_the_hint(self):
        self.states(C.VIEW_ONLY)
        self.win._on_log("control revoked")
        self.assertIn("took control back", self.win.hint_label.cget("text"))
        self.states(C.VIEW_ONLY)                      # next state change clears the notice
        self.assertIn("Request Control", self.win.hint_label.cget("text"))

    def test_old_widget_names_still_exist(self):
        for name in ("host_entry", "code_entry", "connect_button", "disconnect_button",
                     "request_button", "release_button", "state_label", "hint_label", "screen"):
            self.assertTrue(hasattr(self.win, name), name)

    def test_canvas_input_bindings_are_unchanged(self):
        canvas = self.win.screen.canvas
        for sequence in ("<Motion>", "<ButtonPress-1>", "<ButtonRelease-1>", "<ButtonPress-3>",
                         "<ButtonRelease-3>", "<MouseWheel>", "<KeyPress>", "<KeyRelease>"):
            self.assertTrue(canvas.bind(sequence), sequence)

    def test_picture_rectangle_ignores_the_border(self):
        """The coloured ring is the frame's padding, so the picture position used for
        mouse mapping must not move when the border colour changes."""
        from PIL import Image
        self.root.deiconify()
        self.root.update()
        self.win.screen.set_image(Image.new("RGB", (160, 90), "blue"))
        before = self.win.screen._rect
        self.win.screen.set_border("#2563eb")
        self.root.update()
        self.win.screen._draw()
        self.assertEqual(self.win.screen._rect, before)

    def test_minimum_size_never_clips_the_header_at_150_percent(self):
        """Regression: a fixed 720x540 minimum cut the title and the hint off when
        Windows reports 150% display scaling. The window is built after the scaling
        is set, because Tk fonts take their size when they are created."""
        root = tk.Tk()
        try:
            root.withdraw()
            root.tk.call("tk", "scaling", 2.0)               # 96 dpi * 150%
            win = self.gui.ViewerWindow(root, lambda ev: C.ViewerClient(ev, "pc"))
            win.client.state = C.CONTROLLING                 # the longest hint
            win._on_state(C.CONTROLLING)
            root.deiconify()                                 # wraplength follows the width
            root.update()
            width, height = root.minsize()
            self.assertGreaterEqual((width, height), (720, 540))
            self.assertGreaterEqual(width, root.winfo_reqwidth())
            self.assertGreaterEqual(height, root.winfo_reqheight())
            win._alive = False
            for after_id in (win._after_id, win._frames_after_id):
                root.after_cancel(after_id)
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
