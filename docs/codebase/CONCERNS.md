# Codebase Concerns

## Core Sections (Required)

### 1) Top Risks (Prioritized)

| Severity | Concern | Evidence | Impact | Suggested action |
|----------|---------|----------|--------|------------------|
| high | The session code is plaintext on the wire and there is no encryption or real authentication | `README.md` ("plaintext on the wire — a convenience gate for a trusted LAN"), `server._handle_join`, `config.generate_session_code` | Anyone who can capture or guess the 8-character code on the LAN can view the screen and, after Host approval, inject input | Keep the documented "trusted LAN only" boundary; if the course requires it, add TLS as a separate approved change (out of current scope) |
| high | Remote input is powerful by design | `remote_input.py`, `permissions.py`, `gui.py` Approve flow | A granted Viewer can control the Host's mouse and keyboard | Permission gate, single controller, allowlisted keys, held-input release, PyAutoGUI fail-safe — all present; do not weaken them |
| medium | Dependency risk: Pillow advisory CVE-2026-137940 (ImageMath integer overflow, CVSS 4.7), advisory lists Pillow up to 13.1.0 as affected; PyPI's newest release on 2026-12-08 is 13.0.0, so no fixed release exists | Snyk SCA terminal output from this project's verification session (Medium, CWE-190, installed Pillow 13.0.0); `pyproject.toml` (`Pillow>=10.3.0`) | Only reachable through `PIL.ImageMath`, which this project never imports; the Viewer decodes network frames with the JPEG decoder only (`formats=["JPEG"]`), so a crafted TIFF/PNG/GIF payload is refused | Re-run Snyk when a fixed Pillow release appears; `pyproject.toml` is a protected file per `AGENTS.md`, so a floor change needs student approval |
| medium | Windows-only collection paths are not executed by the automated suite | `system_network.py` docstring, `tcpstats.py` comment, `docs/DASHBOARD_METRICS.md` **[U]** markers | A Windows API or driver difference could show wrong or missing values on the demo laptop | Run the dashboard on the real Windows laptop before the viva; record results in `docs/test_results.md` |
| medium | Fixed port 5000 and leftover processes | `config.PORT`, `docs/test_results.md` (transient join failures) | Test suite and demo fail while another Host holds the port | Stop any running Host before tests; document the check (already in `SETUP_GUIDE.md`) |
| low | Large modules mix layout, event wiring and presentation | `gui.py` 1222 lines, `stack_dashboard.py` 1038, `system_network.py` 1033, `server.py` 931 | A small change can have a wide blast radius and is harder to review | Change narrowly, run the full suite, use the dashboard reviewer for dashboard edits |
| low | PowerShell invocation is a subprocess boundary | `system_network.PowerShellRunner.run`, `powershell_path` | A wrong path or injected text could run unintended commands | Scripts are built from constants; the executable path prefers `System32`; keep user input out of script text |

### 2) Technical Debt

| Debt item | Why it exists | Where | Risk if ignored | Suggested fix |
|-----------|---------------|-------|-----------------|---------------|
| Oversized window modules | Tkinter layout, event handlers and presentation grew together | `gui.py`, `stack_dashboard.py` | Hard to test and review; merge conflicts | Extract pure helpers (already done for headers, tables, graphs) before adding features |
| Hand-rolled telemetry validation | No schema library allowed (no new dependency) | `telemetry.py` | A validation gap lets bad data reach the GUI | Keep the depth/key/item/string/size limits and their tests |
| Two platform implementations | Windows APIs vs Linux `/sys`/`/proc` fallback | `system_network.py` | Divergent behaviour between dev and demo | Keep Linux as development-only and verify Windows on the laptop |
| Test suite is slow and port-bound | Real sockets and real Tk windows are used | `tests/`, `docs/test_results.md` | 187 s feedback loop; environmental flake | Accept for this project; stop stray Hosts first |
| No CI pipeline | Course project, single developer | repository root (scan found none) | Regressions are caught only locally | Run the documented command before each commit; optional local pre-commit script |
| `TCP_STATES` mapping marked "confirm on Windows" | `mstcpip.h` enum order was read, not executed | `tcpstats.py` lines 17–21 | Wrong state labels on Windows if the order differs | Confirm on the Windows laptop and record it |
| 32-bit IP counters can wrap | OS counters are 32-bit | `netstack_model.py` note, `docs/DASHBOARD_METRICS.md` | Very long sessions could wrap a counter | Documented; acceptable for a demo |

### 3) Security Concerns

| Risk | OWASP category (if applicable) | Evidence | Current mitigation | Gap |
|------|--------------------------------|----------|--------------------|-----|
| No transport encryption; session code is plaintext | A02 Cryptographic Failures, A07 Identification and Authentication Failures | `README.md`, `protocol.py`, `server.py` | 8-character code from `secrets.choice()`, constant-time compare, Host approval for control | No TLS; anyone on the LAN can read the stream |
| Remote control abuse | A01 Broken Access Control | `permissions.py`, `remote_input.py` | One pending request, one active controller, every input re-checked, revocation releases held keys/buttons, fail-safe | A granted controller has full input until revoked |
| Untrusted telemetry from the peer | A03 Injection / A08 Software and Data Integrity Failures | `telemetry.py` (`sanitize`, `fit`, `parse_message`) | Depth, key, item, string and size limits; version check; GUI shows statuses, never executes data | A peer can still send misleading but well-formed numbers (inherent to trusting the peer) |
| Spreadsheet formula injection in recordings | A03 Injection | `recorder._safe` | Text starting with `= + - @`, tab or CR is prefixed with an apostrophe | None found |
| Local path override | CWE-23 (reported by Snyk) | `settings.settings_path`, `recorder.default_dir` | Paths come from `APPDATA`, `HOME` or documented environment variables | A local user who can set the environment can choose the file location; local-only impact |
| Subprocess command construction | CWE-78 (reported by Snyk) | `system_network.py` PowerShell call | Fixed scripts, integer port, `System32` executable preference | Keep all user-controlled text out of script strings |

