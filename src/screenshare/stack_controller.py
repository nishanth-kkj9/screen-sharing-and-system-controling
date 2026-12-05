"""Glue between the Host/Viewer window, the local collector and the telemetry exchange.

No Tk here, so the logic is unit-tested without a display. The window calls tick() from
its existing 50 ms poll; tick() does real work at most once a second and never blocks:
it only reads the collector's latest results, builds snapshots (pure Python) and queues
best-effort messages. `endpoint` is a HostServer or a ViewerClient; both provide
telemetry_set_interest(), telemetry_peers(), telemetry_push() and telemetry_share."""
import logging
import time

from screenshare import config
from screenshare import netstack_model
from screenshare import netstack_view
from screenshare import recorder as recorder_mod
from screenshare import system_network
from screenshare import trends as trends_mod

logger = logging.getLogger("screenshare.dashboard")

TICK_SECONDS = 1.0


def remote_entry(peer, now):
    """What the dashboard shows for one remote computer. `peer` is a telemetry_peers() item."""
    tel = peer["tel"]
    parsed, age = tel.data, tel.age(now)
    entry = {"id": peer["id"], "name": peer["name"], "peer": peer.get("peer"),
             "connected": peer.get("connected", True), "parsed": parsed, "age": age,
             "freshness": tel.freshness(now), "state": "live", "note": None}
    if not peer.get("supported", False):
        entry["state"] = "unsupported"
        entry["note"] = "The other side runs a version without dashboard telemetry (no 'telemetry' feature announced)."
    elif parsed is None:
        entry["state"] = "error" if tel.error else "waiting"
        entry["note"] = ("Telemetry from the other side could not be used: %s." % tel.error) if tel.error \
            else "Waiting for the first telemetry message."
    elif parsed.get("withheld"):
        entry["state"] = "withheld"
        entry["note"] = "The other side chose not to share its machine details."
    elif not entry["connected"]:
        entry["state"] = "disconnected"
        entry["note"] = "Disconnected. Showing the last data received; it is no longer updating."
    elif entry["freshness"] == "stale":
        entry["state"] = "stale"
        entry["note"] = "No update for a while; the values may be out of date."
    return entry


