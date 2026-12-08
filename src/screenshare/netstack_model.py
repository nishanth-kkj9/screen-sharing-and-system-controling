"""Builds the five-layer snapshot of THIS machine (pure functions, no Tk, no I/O).

Inputs are real: `raw` comes from system_network.LocalCollector.latest(), `app` from the
Host's stats_snapshot() or the Viewer's own counters. A value that is not available is
reported with a status and a reason; nothing is defaulted to 0.

The result is the "data" part of a TELEMETRY message (telemetry.py documents the layout)
and is also what the local dashboard renders for the local machine, so the local and the
remote panel always show the same fields."""
import ipaddress
import socket

from screenshare import telemetry as tm
from screenshare.telemetry import AVAILABLE, PENDING, UNAVAILABLE, metric, unavailable

# scope words (netstack_view.SCOPE_TEXT explains each one to the user)
S_APP, S_SESSION, S_CONN, S_HOST, S_IFACE, S_WIRELESS = (
    "application", "session", "per_connection", "host_wide", "interface", "wireless_link")

SRC_TCPINFO = "TCP_INFO (WSAIoctl SIO_TCP_INFO)"
SRC_IPH = "IP Helper API"
SRC_NETADAPTER = "Get-NetAdapter / Get-NetAdapterStatistics"
SRC_NETTCPIP = "NetTCPIP cmdlets"
SRC_WLAN = "Native Wi-Fi API (WlanQueryInterface)"

_SKIP_ROUTE_PREFIXES = ("ff00::/8", "224.0.0.0/4", "255.255.255.255/32")
_MAX_ROWS = {"addresses": 24, "routes": 30, "neighbors": 20, "adapters": 16, "udp": 15, "tcp": 16}


# Standard UDP port numbers (IANA Service Name and Transport Protocol Port Number Registry).
# A name is only a hint from the port number: a program may use any port.
UDP_SERVICE_BY_PORT = {
    53: "DNS", 67: "DHCP server", 68: "DHCP client", 123: "NTP (time)", 137: "NetBIOS name service",
    138: "NetBIOS datagram service", 161: "SNMP", 500: "IKE (IPsec)", 546: "DHCPv6 client",
    547: "DHCPv6 server", 1900: "SSDP (UPnP discovery)", 5353: "mDNS", 5355: "LLMNR"}


def service_for_port(endpoint):
    """'address:port' -> standard service name for that port, or None when the port is not in the list
    (or the text has no valid port). Never guesses."""
    try:
        port = int(str(endpoint).rsplit(":", 1)[1])
    except (IndexError, ValueError):
        return None
    return UDP_SERVICE_BY_PORT.get(port)


def _pending_section():
    return {"state": PENDING, "reason": "first collection has not finished yet", "t": None, "data": None}


def _sec(raw, name):
    if not raw:
        return {"state": PENDING, "reason": "the local collector is not running", "t": None, "data": None}
    return raw["sections"].get(name) or _pending_section()


def _status_of(sec):
    state = sec["state"]
    if state == "ok":
        return AVAILABLE
    return state if state in tm.STATUSES else tm.ERROR


def _reason_of(sec):
    if sec["state"] == PENDING:
        return sec.get("reason") or "waiting for the first collection"
    return sec.get("reason") or sec["state"]


def _na(mid, label, unit, source, scope, sec):
    return unavailable(mid, label, unit, source, scope, _status_of(sec), _reason_of(sec))


def _age(raw, names, now):
    if not raw:
        return None
    times = [raw["sections"][n]["t"] for n in names
             if n in raw["sections"] and raw["sections"][n].get("t") is not None]
    return round(max(0.0, now - min(times)), 1) if times else None


# ------------------------------------------------------------------ interface selection

def is_loopback(ip):
    return bool(ip) and (ip.startswith("127.") or ip == "::1")


LOOPBACK_NOTE = ("The connection stays inside this computer (same IP at both ends), so the "
                 "physical adapter does not carry it. Adapter counters below belong to other traffic.")
LOOPBACK_SHORT = "loopback: no network adapter carries this connection"


def short_reason(note):
    """The one-line form of an adapter note for a metric card (the full text stays in the notes)."""
    return LOOPBACK_SHORT if note == LOOPBACK_NOTE else note


def select_adapter(raw, primary_ip, peer_ip, guess=False):
    """(adapter_dict | None, note) - the adapter that carries the app connection.

    Matched by the LOCAL IP address of the connection's socket (Host: the address a
    Viewer connected to; Viewer: the address its socket was bound to). A connection from
    this computer to itself never touches a physical adapter, and says so."""
    if not primary_ip:
        return None, "No connection yet, so no adapter is singled out; all adapters are listed."
    if is_loopback(primary_ip) or (peer_ip and primary_ip == peer_ip):
        return None, LOOPBACK_NOTE
    addresses = _sec(raw, "addresses")
    adapters = _sec(raw, "adapters")
    if addresses["state"] != "ok" or adapters["state"] != "ok":
        return None, "Adapter for %s not determined yet (address or adapter table unavailable)." % primary_ip
    index = next((a["index"] for a in addresses["data"] if a["ip"] == primary_ip), None)
    if index is None:
        return None, "No adapter owns the address %s." % primary_ip
    for ad in adapters["data"]:
        if ad["index"] == index:
            if guess:
                return ad, ("No Viewer is connected, so this is the interface the routing table would use for "
                            "LAN traffic (address %s)." % primary_ip)
            return ad, None
    return None, "Adapter index %s is not in the adapter table." % index


# ------------------------------------------------------------------ Application layer

