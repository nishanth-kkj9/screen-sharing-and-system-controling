# Setup Guide — Network-Based Screen Sharing and Remote Control

This is the only document you need to install, run and demonstrate the application.
`README.md` describes what the project is and how it works; this file covers the
practical steps.

The application has two roles: a **Host** that shares its screen, and a **Viewer**
that watches and, with the Host's approval, controls the Host's mouse and keyboard.
Everything runs over the OS-provided TCP on port **5000** — no internet, no relay
server, no accounts.

## Quick run (summary; the steps are explained below)

1. Every laptop: install Python 3.11 or newer, then create the environment (section 2).
2. Host laptop: allow TCP 5000 on the **Private** firewall profile and make the Wi-Fi
   Private (section 6), then `screenshare host` and **Start Sharing** (sections 3 and 4).
3. Note the Host's IPv4 address and the 8-character session code (sections 4 and 5).
4. Viewer laptop(s): `screenshare viewer`, enter the address and code, **Connect** (section 7).
5. Not sure which network to use? Read section 1a first: a home or lab router, a router
   with no internet, a cable, or a phone / laptop hotspot all work; college or hotel Wi-Fi
   usually does not.

---

## 1. What you need

- Two or more Windows 10 / 11 laptops: one Host, up to **two** Viewers.
- Python **3.11 or newer** on every laptop (tested on Python 3.15.2 with Tk 9.0).
  The python.org installer includes Tkinter. The package still accepts Python 3.10, but
  Pillow 13.0.0, which contains the image-decoder security fixes, needs Python 3.11, so a
  3.10 laptop installs an older Pillow. Check with `python --version` and `pip show pillow`.
- A network that all the laptops share and that lets them reach each other: the same
  Wi-Fi network, a phone hotspot that allows device-to-device traffic, a laptop's own
  Windows hotspot, or an Ethernet switch or cable. See section 1a.
- TCP port **5000** free on the Host.
- The project folder copied to every laptop (clone the repository or copy the
  directory including `pyproject.toml` and `src/`).

The application runs on **Windows 10 / 11** (the primary demo platform) and on
**Linux**; macOS is not supported. The Host, Viewer and dashboard are the same
code on both systems. Windows supplies the full dashboard metric set; on Linux,
a value the OS does not expose is shown as *Not supported* with the reason,
never as 0.

---

## 1a. Which network can it run on? (private, public, hotspot, offline)

How the program uses the network, read from the source code:

- The Host opens one listening TCP socket on port **5000** (changeable in
  **Menu > Settings**) on **all** of its IPv4 addresses (`0.0.0.0`).
- Each Viewer connects directly to the Host's IPv4 address and that port. There is no
  server in the middle, no discovery broadcast and no internet lookup.
- IPv4 only. Nothing is sent to the internet while the program runs; internet is needed
  only once, to `pip install` the packages.
- The session code is sent as plain text and nothing is encrypted. It keeps casual
  mistakes out; it is not security. Use a network you trust.

