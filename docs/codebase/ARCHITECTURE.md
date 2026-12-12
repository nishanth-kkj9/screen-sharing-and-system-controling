# Architecture

## Core Sections (Required)

### 1) Architectural Style

- Primary style: **layered, thread-per-connection client–server**, with a pure
  model/view split for the dashboard.
- Why this classification: the Host owns a listener and one reader + one writer thread per
  Viewer socket (`server.py`), the Viewer owns the mirror-image pair (`client.py`), and the
  wire format is isolated in `protocol.py` while Tkinter stays in `gui.py` and
  `stack_dashboard.py`. Dashboard data passes through pure modules
  (`netstack_model.py`, `netstack_view.py`, `trends.py`) before any widget sees it.
- Primary constraints that shape the design:
  1. **One TCP connection per Viewer on port 5000**, 5-byte `!BI` framing, type 1 JSON /
     type 2 JPEG (`config.py`, `protocol.py`).
  2. **At most two Viewers**, one pending control request, one active controller
     (`config.MAX_VIEWERS`, `permissions.PermissionManager`).
  3. **No widget update off the Tkinter thread**: workers publish to queues, the GUI drains
     them with `root.after()` (`gui.py` module docstring, `POLL_MS`).

### 2) System Flow

```text
screenshare host
  -> app.main -> preflight.ensure -> gui.run_host
  -> HostServer.start_sharing: bind 0.0.0.0:5000, accept worker, capture worker
  -> Viewer connects: JOIN -> _handle_join (session code, version, features) -> JOIN_ACCEPT
  -> capture worker: MSS grab -> Pillow RGB/resize -> one JPEG -> per-session Outbox latest slot
  -> per-session writer: sendall(5-byte header + payload)
  -> Viewer reader: recv_exact -> decode JSON/JPEG -> LatestSlot / state queue
  -> Viewer GUI: root.after() drains queue, renders frame and controls
  -> control path: REQUEST_CONTROL -> PermissionManager -> Host GUI Approve -> CONTROL_GRANT
  -> remote_input: validate -> PyAutoGUIBackend -> OS input
```

The dashboard adds a second, slower loop: `stack_controller.tick()` runs from the existing
50 ms GUI poll but does real work at most once per second; it reads
`system_network.LocalCollector.latest()`, builds a five-layer snapshot, exchanges it as
TELEMETRY only with peers that subscribed, and feeds `trends.TrendStore` and the window.

### 3) Layer/Module Responsibilities

| Layer or module | Owns | Must not own | Evidence |
|-----------------|------|--------------|----------|
| `app.py` | DPI awareness before Tk import, preflight, mode selection | Session logic | `app.py` |
| `protocol.py` | Framing, exact reads, JSON shape validation, reason sets | Socket lifecycle, GUI | `protocol.py` |
| `config.py` | Constants: port, limits, timeouts, telemetry version, session-code alphabet | Mutable state | `config.py` |
| `settings.py` | Load/validate/save user settings atomically; apply to `config` only while Host stopped | Tk, sockets | `settings.py` |
| `preflight.py` | Detect missing/out-of-range packages and tools; ask before `pip` | Import PIL/mss/pyautogui at module import | `preflight.py` |
| `server.py` | Listener, sessions, JOIN, permissions coordination, capture loop, PING, telemetry fan-out | Widget calls, direct PyAutoGUI | `server.py` |
| `client.py` | Connection state machine, reader/writer, control messages, telemetry exchange | Widget calls | `client.py` |
| `permissions.py` | Pending/active controller state under one lock | I/O | `permissions.py` |
| `remote_input.py` | Validate and execute allowlisted input; held-key bookkeeping | Sockets, Tk | `remote_input.py` |
| `screen_capture.py` | MSS capture, JPEG encode/decode, pacing, frame-size cap | Sends, GUI | `screen_capture.py` |
| `outbox.py` | Ordered control queue + one replaceable latest item, one wake-up point | Frame encoding | `outbox.py` |
| `latest_slot.py` | One-item latest-value slot with blocking take | Policy | `latest_slot.py` |
| `gui.py` | Host/Viewer/chooser windows, settings dialog, demo window, canvas | Blocking network work | `gui.py` |
| `telemetry.py` | Versioned envelope, metric/table helpers, sanitising, size fit | Tk, sockets | `telemetry.py` |
| `netstack_model.py` | Build the five-layer snapshot from real readings; status/reason for missing values | I/O, Tk | `netstack_model.py` |
| `netstack_view.py` | Metric catalogue, formatting, status words, export text | I/O | `netstack_view.py` |
| `system_network.py` | Read-only OS collection in a background `LocalCollector` | GUI, capture thread | `system_network.py` |
| `tcpstats.py` | Per-socket kernel TCP_INFO, `None` instead of raising | GUI | `tcpstats.py` |
| `stack_controller.py` | Poll glue, peer freshness, telemetry push, recorder/trends wiring | Tk | `stack_controller.py` |
| `stack_dashboard.py` | Dashboard window, tabs, cards, tables, graphs, tooltips | Data collection | `stack_dashboard.py` |
| `transport_view.py`, `trends.py`, `recorder.py`, `demo_guide.py` | Pure formatting, history buffer, local CSV/JSON recording, demo checks | Network sends | respective files |

