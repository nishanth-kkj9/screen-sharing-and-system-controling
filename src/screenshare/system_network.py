"""Read-only collection of THIS machine's network facts for the five-layer dashboard.

Nothing here is simulated: every value comes from Windows (PowerShell NetAdapter and
NetTCPIP cmdlets, IP Helper APIs through ctypes, the Native Wi-Fi API) or, for
development only, from Linux /proc and /sys. A source that is missing, refused or too
slow produces a section with state "unsupported", "permission_denied" or "unavailable"
and a reason; it never produces a guessed number.

Threading: LocalCollector runs ONE background thread, only while at least one holder has
called acquire() (the open dashboard, or a peer that subscribed to telemetry). It never
runs from a Tk callback, the screen-capture loop or a socket thread. Every external call
has a hard time limit, and a slow batch makes the collector wait longer before the next
one, so monitoring cannot compete with screen sharing for the CPU.

Windows-only code paths cannot be executed on a development machine without Windows; they
are covered by tests that feed them recorded-shape text, and are marked in docs/ as
needing a run on a real Windows laptop."""
import base64
import ctypes
import json
import os
import socket
import subprocess
import sys
import threading
import time

from screenshare import config
from screenshare import telemetry as tm

# ------------------------------------------------------------------ helpers


def _aslist(value):
    """PowerShell's ConvertTo-Json writes a one-element list as a bare object."""
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _num(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError:
            return None
    return None


def _text(value):
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def section(state, data=None, reason=None, now=None):
    """One collected group of facts. state is a telemetry status word or 'ok'."""
    return {"state": state, "reason": reason, "t": now, "data": data}


def state_from_error(text):
    """Map an error message from a source to a dashboard state word."""
    low = (text or "").lower()
    if "denied" in low or "unauthorized" in low or "elevat" in low or "administrator" in low:
        return tm.PERMISSION
    if "not recognized" in low or "not supported" in low or "no such file" in low \
            or "cannot find" in low or "invalid class" in low:
        return tm.UNSUPPORTED
    return tm.ERROR


class RateTracker:
    """Turns cumulative counters into per-second rates: (now - before) / elapsed.

    The first sample of a key has no rate (None). A counter that goes DOWN (adapter
    reset, 32-bit wrap, interface replaced) resets the baseline and gives None for that
    sample instead of a bogus negative or huge number. Keys are per interface, so
    virtual, loopback and physical adapters are never merged."""

    def __init__(self):
        self._last = {}

    def update(self, key, counters, now):
        previous = self._last.get(key)
        self._last[key] = (now, dict(counters))
        rates = {name: None for name in counters}
        if previous is None:
            return rates
        t0, before = previous
        elapsed = now - t0
        if elapsed <= 0:
            return rates
        for name, value in counters.items():
            old = before.get(name)
            if isinstance(value, (int, float)) and isinstance(old, (int, float)) and value >= old:
                rates[name] = (value - old) / elapsed
        return rates

    def forget_missing(self, live_keys):
        for key in [k for k in self._last if k not in live_keys]:
            del self._last[key]


# ------------------------------------------------------------------ PowerShell

_PS_PRELUDE = "$ErrorActionPreference='Stop';$ProgressPreference='SilentlyContinue';" \
              "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;$r=@{};$e=@{};"
_PS_EPILOGUE = "$r['errors']=$e;$r | ConvertTo-Json -Compress -Depth 5"


def _ps_block(name, body):
    return "try{$r['%s']=@(%s)}catch{$e['%s']=$_.Exception.Message};" % (name, body, name)


def link_script(port):
    """Fast batch: adapter identity/status/speed, adapter counters, and the TCP
    connections that use the application port (an OS cross-check of the sockets)."""
    port = int(port)
    return _PS_PRELUDE + "$p=%d;" % port + \
        _ps_block("adapters",
                  "Get-NetAdapter | Select-Object Name,InterfaceDescription,InterfaceIndex,"
                  "InterfaceGuid,MacAddress,LinkSpeed,ReceiveLinkSpeed,TransmitLinkSpeed,"
                  "HardwareInterface,Virtual,MtuSize,FullDuplex,"
                  "@{n='Medium';e={[string]$_.NdisPhysicalMedium}},"
                  "@{n='Status';e={[string]$_.Status}},"
                  "@{n='MediaState';e={[string]$_.MediaConnectionState}}") + \
        _ps_block("counters",
                  "Get-NetAdapterStatistics | Select-Object Name,InterfaceDescription,"
                  "ReceivedBytes,SentBytes,ReceivedUnicastPackets,SentUnicastPackets,"
                  "ReceivedMulticastPackets,ReceivedBroadcastPackets,SentMulticastPackets,"
                  "SentBroadcastPackets,ReceivedDiscardedPackets,ReceivedPacketErrors,"
                  "OutboundDiscardedPackets,OutboundPacketErrors") + \
        _ps_block("tcp",
                  "Get-NetTCPConnection | Where-Object {$_.LocalPort -eq $p -or $_.RemotePort -eq $p} "
                  "| Select-Object LocalAddress,LocalPort,RemoteAddress,RemotePort,OwningProcess,"
                  "@{n='State';e={[string]$_.State}},"
                  "@{n='Process';e={(Get-Process -Id $_.OwningProcess -ErrorAction SilentlyContinue).ProcessName}}") + \
        _PS_EPILOGUE


def config_script():
    """Slow batch: IP configuration, interface settings, routes, neighbours, DNS, UDP."""
    return _PS_PRELUDE + \
        _ps_block("addresses",
                  "Get-NetIPAddress | Select-Object IPAddress,InterfaceIndex,InterfaceAlias,PrefixLength,"
                  "@{n='Family';e={[string]$_.AddressFamily}},@{n='State';e={[string]$_.AddressState}}") + \
        _ps_block("ipif",
                  "Get-NetIPInterface | Select-Object InterfaceIndex,InterfaceAlias,NlMtu,InterfaceMetric,"
                  "@{n='Family';e={[string]$_.AddressFamily}},@{n='Dhcp';e={[string]$_.Dhcp}},"
                  "@{n='Forwarding';e={[string]$_.Forwarding}},@{n='Connection';e={[string]$_.ConnectionState}}") + \
        _ps_block("routes",
                  "Get-NetRoute | Select-Object DestinationPrefix,NextHop,InterfaceIndex,RouteMetric,"
                  "InterfaceMetric,@{n='Family';e={[string]$_.AddressFamily}},"
                  "@{n='Protocol';e={[string]$_.Protocol}}") + \
        _ps_block("neighbors",
                  "Get-NetNeighbor | Select-Object IPAddress,LinkLayerAddress,InterfaceIndex,"
                  "@{n='Family';e={[string]$_.AddressFamily}},@{n='State';e={[string]$_.State}}") + \
        _ps_block("dns",
                  "Get-DnsClientServerAddress | Select-Object InterfaceIndex,InterfaceAlias,"
                  "@{n='Family';e={[string]$_.AddressFamily}},ServerAddresses") + \
        _ps_block("udp",
                  "Get-NetUDPEndpoint | Select-Object LocalAddress,LocalPort,OwningProcess,"
                  "@{n='Process';e={(Get-Process -Id $_.OwningProcess -ErrorAction SilentlyContinue).ProcessName}}") + \
        _PS_EPILOGUE


def encode_command(script):
    """-EncodedCommand takes base64 of the UTF-16LE script (documented by Microsoft)."""
    return base64.b64encode(script.encode("utf-16-le")).decode("ascii")


def powershell_path(environ=None, isfile=os.path.isfile):
    """The full path of the built-in Windows PowerShell, else the bare name.

    CreateProcess searches the application's own directory and the current directory
    before System32, so a bare "powershell.exe" could start a planted copy. The fixed
    System32 path is used when it exists; the bare name stays the fallback (and is what
    non-Windows machines get, where the collector reports 'PowerShell not found')."""
    env = os.environ if environ is None else environ
    root = env.get("SystemRoot") or env.get("SYSTEMROOT")
    if root:
        candidate = os.path.join(root, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
        if isfile(candidate):
            return candidate
    return "powershell.exe"


class PowerShellRunner:
    """Runs one PowerShell batch with a hard time limit and no console window.
    run() returns (json_dict_or_None, error_text_or_None). kill() stops a running one."""

    def __init__(self, exe=None):
        self.exe = exe or powershell_path()
        self._proc = None
        self._lock = threading.Lock()

    def run(self, script, timeout):
        args = [self.exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                "-EncodedCommand", encode_command(script)]
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, creationflags=flags)
        except FileNotFoundError:
            return None, "no such file: %s (PowerShell not found)" % self.exe
        except OSError as exc:
            return None, "cannot start PowerShell: %s" % exc
        with self._lock:
            self._proc = proc
        try:
            out, err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            try:
                proc.communicate(timeout=2)
            except Exception:
                pass
            return None, "PowerShell did not finish within %d s" % timeout
        finally:
            with self._lock:
                self._proc = None
        return parse_ps_output(out, err, proc.returncode)

    def kill(self):
        with self._lock:
            proc = self._proc
        if proc is not None:
            try:
                proc.kill()
            except OSError:
                pass


def parse_ps_output(out, err, returncode):
    """(json_dict, None) or (None, reason). Tolerates a UTF-8 BOM and extra text lines."""
    text = out.decode("utf-8", "replace") if isinstance(out, (bytes, bytearray)) else (out or "")
    text = text.lstrip("﻿").strip()
    start, end = text.find("{"), text.rfind("}")
    if start >= 0 and end > start:
        try:
            data = json.loads(text[start:end + 1])
            if isinstance(data, dict):
                return data, None
        except ValueError:
            pass
    detail = err.decode("utf-8", "replace") if isinstance(err, (bytes, bytearray)) else (err or "")
    detail = " ".join(detail.split())[:200] or "PowerShell returned no JSON (exit %s)" % returncode
    return None, detail


# ------------------------------------------------------------------ Windows parsers

_WLAN_TEXT = "wireless LAN (802.11)"
# NDIS_PHYSICAL_MEDIUM. The NAMES are documented by Microsoft (OID_GEN_PHYSICAL_MEDIUM); the
# numbers follow the documented order of the enumeration (Unspecified = 0 ... Other = 19).
_NDIS_MEDIUM = {0: "unspecified (software)", 1: _WLAN_TEXT, 2: "cable modem", 3: "phone line", 4: "power line",
                5: "DSL", 6: "Fibre Channel", 7: "IEEE 1394", 8: "wireless WAN (mobile broadband)",
                9: _WLAN_TEXT, 10: "Bluetooth", 11: "InfiniBand", 12: "WiMax", 13: "UWB",
                14: "Ethernet (802.3)", 15: "Token Ring (802.5)", 16: "IrDA", 17: "wired WAN",
                18: "wired connection-oriented WAN", 19: "other"}


def medium_text(raw_medium, description=None, virtual=None):
    """Human text for NdisPhysicalMedium. Modern Wi-Fi drivers report Native802_11 (9);
    older ones WirelessLan (1); wired Ethernet is 802_3 (14); 0 is usually a software
    adapter. Works on the number or on the enum name, whichever PowerShell returns."""
    value = _text(raw_medium)
    if value is None:
        return "unknown"
    low = value.lower()
    if low.isdigit():
        return _NDIS_MEDIUM.get(int(low), "NDIS medium %d" % int(low))
    if "native802_11" in low or "wirelesslan" in low or "802.11" in low:
        return _WLAN_TEXT
    if "wirelesswan" in low:
        return _NDIS_MEDIUM[8]
    if "802.3" in low or "802_3" in low:
        return _NDIS_MEDIUM[14]
    if "unspecified" in low:
        return _NDIS_MEDIUM[0]
    return value


def _bps(value):
    number = _num(value)
    return number if number and number > 0 else None


def parse_link(result):
    """Windows link batch -> {"adapters": section, "tcp": section}. `result` is the
    parsed JSON dict from PowerShell (or None with the failure in `error`)."""
    errors = result.get("errors") if isinstance(result.get("errors"), dict) else {}
    out = {}
    counters_by_key = {}
    for row in _aslist(result.get("counters")):
        if isinstance(row, dict):
            counters_by_key[_text(row.get("InterfaceDescription")) or _text(row.get("Name"))] = row
    errors = {k: v for k, v in errors.items() if v}       # an empty message is no error
    if "adapters" in errors:
        out["adapters"] = section(state_from_error(errors["adapters"]), reason=errors["adapters"])
    else:
        adapters = []
        for row in _aslist(result.get("adapters")):
            if not isinstance(row, dict):
                continue
            desc = _text(row.get("InterfaceDescription")) or _text(row.get("Name")) or "?"
            counters = counters_by_key.get(desc) or counters_by_key.get(_text(row.get("Name"))) or {}
            parts_rx = [_num(counters.get(k)) for k in
                        ("ReceivedUnicastPackets", "ReceivedMulticastPackets", "ReceivedBroadcastPackets")]
            parts_tx = [_num(counters.get(k)) for k in
                        ("SentUnicastPackets", "SentMulticastPackets", "SentBroadcastPackets")]
            adapters.append({
                "key": desc, "name": _text(row.get("Name")) or desc, "description": desc,
                "index": _num(row.get("InterfaceIndex")), "guid": _text(row.get("InterfaceGuid")),
                "mac": _text(row.get("MacAddress")), "status": _text(row.get("Status")),
                "media_state": _text(row.get("MediaState")),
                "medium": medium_text(row.get("Medium"), desc, row.get("Virtual")),
                "virtual": row.get("Virtual") if isinstance(row.get("Virtual"), bool) else None,
                "hardware": row.get("HardwareInterface") if isinstance(row.get("HardwareInterface"), bool) else None,
                "mtu": _num(row.get("MtuSize")), "full_duplex": row.get("FullDuplex")
                if isinstance(row.get("FullDuplex"), bool) else None,
                "link_rx_bps": _bps(row.get("ReceiveLinkSpeed")),
                "link_tx_bps": _bps(row.get("TransmitLinkSpeed")),
                "link_speed_text": _text(row.get("LinkSpeed")),
                "counters": {
                    "rx_bytes": _num(counters.get("ReceivedBytes")),
                    "tx_bytes": _num(counters.get("SentBytes")),
                    "rx_packets": sum(parts_rx) if all(p is not None for p in parts_rx) else None,
                    "tx_packets": sum(parts_tx) if all(p is not None for p in parts_tx) else None,
                    "rx_discards": _num(counters.get("ReceivedDiscardedPackets")),
                    "rx_errors": _num(counters.get("ReceivedPacketErrors")),
                    "tx_discards": _num(counters.get("OutboundDiscardedPackets")),
                    "tx_errors": _num(counters.get("OutboundPacketErrors")),
                    "rx_multicast": _num(counters.get("ReceivedMulticastPackets")),
                    "rx_broadcast": _num(counters.get("ReceivedBroadcastPackets")),
                    "tx_multicast": _num(counters.get("SentMulticastPackets")),
                    "tx_broadcast": _num(counters.get("SentBroadcastPackets")),
                } if counters else None,
                "counters_error": errors.get("counters") if not counters else None,
            })
        out["adapters"] = section("ok", adapters)
    if "tcp" in errors:
        out["tcp"] = section(state_from_error(errors["tcp"]), reason=errors["tcp"])
    else:
        rows = []
        for row in _aslist(result.get("tcp")):
            if isinstance(row, dict):
                rows.append({"local": "%s:%s" % (row.get("LocalAddress"), row.get("LocalPort")),
                             "remote": "%s:%s" % (row.get("RemoteAddress"), row.get("RemotePort"))
                             if _num(row.get("RemotePort")) else "-",
                             "state": _text(row.get("State")) or "?",
                             "process": _text(row.get("Process")) or
                             ("pid %s" % row.get("OwningProcess") if row.get("OwningProcess") is not None else "?")})
        out["tcp"] = section("ok", rows)
    return out


def parse_config(result):
    """Windows config batch -> sections addresses, ipif, routes, neighbors, dns, udp."""
    errors = result.get("errors") if isinstance(result.get("errors"), dict) else {}
    errors = {k: v for k, v in errors.items() if v}
    out = {}

    def rows_of(name, build):
        if name in errors:
            out[name] = section(state_from_error(errors[name]), reason=errors[name])
            return
        rows = []
        for row in _aslist(result.get(name)):
            if isinstance(row, dict):
                item = build(row)
                if item is not None:
                    rows.append(item)
        out[name] = section("ok", rows)

    def family(row):
        text = (_text(row.get("Family")) or "").lower()
        return "IPv6" if ("6" in text or "inet6" in text or text == "23") else "IPv4"

    rows_of("addresses", lambda r: {
        "ip": _text(r.get("IPAddress")), "index": _num(r.get("InterfaceIndex")),
        "alias": _text(r.get("InterfaceAlias")), "prefix": _num(r.get("PrefixLength")),
        "family": family(r), "state": _text(r.get("State"))})
    rows_of("ipif", lambda r: {
        "index": _num(r.get("InterfaceIndex")), "alias": _text(r.get("InterfaceAlias")),
        "mtu": _num(r.get("NlMtu")), "metric": _num(r.get("InterfaceMetric")), "family": family(r),
        "dhcp": _text(r.get("Dhcp")), "forwarding": _text(r.get("Forwarding")),
        "connection": _text(r.get("Connection"))})
    rows_of("routes", lambda r: {
        "prefix": _text(r.get("DestinationPrefix")), "next_hop": _text(r.get("NextHop")),
        "index": _num(r.get("InterfaceIndex")), "route_metric": _num(r.get("RouteMetric")),
        "if_metric": _num(r.get("InterfaceMetric")), "family": family(r),
        "protocol": _text(r.get("Protocol"))})
    rows_of("neighbors", lambda r: {
        "ip": _text(r.get("IPAddress")), "mac": _text(r.get("LinkLayerAddress")),
        "index": _num(r.get("InterfaceIndex")), "family": family(r), "state": _text(r.get("State"))})
    rows_of("dns", lambda r: {
        "index": _num(r.get("InterfaceIndex")), "alias": _text(r.get("InterfaceAlias")),
        "family": family(r),
        "servers": [str(s) for s in _aslist(r.get("ServerAddresses"))]})
    rows_of("udp", lambda r: {
        "local": "%s:%s" % (r.get("LocalAddress"), r.get("LocalPort")),
        "process": _text(r.get("Process")) or
        ("pid %s" % r.get("OwningProcess") if r.get("OwningProcess") is not None else "?")})
    return out


# ------------------------------------------------------------------ IP Helper (Windows)

class MibIpStats(ctypes.Structure):          # MIB_IPSTATS_LH, 23 DWORD = 92 bytes
    _fields_ = [(n, ctypes.c_uint32) for n in (
        "dwForwarding", "dwDefaultTTL", "dwInReceives", "dwInHdrErrors", "dwInAddrErrors",
        "dwForwDatagrams", "dwInUnknownProtos", "dwInDiscards", "dwInDelivers", "dwOutRequests",
        "dwRoutingDiscards", "dwOutDiscards", "dwOutNoRoutes", "dwReasmTimeout", "dwReasmReqds",
        "dwReasmOks", "dwReasmFails", "dwFragOks", "dwFragFails", "dwFragCreates", "dwNumIf",
        "dwNumAddr", "dwNumRoutes")]


class MibTcpStats(ctypes.Structure):         # MIB_TCPSTATS_LH, 15 DWORD = 60 bytes
    _fields_ = [(n, ctypes.c_uint32) for n in (
        "dwRtoAlgorithm", "dwRtoMin", "dwRtoMax", "dwMaxConn", "dwActiveOpens", "dwPassiveOpens",
        "dwAttemptFails", "dwEstabResets", "dwCurrEstab", "dwInSegs", "dwOutSegs", "dwRetransSegs",
        "dwInErrs", "dwOutRsts", "dwNumConns")]


class MibUdpStats(ctypes.Structure):         # MIB_UDPSTATS, 5 DWORD = 20 bytes
    _fields_ = [(n, ctypes.c_uint32) for n in (
        "dwInDatagrams", "dwNoPorts", "dwInErrors", "dwOutDatagrams", "dwNumAddrs")]


_IP_MAP = {"in_receives": "dwInReceives", "in_hdr_errors": "dwInHdrErrors",
           "in_addr_errors": "dwInAddrErrors", "forw_datagrams": "dwForwDatagrams",
           "in_unknown_protos": "dwInUnknownProtos", "in_discards": "dwInDiscards",
           "in_delivers": "dwInDelivers", "out_requests": "dwOutRequests",
           "out_discards": "dwOutDiscards", "out_no_routes": "dwOutNoRoutes",
           "reasm_reqds": "dwReasmReqds", "reasm_oks": "dwReasmOks", "reasm_fails": "dwReasmFails",
           "frag_oks": "dwFragOks", "frag_fails": "dwFragFails", "frag_creates": "dwFragCreates",
           "forwarding": "dwForwarding", "default_ttl": "dwDefaultTTL"}
_TCP_MAP = {"active_opens": "dwActiveOpens", "passive_opens": "dwPassiveOpens",
            "attempt_fails": "dwAttemptFails", "estab_resets": "dwEstabResets",
            "curr_estab": "dwCurrEstab", "in_segs": "dwInSegs", "out_segs": "dwOutSegs",
            "retrans_segs": "dwRetransSegs", "in_errs": "dwInErrs", "out_rsts": "dwOutRsts"}
_UDP_MAP = {"in_datagrams": "dwInDatagrams", "no_ports": "dwNoPorts", "in_errors": "dwInErrors",
            "out_datagrams": "dwOutDatagrams"}


def struct_to_dict(struct, mapping):
    return {name: int(getattr(struct, field)) for name, field in mapping.items()}


def read_ip_helper(now, dll=None):
    """GetIpStatisticsEx / GetTcpStatisticsEx / GetUdpStatisticsEx for IPv4 and IPv6.
    Returns {"ip": section, "tcp": section, "udp": section}; each section's data is
    {"IPv4": {...}, "IPv6": {...}}. These are 32-bit counters for the WHOLE computer."""
    out = {}
    try:
        lib = dll or ctypes.WinDLL("iphlpapi")
    except Exception as exc:                  # not Windows, or the DLL is missing
        reason = "iphlpapi is not available: %s" % exc
        return {k: section(tm.UNSUPPORTED, reason=reason) for k in ("ip", "tcp", "udp")}
    for key, func_name, struct_cls, mapping in (
            ("ip", "GetIpStatisticsEx", MibIpStats, _IP_MAP),
            ("tcp", "GetTcpStatisticsEx", MibTcpStats, _TCP_MAP),
            ("udp", "GetUdpStatisticsEx", MibUdpStats, _UDP_MAP)):
        data, failure = {}, None
        func = getattr(lib, func_name, None)
        if func is None:
            out[key] = section(tm.UNSUPPORTED, reason="%s not found" % func_name)
            continue
        for label, family in (("IPv4", 2), ("IPv6", 23)):      # AF_INET, AF_INET6
            buf = struct_cls()
            code = func(ctypes.byref(buf), ctypes.c_ulong(family))
            if code == 0:
                data[label] = struct_to_dict(buf, mapping)
            elif code == 5:
                failure = (tm.PERMISSION, "%s(%s) returned ERROR_ACCESS_DENIED" % (func_name, label))
            elif label == "IPv4":
                failure = (tm.ERROR, "%s(%s) failed with error %d" % (func_name, label, code))
            # IPv6 can legitimately be missing when the stack is disabled: just omit it.
        out[key] = section("ok", data, now=now) if "IPv4" in data else \
            section(failure[0], reason=failure[1]) if failure else section(tm.UNAVAILABLE, reason="no data")
    return out


# ------------------------------------------------------------------ Native Wi-Fi (Windows)

def _wstr(array):
    """UTF-16 WCHAR array -> str. WCHAR is 2 bytes on Windows; declaring the arrays as
    16-bit integers keeps the structure layout identical on any platform."""
    return ctypes.string_at(ctypes.addressof(array), ctypes.sizeof(array)).decode("utf-16-le", "replace").split("\0")[0]


class _Guid(ctypes.Structure):
    _fields_ = [("Data1", ctypes.c_uint32), ("Data2", ctypes.c_uint16),
                ("Data3", ctypes.c_uint16), ("Data4", ctypes.c_ubyte * 8)]


class _WlanIntfInfo(ctypes.Structure):       # WLAN_INTERFACE_INFO
    _fields_ = [("InterfaceGuid", _Guid), ("strInterfaceDescription", ctypes.c_uint16 * 256),
                ("isState", ctypes.c_uint32)]


class _WlanIntfList(ctypes.Structure):       # WLAN_INTERFACE_INFO_LIST (variable length)
    _fields_ = [("dwNumberOfItems", ctypes.c_uint32), ("dwIndex", ctypes.c_uint32),
                ("InterfaceInfo", _WlanIntfInfo * 1)]


class _Dot11Ssid(ctypes.Structure):
    _fields_ = [("uSSIDLength", ctypes.c_uint32), ("ucSSID", ctypes.c_ubyte * 32)]


class _WlanAssoc(ctypes.Structure):          # WLAN_ASSOCIATION_ATTRIBUTES
    _fields_ = [("dot11Ssid", _Dot11Ssid), ("dot11BssType", ctypes.c_uint32),
                ("dot11Bssid", ctypes.c_ubyte * 6), ("dot11PhyType", ctypes.c_uint32),
                ("uDot11PhyIndex", ctypes.c_uint32), ("wlanSignalQuality", ctypes.c_uint32),
                ("ulRxRate", ctypes.c_uint32), ("ulTxRate", ctypes.c_uint32)]


class _WlanConnAttrs(ctypes.Structure):      # WLAN_CONNECTION_ATTRIBUTES (security part ignored)
    _fields_ = [("isState", ctypes.c_uint32), ("wlanConnectionMode", ctypes.c_uint32),
                ("strProfileName", ctypes.c_uint16 * 256), ("wlanAssociationAttributes", _WlanAssoc)]


WLAN_OPCODE_CURRENT_CONNECTION = 7           # wlan_intf_opcode_current_connection
WLAN_OPCODE_CHANNEL_NUMBER = 8               # wlan_intf_opcode_channel_number
WLAN_INTERFACE_STATES = {0: "not ready", 1: "connected", 2: "ad hoc network formed",
                         3: "disconnecting", 4: "disconnected", 5: "associating",
                         6: "discovering", 7: "authenticating"}
DOT11_PHY_TYPES = {1: "FHSS", 2: "DSSS", 3: "IR baseband", 4: "802.11a (OFDM)", 5: "802.11b (HR-DSSS)",
                   6: "802.11g (ERP)", 7: "802.11n (HT)", 8: "802.11ac (VHT)", 9: "802.11ad (DMG)",
                   10: "802.11ax (HE)", 11: "802.11be (EHT)"}


def parse_wlan_connection(buffer, channel=None):
    """WLAN_CONNECTION_ATTRIBUTES bytes -> dict. Rates are kilobits per second as
    documented for WLAN_ASSOCIATION_ATTRIBUTES; signal quality is 0..100 (a driver
    figure, where 0 means about -100 dBm and 100 about -50 dBm)."""
    if len(buffer) < ctypes.sizeof(_WlanConnAttrs):
        return None
    attrs = _WlanConnAttrs.from_buffer_copy(buffer)
    assoc = attrs.wlanAssociationAttributes
    length = min(int(assoc.dot11Ssid.uSSIDLength), 32)
    ssid = bytes(assoc.dot11Ssid.ucSSID[:length]).decode("utf-8", "replace")
    quality = int(assoc.wlanSignalQuality)
    return {"state": WLAN_INTERFACE_STATES.get(int(attrs.isState), "state %d" % attrs.isState),
            "ssid": ssid, "phy": DOT11_PHY_TYPES.get(int(assoc.dot11PhyType),
                                                      "PHY type %d" % assoc.dot11PhyType),
            "signal_quality": quality if 0 <= quality <= 100 else None,
            "rx_kbps": int(assoc.ulRxRate) or None, "tx_kbps": int(assoc.ulTxRate) or None,
            "channel": channel}


def read_wlan(now):
    """Native Wi-Fi: per wireless interface the state, SSID, PHY type, signal quality,
    rates and channel. Section state 'unsupported' when there is no wireless interface."""
    try:
        wlan = ctypes.WinDLL("wlanapi")
    except Exception as exc:
        return section(tm.UNSUPPORTED, reason="Native Wi-Fi API is not available: %s" % exc)
    handle = ctypes.c_void_p()
    negotiated = ctypes.c_uint32()
    code = wlan.WlanOpenHandle(2, None, ctypes.byref(negotiated), ctypes.byref(handle))
    if code != 0:
        text = ("the WLAN AutoConfig service is not running" if code == 1062
                else "WlanOpenHandle failed with error %d" % code)
        return section(tm.UNAVAILABLE, reason=text)
    results = []
    try:
        pointer = ctypes.c_void_p()
        code = wlan.WlanEnumInterfaces(handle, None, ctypes.byref(pointer))
        if code != 0:
            return section(tm.UNAVAILABLE, reason="WlanEnumInterfaces failed with error %d" % code)
        try:
            listing = ctypes.cast(pointer, ctypes.POINTER(_WlanIntfList)).contents
            items = (_WlanIntfInfo * listing.dwNumberOfItems).from_address(
                ctypes.addressof(listing.InterfaceInfo))
            for item in items:
                entry = {"description": _wstr(item.strInterfaceDescription),
                         "state": WLAN_INTERFACE_STATES.get(int(item.isState), "unknown")}
                size = ctypes.c_uint32()
                data = ctypes.c_void_p()
                code = wlan.WlanQueryInterface(handle, ctypes.byref(item.InterfaceGuid),
                                               WLAN_OPCODE_CURRENT_CONNECTION, None,
                                               ctypes.byref(size), ctypes.byref(data), None)
                if code == 0:
                    try:
                        channel = None
                        csize, cdata = ctypes.c_uint32(), ctypes.c_void_p()
                        if wlan.WlanQueryInterface(handle, ctypes.byref(item.InterfaceGuid),
                                                   WLAN_OPCODE_CHANNEL_NUMBER, None,
                                                   ctypes.byref(csize), ctypes.byref(cdata), None) == 0:
                            try:
                                channel = ctypes.c_uint32.from_address(cdata.value).value
                            finally:
                                wlan.WlanFreeMemory(cdata)
                        parsed = parse_wlan_connection(ctypes.string_at(data, size.value), channel)
                        if parsed:
                            entry.update(parsed)
                    finally:
                        wlan.WlanFreeMemory(data)
                else:
                    entry["query_error"] = code          # 5023 = not connected
                results.append(entry)
        finally:
            wlan.WlanFreeMemory(pointer)
    finally:
        wlan.WlanCloseHandle(handle, None)
    if not results:
        return section(tm.UNSUPPORTED, reason="no wireless interface on this computer", now=now)
    return section("ok", results, now=now)


# ------------------------------------------------------------------ Linux (development only)

def _read(path):
    try:
        with open(path, "r", encoding="ascii", errors="replace") as handle:
            return handle.read().strip()
    except OSError:
        return None


def _read_int(path):
    value = _read(path)
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def linux_adapters(root="/sys/class/net"):
    adapters = []
    try:
        names = sorted(os.listdir(root))
    except OSError as exc:
        return section(tm.UNAVAILABLE, reason=str(exc))
    for name in names:
        base = os.path.join(root, name)
        stats = os.path.join(base, "statistics")
        speed = _read_int(os.path.join(base, "speed"))
        wireless = os.path.isdir(os.path.join(base, "wireless")) or os.path.isdir(os.path.join(base, "phy80211"))
        itype = _read_int(os.path.join(base, "type"))
        medium = ("wireless LAN (802.11)" if wireless else "loopback" if itype == 772
                  else "Ethernet (802.3)" if os.path.exists(os.path.join(base, "device")) else "software")
        mult = _read_int(os.path.join(stats, "multicast"))
        adapters.append({
            "key": name, "name": name, "description": name,
            "index": _read_int(os.path.join(base, "ifindex")), "guid": None,
            "mac": _read(os.path.join(base, "address")), "status": _read(os.path.join(base, "operstate")),
            "media_state": "carrier" if _read_int(os.path.join(base, "carrier")) == 1 else None,
            "medium": medium, "virtual": not os.path.exists(os.path.join(base, "device")),
            "hardware": os.path.exists(os.path.join(base, "device")),
            "mtu": _read_int(os.path.join(base, "mtu")), "full_duplex": None,
            "link_rx_bps": speed * 1000000 if speed and speed > 0 else None,
            "link_tx_bps": speed * 1000000 if speed and speed > 0 else None, "link_speed_text": None,
            "counters": {"rx_bytes": _read_int(os.path.join(stats, "rx_bytes")),
                         "tx_bytes": _read_int(os.path.join(stats, "tx_bytes")),
                         "rx_packets": _read_int(os.path.join(stats, "rx_packets")),
                         "tx_packets": _read_int(os.path.join(stats, "tx_packets")),
                         "rx_discards": _read_int(os.path.join(stats, "rx_dropped")),
                         "rx_errors": _read_int(os.path.join(stats, "rx_errors")),
                         "tx_discards": _read_int(os.path.join(stats, "tx_dropped")),
                         "tx_errors": _read_int(os.path.join(stats, "tx_errors")),
                         "rx_multicast": mult, "rx_broadcast": None,
                         "tx_multicast": None, "tx_broadcast": None},
            "counters_error": None, "_mcast": mult})
    return section("ok", adapters)


def linux_addresses(adapters):
    """IPv4 through ioctl, IPv6 through /proc/net/if_inet6."""
    import fcntl
    rows = []
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        for ad in adapters:
            ifreq = struct_pack_ifname(ad["name"])
            try:
                addr = socket.inet_ntoa(fcntl.ioctl(sock.fileno(), 0x8915, ifreq)[20:24])
                mask = socket.inet_ntoa(fcntl.ioctl(sock.fileno(), 0x891B, ifreq)[20:24])
                prefix = bin(int.from_bytes(socket.inet_aton(mask), "big")).count("1")
                rows.append({"ip": addr, "index": ad["index"], "alias": ad["name"], "prefix": prefix,
                             "family": "IPv4", "state": "Preferred"})
            except OSError:
                pass
    finally:
        sock.close()
    text = _read("/proc/net/if_inet6") or ""
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 6:
            raw = parts[0]
            ip = socket.inet_ntop(socket.AF_INET6, bytes.fromhex(raw))
            rows.append({"ip": ip, "index": int(parts[1], 16), "alias": parts[5],
                         "prefix": int(parts[2], 16), "family": "IPv6", "state": "Preferred"})
    return section("ok", rows)


def struct_pack_ifname(name):
    return name.encode("ascii", "ignore")[:15].ljust(16, b"\0") + b"\0" * 24


def linux_routes():
    text = _read("/proc/net/route")
    if text is None:
        return section(tm.UNAVAILABLE, reason="/proc/net/route not readable")
    rows = []
    for line in text.splitlines()[1:]:
        f = line.split()
        if len(f) < 8:
            continue
        dest = socket.inet_ntoa(int(f[1], 16).to_bytes(4, "little"))
        gw = socket.inet_ntoa(int(f[2], 16).to_bytes(4, "little"))
        mask = int(f[7], 16)
        prefix = bin(int.from_bytes(mask.to_bytes(4, "little"), "big")).count("1")
        rows.append({"prefix": "%s/%d" % (dest, prefix), "next_hop": gw, "index": None,
                     "route_metric": int(f[6]), "if_metric": None, "family": "IPv4",
                     "protocol": f[0]})
    return section("ok", rows)


def linux_neighbors():
    text = _read("/proc/net/arp")
    if text is None:
        return section(tm.UNAVAILABLE, reason="/proc/net/arp not readable")
    rows = []
    for line in text.splitlines()[1:]:
        f = line.split()
        if len(f) >= 6 and f[3] != "00:00:00:00:00:00":
            rows.append({"ip": f[0], "mac": f[3], "index": None, "family": "IPv4", "state": "flags " + f[2]})
    return section("ok", rows)


def linux_dns():
    text = _read("/etc/resolv.conf")
    if text is None:
        return section(tm.UNAVAILABLE, reason="/etc/resolv.conf not readable")
    servers = [l.split()[1] for l in text.splitlines() if l.startswith("nameserver") and len(l.split()) > 1]
    return section("ok", [{"index": None, "alias": "resolv.conf", "family": "IPv4", "servers": servers}])


_IP6_SNMP6 = {"in_receives": "Ip6InReceives", "in_hdr_errors": "Ip6InHdrErrors",
              "in_addr_errors": "Ip6InAddrErrors", "forw_datagrams": "Ip6OutForwDatagrams",
              "in_unknown_protos": "Ip6InUnknownProtos", "in_discards": "Ip6InDiscards",
              "in_delivers": "Ip6InDelivers", "out_requests": "Ip6OutRequests",
              "out_discards": "Ip6OutDiscards", "out_no_routes": "Ip6OutNoRoutes",
              "reasm_reqds": "Ip6ReasmReqds", "reasm_oks": "Ip6ReasmOKs", "reasm_fails": "Ip6ReasmFails",
              "frag_oks": "Ip6FragOKs", "frag_fails": "Ip6FragFails", "frag_creates": "Ip6FragCreates"}


def linux_snmp6(path="/proc/net/snmp6"):
    """/proc/net/snmp6 -> the same normalised IPv6 counters as IP Helper, or None when the file
    is missing or holds none of them (IPv6 disabled)."""
    text = _read(path)
    if not text:
        return None
    values = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].isdigit():
            values[parts[0]] = int(parts[1])
    data = {key: values[name] for key, name in _IP6_SNMP6.items() if name in values}
    return data or None


