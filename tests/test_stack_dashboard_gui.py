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
                         ["Application", "Transport", "Network", "Data Link", "Physical"])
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
        dash.geometry("900x560")
        pump()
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
        self.assertTrue(any("Application data" in t and "Bits" in t for t in shown))   # teaching line kept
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


if __name__ == "__main__":
    unittest.main()