def application_layer(role, app, now_age=None):
    m, tables, notes = [], {}, []
    if role == "host":
        viewers = app.get("viewers") or []
        sharing = bool(app.get("sharing"))
        m.append(metric("app.state", "Sharing state", "sharing" if sharing else "stopped", "",
                        "Host application", S_APP))
        m.append(metric("app.role", "Role in the client-server model", "server (Host)", "",
                        "Host application", S_APP))
        m.append(metric("app.port", "Listening port", app.get("port") if sharing else None, "TCP port",
                        "Host application", S_APP,
                        AVAILABLE if sharing else tm.DISCONNECTED, None if sharing else "not sharing"))
        m.append(metric("app.viewers", "Connected Viewers", app.get("viewer_total", len(viewers)), "count",
                        "Host sessions", S_APP))
        m.append(metric("app.controller", "Remote control", app.get("controller") or
                        ("requested by %s" % app["pending"] if app.get("pending") else "nobody"),
                        "", "Host permissions", S_APP))
        m.append(metric("app.frames", "Frames sent", sum(v["frames"] for v in viewers) if viewers else None,
                        "frames", "Host sessions", S_SESSION,
                        AVAILABLE if viewers else tm.DISCONNECTED, None if viewers else "no Viewer connected"))
        m.append(metric("app.bytes", "JPEG data sent", sum(v["bytes"] for v in viewers) if viewers else None,
                        "bytes", "Host sessions (header + payload)", S_SESSION,
                        AVAILABLE if viewers else tm.DISCONNECTED, None if viewers else "no Viewer connected"))
        m.append(metric("app.fps", "Frame send rate (all Viewers)", app.get("fps") if viewers else None,
                        "frames/s", "Host stats window", S_APP,
                        AVAILABLE if viewers else tm.DISCONNECTED, None if viewers else "no Viewer connected"))
        m.append(metric("app.kibs", "Frame data rate (all Viewers)", app.get("kbps") if viewers else None,
                        "KiB/s", "Host stats window", S_APP,
                        AVAILABLE if viewers else tm.DISCONNECTED, None if viewers else "no Viewer connected"))
        size = app.get("frame_size")
        m.append(metric("app.frame_size", "Frame size", "%d x %d" % tuple(size) if size else None, "px",
                        "Host capture", S_APP, AVAILABLE if size else tm.UNAVAILABLE,
                        None if size else "no frame has been captured yet"))
        m.append(metric("app.skipped", "Frames replaced before sending",
                        sum(v["skipped"] for v in viewers) if viewers else None, "frames",
                        "Host Outbox latest-frame slot", S_SESSION,
                        AVAILABLE if viewers else tm.DISCONNECTED, None if viewers else "no Viewer connected"))
        rtts = [v["rtt_ms"] for v in viewers if v.get("rtt_ms") is not None]
        m.append(metric("app.rtt", "Application RTT (highest)", max(rtts) if rtts else None, "ms",
                        "PING/PONG", S_SESSION, AVAILABLE if rtts else UNAVAILABLE,
                        None if rtts else "no Viewer has answered a PING yet"))
        rows = [[v["name"], v["peer"], int(v["seconds"]), v["frames"], v["bytes"], v["skipped"],
                 None if v.get("rtt_ms") is None else round(v["rtt_ms"], 2)] for v in viewers]
        tables["viewers"] = tm.table(
            ["Viewer", "Peer", "Connected (s)", "Frames", "Bytes", "Skipped", "App RTT (ms)"], rows)
        notes.append("The application protocol is this project's own JSON (type 1) + JPEG (type 2) "
                     "messages with a 5-byte '!BI' header over TCP port %s. It is not a web or "
                     "file-transfer protocol." % app.get("port", 5000))
    else:
        state = app.get("state") or "disconnected"
        connected = bool(app.get("connected"))
        reason = None if connected else "not connected to a Host"
        status = AVAILABLE if connected else tm.DISCONNECTED
        m.append(metric("app.state", "Viewer state", state.replace("_", " "), "", "Viewer application", S_APP))
        m.append(metric("app.role", "Role in the client-server model", "client (Viewer)", "",
                        "Viewer application", S_APP))
        m.append(metric("app.host", "Host endpoint", app.get("host") if connected else None, "address:port",
                        "Viewer socket", S_SESSION, status, reason))
        m.append(metric("app.local", "Local endpoint", app.get("local") if connected else None, "address:port",
                        "Viewer socket", S_SESSION, status, reason))
        m.append(metric("app.connected", "Connected for", app.get("seconds") if connected else None, "s",
                        "Viewer clock", S_SESSION, status, reason))
        m.append(metric("app.frames", "Frames received", app.get("frames") if connected else None, "frames",
                        "Viewer reader", S_SESSION, status, reason))
        m.append(metric("app.bytes", "JPEG data received", app.get("bytes") if connected else None, "bytes",
                        "Viewer reader (header + payload)", S_SESSION, status, reason))
        for mid, label, key, unit in (("app.fps", "Frame receive rate", "fps", "frames/s"),
                                      ("app.kibs", "Frame data rate", "kbps", "KiB/s")):
            value = app.get(key) if connected else None
            m.append(metric(mid, label, _r(value, 1), unit, "Viewer counters, two samples", S_APP,
                            status if not connected else (AVAILABLE if value is not None else PENDING),
                            reason if not connected else (None if value is not None else "needs two samples")))
        size = app.get("frame_size")
        m.append(metric("app.frame_size", "Frame size", "%d x %d" % tuple(size) if size else None, "px",
                        "decoded JPEG", S_APP, AVAILABLE if size else (status if not connected else UNAVAILABLE),
                        None if size else (reason or "no frame decoded yet")))
        m.append(metric("app.bad_frames", "Undecodable frames", app.get("bad_frames") if connected else None,
                        "frames", "Viewer reader", S_SESSION, status, reason))
        notes.append("Application RTT is measured by the Host with PING/PONG; it is shown in the "
                     "Host's panel. The Viewer does not invent its own copy of it.")
    return tm.layer(m, tables, notes, age_s=now_age)