class StackController:
    def __init__(self, role, endpoint, app_provider, view_factory, collector=None,
                 clock=time.monotonic, guess_ip=None):
        self.role = role
        self.endpoint = endpoint
        self._app = app_provider
        self._view_factory = view_factory
        self.collector = collector or system_network.LocalCollector()
        self._clock = clock
        self._guess_ip = guess_ip
        self.view = None
        self._holding = False
        self._last_tick = None
        self._interest = 0
        self._rates = system_network.RateTracker()
        self.remote = {}                  # peer id -> last remote_entry (kept after disconnect)
        self.trends = trends_mod.TrendStore()      # history behind the Graphs tab (real values only)
        self.selected = None
        self.local_data = None
        self.recorder = None              # Recorder of the last/current recording (None = never recorded)
        self.pushed = 0                   # telemetry messages queued so far (for the evidence line)

    @property
    def window(self):
        return self.view

    # ---- view lifecycle
    def open(self, parent):
        if self.view is not None and self.view.winfo_exists():
            self.view.lift()
            return self.view
        self.view = self._view_factory(parent, self)
        self.tick(force=True)
        return self.view

    def view_closed(self):
        self.stop_recording()
        self.view = None
        self.tick(force=True)

    def shutdown(self):
        """Window closing: stop asking the peer, stop the collector, close the view."""
        self.stop_recording()
        view, self.view = self.view, None
        if view is not None:
            try:
                view.destroy()
            except Exception:
                pass
        self.endpoint.telemetry_set_interest(0)
        self._interest = 0
        if self._holding:
            self._holding = False
            self.collector.release()

    # ---- user actions
    def refresh(self):
        self.collector.refresh_now()
        self.tick(force=True)

    # ---- recording of both computers' dashboard data
    @property
    def recording(self):
        return self.recorder is not None and self.recorder.active

    def start_recording(self, base_dir=None):
        """Start writing this computer's and the remote computer's values to CSV files."""
        if self.recording:
            return self.recorder.path
        self.recorder = recorder_mod.Recorder(base_dir or recorder_mod.default_dir(), self.role)
        return self.recorder.start()

    def stop_recording(self):
        if self.recorder is not None:
            self.recorder.stop()

    def _record(self):
        if self.recording:
            self.recorder.record(self.local_data, list(self.remote.values()))

    def set_share(self, share):
        self.endpoint.telemetry_share = bool(share)

    def select(self, peer_id):
        self.selected = peer_id

    # ---- periodic work
    def tick(self, now=None, force=False):
        """Never raises: the dashboard is an optional add-on and an error in it (an odd value
        from the operating system, a widget that is gone) must not stop the window's polling
        loop, which also carries the sharing events. The first error of a kind is logged with
        its traceback; the same error repeating every second is not logged again."""
        try:
            self._tick(now, force)
        except Exception as exc:
            key = (type(exc).__name__, str(exc)[:200])
            if key != getattr(self, "_last_tick_error", None):
                self._last_tick_error = key
                logger.exception("dashboard update failed; it is retried on the next tick")
            else:
                logger.debug("dashboard update failed again: %r", exc)
        else:
            self._last_tick_error = None

    def _tick(self, now=None, force=False):
        now = self._clock() if now is None else now
        if not force and self._last_tick is not None and now - self._last_tick < TICK_SECONDS:
            return
        self._last_tick = now
        peers = self.endpoint.telemetry_peers()
        view_open = self.view is not None
        subscribed = any(p["sub_interval"] > 0 and p["supported"] and p.get("connected", True) for p in peers)
        want_collector = view_open or subscribed
        if want_collector and not self._holding:
            self._holding = True
            self.collector.acquire()
        elif not want_collector and self._holding:
            self._holding = False
            self.collector.release()
        interest = config.TELEMETRY_DEFAULT_INTERVAL if view_open else 0
        if interest != self._interest:
            self._interest = interest
            self.endpoint.telemetry_set_interest(interest)
        if not (view_open or subscribed):
            return
        raw = self.collector.latest() if self._holding else None
        by_id = {p["id"]: p for p in peers}
        app_rates = self._app_rates(now)         # ONE rate sample per tick, shared by every snapshot
        if subscribed:
            self.pushed += self.endpoint.telemetry_push(
                lambda pid: self._build(raw, by_id.get(pid), pid, now, app_rates), now)
        if view_open:
            first = next((p for p in peers if p.get("connected", True)), None)
            self.local_data = self._build(raw, first, None, now, app_rates, guess=first is None)
            for p in peers:
                self.remote[p["id"]] = remote_entry(p, now)
            live_names = {p["name"] for p in peers}
            for pid, entry in list(self.remote.items()):
                if pid not in by_id and entry["name"] in live_names:
                    del self.remote[pid]                       # same Viewer came back under a new id
            for pid, entry in list(self.remote.items()):
                if pid not in by_id and entry["connected"]:    # peer left: keep, mark disconnected
                    entry = dict(entry, connected=False, state="disconnected",
                                 freshness="stale", age=(entry["age"] or 0) + TICK_SECONDS,
                                 note="Disconnected. Showing the last data received; it is no longer updating.")
                    self.remote[pid] = entry
            self._record()
            self._sample_trends(now)
            self.view.show_local(self.local_data, netstack_view.freshness_text("local", 0.0))
            self.view.show_remote(list(self.remote.values()))
            self.view.show_trends(self.trends, now)

    def _sample_trends(self, now):
        """One graph sample per tick: this computer, and each connected peer whose data is live.
        Anything else records a gap, never a 0."""
        self.trends.add("local", None, now, self.local_data["layers"])
        for pid, entry in self.remote.items():
            if not entry["connected"]:
                continue
            parsed = entry.get("parsed")
            live = entry["state"] == "live" and parsed and not parsed.get("withheld")
            self.trends.add("remote", pid, now, parsed["layers"] if live else None)

    def _app_rates(self, now):
        """Viewer only: frames/s and KiB/s from the real counters, sampled once per tick.
        The Host's rates come from its own stats window (stats_snapshot)."""
        if self.role != "viewer":
            return None
        app = self._app(None)
        if not app.get("connected"):
            self._rates.forget_missing(())
            return None
        rates = self._rates.update("app", {"frames": app.get("frames"), "bytes": app.get("bytes")}, now)
        return {"fps": rates["frames"], "kbps": None if rates["bytes"] is None else rates["bytes"] / 1024.0}

    def _build(self, raw, peer, recipient, now, app_rates=None, guess=False):
        app = dict(self._app(recipient))
        if app_rates is not None:
            app.update(app_rates)
        primary = peer["local_ip"] if peer else None
        peer_ip = peer["peer_ip"] if peer else None
        is_guess = False
        if primary is None and guess and self._guess_ip is not None:
            primary, is_guess = self._guess_ip(), True
        return netstack_model.build_snapshot(
            self.role, raw, app, now, primary_ip=primary, peer_ip=peer_ip,
            interval=config.TELEMETRY_DEFAULT_INTERVAL, primary_is_guess=is_guess)

    def evidence_text(self, which="local"):
        """Plain-text export of what the dashboard shows (the Copy button)."""
        if which == "local":
            if self.local_data is None:
                return ""
            return netstack_view.export_text("Local computer (%s)" % self.role, self.local_data,
                                             netstack_view.freshness_text("local", 0.0))
        entry = self.remote.get(self.selected) if self.selected else next(iter(self.remote.values()), None)
        if not entry or not entry.get("parsed") or entry["parsed"].get("withheld"):
            return ""
        return netstack_view.export_text(
            "Remote computer: %s" % entry["name"], entry["parsed"],
            netstack_view.remote_status(entry)["text"])
