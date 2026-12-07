# Technology Stack

## Core Sections (Required)

### 1) Runtime Summary

| Area | Value | Evidence |
|------|-------|----------|
| Primary language | Python (all 26 source modules, 25 test modules) | `src/screenshare/*.py`, `tests/test_*.py` |
| Runtime + version | CPython `>=3.10` declared; the checked-in virtual environment runs 3.15.2 | `pyproject.toml` (`requires-python`), `.\.venv\Scripts\python.exe --version` |
| Package manager | pip, with the `setuptools` build backend | `pyproject.toml` (`[build-system]`, `[project]`) |
| Module/build system | setuptools src-layout; console script `screenshare` | `pyproject.toml` (`[project.scripts]`, `[tool.setuptools.packages.find]`) |

### 2) Production Frameworks and Dependencies

No web framework, ORM, DI container or message broker is used. The application is a
Tkinter desktop program on the Python standard library plus three third-party packages.

| Dependency | Version | Role in system | Evidence |
|------------|---------|----------------|----------|
| `mss` | `>=10.2,<11` | Screen capture; one reusable MSS context, primary monitor only | `pyproject.toml`; `src/screenshare/screen_capture.py` |
| `Pillow` | `>=10.3.0` | RGB conversion, resize, JPEG encode/decode, `ImageTk` display | `pyproject.toml`; `src/screenshare/screen_capture.py`, `gui.py` |
| `PyAutoGUI` | `>=0.9.54` | Remote mouse/keyboard injection on the Host; fail-safe stays enabled | `pyproject.toml`; `src/screenshare/remote_input.py` |
| Python standard library | — | TCP sockets, threading, `struct` framing, JSON, Tkinter, `ctypes` for Windows APIs, `csv`/`json` recording | imports across `src/screenshare/` |
| `scapy` (tools only) | pinned in a separate file | Reads a `.pcapng` capture for `tools/pcap_report.py`; never imported by the application | `tools/requirements-tools.txt` |

`AGENTS.md` fixes these facts: TCP port 5000, one connection per Viewer, at most two
Viewers, 5-byte `!BI` header, type 1 JSON / type 2 JPEG, and only `mss`, `Pillow`,
`PyAutoGUI` at runtime. The package list matches that rule.

### 3) Development Toolchain

| Tool | Purpose | Evidence |
|------|---------|----------|
| `unittest` (stdlib) | Test runner; no pytest/tox/nox config exists | `tests/test_*.py`; command in `SETUP_GUIDE.md` |
| `ruff` | Linter/formatter cache present (`.ruff_cache/`); no ruff section in `pyproject.toml`, so defaults apply | `.ruff_cache/` |
| `setuptools` + `venv` | Editable install (`pip install -e .`) and isolated environment | `pyproject.toml`; `SETUP_GUIDE.md` |
| PowerShell | Read-only network data collection on Windows (`Get-Net*`, `Get-NetRoute`, `Get-DnsClientServerAddress`) | `src/screenshare/system_network.py` |
| Snyk (external, not committed) | Dependency and code scanning performed during this project; findings recorded in `docs/` | `docs/ROBUSTNESS_FIXES.md`, conversation evidence |

There is **no** CI/CD pipeline, container file, coverage configuration or benchmark
configuration in the repository (Phase 1 scan found none).

### 4) Key Commands

```bash
# install (Windows PowerShell, from SETUP_GUIDE.md)
python -m venv .venv ; .\.venv\Scripts\Activate.ps1 ; python -m pip install -e .

# run
screenshare host        # Host laptop
screenshare viewer      # each Viewer laptop
python -m screenshare   # Host/Viewer chooser

# test (stop any running Host first: it holds port 5000)
python -m unittest discover -s tests

# optional lint (ruff is present in the environment cache)
ruff check .
```

### 5) Environment and Config

- Config sources: `src/screenshare/config.py` (immutable constants), `src/screenshare/settings.py`
  (persistent user JSON), `pyproject.toml` (packaging and dependency bounds).
- Settings file location: `%APPDATA%\screenshare\settings.json`, or `~/.config/screenshare/settings.json`
  when `APPDATA` is unset (`settings.settings_path()`).
- Environment variables (all optional):
  - `SCREENSHARE_SETTINGS` — override the settings-file path (used by tests).
  - `SCREENSHARE_NO_PREFLIGHT=1` — skip the start-up package check.
  - `SCREENSHARE_RECORDINGS` — override the dashboard recording folder.
- No required secrets, API keys or `.env` file. The per-session code is generated at runtime
  with `secrets.choice()` and is not stored.
- Deployment/runtime constraints: Windows 10/11 is the primary demo platform; Linux is used
  for development. macOS is explicitly unsupported (`README.md`). The Host listens on
  `0.0.0.0:5000`; the port is fixed by the specification.

### 6) Evidence

- `pyproject.toml`
- `src/screenshare/config.py`
- `src/screenshare/settings.py`
- `README.md` (project structure and limitations)
- `SETUP_GUIDE.md` (install, run, test)
- `docs/codebase/.codebase-scan.txt` (Phase 1 scan: no CI/CD, containers or security configs)