### 4) Reused Patterns

| Pattern | Where found | Why it exists |
|---------|-------------|---------------|
| Latest-value slot / conflation | `latest_slot.py`, `Outbox.put_latest` | A slow Viewer must not build a frame backlog; old frames are replaced, never queued |
| Single-wakeup outbox | `outbox.py` | Control messages stay ordered and bounded; one condition variable wakes the writer |
| Producer/consumer queue to GUI | `server.py` / `client.py` `events` queue, `gui.py` `_poll` | Keeps every widget update on the Tkinter thread |
| Adapter / strategy | `remote_input.PyAutoGUIBackend`, `_MssFrameSource`, injectable `frame_factory` | Tests replace real mouse/capture without touching production paths |
| Feature negotiation | JOIN / JOIN_ACCEPT `features` lists (`PING`, `TELEMETRY`) | Older peers ignore unknown features; protocol version stays 1 |
| Pure model + pure view | `netstack_model.py`, `netstack_view.py` | Dashboard logic is unit-testable without a display |
| Observer / event emission | `HostServer._emit`, `ViewerClient._emit` (`log`, `state`, `stats`, …) | GUI subscribes to a single event stream |
| Dependency injection of time/IO | `LocalCollector(clock=…)`, `Recorder(wall=…)`, `PowerShellRunner(exe=…)` | Deterministic tests |

### 5) Known Architectural Risks

- **GUI thread discipline is manual.** Any new callback that touches a widget from a worker
  thread breaks Tkinter. The queues and `root.after()` polling are the only safe path
  (`gui.py`, `stack_controller.tick`).
- **Fixed port 5000.** A leftover Host or another program makes the suite and the demo fail;
  the tests bind real sockets (`docs/test_results.md` records transient join failures caused
  by leftover processes).
- **Plaintext session code.** It is a convenience gate for a trusted LAN, not
  authentication or encryption (`README.md`, `ARCHITECTURE_FINAL_v5.md`).
- **Windows-only code paths.** IP Helper, NetTCPIP PowerShell, Native Wi-Fi and
  `SIO_TCP_INFO` cannot execute on the Linux development machine; they are covered by
  recorded-shape tests and marked **[U]** for a real Windows laptop
  (`docs/DASHBOARD_METRICS.md`, `tcpstats.py` comment).
- **Large window modules.** `gui.py` (1222 lines) and `stack_dashboard.py` (1038 lines) mix
  layout, event wiring and presentation; a change there has a wide blast radius.
- **Telemetry is untrusted input.** The receiver sanitises depth, keys, items, string length
  and total size (`telemetry.py`), but a malformed message must still be treated as hostile.

### 6) Evidence

- `src/screenshare/app.py`
- `src/screenshare/server.py`
- `src/screenshare/client.py`
- `src/screenshare/gui.py`
- `src/screenshare/protocol.py`
- `src/screenshare/stack_controller.py`
- `src/screenshare/netstack_model.py`
- `src/screenshare/telemetry.py`
- `ARCHITECTURE_FINAL_v5.md` (sections 5–7, 14)
- `docs/DASHBOARD_IMPLEMENTATION.md`
