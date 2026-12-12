"""Recorder: every sample of both computers written to CSV with clear dates/times.
Data comes from real snapshot builders (no invented values); values are compared back from the files."""
import csv
import datetime
import json
import os
import tempfile
import unittest

from screenshare import netstack_model as nm
from screenshare import recorder as rec
from screenshare import telemetry as tm
from tests.test_netstack_model_view import HOST_APP, raw_windows

T0 = 1796193011.482            # fixed wall-clock seconds (2026-12-02 ...), injected: no real clock in tests


def snap(role="host", app=None, raw=None):
    return nm.build_snapshot(role, raw or raw_windows(), app or HOST_APP, 102.0, "192.168.1.5", "192.168.1.9")


def entry(state="live", seq=1, parsed=True, name="Laptop B", age=0.4, data=None):
    p = None
    if parsed:
        p = tm.parse_message(tm.envelope("viewer", seq, data or snap("viewer", {"connected": True, "state": "viewing"})))
    return {"id": "v1", "name": name, "peer": "x", "connected": state != "disconnected", "parsed": p,
            "age": age, "freshness": "live", "state": state, "note": None}


def read(path):
    with open(path, newline="", encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh))


class Recording(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.clock = [T0]
        self.r = rec.Recorder(self.tmp.name, "host", wall=lambda: self.clock[0])
        self.path = self.r.start()

    def tearDown(self):
        self.r.stop()
        self.tmp.cleanup()

    def metrics(self):
        return read(os.path.join(self.path, "metrics.csv"))

    def test_files_and_exact_columns(self):
        self.assertEqual(sorted(os.listdir(self.path)), ["events.csv", "metrics.csv", "session.json", "tables.csv"])
        with open(os.path.join(self.path, "metrics.csv"), encoding="utf-8-sig") as fh:
            self.assertEqual(next(csv.reader(fh)), rec.METRIC_COLUMNS)
        self.assertEqual(rec.METRIC_COLUMNS[:5], ["time_local", "time_utc", "epoch_s", "elapsed_s", "side"])

    def test_every_local_metric_is_written_exactly_as_measured(self):
        data = snap()
        self.r.record(data, [])
        rows = [x for x in self.metrics() if x["side"] == "this"]
        want = {m["id"]: m for layer in data["layers"].values() for m in layer["metrics"]}
        self.assertEqual(sorted(x["metric_id"] for x in rows), sorted(want))
        for row in rows:
            m = want[row["metric_id"]]
            self.assertEqual((row["unit"], row["status"], row["scope"], row["source"]),
                             (m["unit"] or "", m["status"], m["scope"] or "", m["source"] or ""))
            if m["value"] is None:
                self.assertEqual(row["value"], "", m["id"])              # unavailable stays empty, never 0
                self.assertNotEqual(row["status"], "available")
            elif isinstance(m["value"], bool):
                self.assertEqual(row["value"], "true" if m["value"] else "false")
            elif isinstance(m["value"], (int, float)):
                self.assertAlmostEqual(float(row["value"]), float(m["value"]), places=6)
            else:
                self.assertEqual(row["value"], str(m["value"]))
            self.assertEqual(row["computer"], data["meta"]["computer"])
            self.assertEqual(row["role"], "host")

    def test_clear_dates_and_times(self):
        self.r.record(snap(), [])
        self.clock[0] = T0 + 2.5
        self.r.record(snap(), [])
        rows = self.metrics()
        first, last = rows[0], rows[-1]
        local = datetime.datetime.fromisoformat(first["time_local"])
        utc = datetime.datetime.fromisoformat(first["time_utc"])
        self.assertIsNotNone(local.utcoffset())                              # local time carries its offset
        self.assertEqual(utc.utcoffset(), datetime.timedelta(0))
        self.assertEqual(local.timestamp(), utc.timestamp())
        self.assertAlmostEqual(local.timestamp(), T0, places=2)
        self.assertAlmostEqual(float(first["epoch_s"]), T0, places=2)
        self.assertEqual(float(first["elapsed_s"]), 0.0)
        self.assertEqual(float(last["elapsed_s"]), 2.5)
        self.assertRegex(first["time_local"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}[+-]\d{2}:\d{2}$")

    def test_remote_samples_are_written_once_per_telemetry_message(self):
        e = entry(seq=1)
        self.r.record(snap(), [e])
        self.clock[0] += 1
        self.r.record(snap(), [dict(e, age=1.4)])                            # same message, only older: not a new sample
        remote = [x for x in self.metrics() if x["side"] == "remote"]
        n_layer = sum(len(l["metrics"]) for l in e["parsed"]["layers"].values())
        self.assertEqual(len(remote), n_layer)
        self.clock[0] += 1
        self.r.record(snap(), [entry(seq=2)])                                # a new message: a new batch
        remote = [x for x in self.metrics() if x["side"] == "remote"]
        self.assertEqual(len(remote), 2 * n_layer)
        self.assertEqual({x["computer"] for x in remote}, {e["parsed"]["meta"]["computer"]})
        self.assertEqual({x["role"] for x in remote}, {"viewer"})
        self.assertEqual({x["data_state"] for x in remote}, {"live"})

    def test_withheld_waiting_and_unsupported_remote_write_no_values_only_events(self):
        for state, seq in (("withheld", 1), ("waiting", 2), ("unsupported", 3)):
            e = entry(state=state, seq=seq, parsed=False)
            if state == "withheld":
                e["parsed"] = {"withheld": True, "layers": {}, "meta": {}, "seq": 1}
            self.r.record(snap(), [e])
        self.assertEqual([x for x in self.metrics() if x["side"] == "remote"], [])
        events = read(os.path.join(self.path, "events.csv"))
        self.assertEqual([x["event"] for x in events if x["event"].startswith("remote_")],
                         ["remote_withheld", "remote_waiting", "remote_unsupported"])

    def test_state_changes_are_events_and_only_once(self):
        e = entry(seq=1)
        self.r.record(snap(), [e])
        self.clock[0] += 1
        self.r.record(snap(), [dict(e, state="disconnected", connected=False, age=3.4)])
        self.clock[0] += 1
        self.r.record(snap(), [dict(e, state="disconnected", connected=False, age=4.4)])
        events = [x["event"] for x in read(os.path.join(self.path, "events.csv"))]
        self.assertEqual(events.count("remote_disconnected"), 1)
        self.assertEqual(events.count("remote_live"), 1)
        self.assertEqual(events[0], "recording_started")
        remote = [x for x in self.metrics() if x["side"] == "remote"]
        self.assertTrue(remote)                                              # last data stays, but is not repeated
        self.assertEqual(len({x["time_utc"] for x in remote}), 1)

    def test_tables_are_written_cell_by_cell_and_only_when_they_change(self):
        data = snap()
        self.r.record(data, [])
        tables = read(os.path.join(self.path, "tables.csv"))
        cells = sum(len(t["rows"]) * len(t["columns"]) for l in data["layers"].values() for t in l["tables"].values())
        self.assertEqual(len([x for x in tables if x["side"] == "this"]), cells)
        self.clock[0] += 1
        self.r.record(data, [])
        self.assertEqual(len(read(os.path.join(self.path, "tables.csv"))), len(tables))     # unchanged: not repeated
        name = next(iter(data["layers"]["network"]["tables"]))
        data["layers"]["network"]["tables"][name]["rows"][0][0] = "CHANGED"
        self.r.record(data, [])
        after = read(os.path.join(self.path, "tables.csv"))
        self.assertGreater(len(after), len(tables))
        self.assertIn("CHANGED", [x["value"] for x in after])
        self.assertEqual({"time_local", "time_utc", "epoch_s", "side", "computer", "layer", "table", "row", "column", "value"},
                         set(after[0]))

    def test_spreadsheet_formula_text_is_neutralised(self):
        data = snap()
        data["layers"]["physical"]["metrics"][0] = tm.metric("phy.ssid", "Wi-Fi network (SSID)", "=HYPERLINK(\"http://x\")",
                                                            "", "s", "wireless_link", tm.AVAILABLE)
        self.r.record(data, [])
        row = next(x for x in self.metrics() if x["metric_id"] == "phy.ssid")
        self.assertEqual(row["value"], "'=HYPERLINK(\"http://x\")")
        data["layers"]["physical"]["metrics"][1] = tm.metric("phy.test_neg", "t", -60, "dBm", "s", "wireless_link", tm.AVAILABLE)
        self.r.record(data, [])
        neg = next(x for x in self.metrics() if x["metric_id"] == "phy.test_neg")
        self.assertFalse(neg["value"].startswith("'"))                       # real negative numbers untouched

    def test_file_is_readable_while_recording(self):
        self.r.record(snap(), [])
        self.assertGreater(len(self.metrics()), 50)                          # flushed, no need to stop first

    def test_session_json_describes_the_files_and_is_finished_on_stop(self):
        self.r.record(snap(), [entry()])
        with open(os.path.join(self.path, "session.json"), encoding="utf-8") as fh:
            info = json.load(fh)
        self.assertEqual((info["role"], info["finished"]), ("host", False))
        self.r.stop()
        with open(os.path.join(self.path, "session.json"), encoding="utf-8") as fh:
            info = json.load(fh)
        self.assertTrue(info["finished"])
        self.assertEqual(info["rows"]["metrics"], len(self.metrics()))
        for key in ("started_local", "started_utc", "stopped_local", "timezone_offset", "platform", "python", "columns", "how_to_read"):
            self.assertIn(key, info)
        self.r.stop()                                                        # idempotent

    def test_sessions_never_overwrite_each_other(self):
        other = rec.Recorder(self.tmp.name, "host", wall=lambda: T0)
        p2 = other.start()
        self.assertNotEqual(p2, self.path)
        other.stop()

    def test_a_write_failure_stops_recording_without_raising(self):
        self.r._metrics_fh.close()                                           # simulate a full/removed disk
        self.r.record(snap(), [])                                            # must not raise
        self.assertFalse(self.r.active)
        self.assertTrue(self.r.last_error)


if __name__ == "__main__":
    unittest.main()
