"""v8 audit regression: an out-of-range integer in peer telemetry must not stop the dashboard.
Before the fix a 401-digit integer made float() overflow inside the controller's tick, so the
local panels, the remote panels and the graphs all stopped updating while that data was live."""
import logging
import unittest

from screenshare import stack_controller as sc, telemetry as tm
from tests.test_telemetry_wire import FakeCollector, FakeView


def message(value, unit="bytes", metric_id="tcp.cwnd"):
    return {"version": 1, "seq": 1, "role": "viewer", "data": {"layers": {"transport": {
        "status": "ok", "metrics": [{"id": metric_id, "label": "x", "value": value, "unit": unit,
                                     "source": "s", "scope": "this", "status": "available"}]}}}}


class Endpoint:
    telemetry_share = True

    def __init__(self, tel):
        self.tel = tel

    def telemetry_peers(self):
        return [{"id": 1, "name": "V", "peer": "10.0.0.2:5", "peer_ip": "10.0.0.2", "local_ip": "10.0.0.1",
                 "supported": True, "sub_interval": 0, "tel": self.tel}]

    def telemetry_set_interest(self, interval):
        pass

    def telemetry_push(self, build, now=None):
        return 0


class IntegerRange(unittest.TestCase):
    def parsed_value(self, value):
        parsed = tm.parse_message(message(value))
        return parsed["layers"]["transport"]["metrics"][0]["value"]

    def test_real_counter_values_are_kept(self):
        for value in (0, 65536, -5, 2 ** 63 - 1, 2 ** 64 - 1, -2 ** 63):
            self.assertEqual(self.parsed_value(value), value)

    def test_out_of_range_integers_become_none(self):
        for value in (2 ** 64, -2 ** 63 - 1, 10 ** 400, -10 ** 400):
            self.assertIsNone(self.parsed_value(value))

    def test_dashboard_keeps_updating_with_an_out_of_range_integer(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        tel = tm.PeerTelemetry()
        tel.update(tm.parse_message(message(10 ** 400)), 100.0)
        view = FakeView()
        ctl = sc.StackController("host", Endpoint(tel), lambda r=None: {}, lambda p, c: view,
                                 FakeCollector(), clock=lambda: 100.5)
        ctl.open(None)
        self.assertIsNone(getattr(ctl, "_last_tick_error", None))
        self.assertIsNotNone(view.local)
        self.assertIsNotNone(view.remote)
        self.assertTrue(hasattr(view, "trends"))


if __name__ == "__main__":
    unittest.main()
