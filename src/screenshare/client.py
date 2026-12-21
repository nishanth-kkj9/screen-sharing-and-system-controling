# file: client.py
"""Viewer TCP connection, reader and serialized writer (sections 4.2, 7.3, 7.4).

The GUI talks to ViewerClient through `events` (a queue.Queue) and the public
action methods; GUI callbacks never call sendall() themselves."""

import logging
import socket
import threading
import time

from screenshare import config
from screenshare import protocol
from screenshare import screen_capture
from screenshare import tcpstats
from screenshare import telemetry
from screenshare.latest_slot import LatestSlot
from screenshare.outbox import Outbox

logger = logging.getLogger("screenshare.client")

# Viewer states (section 6.2).
DISCONNECTED = "disconnected"
CONNECTING = "connecting"
AUTHENTICATING = "authenticating"
VIEW_ONLY = "view_only"
REQUEST_PENDING = "request_pending"
CONTROLLING = "controlling"

HOST_TO_VIEWER_TYPES = {
    "JOIN_ACCEPT",
    "JOIN_DENIED",
    "STATUS",
    "CONTROL_GRANTED",
    "CONTROL_DENIED",
    "CONTROL_REVOKED",
    "ERROR",
    "DISCONNECT",
    "PING",
    "TELEMETRY",
    "TELEMETRY_SUBSCRIBE",
}


