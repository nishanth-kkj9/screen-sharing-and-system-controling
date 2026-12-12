# Robustness fixes (post-v5 audit)

Each row was reproduced before it was fixed; the fix has a test in `tests/test_robustness.py`
that fails without it. No behaviour of a working session changes.

| Id | Problem (reproduced) | Fix | Where |
|---|---|---|---|
| F10 | An error in the optional dashboard, or in one event handler, escaped `_poll` and stopped the window's polling loop (it also carries the sharing events) | `StackController.tick` never raises (first error of a kind logged with traceback, repeats at debug); both `_poll`s contain handler errors and always re-arm | `stack_controller.py`, `gui.py` |
| F2 | `JOIN_TIMEOUT` is a per-recv timeout: one byte every few seconds held a pending slot for ever; 6 such sockets locked every real Viewer out | A whole-JOIN deadline timer per connection; cancelled on cleanup; an authenticated session is never cut | `server.py` |
| F1 | An error while setting up one accepted socket ended the accept loop: the Host kept saying "listening" but nobody could join | Setup guarded; the slot is given back; the loop continues | `server.py` |
| F7b | `session_code` read twice in the JOIN check | Read once into a local | `server.py` |
| S8 | Deeply nested JSON raises `RecursionError` (not `ValueError`), escaping the reader thread | Treated as a protocol error at the three decode sites | `server.py`, `client.py` |
| F3 | A Viewer that stops reading while TCP stays open wedged its writer in `sendall` (no error, slot held) | One `sendall` blocked more than `SEND_STALL_TIMEOUT` (30 s) closes that Viewer. A slow but reading Viewer is never closed (each send returns) | `server.py`, `config.py` |
| F5 | A broken capture source was retried for ever | After 3 consecutive failures the source is recreated; the old one is kept if the factory fails | `server.py`, `config.py` |
| S4 | Bare `powershell.exe` is resolved from the current directory before System32 | The System32 path is used when it exists | `system_network.py` |
| U1 | Fixed pixel widths in the two legacy tables clipped headings when the heading font is larger | Width is never below the heading's own width; horizontal scrollbar added | `stack_dashboard.py` |

## Looked at and deliberately not changed

F4 (measured: not a defect at the real rates), F6, F8, F9, F11 (not reproducible or not a bug
on inspection), S5/S6 (left as they are: no change in behaviour is justified), ssthresh (not
measurable from Windows counters, so it is not shown).

## Module mapping (VTU 2022 scheme, BCS502)

| Fix | Syllabus topic it relates to |
|---|---|
| F2, F1, F3 | Module 4: TCP connection management, flow control (a receiver that stops reading), timers |
| S8, F7b | Module 5: client-server programming, protocol parsing |
| F5 | Module 1: physical/media layer behaviour as seen by the application |
| F10, U1 | Dashboard reliability (no new topic; the UI prints no module names) |

## Live check against a running Host

`python tools/verify_robustness_live.py --port 5000 --code <session code> --scenario all` opens
its own TCP connections (it never touches the mouse, keyboard or screen) and prints PASS/FAIL
with the measured seconds for: a trickled JOIN (dropped at the JOIN deadline), a nested-JSON
message (connection closed, Host keeps running), a normal JOIN afterwards, and a Viewer that
stops reading (disconnected by the Host; about 2 minutes with the default 30 s limit).
