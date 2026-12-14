"""Versioned telemetry format for the five-layer dashboard (no Tk, no sockets).

Each machine collects ONLY ITS OWN statistics and sends them to the peer as one JSON
message, TELEMETRY, but only after the peer sent TELEMETRY_SUBSCRIBE and only when both
sides announced the "telemetry" feature (docs/EXTENSIONS.md). The receiver treats the
data as untrusted: it is sanitised, size-limited and version-checked here before the GUI
sees it. Freshness is judged by the time the message ARRIVED (monotonic clock), never by
a timestamp inside it, because the two computers' clocks are not synchronised.

Layout of one TELEMETRY message (version 1)::

    {"type": "TELEMETRY", "version": 1, "seq": 17, "role": "host" | "viewer",
     "data": {"meta":   {"computer": str, "platform": str, "interval": int, ...},
              "layers": {"application": LAYER, "transport": LAYER, "network": LAYER,
                         "datalink": LAYER, "physical": LAYER}}}

    LAYER  = {"status": "ok"|"partial"|"unavailable"|"error", "age_s": float|None,
              "metrics": [METRIC, ...], "tables": {name: {"columns": [str], "rows": [[...]]}},
              "notes": [str]}
    METRIC = {"id": str, "label": str, "value": number|str|bool|None, "unit": str,
              "source": str, "scope": str, "status": STATUS, "reason": str (optional)}

A Host that does not want to share its machine details sends {"withheld": true} as data.
"""
import json
import math

from screenshare import config

VERSION = config.TELEMETRY_VERSION
LAYER_KEYS = ("application", "transport", "network", "datalink", "physical")
ROLES = ("host", "viewer")

# Metric status values. Anything else becomes "error" after sanitising.
AVAILABLE = "available"            # the source returned this value
PENDING = "pending"                # needs a second sample (a rate) or the first collection
UNSUPPORTED = "unsupported"        # this OS, driver or adapter does not provide it
PERMISSION = "permission_denied"   # the source refused access (not elevated)
UNAVAILABLE = "unavailable"        # source failed, timed out or not installed
DISCONNECTED = "disconnected"      # nothing to measure right now (no link, no connection)
ERROR = "error"
STATUSES = frozenset({AVAILABLE, PENDING, UNSUPPORTED, PERMISSION, UNAVAILABLE,
                      DISCONNECTED, ERROR})
LAYER_STATUSES = frozenset({"ok", "partial", "unavailable", "error"})

# Sanitiser limits: telemetry from the peer is data, never trusted structure.
MAX_DEPTH = 8                # data > layers > layer > tables > table > rows > row > cell = 7 levels
MAX_KEYS = 64
MAX_ITEMS = 64
MAX_STRING = 400
MAX_KEY = 48
# A real counter fits 64 bits. A larger integer from the peer is not a measurement, and
# float(int) overflows above about 1e308, which would stop the dashboard from updating.
INT_MIN, INT_MAX = -2 ** 63, 2 ** 64 - 1


class TelemetryError(ValueError):
    """The received telemetry cannot be used (wrong version, role or shape)."""


# ---------------------------------------------------------------- building

def metric(metric_id, label, value, unit, source, scope, status=AVAILABLE, reason=None):
    """One self-describing measurement. A value of None can never be 'available':
    it becomes 'unavailable' unless the caller gave a more specific status."""
    if value is None and status == AVAILABLE:
        status, reason = UNAVAILABLE, reason or "the source returned no value"
    if isinstance(value, float) and not math.isfinite(value):
        value, status, reason = None, UNAVAILABLE, "the source returned a non-finite number"
    out = {"id": metric_id, "label": label, "value": value, "unit": unit,
           "source": source, "scope": scope, "status": status}
    if reason:
        out["reason"] = reason
    return out


def unavailable(metric_id, label, unit, source, scope, status, reason):
    """A metric that could not be measured, with the reason shown to the user."""
    return metric(metric_id, label, None, unit, source, scope, status, reason)


def table(columns, rows):
    return {"columns": list(columns), "rows": [list(r) for r in rows]}


