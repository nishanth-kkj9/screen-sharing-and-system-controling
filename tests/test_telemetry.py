"""Telemetry format: building, sanitising untrusted data, versions, size limit, freshness."""
import json
import unittest

from screenshare import config
from screenshare import telemetry as tm


def sample_data():
    m = tm.metric("x.a", "A", 5, "ms", "src", "host_wide")
    return {"meta": {"computer": "PC"},
            "layers": {"transport": tm.layer([m], {"t": tm.table(["c1", "c2"], [[1, "a"], [2, None]])}, ["n"])}}


class Build(unittest.TestCase):
    def test_none_value_is_never_available(self):
        m = tm.metric("a", "A", None, "ms", "s", "host_wide")
        self.assertEqual(m["status"], tm.UNAVAILABLE)

    def test_non_finite_number_becomes_unavailable(self):
        self.assertEqual(tm.metric("a", "A", float("nan"), "", "s", "x")["status"], tm.UNAVAILABLE)
        self.assertIsNone(tm.metric("a", "A", float("inf"), "", "s", "x")["value"])

    def test_explicit_status_and_reason_kept(self):
        m = tm.unavailable("a", "A", "", "s", "x", tm.PERMISSION, "needs admin")
        self.assertEqual((m["status"], m["reason"], m["value"]), (tm.PERMISSION, "needs admin", None))

    def test_layer_status_derived(self):
        ok = tm.metric("a", "A", 1, "", "s", "x")
        na = tm.unavailable("b", "B", "", "s", "x", tm.UNSUPPORTED, "r")
        self.assertEqual(tm.layer([ok])["status"], "ok")
        self.assertEqual(tm.layer([ok, na])["status"], "partial")
        self.assertEqual(tm.layer([na])["status"], "unavailable")
        self.assertEqual(tm.layer([])["status"], "unavailable")

    def test_interval_clamp(self):
        self.assertEqual([tm.clamp_interval(v) for v in (0, -1, None, True, "2", 2.5)], [0] * 6)
        self.assertEqual(tm.clamp_interval(1), 1)
        self.assertEqual(tm.clamp_interval(99), config.TELEMETRY_MAX_INTERVAL)


class Parse(unittest.TestCase):
    def msg(self, **over):
        m = tm.envelope("host", 1, sample_data())
        m.update(over)
        return json.loads(json.dumps(m))

    def test_roundtrip(self):
        p = tm.parse_message(self.msg())
        self.assertEqual(p["role"], "host")
        self.assertEqual(p["layers"]["transport"]["metrics"][0]["value"], 5)
        self.assertEqual(p["layers"]["transport"]["tables"]["t"]["rows"][1], [2, None])

    def test_unknown_version_refused(self):
        with self.assertRaises(tm.TelemetryError):
            tm.parse_message(self.msg(version=2))
        with self.assertRaises(tm.TelemetryError):
            tm.parse_message(self.msg(version=True))

    def test_bad_role_seq_data(self):
        for bad in ({"role": "admin"}, {"seq": "1"}, {"data": []}, {"data": {"layers": {}}}):
            with self.assertRaises(tm.TelemetryError, msg=str(bad)):
                tm.parse_message(self.msg(**bad))

    def test_withheld(self):
        p = tm.parse_message(self.msg(data={"withheld": True}))
        self.assertTrue(p["withheld"])
        self.assertEqual(p["layers"], {})

    def test_hostile_values_are_cleaned(self):
        data = sample_data()
        lay = data["layers"]["transport"]
        lay["metrics"][0]["status"] = "hacked"
        lay["metrics"][0]["value"] = {"nested": 1}
        lay["metrics"][0]["label"] = "A\x00\x1b[31m" + "x" * 1000
        lay["metrics"].append("junk")
        lay["metrics"].append({"no_id": 1})
        data["layers"]["bogus"] = lay
        p = tm.parse_message(json.loads(json.dumps(tm.envelope("viewer", 1, data))))
        m = p["layers"]["transport"]["metrics"]
        self.assertEqual(len(m), 1)
        self.assertEqual(m[0]["status"], tm.ERROR)
        self.assertIsNone(m[0]["value"])
        self.assertLessEqual(len(m[0]["label"]), tm.MAX_STRING)
        self.assertNotIn("\x00", m[0]["label"])
        self.assertNotIn("bogus", p["layers"])

    def test_sanitize_limits(self):
        deep = cur = {}
        for _ in range(20):
            cur["k"] = {}
            cur = cur["k"]
        text = json.dumps(tm.sanitize(deep))
        self.assertLess(text.count("{"), tm.MAX_DEPTH + 3)
        self.assertEqual(len(tm.sanitize(list(range(500)))), tm.MAX_ITEMS)
        self.assertEqual(len(tm.sanitize({str(i): i for i in range(500)})), tm.MAX_KEYS)
        self.assertIsNone(tm.sanitize(float("nan")))
        self.assertIsNone(tm.sanitize(object()))


