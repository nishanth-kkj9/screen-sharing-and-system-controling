"""Text and catalogue for the five-layer dashboard (pure, no Tk, unit-tested).

* LAYERS      - the five tabs: PDU name, what the tab can and cannot show.
* METRIC_INFO - the meaning of every metric id (shown in the tooltip and the export).
* value_text / status_text / freshness_text / table_cell - how values appear on screen.

A value the source could not supply is shown as a word ("N/A", "Not supported",
"Permission required", "Measuring...") with the reason, never as 0."""
from screenshare import telemetry as tm
from screenshare.transport_view import DASH, format_duration

# (key, tab title, PDU, what it shows, what it cannot show)
LAYERS = (
    ("application", "Application", "message (JSON / JPEG)",
     "The screen-sharing client-server protocol: sessions, frames, throughput, PING/PONG round trip.",
     "HTTP, FTP, e-mail, DNS, TELNET and SSH are not used by this application; each one needs its own demonstration."),
    ("transport", "Transport", "TCP segment / UDP datagram",
     "Kernel TCP evidence per connection (RTT, windows, retransmissions) and host-wide TCP/UDP counters.",
     "Congestion window is sender state kept by the operating system; it is not a field of ordinary packets."),
    ("network", "Network", "IP datagram",
     "IP addresses (with mask, network, class and type), gateway, MTU, routing table, ARP/neighbour cache and IPv4 / IPv6 counters of this computer.",
     "A route table does not prove that any dynamic routing protocol is running; routing algorithms are shown in a simulator."),
    ("datalink", "Data Link", "frame",
     "Interface identity, MAC address, link state and per-interface traffic, error and discard counters.",
     "Link-layer error checks and access methods are not adapter counters; frame headers need a packet capture."),
    ("physical", "Physical", "bits / signal",
     "Medium, adapter hardware, negotiated link rate and, on Wi-Fi, SSID, PHY type, signal quality and channel.",
     "No waveform, cable type, modulation or channel occupancy: Windows does not expose them."),
)
LAYER_ORDER = tuple(l[0] for l in LAYERS)
LAYER_TITLE = {l[0]: l[1] for l in LAYERS}

# The encapsulation strip (protocol layering). A teaching model, not telemetry.
ENCAPSULATION = ("Application message", "TCP segment", "IP datagram", "Data-link frame", "Bits on the medium")

SCOPE_TEXT = {
    "application": "this application's own work",
    "session": "this application's connection or session",
    "per_connection": "one TCP connection",
    "host_wide": "the whole computer (all programs)",
    "interface": "one network interface (all its traffic)",
    "wireless_link": "the Wi-Fi association (driver report)",
}

STATUS_TEXT = {
    tm.AVAILABLE: "", tm.PENDING: "Measuring...", tm.UNSUPPORTED: "Not supported",
    tm.PERMISSION: "Permission required", tm.UNAVAILABLE: "N/A", tm.DISCONNECTED: "Not connected",
    tm.ERROR: "Error",
}

LAYER_STATUS_TEXT = {"ok": "all values available", "partial": "some values unavailable",
                     "unavailable": "no values available", "error": "error"}