def layer(metrics, tables=None, notes=None, status=None, age_s=None):
    """Assemble a layer; its status is derived from the metrics unless forced."""
    if status is None:
        have = sum(1 for m in metrics if m["status"] == AVAILABLE)
        if not metrics or have == 0:
            status = "unavailable"
        elif have == len(metrics):
            status = "ok"
        else:
            status = "partial"
    return {"status": status, "age_s": age_s, "metrics": list(metrics),
            "tables": dict(tables or {}), "notes": list(notes or [])}


def envelope(role, seq, data):
    """The complete JSON message dict for one TELEMETRY send."""
    return {"type": "TELEMETRY", "version": VERSION, "seq": seq, "role": role, "data": data}


def clamp_interval(value):
    """Seconds between telemetry messages, or 0 for 'off'."""
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        return 0
    return max(config.TELEMETRY_MIN_INTERVAL, min(config.TELEMETRY_MAX_INTERVAL, value))


def encoded_size(message):
    return len(json.dumps(message, separators=(",", ":")).encode("utf-8"))


def fit(message, limit=None):
    """Shrink the largest table until the encoded message fits `limit` bytes.
    Rows are removed from the end and the layer gets a note, so the receiver can
    tell that the table is incomplete. Returns the same dict."""
    limit = limit or config.TELEMETRY_MAX_BYTES
    guard = 0
    while encoded_size(message) > limit and guard < 200:
        guard += 1
        best = None
        for lname, lay in message["data"].get("layers", {}).items():
            for tname, tab in lay.get("tables", {}).items():
                if tab["rows"] and (best is None or len(tab["rows"]) > len(best[2]["rows"])):
                    best = (lname, tname, tab)
        if best is None:
            break
        lname, tname, tab = best
        keep = max(0, len(tab["rows"]) // 2)
        dropped = len(tab["rows"]) - keep
        del tab["rows"][keep:]
        note = "table '%s' shortened by %d rows to fit the message size limit" % (tname, dropped)
        notes = message["data"]["layers"][lname].setdefault("notes", [])
        if note not in notes:
            notes.append(note)
    return message


# ---------------------------------------------------------------- receiving

def sanitize(value, depth=0):
    """Return a cleaned copy of untrusted JSON-like data, or raise nothing:
    unsupported types and over-deep or over-long parts are dropped or cut."""
    if depth > MAX_DEPTH:
        return None
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value if INT_MIN <= value <= INT_MAX else None
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, str):
        text = "".join(ch for ch in value if ch.isprintable())
        return text if len(text) <= MAX_STRING else text[:MAX_STRING - 1] + "…"   # truncation is visible, never silent
    if isinstance(value, list):
        return [sanitize(v, depth + 1) for v in value[:MAX_ITEMS]]
    if isinstance(value, dict):
        out = {}
        for key, item in list(value.items())[:MAX_KEYS]:
            if isinstance(key, str):
                out[key[:MAX_KEY]] = sanitize(item, depth + 1)
        return out
    return None


def _clean_metric(raw):
    if not isinstance(raw, dict) or not isinstance(raw.get("id"), str):
        return None
    value = raw.get("value")
    if not (value is None or isinstance(value, (bool, int, float, str))):
        value = None
    status = raw.get("status") if isinstance(raw.get("status"), str) and raw.get("status") in STATUSES else ERROR
    out = {"id": raw["id"], "label": raw.get("label") if isinstance(raw.get("label"), str) else raw["id"],
           "value": value, "unit": raw.get("unit") if isinstance(raw.get("unit"), str) else "",
           "source": raw.get("source") if isinstance(raw.get("source"), str) else "",
           "scope": raw.get("scope") if isinstance(raw.get("scope"), str) else "",
           "status": status}
    if isinstance(raw.get("reason"), str):
        out["reason"] = raw["reason"]
    return out


def _clean_table(raw):
    if not isinstance(raw, dict) or not isinstance(raw.get("columns"), list) \
            or not isinstance(raw.get("rows"), list):
        return None
    columns = [c if isinstance(c, str) else "" for c in raw["columns"]]
    rows = []
    for row in raw["rows"]:
        if isinstance(row, list):
            rows.append([c if isinstance(c, (str, int, float, bool)) or c is None else None
                         for c in row[:len(columns)]])
    return {"columns": columns, "rows": rows}