def linux_snmp(now):
    """/proc/net/snmp -> the same normalised counters as IP Helper (IPv4 only)."""
    text = _read("/proc/net/snmp")
    if text is None:
        return {k: section(tm.UNAVAILABLE, reason="/proc/net/snmp not readable") for k in ("ip", "tcp", "udp")}
    groups = {}
    lines = text.splitlines()
    for head, vals in zip(lines[0::2], lines[1::2]):
        name = head.split(":")[0]
        keys, values = head.split()[1:], vals.split()[1:]
        groups[name] = dict(zip(keys, (int(v) for v in values)))
    ip, tcp, udp = groups.get("Ip", {}), groups.get("Tcp", {}), groups.get("Udp", {})
    ipmap = {"in_receives": "InReceives", "in_hdr_errors": "InHdrErrors", "in_addr_errors": "InAddrErrors",
             "forw_datagrams": "ForwDatagrams", "in_unknown_protos": "InUnknownProtos",
             "in_discards": "InDiscards", "in_delivers": "InDelivers", "out_requests": "OutRequests",
             "out_discards": "OutDiscards", "out_no_routes": "OutNoRoutes", "reasm_reqds": "ReasmReqds",
             "reasm_oks": "ReasmOKs", "reasm_fails": "ReasmFails", "frag_oks": "FragOKs",
             "frag_fails": "FragFails", "frag_creates": "FragCreates", "forwarding": "Forwarding",
             "default_ttl": "DefaultTTL"}
    tcpmap = {"active_opens": "ActiveOpens", "passive_opens": "PassiveOpens", "attempt_fails": "AttemptFails",
              "estab_resets": "EstabResets", "curr_estab": "CurrEstab", "in_segs": "InSegs",
              "out_segs": "OutSegs", "retrans_segs": "RetransSegs", "in_errs": "InErrs", "out_rsts": "OutRsts"}
    udpmap = {"in_datagrams": "InDatagrams", "no_ports": "NoPorts", "in_errors": "InErrors",
              "out_datagrams": "OutDatagrams"}

    def pick(src, mapping):
        return {k: src[v] for k, v in mapping.items() if v in src}
    ip_data = {"IPv4": pick(ip, ipmap)}
    v6 = linux_snmp6()
    if v6:
        ip_data["IPv6"] = v6
    return {"ip": section("ok", ip_data, now=now),
            "tcp": section("ok", {"IPv4": pick(tcp, tcpmap)}, now=now),
            "udp": section("ok", {"IPv4": pick(udp, udpmap)}, now=now)}


