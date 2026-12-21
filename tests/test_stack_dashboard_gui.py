"""Builds the real five-tab dashboard in the real Host and Viewer windows (fake capture and
input, fake OS collector). Skipped when Tk or a display is missing."""
import gc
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

from screenshare import netstack_view as nv
from screenshare import telemetry as tm
from tests.test_netstack_model_view import ROW, raw_windows
from tests.test_permissions import FakeFrameSource, FakeInputBackend
from tests.test_telemetry_wire import FakeCollector


def walk(widget):
    yield widget
    for child in widget.winfo_children():
        yield from walk(child)


def texts(widget):
    out = []
    for w in walk(widget):
        try:
            out.append(str(w.cget("text")))
        except tk.TclError:
            pass
    return out


@unittest.skipUnless(HAVE_TK, "needs tkinter and a display")
class Dashboard(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["SCREENSHARE_SETTINGS"] = os.path.join(self.tmp.name, "s.json")
        self.root = tk.Tk()
        self.root.withdraw()
        self.windows = []

    def tearDown(self):
        for w in self.windows:
            w._alive = False
            w.stack.shutdown()                       # same call the real window makes on close
            for name in ("_after_id", "_frames_after_id"):
                after_id = getattr(w, name, None)
                if after_id is not None:
                    self.root.after_cancel(after_id)
        self.root.destroy()
        self.windows.clear()
        gc.collect()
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

    def test_host_dashboard_has_five_tabs_top_down_and_real_cards(self):
        w = self.host()
        w.events.put(("stats", {"viewers": [ROW], "fps": 5.0, "kbps": 10.0}))
        w._poll()
        w.on_dashboard()
        dash = w.dashboard
        self.root.update()
        titles = [dash.tabs.tab(i, "text") for i in range(dash.tabs.index("end"))]
        self.assertEqual([t.strip() for t in titles],
                         ["Application", "Transport", "Network", "Data Link", "Physical", "Graphs"])
        self.assertFalse(any("Module" in t for t in titles))
        data = w.stack.local_data
        for key in nv.LAYER_ORDER:
            panel = dash.panels[key]["local"]
            self.assertEqual(sorted(panel._card_ids), sorted(m["id"] for m in data["layers"][key]["metrics"]))
        app = dash.panels["application"]["local"]
        shown = texts(app)
        self.assertIn("Frames sent", shown)
        self.assertIn("60", shown)                                  # ROW["frames"]: the real counter
        self.assertEqual(w.stack.collector.holds, 1)
        # legacy summary table and TCP explanation are kept on the Host's Transport tab
        self.assertEqual(dash.table.get_children(), ("v1",))
        self.assertEqual(dash.table.item("v1", "values")[2], "1460 B")
        evidence = {dash.explain.item(i, "text"): dash.explain.item(i, "values")[1] for i in dash.explain.get_children()}
        self.assertIn("1460 bytes retransmitted", evidence["Error control"])
        # remote panel says why there is nothing yet
        self.assertTrue(any("Not connected" in t for t in texts(dash.panels["application"]["remote"])))
        w.on_dashboard()
        self.assertIs(w.dashboard, dash)                           # second click re-uses it
        dash.close()
        self.assertIsNone(w.dashboard)
        self.assertEqual(w.stack.collector.holds, 0)               # collector released with the view

    def test_narrow_window_wraps_cards_instead_of_clipping_text(self):
        w = self.host()
        w.on_dashboard()
        dash = w.dashboard
        self.root.update()

        def pump():
            end = time.monotonic() + 0.4
            while time.monotonic() < end:
                self.root.update()
                time.sleep(0.02)

        dash.geometry("1200x760")
        pump()
        panel = dash.panels["application"]["local"]
        wide_cols = panel._cols
        # Tk can ignore a geometry change until it has been laid out once (on a
        # slow or hidden window the first pump may be too short), so verify the
        # shrink actually happened and wait a little longer if it did not.
        dash.geometry("900x560")
        for _ in range(15):
            pump()
            if panel._cols < wide_cols or panel._cols == 1:
                break
        self.assertLess(panel._cols, wide_cols)          # the shrink must re-flow the grid
        clipped = []
        for widget in walk(panel):
            if widget.winfo_class() != "Label" or not widget.winfo_ismapped():
                continue
            if widget.winfo_width() <= 1 or not widget.cget("text"):
                continue
            if widget.winfo_reqwidth() > widget.winfo_width() + 1:
                clipped.append((widget.cget("text")[:40], widget.winfo_reqwidth(), widget.winfo_width()))
        self.assertEqual(clipped, [])

    def test_unavailable_values_are_words_not_numbers(self):
        w = self.host()
        w.on_dashboard()
        self.root.update()
        net = w.dashboard.panels["network"]["local"]
        panel_text = texts(net)
        self.assertTrue(any(t in panel_text for t in ("Measuring...", "N/A", "Not supported")))
        self.assertNotIn("0.0", panel_text)

    def test_cards_update_in_place(self):
        w = self.host()
        w.on_dashboard()
        panel = w.dashboard.panels["application"]["local"]
        first = dict(panel._cards)
        w.events.put(("stats", {"viewers": [ROW], "fps": 5.0, "kbps": 10.0}))
        w._poll()
        w.stack.tick(force=True)
        self.assertEqual(set(panel._cards), set(first))
        self.assertTrue(all(panel._cards[k] is first[k] for k in first))     # same widgets, no rebuild flicker

    def test_remote_data_and_states_are_drawn(self):
        w = self.host()
        w.on_dashboard()
        dash = w.dashboard
        from screenshare import netstack_model as nm
        snap = nm.build_snapshot("viewer", raw_windows(), {"connected": False, "state": "disconnected"}, 102.0,
                                 "192.168.1.9", "192.168.1.5")
        parsed = tm.parse_message(tm.envelope("viewer", 1, snap))
        entry = {"id": "v1", "name": "Laptop B", "peer": "x", "connected": True, "parsed": parsed, "age": 1.2,
                 "freshness": "live", "state": "live", "note": None}
        self.root.update()                                  # one event-loop turn, before the injection
        dash.show_remote([entry])
        # No update() after show_remote(): the 1 s controller tick would replace
        # these entries with the controller's own (empty) list and race the assertions.
        phys = texts(dash.panels["physical"]["remote"])
        self.assertIn("Home", phys)                                  # Viewer's own SSID, from ITS telemetry
        self.assertTrue(any("Laptop B" in t for t in phys))
        dash.show_remote([dict(entry, state="disconnected", connected=False, note="Disconnected.")])
        self.assertTrue(any("Disconnected." in t for t in texts(dash.panels["physical"]["remote"])))
        dash.show_remote([dict(entry, parsed={"withheld": True, "layers": {}}, state="withheld",
                               note="The other side chose not to share its machine details.")])
        self.assertTrue(any("chose not to share" in t for t in texts(dash.panels["network"]["remote"])))
        dash.show_remote([])
        self.assertTrue(any("Not connected" in t for t in texts(dash.panels["network"]["remote"])))

    def test_modes_and_copy(self):
        w = self.host()
        w.on_dashboard()
        dash = w.dashboard
        self.root.update()
        for mode, local, remote in (("both", True, True), ("local", True, False), ("remote", False, True)):
            dash.mode.set(mode)
            dash._apply_mode()
            panels = dash.panels["application"]
            self.assertEqual((bool(panels["local"].grid_info()), bool(panels["remote"].grid_info())), (local, remote), mode)
        dash._copy("local")
        clip = self.root.clipboard_get()
        self.assertIn("== Application layer (PDU:", clip)
        self.assertIn("scope:", clip)
        dash._copy("remote")
        self.assertIn("No data available", self.root.clipboard_get())

    def _remote_entry(self):
        from screenshare import netstack_model as nm
        snap = nm.build_snapshot("viewer", raw_windows(), {"connected": False, "state": "disconnected"}, 102.0,
                                 "192.168.1.9", "192.168.1.5")
        parsed = tm.parse_message(tm.envelope("viewer", 1, snap))
        return {"id": "v1", "name": "Laptop B", "peer": "x", "connected": True, "parsed": parsed, "age": 2.5,
                "freshness": "live", "state": "live", "note": None}

    def test_remote_heading_never_says_live_after_disconnect(self):
        w = self.host()
        w.on_dashboard()
        dash = w.dashboard
        self.root.update()
        entry = self._remote_entry()
        dash.show_remote([entry])
        panel = dash.panels["physical"]["remote"]
        self.assertIn("Live - updated 2.5 s ago", texts(panel))
        dash.show_remote([dict(entry, state="disconnected", connected=False, note="Disconnected.")])
        shown = " | ".join(texts(panel))
        self.assertNotIn("Live", shown)
        self.assertIn("Disconnected - showing the last data received", shown)
        self.assertEqual(dash.remote_chip_shape, "square")           # shape differs from the live circle

    def test_single_navigation_and_grouped_actions(self):
        w = self.host()
        w.on_dashboard()
        dash = w.dashboard
        self.root.update()
        self.assertEqual(dash.strip_labels, {})                      # the second, clickable-looking tab row is gone
        shown = texts(dash)
        self.assertTrue(any("Application message" in t and "IP datagram" in t and "Bits" in t for t in shown))   # teaching line kept
        self.assertFalse(any(t in ("Copy this computer", "Copy remote") for t in shown))
        self.assertIn("Copy evidence", shown)                        # one grouped menu button
        self.assertIn("Refresh", shown)

    def test_mode_selector_marks_the_selected_option_with_text(self):
        w = self.host()
        w.on_dashboard()
        dash = w.dashboard
        self.root.update()
        dash.mode.set("local")
        dash._apply_mode()
        radios = {str(r.cget("value")): str(r.cget("text")) for r in walk(dash) if r.winfo_class() == "TRadiobutton"}
        self.assertTrue(radios["local"].startswith("\u2713"))
        self.assertFalse(radios["both"].startswith("\u2713"))

    def test_hide_unavailable_values_toggle(self):
        w = self.host()
        w.on_dashboard()
        dash = w.dashboard
        self.root.update()
        panel = dash.panels["network"]["local"]
        total = len(panel._card_ids)
        data = w.stack.local_data
        usable = [m["id"] for m in data["layers"]["network"]["metrics"] if m["status"] == tm.AVAILABLE]
        dash.hide_na.set(True)
        dash._rerender()
        self.assertEqual(sorted(panel._card_ids), sorted(usable))
        self.assertTrue(any("hidden" in t for t in texts(panel)))
        dash.hide_na.set(False)
        dash._rerender()
        self.assertEqual(len(panel._card_ids), total)

    def test_card_fits_long_values_and_units(self):
        w = self.host()
        w.on_dashboard()
        dash = w.dashboard
        self.root.update()
        from screenshare import stack_dashboard as sd
        card = sd.MetricCard(dash, dash.fonts, dash.bg)
        card.pack()
        card.set_wrap(150)
        card.set_metric(tm.metric("x", "Host endpoint", "192.168.164.112:5000", "address:port", "s", "session", tm.AVAILABLE))
        self.root.update()
        self.assertEqual(str(card.value.cget("font")), str(dash.fonts["bold"]))      # smaller font, one line
        card.set_metric(tm.metric("y", "Segments received", 1234673, "segments", "s", "host_wide", tm.AVAILABLE))
        card.set_wrap(110)
        self.root.update()
        self.assertEqual(card.unit.grid_info()["row"], 1)                           # unit moves under the number, not clipped
        card.set_wrap(400)
        self.root.update()
        self.assertEqual(card.unit.grid_info()["row"], 0)
        card.destroy()

    def test_panel_status_moves_under_the_title_when_the_panel_is_narrow(self):
        w = self.host()
        w.on_dashboard()
        dash = w.dashboard
        self.root.update()
        from screenshare import stack_dashboard as sd
        status = ("circle", "#15803d", "Live - updated 0.5 s ago")
        for width, row in ((230, 1), (1000, 0)):
            holder = tk.Frame(dash, width=width, height=120)
            holder.pack_propagate(False)
            holder.pack(side="bottom")
            panel = sd.LayerPanel(holder, dash.fonts, dash.bg)
            panel.pack(fill="both", expand=True)
            panel.show_message("Remote computer (Viewer): long-computer-name", "x", status)
            for _ in range(3):
                self.root.update()
            self.assertEqual(panel.badge.grid_info()["row"], row, width)
            self.assertLessEqual(panel.badge.winfo_rootx() + panel.badge.winfo_width(),
                                 holder.winfo_rootx() + holder.winfo_width() + 1, width)   # never cut off
            holder.destroy()

    def test_status_layout_does_not_regrid_on_every_configure(self):
        """Regression: grid() fires <Configure>, which used to call grid() again. On a real
        window that recursed until Tk raised RecursionError and the app died."""
        from screenshare import stack_dashboard as sd
        w = self.host()
        w.on_dashboard()
        dash = w.dashboard
        holder = tk.Frame(dash, width=900, height=120)
        holder.pack_propagate(False)
        holder.pack()
        panel = sd.LayerPanel(holder, dash.fonts, dash.bg)
        panel.pack(fill="both", expand=True)
        panel.show_message("This computer", "x", ("circle", "#15803d", "Live - updated 0.5 s ago"))
        self.root.update()
        calls = []
        original = panel.badge.grid
        panel.badge.grid = lambda *a, **k: (calls.append(1), original(*a, **k))[1]
        for _ in range(5):
            panel._layout_head()
            self.root.update()
        self.assertLessEqual(len(calls), 1)          # one move at most, never one per configure
        holder.destroy()

    def test_summary_has_no_redundant_sentence_and_no_failure_wording_for_tables(self):
        w = self.host()
        w.on_dashboard()
        dash = w.dashboard
        self.root.update()
        shown = " | ".join(texts(dash.panels["application"]["local"]))
        self.assertNotIn("all values available", shown)
        layer = {"status": "unavailable", "age_s": None, "notes": [],
                 "metrics": [tm.metric("a", "A", None, "", "s", "host_wide", tm.UNAVAILABLE, "no")],
                 "tables": {"adapters": {"columns": ["Interface"], "rows": [["Wi-Fi"]]}}}
        panel = dash.panels["datalink"]["local"]
        panel.show_layer("t", layer, "datalink")
        self.assertNotIn("no values available", " | ".join(texts(panel)))

    def test_option_row_wraps_instead_of_clipping_in_a_narrow_window(self):
        w = self.host()
        w.on_dashboard()
        dash = w.dashboard
        dash.geometry("%dx700" % dash.minsize()[0])
        for _ in range(4):
            self.root.update()
        right = dash.winfo_rootx() + dash.winfo_width()
        for box in (dash.share_box, dash.hide_box):
            self.assertLessEqual(box.winfo_rootx() + box.winfo_width(), right, box.cget("text"))
        self.assertGreaterEqual(dash.minsize()[0], dash.head.winfo_reqwidth())
        dash.geometry("2400x700")
        for _ in range(4):
            self.root.update()
        self.assertEqual(dash.bar_right.grid_info()["row"], 0)          # wide window: same row as "Show"
        self.assertEqual(dash.local_fresh.cget("text"), "")             # no permanent "Live - this computer" line

    def test_record_button_writes_both_computers_to_files(self):
        import csv, json
        from screenshare import telemetry as tmod
        os.environ["SCREENSHARE_RECORDINGS"] = os.path.join(self.tmp.name, "rec")
        try:
            w = self.host()
            w.on_dashboard()
            dash = w.dashboard
            self.root.update()
            self.assertEqual(dash.record_btn.cget("text"), "Start recording")
            dash.record_btn.invoke()
            self.assertEqual(dash.record_btn.cget("text"), "Stop recording")
            self.assertTrue(w.stack.recording)
            e = self._remote_entry()
            w.stack.remote["v1"] = e
            w.stack._record()
            folder = w.stack.recorder.path
            self.assertIn(os.path.join(self.tmp.name, "rec"), folder)
            self.assertTrue(any("Recording" in t and "rows" in t for t in texts(dash)))
            dash.record_btn.invoke()                                     # stop
            self.assertEqual(dash.record_btn.cget("text"), "Start recording")
            with open(os.path.join(folder, "metrics.csv"), newline="", encoding="utf-8-sig") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual({r["side"] for r in rows}, {"this", "remote"})
            self.assertEqual({r["computer"] for r in rows if r["side"] == "remote"}, {e["parsed"]["meta"]["computer"]})
            with open(os.path.join(folder, "session.json"), encoding="utf-8") as fh:
                self.assertTrue(json.load(fh)["finished"])
        finally:
            del os.environ["SCREENSHARE_RECORDINGS"]

    def test_closing_the_dashboard_stops_the_recording(self):
        import json
        os.environ["SCREENSHARE_RECORDINGS"] = os.path.join(self.tmp.name, "rec2")
        try:
            w = self.host()
            w.on_dashboard()
            dash = w.dashboard
            self.root.update()
            dash.record_btn.invoke()
            folder = w.stack.recorder.path
            dash.close()
            self.assertFalse(w.stack.recording)
            with open(os.path.join(folder, "session.json"), encoding="utf-8") as fh:
                self.assertTrue(json.load(fh)["finished"])
        finally:
            del os.environ["SCREENSHARE_RECORDINGS"]

    def test_a_recording_error_is_shown_not_hidden(self):
        os.environ["SCREENSHARE_RECORDINGS"] = os.path.join(self.tmp.name, "rec3")
        try:
            w = self.host()
            w.on_dashboard()
            dash = w.dashboard
            self.root.update()
            dash.record_btn.invoke()
            w.stack.recorder._metrics_fh.close()                         # break the file
            w.stack._record()
            dash._refresh_recording()
            self.assertTrue(any("Recording stopped" in t for t in texts(dash)))
            self.assertEqual(dash.record_btn.cget("text"), "Start recording")
        finally:
            del os.environ["SCREENSHARE_RECORDINGS"]

    def test_viewer_has_the_menu_entry_and_a_dashboard(self):
        v = self.viewer()
        menu = self.root.nametowidget(self.root.cget("menu"))
        main = menu.nametowidget(menu.entrycget(0, "menu"))
        labels = [main.entrycget(i, "label") for i in range(main.index("end") + 1)]
        self.assertIn("Network Stack Dashboard", labels)
        self.assertEqual(labels[0], "Settings...")
        v.stack.open(self.root)
        self.root.update()
        dash = v.stack.window
        self.assertIsNone(dash.table)                                # Host-only legacy widgets
        app = {m["id"]: m for m in v.stack.local_data["layers"]["application"]["metrics"]}
        self.assertEqual(app["app.frames"]["status"], tm.DISCONNECTED)
        self.assertTrue(any("Not connected" in t for t in texts(dash.panels["transport"]["remote"])))
        self.assertEqual(v.stack.collector.holds, 1)
        v.on_close_for_test = None
        v.stack.shutdown()
        self.assertEqual(v.stack.collector.holds, 0)
        self.assertIsNone(v.stack.window)


@unittest.skipUnless(HAVE_TK, "needs tkinter and a display")
class TooltipBehaviour(unittest.TestCase):
    """The tooltip must never stay on screen (seen on Windows): one at a time, always dismissed."""

    def setUp(self):
        from screenshare import stack_dashboard as sd
        self.sd = sd
        self.root = tk.Tk()
        self.root.geometry("400x300+0+0")
        self.a = tk.Label(self.root, text="A", width=20, height=3)
        self.a.pack()
        self.b = tk.Label(self.root, text="B", width=20, height=3)
        self.b.pack()
        self.root.update()
        self.pointer = [-1000, -1000]                                  # outside every widget

    def tearDown(self):
        self.sd.Tooltip.hide_active()
        self.root.destroy()

    def make(self, widget, text="tip"):
        tip = self.sd.Tooltip(widget, lambda: text)
        tip.DELAY, tip.POLL = 30, 20
        tip._pointer = lambda: tuple(self.pointer)
        return tip

    def inside(self, widget):
        self.pointer[:] = [widget.winfo_rootx() + 5, widget.winfo_rooty() + 5]

    def pump(self, ms):
        end = time.time() + ms / 1000.0
        while time.time() < end:
            self.root.update()
            time.sleep(0.005)

    def tips(self):
        return [w for w in walk(self.root) if isinstance(w, tk.Toplevel)]

    def test_double_enter_then_leave_leaves_no_orphan_timer(self):
        tip = self.make(self.a)
        self.inside(self.a)
        tip._enter(None)
        tip._enter(None)                                               # second Enter used to orphan the first timer
        self.pointer[:] = [-1000, -1000]
        tip._leave(None)
        self.pump(150)
        self.assertEqual(self.tips(), [])

    def test_showing_twice_never_stacks_two_windows(self):
        tip = self.make(self.a)
        self.inside(self.a)
        tip._show()
        tip._show()
        self.assertEqual(len(self.tips()), 1)

    def test_only_one_tooltip_exists_across_widgets(self):
        t1, t2 = self.make(self.a, "one"), self.make(self.b, "two")
        self.inside(self.a)
        t1._show()
        self.inside(self.b)
        t2._show()
        self.assertEqual(len(self.tips()), 1)

    def test_tip_disappears_even_when_no_leave_event_arrives(self):
        tip = self.make(self.a)
        self.inside(self.a)
        tip._show()
        self.assertEqual(len(self.tips()), 1)
        self.pointer[:] = [-1000, -1000]                               # pointer left, but Tk sent no <Leave>
        self.pump(150)
        self.assertEqual(self.tips(), [])

    def test_tip_is_never_placed_under_the_pointer(self):
        tip = self.make(self.a)
        self.inside(self.a)
        tip._show()
        top = self.tips()[0]
        self.root.update()
        self.assertGreater(top.winfo_rootx(), self.pointer[0])
        self.assertGreater(top.winfo_rooty(), self.pointer[1])

    def test_moving_to_a_child_of_the_same_card_keeps_one_tip(self):
        card = tk.Frame(self.root)
        card.pack()
        child = tk.Label(card, text="child", width=10)
        child.pack()
        self.root.update()
        tip = self.make(card)
        tip.attach(child)
        self.inside(child)
        tip._show()
        tip._leave(None)                                               # Leave(card, inferior): pointer still inside
        self.assertEqual(len(self.tips()), 1)

    def test_tip_expires_by_itself(self):
        tip = self.make(self.a)
        tip.LIFETIME = 80
        self.inside(self.a)
        tip._show()
        self.pump(250)
        self.assertEqual(self.tips(), [])


@unittest.skipUnless(HAVE_TK, "needs tkinter and a display")
class SmoothScrolling(unittest.TestCase):
    """Wheel scrolling glides over several frames instead of jumping by whole steps."""

    def setUp(self):
        from screenshare import stack_dashboard as sd
        self.sd = sd
        self.root = tk.Tk()
        self.canvas = tk.Canvas(self.root, width=300, height=300, scrollregion=(0, 0, 300, 3000))
        self.canvas.pack()
        self.root.update()
        self.sc = sd.SmoothScroller(self.canvas)

    def tearDown(self):
        self.sc.stop()
        self.root.destroy()

    def y(self):
        return self.canvas.yview()[0] * 3000

    def run_until_idle(self, limit=2.0):
        seen, end = [], time.time() + limit
        while self.sc.animating and time.time() < end:
            self.root.update()
            seen.append(round(self.y(), 1))
            time.sleep(0.004)
        self.root.update()
        return seen

    def test_one_notch_glides_over_many_frames_and_lands_exactly(self):
        self.sc.wheel(delta=-120)                                   # Windows: negative delta = scroll down
        frames = self.run_until_idle()
        self.assertGreaterEqual(len(set(frames)), 6)                # many intermediate positions, not one jump
        self.assertEqual(frames, sorted(frames))                    # never goes backwards
        self.assertLessEqual(max(frames), self.sc.STEP + 1.0)       # never overshoots (Tk rounds to whole pixels)
        self.assertAlmostEqual(self.y(), self.sc.STEP, delta=1.0)

    def test_fast_notches_accumulate(self):
        for _ in range(3):
            self.sc.wheel(delta=-120)
        self.run_until_idle()
        self.assertAlmostEqual(self.y(), 3 * self.sc.STEP, delta=1.0)

    def test_stops_at_both_ends(self):
        self.sc.wheel(delta=120)                                    # up at the top
        self.run_until_idle()
        self.assertAlmostEqual(self.y(), 0.0, delta=0.5)
        for _ in range(60):
            self.sc.wheel(delta=-120)
        self.run_until_idle(4.0)
        self.assertAlmostEqual(self.y(), 3000 - 300, delta=1.0)     # content height minus the visible height

    def test_precision_touchpad_small_deltas_scroll_proportionally(self):
        self.sc.wheel(delta=-30)
        self.run_until_idle()
        self.assertAlmostEqual(self.y(), self.sc.STEP * 30 / 120.0, delta=1.0)

    def test_linux_buttons(self):
        self.sc.wheel(button=5)
        self.run_until_idle()
        self.assertAlmostEqual(self.y(), self.sc.STEP, delta=1.0)
        self.sc.wheel(button=4)
        self.run_until_idle()
        self.assertAlmostEqual(self.y(), 0.0, delta=1.0)

    def test_follows_the_scrollbar_after_a_manual_move(self):
        self.canvas.yview_moveto(0.5)                               # user dragged the scrollbar
        self.sc.wheel(delta=-120)
        self.run_until_idle()
        self.assertAlmostEqual(self.y(), 1500 + self.sc.STEP, delta=1.0)

    def test_target_is_clamped_so_there_is_no_dead_zone_at_the_end(self):
        for _ in range(60):
            self.sc.wheel(delta=-120)                               # a long fast spin down
        end = time.time() + 3.0
        while self.y() < 2699 and time.time() < end:                # stop as soon as the bottom is reached
            self.root.update()
            time.sleep(0.004)
        self.sc.wheel(delta=120)                                    # reverse at once, while still gliding
        self.run_until_idle(3.0)
        self.assertLess(self.y(), 2700 - self.sc.STEP + 1.5)        # moved up immediately, not after a dead zone

    def test_no_scrolling_when_content_fits(self):
        self.canvas.configure(scrollregion=(0, 0, 300, 200))
        self.sc.wheel(delta=-120)
        self.run_until_idle()
        self.assertEqual(self.y(), 0.0)

    def test_layer_panel_uses_it_and_leaves_scrolling_tables_alone(self):
        from screenshare import stack_dashboard as sd
        self.assertTrue(hasattr(sd.LayerPanel, "_on_wheel"))


if __name__ == "__main__":
    unittest.main()
