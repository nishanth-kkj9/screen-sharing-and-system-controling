"""History behind the dashboard's live graphs (pure Python, no Tk, no I/O).

Every point is a value the dashboard already shows on one of its tabs, taken from the same
telemetry layers. A value that is not available (status other than "available", or no number)
is stored as None and the graph leaves a gap: it is never drawn as 0, and nothing is invented.

The store keeps the last KEEP_SECONDS of samples per (side, peer, chart). `side` is "local" or
"remote"; `peer` is the remote peer id (None for the local computer)."""
from collections import deque

from screenshare import telemetry as tm

KEEP_SECONDS = 600.0          # history kept in memory
WINDOW_SECONDS = 120.0        # what the graphs show
GAP_SECONDS = 3.5             # a longer silence between two samples breaks the line (ticks are 1 s apart)


def _number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _metric(layers, layer, metric_id):
    for m in ((layers or {}).get(layer) or {}).get("metrics", ()):
        if m["id"] == metric_id:
            return _number(m["value"]) if m["status"] == tm.AVAILABLE else None
    return None


def _viewer_tcp(layers, column):
    """Host role: the value in the first Viewer connection of the kernel TCP table."""
    tab = (((layers or {}).get("transport") or {}).get("tables") or {}).get("viewer_tcp")
    if not tab or not tab.get("rows") or column not in tab["columns"]:
        return None
    return _number(tab["rows"][0][tab["columns"].index(column)])


def cwnd_kib(layers):
    value = _metric(layers, "transport", "tcp.cwnd")
    if value is None:
        value = _viewer_tcp(layers, "Cwnd (B)")
    return None if value is None else value / 1024.0


def tcp_rtt_ms(layers):
    value = _metric(layers, "transport", "tcp.rtt")
    return value if value is not None else _viewer_tcp(layers, "TCP RTT (ms)")


def data_rate_kibs(layers):
    return _metric(layers, "application", "app.kibs")


def retransmitted_per_s(layers):
    return _metric(layers, "transport", "tcpw.retrans_segs_rate")


# (id, title, unit, extractor)
CHARTS = (
    ("cwnd", "TCP congestion window", "KiB", cwnd_kib),
    ("rtt", "TCP round-trip time", "ms", tcp_rtt_ms),
    ("rate", "Frame data rate", "KiB/s", data_rate_kibs),
    ("retrans", "TCP segments retransmitted (whole computer)", "segments/s", retransmitted_per_s),
)
CHART_IDS = tuple(c[0] for c in CHARTS)


class TrendStore:
    def __init__(self, keep=KEEP_SECONDS):
        self._keep = keep
        self._data = {}

    def clear(self):
        self._data.clear()

    def add(self, side, peer, t, layers):
        """One sample per chart at time t (seconds, any steady clock). layers=None records a gap."""
        for cid, _title, _unit, extract in CHARTS:
            value = extract(layers) if layers else None
            points = self._data.setdefault((side, peer, cid), deque())
            points.append((t, value))
            while points and t - points[0][0] > self._keep:
                points.popleft()

    def forget_peer(self, peer):
        for key in [k for k in self._data if k[0] == "remote" and k[1] == peer]:
            del self._data[key]

    def series(self, side, peer, chart_id, now, window=WINDOW_SECONDS):
        """[(age_seconds, value_or_None)] oldest first, for samples inside the window."""
        points = self._data.get((side, peer, chart_id), ())
        return [(now - t, v) for t, v in points if 0 <= now - t <= window]


def runs(points, gap=GAP_SECONDS):
    """Split [(age, value)] into lists of consecutive real values; None or a long silence ends a run."""
    out, current, last_age = [], [], None
    for age, value in points:
        if value is None or (last_age is not None and last_age - age > gap):
            if current:
                out.append(current)
            current = []
        if value is not None:
            current.append((age, value))
        last_age = age
    if current:
        out.append(current)
    return out


def nice_ceiling(value):
    """Smallest 'round' number (1, 2, 2.5, 5, 10 x 10^k) that is >= value, for the y axis."""
    if value <= 0:
        return 1.0
    base = 10.0 ** (len(str(int(value))) - 1) if value >= 1 else 10.0 ** -(len(str(int(1 / value))))
    for step in (1, 2, 2.5, 5, 10):
        if value <= step * base:
            return step * base
    return 10 * base


def tick_text(value):
    """Axis label: 3 significant digits below 100, thousands separators above."""
    return "{:,.0f}".format(value) if value >= 100 else "%.3g" % value
