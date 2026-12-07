# Testing Patterns

## Core Sections (Required)

### 1) Test Stack and Commands

- Primary test framework: Python standard library `unittest` (no pytest, tox or nox).
- Assertion/mocking tools: `unittest.TestCase` assertions; hand-written fake objects and
  dependency injection (no `unittest.mock.patch` as the main strategy).
- Commands:

```bash
# all tests (stop any running Host first: the suite uses port 5000)
python -m unittest discover -s tests

# one module
python -m unittest tests.test_protocol -v

# count tests without running them
python -c "import unittest; print(unittest.defaultTestLoader.discover('tests').countTestCases())"
```

- Measured in this session: **25 test modules, 444 test cases** (440 plus the 4 in `tests/test_v7_hardening.py`) (`unittest` loader count).
- Last recorded full run on Windows (before the v7 tests): **`Ran 440 tests`, `OK (skipped=4)`**, 187.386 s on Windows
  (`docs/test_results.md`; run earlier in this session). The four skips are the non-Windows
  fallback test in `test_system_network.py` and Linux-only tests that do not apply on Windows.

### 2) Test Layout

- Test file placement: flat `tests/` directory, separate from `src/screenshare/`.
- Naming convention: `tests/test_<area>.py`; test classes group one behaviour area; methods
  start with `test_`.
- Setup files: `tests/__init__.py` only. No conftest, fixture directory, CI workflow or
  coverage config exists.
- The suite creates real loopback sockets in some tests (for example port 5057 in
  `tests/test_ping.py`) and builds real Tkinter windows with fake capture/input in
  `tests/test_gui_smoke.py`.

Test modules (24):

```text
test_all.py                    test_audit_fixes.py        test_demo_guide.py
test_denial_close_order.py     test_gui_smoke.py          test_host_ui.py
test_netstack_model_view.py    test_permissions.py        test_ping.py
test_preflight.py              test_protocol.py           test_recorder.py
test_robustness.py             test_screen_capture.py     test_settings_dialog.py
test_settings.py               test_stack_dashboard_gui.py test_stats_rates.py
test_system_network.py         test_tcpstats_and_view.py  test_telemetry_wire.py
test_telemetry.py              test_v4_dashboard.py       test_viewer_ui.py
```

Largest modules: `test_stack_dashboard_gui.py` (579 lines), `test_permissions.py` (545),
`test_v4_dashboard.py` (489).

### 3) Test Scope Matrix

| Scope | Covered? | Typical target | Notes |
|-------|----------|----------------|-------|
| Unit | yes | `protocol`, `permissions`, `settings`, `telemetry`, `netstack_model/view`, `trends`, `recorder`, `remote_input` validation, `preflight` | Pure functions and state machines, no network |
| Integration | yes | Host + Viewer over loopback, JOIN/deny, PING/PONG, telemetry exchange, GUI smoke | Real sockets and real Tk windows with injected fakes |
| E2E | partial | Two physical machines, Windows-only OS APIs, live capture | Not automated; `tools/verify_robustness_live.py` is a manual PASS/FAIL check against a real Host, and Windows/Wi-Fi paths are marked **[U]** |

### 4) Mocking and Isolation Strategy

- Main approach: **constructor/parameter injection**, not monkey-patching.
  - `HostServer(events, input_backend=..., frame_factory=...)` replaces PyAutoGUI and MSS.
  - `ViewerClient` is driven by fake sockets and queued events.
  - `LocalCollector(app_port, runner=..., platform=..., clock=...)` replaces PowerShell and
    time.
  - `Recorder(base_dir, role, wall=...)` replaces the wall clock.
  - `Dribble` in `tests/test_all.py` returns one byte at a time to prove `recv_exact`
    handles partial reads.
- Isolation guarantees:
  - tests never move the real mouse or grant control: the fake input backend records calls
    instead;
  - no test writes to the user's real settings file: `SCREENSHARE_SETTINGS` points at a
    temporary path;
  - recordings go to a temporary directory.
- Common failure mode: port 5000 must be free. A leftover `screenshare` process makes
  `EndToEndFlow` join tests fail intermittently; stopping it fixes the run
  (`docs/test_results.md`).

### 5) Coverage and Quality Signals

- Coverage tool + threshold: none configured (`[TODO]`).
- Current reported coverage: not measured (`[TODO]`).
- Known gaps/flaky areas:
  - Windows-only APIs (`Get-Net*`, IP Helper, Native Wi-Fi, `SIO_TCP_INFO`) are covered by
    recorded-shape parsing tests, not by execution on Windows in this environment;
  - GUI timing assertions can be sensitive to machine load;
  - port 5000 contention is the known environmental flake;
  - no automated two-machine E2E test.
- Quality signals that do exist: `docs/test_results.md` records red-green evidence for
  robustness fixes, and `docs/ROBUSTNESS_FIXES.md` maps each reproduced defect to a test.

### 6) Evidence

- `tests/` (24 modules)
- `tests/test_all.py`, `tests/test_gui_smoke.py`, `tests/test_robustness.py`
- `src/screenshare/server.py`, `client.py`, `system_network.py`, `recorder.py`
  (injectable seams)
- `docs/test_results.md` (recorded runs, skips, timing, flaky note)
- `docs/ROBUSTNESS_FIXES.md` (defect-to-test mapping)
- `pyproject.toml` (no coverage or test-runner config)
