"""Records what the Network Stack Dashboard shows - for BOTH computers - into CSV files.

Standard library only. One folder per recording:
    metrics.csv   one row per value per second (tidy/long format: open in Excel, or pandas.read_csv)
    tables.csv    table cells (addresses, routes, adapters...), written when a table changes
    events.csv    connect / disconnect / stale / withheld / start / stop, with time
    session.json  what was recorded, the time zone, the column meanings, row counts

Honesty rules: it writes exactly what the collectors measured. A value that is not available is
written as an EMPTY cell with its status (never 0). Times are the real wall clock: local time
with its UTC offset, UTC, and epoch seconds. The remote computer's rows use the moment the
telemetry message ARRIVED here (write time minus its age); the other computer's own clock is
never trusted. Text that a spreadsheet could run as a formula (starts with = + - @) is
prefixed with an apostrophe. A write error stops the recording and is reported; it never
raises into the dashboard."""
import csv
import datetime
import json
import os
import platform
import sys
import time

METRIC_COLUMNS = ["time_local", "time_utc", "epoch_s", "elapsed_s", "side", "role", "computer", "layer",
                  "metric_id", "label", "value", "unit", "status", "scope", "source", "reason",
                  "layer_age_s", "data_state", "data_age_s"]
TABLE_COLUMNS = ["time_local", "time_utc", "epoch_s", "side", "computer", "layer", "table", "row", "column", "value"]
EVENT_COLUMNS = ["time_local", "time_utc", "epoch_s", "side", "event", "detail"]
LAYER_ORDER = ("application", "transport", "network", "datalink", "physical")

HOW_TO_READ = (
    "metrics.csv has one row per value per sample. side=this is the computer that made the recording, "
    "side=remote is the other computer (its own measurements, sent over the existing connection). "
    "An empty value means the operating system did not give it; read status and reason (never treat it as 0). "
    "Local rows are written once per second; remote rows once per telemetry message (data_age_s = how old "
    "that message was when written). Excel: Data > From Text/CSV, filter on metric_id. pandas: "
    "df = pd.read_csv('metrics.csv', parse_dates=['time_utc']); df[df.metric_id=='tcpw.in_segs'].plot(x='time_utc', y='value')."
)


def default_dir():
    override = os.environ.get("SCREENSHARE_RECORDINGS")
    if override:
        return override
    docs = os.path.join(os.path.expanduser("~"), "Documents")
    return os.path.join(docs if os.path.isdir(docs) else os.path.expanduser("~"), "ScreenShareRecordings")


