# Network-Based Screen Sharing and Remote Control System

A Python desktop application that lets one **Host** computer share its screen with up to
two **Viewer** computers over a private LAN / Wi-Fi / phone hotspot, with Host-approved,
single-controller remote mouse and keyboard control.

- **Course:** VTU B.E. CSE — BCS502 Computer Networks (2022 Scheme, Semester V)
- **Transport:** OS-provided TCP over IPv4, application port **5000 only**
- **Framing:** 5-byte header (`struct.Struct("!BI")`) — type (1 byte) + payload length (4 bytes, big-endian)
- **Message types:** `1` = UTF-8 JSON, `2` = JPEG
- **Stack:** Python 3.11 or newer (3.10 is accepted by the package but gets an older Pillow) with the standard library + `mss`, `Pillow`, `PyAutoGUI`
- **Platform:** Windows 10 / 11 (primary demo platform) and Linux; macOS is not supported

## Project structure

```text
network-screen-sharing/
├── pyproject.toml              # Package metadata, dependency bounds, console script
├── src/
│   └── screenshare/
│       ├── __init__.py
│       ├── __main__.py         # `python -m screenshare`
│       ├── app.py              # Entry point; DPI awareness is set FIRST (section 13.4)
│       ├── config.py           # Port, limits, frame rate, image size, session-code constants
│       ├── settings.py         # Saved port/FPS/quality/limits, atomic write
│       ├── preflight.py        # Start-up package and tool check (asks before pip)
│       ├── protocol.py         # 5-byte header, exact reads, JSON validation (section 24 code)
│       ├── server.py           # Host listener, Viewer sessions, permission coordination, lifecycle
│       ├── client.py           # Viewer connection, reader and serialized writer
│       ├── screen_capture.py   # MSS capture, Pillow JPEG encode/decode, frame pacing
│       ├── latest_slot.py      # One-item latest-value slot (section 24 code)
│       ├── outbox.py           # Per-connection control queue + latest frame (section 24 code)
│       ├── permissions.py      # PermissionManager: pending/active controller state (section 6.3)
│       ├── remote_input.py     # Input validation and allowlisted PyAutoGUI execution
│       ├── keymap.py           # Tkinter keysym -> PyAutoGUI wire names (section 24 code)
│       ├── geometry.py         # Coordinate and fail-safe helpers (section 24 code)
│       ├── gui.py              # Tkinter Host, Viewer and chooser windows
│       ├── demo_guide.py       # Six-step demonstration text and Wireshark filters
│       ├── telemetry.py        # Versioned TELEMETRY message format and sanitising
│       ├── netstack_model.py   # Turns raw OS readings into the five-layer metric model
│       ├── netstack_view.py    # Per-layer card/table layout, zones, N/A wording
│       ├── stack_controller.py # Dashboard polling, history, driver for the window
│       ├── stack_dashboard.py  # Tkinter Network Stack Dashboard (six tabs)
│       ├── transport_view.py   # Shared table cells and duration/byte formatting
│       ├── system_network.py   # Windows IP Helper / NetTCPIP / Netsh readers, Linux fallback
│       ├── tcpstats.py         # Per-connection kernel TCP statistics
│       ├── trends.py           # Ring buffer for the Graphs tab (values already shown)
│       └── recorder.py         # CSV/JSON recording of dashboard values
├── demo/
│   └── transport_demos.py      # Separate Module-4 demos (TCP 6000, standard library only)
├── tools/
│   ├── pcap_report.py          # Reads a capture with Scapy and prints a summary
│   ├── verify_robustness_live.py # Live PASS/FAIL checks against a real running Host
│   └── requirements-tools.txt  # Scapy only; not a runtime dependency
├── README.md
├── SETUP_GUIDE.md              # Install, run, firewall, tests, demos, troubleshooting
├── ARCHITECTURE_FINAL_v5.md    # Spec of record (read-only)
├── DASHBOARD_ARCHITECTURE.md   # Dashboard design, plan versus built (section 0)
├── AGENTS.md                   # Working rules for this project
├── opencode.jsonc              # Tool permissions for the repository
├── .gitignore                  # .venv/, __pycache__/, *.pyc, build artifacts, local logs
├── tests/                      # 25 test modules, 444 tests: unit, protocol, GUI smoke, regression
└── docs/
    ├── test_results.md             # What has actually been tested, and what has not
    ├── DEMO_TRANSPORT.md           # Module-4 demo script and expected output
    ├── wireshark_demo.md           # Capture procedure, filters, demonstration sequence
    ├── EXTENSIONS.md               # Approved additions beyond the base spec
    ├── DASHBOARD_IMPLEMENTATION.md # Dashboard code map and message flow
    ├── DASHBOARD_METRICS.md        # Every metric: source, scope, status
    ├── DASHBOARD_RESEARCH.md       # Why each metric is measured the way it is
    ├── SYLLABUS_COVERAGE.md        # BCS502 syllabus point -> where it is shown
    ├── ROBUSTNESS_FIXES.md         # Post-v5 audit: reproduced defect -> fix -> test
    └── superpowers/                # Design note and task plan for the src/ layout move
```