class ViewerClient:
    """One Viewer application core."""

    def __init__(self, events, name):
        self.events = events
        self.name = name
        self.state = DISCONNECTED
        self.sock = None
        self.session_code = None
        self.outbox = None  # one Outbox per connection (section 7.6)
        self.image_slot = None  # decoded frame slot for the GUI (8.5)
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._closed = False
        self._frame_size = None
        self._reader_thread = None
        self._writer_thread = None
        self._reset_session_counters()
        # Five-layer dashboard telemetry (extension, docs/EXTENSIONS.md).
        self.telemetry_share = (
            True  # False: send {"withheld": true} instead of this PC's details
        )
        self._tel_interest = 0  # seconds between Host telemetry messages we asked for
        self._tel_lock = threading.Lock()
        self.tel_sub = telemetry.Subscription()  # how often the Host wants OUR data
        self.peer_tel = telemetry.PeerTelemetry()  # the Host's own data

    def _reset_session_counters(self):
        self.host_name = None
        self.host_addr = None  # (ip, port) of the Host
        self.host_features = frozenset()
        self.connected_at = None
        self.frames_received = 0
        self.bytes_received = 0  # JPEG messages incl. the 5-byte header
        self.bad_frames = 0
        self.frame_size = None

    # ---------------- connection lifecycle ----------------

    def connect(self, host, session_code):
        """Called from the GUI via a worker (never blocks the GUI thread)."""
        with self._lock:
            if self.state != DISCONNECTED:
                return
            self.state = CONNECTING
        self.session_code = session_code
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        except OSError as exc:
            with self._lock:
                self.state = DISCONNECTED
            self._emit("connect_failed", str(exc) or type(exc).__name__)
            return
        try:
            sock.settimeout(5.0)
            sock.connect((host, config.PORT))
            sock.settimeout(None)
            try:
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)  # C10
            except OSError:
                pass
        except (OSError, ValueError) as exc:
            # Bad host text, refused port, timeout: close the half-made socket,
            # go back to idle and say why.
            try:
                sock.close()
            except OSError:
                pass
            with self._lock:
                self.state = DISCONNECTED
            self._emit("connect_failed", str(exc) or type(exc).__name__)
            return
        # A disconnect() during the blocking connect() must win: re-check the
        # state under the lock before spinning up the reader/writer threads,
        # otherwise they would resurrect a connection the user closed. The new
        # socket, stop event and queues are published in the SAME critical
        # section, so a disconnect() can never see a half-installed connection.
        with self._lock:
            if self.state == DISCONNECTED:
                try:
                    sock.close()
                except OSError:
                    pass
                return
            self.sock = sock
            self._stop_event = threading.Event()
            self._closed = False
            self.outbox = Outbox(max_control=config.MAX_CONTROL_QUEUE_ITEMS)
            self.image_slot = LatestSlot()
            self._reset_session_counters()
            self.host_addr = (host, config.PORT)
            self.peer_tel.clear()
            with self._tel_lock:
                self.tel_sub = telemetry.Subscription()
            self.state = AUTHENTICATING
            stop_event = self._stop_event
            outbox = self.outbox
            image_slot = self.image_slot
        reader = threading.Thread(
            target=self._reader_loop,
            args=(sock, stop_event, image_slot),
            name="viewer-reader",
            daemon=True,
        )
        writer = threading.Thread(
            target=self._writer_loop,
            args=(sock, outbox),
            name="viewer-writer",
            daemon=True,
        )
        self._reader_thread = reader
        self._writer_thread = writer
        try:
            reader.start()
            writer.start()
        except (OSError, RuntimeError) as exc:
            # The OS can refuse a thread (antivirus / debugger at the process
            # thread limit). Undo the half-installed connection: no stuck
            # "authenticating" state, no leaked socket, no surviving reader.
            logger.warning("could not start the Viewer workers: %r", exc)
            stop_event.set()
            outbox.close()
            try:
                sock.close()
            except OSError:
                pass
            with self._lock:
                self.sock = None
                self.state = DISCONNECTED
            self._emit("connect_failed", str(exc) or type(exc).__name__)
            return
        self._enqueue(
            {
                "type": "JOIN",
                "protocol_version": config.PROTOCOL_VERSION,
                "client_name": self.name,
                "session_code": session_code,
                "features": ["ping", config.TELEMETRY_FEATURE],
            }
        )  # extensions: PING, dashboard telemetry
        self._emit("state", self.state)

    def disconnect(self, graceful=True):
        """User-requested disconnect (sections 11.3 and 11.4). Does not block the GUI:
        the writer flushes DISCONNECT and then sends FIN with shutdown(SHUT_WR);
        the reader drains what the Host still sends and closes the socket."""
        with self._lock:
            if self.state == DISCONNECTED:
                return
            outbox = self.outbox
            stop_event = self._stop_event
            sock = self.sock
        if graceful and outbox is not None:
            outbox.put_control(
                protocol.encode_json_message(
                    {"type": "DISCONNECT", "reason": "user_exit"}
                )
            )
        if stop_event is not None:  # None while connect() is still blocking
            stop_event.set()
        if outbox is not None:
            outbox.close()  # writer drains control, then exits
        if sock is not None:
            try:
                sock.settimeout(0.5)  # wake a reader blocked in recv()
            except OSError:
                pass
        self._set_state(DISCONNECTED, "disconnected")

    # ---------------- GUI actions ----------------

    def request_control(self):
        if self.state == VIEW_ONLY:
            self._set_state(REQUEST_PENDING, "control requested; waiting for the Host")
            self._enqueue({"type": "CONTROL_REQUEST"})

    def release_control(self):
        """CONTROLLING -> VIEW_ONLY (release) and REQUEST_PENDING -> VIEW_ONLY
        (cancel the request), section 6.2. Ignored in any other state."""
        with self._lock:
            previous = self.state
        if previous not in (CONTROLLING, REQUEST_PENDING):
            return
        self._enqueue({"type": "CONTROL_RELEASE"})
        # The Host stops accepting our input the moment it processes the release,
        # so the local state must not keep claiming control (section 6.2).
        self._set_state(
            VIEW_ONLY,
            (
                "control released"
                if previous == CONTROLLING
                else "control request cancelled"
            ),
        )

    def send_move(self, nx, ny):
        """Latest-position slot so stale moves are replaced, never queued (7.4)."""
        if self.state == CONTROLLING and self.outbox is not None:
            self.outbox.put_latest({"x": nx, "y": ny})

    def send_button(self, button, action, nx, ny):
        self._enqueue(
            {
                "type": "MOUSE_BUTTON",
                "button": button,
                "action": action,
                "x": nx,
                "y": ny,
            }
        )

    def send_scroll(self, amount, nx, ny):
        self._enqueue({"type": "SCROLL", "amount": amount, "x": nx, "y": ny})

    def send_key(self, wire_key, down):
        self._enqueue({"type": "KEY_DOWN" if down else "KEY_UP", "key": wire_key})

    # ---------------- workers ----------------

    def _writer_loop(self, sock, outbox):
        """The only thread that writes to the Host socket (section 7.4). Outbox.get()
        blocks without polling and yields control messages before the latest mouse
        position. Its socket/outbox arguments are fixed at start, so a worker left
        over from an older connection can never write to a newer one."""
        move = {"type": "MOUSE_MOVE"}
        try:
            while True:
                item = outbox.get()
                if item is None:
                    break  # closed and drained
                kind, data = item
                if kind == "control":
                    sock.sendall(data)
                else:
                    move["x"], move["y"] = data["x"], data["y"]
                    sock.sendall(protocol.encode_json_message(move))
            try:
                sock.shutdown(socket.SHUT_WR)  # FIN after the flushed DISCONNECT (11.4)
            except OSError:
                pass
        except OSError as exc:
            logger.info("viewer writer ended: %r", exc)
            self._on_connection_lost(sock)
        except protocol.ProtocolError as exc:
            logger.info("viewer writer ended: %r", exc)
            self._on_connection_lost(sock)
        except Exception:
            logger.exception("viewer writer failed unexpectedly")
            self._on_connection_lost(sock)

    def _reader_loop(self, sock, stop_event, image_slot):
        try:
            while not stop_event.is_set():
                try:
                    mtype, payload = protocol.recv_message(
                        sock, protocol.HOST_TO_VIEWER
                    )
                except protocol.ConnectionClosed:
                    break
                if mtype == protocol.TYPE_JPEG:
                    self.bytes_received += len(payload) + protocol.HEADER.size
                    try:
                        image = screen_capture.decode_jpeg_image(payload)
                    except screen_capture.CaptureError:
                        logger.warning("dropped an undecodable frame")
                        self.bad_frames += 1
                        continue  # drop the frame, do not crash (16)
                    self.frames_received += 1
                    self.frame_size = image.size
                    image_slot.put(image)  # LatestSlot, never unbounded (8.5)
                    if config.DEMO_SLOW_VIEWER_MS:
                        # Test-only flow-control demonstration (sections 15, 25.3).
                        time.sleep(config.DEMO_SLOW_VIEWER_MS / 1000.0)
                else:
                    try:
                        msg = protocol.decode_json_payload(payload)
                    except (protocol.ProtocolError, RecursionError):
                        logger.warning("dropped a malformed JSON message")
                        continue
                    if not self._handle_message(msg):
                        break
        except (OSError, protocol.ProtocolError) as exc:
            logger.info("viewer reader ended: %r", exc)
        except Exception:
            # A bug while handling one Host message must end only this
            # connection (back to idle), never the Viewer process.
            logger.exception("viewer reader failed unexpectedly")
        finally:
            self._drain_then_close(sock, stop_event)

    def _drain_then_close(self, sock, stop_event):
        """Section 11.4: after a user-requested disconnect keep reading and discarding
        until EOF or 2 seconds pass, so the close ends with FIN rather than RST."""
        if stop_event.is_set():
            deadline = time.monotonic() + 2.0
            try:
                while time.monotonic() < deadline:
                    sock.settimeout(max(0.05, deadline - time.monotonic()))
                    if not sock.recv(4096):
                        break
            except OSError:
                pass
        self._on_connection_lost(sock, stop_event)

    def _handle_message(self, msg):
        """Returns False when the connection should end."""
        mtype = msg.get("type")
        if mtype not in HOST_TO_VIEWER_TYPES:
            return False  # invalid direction/content: drop link
        if mtype == "JOIN_ACCEPT":
            offered = msg.get("features")
            self.host_features = (
                frozenset(f for f in offered[:8] if isinstance(f, str))
                if isinstance(offered, list)
                else frozenset()
            )
            name = msg.get("host_name")
            self.host_name = name if isinstance(name, str) else None
            self.connected_at = time.monotonic()
            if self._tel_interest and config.TELEMETRY_FEATURE in self.host_features:
                self._enqueue_soft(
                    {"type": "TELEMETRY_SUBSCRIBE", "interval": self._tel_interest}
                )
            self._set_state(VIEW_ONLY, "connected (view-only)")
            return True
        if mtype == "TELEMETRY_SUBSCRIBE":
            if (
                config.TELEMETRY_FEATURE in self.host_features
                and protocol.validate_message(msg, protocol.HOST_TO_VIEWER) is None
            ):
                with self._tel_lock:
                    self.tel_sub.set(msg["interval"])
            return True
        if mtype == "TELEMETRY":
            self._on_host_telemetry(msg)
            return True
        if mtype == "JOIN_DENIED":
            self._emit("join_denied", msg.get("reason", "unknown"))
            return False  # the user clicks Connect again to retry
        if mtype == "STATUS":
            self._emit("status", msg)
            return True
        if mtype == "PING":
            ping_id = msg.get("id")
            if isinstance(ping_id, int) and not isinstance(ping_id, bool):
                self._enqueue({"type": "PONG", "id": ping_id})
            return True
        if mtype == "CONTROL_GRANTED":
            # A cancel can cross a grant on the wire. Only a Viewer that is still
            # waiting may become the controller; otherwise the Host has (or will)
            # release it and the UI must not claim control.
            if self.state == REQUEST_PENDING:
                self._set_state(CONTROLLING, "control granted")
            return True
        if mtype == "CONTROL_DENIED":
            if self.state == CONTROLLING:
                return True  # late duplicate: we already have control
            self._set_state(
                VIEW_ONLY, "control denied: %s" % msg.get("reason", "unknown")
            )
            return True
        if mtype == "CONTROL_REVOKED":
            if self.state == CONTROLLING:
                self._set_state(VIEW_ONLY, "control revoked")
            return True
        if mtype == "DISCONNECT":
            return False
        if mtype == "ERROR":
            self._emit("server_error", msg.get("reason", "unknown"))
            return True
        return True

    # ---------------- dashboard telemetry (called from the GUI thread; _on_host_telemetry runs on the reader thread) ----------------

    def _on_host_telemetry(self, msg):
        """Keep the Host's own machine data. Accepted only when we asked for it, from a
        Host that announced the feature, and at most twice a second."""
        now = time.monotonic()
        if not self._tel_interest or config.TELEMETRY_FEATURE not in self.host_features:
            return
        last = self.peer_tel.received_at
        if last is not None and now - last < 0.5:
            return
        try:
            if protocol.validate_message(msg, protocol.HOST_TO_VIEWER) is not None:
                raise telemetry.TelemetryError("malformed TELEMETRY")
            parsed = telemetry.parse_message(msg)
            if parsed["role"] != "host":
                raise telemetry.TelemetryError("wrong role")
        except telemetry.TelemetryError as exc:
            self.peer_tel.fail(str(exc))
            return
        except (
            Exception
        ) as exc:  # telemetry is optional: whatever it does, never end the session
            self.peer_tel.fail("unexpected: %s" % type(exc).__name__)
            return
        self.peer_tel.interval = self._tel_interest
        self.peer_tel.update(parsed, now)

    def telemetry_set_interest(self, interval):
        """Ask the Host to send its machine data every `interval` seconds (0 = stop)."""
        interval = telemetry.clamp_interval(interval)
        if interval == self._tel_interest:
            return
        self._tel_interest = interval
        if (
            self.state in (VIEW_ONLY, REQUEST_PENDING, CONTROLLING)
            and config.TELEMETRY_FEATURE in self.host_features
        ):
            self._enqueue_soft({"type": "TELEMETRY_SUBSCRIBE", "interval": interval})

    def telemetry_peers(self):
        """The Host as a one-element list (same shape as HostServer.telemetry_peers())."""
        connected = self.state in (VIEW_ONLY, REQUEST_PENDING, CONTROLLING)
        if not connected and self.peer_tel.data is None:
            return []
        local_ip = None
        sock = self.sock
        if connected and sock is not None:
            try:
                local_ip = sock.getsockname()[0]
            except OSError:
                pass
        host = self.host_addr or (None, None)
        return [
            {
                "id": "host",
                "name": self.host_name or host[0] or "Host",
                "peer": "%s:%s" % host if host[0] else None,
                "peer_ip": host[0],
                "local_ip": local_ip,
                "supported": config.TELEMETRY_FEATURE in self.host_features,
                "connected": connected,
                "sub_interval": self.tel_sub.interval,
                "tel": self.peer_tel,
            }
        ]

    def telemetry_push(self, build, now=None):
        """Send this Viewer's data to the Host when it subscribed and the interval is up.
        Best effort; never closes the connection. Returns the number of messages queued.
        """
        now = time.monotonic() if now is None else now
        outbox = self.outbox
        if (
            outbox is None
            or self.state not in (VIEW_ONLY, REQUEST_PENDING, CONTROLLING)
            or config.TELEMETRY_FEATURE not in self.host_features
        ):
            return 0
        with self._tel_lock:
            if not self.tel_sub.due(now):
                return 0
            seq = self.tel_sub.mark_sent(now)
        data = build("host") if self.telemetry_share else {"withheld": True}
        message = telemetry.fit(telemetry.envelope("viewer", seq, data))
        try:
            payload = protocol.encode_json_message(message)
        except protocol.ProtocolError:
            return 0
        return (
            1
            if outbox.put_control_soft(payload, config.TELEMETRY_SOFT_QUEUE_LIMIT)
            else 0
        )

    def app_snapshot(self):
        """Viewer-side application facts for the dashboard (real counters, no guesses)."""
        connected = self.state in (VIEW_ONLY, REQUEST_PENDING, CONTROLLING)
        local = None
        if connected and self.sock is not None:
            try:
                local = "%s:%s" % self.sock.getsockname()[:2]
            except OSError:
                pass
        return {
            "state": self.state,
            "connected": connected,
            "local": local,
            "host": "%s:%s" % self.host_addr if self.host_addr else None,
            "seconds": (
                time.monotonic() - self.connected_at if self.connected_at else None
            ),
            "frames": self.frames_received,
            "bytes": self.bytes_received,
            "bad_frames": self.bad_frames,
            "frame_size": self.frame_size,
            "tcp": (
                tcpstats.read(self.sock)
                if connected and self.sock is not None
                else None
            ),
        }

    # ---------------- helpers ----------------

    def _enqueue_soft(self, message_dict):
        """Optional traffic: skipped, never fatal, when the control queue is busy."""
        if self.outbox is not None:
            self.outbox.put_control_soft(
                protocol.encode_json_message(message_dict),
                config.TELEMETRY_SOFT_QUEUE_LIMIT,
            )

    def _enqueue(self, message_dict):
        if self.outbox is None:
            return
        if not self.outbox.put_control(protocol.encode_json_message(message_dict)):
            self._on_connection_lost()  # never silently drop a transition (7.4)

    def _set_state(self, state, message):
        with self._lock:
            previous, self.state = self.state, state
        if previous != state:
            self._emit("state", state)
        self._emit("log", message)

    def _on_connection_lost(self, sock=None, stop_event=None):
        with self._lock:
            if sock is not None and sock is not self.sock:
                return  # a worker from an older connection
            if sock is not None and self.state == CONNECTING:
                # The previous connection's reader finishing its teardown while the
                # new one is still dialling: self.sock is not replaced until the
                # connect() returns, so the identity check above cannot catch it.
                # Close the old socket here, otherwise it stays open until some
                # later connect() replaces self.sock (and leaks if that fails).
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                try:
                    sock.close()
                except OSError:
                    pass
                self.sock = None
                return
            if self._closed:
                return
            self._closed = True
        (stop_event or self._stop_event).set()
        target = sock if sock is not None else self.sock
        if target is not None:
            try:
                target.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                target.close()
            except OSError:
                pass
        if self.image_slot is not None:
            self.image_slot.close()
        self._set_state(DISCONNECTED, "connection closed")

    def _emit(self, kind, data):
        self.events.put((kind, data))