# ------------------------------------------------------------------ Transport layer

TCP_ROW_COLUMNS = ["Connection", "State", "MSS", "TCP RTT (ms)", "Min RTT (ms)", "Cwnd (B)",
                   "Send wnd (B)", "Recv wnd (B)", "In flight (B)", "Retrans (B)", "Fast retrans",
                   "Dup ACKs", "Timeouts", "Reordered (B)", "Bytes out", "Bytes in"]


def _r(value, digits=2):
    return None if value is None else round(value, digits)


def tcp_row(label, tcp):
    from screenshare import tcpstats
    return [label, tcpstats.TCP_STATES.get(tcp.get("state")), tcp.get("mss"),
            _r(tcp.get("rtt_ms")), _r(tcp.get("min_rtt_ms")), tcp.get("cwnd"), tcp.get("snd_wnd"),
            tcp.get("rcv_wnd"), tcp.get("in_flight"),
            tcp.get("retrans") if tcp.get("retrans_unit") == "bytes" else None,
            tcp.get("fast_retrans"), tcp.get("dup_acks"), tcp.get("timeouts"), tcp.get("reordered"),
            tcp.get("bytes_out"), tcp.get("bytes_in")]


def _tcp_metrics(tcp, connected):
    """Per-connection metrics (Viewer role: its own socket)."""
    defs = [("tcp.state", "TCP state", None, ""), ("tcp.mss", "Maximum segment size", "mss", "bytes"),
            ("tcp.rtt", "TCP round-trip time", "rtt_ms", "ms"), ("tcp.min_rtt", "Minimum RTT", "min_rtt_ms", "ms"),
            ("tcp.cwnd", "Congestion window", "cwnd", "bytes"), ("tcp.snd_wnd", "Send window", "snd_wnd", "bytes"),
            ("tcp.rcv_wnd", "Receive window", "rcv_wnd", "bytes"), ("tcp.rcv_buf", "Receive buffer", "rcv_buf", "bytes"),
            ("tcp.in_flight", "Bytes in flight", "in_flight", "bytes"),
            ("tcp.retrans", "Retransmitted data", "retrans", "bytes"), ("tcp.fast_retrans", "Fast retransmits", "fast_retrans", "count"),
            ("tcp.dup_acks", "Duplicate ACKs received", "dup_acks", "count"),
            ("tcp.timeouts", "Timeout episodes", "timeouts", "count"), ("tcp.reordered", "Reordered data", "reordered", "bytes"),
            ("tcp.syn_retrans", "SYN retransmissions", "syn_retrans", "count"),
            ("tcp.bytes_out", "Socket bytes sent", "bytes_out", "bytes"), ("tcp.bytes_in", "Socket bytes received", "bytes_in", "bytes"),
            ("tcp.conn_ms", "Connection age", "conn_ms", "ms"), ("tcp.timestamps", "TCP timestamps option", "timestamps", "")]
    out = []
    if not connected:
        return [unavailable(i, l, u, SRC_TCPINFO, S_CONN, tm.DISCONNECTED, "not connected to a Host")
                for i, l, _k, u in defs]
    if tcp is None:
        return [unavailable(i, l, u, SRC_TCPINFO, S_CONN, tm.UNAVAILABLE,
                            "the kernel gave no TCP_INFO (Windows 10 1703+ is required)") for i, l, _k, u in defs]
    from screenshare import tcpstats
    for mid, label, key, unit in defs:
        if key is None:
            state = tcp.get("state")
            value = tcpstats.TCP_STATES.get(state)
        else:
            value = tcp.get(key)
        if key == "retrans" and tcp.get("retrans_unit") != "bytes":
            value = None
        if value is None:
            out.append(unavailable(mid, label, unit, SRC_TCPINFO, S_CONN, tm.UNSUPPORTED,
                                   "this operating system does not report it (development build, not Windows)"))
        else:
            out.append(metric(mid, label, value, unit, SRC_TCPINFO, S_CONN))
    return out


def _wide(prefix, family, sec, rates, defs, source, scope=S_HOST):
    """Host-wide counter metrics with an optional per-second rate each."""
    out = []
    fam_data = sec["data"].get(family) if sec["state"] == "ok" and sec["data"] else None
    for key, label, unit, rate_unit in defs:
        mid = "%s.%s" % (prefix, key)
        if fam_data is None or key not in fam_data:
            out.append(_na(mid, label, unit, source, scope, sec if sec["state"] != "ok"
                           else {"state": tm.UNSUPPORTED, "reason": "%s counters not reported" % family}))
            continue
        out.append(metric(mid, label, fam_data[key], unit, source, scope))
        if rate_unit:
            rate = (rates or {}).get((prefix_key(prefix), family), {}).get(key)
            out.append(metric(mid + "_rate", label + " per second", _r(rate), rate_unit, source + ", two samples",
                              scope, AVAILABLE if rate is not None else PENDING,
                              None if rate is not None else "needs two samples (or the counter was reset)"))
    return out


def prefix_key(prefix):
    return {"ip4": "ip", "ip6": "ip", "tcpw": "tcp_stats", "udpw": "udp_stats"}[prefix]