def _safe(text):
    """Neutralise spreadsheet formulas in TEXT cells (numbers are written as numbers, untouched)."""
    text = "" if text is None else str(text)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def _cell(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return format(value, ".10g")
    return _safe(value)


def _times(ts):
    local = datetime.datetime.fromtimestamp(ts).astimezone()
    utc = datetime.datetime.fromtimestamp(ts, datetime.timezone.utc)
    return local.isoformat(timespec="milliseconds"), utc.isoformat(timespec="milliseconds"), "%.3f" % ts


class Recorder:
    def __init__(self, base_dir, role, wall=time.time):
        self.base_dir, self.role, self._wall = base_dir, role, wall
        self.active, self.path, self.last_error = False, None, None
        self.rows = {"metrics": 0, "tables": 0, "events": 0}
        self._metrics_fh = self._tables_fh = self._events_fh = None
        self._seen, self._state, self._table_sig = {}, {}, {}
        self._computer = None

    # ---- lifecycle
    def start(self):
        if self.active:
            return self.path
        self._t0 = self._wall()
        stamp = datetime.datetime.fromtimestamp(self._t0).strftime("%Y-%m-%d_%H-%M-%S")
        os.makedirs(self.base_dir, exist_ok=True)
        path, n = os.path.join(self.base_dir, "%s_%s" % (stamp, self.role)), 1
        while os.path.exists(path):
            n += 1
            path = os.path.join(self.base_dir, "%s_%s_%d" % (stamp, self.role, n))
        os.makedirs(path)
        self.path = path
        self._metrics_fh, self._metrics = self._open("metrics.csv", METRIC_COLUMNS)
        self._tables_fh, self._tables = self._open("tables.csv", TABLE_COLUMNS)
        self._events_fh, self._events = self._open("events.csv", EVENT_COLUMNS)
        self.rows = {"metrics": 0, "tables": 0, "events": 0}
        self._seen, self._state, self._table_sig, self.last_error = {}, {}, {}, None
        self.active = True
        self._event(self._t0, "this", "recording_started", "role=%s" % self.role)
        self._write_session(finished=False)
        self._flush()
        return path

    def _open(self, name, columns):
        fh = open(os.path.join(self.path, name), "w", newline="", encoding="utf-8-sig")   # BOM: Excel reads UTF-8
        writer = csv.writer(fh)
        writer.writerow(columns)
        return fh, writer

    def stop(self):
        if not self.active:
            return self.path
        try:
            self._event(self._wall(), "this", "recording_stopped", "")
            self._flush()
        except Exception as exc:
            self.last_error = str(exc)
        self.active = False
        self._close()
        self._write_session(finished=True)
        return self.path

    def _close(self):
        for fh in (self._metrics_fh, self._tables_fh, self._events_fh):
            try:
                fh.close()
            except Exception:
                pass

    def _fail(self, exc):
        self.last_error = "%s: %s" % (type(exc).__name__, exc)
        self.active = False
        self._close()
        try:
            self._write_session(finished=True)
        except Exception:
            pass

    def _flush(self):
        for fh in (self._metrics_fh, self._tables_fh, self._events_fh):
            fh.flush()

    # ---- recording
    def record(self, local_data, remote_entries):
        """Called once per dashboard tick with this computer's snapshot and the remote entries."""
        if not self.active:
            return
        try:
            ts = self._wall()
            if local_data:
                self._computer = (local_data.get("meta") or {}).get("computer", self._computer)
                self._write_data(ts, "this", None, local_data, state="local", age=None)
            for entry in remote_entries or []:
                self._remote(ts, entry)
            self._flush()
        except Exception as exc:                      # disk full, folder removed, closed file ...
            self._fail(exc)

    def _remote(self, ts, entry):
        key, state = entry["id"], entry["state"]
        if self._state.get(key) != state:
            self._state[key] = state
            self._event(ts - (entry.get("age") or 0.0) if state in ("live", "stale") else ts, "remote",
                        "remote_" + state, "%s%s" % (entry.get("name", "?"), "; " + entry["note"] if entry.get("note") else ""))
        parsed = entry.get("parsed")
        if state not in ("live", "stale") or not parsed or parsed.get("withheld"):
            return
        marker = parsed.get("seq")
        if self._seen.get(key) == marker:
            return                                    # same message as last time: not a new sample
        self._seen[key] = marker
        age = entry.get("age") or 0.0
        self._write_data(ts - age, "remote", key, parsed, state=state, age=age)

    def _write_data(self, ts, side, key, data, state, age):
        meta = data.get("meta") or {}
        local, utc, epoch = _times(ts)
        elapsed = "%.3f" % (ts - self._t0)
        computer = _safe(meta.get("computer", ""))
        role = _safe(meta.get("role", self.role if side == "this" else ""))
        layers = data.get("layers") or {}
        for lname in LAYER_ORDER:
            layer = layers.get(lname)
            if not layer:
                continue
            layer_age = layer.get("age_s")
            for m in layer.get("metrics", []):
                self._metrics.writerow([
                    local, utc, epoch, elapsed, side, role, computer, lname, _safe(m.get("id")), _safe(m.get("label")),
                    _cell(m.get("value")), _safe(m.get("unit")), _safe(m.get("status")), _safe(m.get("scope")),
                    _safe(m.get("source")), _safe(m.get("reason")),
                    "" if layer_age is None else "%.3f" % layer_age, state,
                    "" if age is None else "%.3f" % age])
                self.rows["metrics"] += 1
            for tname, tab in (layer.get("tables") or {}).items():
                sig = json.dumps([tab.get("columns"), tab.get("rows")], sort_keys=True, default=str)
                if self._table_sig.get((side, key, lname, tname)) == sig:
                    continue
                self._table_sig[(side, key, lname, tname)] = sig
                for r, row in enumerate(tab.get("rows", []), 1):
                    for col, value in zip(tab.get("columns", []), row):
                        self._tables.writerow([local, utc, epoch, side, computer, lname, _safe(tname), r, _safe(col), _cell(value)])
                        self.rows["tables"] += 1

    def _event(self, ts, side, name, detail):
        local, utc, epoch = _times(ts)
        self._events.writerow([local, utc, epoch, side, name, _safe(detail)])
        self.rows["events"] += 1

    # ---- session.json
    def _write_session(self, finished):
        now = self._wall()
        local, utc, _ = _times(self._t0)
        slocal, sutc, _ = _times(now)
        offset = datetime.datetime.fromtimestamp(self._t0).astimezone().strftime("%z")
        info = {"program": "screenshare network stack dashboard recording", "role": self.role, "finished": finished,
                "computer": self._computer, "started_local": local, "started_utc": utc,
                "stopped_local": slocal if finished else None, "stopped_utc": sutc if finished else None,
                "timezone_offset": "%s:%s" % (offset[:3], offset[3:]) if offset else "",
                "platform": "%s (%s)" % (sys.platform, platform.platform()), "python": sys.version.split()[0],
                "rows": dict(self.rows), "error": self.last_error,
                "columns": {"metrics.csv": METRIC_COLUMNS, "tables.csv": TABLE_COLUMNS, "events.csv": EVENT_COLUMNS},
                "how_to_read": HOW_TO_READ}
        with open(os.path.join(self.path, "session.json"), "w", encoding="utf-8") as fh:
            json.dump(info, fh, indent=2, ensure_ascii=False)