def _clean_layer(raw):
    if not isinstance(raw, dict):
        return None
    raw_metrics = raw.get("metrics")
    metrics = [m for m in (_clean_metric(m) for m in raw_metrics) if m] if isinstance(raw_metrics, list) else []
    tables = {}
    if isinstance(raw.get("tables"), dict):
        for name, tab in raw["tables"].items():
            cleaned = _clean_table(tab)
            if cleaned is not None:
                tables[name] = cleaned
    notes = [n for n in raw.get("notes", []) if isinstance(n, str)] \
        if isinstance(raw.get("notes"), list) else []
    status = raw.get("status") if isinstance(raw.get("status"), str) and raw.get("status") in LAYER_STATUSES else "error"
    age = raw.get("age_s")
    age = age if isinstance(age, (int, float)) and not isinstance(age, bool) else None
    return {"status": status, "age_s": age, "metrics": metrics, "tables": tables, "notes": notes}


def parse_message(msg):
    """Validate and clean one received TELEMETRY message. Returns a dict
    {"version", "seq", "role", "withheld", "meta", "layers"}; raises TelemetryError.

    Unknown newer versions are refused rather than guessed at (the caller shows
    'peer uses telemetry version N'); unknown extra fields inside version 1 are ignored."""
    if not isinstance(msg, dict):
        raise TelemetryError("not an object")
    version = msg.get("version")
    if isinstance(version, bool) or not isinstance(version, int):
        raise TelemetryError("missing version")
    if version != VERSION:
        raise TelemetryError("unsupported telemetry version %s" % version)
    role = msg.get("role")
    if not isinstance(role, str) or role not in ROLES:
        raise TelemetryError("bad role")
    seq = msg.get("seq")
    if isinstance(seq, bool) or not isinstance(seq, int):
        raise TelemetryError("bad seq")
    data = msg.get("data")
    if not isinstance(data, dict):
        raise TelemetryError("bad data")
    data = sanitize(data)
    if data.get("withheld") is True:
        return {"version": version, "seq": seq, "role": role, "withheld": True,
                "meta": {}, "layers": {}}
    layers = {}
    raw_layers = data.get("layers")
    if isinstance(raw_layers, dict):
        for key in LAYER_KEYS:
            cleaned = _clean_layer(raw_layers.get(key))
            if cleaned is not None:
                layers[key] = cleaned
    if not layers:
        raise TelemetryError("no usable layers")
    meta = data.get("meta") if isinstance(data.get("meta"), dict) else {}
    return {"version": version, "seq": seq, "role": role, "withheld": False,
            "meta": meta, "layers": layers}


# ---------------------------------------------------------------- state holders

class Subscription:
    """Sender side: 'the peer wants my telemetry every N seconds'. Not thread-safe
    by itself; the owner serialises access."""

    def __init__(self):
        self.interval = 0
        self._last = None
        self.seq = 0

    def set(self, interval):
        interval = clamp_interval(interval)
        if interval != self.interval:
            self.interval = interval
            self._last = None            # send promptly after (re)subscribing
        return self.interval

    def due(self, now):
        return self.interval > 0 and (self._last is None or now - self._last >= self.interval)

    def mark_sent(self, now):
        self._last = now
        self.seq += 1
        return self.seq


class PeerTelemetry:
    """Receiver side: the latest sanitised telemetry from the peer plus freshness.

    update() runs on a socket reader thread, the readers run on the GUI thread, so the
    three values live in ONE tuple that is replaced in a single assignment."""

    def __init__(self):
        self.interval = config.TELEMETRY_DEFAULT_INTERVAL
        self.error = None                # last TelemetryError text, if any
        self._state = (None, None, 0)    # (parsed, received_at monotonic, count)

    def clear(self):
        self.error = None
        self._state = (None, None, 0)

    @property
    def data(self):
        return self._state[0]

    @property
    def received_at(self):
        return self._state[1]

    @property
    def count(self):
        return self._state[2]

    def update(self, parsed, now):
        self.error = None
        self._state = (parsed, now, self._state[2] + 1)

    def fail(self, text):
        self.error = text

    def age(self, now):
        received = self._state[1]
        return None if received is None else max(0.0, now - received)

    def freshness(self, now):
        """'none' (nothing yet), 'live' or 'stale'. Stale = no message for three
        intervals (at least 6 s), e.g. the peer's collector stalled or the link is down."""
        age = self.age(now)
        if age is None:
            return "none"
        return "live" if age <= max(6.0, 3 * self.interval) else "stale"
