# Network Stack Dashboard: implementation, install, tests

Branch `feat/transport-dashboard`, base commit `e7c7f62`. Evidence tags: **[V]** ran, **[R]** read in code, **[U]** needs the student's Windows laptop or a second computer. Research and sources: `docs/DASHBOARD_RESEARCH.md`. Every metric: `docs/DASHBOARD_METRICS.md`. Plan versus built: section 0 of `DASHBOARD_ARCHITECTURE.md`.

## 1. What the user sees

**Menu > Network Stack Dashboard** on the Host window and on the Viewer window.

* Header: connection dot, computer name, platform, interface in use, collector state, Refresh, Copy this computer, Copy remote, and the checkbox **Share my machine details with the other side**.
* Show: Side by side / This computer / Remote computer.
* Five layer tabs: Application, Transport, Network, Data Link, Physical, and a sixth **Graphs** tab (`trends.py` keeps the last 10 minutes of values the dashboard already shows; the graphs show 2 minutes; solid line = this computer, dashed = remote; a missing value is a gap, never 0). A strip above them shows how each layer wraps the one above.
* **This computer** = measured here, live. **Remote computer** = measured on the other side and received over the existing connection, with a label: Live (updated N s ago), Stale, Disconnected (last data kept), Withheld, Waiting, or Not supported (older peer).
* Cards show value, unit and, when a value is missing, the reason. Hover for source, scope and meaning. Tables show addresses, routes, neighbours, adapters, Viewers.
* Closing the dashboard stops asking the other side for data (`TELEMETRY_SUBSCRIBE 0`). The collector stops with it **unless the other side is still subscribed**; it then keeps running only to answer that subscription.

## 2. Code map

| File | Role |
|---|---|
| `src/screenshare/system_network.py` | Local collector thread (PowerShell batch, IP Helper, Native Wi-Fi; Linux `/proc` fallback for development), parsers, `RateTracker` |
| `src/screenshare/telemetry.py` | Message builders, sanitiser, size fitting, `PeerTelemetry` (receive state and freshness) |
| `src/screenshare/netstack_model.py` | Pure functions: raw readings + app counters -> the five layers (value, unit, source, scope, status, reason) |
| `src/screenshare/netstack_view.py` | Text for the UI: meanings, scope and status words, value formatting, export text |
| `src/screenshare/stack_controller.py` | Owns collector, subscription and refresh (once a second, GUI thread); builds local and remote views |
| `src/screenshare/stack_dashboard.py` | The Tk window |
| `src/screenshare/tcpstats.py` | + extra `TCP_INFO` fields (state, MSS, timestamps, min RTT, buffers, byte counts, reordering, SYN retransmissions) |
| `src/screenshare/protocol.py`, `outbox.py`, `server.py`, `client.py`, `config.py`, `gui.py` | Hooks: two message types, `put_control_soft`, feature negotiation, subscribe/push, menu entries |

No file in `ARCHITECTURE_FINAL_v5.md` or `demo/transport_demos.py` was touched. **Approval note:** `opencode.jsonc` asks before editing `protocol.py` and `outbox.py`. The task statement authorised these two edits; answer "allow" when opencode asks.

## 3. Telemetry v1 wire format

```
JOIN          {..., "features": ["ping", "telemetry"]}        Viewer -> Host
JOIN_ACCEPT   {..., "features": ["telemetry"]}                Host -> Viewer
TELEMETRY_SUBSCRIBE {"interval": 2}          either direction; 0 = stop; clamped to 1..10 s
TELEMETRY {"version": 1, "seq": 17, "role": "host"|"viewer",
           "data": {"meta": {...},
                    "layers": {"application": L, "transport": L, "network": L, "datalink": L, "physical": L}}}
L = {"status": "...", "age_s": 0.4, "metrics": [M...], "tables": {...}, "notes": [...]}
M = {"id": "tcp.rtt", "label": "...", "value": 12.5, "unit": "ms", "source": "...", "scope": "per_connection",
     "status": "available", "reason": "..."}   # reason only when not available
```

Statuses: `available`, `pending`, `unsupported`, `permission_denied`, `unavailable`, `disconnected`, `error`.
Limits (config.py): payload at most 40 KiB, strings 400 characters, depth 8, one accepted message per 0.5 s, soft queue limit 16. Re-subscribe happens automatically after every JOIN_ACCEPT, so reconnects need nothing from the user. A TELEMETRY message from a peer that did not announce the feature, or that arrives unrequested, is ignored. [V] `tests/test_telemetry*.py`

## 4. Install and run (Windows)

No new dependency. Unzip over the repository root (the zip keeps the repo layout), then:

```powershell
cd <repo>
.\.venv\Scripts\python.exe -m pip install -e .        # nothing new is installed
.\.venv\Scripts\python.exe -m unittest discover -s tests
screenshare host      # laptop 1
screenshare viewer    # laptop 2, connect, then Menu > Network Stack Dashboard on BOTH
```
Stop any running Host first: the suite uses port 5000 and the telemetry wire tests use 5057. If the zip is applied as a patch instead: `git apply --check dashboard.patch` then `git apply dashboard.patch`.

## 5. Tests

| File | Tests | Covers |
|---|---:|---|
| `test_telemetry.py` | 18 | builders, sanitiser, size limit, receive state |
| `test_system_network.py` | 26 | parsers (synthetic, labelled), rates, ctypes structs, collector lifecycle |
| `test_netstack_model_view.py` | 32 | honesty rules, meanings, layers, text |
| `test_telemetry_wire.py` | 11 | real sockets, real Host/Viewer/controller: negotiation, per-recipient data, withheld, reconnect, bad input, old peer |
| `test_stack_dashboard_gui.py` | 6 | real Tk dashboard in Host and Viewer windows (skipped without a display) |
| `test_protocol.py`, `test_gui_smoke.py` | updated | new message types, menu labels |

Full suite on the build machine **[V]**: 230 tests OK on Python 3.12 with Tk and on Python 3.10 with Tk; with no display 230 run, 20 skipped. A 60,000-message random-shape fuzz of `parse_message` raised only `TelemetryError`.

## 6. Student checklist **[U]**

1. Host laptop: open the dashboard; Physical and Data Link tabs should name your real adapter and (on Wi-Fi) the SSID. Any N/A must carry a reason.
2. Two laptops: both dashboards show the other side as Live. Untick "Share my machine details" on one side: the other shows Withheld.
3. Disconnect the Viewer: the remote panel keeps the last data and says Disconnected; reconnect and it returns to Live without touching the dashboard.
4. Press Copy this computer on each laptop and keep the text for the report.
5. Pktmon needs an elevated terminal and is not used by the dashboard.
