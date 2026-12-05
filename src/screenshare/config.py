"""Constants and limits (architecture section 15). No mutable session state lives here."""
import os
import secrets

# Wire constants are defined ONLY in protocol.py (section 15); imported, never redefined.
from screenshare.protocol import HEADER, TYPE_JSON, TYPE_JPEG, MAX_JSON_BYTES, MAX_JPEG_BYTES  # noqa: F401

HOST = "0.0.0.0"
PORT = 5000
MAX_VIEWERS = 2
MAX_PENDING_JOINS = 4              # sockets allowed to wait for JOIN beyond the admitted Viewers
PROTOCOL_VERSION = 1

# Image pipeline.
MAX_SCREEN_WIDTH = 1280
MAX_SCREEN_HEIGHT = 720
TARGET_FPS = 5
JPEG_QUALITY = 65

# Sessions and queues.
MAX_BAD_SESSION_CODES = 3          # per TCP connection
MAX_CONTROL_QUEUE_ITEMS = 128      # messages per connection
JOIN_TIMEOUT = 10.0                # seconds until JOIN_ACCEPT is sent (section 0.3 C9)
PING_INTERVAL = 1.0                # Host -> Viewer PING period (extension, docs/EXTENSIONS.md)
SEND_STALL_TIMEOUT = 30.0          # one send blocked this long: the peer stopped reading, disconnect it
CAPTURE_RECREATE_AFTER = 3         # consecutive capture failures before the frame source is recreated
PING_TIMEOUT = 5.0                 # an unanswered PING is forgotten after this long

# Five-layer dashboard telemetry (extension, docs/EXTENSIONS.md). Both sides send only
# their OWN machine's data, and only after the peer asked for it with TELEMETRY_SUBSCRIBE.
TELEMETRY_FEATURE = "telemetry"    # announced in JOIN (Viewer) and JOIN_ACCEPT (Host) "features"
TELEMETRY_VERSION = 1              # bump on an incompatible change of the data layout
TELEMETRY_MIN_INTERVAL = 1         # seconds; 0 in a TELEMETRY_SUBSCRIBE means "stop"
TELEMETRY_MAX_INTERVAL = 10
TELEMETRY_DEFAULT_INTERVAL = 2
TELEMETRY_MAX_BYTES = 40 * 1024    # encoded data, well under MAX_JSON_BYTES (64 KiB)
TELEMETRY_SOFT_QUEUE_LIMIT = 16    # skip a telemetry send when this many control messages wait
# Local collector (system_network.py): base periods in seconds. The collector slows
# itself down when a PowerShell batch takes long, so it can never hog the CPU.
COLLECT_LINK_PERIOD = 5.0          # adapter status/counters, TCP table for the app port
COLLECT_CONFIG_PERIOD = 30.0       # addresses, routes, neighbours, DNS, UDP endpoints
COLLECT_API_PERIOD = 5.0           # IP Helper counters, Native Wi-Fi
COLLECT_POWERSHELL_TIMEOUT = 12.0  # hard limit for one PowerShell batch

SESSION_CODE_LENGTH = 8
SESSION_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CLIENT_NAME_MAX_LENGTH = 32

# Test-only demonstration setting (sections 15 and 25.3). 0 = off in normal use.
# Above 0, the Viewer's reader sleeps this many milliseconds after each frame, so
# the flow-control demonstration can be shown with the application itself.
try:
    DEMO_SLOW_VIEWER_MS = max(0, int(os.environ.get("SCREENSHARE_SLOW_VIEWER_MS", "0")))
except ValueError:
    DEMO_SLOW_VIEWER_MS = 0        # a malformed setting must not stop the app


def generate_session_code():
    """New temporary code for each sharing session (architecture sections 12 and 15)."""
    return "".join(secrets.choice(SESSION_CODE_ALPHABET) for _ in range(SESSION_CODE_LENGTH))