| Network | Should it work? (design; none of these tested on two laptops yet) | What to know |
| --- | --- | --- |
| Home, lab or classroom Wi-Fi router you control | **Yes (recommended)** | All laptops join the same Wi-Fi. Set it to Private in Windows and add the firewall rule (section 6). |
| Router or switch with **no internet**, Ethernet cable, or two laptops joined by one cable | **Yes** | The program never uses the internet while running. Internet is needed only once, to install the packages. |
| Phone hotspot (all laptops join the phone's hotspot) | **Yes, if the hotspot lets devices talk to each other** | The program needs no internet. Some phones or carriers block device-to-device traffic; test with `Test-NetConnection` (section 5). The phone itself cannot be a Host or Viewer. |
| One laptop's own Windows **Mobile hotspot** (Host laptop creates it, Viewers join) | **Yes** (Windows normally gives the hotspot laptop `192.168.137.1`) | Read the real address on the Host (section 5). |
| College, hotel, café or guest Wi-Fi ("public" network) | **Usually no** | These networks commonly block devices from reaching each other (client isolation), and Windows treats them as Public. Use your own hotspot instead. |
| Two different networks, or over the internet | **No** | No relay server, no encryption, no port forwarding support. Private addresses do not cross routers. |
| IPv6-only network | **No** | The application uses IPv4 only. |

### Private or public network

- **Private network** (your own router, your own hotspot, a lab network you control): works.
  In Windows, set the connection to **Private** and add the Private firewall rule
  (section 6).
- **Public network** (college, hotel, café, guest Wi-Fi): usually fails for two reasons.
  The access point often blocks devices from talking to each other ("client isolation"),
  and Windows' Public profile blocks inbound connections that no rule allows. Do **not**
  disable the firewall or open the Public profile to make it work; use your own hotspot.

### Mobile hotspot

- **Phone as hotspot:** turn on the hotspot, join the Host laptop and the Viewer laptop(s)
  to it. The program does not use the internet, so the phone's internet access is not needed (some phones only switch the hotspot on while mobile data is on; that is a phone setting). Windows will probably call it a Public
  network: set it to Private (section 6). Read the Host's address with `ipconfig`
  (phones hand out different address ranges, so do not guess it), then run
  `Test-NetConnection <host-ip> -Port 5000` from a Viewer. If that fails with the firewall
  rule in place, the phone blocks device-to-device traffic; use a laptop hotspot or a router.
- **Laptop as hotspot:** on the Host laptop open Settings > Network & internet > Mobile
  hotspot, turn it on, and join the Viewer laptops to it. Windows usually gives the hotspot
  laptop the address `192.168.137.1` (confirm with `ipconfig`). The hotspot adapter has its
  own network profile: check `Get-NetConnectionProfile` and, if it says Public, set it to
  Private as in section 6.
- The phone itself cannot be a Host or a Viewer: there is no mobile client.

### Independent (offline) network

A router with no internet connection, an Ethernet switch, or a single cable between two
laptops is enough, because the program never needs the internet.

- With a router or switch that has no gateway, the Host's first, "best guess" address in
  the window can show `127.0.0.1`. That value is wrong for Viewers: pick the real
  `192.168.x.x`, `10.x.x.x` or `172.16-31.x.x` address from the drop-down, or read it with
  `ipconfig`. (The best guess comes from a route lookup that fails when no gateway exists;
  seen in a Linux test, not yet on Windows.)
- With a **single cable** between two laptops and no DHCP, Windows picks `169.254.x.x`
  addresses after about a minute. Either use those, or set fixed addresses on both
  laptops, for example `192.168.10.1` and `192.168.10.2` with mask `255.255.255.0`.
  This case has not been tested here.

### Checks that apply to every network

1. On the Host, **Start Sharing**.
2. On a Viewer: `Test-NetConnection <host-ip> -Port 5000`. `TcpTestSucceeded : True`
   means the network, the address and the firewall are all fine. Fix this before you start
   the Viewer program.
3. If you changed the port in **Menu > Settings** on the Host, change it to the same value
   in the Viewer's **Menu > Settings > TCP port** before connecting. The Viewer's Connect
   box has no port field.

**Verified so far:** Host and Viewer on one Windows computer (loopback) and a Linux test of
the address lookup. **Not yet verified:** two laptops over a router, a phone hotspot or a
laptop hotspot. Run the checks above on the demonstration laptops before the viva and
record the result in `docs/test_results.md`.

---

## 2. Install on every laptop

Open PowerShell in the project folder.

```powershell
python --version            # use 3.11 or newer
python -m tkinter           # a small Tk window must appear; close it

python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e .
```

What this does:

- `.venv` is a project-local virtual environment (ignored by Git); nothing is
  installed into the system Python.
- `pyproject.toml` holds the three runtime dependencies with bounds:
  `mss>=10.2,<11`, `Pillow>=10.3.0`, `PyAutoGUI>=0.9.54`.
- The editable install (`-e .`) puts the `screenshare` package on the import path
  and creates a `screenshare` command inside `.venv\Scripts`.

On every launch `preflight.py` checks that `mss`, `Pillow` and `PyAutoGUI` are present.
If one is missing it lists it and asks before running `pip` with the same interpreter;
it installs only those three packages and never touches anything else. Set
`SCREENSHARE_NO_PREFLIGHT=1` to skip the check (tests, offline demos). An editable
install (`-e .`) also satisfies the check, so this is only a safety net.

Verify the install:

```powershell
python -c "import screenshare.app; print('install ok')"
Get-ChildItem .venv\Scripts\screenshare.exe
```

**If PowerShell blocks `Activate.ps1`** with an execution-policy error, either
allow scripts for that window only:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
```

or skip activation entirely and call the interpreter directly, e.g.
`.\.venv\Scripts\python.exe -m screenshare host` (used in the commands below).

---

## 3. Start the application

With the environment activated:

```powershell
screenshare            # mode chooser window: Host or Viewer
screenshare host       # straight into Host mode
screenshare viewer     # straight into Viewer mode
```

Without activation, the same three commands:

```powershell
.\.venv\Scripts\python.exe -m screenshare
.\.venv\Scripts\python.exe -m screenshare host
.\.venv\Scripts\python.exe -m screenshare viewer
```

The window titles tell the roles apart:

- **`Screen Share - Host (TCP 5000)`** — the laptop sharing its screen.
- **`Screen Share - Viewer`** — the laptop watching.

---

## 4. Host laptop (share the screen)

1. Click **Start Sharing**.
   The header turns green and reads `Sharing - waiting for Viewers`. The
   **Connect a Viewer** box shows `TCP port 5000 - listening on all
   interfaces`, a list of this laptop's IPv4 addresses with a **Copy** button,
   and a fresh **session code** in large type with its own **Copy** button. The code is 8 characters from an alphabet without
   `I`, `O`, `0` and `1` (to avoid misreading), and a **new code is generated
   every time sharing starts**.
2. Read the IPv4 address from the drop-down list (see section 5). Selecting an
   address only changes what is displayed — the Host listens on all interfaces.
3. When a Viewer asks for control, **Approve** or **Deny** it. The label
   `Controller: <name>` shows who is in control; **Revoke Control** takes it back
   immediately and releases any keys or buttons still held.
4. The **Connected Viewers** table shows each Viewer: name, **Control**
   (`View only` or `Controlling`), peer `ip:port`, connected time (`m:ss`),
   frames, data (B / KB / MB) and skipped frames (frames replaced in the
   one-item queue before they were sent). Below it: total FPS and KB/s.
   **Disconnect Viewer** is enabled once a row is selected; use it to drop a
   stuck client.
5. **Stop Sharing** closes the listener, ends every Viewer session, releases all
   held remote input, and clears the session code.

The **Activity** box at the bottom records the important events, each with a time: sharing started, a
connection waiting for JOIN, a Viewer connected, control granted, disconnects.

---

## 5. Find the Host's address

The Host window shows the best-guess LAN IPv4 address and a drop-down of every
candidate IPv4 (virtual adapters from VirtualBox, WSL or Hyper-V may appear too).
If the first entry is `127.0.0.1`, it is not usable by another laptop (see section 1a,
independent network): choose another entry or read `ipconfig`.
To confirm from a Viewer laptop:

```powershell
ipconfig
Test-NetConnection <host-ip> -Port 5000
```

`TcpTestSucceeded : True` means the TCP port is reachable. If it is `False`:

- the addresses are on different networks (check both `ipconfig` outputs),
- the Host is not sharing yet,
- the firewall rule is missing (section 6), or
- the hotspot blocks device-to-device traffic (some phone hotspots do — use a
  Wi-Fi router instead).

Windows blocks inbound `ping` by default, so a failing `ping` alone proves
nothing; test the TCP port instead.

---

## 6. Firewall rule (Host laptop only)

Run **once**, in an **elevated** PowerShell on the Host:

```powershell
New-NetFirewallRule -DisplayName "Student Screen Share TCP 5000" `
  -Direction Inbound -Protocol TCP -LocalPort 5000 -Action Allow -Profile Private
```

Check it:

```powershell
Get-NetFirewallRule -DisplayName "Student Screen Share TCP 5000"
```

**Also check the network profile — this is the most common reason a demo fails.**
Windows treats a newly joined Wi-Fi network, including a phone hotspot, as
**Public**; a Private-only rule then does not apply and Viewers cannot connect:

```powershell
Get-NetConnectionProfile
# only on the trusted demo network, if the Wi-Fi shows NetworkCategory = Public:
Set-NetConnectionProfile -InterfaceAlias "Wi-Fi" -NetworkCategory Private
```

Use the interface alias printed by the first command.

Remove it when the demonstration is over:

```powershell
Remove-NetFirewallRule -DisplayName "Student Screen Share TCP 5000"
```

Do **not** disable Windows Firewall, do not open the Public profile, and do not
set up router port forwarding. The rule is limited to the trusted Private profile.

---

## 7. Viewer laptop(s) (watch and control)

1. Enter the Host's IPv4 address in **Host address** (default `127.0.0.1`
   is for same-machine testing only). The port is taken from the Viewer's own
   **Menu > Settings** (default 5000) and must match the Host.