METRIC_INFO = {
    "app.state": "Whether the Host is sharing, or the state of the Viewer connection.",
    "app.port": "TCP port the Host listens on (fixed by the project).",
    "app.viewers": "Viewers that have completed JOIN.",
    "app.controller": "Which Viewer, if any, currently controls this PC, or has asked to.",
    "app.frames": "JPEG frames written to (Host) or read from (Viewer) the TCP connection.",
    "app.bytes": "Bytes of those JPEG messages including the 5-byte header.",
    "app.fps": "Frames per second moved over the connection (all Viewers together on the Host).",
    "app.kibs": "Frame data per second, in KiB (1024 bytes). Application payload, not link traffic.",
    "app.frame_size": "Pixel size of the captured (Host) or decoded (Viewer) frame.",
    "app.skipped": "Frames the Host replaced in a Viewer's latest-frame slot because the Viewer was too slow.",
    "app.rtt": "Highest PING/PONG round trip among Viewers. Includes the Viewer's processing time.",
    "app.host": "Address and port of the Host this Viewer is connected to.",
    "app.local": "This Viewer's own address and port on that connection.",
    "app.connected": "Time since the connection was established.",
    "app.bad_frames": "JPEG frames the Viewer could not decode and dropped.",
    "tcp.tracked": "Viewer sockets whose kernel TCP_INFO could be read.",
    "tcp.state": "TCP state machine state of this connection (RFC 9293).",
    "tcp.mss": "Largest TCP payload per segment negotiated for this connection.",
    "tcp.rtt": "Smoothed round-trip time estimated by the TCP stack from acknowledgements.",
    "tcp.min_rtt": "Smallest round-trip time seen on this connection.",
    "tcp.cwnd": "Congestion window: how much data the sender may have unacknowledged, chosen by congestion control.",
    "tcp.snd_wnd": "Send window: the receiver's advertised window (flow control).",
    "tcp.rcv_wnd": "Receive window this side advertises to the peer (flow control).",
    "tcp.rcv_buf": "Size of this side's receive buffer.",
    "tcp.in_flight": "Bytes sent but not yet acknowledged.",
    "tcp.retrans": "Bytes TCP had to send again (error control).",
    "tcp.fast_retrans": "Retransmissions triggered by duplicate ACKs instead of a timeout.",
    "tcp.dup_acks": "Duplicate acknowledgements received (a sign of loss or reordering).",
    "tcp.timeouts": "Times the retransmission timer expired.",
    "tcp.reordered": "Bytes that arrived out of order.",
    "tcp.syn_retrans": "SYN segments sent again while opening the connection.",
    "tcp.bytes_out": "Bytes this socket has sent (kernel counter, includes retransmissions only if the OS counts them).",
    "tcp.bytes_in": "Bytes this socket has received.",
    "tcp.conn_ms": "How long the kernel says this connection has existed.",
    "tcp.timestamps": "Whether the TCP timestamp option is in use on this connection.",
    "tcpw.curr_estab": "Connections currently in ESTABLISHED (or CLOSE_WAIT) state on this computer.",
    "tcpw.active_opens": "Connections this computer started (SYN sent).",
    "tcpw.passive_opens": "Connections this computer accepted.",
    "tcpw.attempt_fails": "Connection attempts that failed.",
    "tcpw.estab_resets": "Established connections that were reset.",
    "tcpw.in_segs": "TCP segments received, all programs.",
    "tcpw.out_segs": "TCP segments sent, all programs.",
    "tcpw.retrans_segs": "TCP segments retransmitted, all programs.",
    "tcpw.in_errs": "TCP segments received with errors (for example a bad checksum).",
    "tcpw.out_rsts": "TCP segments sent with the RST flag.",
    "udpw.in_datagrams": "UDP datagrams delivered to programs on this computer.",
    "udpw.out_datagrams": "UDP datagrams sent by programs on this computer.",
    "udpw.no_ports": "UDP datagrams received for a port nobody listens on.",
    "udpw.in_errors": "UDP datagrams received with errors.",
    "ip4.in_receives": "IPv4 datagrams received on all interfaces, including those later discarded.",
    "ip4.out_requests": "IPv4 datagrams that local programs asked to send.",
    "ip4.in_delivers": "IPv4 datagrams passed up to a transport protocol.",
    "ip4.forw_datagrams": "IPv4 datagrams forwarded to another host (routing). Normally 0 on a PC.",
    "ip4.in_hdr_errors": "Datagrams dropped for a bad IP header (version, checksum, length).",
    "ip4.in_addr_errors": "Datagrams dropped because the destination address was not valid for this computer.",
    "ip4.in_unknown_protos": "Datagrams for a protocol this computer does not support.",
    "ip4.in_discards": "Datagrams discarded although valid (for example no buffer space).",
    "ip4.out_discards": "Outgoing datagrams discarded although valid.",
    "ip4.out_no_routes": "Datagrams discarded because no route to the destination was found.",
    "ip4.reasm_oks": "Fragmented datagrams successfully put back together.",
    "ip4.reasm_fails": "Datagrams that could not be reassembled.",
    "ip4.frag_oks": "Datagrams successfully fragmented to fit an MTU.",
    "ip4.frag_fails": "Datagrams that needed fragmentation but could not be fragmented.",
    "ip4.default_ttl": "Time-to-live this computer puts in IPv4 datagrams it creates; every router on the path subtracts 1.",
    "ip4.forwarding": "Whether this computer forwards IPv4 datagrams between networks (acts as a router). Normally disabled on a PC.",
    "ip6.default_ttl": "Hop limit this computer puts in IPv6 datagrams it creates; every router on the path subtracts 1.",
    "ip6.forwarding": "Whether this computer forwards IPv6 datagrams between networks (acts as a router). Normally disabled on a PC.",
    "ip6.in_receives": "IPv6 datagrams received on all interfaces, including those later discarded.",
    "ip6.out_requests": "IPv6 datagrams that local programs asked to send.",
    "ip6.in_delivers": "IPv6 datagrams passed up to a transport protocol.",
    "ip6.forw_datagrams": "IPv6 datagrams forwarded to another host (routing). Normally 0 on a PC.",
    "ip6.in_hdr_errors": "IPv6 datagrams dropped for a bad header.",
    "ip6.in_addr_errors": "IPv6 datagrams dropped because the destination address was not valid for this computer.",
    "ip6.in_discards": "IPv6 datagrams discarded although valid (for example no buffer space).",
    "ip6.out_discards": "Outgoing IPv6 datagrams discarded although valid.",
    "ip6.out_no_routes": "IPv6 datagrams discarded because no route to the destination was found.",
    "ip6.frag_oks": "IPv6 datagrams this computer split into fragments (only the sending host fragments in IPv6).",
    "ip6.reasm_oks": "Fragmented IPv6 datagrams successfully put back together.",
    "net.gateway": "Next hop of the best default route (0.0.0.0/0): where non-local traffic is sent.",
    "net.local_ip": "Local IP address of the application's TCP connection.",
    "net.mtu": "Largest IP packet the interface sends without fragmentation.",
    "net.dhcp": "Whether DHCP is enabled on this interface. It does not prove the address came from DHCP.",
    "net.dns": "DNS servers configured on the interface.",
    "dl.adapter": "Network interface that carries the connection.",
    "dl.mac": "Link-layer (MAC) address of the interface.",
    "dl.state": "Operational status of the interface as reported by the driver.",
    "dl.mtu": "Maximum transmission unit reported by the adapter: the largest IP packet it sends without fragmentation.",
    "dl.rx_bytes": "Bytes received by this interface since it came up (all traffic).",
    "dl.tx_bytes": "Bytes sent by this interface since it came up (all traffic).",
    "dl.rx_packets": "Packets received by this interface (all traffic).",
    "dl.tx_packets": "Packets sent by this interface (all traffic).",
    "dl.rx_errors": "Received packets the driver counted as errors. Not a frame-check-sequence measurement.",
    "dl.tx_errors": "Packets that failed to transmit.",
    "app.role": "The Host listens and serves frames (server); each Viewer opens the connection (client).",
    "dl.rx_multicast": "Frames received addressed to a group of stations (multicast MAC address).",
    "dl.rx_broadcast": "Frames received addressed to every station on the link (broadcast MAC address).",
    "dl.tx_multicast": "Frames sent to a group of stations (multicast MAC address).",
    "dl.tx_broadcast": "Frames sent to every station on the link (broadcast MAC address).",
    "dl.rx_discards": "Received packets the driver dropped although they were error-free.",
    "dl.tx_discards": "Outgoing packets dropped although they were error-free.",
    "phy.adapter": "Adapter model as named by its driver.",
    "phy.medium": "Physical medium type reported by the driver (NdisPhysicalMedium).",
    "phy.kind": "Whether the adapter is real hardware or software (virtual, VPN, WSL, Hyper-V).",
    "phy.link": "Whether the driver reports a connected medium.",
    "phy.rx_rate": "Negotiated receive link rate. A capability of the link, not the throughput achieved.",
    "phy.tx_rate": "Negotiated transmit link rate. A capability of the link, not the throughput achieved.",
    "phy.duplex": "Whether the link can send and receive at the same time.",
    "phy.ssid": "Name of the Wi-Fi network this adapter is associated with.",
    "phy.wlan_state": "Native Wi-Fi interface state (connected, disconnected, ...).",
    "phy.phy": "Radio standard in use (802.11n, ac, ax, ...) as reported by the driver.",
    "phy.quality": "Driver's link quality, 0 to 100; 0 is about -100 dBm and 100 about -50 dBm.",
    "phy.channel": "Wi-Fi channel number.",
    "phy.rx_kbps": "Wi-Fi receive rate negotiated with the access point.",
    "phy.tx_kbps": "Wi-Fi transmit rate negotiated with the access point.",
}


