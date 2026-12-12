# Coding Conventions

## Core Sections (Required)

### 1) Naming Rules

| Item | Rule | Example | Evidence |
|------|------|---------|----------|
| Files | `snake_case.py`, one responsibility per file | `screen_capture.py`, `netstack_model.py`, `stack_controller.py` | `src/screenshare/` |
| Functions/methods | `snake_case`; private helpers start with `_` | `recv_exact`, `_handle_join`, `_capture_loop`, `_writer_loop` | `protocol.py`, `server.py` |
| Classes | `PascalCase`; one noun phrase | `HostServer`, `ViewerClient`, `PermissionManager`, `LocalCollector`, `TrendStore` | `server.py`, `client.py`, `permissions.py`, `system_network.py`, `trends.py` |
| Constants | `UPPER_SNAKE_CASE` | `HEADER`, `TYPE_JSON`, `MAX_VIEWERS`, `SEND_STALL_TIMEOUT`, `TELEMETRY_VERSION` | `protocol.py`, `config.py` |
| Test names | `tests/test_<area>.py`; methods `test_<behaviour>` | `test_denial_close_order.py`, `test_header_is_5_bytes` | `tests/` |
| Wire keys | `lower_snake_case` JSON fields; message types `UPPER_SNAKE` | `"session_code"`, `"client_name"`, `"JOIN_ACCEPT"`, `"CONTROL_GRANT"` | `protocol.py`, `server.py` |

### 2) Formatting and Linting

- Formatter: none configured in the repository; `ruff` is present in the environment
  (`.ruff_cache/`).
- Linter: `ruff` cache exists; `pyproject.toml` has **no** `[tool.ruff]` section, so ruff
  defaults apply. There is no flake8, black, isort or mypy configuration.
- Most relevant enforced/observed rules:
  - lines are kept reasonably short and wrapped with parentheses;
  - `# noqa: F401` / `# noqa: E402` are used where an import is intentionally re-exported
    or must happen after DPI setup (`config.py`, `app.py`);
  - module docstrings state the responsibility and the spec section;
  - comments explain *why*, often citing the architecture section or a defect ID.
- Run commands:

```bash
ruff check .
ruff format .        # if a formatter run is wanted; no project config pins it
```

### 3) Import and Module Conventions

- Import grouping: standard library first, then project imports, then third-party
  (`gui.py`: `logging`, `queue`, `threading`, `time`, `tkinter`; then
  `from screenshare import …`; then `from PIL import ImageTk`).
- Alias vs relative: **absolute package imports only** (`from screenshare import config`,
  `from screenshare.protocol import HEADER`). No relative imports.
- Lazy imports where startup order matters:
  - `app.py` sets DPI awareness before importing `tkinter`/`gui`;
  - `preflight.py` is imported before `PIL`/`mss`/`pyautogui`;
  - `screen_capture.create_capture()` imports `mss` inside the function;
  - `remote_input` creates its PyAutoGUI backend lazily.
- Public exports: no `__all__` or barrel files; modules are imported directly by name.

### 4) Error and Logging Conventions

- Error strategy by layer:
  - **Protocol**: raise `ConnectionClosed` for EOF and `ProtocolError` for malformed frames
    or JSON (`protocol.py`); callers close the session.
  - **Server/client**: catch per-session/per-iteration exceptions, log, emit a GUI `log`
    event, and keep the listener or reader alive where the failure is transient
    (`server._accept_loop`, `_capture_loop`; `client._reader_loop`).
  - **Dashboard/data collection**: return `None` or a status/reason instead of raising;
    `tcpstats` never raises, `recorder` stops recording and reports `last_error`
    (`tcpstats.py`, `recorder.py`).
  - **GUI**: event handlers are wrapped; a failing handler logs an exception and the poll
    continues (`gui.py` `logger.exception("handler for the %r event failed", kind)`).
- Logging style: `logging.getLogger("screenshare.<module>")`; messages are short,
  lower-case, and include the peer or reason (`logger.warning("accept failed: %s", exc)`).
  No logging configuration is committed; the GUI shows user-facing events instead.
- Sensitive-data redaction: the session code is generated with `secrets.choice()` and shown
  only to the Host user (`server.start_sharing` emits `"code"`); it is not written to the
  settings file, CSV recordings or log lines. There is no password or token in the project.
- Untrusted data: telemetry is sanitised for depth, key count, item count, string length and
  total size before the GUI sees it (`telemetry.sanitize`, `fit`, `parse_message`).

### 5) Testing Conventions

- Test file naming/location: `tests/test_<area>.py`, flat `tests/` directory, `unittest`
  only.
- Mocking strategy: inject fakes rather than patch globals — `Dribble` fake socket
  (`tests/test_all.py`), fake capture source and fake input backend (`tests/test_gui_smoke.py`),
  `PowerShellRunner` injection (`tests/test_system_network.py`), `clock`/`wall` injection
  (`LocalCollector`, `Recorder`).
- Real sockets are used in some integration tests on loopback ports such as 5057
  (`tests/test_ping.py`); the full suite expects port 5000 to be free.
- Coverage expectation: no coverage tool or threshold is configured (`[TODO]`).

### 6) Evidence

- `src/screenshare/gui.py` (import order, docstring, error wrapper)
- `src/screenshare/protocol.py` (exceptions and reason sets)
- `src/screenshare/server.py` (logger names, transient-error handling)
- `src/screenshare/telemetry.py` (sanitising limits)
- `src/screenshare/settings.py` (validation and atomic write)
- `tests/test_all.py`, `tests/test_gui_smoke.py` (fake objects)
- `pyproject.toml` (absence of lint/format/coverage config)
- `.ruff_cache/` (ruff was run in this workspace)