2. Enter the **Session code** shown on the Host (small letters are turned into
   capitals for you).
3. Click **Connect** (or press Enter in either box). While connected the two boxes
   are locked.

The heading at the top of the window shows the current state in words, with a
coloured dot and a line telling you what to do next:

| Heading | Meaning (internal state) |
| --- | --- |
| `Not connected` | no connection (`disconnected`) |
| `Connecting to <address>...` | TCP connect in progress (`connecting`) |
| `Joining <address>...` | JOIN sent, waiting for the Host's JOIN_ACCEPT (`authenticating`) |
| `Watching <address>` | frames are arriving; no control (`view_only`) |
| `Waiting for <address> to approve` | control requested, waiting for the Host (`request_pending`); the picture gets an amber border |
| `You are controlling <address>` | remote input is being sent (`controlling`); the picture gets a blue border |

The buttons at the top right follow the state: **Request Control**, **Release
Control** (it reads **Cancel Request** while waiting) and **Disconnect**. If the Host
denies or takes back control, the line under the heading says so.

Notes:

- Up to two Viewers can connect; a third gets a "Host already has two Viewers"
  message.
- A wrong session code shows "The session code was wrong." and that connection
  ends, so click **Connect** again with the current code. (The Host also closes a
  TCP connection outright after three wrong JOINs on it; the GUI never needs this,
  because each attempt is a fresh connection.)