# ------------------------------------------------------------------ collector

class LocalCollector:
    """Background collector for this machine. Share one instance per process.

    acquire()/release() are reference counted: the thread exists only while somebody
    needs the data. latest() returns a snapshot of the raw sections (cheap, any thread).
    `runner` must provide run(script, timeout) -> (dict|None, error|None) and kill();
    tests inject a fake one. `platform` is "windows", "linux" or anything else
    ('unsupported' sections)."""

    def __init__(self, app_port=None, runner=None, platform=None, clock=time.monotonic,
                 periods=None, enable_wlan=True):
        self.app_port = app_port or config.PORT
        self.platform = platform or ("windows" if sys.platform == "win32"
                                     else "linux" if sys.platform.startswith("linux") else sys.platform)
        self._runner = runner
        self._clock = clock
        self.periods = {"link": config.COLLECT_LINK_PERIOD, "config": config.COLLECT_CONFIG_PERIOD,
                        "api": config.COLLECT_API_PERIOD}
        if periods:
            self.periods.update(periods)
        self.enable_wlan = enable_wlan
        self._lock = threading.Lock()
        self._holders = 0
        self._thread = None
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._sections = {}
        self._jobs = {}
        self._rates = RateTracker()
        self._rate_values = {}          # rate key -> {counter: rate}
        self._due = {}

    # ---- lifecycle
    def acquire(self):
        with self._lock:
            self._holders += 1
            if self._thread is None or not self._thread.is_alive():
                self._stop = threading.Event()
                self._wake = threading.Event()
                self._due = {}
                self._rates = RateTracker()      # a reopened dashboard must not average over the closed gap
                self._rate_values = {}
                self._sections = {}
                self._thread = threading.Thread(target=self._run, args=(self._stop, self._wake),
                                                name="net-collector", daemon=True)
                self._thread.start()

    def release(self):
        with self._lock:
            if self._holders > 0:
                self._holders -= 1
            if self._holders > 0:
                return
            thread, stop = self._thread, self._stop
            self._thread = None
        stop.set()
        self._wake.set()
        runner = self._runner
        if runner is not None and hasattr(runner, "kill"):
            runner.kill()
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=3.0)

    @property
    def running(self):
        with self._lock:
            return self._thread is not None and self._thread.is_alive()

    def refresh_now(self):
        """Ask for an immediate new round (Refresh button). Does not block."""
        self._due = {}
        self._wake.set()

    # ---- results
    def latest(self):
        with self._lock:
            return {"platform": self.platform, "mono": self._clock(),
                    "sections": {k: dict(v) for k, v in self._sections.items()},
                    "rates": {k: dict(v) for k, v in self._rate_values.items()},
                    "jobs": {k: dict(v) for k, v in self._jobs.items()},
                    "running": self._thread is not None and self._thread.is_alive()}

    # ---- thread
    def _run(self, stop, wake):
        jobs = self._job_table()
        while not stop.is_set():
            now = self._clock()
            for name, func in jobs:
                if stop.is_set():
                    break
                if self._due.get(name, 0) > now:
                    continue
                started = self._clock()
                try:
                    func(started)
                    failed = None
                except Exception as exc:           # a collector bug must never kill the app
                    failed = "%s: %s" % (type(exc).__name__, exc)
                    with self._lock:
                        self._sections["collector_" + name] = section(tm.ERROR, reason=failed)
                took = self._clock() - started
                with self._lock:
                    info = self._jobs.setdefault(name, {"runs": 0, "errors": 0, "last_ms": None})
                    info["runs"] += 1
                    info["errors"] += 1 if failed else 0
                    info["last_ms"] = took * 1000.0
                # Duty-cycle guard: wait at least 4x as long as the job took.
                self._due[name] = self._clock() + max(self.periods[name], 4 * took)
            wake.wait(0.5)
            wake.clear()

    def _job_table(self):
        if self.platform == "windows":
            if self._runner is None:
                self._runner = PowerShellRunner()
            jobs = [("link", self._job_link_windows), ("config", self._job_config_windows),
                    ("api", self._job_api_windows)]
        elif self.platform == "linux":
            jobs = [("link", self._job_link_linux), ("config", self._job_config_linux),
                    ("api", self._job_api_linux)]
        else:
            jobs = [("link", self._job_unsupported), ("config", self._job_unsupported),
                    ("api", self._job_unsupported)]
        return jobs

    def _store(self, sections):
        with self._lock:
            self._sections.update(sections)

    def _job_unsupported(self, now):
        reason = "no collector for platform %r" % self.platform
        self._store({k: section(tm.UNSUPPORTED, reason=reason) for k in (
            "adapters", "tcp", "addresses", "ipif", "routes", "neighbors", "dns", "udp",
            "ip", "tcp_stats", "udp_stats", "wlan")})

    # Windows jobs
    def _ps(self, script, now, names):
        result, error = self._runner.run(script, config.COLLECT_POWERSHELL_TIMEOUT)
        if result is None:
            state = state_from_error(error)
            if "did not finish" in (error or "") or "not found" in (error or ""):
                state = tm.UNAVAILABLE
            self._store({n: section(state, reason=error, now=now) for n in names})
        return result

    def _job_link_windows(self, now):
        result = self._ps(link_script(self.app_port), now, ("adapters", "tcp"))
        if result is None:
            return
        parsed = parse_link(result)
        for sec in parsed.values():
            sec["t"] = now
        if parsed["adapters"]["state"] == "ok":
            self._attach_rates(parsed["adapters"]["data"], now)
        self._store(parsed)

    def _job_config_windows(self, now):
        result = self._ps(config_script(), now, ("addresses", "ipif", "routes", "neighbors", "dns", "udp"))
        if result is None:
            return
        parsed = parse_config(result)
        for sec in parsed.values():
            sec["t"] = now
        self._store(parsed)

    def _job_api_windows(self, now):
        found = read_ip_helper(now)
        found = {"ip": found["ip"], "tcp_stats": found["tcp"], "udp_stats": found["udp"]}
        self._store(found)
        self._host_wide_rates(found, now)
        if self.enable_wlan:
            self._store({"wlan": read_wlan(now)})

    # Linux (development only)
    def _job_link_linux(self, now):
        sec = linux_adapters()
        sec["t"] = now
        if sec["state"] == "ok":
            self._attach_rates(sec["data"], now)
        self._store({"adapters": sec, "tcp": section(tm.UNSUPPORTED, reason="Linux development build: no Get-NetTCPConnection")})

    def _job_config_linux(self, now):
        adapters = self._sections.get("adapters", {}).get("data") or []
        out = {"addresses": linux_addresses(adapters) if adapters else section(tm.PENDING),
               "ipif": section(tm.UNSUPPORTED, reason="Linux development build"),
               "routes": linux_routes(), "neighbors": linux_neighbors(), "dns": linux_dns(),
               "udp": section(tm.UNSUPPORTED, reason="Linux development build")}
        for sec in out.values():
            sec["t"] = now
        self._store(out)

    def _job_api_linux(self, now):
        found = linux_snmp(now)
        found = {"ip": found["ip"], "tcp_stats": found["tcp"], "udp_stats": found["udp"]}
        self._store(found)
        self._host_wide_rates(found, now)
        self._store({"wlan": section(tm.UNSUPPORTED, reason="Native Wi-Fi API exists on Windows only", now=now)})

    # rates
    def _attach_rates(self, adapters, now):
        live = set()
        with self._lock:
            for ad in adapters:
                if not ad.get("counters"):
                    continue
                key = ("if", ad["key"])
                live.add(key)
                c = ad["counters"]
                rates = self._rates.update(key, {k: c.get(k) for k in ("rx_bytes", "tx_bytes", "rx_packets", "tx_packets")}, now)
                self._rate_values[key] = rates
            self._rates.forget_missing(live | {k for k in self._rate_values if k[0] != "if"})
            for key in [k for k in self._rate_values if k[0] == "if" and k not in live]:
                del self._rate_values[key]

    def _host_wide_rates(self, found, now):
        with self._lock:
            for name, fields in (("ip", ("in_receives", "out_requests")),
                                 ("tcp_stats", ("in_segs", "out_segs", "retrans_segs")),
                                 ("udp_stats", ("in_datagrams", "out_datagrams"))):
                sec = found.get(name)
                if sec and sec["state"] == "ok":
                    for fam, values in sec["data"].items():
                        key = (name, fam)
                        self._rate_values[key] = self._rates.update(
                            key, {f: values.get(f) for f in fields}, now)