def meaning(metric_id):
    if metric_id in METRIC_INFO:
        return METRIC_INFO[metric_id]
    if metric_id.endswith("_rate") and metric_id[:-5] in METRIC_INFO:
        return "Per-second rate computed from two samples of: " + METRIC_INFO[metric_id[:-5]]
    return ""


# ------------------------------------------------------------------ formatting

def _group(number):
    return "{:,}".format(number)


def fmt_bytes_value(value):
    if value < 1024:
        return "%d B" % value
    if value < 1024 * 1024:
        return "%.1f KiB" % (value / 1024.0)
    if value < 1024 ** 3:
        return "%.2f MiB" % (value / 1024.0 ** 2)
    return "%.2f GiB" % (value / 1024.0 ** 3)


def value_text(m):
    """(big_text, unit_text) for a metric card. Unavailable metrics show a status word."""
    if m["status"] != tm.AVAILABLE or m["value"] is None:
        return STATUS_TEXT.get(m["status"], "N/A") or "N/A", ""
    value, unit = m["value"], m["unit"]
    if isinstance(value, bool):
        return ("yes" if value else "no"), ""
    if isinstance(value, str):
        return value, unit if unit not in ("", "address", "address:port") else ""
    if unit == "TCP port":
        return str(value), "TCP port"            # a port number is an identifier: no thousands separator
    if unit == "bytes":
        return fmt_bytes_value(value), ""
    if unit == "bytes/s":
        return fmt_bytes_value(value), "/s"
    if unit == "s":
        return format_duration(value), ""
    if unit == "ms":
        if value >= 60000:                        # e.g. connection age: 440636 ms reads as 7:20
            return format_duration(value / 1000.0), ""
        return "%.2f" % value, "ms"
    if unit in ("Mbit/s", "KiB/s", "frames/s"):
        return "%.1f" % value, unit
    if unit.endswith("/s"):
        return "%.1f" % value, unit
    if isinstance(value, float):
        return "%.1f" % value, unit
    return _group(value), unit