- A JOIN that never arrives within 10 seconds is closed by the Host.
- Both laptops must run the same project version (the protocol version is
  checked during JOIN).

---

## 8. Remote control

1. On the Viewer, click **Request Control**. The Host shows
   `Pending request from: <name>` and enables **Approve** / **Deny**.
2. The Host clicks **Approve**. Only one Viewer can control at a time: a second
   request is refused with `controller_busy`, and a second request while one is
   pending is refused with `request_pending`.
3. While `controlling`, the Viewer's canvas sends:

   - mouse movement, left/right button press and release (a press that starts
     outside the image is ignored; a release outside is clamped so a drag can
     never leave a button held),
   - wheel scrolling (accumulated per notch; small touchpad deltas are kept),
   - keyboard input for an allowlist only: **letters, digits, Enter, Space, Tab,
     Backspace, Esc, arrow keys, and Shift**.

   Other keys (function keys, punctuation outside the allowlist) are not forwarded.
   Ctrl, Alt and Windows-key combinations are not sent either: pressing Ctrl+A
   forwards `a` only. Shift is part of the allowlist, so Shift+key sends `shift`
   down/up around the letter.
4. The Viewer can click **Release Control**, or the Host can click
   **Revoke Control** at any time. Either way, any key or button still held is
   released on the Host.
