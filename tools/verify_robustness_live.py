"""Live checks for the robustness series, run against a REAL running Host.

Usage (from the repo root, Host already started and showing its session code):
    python tools/verify_robustness_live.py --port 5000 --code 123456 --scenario all

Scenarios (each prints PASS or FAIL with the measured seconds; nothing is simulated):
  trickle  a valid JOIN sent one byte at a time must be dropped by the Host at the JOIN deadline
  nested   a deeply nested JSON message must close that connection and leave the Host running
  stall    a Viewer that joins and then never reads must be disconnected by the Host
           (takes about 2 minutes on a real screen; needs the Host to be sharing)
  after    a normal Viewer join must still work after the scenarios above

It only opens its own TCP connections. It does not touch the mouse, keyboard or screen.
"""
import argparse
import os
import socket
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
from screenshare import config, protocol  # noqa: E402


def join_bytes(code, name="live-check"):
    return protocol.encode_json_message({"type": "JOIN", "protocol_version": config.PROTOCOL_VERSION,
                                         "client_name": name, "session_code": code})


def closed_by_host(sock, limit):
    """Seconds until the Host closes the connection, or None if it is still open after `limit`."""
    start = time.monotonic()
    sock.settimeout(0.5)
    while time.monotonic() - start < limit:
        try:
            if sock.recv(65536) == b"":
                return time.monotonic() - start
        except socket.timeout:
            continue
        except OSError:
            return time.monotonic() - start
    return None


def scenario_trickle(host, port, code):
    sock = socket.create_connection((host, port), timeout=5)
    data, start = join_bytes(code), time.monotonic()
    limit = config.JOIN_TIMEOUT + 6
    dropped = None
    for byte in data:
        if time.monotonic() - start > limit:
            break
        try:
            sock.sendall(bytes([byte]))
        except OSError:
            dropped = time.monotonic() - start
            break
        time.sleep(0.5)
    if dropped is None:
        dropped = closed_by_host(sock, 2)
    sock.close()
    ok = dropped is not None and dropped < config.JOIN_TIMEOUT + 4
    return ok, "Host closed the trickling connection after %s s (deadline %.0f s)" % (
        "%.1f" % dropped if dropped is not None else "never", config.JOIN_TIMEOUT)


def scenario_nested(host, port, code):
    sock = socket.create_connection((host, port), timeout=5)
    body = ("[" * 30000 + "]" * 30000).encode()
    sock.sendall(protocol.encode_message(protocol.TYPE_JSON, body))
    seconds = closed_by_host(sock, 8)
    sock.close()
    return seconds is not None, "Host closed the nested-JSON connection after %s s" % (
        "%.1f" % seconds if seconds is not None else "never")


def scenario_stall(host, port, code):
    sock = socket.create_connection((host, port), timeout=5)
    sock.sendall(join_bytes(code, "frozen-viewer"))
    start = time.monotonic()
    limit = config.SEND_STALL_TIMEOUT + 90   # time to fill the socket buffers, then the stall limit
    time.sleep(limit)                              # never read: the Host's sends back up
    sock.settimeout(1.0)
    ended, deadline = False, time.monotonic() + 60
    while time.monotonic() < deadline:             # read what is left: EOF or a reset means the Host closed it
        try:
            if not sock.recv(1 << 20):
                ended = True
                break
        except socket.timeout:
            continue                               # nothing more arriving, still open
        except OSError:
            ended = True
            break
    sock.close()
    return ended, "after %.0f s without reading, the Host had %s the connection%s" % (
        limit, "closed" if ended else "NOT closed",
        "" if ended else " (if the screen is nearly static the buffers may never have filled: try again while moving a window)")


def scenario_after(host, port, code):
    sock = socket.create_connection((host, port), timeout=5)
    sock.sendall(join_bytes(code, "after-check"))
    sock.settimeout(5)
    try:
        mtype, payload = protocol.recv_message(sock, protocol.HOST_TO_VIEWER)
        msg = protocol.decode_json_payload(payload) if mtype == protocol.TYPE_JSON else {}
    except (OSError, protocol.ProtocolError) as exc:
        return False, "no reply to a normal JOIN: %r" % exc
    finally:
        sock.close()
    return msg.get("type") == "JOIN_ACCEPT", "normal JOIN got %s" % msg.get("type")


SCENARIOS = {"trickle": scenario_trickle, "nested": scenario_nested,
             "stall": scenario_stall, "after": scenario_after}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=config.PORT)
    ap.add_argument("--code", required=True, help="the session code shown by the Host")
    ap.add_argument("--scenario", default="all", choices=["all"] + list(SCENARIOS))
    args = ap.parse_args()
    names = ["trickle", "nested", "after", "stall"] if args.scenario == "all" else [args.scenario]
    failed = 0
    for name in names:
        try:
            ok, text = SCENARIOS[name](args.host, args.port, args.code)
        except OSError as exc:
            ok, text = False, "could not reach the Host: %r" % exc
        failed += 0 if ok else 1
        print("%s  %-8s %s" % ("PASS" if ok else "FAIL", name, text), flush=True)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
