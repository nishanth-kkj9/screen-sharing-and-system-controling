# External Integrations

## Core Sections (Required)

### 1) Integration Inventory

| System | Type (API/DB/Queue/etc) | Purpose | Auth model | Criticality | Evidence |
|--------|---------------------------|---------|------------|-------------|----------|
| Peer Host / Viewer | Custom TCP protocol on port 5000 | Screen frames, control messages, PING/PONG, telemetry | Plaintext 8-character session code, `secrets.compare_digest` | high | `protocol.py`, `server.py`, `client.py` |
| Windows IP Helper API (`iphlpapi.dll`) | OS API via `ctypes` | IPv4/IPv6/TCP/UDP host-wide counters | none (local read) | high on Windows | `system_network.py` (`read_ip_helper`) |
| Windows `WSAIoctl(SIO_TCP_INFO)` | OS socket API via `ctypes` | Per-connection TCP state, RTT, windows, retransmissions | none (local read) | high on Windows | `tcpstats.py` |
| Windows NetTCPIP PowerShell cmdlets | Subprocess (`powershell.exe`) | Adapters, addresses, routes, neighbours, interfaces, DNS, TCP/UDP endpoint tables | none (local read) | high on Windows | `system_network.py` (`link_script`, `config_script`, `PowerShellRunner`) |
| Windows Native Wi-Fi API (`wlanapi.dll`) | OS API via `ctypes` | SSID, PHY type, signal quality, channel, radio rates | none (local read) | medium (wireless only) | `system_network.py` (`read_wlan`) |
| Linux `/sys` and `/proc` | Filesystem reads | Adapter counters, routes, ARP, DNS, SNMP counters (development only) | none | medium (dev) | `system_network.py` (`linux_*`) |
| MSS | In-process capture library | Grab the primary monitor once per frame | none | high | `screen_capture.py` |
| Pillow | In-process imaging library | RGB conversion, resize, JPEG encode/decode | none | high | `screen_capture.py` |
| PyAutoGUI | In-process input library | Move/click/scroll/type on the Host | none; fail-safe enabled | high when controlling | `remote_input.py` |
| Local settings file | JSON file | Persist port/FPS/quality/size/viewer limit/name | filesystem permissions | medium | `settings.py` |
| Local recordings folder | CSV + JSON files | Record dashboard values for later analysis | filesystem permissions | low | `recorder.py` |

There is **no** database, message queue, HTTP API, cloud service, authentication
provider, telemetry backend or APM integration in the repository.

### 2) Data Stores

| Store | Role | Access layer | Key risk | Evidence |
|-------|------|--------------|----------|----------|
| `%APPDATA%\screenshare\settings.json` | User preferences across runs | `settings.load/save` (atomic write via temp file) | corrupt file must fall back to defaults; no secrets stored | `settings.py` |
| `%USERPROFILE%\Documents\ScreenShareRecordings\<timestamp>_<role>\` | `metrics.csv`, `tables.csv`, `events.csv`, `session.json` | `recorder.Recorder` | disk full or folder removed stops recording and reports; spreadsheet formula injection is neutralised | `recorder.py` |
| In-memory `TrendStore` | Last 600 s of four chart series | `trends.py` | data is lost on exit by design | `trends.py` |
| In-memory telemetry `PeerTelemetry` | Latest TELEMETRY per peer with freshness | `telemetry.py`, `stack_controller.py` | untrusted peer data must be sanitised | `telemetry.py` |

### 3) Secrets and Credentials Handling

- Credential sources: none. No `.env`, keychain, secrets manager or API key is used.
- The only secret-like value is the per-session code:
  - generated with `secrets.choice()` from an 8-character alphabet
    (`config.generate_session_code`);
  - compared with `secrets.compare_digest` on the Host (`server._handle_join`);
  - plaintext on the wire and intentionally a convenience gate for a trusted LAN, not
    authentication or encryption (`README.md`, `ARCHITECTURE_FINAL_v5.md`).
- Hardcoding checks: no committed password, token, private key or API key was found. The
  fixed values in `config.py` are protocol constants, not credentials.
- Rotation/lifecycle: a new session code is generated for each sharing session and cleared
  when sharing stops (`server.start_sharing`, `stop_sharing`). It is not persisted.

### 4) Reliability and Failure Behavior

- Timeouts:
  - `JOIN_TIMEOUT = 10.0` s — a whole JOIN must finish inside this deadline
    (`config.py`, `server._join_expired`);
  - `SEND_STALL_TIMEOUT = 30.0` s — a blocked send disconnects that Viewer
    (`config.py`, `ViewerSession.send_stalled`);
  - `PING_TIMEOUT = 5.0` s — an unanswered PING is forgotten (`config.py`);
  - `COLLECT_POWERSHELL_TIMEOUT = 12.0` s — hard limit for one PowerShell batch
    (`config.py`, `system_network.PowerShellRunner.run`);
  - `TELEMETRY_MIN_INTERVAL`/`MAX_INTERVAL` bound the exchange rate (`config.py`).
- Retry/backoff: the accept loop retries after a transient accept error with a 50 ms sleep;
  the capture loop recreates a failed frame source after repeated failures; the dashboard
  collector waits longer before the next batch after a slow one (`system_network` docstring,
  `server._accept_loop`, `_recreate_source`).
- Circuit breaker/fallback: none as a formal pattern. Failures degrade to statuses
  (`N/A`, `Not supported`, `Permission required`, `Measuring…`) instead of fake values, and
  dashboard failures are retried on the next tick (`stack_controller.tick`).
- No automatic reconnect loop on the Viewer: the user reconnects.

### 5) Observability for Integrations

- Logging around external calls: yes at module level (`screenshare.server`,
  `screenshare.client`, `screenshare.capture`, `screenshare.remote_input`,
  `screenshare.dashboard`). Collection failures are turned into section `state`/`reason`
  values that the dashboard displays.
- Metrics/tracing: no APM or tracing. The dashboard itself is the observability surface;
  `recorder.py` can persist its values to CSV/JSON.
- Visibility gaps:
  - no log file or log rotation is configured; logs go to the process's default handler;
  - Windows-only paths are not exercised on the Linux development machine;
  - the plaintext session code is visible to anyone capturing the LAN traffic
    (documented limit, not a bug).

### 6) Evidence

- `src/screenshare/system_network.py`
- `src/screenshare/tcpstats.py`
- `src/screenshare/screen_capture.py`
- `src/screenshare/remote_input.py`
- `src/screenshare/settings.py`
- `src/screenshare/recorder.py`
- `src/screenshare/protocol.py`
- `src/screenshare/server.py`
- `src/screenshare/client.py`
- `docs/EXTENSIONS.md` (PING/PONG, kernel TCP statistics, telemetry)
- `docs/DASHBOARD_METRICS.md` (source and scope per metric)