5. **PyAutoGUI fail-safe.** Move the Host's *physical* mouse into a screen corner
   and remote input is cancelled immediately (control is revoked and the Host
   shows a warning). Injected positions are nudged one pixel off the exact corner
   pixels, so only the Host's real mouse can trigger it. The fail-safe is enabled
   for every input action; it is suspended only for the moment it takes to release
   held keys and buttons during a revoke, then restored.

Remote input does not reach UAC elevation prompts, the lock screen or other
protected desktops; Windows blocks synthetic input there by design.

---

## 9. Run the test suite

**Stop any running Host first.** The suite's loopback tests bind real TCP sockets
on `127.0.0.1:5000`. If that bind fails the end-to-end class is **skipped** and the
run reports `OK (skipped=...)`; on Windows `SO_REUSEADDR` can even let the test Host
bind alongside a running one, which gives confusing results. Stop the Host first.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Expected result:

```text
Ran 444 tests in ...
OK (skipped=4)
```

The 4 skips on Windows are the Linux-only and non-Windows fallback tests; the tkinter
tests run here. The suite is 25 test modules, 444 tests. The first 127 are: 18 section-24
reference tests (framing, slot, outbox, keys,
geometry), 12 protocol-contract tests (required fields, directions, reason
lists), 34 permission/input/statistics tests including a full loopback flow
(two viewers, grant, revoke, held-key release, viewer limit, wrong codes,
non-ASCII codes, JOIN_ACCEPT ordering, graceful disconnect), 16 regression
tests for the audit defects (`tests/test_audit_fixes.py`, DEF-1..DEF-6), 2
stat-rate tests (`tests/test_stats_rates.py`, negative Host rates), 2
denial/close-order tests, 7 GUI smoke tests, 4 demo-guide tests, 8 PING/PONG
tests, 13 Settings tests and 11 kernel-TCP-statistics / transport-view tests.
The dashboard stages add the remaining tests (`test_netstack_model_view.py`, `test_stack_dashboard_gui.py`, `test_telemetry*.py`, `test_system_network.py`, `test_recorder.py`, `test_preflight.py`, `test_v4_dashboard.py`), and the post-v5 audit adds
`tests/test_robustness.py` (19 tests; every fix fails without it). No real mouse is moved and no display is required for the non-GUI tests.

### Live robustness check (optional, needs a running Host)

With the Host already sharing, from another terminal:

```powershell
.\.venv\Scripts\python.exe tools\verify_robustness_live.py --port 5000 --code <session code> --scenario all
```

It opens its own TCP connections only (no mouse, keyboard or screen) and prints
`PASS`/`FAIL` with the measured seconds for: a trickled JOIN dropped at the JOIN
deadline, a nested-JSON message closing that connection, a normal JOIN still working
afterwards, and a Viewer that stops reading disconnected by the Host (about 2
minutes with the default 30 s `SEND_STALL_TIMEOUT`). See `docs/ROBUSTNESS_FIXES.md`.

---

## 10. Optional: slow-Viewer flow-control demonstration

The Viewer's reader can deliberately sleep after each frame, which shows the
single-connection flow-control behaviour with the application itself. This is a
test-only setting, **off by default** (`0`).

In the PowerShell window that will start the **Viewer**:

```powershell
$env:SCREENSHARE_SLOW_VIEWER_MS = "200"     # 200 ms per frame
.\.venv\Scripts\python.exe -m screenshare viewer
```

Remove it afterwards:

```powershell
Remove-Item Env:SCREENSHARE_SLOW_VIEWER_MS
```

A malformed value is ignored (the app falls back to `0`) instead of stopping.

---

## 11. Module-4 transport demonstrations

`demo/transport_demos.py` is a separate standard-library program; it never
imports the application. Run it while Wireshark captures (section 12):