class Fit(unittest.TestCase):
    def test_big_tables_shrink_under_limit_with_note(self):
        rows = [["row %d" % i, "x" * 150, i] for i in range(400)]
        data = {"meta": {}, "layers": {"network": tm.layer([], {"routes": tm.table(["a", "b", "c"], rows)})}}
        msg = tm.envelope("host", 1, data)
        self.assertGreater(tm.encoded_size(msg), config.TELEMETRY_MAX_BYTES)
        tm.fit(msg)
        self.assertLessEqual(tm.encoded_size(msg), config.TELEMETRY_MAX_BYTES)
        self.assertTrue(any("shortened" in n for n in msg["data"]["layers"]["network"]["notes"]))
        self.assertLess(config.TELEMETRY_MAX_BYTES, 64 * 1024)


class State(unittest.TestCase):
    def test_subscription_timing(self):
        s = tm.Subscription()
        self.assertFalse(s.due(0))
        s.set(2)
        self.assertTrue(s.due(100))
        self.assertEqual(s.mark_sent(100), 1)
        self.assertFalse(s.due(101.9))
        self.assertTrue(s.due(102))
        s.set(0)
        self.assertFalse(s.due(500))
        s.set(1)
        self.assertTrue(s.due(500))                 # re-subscribing sends promptly

    def test_peer_freshness(self):
        p = tm.PeerTelemetry()
        self.assertEqual(p.freshness(0), "none")
        p.interval = 2
        p.update({"x": 1}, 10.0)
        self.assertEqual(p.freshness(11), "live")
        self.assertEqual(p.freshness(10 + 6.5), "stale")
        self.assertEqual(p.count, 1)
        p.clear()
        self.assertEqual(p.freshness(11), "none")


class SoftQueue(unittest.TestCase):
    def test_soft_put_skips_when_busy_and_never_closes_or_blocks_core_messages(self):
        from screenshare.outbox import Outbox
        box = Outbox(max_control=128)
        for i in range(16):
            self.assertTrue(box.put_control_soft(i, 16))
        self.assertFalse(box.put_control_soft("telemetry", 16))     # busy: skipped
        self.assertTrue(box.put_control("permission change"))        # core traffic still queued
        self.assertEqual(box.get(timeout=0.1), ("control", 0))       # box still open and ordered
        box.close()
        self.assertFalse(box.put_control_soft("x", 16))

    def test_soft_limit_is_below_the_hard_limit(self):
        self.assertLess(config.TELEMETRY_SOFT_QUEUE_LIMIT, config.MAX_CONTROL_QUEUE_ITEMS)


class LongTextTests(unittest.TestCase):
    def test_note_sized_text_survives_and_overlong_text_is_marked(self):
        note = "x" * 380
        self.assertEqual(tm.sanitize(note), note)
        cut = tm.sanitize("y" * 1000)
        self.assertEqual(len(cut), tm.MAX_STRING)
        self.assertTrue(cut.endswith("…"))


class OddShapes(unittest.TestCase):
    """A peer can send any JSON; parse_message must only ever raise TelemetryError."""
    def test_wrong_typed_layer_fields_never_raise_other_exceptions(self):
        shapes = [None, 7, True, "x", [], {}, [None], [1, "a"], {"a": 1}]
        for value in shapes:
            for key in ("metrics", "tables", "notes", "status", "age_s"):
                msg = {"version": 1, "seq": 1, "role": "host",
                       "data": {"meta": value, "layers": {"transport": {key: value}, "physical": value}}}
                try:
                    tm.parse_message(msg)
                except tm.TelemetryError:
                    pass
        msg = {"version": 1, "seq": 1, "role": "host",
               "data": {"layers": {"transport": {"metrics": None}}}}
        self.assertEqual(tm.parse_message(msg)["layers"]["transport"]["metrics"], [])


if __name__ == "__main__":
    unittest.main()
