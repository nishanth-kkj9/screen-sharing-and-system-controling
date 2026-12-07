# Codebase Structure

## Core Sections (Required)

### 1) Top-Level Map

| Path | Purpose | Evidence |
|------|---------|----------|
| `src/screenshare/` | All application source (26 modules) | directory listing |
| `tests/` | 24 `unittest` modules, 440 test cases | `tests/test_*.py`; loader count 440 |
| `demo/` | `transport_demos.py`, separate Module-4 demos on TCP 6000, standard library only | `demo/transport_demos.py` |
| `tools/` | Operator-only helpers: `pcap_report.py`, `verify_robustness_live.py`, `requirements-tools.txt` | `tools/` |
| `docs/` | Verification records, dashboard design/metrics, demo scripts, syllabus coverage | `docs/` |
| `docs/codebase/` | This generated documentation set | this folder |
| `ARCHITECTURE_FINAL_v5.md` | Read-only specification of record | `AGENTS.md` |
| `DASHBOARD_ARCHITECTURE.md` | Approved dashboard extension, plan versus built (section 0) | file |
| `README.md` / `SETUP_GUIDE.md` | Overview and install/run/test guide | files |
| `AGENTS.md` | Working rules for agents: fixed facts, protected files, loop | file |
| `pyproject.toml` | Packaging, dependency bounds, console script | file |
| `.venv/` | Local virtual environment (not source) | `.gitignore` |

Non-obvious directories: `.opencode/` (agent and command definitions),
`.superpowers/sdd/` (design/task records from the `src/` layout move), `.serena/`
(language-server cache), `graphify-out/` (knowledge-graph output), `.ruff_cache/`.
All except `.opencode/` and `.superpowers/` are tool caches and are not documented as source.

### 2) Entry Points

- Main runtime entry: `src/screenshare/app.py` → `main()`, exposed as the `screenshare`
  console script (`pyproject.toml`).
- Secondary entry: `src/screenshare/__main__.py` for `python -m screenshare`.
- Mode selection: first non-flag argv item; `host`, `viewer`, anything else (or none)
  opens a Tkinter Host/Viewer chooser (`app.main`).
- GUI constructors: `gui.run_host()` / `gui.run_viewer()`, which build `HostServer` /
  `ViewerClient` through `_build_server` / `_build_client`.
- Test entry: `python -m unittest discover -s tests`.
- Tool entries: `python tools/pcap_report.py …`, `python tools/verify_robustness_live.py …`.

### 3) Module Boundaries

The boundaries are stated in `ARCHITECTURE_FINAL_v5.md` section 14.1 and are visible in
the import graph.

| Boundary | What belongs here | What must not be here |
|----------|-------------------|------------------------|
| `protocol.py` | 5-byte header, `recv_exact`, JSON validation, reason sets | GUI, sockets ownership, PyAutoGUI |
| `config.py` | Immutable constants and limits; imports wire constants from `protocol.py` | Mutable session state |
| `settings.py` | Validated persistent user settings (stdlib only) | Tk, sockets |
| `preflight.py` | Start-up package check; stdlib only, asks before `pip` | GUI, capture, input |
| `server.py` | Host listener, `ViewerSession`, JOIN, permissions coordination, capture/send loops | Tk widget calls, direct PyAutoGUI calls |
| `client.py` | Viewer connection, reader/writer threads, state machine, telemetry exchange | Tk widget calls |
| `permissions.py` | `PermissionManager` state under its own lock | Sockets, Tk, PyAutoGUI |
| `remote_input.py` | Input validation and allowlisted actions; OS calls behind a backend object | Sockets, Tk |
| `screen_capture.py` | MSS capture, Pillow JPEG encode/decode, pacing | Sockets, GUI updates |
| `outbox.py` / `latest_slot.py` | Per-connection queue with one wake-up point / one-item latest slot | Business logic |
| `keymap.py` / `geometry.py` | Pure mapping and coordinate helpers | I/O |
| `gui.py` | Tkinter windows; all widget updates on the GUI thread via queues | Blocking network or capture work |
| `telemetry.py` | Versioned TELEMETRY format, sanitising, size limits | Tk, sockets |
| `netstack_model.py` / `netstack_view.py` | Pure snapshot building / pure text and metric catalogue | Tk, I/O |
| `system_network.py` | Read-only OS network collection (`LocalCollector`) | GUI, capture thread |
| `tcpstats.py` | Read-only kernel TCP_INFO per socket | GUI |
| `stack_controller.py` | Glue between windows, collector and telemetry; no Tk | Widget updates |
| `stack_dashboard.py` | Tkinter Network Stack Dashboard window | Data collection |
| `transport_view.py` / `trends.py` / `recorder.py` / `demo_guide.py` | Pure formatting, history, CSV recording, demo checks | Network sends (recorder and trends are local-only) |

`demo/transport_demos.py` is separate from the package and is never edited.

### 4) Naming and Organization Rules

- File naming: `snake_case.py`, one responsibility per module (`screen_capture.py`,
  `netstack_model.py`, `stack_controller.py`).
- Class naming: `PascalCase` (`HostServer`, `ViewerClient`, `PermissionManager`,
  `LocalCollector`, `TrendStore`, `Recorder`, `NetworkStackDashboard`).
- Private members: leading underscore (`_sessions_lock`, `_accept_loop`, `_writer_loop`,
  `_capture_loop`).
- Constants: `UPPER_SNAKE_CASE` in `config.py`, `protocol.py`, `telemetry.py`, `settings.py`.
- Tests: `tests/test_<area>.py`; test classes group one behaviour area; test methods start
  with `test_`.
- Directory organization is layer/feature hybrid: transport and state modules at package
  root, dashboard split into model / view / controller / window, tests flat.

### 5) Evidence

- `src/screenshare/` (module list)
- `pyproject.toml` (entry point and package discovery)
- `src/screenshare/app.py`
- `ARCHITECTURE_FINAL_v5.md` section 14.1 (module boundary table)
- `AGENTS.md` (protected files and fixed facts)
- `docs/codebase/.codebase-scan.txt` (Phase 1 directory tree)