def status_text(m):
    return STATUS_TEXT.get(m["status"], "")


def metric_tooltip(m):
    lines = [m["label"]]
    info = meaning(m["id"])
    if info:
        lines.append(info)
    lines.append("Unit: %s" % (m["unit"] or "-"))
    lines.append("Source: %s" % (m["source"] or "-"))
    lines.append("Scope: %s" % SCOPE_TEXT.get(m["scope"], m["scope"] or "-"))
    if m["status"] != tm.AVAILABLE:
        lines.append("Status: %s%s" % (m["status"], " - " + m["reason"] if m.get("reason") else ""))
    return "\n".join(lines)


def table_cell(value):
    if value is None:
        return DASH
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        return ("%.2f" % value).rstrip("0").rstrip(".")
    if isinstance(value, int):
        return _group(value) if abs(value) >= 10000 else str(value)
    return str(value)


def table_rows(tab):
    return [tuple(table_cell(c) for c in row) for row in tab["rows"]]


def freshness_text(state, age):
    """'Live - updated 1.2 s ago' etc. `state` is PeerTelemetry.freshness() or 'local'."""
    if state == "none":
        return "Waiting for first data"
    if state == "local":
        return "Live - this computer"
    ago = "%.0f s ago" % age if age is not None and age >= 10 else "%.1f s ago" % (age or 0.0)
    return ("Live - updated " if state == "live" else "Stale - last update ") + ago


def layer_summary(layer):
    """'12 of 14 values available, 2 tables' - counts single values and tables honestly."""
    total = len(layer["metrics"])
    tables = len(layer.get("tables") or {})
    tail = "%d table%s" % (tables, "" if tables == 1 else "s")
    if not total:
        return "%s, no single values" % tail if tables else "nothing to show"
    have = sum(1 for m in layer["metrics"] if m["status"] == tm.AVAILABLE)
    head = "%d of %d values available" % (have, total)
    return "%s, %s" % (head, tail) if tables else head