def transport_layer(role, app, raw, now):
    m, tables, notes = [], {}, []
    rates = raw["rates"] if raw else {}
    if role == "host":
        viewers = app.get("viewers") or []
        rows = [tcp_row("%s (%s)" % (v["name"], v["peer"]), v["tcp"]) for v in viewers if v.get("tcp")]
        tables["viewer_tcp"] = tm.table(TCP_ROW_COLUMNS, rows)
        m.append(metric("tcp.tracked", "Viewer TCP connections read", len(rows), "count", SRC_TCPINFO, S_CONN))
        if viewers and len(rows) < len(viewers):
            notes.append("TCP_INFO could not be read for %d of %d Viewer sockets." % (len(viewers) - len(rows), len(viewers)))
    else:
        m.extend(_tcp_metrics(app.get("tcp"), bool(app.get("connected"))))
    tcpw, udpw = _sec(raw, "tcp_stats"), _sec(raw, "udp_stats")
    m.extend(_wide("tcpw", "IPv4", tcpw, rates, [
        ("curr_estab", "Established TCP connections", "count", None),
        ("active_opens", "TCP active opens", "count", None), ("passive_opens", "TCP passive opens", "count", None),
        ("attempt_fails", "Failed connection attempts", "count", None), ("estab_resets", "Connections reset", "count", None),
        ("in_segs", "Segments received", "segments", "segments/s"), ("out_segs", "Segments sent", "segments", "segments/s"),
        ("retrans_segs", "Segments retransmitted", "segments", "segments/s"),
        ("in_errs", "Segments received with errors", "segments", None), ("out_rsts", "RST segments sent", "segments", None)],
        SRC_IPH + " GetTcpStatisticsEx"))
    m.extend(_wide("udpw", "IPv4", udpw, rates, [
        ("in_datagrams", "UDP datagrams received", "datagrams", "datagrams/s"),
        ("out_datagrams", "UDP datagrams sent", "datagrams", "datagrams/s"),
        ("no_ports", "UDP datagrams to a closed port", "datagrams", None),
        ("in_errors", "UDP receive errors", "datagrams", None)], SRC_IPH + " GetUdpStatisticsEx"))
    tcp_os = _sec(raw, "tcp")
    if tcp_os["state"] == "ok":
        tables["os_tcp"] = tm.table(["Local", "Remote", "State", "Process"],
                                    [[r["local"], r["remote"], r["state"], r["process"]]
                                     for r in tcp_os["data"][:_MAX_ROWS["tcp"]]])
    else:
        notes.append("OS table of connections on the application port: %s (%s)." % (tcp_os["state"], _reason_of(tcp_os)))
    udp_os = _sec(raw, "udp")
    if udp_os["state"] == "ok":
        rows = udp_os["data"]
        tables["udp_endpoints"] = tm.table(["Local endpoint", "Process", "Service (by port number)"],
                                           [[r["local"], r["process"], service_for_port(r["local"])]
                                            for r in rows[:_MAX_ROWS["udp"]]])
        notes.append("The service name is a hint taken from the standard port number (IANA list); a program "
                     "can use any port, and an empty cell means the port is not in the short list used here.")
        if len(rows) > _MAX_ROWS["udp"]:
            notes.append("UDP endpoints: showing %d of %d." % (_MAX_ROWS["udp"], len(rows)))
    notes.append("Host-wide TCP/UDP counters cover every program on this computer, not only this application. "
                 "Only IPv4 totals are shown. This project itself uses TCP only; UDP counters are shown for completeness.")
    notes.append("The slow-start threshold (ssthresh) is not shown: Windows does not report it through the "
                 "interface this program reads (TCP_INFO_v0), so only the congestion window itself is shown.")
    return tm.layer(m, tables, notes, age_s=_age(raw, ("tcp_stats", "udp_stats", "tcp"), now))


# ------------------------------------------------------------------ Network layer

def _route_metric_total(route):
    """Route metric + interface metric. A missing part is UNKNOWN, not 0: such a
    route sorts last and its table cell shows a dash instead of a number."""
    rm, im = route.get("route_metric"), route.get("if_metric")
    if rm is None or im is None:
        return None
    return rm + im


def _route_metric_rank(route):
    """Sort key for the route tables: known metrics first, unknown ones last."""
    total = _route_metric_total(route)
    return float("inf") if total is None else float(total)


def _default_gateway(routes, family):
    best = None
    for r in routes:
        if r["family"] == family and r["prefix"] in ("0.0.0.0/0", "::/0") and r["next_hop"] not in (None, "0.0.0.0", "::"):
            metric_total = _route_metric_rank(r)
            if best is None or metric_total < best[0]:
                best = (metric_total, r["next_hop"])
    return best[1] if best else None


def _prefix_len(prefix):
    try:
        return int(prefix.split("/")[1])
    except (AttributeError, IndexError, ValueError):
        return 0


def describe_address(ip, prefix, family):
    """(subnet mask, network, class, type) worked out from an address and its prefix length.

    These are DERIVED values (standard rules applied to real input), not readings. Anything that
    cannot be worked out is None; nothing is guessed. IPv6 has no mask or class."""
    none = (None, None, None, None)
    try:
        addr = ipaddress.ip_address(str(ip).split("%")[0])
        length = int(prefix)
        net = ipaddress.ip_interface("%s/%d" % (addr, length)).network
    except (ValueError, TypeError):
        return none
    if addr.version == 4:
        first = int(str(addr).split(".")[0])
        cls = "A" if first < 128 else "B" if first < 192 else "C" if first < 224 else "D" if first < 240 else "E"
        mask = str(net.netmask)
    else:
        cls, mask = None, None
    if addr.is_loopback:
        kind = "loopback"
    elif addr.is_link_local:
        kind = "link-local"
    elif addr.is_multicast:
        kind = "multicast"
    elif addr.is_unspecified:
        kind = "unspecified"
    elif addr.version == 6 and addr in ipaddress.ip_network("fc00::/7"):
        kind = "private (unique local)"
    elif addr.is_private:
        kind = "private"
    elif addr.is_global:
        kind = "public"
    else:
        kind = "special use"
    return mask, str(net), cls, kind


