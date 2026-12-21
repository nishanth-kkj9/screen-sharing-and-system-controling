# file: server.py
"""Host listener, Viewer sessions, permission coordination and Host lifecycle
(architecture sections 3, 4.1, 6, 7.2, 7.4, 11).

Threading model (section 7.2): one accept worker, one capture worker, and one
reader + one writer worker per Viewer socket. Only the writer worker of a
session ever calls sendall() on that socket (section 7.4)."""

import logging
import secrets
import socket
import threading
import time

from screenshare import config
from screenshare import protocol
from screenshare import screen_capture
from screenshare import tcpstats
from screenshare import telemetry
from screenshare.outbox import Outbox
from screenshare.permissions import PermissionManager
from screenshare.remote_input import RemoteInput

logger = logging.getLogger("screenshare.server")

INPUT_TYPES = {"MOUSE_MOVE", "MOUSE_BUTTON", "SCROLL", "KEY_DOWN", "KEY_UP"}


class ViewerSession:
    """One authenticated (or authenticating) Viewer TCP connection."""

    def __init__(self, session_id, sock, addr):
        self.id = session_id
        self.sock = sock
        self.addr = addr
        self.name = None
        self.authenticated = False
        self.admitted = False  # slot taken under _sessions_lock before JOIN_ACCEPT
        self.bad_codes = 0
        # One Outbox per connection (section 7.6 rule 1): ordered control messages
        # plus one latest frame that is replaced instead of queued.
        self.outbox = Outbox(max_control=config.MAX_CONTROL_QUEUE_ITEMS)
        self.stop_event = threading.Event()
        self.reader_thread = None
        self.writer_thread = None
        self.join_timer = None  # whole-JOIN deadline (see HostServer._join_expired)
        # Statistics for the Host panel (sections 10.1 and 25.3). Written by the
        # writer thread, read by the capture thread when it emits a stats event.
        self.connected_at = time.monotonic()
        self.frames_sent = 0
        self.bytes_sent = 0
        self.send_started = None  # monotonic time a sendall began; None when idle
        self.reaping = False  # a stalled-send close is already under way
        self._close_lock = threading.Lock()
        self._closed = False
        self._cleaned = False
        # Application-level round trip (extension, docs/EXTENSIONS.md). Only Viewers
        # that announced "ping" in JOIN are pinged; the PONG arrives on the reader
        # thread while the capture thread sends, hence the small lock.
        self.features = frozenset()
        self.rtt_ms = None
        self._ping_lock = threading.Lock()
        self._ping_id = 0
        self._ping_sent = None  # (id, monotonic time) of the unanswered PING
        self._last_ping = 0.0
        # Five-layer dashboard telemetry (extension, docs/EXTENSIONS.md). tel_sub: how
        # often THIS Viewer wants the Host's data; peer_tel: the Viewer's own data.
        self._tel_lock = threading.Lock()
        self.tel_sub = telemetry.Subscription()
        self.peer_tel = telemetry.PeerTelemetry()

    @property
    def alive(self):
        return self.authenticated and not self.stop_event.is_set()

    @property
    def display(self):
        return self.name if self.name else "%s:%s" % self.addr[:2]

    @property
    def frames_skipped(self):
        """Frames overwritten in the slot before this Viewer's writer sent them."""
        return self.outbox.replaced

    def enqueue_control(self, message_dict):
        """Queue one JSON message for the writer. Returns False when the bounded
        control queue is full or closed; the caller must then close the session
        (section 7.4: never drop a permission or input transition silently)."""
        return self.outbox.put_control(protocol.encode_json_message(message_dict))

    def send_stalled(self, now, limit):
        """True when ONE sendall has been blocked for more than `limit` seconds, i.e. the
        peer stopped reading (a closed lid, a dead Wi-Fi link) while the TCP connection is
        still open. A slow but moving Viewer never trips this: each sendall returns."""
        started = self.send_started
        return started is not None and now - started > limit

    def make_ping(self, now):
        """The next PING message when one is due, else None."""
        with self._ping_lock:
            if "ping" not in self.features:
                return None
            if (
                self._ping_sent is not None
                and now - self._ping_sent[1] < config.PING_TIMEOUT
            ):
                return None  # still waiting for the previous PONG
            if now - self._last_ping < config.PING_INTERVAL:
                return None
            self._ping_id += 1
            self._ping_sent = (self._ping_id, now)
            self._last_ping = now
            return {"type": "PING", "id": self._ping_id}

    def on_pong(self, ping_id, now):
        with self._ping_lock:
            if self._ping_sent is not None and self._ping_sent[0] == ping_id:
                self.rtt_ms = (now - self._ping_sent[1]) * 1000.0
                self._ping_sent = None

    def mark_cleaned(self):
        with self._close_lock:
            if self._cleaned:
                return False
            self._cleaned = True
            return True

    def close(self):
        """Idempotent (section 11.3). Lets the writer flush queued control messages,
        then follows the section 11.4 close sequence so a normal end sends FIN, not
        RST: shutdown(SHUT_WR), drain what the Viewer still sends, then close."""
        with self._close_lock:
            if self._closed:
                return
            self._closed = True
        self.stop_event.set()
        self.outbox.close()
        writer = self.writer_thread
        if (
            writer is not None
            and writer is not threading.current_thread()
            and writer.is_alive()
        ):
            writer.join(timeout=1.0)
        try:
            self.sock.shutdown(socket.SHUT_WR)  # FIN after the queued bytes
        except OSError:
            pass
        deadline = time.monotonic() + 2.0
        reader = self.reader_thread
        # Only drain here when no reader worker is still reading this socket:
        # one reader per connection (section 7.2). A live reader consumes the
        # Viewer's remaining bytes itself until the socket is closed below.
        if (
            reader is None
            or not reader.is_alive()
            or reader is threading.current_thread()
        ):
            try:
                self.sock.settimeout(0.2)
                while time.monotonic() < deadline:
                    if not self.sock.recv(4096):
                        break  # EOF: the Viewer finished too
            except OSError:
                pass
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass


class _MssFrameSource:
    """Default frame source: one reusable MSS context inside the capture thread."""

    def __init__(self):
        self._sct = screen_capture.create_capture()

    def __call__(self):
        return screen_capture.capture_frame_jpeg(self._sct)

    def close(self):
        try:
            self._sct.close()
        except Exception:
            pass


def lan_ip():
    """Best-effort LAN IPv4 of this machine (no packets are actually sent)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def lan_ip_candidates():
    """Every candidate IPv4 of this machine, best guess first (section 3.3).
    Virtual adapters (VirtualBox, WSL, Hyper-V) often appear in this list."""
    best = lan_ip()
    found = []
    try:
        found = socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        pass
    return [best] + [a for a in found if a != best]


class HostServer:
    """Host application core. The GUI talks to it through `events` (a queue.Queue)
    and the public action methods; it never touches sockets itself."""

    def __init__(self, events, input_backend=None, frame_factory=None):
        self.events = events
        self.state = "stopped"  # stopped / listening / stopping (section 6.1)
        self.session_code = None
        self.perm = PermissionManager()
        self.remote_input = RemoteInput(backend=input_backend)
        self._frame_factory = frame_factory or (lambda: _MssFrameSource())
        self.listener = None
        self._stop_event = threading.Event()
        self._sessions = {}
        self._sessions_lock = threading.Lock()
        self._frame_lock = threading.Lock()
        self._last_frame = None
        self._last_frame_size = None
        self._stats_mark = (time.monotonic(), 0, 0)
        self._threads = []
        self.telemetry_share = (
            True  # False: send {"withheld": true} instead of this PC's details
        )
        self._tel_interest = (
            0  # seconds between Viewer telemetry messages we asked for; 0 = off
        )

    # ---------------- lifecycle ----------------

    def start_sharing(self):
        """Returns an error string on failure (GUI shows it), or None on success."""
        if self.state != "stopped":
            return None
        problem = (
            self._probe_frame()
        )  # fail early, before any Viewer is told it is watching
        if problem:
            return "Screen capture is not available: %s" % problem
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind((config.HOST, config.PORT))
            listener.listen(5)
        except OSError as exc:
            listener.close()
            return "Cannot listen on TCP port %d: %s" % (config.PORT, exc)
        self.listener = listener
        self.session_code = config.generate_session_code()
        self._stop_event = threading.Event()
        self._last_frame = None
        self._last_frame_size = None
        self._stats_mark = (time.monotonic(), 0, 0)
        self._threads = []
        self.state = "listening"
        accept_thread = threading.Thread(
            target=self._accept_loop,
            args=(listener, self._stop_event),
            name="accept",
            daemon=True,
        )
        capture_thread = threading.Thread(
            target=self._capture_loop,
            args=(self._stop_event,),
            name="capture",
            daemon=True,
        )
        self._threads = [accept_thread, capture_thread]
        try:
            accept_thread.start()
            capture_thread.start()
        except (OSError, RuntimeError) as exc:
            # The OS refused a new thread (an antivirus or a debugger can hit the
            # process thread limit at start-up). The listener and slot are already
            # published, so give them back and leave the Host stopped, not "listening".
            logger.exception("could not start the sharing workers")
            self._stop_event.set()
            self._close_listener(listener)
            self.listener = None
            self.session_code = None
            self.state = "stopped"
            return "Could not start the sharing workers: %s" % exc
        self._emit(
            "started",
            {
                "ip": lan_ip(),
                "ips": lan_ip_candidates(),
                "port": config.PORT,
                "code": self.session_code,
            },
        )
        self._emit("log", "Sharing started; listening on TCP port %d" % config.PORT)
        return None

    def stop_sharing(self):
        if self.state != "listening":
            return
        self.state = "stopping"
        self._stop_event.set()
        try:
            self._close_listener(self.listener)
            with self._sessions_lock:
                sessions = list(self._sessions.values())
            joinable = list(self._threads)
            for session in sessions:
                if session.authenticated:
                    session.enqueue_control(
                        {"type": "DISCONNECT", "reason": "host_stopped"}
                    )
                joinable.extend(
                    t for t in (session.reader_thread, session.writer_thread) if t
                )
                try:
                    session.close()
                except Exception:
                    logger.exception("closing a Viewer session failed")
            for thread in joinable:
                if thread.is_alive():
                    thread.join(timeout=1.0)  # bounded waits only (section 11.3)
        finally:
            # Whatever happened in the teardown above, never leave input held and
            # always return to "stopped" (Start Sharing must work again, and a
            # second Stop Sharing must be a no-op, not a stuck "stopping" state).
            try:
                self.remote_input.release_all()  # never leave input held (section 9.5)
            except Exception:
                logger.exception("releasing held remote input failed")
            self.perm.reset()
            with self._sessions_lock:
                self._sessions.clear()
            self.session_code = None
            self.state = "stopped"
            self._emit("stopped", None)

    @staticmethod
    def _close_listener(listener):
        """Close the listening socket; shutdown() first so a thread blocked in
        accept() wakes on Linux (on Windows closesocket() alone does)."""
        if listener is None:
            return
        try:
            listener.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            listener.close()
        except OSError:
            pass

    # ---------------- GUI actions ----------------

    def approve_request(self):
        pending = self.perm.pending_id()
        if pending is None:
            return
        result = self.perm.approve(pending, is_connected=self._is_connected)
        session = self._sessions.get(pending)
        if result == "granted" and session is not None:
            self._emit("log", "Control granted to %s" % session.name)
            if not self._send(session, {"type": "CONTROL_GRANTED"}):
                return
        self._broadcast_status()

    def deny_request(self):
        pending = self.perm.reject()
        if pending is None:
            return
        session = self._sessions.get(pending)
        if session is not None:
            self._send(session, {"type": "CONTROL_DENIED", "reason": "host_rejected"})
        self._broadcast_status()

    def revoke_control(self):
        active = self.perm.clear_active()
        if active is None:
            return
        self.remote_input.release_all()
        session = self._sessions.get(active)
        if session is not None:
            self._send(session, {"type": "CONTROL_REVOKED", "reason": "host_revoked"})
        self._broadcast_status()

    def disconnect_viewer(self, session_id):
        """Host action for a Viewer that vanished silently (section 7.6 rule 4)."""
        with self._sessions_lock:
            session = self._sessions.get(session_id)
        if session is None:
            return
        self._send(session, {"type": "DISCONNECT", "reason": "host_stopped"})
        self._cleanup_session(session, "disconnected by Host")

    @property
    def frame_size(self):
        """(width, height) of the last captured frame, or None before the first one."""
        return self._last_frame_size

    # ---------------- dashboard telemetry (GUI thread; never the capture loop) -------

    def telemetry_set_interest(self, interval):
        """Ask every telemetry-capable Viewer to send its own machine data every
        `interval` seconds (0 = stop). Remembered for Viewers that join later."""
        interval = telemetry.clamp_interval(interval)
        if interval == self._tel_interest:
            return
        self._tel_interest = interval
        with self._sessions_lock:
            sessions = [s for s in self._sessions.values() if s.authenticated]
        for session in sessions:
            if config.TELEMETRY_FEATURE in session.features:
                session.outbox.put_control_soft(
                    protocol.encode_json_message(
                        {"type": "TELEMETRY_SUBSCRIBE", "interval": interval}
                    ),
                    config.TELEMETRY_SOFT_QUEUE_LIMIT,
                )

    def telemetry_peers(self):
        """One dict per authenticated Viewer for the dashboard controller."""
        with self._sessions_lock:
            sessions = [s for s in self._sessions.values() if s.authenticated]
        out = []
        for s in sessions:
            try:
                local_ip = s.sock.getsockname()[0]
            except OSError:
                local_ip = None
            out.append(
                {
                    "id": s.id,
                    "name": s.display,
                    "peer": "%s:%d" % s.addr[:2],
                    "peer_ip": s.addr[0],
                    "local_ip": local_ip,
                    "supported": config.TELEMETRY_FEATURE in s.features,
                    "sub_interval": s.tel_sub.interval,
                    "tel": s.peer_tel,
                }
            )
        return out

    def telemetry_push(self, build, now=None):
        """Send this Host's data to each subscribed Viewer whose interval has elapsed.
        build(viewer_id) returns the data dict for that Viewer. Best effort: a busy
        control queue skips the message; it never closes a session. Returns the count sent.
        """
        now = time.monotonic() if now is None else now
        with self._sessions_lock:
            sessions = [s for s in self._sessions.values() if s.authenticated]
        sent = 0
        for s in sessions:
            if config.TELEMETRY_FEATURE not in s.features:
                continue
            with s._tel_lock:
                if not s.tel_sub.due(now):
                    continue
                seq = s.tel_sub.mark_sent(now)
            data = build(s.id) if self.telemetry_share else {"withheld": True}
            message = telemetry.fit(telemetry.envelope("host", seq, data))
            try:
                payload = protocol.encode_json_message(message)
            except protocol.ProtocolError:
                continue
            if s.outbox.put_control_soft(payload, config.TELEMETRY_SOFT_QUEUE_LIMIT):
                sent += 1
        return sent

    def status_snapshot(self):
        with self._sessions_lock:
            sessions = [s for s in self._sessions.values() if s.authenticated]
        return self._status_dict(sessions), [s.name for s in sessions]

    def stats_snapshot(self):
        """Per-Viewer counters and total rates for the Host panel (sections 10.1, 25.3).

        Called from the capture worker only, so the rate window needs no lock.
        """
        with self._sessions_lock:
            sessions = [s for s in self._sessions.values() if s.authenticated]
        now = time.monotonic()
        rows = []
        frames = bytes_ = 0
        for session in sessions:
            rows.append(
                {
                    "id": session.id,
                    "name": session.display,
                    "peer": "%s:%d" % session.addr[:2],
                    "seconds": now - session.connected_at,
                    "frames": session.frames_sent,
                    "bytes": session.bytes_sent,
                    "skipped": session.frames_skipped,
                    "rtt_ms": session.rtt_ms,  # application PING/PONG
                    "tcp": tcpstats.read(session.sock),  # kernel counters or None
                }
            )
            frames += session.frames_sent
            bytes_ += session.bytes_sent
        mark_time, mark_frames, mark_bytes = self._stats_mark
        elapsed = now - mark_time
        # Viewers that leave lower the totals between two ticks; a rate of sent
        # data can never be negative, so the tick racing a disconnect reports 0.
        fps = max(0.0, (frames - mark_frames) / elapsed) if elapsed > 0 else 0.0
        kbps = (
            max(0.0, (bytes_ - mark_bytes) / elapsed / 1024.0) if elapsed > 0 else 0.0
        )
        self._stats_mark = (now, frames, bytes_)
        return {"viewers": rows, "fps": fps, "kbps": kbps}

    # ---------------- workers ----------------

    def _accept_loop(self, listener, stop_event):
        while not stop_event.is_set():
            try:
                sock, addr = listener.accept()
            except OSError as exc:
                if stop_event.is_set():
                    break
                # A transient accept error (the peer reset before accept on Windows,
                # a momentary fd shortage) must not end sharing for the whole session.
                logger.warning("accept failed: %s", exc)
                self._emit("log", "Connection attempt failed at accept: %s" % exc)
                time.sleep(0.05)
                continue
            try:
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)  # C10
            except OSError:
                pass
            # Reserve the viewer slot here, in this single thread, so the
            # two-viewer limit cannot be raced (section 3.2).
            with self._sessions_lock:
                if stop_event.is_set():
                    # stop_sharing() already snapshotted the session list; a
                    # session created now would never be closed by it.
                    try:
                        sock.close()
                    except OSError:
                        pass
                    break
                # Spec 5.8 step 5: the Viewer limit counts JOINED Viewers. This
                # accept-time cap only bounds sockets that are still waiting for JOIN.
                if len(self._sessions) >= config.MAX_VIEWERS + config.MAX_PENDING_JOINS:
                    denied = True
                else:
                    denied = False
                    session = ViewerSession(secrets.token_hex(4), sock, addr)
                    self._sessions[session.id] = session
            if denied:
                # Deny on a short-lived worker: the socket still holds the
                # client's unread JOIN, and closing with unread data makes
                # Windows send RST, which destroys the JOIN_DENIED we just sent.
                try:
                    threading.Thread(
                        target=self._deny_connection,
                        args=(sock, addr),
                        name="deny",
                        daemon=True,
                    ).start()
                except (OSError, RuntimeError) as exc:
                    # No thread available: close directly rather than leak the socket
                    # (the accept loop must keep running for everyone else).
                    logger.warning("could not start the denial worker: %r", exc)
                    try:
                        sock.close()
                    except OSError:
                        pass
                self._emit(
                    "log", "Connection from %s refused: viewer limit reached" % addr[0]
                )
                continue
            try:
                sock.settimeout(config.JOIN_TIMEOUT)  # C9: until JOIN_ACCEPT is sent
                session.reader_thread = threading.Thread(
                    target=self._reader_loop,
                    args=(session,),
                    name="reader-" + session.id,
                    daemon=True,
                )
                session.writer_thread = threading.Thread(
                    target=self._writer_loop,
                    args=(session,),
                    name="writer-" + session.id,
                    daemon=True,
                )
                # Writer first: the reader may deny the JOIN at once and close() waits on it.
                session.writer_thread.start()
                session.reader_thread.start()
                # JOIN_TIMEOUT is only a per-recv timeout: a peer that sends one byte every
                # few seconds would hold a pending slot for ever. This is a real deadline.
                session.join_timer = threading.Timer(
                    config.JOIN_TIMEOUT, self._join_expired, args=(session,)
                )
                session.join_timer.daemon = True
                session.join_timer.start()
            except (OSError, RuntimeError) as exc:
                # The peer reset before settimeout, or no thread could be started. The
                # slot was reserved above, so it must be given back, and the accept loop
                # (which is what lets any later Viewer in) must keep running.
                logger.warning(
                    "could not set up the connection from %s: %r", addr[0], exc
                )
                self._emit(
                    "log",
                    "Connection from %s dropped during setup: %s" % (addr[0], exc),
                )
                self._cleanup_session(session, "setup failed")
                continue
            self._emit("log", "Connection from %s:%s waiting for JOIN" % addr)

    def _join_expired(self, session):
        """The JOIN deadline passed. A Viewer that is already authenticated is left alone."""
        if session.authenticated:
            return
        self._emit(
            "log",
            "Connection from %s timed out without completing JOIN" % session.addr[0],
        )
        self._cleanup_session(session, "join deadline")

    def _deny_connection(self, sock, addr):
        """Send JOIN_DENIED and drain the client's bytes before closing, so the
        denial is not lost to a TCP reset (section 11.2)."""
        try:
            sock.sendall(
                protocol.encode_json_message(
                    {"type": "JOIN_DENIED", "reason": "viewer_limit_reached"}
                )
            )
            sock.shutdown(socket.SHUT_WR)
            sock.settimeout(2.0)
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline and sock.recv(4096):
                pass  # EOF, idle 2 s or 2 s total ends the drain
        except OSError:
            pass
        finally:
            try:
                sock.close()
            except OSError:
                pass

    def _writer_loop(self, session):
        """The only thread that writes to this Viewer's socket (section 7.4).
        Outbox.get() blocks without polling and returns control messages before the
        latest frame; None means the box is closed and drained, so the thread exits."""
        try:
            while True:
                item = session.outbox.get()
                if item is None:
                    return
                kind, data = item
                if kind == "control":
                    session.send_started = time.monotonic()
                    session.sock.sendall(data)
                    session.send_started = None
                else:
                    packet = protocol.encode_message(protocol.TYPE_JPEG, data)
                    session.send_started = time.monotonic()
                    session.sock.sendall(packet)
                    session.send_started = None
                    session.frames_sent += 1
                    session.bytes_sent += len(packet)
        except OSError as exc:
            logger.info("writer for %s ended: %r", session.display, exc)
        except protocol.ProtocolError as exc:
            logger.info("writer for %s ended: %r", session.display, exc)
        except Exception:
            logger.exception("writer for %s failed unexpectedly", session.display)
        finally:
            self._cleanup_session(session, "writer exited")

    def _reader_loop(self, session):
        try:
            if not self._handle_join(session):
                return
            while not session.stop_event.is_set():
                try:
                    mtype, payload = protocol.recv_message(
                        session.sock, protocol.VIEWER_TO_HOST
                    )
                except protocol.ConnectionClosed:
                    break
                except socket.timeout:
                    break
                if mtype != protocol.TYPE_JSON:
                    break  # cannot happen: recv_message rejects it
                try:
                    msg = protocol.decode_json_payload(payload)
                except (protocol.ProtocolError, RecursionError):
                    break  # unreadable (or absurdly nested) message; just close
                if not self._dispatch(session, msg):
                    break
        except (OSError, protocol.ProtocolError, protocol.ConnectionClosed) as exc:
            # ConnectionClosed is not an OSError; a Viewer that hangs up during the
            # JOIN phase (Test-NetConnection, a port probe, a closed laptop) is normal.
            logger.info("reader for %s ended: %r", session.display, exc)
        except Exception:
            # A bug in one Viewer's message handler must end only that session,
            # never the process; the cleanup below still runs.
            logger.exception("reader for %s failed unexpectedly", session.display)
        finally:
            session.close()
            self._cleanup_session(session, "reader exited")

    def _handle_join(self, session):
        """Run the JOIN exchange. Returns True once authenticated."""
        while not session.stop_event.is_set():
            try:
                mtype, payload = protocol.recv_message(
                    session.sock, protocol.VIEWER_TO_HOST
                )
            except socket.timeout:
                self._emit(
                    "log", "Connection from %s timed out without JOIN" % session.addr[0]
                )
                return False
            if mtype != protocol.TYPE_JSON:
                return False
            try:
                msg = protocol.decode_json_payload(payload)
            except (protocol.ProtocolError, RecursionError):
                return False  # RecursionError: absurdly nested JSON
            if msg.get("type") != "JOIN" or protocol.validate_message(
                msg, protocol.VIEWER_TO_HOST
            ):
                self._try_send_error(session, "unsupported_message")
                return False
            if msg["protocol_version"] != config.PROTOCOL_VERSION:
                self._send(
                    session, {"type": "JOIN_DENIED", "reason": "unsupported_version"}
                )
                return False
            name = msg["client_name"]
            if (
                not name
                or not name.isprintable()
                or len(name) > config.CLIENT_NAME_MAX_LENGTH
            ):
                self._send(session, {"type": "JOIN_DENIED", "reason": "invalid_name"})
                return False
            code = msg.get("session_code")
            expected = (
                self.session_code
            )  # read once: stop_sharing() may clear it meanwhile
            # compare_digest() raises TypeError on non-ASCII text, and "" would
            # match a stopped Host whose session_code is None, so validate first.
            if (
                not isinstance(code, str)
                or not code.isascii()
                or expected is None
                or not secrets.compare_digest(code, expected)
            ):
                session.bad_codes += 1
                self._send(
                    session, {"type": "JOIN_DENIED", "reason": "invalid_session_code"}
                )
                if session.bad_codes >= config.MAX_BAD_SESSION_CODES:
                    self._emit(
                        "log",
                        "%s closed after %d wrong session codes"
                        % (session.addr[0], session.bad_codes),
                    )
                    return False
                continue  # retry allowed while attempts remain
            # Spec 5.8 step 5, after the code check: take a Viewer slot atomically,
            # so two simultaneous JOINs cannot both get the last one.
            with self._sessions_lock:
                full = (
                    sum(1 for s in self._sessions.values() if s.admitted)
                    >= config.MAX_VIEWERS
                )
                if not full:
                    session.admitted = True
            if full:
                self._emit(
                    "log",
                    "Connection from %s refused: viewer limit reached"
                    % session.addr[0],
                )
                self._send(
                    session, {"type": "JOIN_DENIED", "reason": "viewer_limit_reached"}
                )
                return False
            # Authenticated.
            session.name = name
            offered = msg.get("features")
            if isinstance(offered, list):
                session.features = frozenset(
                    f for f in offered[:8] if isinstance(f, str)
                )
            session.sock.settimeout(None)  # C9: after JOIN_ACCEPT
            if self._last_frame_size is None:
                self._probe_frame()
            width, height = self._last_frame_size or (
                config.MAX_SCREEN_WIDTH,
                config.MAX_SCREEN_HEIGHT,
            )
            if not self._send(
                session,
                {
                    "type": "JOIN_ACCEPT",
                    "viewer_id": session.id,
                    "host_name": socket.gethostname(),
                    "screen_width": width,
                    "screen_height": height,
                    "fps": config.TARGET_FPS,
                    "features": [
                        config.TELEMETRY_FEATURE
                    ],  # extension: dashboard telemetry
                },
            ):
                return False
            if self._tel_interest and config.TELEMETRY_FEATURE in session.features:
                self._send(
                    session,
                    {"type": "TELEMETRY_SUBSCRIBE", "interval": self._tel_interest},
                )
            if self._last_frame is not None:
                session.outbox.put_latest(self._last_frame)  # no blank window (8.2)
            # Only now may the capture loop put frames into this session's slot,
            # so JOIN_ACCEPT is always the first message the Viewer receives.
            session.authenticated = True
            self._emit(
                "log",
                "Viewer '%s' connected from %s:%s"
                % (name, session.addr[0], session.addr[1]),
            )
            self._broadcast_status()
            return True
        return False

    def _dispatch(self, session, msg):
        """Handle one decoded Viewer message. Returns False to end the session."""
        mtype = msg.get("type")
        if mtype in ("TELEMETRY", "TELEMETRY_SUBSCRIBE"):
            # Optional dashboard data must never end a sharing session: a malformed or
            # unwanted telemetry message is ignored (and noted), unlike core messages.
            self._on_telemetry_message(session, msg)
            return True
        if protocol.validate_message(msg, protocol.VIEWER_TO_HOST) is not None:
            self._try_send_error(session, "unsupported_message")
            return False
        if mtype == "JOIN":  # second JOIN on an authenticated connection
            self._try_send_error(session, "unsupported_message")
            return False
        if mtype == "DISCONNECT":
            return False
        if mtype == "PONG":
            session.on_pong(msg["id"], time.monotonic())
            return True
        if mtype == "CONTROL_REQUEST":
            decision, reason = self.perm.request(session.id)
            if decision == "deny":
                return self._send(session, {"type": "CONTROL_DENIED", "reason": reason})
            self._broadcast_status()
            self._emit("control_request", session.name)
            return True
        if mtype == "CONTROL_RELEASE":
            if self.perm.release(session.id):
                self.remote_input.release_all()
                self._broadcast_status()
            elif self.perm.cancel_pending(session.id):
                self._emit("log", "%s cancelled the control request" % session.display)
                self._broadcast_status()  # Host Approve/Deny buttons disable
            return True
        if mtype in INPUT_TYPES:
            # Permission is re-checked for EVERY input event (rule 6.3 #8).
            # The callable is evaluated inside input_lock (see RemoteInput.handle),
            # so revoke_control() cannot interleave between check and injection.
            result = self.remote_input.handle(
                msg, lambda: self.perm.is_active(session.id)
            )
            if result == "rejected":
                # Well-formed message with bad values: answer invalid_input and keep
                # the session open (section 5.8).
                self._try_send_error(session, "invalid_input")
                return True
            if result == "failsafe":
                self._on_failsafe(session)
            return True
        return True

    def _on_telemetry_message(self, session, msg):
        if config.TELEMETRY_FEATURE not in session.features:
            return  # a Viewer that never announced the feature
        if protocol.validate_message(msg, protocol.VIEWER_TO_HOST) is not None:
            session.peer_tel.fail("malformed %s message" % msg.get("type"))
            return
        if msg["type"] == "TELEMETRY_SUBSCRIBE":
            with session._tel_lock:
                session.tel_sub.set(msg["interval"])
        else:
            self._on_viewer_telemetry(session, msg)

    def _on_viewer_telemetry(self, session, msg):
        """Keep the Viewer's own machine data for the dashboard. Only accepted when this
        Host asked for it, from a Viewer that announced the feature, and at most twice
        a second, so a misbehaving Viewer cannot make the reader thread busy."""
        now = time.monotonic()
        if not self._tel_interest or config.TELEMETRY_FEATURE not in session.features:
            return
        last = session.peer_tel.received_at
        if last is not None and now - last < 0.5:
            return
        try:
            parsed = telemetry.parse_message(msg)
            if parsed["role"] != "viewer":
                raise telemetry.TelemetryError("wrong role")
        except telemetry.TelemetryError as exc:
            session.peer_tel.fail(str(exc))
            return
        except (
            Exception
        ) as exc:  # telemetry is optional: whatever it does, never end the session
            session.peer_tel.fail("unexpected: %s" % type(exc).__name__)
            return
        session.peer_tel.interval = self._tel_interest
        session.peer_tel.update(parsed, now)

    def _capture_loop(self, stop_event):
        source = None
        failures = 0
        try:
            try:
                source = self._frame_factory()
            except Exception as exc:
                logger.exception("screen capture could not start")
                self._emit("warning", "Screen capture could not start: %s" % exc)
                return
            pacer = screen_capture.FramePacer(config.TARGET_FPS)
            while not stop_event.is_set():
                if not self._any_authenticated():
                    time.sleep(0.2)  # idle while nobody watches (6.1)
                    continue
                pacer.wait()
                self._send_pings()
                try:
                    result = source()
                except Exception:
                    logger.exception("screen capture failed")
                    failures += 1
                    if failures == 5:  # warn once, not on every retry
                        self._emit(
                            "warning",
                            "Screen capture keeps failing; Viewers receive no new frames",
                        )
                    if failures % config.CAPTURE_RECREATE_AFTER == 0:
                        # A long-running mss handle can stay broken on Windows (display
                        # change, GetDIBits failures); a fresh one often works again.
                        source = self._recreate_source(source)
                    time.sleep(0.5)
                    continue
                failures = 0
                if result is None:
                    continue
                data, size = result
                with self._frame_lock:
                    self._last_frame, self._last_frame_size = data, size
                with self._sessions_lock:
                    sessions = [s for s in self._sessions.values() if s.authenticated]
                for session in sessions:  # same bytes reused for every Viewer (4.1 #7)
                    if not session.stop_event.is_set():
                        session.outbox.put_latest(data)
                self._emit("stats", self.stats_snapshot())
        except Exception:
            logger.exception("capture worker crashed")
        finally:
            if source is not None and hasattr(source, "close"):
                source.close()

    def _recreate_source(self, old):
        """A new frame source after repeated failures; the old one is kept if the factory
        raises, so a transient error cannot leave the loop with no source at all."""
        try:
            new = self._frame_factory()
        except Exception:
            logger.exception(
                "could not recreate the screen capture source; keeping the old one"
            )
            return old
        if hasattr(old, "close"):
            try:
                old.close()
            except Exception:
                logger.debug("closing the old capture source failed", exc_info=True)
        logger.info("screen capture source recreated")
        return new

    # ---------------- helpers ----------------

    def _probe_frame(self):
        """One-shot capture so a first JOIN_ACCEPT can carry the real frame size.
        Returns None on success or an error string."""
        try:
            source = self._frame_factory()
            try:
                result = source()
            finally:
                if hasattr(source, "close"):
                    source.close()
            if result is not None:
                with self._frame_lock:
                    self._last_frame, self._last_frame_size = result
            return None
        except Exception as exc:
            logger.warning("initial frame probe failed", exc_info=True)
            return str(exc) or type(exc).__name__

    def _send_pings(self):
        now = time.monotonic()
        with self._sessions_lock:
            sessions = [s for s in self._sessions.values() if s.authenticated]
        for session in sessions:
            if session.send_stalled(now, config.SEND_STALL_TIMEOUT):
                if not session.reaping:  # once: this runs on every captured frame
                    session.reaping = True
                    # The writer is stuck inside sendall to a peer that stopped reading. TCP
                    # alone would keep this open for minutes, and the stuck writer also stops
                    # the PINGs, so close it here; the close wakes the blocked sendall.
                    self._emit(
                        "log",
                        "Viewer '%s' stopped reading for %.0f s; disconnecting"
                        % (session.display, config.SEND_STALL_TIMEOUT),
                    )
                    threading.Thread(
                        target=self._cleanup_session,
                        args=(session, "send stalled"),
                        name="reap-" + session.id,
                        daemon=True,
                    ).start()
                continue
            message = session.make_ping(now)
            if message is not None:
                self._send(session, message)

    def _any_authenticated(self):
        with self._sessions_lock:
            return any(s.authenticated for s in self._sessions.values())

    def _is_connected(self, viewer_id):
        # NOTE: called with the permission lock held (from perm.approve); the
        # lock order permission -> sessions must never be reversed elsewhere.
        with self._sessions_lock:
            session = self._sessions.get(viewer_id)
            return session is not None and session.alive

    def _send(self, session, message):
        """Queue a control message for this session's writer. A full or closed
        Outbox means the session is closed cleanly, never a silent drop (7.4)."""
        if session.enqueue_control(message):
            return True
        self._cleanup_session(session, "control queue full")
        return False

    def _try_send_error(self, session, reason):
        session.enqueue_control({"type": "ERROR", "reason": reason})

    def _on_failsafe(self, session):
        self.perm.clear_active()  # release_all() already ran in handle()
        self._send(session, {"type": "CONTROL_REVOKED", "reason": "failsafe"})
        self._broadcast_status()
        self._emit("warning", "PyAutoGUI fail-safe triggered - remote input revoked")

    def _status_dict(self, sessions):
        active = self.perm.active_id()
        pending = self.perm.pending_id()
        by_id = {s.id: s for s in sessions}
        return {
            "type": "STATUS",
            "viewer_count": len(sessions),
            "active_controller": by_id[active].name if active in by_id else None,
            "pending_requester": by_id[pending].name if pending in by_id else None,
        }

    def _broadcast_status(self):
        with self._sessions_lock:
            sessions = [s for s in self._sessions.values() if s.authenticated]
        status = self._status_dict(sessions)
        for session in sessions:
            self._send(session, status)
        self._emit("status", {"status": status, "viewers": [s.name for s in sessions]})

    def _cleanup_session(self, session, reason):
        if not session.mark_cleaned():
            return
        timer = session.join_timer
        if timer is not None:
            timer.cancel()
        session.close()
        with self._sessions_lock:
            self._sessions.pop(session.id, None)
        was_pending, was_active = self.perm.drop(session.id)
        if was_active:
            self.remote_input.release_all()  # held keys/buttons released (9.5)
        if session.authenticated:
            self._emit("log", "Viewer '%s' disconnected (%s)" % (session.name, reason))
            self._broadcast_status()  # S-2: a never-joined socket changes nothing
            if not self._any_authenticated():
                # The capture loop idles with no Viewer, so nobody else would clear
                # the Host table and totals.
                self._emit("stats", {"viewers": [], "fps": 0.0, "kbps": 0.0})

    def _emit(self, kind, data):
        self.events.put((kind, data))