# Status chip of the remote computer: colour is never the only cue (shape + words as well).
REMOTE_SHAPES = {"live": "circle", "stale": "triangle", "disconnected": "square", "error": "diamond",
                 "withheld": "ring", "waiting": "ring", "unsupported": "ring"}


def remote_status(entry):
    """State-aware status of the remote computer: {'state', 'text', 'shape'}.
    Unlike freshness_text (age only) this never says 'Live' for a disconnected peer."""
    state, age = entry["state"], entry.get("age")
    ago = None if age is None else ("%.0f s" % age if age >= 10 else "%.1f s" % age)
    if state == "live":
        text = "Live - updated %s ago" % (ago or "0.0 s")
    elif state == "stale":
        text = "Stale - last update %s ago" % (ago or "?")
    elif state == "disconnected":
        text = "Disconnected - showing the last data received"
    elif state == "withheld":
        text = "Withheld - the other side is not sharing its machine details"
    elif state == "unsupported":
        text = "Not supported by the other side"
    elif state == "error":
        text = "Error - the other side's data could not be used"
    else:
        text = "Waiting for first data"
    return {"state": state, "text": text, "shape": REMOTE_SHAPES.get(state, "ring")}


def _is_loopback(ip):
    return bool(ip) and (str(ip).startswith("127.") or str(ip) == "::1")


def _metric_value(layer, metric_id):
    """Value of an AVAILABLE metric in a layer dict, else None."""
    for m in (layer or {}).get("metrics", ()):
        if m["id"] == metric_id:
            return m["value"] if m["status"] == tm.AVAILABLE else None
    return None


def connection_path(data):
    """Header text: which interface carries the connection, in words that are true for
    every case (an adapter, loopback, no connection yet, or an adapter not identified)."""
    iface = (data.get("meta") or {}).get("interface")
    if iface:
        return "Interface: %s" % iface
    ip = _metric_value((data.get("layers") or {}).get("network"), "net.local_ip")
    if _is_loopback(ip):
        return "Connection: this computer (loopback)"
    if ip:
        return "Interface: not identified"
    return "Interface: no connection yet"


SAME_COMPUTER_NOTE = ("Both sides of this connection are on the same computer (it uses a loopback address), "
                      "so the two panels read the same operating system and show nearly the same values. "
                      "Connect the Viewer from a second computer to compare two different machines.")


def same_computer_note(data):
    """Text when the application connection never leaves this computer, else None.
    Decided from the connection's real local address, not from computer names."""
    ip = _metric_value((data.get("layers") or {}).get("network"), "net.local_ip")
    return SAME_COMPUTER_NOTE if _is_loopback(ip) else None


def age_text(layer):
    """'; oldest reading 13 s old' for the layer summary line ('' when unknown)."""
    age = layer.get("age_s")
    return "" if age is None else "; oldest reading %.0f s old" % age


def export_text(title, data, freshness=None):
    """Plain-text evidence for one machine: every metric with value, unit, source,
    scope and status. Used by the Copy button so a viva answer can quote real numbers."""
    out = [title]
    meta = data.get("meta", {})
    out.append("Computer: %s   Platform: %s   Interface: %s" % (
        meta.get("computer", "?"), meta.get("platform", "?"), meta.get("interface") or "-"))
    if freshness:
        out.append(freshness)
    for key, title_, pdu, shows, cannot in LAYERS:
        layer = data["layers"].get(key)
        out.append("")
        out.append("== %s layer (PDU: %s) ==" % (title_, pdu))
        if layer is None:
            out.append("  no data")
            continue
        for m in layer["metrics"]:
            text, unit = value_text(m)
            line = "  %-38s %s %s" % (m["label"] + ":", text, unit)
            line = line.rstrip() + "   [%s; scope: %s; unit: %s" % (m["source"], m["scope"], m["unit"] or "-")
            if m["status"] != tm.AVAILABLE:
                line += "; status: %s" % m["status"] + (" - " + m["reason"] if m.get("reason") else "")
            out.append(line + "]")
        for name, tab in layer["tables"].items():
            out.append("  Table %s: %s" % (name, " | ".join(tab["columns"])))
            for row in table_rows(tab):
                out.append("    " + " | ".join(row))
        for note in layer["notes"]:
            out.append("  Note: " + note)
    return "\n".join(out)