def _ip_config_metrics(prefix, label_ttl, family, sec, source):
    """Default TTL / hop limit and the forwarding switch, from the same IP statistics read."""
    data = sec["data"].get(family) if sec["state"] == "ok" and sec["data"] else None
    if not data:
        return []
    out = []
    if data.get("default_ttl") is not None:
        out.append(metric("%s.default_ttl" % prefix, label_ttl, data["default_ttl"], "hops", source, S_HOST))
    forwarding = {1: "enabled", 2: "disabled"}.get(data.get("forwarding"))
    if forwarding is not None:
        out.append(metric("%s.forwarding" % prefix, "%s forwarding" % family, forwarding, "", source, S_HOST))
    return out


_IP6_DEFS = [
    ("in_receives", "IPv6 datagrams received", "datagrams", "datagrams/s"),
    ("out_requests", "IPv6 datagrams sent (requests)", "datagrams", "datagrams/s"),
    ("in_delivers", "IPv6 datagrams delivered upward", "datagrams", None),
    ("forw_datagrams", "IPv6 datagrams forwarded", "datagrams", None),
    ("in_hdr_errors", "IPv6 received with header errors", "datagrams", None),
    ("in_addr_errors", "IPv6 received with address errors", "datagrams", None),
    ("in_discards", "IPv6 received but discarded", "datagrams", None),
    ("out_discards", "IPv6 outgoing discarded", "datagrams", None),
    ("out_no_routes", "IPv6 discarded: no route", "datagrams", None),
    ("frag_oks", "IPv6 datagrams fragmented", "datagrams", None),
    ("reasm_oks", "IPv6 datagrams reassembled", "datagrams", None)]


def network_layer(raw, adapter, adapter_note, primary_ip, now, primary_is_guess=False):
    m, tables, notes = [], {}, []
    rates = raw["rates"] if raw else {}
    ipsec = _sec(raw, "ip")
    m.extend(_wide("ip4", "IPv4", ipsec, rates, [
        ("in_receives", "IPv4 datagrams received", "datagrams", "datagrams/s"),
        ("out_requests", "IPv4 datagrams sent (requests)", "datagrams", "datagrams/s"),
        ("in_delivers", "IPv4 datagrams delivered upward", "datagrams", None),
        ("forw_datagrams", "IPv4 datagrams forwarded", "datagrams", None),
        ("in_hdr_errors", "Received with header errors", "datagrams", None),
        ("in_addr_errors", "Received with address errors", "datagrams", None),
        ("in_unknown_protos", "Unknown protocol", "datagrams", None),
        ("in_discards", "Received but discarded", "datagrams", None),
        ("out_discards", "Outgoing discarded", "datagrams", None),
        ("out_no_routes", "Discarded: no route", "datagrams", None),
        ("reasm_oks", "Datagrams reassembled", "datagrams", None), ("reasm_fails", "Reassembly failures", "datagrams", None),
        ("frag_oks", "Datagrams fragmented", "datagrams", None), ("frag_fails", "Fragmentation failures", "datagrams", None)],
        SRC_IPH + " GetIpStatisticsEx"))
    m.extend(_ip_config_metrics("ip4", "Default time to live (IPv4)", "IPv4", ipsec, SRC_IPH + " GetIpStatisticsEx"))
    has_v6 = ipsec["state"] == "ok" and bool(ipsec["data"]) and "IPv6" in ipsec["data"]
    if has_v6:
        m.extend(_wide("ip6", "IPv6", ipsec, rates, _IP6_DEFS, SRC_IPH + " GetIpStatisticsEx (IPv6)"))
        m.extend(_ip_config_metrics("ip6", "Default hop limit (IPv6)", "IPv6", ipsec,
                                    SRC_IPH + " GetIpStatisticsEx (IPv6)"))
    elif ipsec["state"] == "ok":
        notes.append("IPv6 counters: this computer did not report any (the IPv6 stack may be disabled).")
    # interface-specific configuration
    addresses, ipif, routes = _sec(raw, "addresses"), _sec(raw, "ipif"), _sec(raw, "routes")
    dns = _sec(raw, "dns")
    gw4 = _default_gateway(routes["data"], "IPv4") if routes["state"] == "ok" else None
    m.append(metric("net.gateway", "Default gateway (IPv4)", gw4, "address", SRC_NETTCPIP + " Get-NetRoute", S_HOST,
                    AVAILABLE if gw4 else (_status_of(routes) if routes["state"] != "ok" else UNAVAILABLE),
                    None if gw4 else (_reason_of(routes) if routes["state"] != "ok" else "no default IPv4 route")))
    if primary_ip:
        if primary_is_guess:
            m.append(metric("net.local_ip", "This computer's LAN address (guess)", primary_ip, "address",
                            "outbound-route lookup, not a connection", S_HOST, AVAILABLE,
                            "no Viewer is connected, so this is a guess, not a connection's address"))
        else:
            m.append(metric("net.local_ip", "Connection's local IP", primary_ip, "address", "connection socket", S_CONN))
    if adapter is not None and ipif["state"] == "ok":
        row = next((i for i in ipif["data"] if i["index"] == adapter["index"] and i["family"] == "IPv4"), None)
        m.append(metric("net.mtu", "Interface MTU (IPv4)", row["mtu"] if row else None, "bytes",
                        SRC_NETTCPIP + " Get-NetIPInterface", S_IFACE, AVAILABLE if row and row["mtu"] else UNAVAILABLE,
                        None if row and row["mtu"] else "interface not listed"))
        m.append(metric("net.dhcp", "DHCP on this interface", (row or {}).get("dhcp"), "",
                        SRC_NETTCPIP + " Get-NetIPInterface", S_IFACE,
                        AVAILABLE if row and row.get("dhcp") else UNAVAILABLE, None if row and row.get("dhcp") else "unknown"))
        srv = next((d["servers"] for d in dns["data"] if d["index"] == adapter["index"] and d["family"] == "IPv4"),
                   None) if dns["state"] == "ok" else None
        m.append(metric("net.dns", "DNS servers (IPv4)", ", ".join(srv) if srv else None, "address",
                        SRC_NETTCPIP + " Get-DnsClientServerAddress", S_IFACE,
                        AVAILABLE if srv else UNAVAILABLE, None if srv else "none configured on this interface"))
    elif adapter is None:
        m.append(unavailable("net.mtu", "Interface MTU (IPv4)", "bytes", SRC_NETTCPIP, S_IFACE,
                             tm.DISCONNECTED if not primary_ip else tm.UNAVAILABLE,
                             short_reason(adapter_note) or "interface unknown"))
    if addresses["state"] == "ok":
        rows = sorted(addresses["data"], key=lambda a: (0 if a["ip"] == primary_ip else 1, a["family"], a["alias"] or ""))
        shown = rows[:_MAX_ROWS["addresses"]]
        tables["addresses"] = tm.table(
            ["Interface", "Address", "Prefix", "Subnet mask", "Network", "Class", "Type", "Family", "State",
             "Used by app"],
            [[a["alias"], a["ip"], a["prefix"], *describe_address(a["ip"], a["prefix"], a["family"]),
              a["family"], a["state"], "yes" if a["ip"] == primary_ip else ""] for a in shown])
        notes.append("Subnet mask, network, class and type are worked out from each address and its prefix length; "
                     "the system does not report them. Address classes belong to the older classful scheme: "
                     "today networks are described by the prefix length.")
    else:
        notes.append("IP addresses: %s (%s)." % (addresses["state"], _reason_of(addresses)))
    if routes["state"] == "ok":
        shown = [r for r in routes["data"] if r["prefix"] not in _SKIP_ROUTE_PREFIXES]
        shown.sort(key=lambda r: (_prefix_len(r["prefix"]) != 0, r["family"], _route_metric_rank(r)))
        tables["routes"] = tm.table(["Destination", "Next hop", "If", "Metric", "Installed by", "Family"],
                                    [[r["prefix"], r["next_hop"], r["index"], _route_metric_total(r),
                                      r["protocol"], r["family"]] for r in shown[:_MAX_ROWS["routes"]]])
        if len(shown) > _MAX_ROWS["routes"]:
            notes.append("Routing table: showing %d of %d routes (default routes first)." % (_MAX_ROWS["routes"], len(shown)))
    else:
        notes.append("Routing table: %s (%s)." % (routes["state"], _reason_of(routes)))
    neigh = _sec(raw, "neighbors")
    if neigh["state"] == "ok":
        rows = [n for n in neigh["data"] if n["mac"] and not n["mac"].lower().startswith(("01-00-5e", "33-33", "ff-ff", "01:00:5e", "33:33", "ff:ff"))]
        tables["neighbors"] = tm.table(["IP address", "Link-layer address", "State", "If"],
                                       [[n["ip"], n["mac"], n["state"], n["index"]] for n in rows[:_MAX_ROWS["neighbors"]]])
    if adapter_note:
        notes.append(adapter_note)
    notes.append("A route table shows what the operating system uses. It does not prove that any dynamic "
                 "routing protocol is running; the 'Installed by' column says how each route got there. "
                 "Routing algorithms are shown in a network simulator.")
    notes.append("IP counters are 32-bit and cover the whole computer (all programs).")
    return tm.layer(m, tables, notes, age_s=_age(raw, ("ip", "addresses", "routes"), now))