The security review scope was the user's own repository; no third-party systems were tested.
Findings are from Snyk (dependency and code scans) plus manual review of the trust boundaries.

### 4) Performance and Scaling Concerns

| Concern | Evidence | Current symptom | Scaling risk | Suggested improvement |
|---------|----------|-----------------|--------------|-----------------------|
| 5 FPS JPEG pipeline | `config.TARGET_FPS`, `MAX_SCREEN_WIDTH/HEIGHT`, `JPEG_QUALITY` | Intended low bandwidth; a slow Viewer sees older frames | Raising FPS or size increases CPU and bandwidth quickly | Keep the single encode shared by all Viewers; use the slow-Viewer delay for demos |
| One capture encode per frame | `server._capture_loop`, `screen_capture.capture_frame_jpeg` | One JPEG reused for every Viewer | CPU-bound on a large monitor if limits are raised | Keep the 1280×720 / quality 65 defaults |
| Dashboard collection competes for CPU | `system_network.LocalCollector`, `COLLECT_*` constants | PowerShell batches can take seconds | A slow batch delays the next one, by design | Collection runs off capture/socket threads; keep the interval and timeout |
| Recording writes on the GUI tick | `stack_controller.tick` → `recorder.record` (synchronous CSV writes) | A slow disk could briefly delay the GUI poll | Large recordings grow unbounded on disk | Record only when needed; stop recording after the demo |
| Test suite duration | `docs/test_results.md` (187.386 s) | Slow feedback | Grows with each test module | Run targeted modules during development |

### 5) Fragile/High-Churn Areas

| Area | Why fragile | Churn signal | Safe change strategy |
|------|-------------|-------------|----------------------|
| `src/screenshare/gui.py` | Owns both Host and Viewer windows, settings dialog, demo window and canvas | 12 commits in the last 90 days | Change one window path at a time; run `test_gui_smoke`, `test_host_ui`, `test_viewer_ui` |
| `src/screenshare/server.py` | Threads, sessions, permissions, capture and telemetry in one class | 10 commits | Trace reader/writer/accept/capture paths; run `test_robustness`, `test_ping`, `test_denial_close_order` |
| `src/screenshare/stack_dashboard.py` | Large Tkinter window with tables, graphs, tooltips and scrolling | 7 commits | Use `dashboard-reviewer`; run `test_stack_dashboard_gui`, `test_v4_dashboard` |
| `src/screenshare/netstack_view.py` | Large metric catalogue and formatting rules | 6 commits | Keep wording and status rules covered by `test_netstack_model_view` |
| `src/screenshare/client.py` | State machine plus reader/writer threads plus telemetry | 6 commits | Run `test_all`, `test_telemetry_wire`, `test_ping` |
| `src/screenshare/config.py` | Shared constants imported everywhere | 6 commits | Treat as a contract; changing a value affects tests and docs |

### 6) `[ASK USER]` Questions

1. [ASK USER] Is encryption/TLS explicitly out of scope for the viva, or should it be planned as a separate approved extension?
2. [ASK USER] Should the seven generated `docs/codebase/*.md` files be committed on `fix/robustness-v6`, or kept local until you review them?
3. [ASK USER] Should the untracked scan file `docs/codebase/.codebase-scan.txt` be kept as evidence or removed?
4. [ASK USER] Will you run the Windows-only dashboard paths (IP Helper, NetTCPInfo, Native Wi-Fi, `SIO_TCP_INFO`) on the demo laptop before submission, and should I add the results to `docs/test_results.md`?
5. [ASK USER] Is the 915 MB `capture.pcapng` in the working tree still needed, or can it be deleted (it is gitignored and not committed)?
6. [ASK USER] The Pillow advisory CVE-2026-137940 has no fixed release yet and its code path is unused here; do you accept it as a documented limit until a fixed release exists, given `pyproject.toml` is protected?
7. [ASK USER] Should `README.md` link to `docs/codebase/` so a reader can find this generated documentation?

### 7) Evidence

- `docs/codebase/.codebase-scan.txt` (Phase 1 scan: no TODO/FIXME markers, no CI/CD, no containers, no security configs)
- `src/screenshare/gui.py`, `server.py`, `stack_dashboard.py`, `system_network.py` (size and responsibilities)
- `src/screenshare/permissions.py`, `remote_input.py`, `telemetry.py` (trust boundaries)
- `src/screenshare/recorder.py` (formula neutralisation)
- `README.md` (documented limitations)
- `docs/ROBUSTNESS_FIXES.md`, `docs/test_results.md` (defect and verification history)
- `git log --since="90 days ago" --name-only` (churn counts)
- Snyk scan terminal output from this project's verification session (dependency and code findings; not stored as a repository file)