`.venv/` (the local virtual environment) is created by the setup step and is
not part of the source tree.

## Quick start

Every laptop (Host and Viewers), in PowerShell inside the project folder:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e .
```

Host laptop (the one that shares its screen):

1. One time, in an **administrator** PowerShell: allow TCP 5000 on the Private profile
   (`New-NetFirewallRule -DisplayName "Student Screen Share TCP 5000" -Direction Inbound -Protocol TCP -LocalPort 5000 -Action Allow -Profile Private`)
   and make sure the Wi-Fi is set to **Private** (`Get-NetConnectionProfile`).
2. `screenshare host`, then click **Start Sharing**.
3. Read the Host's IPv4 address and the 8-character **session code** shown in the window.

Viewer laptop (up to two):

1. `screenshare viewer`
2. Type the Host's IPv4 address and the session code, then click **Connect**.
3. Optional: click **Request Control**; the Host clicks **Approve**.

Same-computer test: leave the Host address at `127.0.0.1`.
Without activating the environment, use `.\.venv\Scripts\python.exe -m screenshare host|viewer`.
`screenshare` alone opens a Host/Viewer chooser. On first launch `preflight.py` checks
`mss`, `Pillow` and `PyAutoGUI` and offers to install anything missing; it never installs
without a Yes (`SCREENSHARE_NO_PREFLIGHT=1` skips the check).

## Which network can it run on?

The Host listens on **TCP port 5000** on all of its IPv4 addresses, and each Viewer connects
straight to the Host's address. All laptops therefore need to be able to reach each other on
one network. The program does not need the internet while it runs.

| Network | Should it work? (design; none of these tested on two laptops yet) | What to know |
| --- | --- | --- |
| Home, lab or classroom Wi-Fi router you control | **Yes (recommended)** | All laptops join the same Wi-Fi. Set it to Private in Windows and add the firewall rule (SETUP_GUIDE section 6). |
| Router or switch with **no internet**, Ethernet cable, or two laptops joined by one cable | **Yes** | The program never uses the internet while running. Internet is needed only once, to install the packages. |
| Phone hotspot (all laptops join the phone's hotspot) | **Yes, if the hotspot lets devices talk to each other** | The program needs no internet. Some phones or carriers block device-to-device traffic; test with `Test-NetConnection` (SETUP_GUIDE section 5). The phone itself cannot be a Host or Viewer. |
| One laptop's own Windows **Mobile hotspot** (Host laptop creates it, Viewers join) | **Yes** (Windows normally gives the hotspot laptop `192.168.137.1`) | Read the real address on the Host (SETUP_GUIDE section 5). |
| College, hotel, café or guest Wi-Fi ("public" network) | **Usually no** | These networks commonly block devices from reaching each other (client isolation), and Windows treats them as Public. Use your own hotspot instead. |
| Two different networks, or over the internet | **No** | No relay server, no encryption, no port forwarding support. Private addresses do not cross routers. |
| IPv6-only network | **No** | The application uses IPv4 only. |

Verified so far: a Host and a Viewer on one Windows computer (loopback). Two laptops over a
router or hotspot have **not** been tested yet; run the check in SETUP_GUIDE.md section 5
(`Test-NetConnection <host-ip> -Port 5000`) before relying on a network. The session code is
sent without encryption, so use only a network you trust. Details, the firewall rule, the
hotspot steps and troubleshooting are in **[SETUP_GUIDE.md](SETUP_GUIDE.md)**.

## How it works

- **One full-duplex TCP connection per Viewer** on port 5000 — no second port, no
  control/stream split. TCP (provided by the OS) handles reliability, ordering and
  flow/congestion control; the 5-byte application header only marks message
  boundaries, which TCP's byte stream does not preserve.
- **Host pipeline:** MSS grabs the primary monitor once per frame → Pillow converts
  to RGB and resizes (aspect preserved, at most 1280×720) → one JPEG (quality 65) is
  encoded and the same bytes go to every Viewer → each Viewer has one `Outbox`
  (control messages first, plus a single latest-frame slot that is replaced,
  never queued); that Viewer's writer thread sends from it, so a slow Viewer
  cannot build up a backlog.
- **Threads (Host):** GUI, accept worker, capture worker, plus one reader and one
  writer worker per Viewer socket. Only a connection's writer ever calls `sendall()`
  on that socket. The Viewer has the mirror-image model. GUI updates happen only on
  the Tkinter thread, fed by queues drained with `root.after()`.
- **Permissions:** `PermissionManager` enforces one pending request and one active
  controller. Every input message is re-checked against `active_controller_id`.
  Revocation, release, disconnect and Host shutdown all release keys/buttons still
  held. PyAutoGUI's fail-safe stays enabled; injected positions are nudged 1 px off
  the exact corner pixels so only the Host's physical mouse in a corner stops remote
  input.
- **Session code:** an 8-character code from `secrets.choice()` per sharing session,
  compared with `secrets.compare_digest`. It is plaintext on the wire — a convenience
  gate for a trusted LAN, not real security.

## Transport dashboard, settings and tools

Both the Host and the Viewer window have a **Menu > Network Stack Dashboard**: six tabs, five layer tabs
(Application, Transport, Network, Data Link, Physical) plus a Graphs tab (congestion window, round-trip time,
data rate and retransmissions over the last two minutes) showing real readings of *this* computer
and, over the existing connection, of the *other* computer. The Host's Transport tab keeps the
per-Viewer App RTT, kernel TCP RTT, retransmissions, duplicate ACKs, congestion and send windows,
skipped frames and the table matching each TCP feature to its live evidence. See
`docs/DASHBOARD_IMPLEMENTATION.md` (use, wire format, install) and `docs/DASHBOARD_METRICS.md`.
There is also **Menu > Settings...** (port, FPS,
JPEG quality, screen size, Viewer limit; Viewers can also set a name and a
slow-Viewer delay). `tools/pcap_report.py` summarises a Wireshark capture. These are
extensions to the specification; see `docs/EXTENSIONS.md` and `docs/DEMO_TRANSPORT.md`.

## Robustness

Nine defects found by a post-v5 audit were reproduced, fixed and covered by
`tests/test_robustness.py`: a whole-JOIN deadline (trickled bytes cannot hold a pending
slot), accept-setup errors that no longer end the accept loop, nested JSON treated as a
protocol error, a Viewer that stops reading disconnected after `SEND_STALL_TIMEOUT`
(30 s), capture-source recreation after repeated failures, a single read of the session
code, a PowerShell path taken from System32, dashboard polling that survives handler
errors, and legacy table headings that are never clipped. Details and the
looked-at-but-not-changed list are in `docs/ROBUSTNESS_FIXES.md`.
`tools/verify_robustness_live.py` repeats the network ones against a real running Host
and prints PASS/FAIL with measured seconds; it opens only its own TCP connections.

## Known limitations

- 5 FPS JPEG updates; a much slower Viewer can display older frames (accepted
  trade-off of the single-connection design).
- No audio, file transfer, encryption, internet relay, mobile clients or video
  codecs (non-goals of version 1).
- Remote input does not reach UAC prompts, the lock screen or other protected
  desktops; display scaling can affect cursor alignment (verify on the real Host).
- The mode argument is optional: with no or an unknown mode a Host/Viewer chooser
  opens (the spec says to print usage; this was a deliberate choice).

See `docs/test_results.md` for what has and has not been verified on real hardware,
and `docs/wireshark_demo.md` for the packet-analysis demonstration.