# ------------------------------------------------------------------ Data Link layer

def _adapter_counter_metrics(adapter, rates):
    src = SRC_NETADAPTER
    c = adapter.get("counters")
    scope = S_IFACE
    if not c:
        reason = adapter.get("counters_error") or "no counters for this adapter"
        return [unavailable("dl." + k, l, u, src, scope, tm.UNAVAILABLE, reason) for k, l, u in (
            ("rx_bytes", "Bytes received", "bytes"), ("tx_bytes", "Bytes sent", "bytes"),
            ("rx_packets", "Packets received", "packets"), ("tx_packets", "Packets sent", "packets"),
            ("rx_errors", "Receive errors", "packets"), ("tx_errors", "Transmit errors", "packets"),
            ("rx_discards", "Receive discards", "packets"), ("tx_discards", "Transmit discards", "packets"))]
    rate = rates.get(("if", adapter["key"]), {})
    out = []
    for key, label, unit, rate_key, rate_label, rate_unit in (
            ("rx_bytes", "Bytes received", "bytes", "rx_bytes", "Receive rate", "bytes/s"),
            ("tx_bytes", "Bytes sent", "bytes", "tx_bytes", "Send rate", "bytes/s"),
            ("rx_packets", "Packets received", "packets", "rx_packets", "Packets received per second", "packets/s"),
            ("tx_packets", "Packets sent", "packets", "tx_packets", "Packets sent per second", "packets/s"),
            ("rx_errors", "Receive errors", "packets", None, None, None),
            ("tx_errors", "Transmit errors", "packets", None, None, None),
            ("rx_discards", "Receive discards", "packets", None, None, None),
            ("tx_discards", "Transmit discards", "packets", None, None, None),
            ("rx_multicast", "Multicast packets received", "packets", None, None, None),
            ("rx_broadcast", "Broadcast packets received", "packets", None, None, None),
            ("tx_multicast", "Multicast packets sent", "packets", None, None, None),
            ("tx_broadcast", "Broadcast packets sent", "packets", None, None, None)):
        value = c.get(key)
        if value is None:
            out.append(unavailable("dl." + key, label, unit, src, scope, tm.UNSUPPORTED, "the driver does not report it"))
        else:
            out.append(metric("dl." + key, label + " (cumulative)", value, unit, src, scope))
        if rate_key:
            r = rate.get(rate_key)
            out.append(metric("dl." + key + "_rate", rate_label, _r(r, 1), rate_unit, src + ", two samples", scope,
                              AVAILABLE if r is not None else PENDING,
                              None if r is not None else "needs two samples (or the counter was reset)"))
    return out