```powershell
.\.venv\Scripts\python.exe demo\transport_demos.py boundaries   # TCP byte stream vs UDP datagrams
.\.venv\Scripts\python.exe demo\transport_demos.py ports        # one server port, two client ports
```

Across two laptops it uses TCP **6000** (add a firewall rule for 6000 as well, or
run it on the same machine):

```powershell
# laptop B (receiver), first:
.\.venv\Scripts\python.exe demo\transport_demos.py flow-recv --delay 0.05 --chunk 1024
# laptop A (sender):
.\.venv\Scripts\python.exe demo\transport_demos.py flow-send --host <B-ip>
```

`boundaries` and `ports` have been run on Windows over loopback; the two-laptop
flow-control run is still untested here (see `docs/test_results.md`, section 10).

---

## 12. Wireshark capture

The capture procedure, display filters and the narration for the transport-layer
evidence are in [`docs/wireshark_demo.md`](docs/wireshark_demo.md).

Short version: capture on the Wi-Fi adapter, filter `tcp port 5000`, and record a
full session (handshake → JOIN/JPEG data → control grant → revoke → FIN).

---

## 13. Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| `Cannot listen on TCP port 5000: ...` | another Host instance or the test suite already uses the port | stop the other process; check with `Get-NetTCPConnection -LocalPort 5000` |
| Host window's first address is `127.0.0.1` | no route lookup possible (network without a gateway) | pick the real address from the drop-down or use `ipconfig` (section 1a) |
| Viewer: "Could not connect to the Host: ..." with a changed port | Viewer's saved port differs from the Host's | set the same **TCP port** in the Viewer's Menu > Settings |
| Viewer: "Could not connect to the Host: ..." | wrong IP, different network, firewall, Host not sharing | `ipconfig`, `Test-NetConnection <ip> -Port 5000`, start sharing, add the Private rule |
| "The session code was wrong." | typo, or code from an earlier session | read the current code on the Host; a new code is generated per sharing session |
| Viewer returns to `disconnected` after Connect | the JOIN was denied or the code was wrong; each attempt is a new connection | enter the current code and click **Connect** again |
| "The Host already has two Viewers." | two Viewers already connected | close one Viewer |
| "The Host speaks a different protocol version." | different project versions | use the same code on both laptops |
| Viewer stays `Watching ...`, no image | Host not sharing, or capture failing | check the Host Activity box; stop and restart sharing |
| Remote input does nothing | not `controlling`, allowlist key, or UAC/lock screen | check the state label; only allowlisted keys are forwarded; UAC prompts cannot be controlled |
| Control stops by itself, Host warns about the fail-safe | Host's physical mouse was moved into a screen corner | move the mouse away; request control again |
| Remote cursor is offset from the real one | display scaling differs between laptops | the app sets per-monitor DPI awareness; 125% has been verified, other values should be checked on the real Host |
| Tests report `OK (skipped=...)` or fail to join | a Host still holds port 5000, so the loopback tests skipped or hit another process (or, with `SO_REUSEADDR`, bound a second listener) | stop the Host, confirm `Get-NetTCPConnection -LocalPort 5000` is empty, then re-run the suite |
| PowerShell blocks `Activate.ps1` | execution policy | `Set-ExecutionPolicy -Scope Process Bypass`, or call `.venv\Scripts\python.exe` directly |

---

## 14. What has been verified, and what has not

`docs/test_results.md` records every check honestly. In short:

- **Verified:** the 444-test suite, the entry points, real screen capture over
  loopback, a live Host/Viewer session with control granted and revoked, remote
  mouse/keyboard/scroll delivery — on Windows 11 at 125% display scaling — and the
  post-v5 robustness fixes, whose network part passed a live check against a real
  Host (`tools/verify_robustness_live.py`).
- **Not verified yet `[U]`:** two real laptops over a hotspot/router, 150%
  scaling, the firewall rule on a second machine, a Wireshark `.pcapng`, and the
  FIN-sequence proof on the wire.

Run the `[U]` items on the demonstration laptops before the viva and update
`docs/test_results.md` with the real outcome.