def datalink_layer(raw, adapter, adapter_note, now, connected=False):
    m, tables, notes = [], {}, []
    rates = raw["rates"] if raw else {}
    adapters = _sec(raw, "adapters")
    if adapters["state"] != "ok":
        m.append(_na("dl.adapter", "Adapter", "", SRC_NETADAPTER, S_IFACE, adapters))
        notes.append("Adapter table: %s (%s)." % (adapters["state"], _reason_of(adapters)))
    elif adapter is not None:
        m.append(metric("dl.adapter", "Interface", adapter["name"], "", SRC_NETADAPTER, S_IFACE))
        m.append(metric("dl.mac", "MAC address", adapter["mac"], "", SRC_NETADAPTER, S_IFACE,
                        AVAILABLE if adapter["mac"] else UNAVAILABLE, None if adapter["mac"] else "not reported"))
        m.append(metric("dl.state", "Link state", adapter["status"], "", SRC_NETADAPTER, S_IFACE,
                        AVAILABLE if adapter["status"] else UNAVAILABLE, None if adapter["status"] else "not reported"))
        m.append(metric("dl.mtu", "Adapter MTU", adapter["mtu"], "bytes", SRC_NETADAPTER, S_IFACE,
                        AVAILABLE if adapter["mtu"] else UNAVAILABLE, None if adapter["mtu"] else "not reported"))
        m.extend(_adapter_counter_metrics(adapter, rates))
    else:
        m.append(unavailable("dl.adapter", "Interface carrying the connection", "", SRC_NETADAPTER, S_IFACE,
                             tm.UNAVAILABLE if connected else tm.DISCONNECTED,
                             short_reason(adapter_note) or "no connection"))
    if adapters["state"] == "ok":
        rows = []
        for ad in adapters["data"][:_MAX_ROWS["adapters"]]:
            c = ad.get("counters") or {}
            rate = rates.get(("if", ad["key"]), {})
            rows.append([ad["name"], ad["medium"], ad["status"], ad["mac"], c.get("rx_bytes"), c.get("tx_bytes"),
                         c.get("rx_errors"), c.get("rx_discards"), c.get("tx_errors"), c.get("tx_discards"),
                         _r(rate.get("rx_bytes"), 0), _r(rate.get("tx_bytes"), 0)])
        tables["adapters"] = tm.table(
            ["Interface", "Medium", "State", "MAC", "Bytes in", "Bytes out", "In errors", "In discards",
             "Out errors", "Out discards", "In bytes/s", "Out bytes/s"], rows)
    neigh = _sec(raw, "neighbors")
    if neigh["state"] == "ok":
        notes.append("IP-to-MAC mapping (ARP / neighbour cache) is listed on the Network tab.")
    if adapter_note:
        notes.append(adapter_note)
    notes.append("Adapter counters count ALL traffic of that interface (including other programs), not only this "
                 "application. They are not a measurement of any link-layer error check or access method: error and "
                 "discard counters are driver totals, and the frame check sequence is usually removed before software "
                 "sees a frame.")
    notes.append("Frame headers (source/destination MAC, EtherType) need a packet capture (Wireshark, Pktmon); "
                 "802.11 management frames need monitor mode. Frame checks, sliding windows and framing are not part of this application.")
    return tm.layer(m, tables, notes, age_s=_age(raw, ("adapters",), now))


# ------------------------------------------------------------------ Physical layer

def _match_wlan(wlan_rows, adapter):
    if adapter is not None:
        for w in wlan_rows:
            if w.get("description") == adapter["description"]:
                return w
    return wlan_rows[0] if len(wlan_rows) == 1 and adapter is None else None


def _mbps(bps):
    return None if not bps else round(bps / 1e6, 1)


def physical_layer(raw, adapter, adapter_note, now, connected=False):
    m, tables, notes = [], {}, []
    adapters, wlan = _sec(raw, "adapters"), _sec(raw, "wlan")
    if adapters["state"] != "ok":
        m.append(_na("phy.medium", "Medium", "", SRC_NETADAPTER, S_IFACE, adapters))
    elif adapter is None:
        m.append(unavailable("phy.medium", "Medium of the connection's interface", "", SRC_NETADAPTER, S_IFACE,
                             tm.UNAVAILABLE if connected else tm.DISCONNECTED,
                             short_reason(adapter_note) or "no connection"))
    else:
        m.append(metric("phy.adapter", "Adapter hardware", adapter["description"], "", SRC_NETADAPTER, S_IFACE))
        m.append(metric("phy.medium", "Medium", adapter["medium"], "", SRC_NETADAPTER + " (NdisPhysicalMedium)", S_IFACE))
        kind = ("software / virtual" if adapter.get("virtual") else "physical hardware"
                if adapter.get("hardware") else None)
        m.append(metric("phy.kind", "Adapter kind", kind, "", SRC_NETADAPTER, S_IFACE,
                        AVAILABLE if kind else UNAVAILABLE, None if kind else "not reported"))
        m.append(metric("phy.link", "Media connection", adapter.get("media_state") or adapter.get("status"), "",
                        SRC_NETADAPTER, S_IFACE, AVAILABLE if (adapter.get("media_state") or adapter.get("status")) else UNAVAILABLE,
                        None))
        rx, tx = _mbps(adapter.get("link_rx_bps")), _mbps(adapter.get("link_tx_bps"))
        m.append(metric("phy.rx_rate", "Receive link rate", rx, "Mbit/s", SRC_NETADAPTER + " (negotiated rate)", S_IFACE,
                        AVAILABLE if rx else UNAVAILABLE, None if rx else "no link rate reported (disconnected or unsupported)"))
        m.append(metric("phy.tx_rate", "Transmit link rate", tx, "Mbit/s", SRC_NETADAPTER + " (negotiated rate)", S_IFACE,
                        AVAILABLE if tx else UNAVAILABLE, None if tx else "no link rate reported (disconnected or unsupported)"))
        duplex = adapter.get("full_duplex")
        m.append(metric("phy.duplex", "Duplex", None if duplex is None else ("full" if duplex else "half"), "",
                        SRC_NETADAPTER, S_IFACE, AVAILABLE if duplex is not None else UNAVAILABLE,
                        None if duplex is not None else "not reported"))
    wireless_selected = adapter is not None and "802.11" in (adapter.get("medium") or "")
    show_wlan = wireless_selected or adapter is None
    if adapter is not None and not wireless_selected:
        m.append(unavailable("phy.ssid", "Wi-Fi network (SSID)", "", SRC_WLAN, S_WIRELESS, tm.UNSUPPORTED,
                             "the interface in use is not wireless"))
    elif wlan["state"] == "ok":
        w = _match_wlan(wlan["data"], adapter)
        if w is None and wireless_selected:
            m.append(unavailable("phy.ssid", "Wi-Fi network", "", SRC_WLAN, S_WIRELESS, tm.UNAVAILABLE,
                                 "this adapter is not listed by the Native Wi-Fi API"))
        elif w is not None and w.get("ssid") is not None:
            quality = w.get("signal_quality")
            m.append(metric("phy.ssid", "Wi-Fi network (SSID)", w["ssid"], "", SRC_WLAN, S_WIRELESS))
            m.append(metric("phy.wlan_state", "Wi-Fi interface state", w["state"], "", SRC_WLAN, S_WIRELESS))
            m.append(metric("phy.phy", "Radio PHY type", w["phy"], "", SRC_WLAN, S_WIRELESS))
            m.append(metric("phy.quality", "Signal quality", quality, "%", SRC_WLAN + " (driver figure)", S_WIRELESS,
                            AVAILABLE if quality is not None else UNAVAILABLE, None if quality is not None else "not reported"))
            m.append(metric("phy.channel", "Channel number", w.get("channel"), "", SRC_WLAN + " (channel_number)", S_WIRELESS,
                            AVAILABLE if w.get("channel") is not None else UNAVAILABLE,
                            None if w.get("channel") is not None else "driver did not report a channel"))
            for key, label in (("rx_kbps", "Radio receive rate"), ("tx_kbps", "Radio transmit rate")):
                v = w.get(key)
                m.append(metric("phy." + key, label, round(v / 1000.0, 1) if v else None, "Mbit/s",
                                SRC_WLAN + " (negotiated rate)", S_WIRELESS, AVAILABLE if v else UNAVAILABLE,
                                None if v else "not reported"))
        elif w is not None:
            m.append(unavailable("phy.ssid", "Wi-Fi network (SSID)", "", SRC_WLAN, S_WIRELESS, tm.DISCONNECTED,
                                 "Wi-Fi interface is %s" % w.get("state", "not connected")))
        elif show_wlan and adapter is None:
            m.append(unavailable("phy.ssid", "Wi-Fi network (SSID)", "", SRC_WLAN, S_WIRELESS, tm.DISCONNECTED,
                                 "interface unknown, so no Wi-Fi interface is singled out"))
    else:
        m.append(_na("phy.ssid", "Wi-Fi network (SSID)", "", SRC_WLAN, S_WIRELESS, wlan))
    if adapters["state"] == "ok":
        tables["media"] = tm.table(
            ["Interface", "Medium", "Kind", "State", "Receive rate (Mbit/s)", "Transmit rate (Mbit/s)", "Duplex"],
            [[a["name"], a["medium"], "virtual" if a.get("virtual") else "hardware" if a.get("hardware") else None,
              a.get("media_state") or a.get("status"), _mbps(a.get("link_rx_bps")), _mbps(a.get("link_tx_bps")),
              None if a.get("full_duplex") is None else "full" if a["full_duplex"] else "half"]
             for a in adapters["data"][:_MAX_ROWS["adapters"]]])
    if adapter_note:
        notes.append(adapter_note)
    notes.append("A link rate is what the adapter negotiated, not throughput. Signal quality is a driver report, not a "
                 "waveform measurement. Cable category, fibre type, modulation, symbol rate and channel occupancy are "
                 "not exposed by Windows and are never shown.")
    return tm.layer(m, tables, notes, age_s=_age(raw, ("adapters", "wlan"), now))


# ------------------------------------------------------------------ whole snapshot

def build_snapshot(role, raw, app, now, primary_ip=None, peer_ip=None, interval=None, computer=None,
                   primary_is_guess=False):
    """The 'data' of one TELEMETRY message for this machine."""
    adapter, note = select_adapter(raw, primary_ip, peer_ip, primary_is_guess)
    layers = {
        "application": application_layer(role, app),
        "transport": transport_layer(role, app, raw, now),
        "network": network_layer(raw, adapter, note, primary_ip, now, primary_is_guess),
        "datalink": datalink_layer(raw, adapter, note, now, bool(peer_ip)),
        "physical": physical_layer(raw, adapter, note, now, bool(peer_ip)),
    }
    meta = {"computer": computer or _hostname(), "role": role,
            "platform": raw["platform"] if raw else "unknown",
            "interface": adapter["name"] if adapter else None,
            "collector_running": bool(raw and raw.get("running"))}
    if interval:
        meta["interval"] = interval
    return {"meta": meta, "layers": layers}


def _hostname():
    try:
        return socket.gethostname()
    except OSError:
        return "unknown"
