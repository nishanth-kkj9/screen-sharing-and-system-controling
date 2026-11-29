# Five-Layer Network Stack Dashboard — Architecture

**Document type:** Supplementary dashboard architecture proposal  
**Project:** Network-Based Screen Sharing and Remote Control System  
**Course alignment:** VTU B.E. Computer Science and Engineering, BCS502 Computer Networks, 2022 Scheme, Semester V  
**Repository reviewed:** `nishanth-kkj9/screen-sharing-and-system-controling`  
**Branch reviewed:** `feat/transport-dashboard`  
**Repository HEAD reviewed:** `e7c7f62bdd10b61aef5dbbfdc03d377a483cf865` (26 November 2026)  
**Research/document verification date:** 27 November 2026 (implementation status added 28 November 2026)  
**Target platform:** Windows 11, Python 3.10+, existing Tkinter application

> This file is a proposed extension document. It does not replace or edit `ARCHITECTURE_FINAL_v5.md`, which `AGENTS.md` identifies as the project's read-only specification of record. It does not change the screen-sharing protocol, TCP port, dependencies, or existing Host/Viewer behavior.

---

## 0. Implementation status (added after the build)

This section records what was **actually built** against the proposal below. The proposal text (sections 1-18) is kept as written; where the build differs, the table says so and the **built behaviour wins**. Evidence tags: **[V]** ran here, **[R]** read in code, **[U]** needs the student's Windows laptop or a second computer, **[I]** inference.

| Proposal | Built | Evidence |
|---|---|---|
| Menu > Transport Dashboard becomes Network Stack Dashboard | Done on **both** Host and Viewer (Menu > Network Stack Dashboard). The old `TransportDashboard` class is replaced; its per-Viewer table and TCP explanation live on the Host's Transport tab. | [V] `tests/test_stack_dashboard_gui.py` |
| Five tabs Application, Transport, Network, Data Link, Physical | Done, top-down. The tab strip shows layer names only (no course/module labels in the UI). A strip above the tabs shows how each layer wraps the one above. | [V] screenshots, tests |
| Host shows its own data | Host and Viewer each collect **their own** data locally and show it as **This computer**. | [V] loopback; Windows sources [U] |
| (not in proposal) show the other side | New, versioned **telemetry v1** over the existing TCP connection: each side sends only its own data and only if the peer subscribed. The other side appears as **Remote computer** with a freshness label. | [V] `tests/test_telemetry_wire.py` (real sockets) |
| 12.3 results travel through the Host event queue | Differs: a reference-counted background collector thread publishes immutable snapshots; the GUI thread builds and draws them once per second (`StackController.tick`). The collector runs only while a dashboard is open or a peer is subscribed, and never touches capture or the TCP reader/writer threads. | [R] |
| 11 / 12.3 one batched PowerShell query, IP Helper through ctypes, optional WLAN API | Done: two read-only batches, link and configuration (`-NoProfile -NonInteractive`, 12 s timeout each, killed on release), `GetIpStatisticsEx` / `GetTcpStatisticsEx` / `GetUdpStatisticsEx`, and WlanQueryInterface. `GetIfTable2` was **not** needed. No new dependency. | [R]; Windows behaviour [U] |
| IPv4 **and** IPv6 IP counters | **Only IPv4 totals are shown.** The Windows reader also fetches the IPv6 counters, but no dashboard metric uses them yet; IPv6 addresses are listed in the address table. | [R] |
| 4.2 item 5 / section 10: Pktmon / PCAP diagnostics area | **Not built.** Pktmon needs elevation; nothing in the dashboard requires it. The existing offline `tools/pcap_report.py` and `docs/wireshark_demo.md` remain the packet-level route. | [R] |
| 4.3 field `sampled_at` | Each layer carries `age_s`; the receiver judges freshness from its own receive time, not from the sender's clock. | [R] |
| 4.3 status `stale` | Staleness is a freshness state of the whole remote panel (Live / Stale / Disconnected / Withheld / Waiting); metrics carry `available`, `pending`, `unsupported`, `permission_denied`, `unavailable`, `disconnected`, `error`. | [R] |
| Stable interface identity (GUID/LUID) | Interfaces are matched by the connection socket's local IP; rates are tracked per interface key. A same-IP (loopback) connection selects **no** adapter and says so. | [V] [R] |

Protocol additions (the task statement authorises them; `opencode.jsonc` asks before editing `protocol.py` and `outbox.py`, so approve those two edits): `TELEMETRY_SUBSCRIBE {interval}` and `TELEMETRY {version, seq, role, data}`, valid in both directions, feature-negotiated in JOIN / JOIN_ACCEPT (`"features"`). Old peers that do not announce the feature never receive them. Wire format, limits and the metric catalog are in `docs/DASHBOARD_IMPLEMENTATION.md` and `docs/DASHBOARD_METRICS.md`; sources and decisions are in `docs/DASHBOARD_RESEARCH.md`.

Nothing in `ARCHITECTURE_FINAL_v5.md` or `demo/transport_demos.py` was edited.

---

## 1. Purpose and design objective

Extend the existing Host-side Transport Dashboard into a **Five-Layer Network Stack Dashboard** that helps demonstrate the concepts in the VTU BCS502 syllabus while displaying measurements that Windows and the existing application can genuinely provide.

The dashboard follows the five-layer teaching model, from top to bottom:

1. Application Layer
2. Transport Layer
3. Network Layer
4. Data Link Layer
5. Physical Layer

The design is based on reuse, not reimplementation:

- Reuse the application's existing frame, byte, skipped-frame, PING/PONG and per-Viewer TCP measurements.
- Reuse Windows PowerShell networking cmdlets and Windows networking APIs.
- Reuse the existing Scapy installation and PCAP report for the analysis it already supports.
- Use Windows Packet Monitor (Pktmon) and Wireshark/TShark as external diagnostic tools where appropriate.
- Add custom Python only for the small amount of collection, normalization, rate calculation and Tkinter integration that the existing tools do not provide.
- Do not build a packet sniffer, TCP/IP stack, routing engine, CRC tool or protocol simulator inside the screen-sharing application.

The goal is a **read-only monitoring and demonstration dashboard**, not a replacement for Windows networking tools and not a general-purpose network-management product.

## 2. Academic model and exact BCS502 module mapping

The official VTU 2022-scheme BCS502 syllabus uses the following module distribution. The module mapping is important: Module 1 is a combination of network foundations, protocol models, Physical Layer topics and switching; it is not a Physical-Layer-only module.

| BCS502 module | Official topic coverage | Dashboard mapping |
|---|---|---|
| Module 1 | Data communications, networks and network types; protocol layering; TCP/IP protocol suite; OSI model; Physical Layer transmission media, guided and unguided/wireless media; packet switching and its types | **Stack Overview** for protocol models and switching foundations; **Physical** for media and wireless link information; packet-switching explanation cross-referenced in Network |
| Module 2 | Data Link Layer; error detection/correction, block coding and cyclic codes; DLC services, framing, flow control, error control, connectionless/connection-oriented protocols, HDLC; MAC random and controlled access; checksum and PPP | **Data Link** |
| Module 3 | Network services and packet switching; IPv4 address/datagram; IPv6 datagram; DVR, LSR and PVR; RIP, OSPF, BGP and MOSPF | **Network** |
| Module 4 | Transport Layer; UDP; TCP services, features and segments; TCP connections, flow control, error control and congestion control | **Transport** |
| Module 5 | Application Layer; client-server programming; WWW/HTTP, FTP, electronic mail, DNS, TELNET and SSH | **Application** |

The dashboard order is top-down (Application to Physical), even though the syllabus modules introduce Physical Layer in Module 1 and proceed through the other layers in later modules.

### 2.1 Stack Overview area (not a sixth layer)

A small overview strip above the five tabs should explain encapsulation and the layer model. It should include:

- The five layer names and their order.
- Typical protocol data units: application data/message, TCP segment or UDP datagram, IP packet/datagram, link-layer frame, and physical bits/signals.
- A simple indication that the project's JPEG/JSON application messages are carried over TCP, then IP, then the selected link technology.
- The Module 1 network-model and packet-switching concepts.

Do not represent the overview strip as a sixth network layer.

## 3. Existing project baseline and constraints

### 3.1 Existing application facts

The reviewed branch implements:

- One Host and up to two Viewers on a trusted private LAN/Wi-Fi/hotspot.
- One full-duplex TCP connection per Viewer, using application port **5000**.
- A five-byte application framing header, `!BI` (one-byte type plus four-byte payload length).
- Message type `1` for JSON and type `2` for JPEG.
- Host screen capture and JPEG encoding, with the same frame bytes sent to each Viewer.
- Per-Viewer Outbox/latest-frame behavior, so old frames can be replaced rather than allowing an unlimited frame backlog.
- Host-approved remote input and one active controller at a time.
- Application PING/PONG RTT for Viewers that negotiate the `ping` feature.
- Windows per-socket TCP statistics through `WSAIoctl(SIO_TCP_INFO)` and `TCP_INFO_v0`.
- An existing Host Transport Dashboard and a separate Wireshark demonstration guide.

### 3.2 Existing relevant files

| Existing file | Current responsibility | Dashboard use |
|---|---|---|
| `src/screenshare/server.py` | Host sessions, frame sending, per-Viewer counters, PING/PONG, TCP socket statistics | Retain the existing per-Viewer data contract; do not put system polling in the capture loop |
| `src/screenshare/tcpstats.py` | Read-only TCP_INFO collection for a connected socket | Reuse and expose more fields already present in `TcpInfoV0` |
| `src/screenshare/transport_view.py` | Pure formatting for the current TCP dashboard | Extend formatting and explanatory evidence |
| `src/screenshare/gui.py` | Host/Viewer GUI, event polling and `TransportDashboard` | Extend the existing dashboard window into five layer tabs |
| `src/screenshare/demo_guide.py` | Existing six-step Transport demonstration guide | Later add layer-specific evidence guidance if approved |
| `tools/pcap_report.py` | Offline Scapy report focused on IPv4/TCP and the project port | Reuse for the existing TCP report; do not describe it as a complete Data Link analyzer |
| `tools/requirements-tools.txt` | Optional Scapy tool dependency | Keep Scapy out of core application dependencies |
| `docs/EXTENSIONS.md` | Records approved extensions to the specification | Add a separate entry only after implementation is approved |
| `ARCHITECTURE_FINAL_v5.md` | Specification of record | **Read-only; do not edit** |
| `AGENTS.md` | Project-specific coding-agent constraints | Follow for future implementation and testing |

### 3.3 Existing TCP dashboard behavior to preserve

The current `TransportDashboard` shows one row per Viewer and an explanatory TCP-feature table. It currently presents Application RTT, TCP RTT, retransmitted data, duplicate ACKs, congestion window, send window, bytes in flight and skipped frames.

The Windows `TcpInfoV0` structure already defines additional fields, including `State`, `Mss`, `ConnectionTimeMs`, `TimestampsEnabled`, `MinRttUs`, `RcvWnd`, `RcvBuf`, `BytesOut`, `BytesIn`, `BytesReordered`, `FastRetrans`, `TimeoutEpisodes` and `SynRetrans`. The current Windows parser does not return all of them, and the current table does not display all fields. Exposing those existing OS values is the first Transport-layer improvement; do not recreate TCP measurement logic.

Current `server.py` calls `stats_snapshot()` from the screen-capture worker, reads per-Viewer `tcpstats`, and emits the `stats` event as frames are sent. The new system-wide collector must remain independent of this capture loop.

### 3.4 Fixed constraints

- Keep TCP port `5000`, the `!BI` framing, JSON/JPEG message types, one connection per Viewer and the two-Viewer limit unchanged.
- Do not edit `demo/transport_demos.py`; its separate TCP demonstration uses port `6000`.
- Do not change the stable Host/Viewer streaming, input-permission or remote-control behavior to add monitoring.
- Do not add `psutil` or another Python dependency merely to collect information that Windows already provides.
- Do not require Administrator privileges for normal screen sharing or ordinary read-only statistics.
- Pktmon capture may require elevation; it must remain an optional, manually started diagnostic action.
- Never block the Tkinter UI or the screen-capture/sending threads while collecting system metrics.

## 4. Dashboard shell and navigation

### 4.1 Entry point

Retain the current Host menu entry point. The existing **Menu > Transport Dashboard** should be evolved into **Menu > Network Stack Dashboard** after the expanded dashboard is implemented. The internal class may be renamed only if the change is small and safe; preserving the current `TransportDashboard` class and its `update_stats()` contract is also acceptable.

### 4.2 Window layout

The dashboard should contain:

1. **Header:** Host sharing state, selected network adapter, application port, last refresh time, and source-availability indicators.
2. **Stack Overview:** five-layer vertical or horizontal encapsulation strip; Module 1 protocol-model and switching notes.
3. **Five tabs, in this order:** Application, Transport, Network, Data Link, Physical.
4. **Evidence/source note:** each metric identifies its source and whether it is live, host-wide, per-connection, interface-specific or capture-derived.
5. **Diagnostics controls:** a separate tool area for Pktmon/PCAP operations. Packet diagnostics are not a sixth layer.

### 4.3 Common metric presentation contract

Every metric should be represented with enough metadata to avoid misleading the user:

| Field | Meaning |
|---|---|
| `value` | Actual value returned by the source |
| `unit` | B, bytes/s, packets/s, ms, Mbps, %, address, state, etc. |
| `source` | Application, TCP_INFO, NetAdapter, NetTCPIP, IP Helper, WLAN API, Pktmon or PCAP |
| `scope` | `per_connection`, `host_wide`, `interface`, `wireless_link`, or `captured_packet` |
| `sampled_at` | Timestamp of the reading |
| `status` | `available`, `unsupported`, `permission_denied`, `disconnected`, `stale` or `error` |

Rules:

- Use **N/A** when the source does not provide a metric. Do not replace unavailable values with zero.
- A reported zero is valid only when the source actually returned zero.
- Identify cumulative counters separately from rates derived from two samples.
- Display the interface name beside all adapter counters; do not combine virtual, loopback and physical adapters into one unlabeled total.
- Display the source/scope so users do not mistake host-wide counters for this application's traffic.

## 5. Layer 5 — Application Layer (BCS502 Module 5)

### 5.1 Purpose

Show the behavior of the screen-sharing application and its client-server protocol. This is the application's own layer; TCP/IP reliability and routing are provided by Windows, not reimplemented by this application.

### 5.2 Dashboard information

| Section | Information to display | Source/status |
|---|---|---|
| Application state | Host sharing/stopped state; number of connected Viewers; pending/active remote-control state | Existing Host GUI and server status |
| Client/server endpoints | Host address, application port 5000, Viewer peer IP and source port | Existing session information |
| Application protocol | JSON (type 1) and JPEG (type 2); five-byte `!BI` header; payload length | Existing `protocol.py` contract |
| Screen stream | Frames sent per Viewer; aggregate Viewer frame-send rate (not Host capture FPS); frame dimensions; latest JPEG size if exposed; cumulative JPEG bytes sent | Existing server/session counters and capture metadata; exposing latest JPEG size may need one small field in the existing stats snapshot |
| Application throughput | Application frame bytes per second / KB/s, clearly labeled as frame-stream data | Existing frame-byte counters and rate window |
| Frame freshness | Frames skipped/replaced in the per-Viewer latest-frame slot | Existing Outbox replacement counter |
| Application round trip | PING/PONG RTT for a Viewer that supports the negotiated `ping` feature | Existing application PING/PONG |
| Encoding | JPEG encoding duration, only if a small timer is added around the existing encoder | Optional minimal instrumentation; not currently collected |
| Control messages | JOIN, control request, approve, revoke, status and disconnect events | Existing JSON protocol/session events; do not expose the session code |

### 5.3 Syllabus protocol demonstrations

The dashboard should identify the project's custom JSON/JPEG client-server protocol as the live application protocol. It must **not** label it HTTP or FTP.

HTTP/HTTPS and DNS can be demonstrated on demand using existing Windows tools such as `curl.exe` and `Resolve-DnsName`, if the instructor requires a standard-protocol example. FTP, email, TELNET and SSH require an appropriate client/server or service to be configured; the dashboard must not pretend that these protocols are active in the screen-sharing session. Do not collect mail content, credentials or unrelated personal application data.

## 6. Layer 4 — Transport Layer (BCS502 Module 4)

### 6.1 Purpose

Show transport endpoints and the actual TCP/UDP behavior visible to Windows. The existing project uses TCP only; UDP information is a separate host-wide educational view and must not be attributed to the screen-sharing application.

### 6.2 Per-Viewer TCP connection panel

| Section | Information to display | Preferred source |
|---|---|---|
| Connection identity | Local IP/port, remote IP/port, state, owning process where available | Existing socket/session data; `Get-NetTCPConnection` for OS cross-check |
| Connection age | Duration since the Viewer joined / TCP connection established | Existing session monotonic timestamp; TCP_INFO connection time where appropriate |
| Round trip | Application RTT and kernel TCP RTT in separate fields | Existing PING/PONG and `tcpstats.py` |
| Segment parameters | MSS and timestamp-option state | Existing Windows `TCP_INFO_v0` fields |
| Reliability | Retransmitted bytes, fast retransmits, duplicate ACKs, timeout episodes, reordered bytes and SYN retransmissions | Windows `TCP_INFO_v0` fields where returned |
| Flow control | Send window, receive window, receive buffer and bytes in flight | Windows `TCP_INFO_v0` |
| Congestion control | Congestion window (`Cwnd`) | Windows `TCP_INFO_v0` |
| Socket byte totals | Bytes sent and received on the TCP socket | Windows `TCP_INFO_v0`; label as socket/kernel counters |

Do not claim that `cwnd` is directly visible as a TCP header field in an ordinary packet. It is sender-side TCP state exposed by the OS. Likewise, App RTT includes Viewer processing and is not a pure network RTT.

### 6.3 Host-wide transport summary (optional subpanel)

- **TCP:** use `GetTcpStatisticsEx2()` for IPv4 and IPv6 host-wide counters, if the API is supported. Candidate fields include active/passive opens, failed attempts, resets, current established connections, inbound/outbound segments, retransmitted segments and errors.
- **UDP:** use `Get-NetUDPEndpoint` to show current UDP endpoints and owning processes; use `GetUdpStatisticsEx()` for IPv4/IPv6 aggregate UDP counters if required.
- Keep these statistics in a separate **Host-wide TCP/UDP** subpanel. They include unrelated Windows processes and must not be presented as per-Viewer or project-only measurements.
- The project does not need to add UDP to its own screen-sharing protocol to demonstrate UDP as a syllabus concept.

### 6.4 Existing tools and required code

- Reuse `tcpstats.py` and `transport_view.py` first.
- Reuse `Get-NetTCPConnection` for state/endpoints and `Get-NetUDPEndpoint` for UDP endpoint inventory.
- Add only the small parser/formatting integration needed to expose existing `TCP_INFO_v0` fields.
- Add host-wide IP Helper API calls only if the host-wide TCP/UDP summary is included in the approved scope.

## 7. Layer 3 — Network Layer (BCS502 Module 3)

### 7.1 Purpose

Display host IP configuration, IP-layer counters, packet header evidence and the routes Windows currently has installed.

### 7.2 IP configuration and routing panel

| Section | Information to display | Existing Windows source |
|---|---|---|
| Addressing | IPv4/IPv6 addresses, prefix length, address state and interface | `Get-NetIPAddress` |
| Interface configuration | Interface alias/index, address family, MTU, interface metric and forwarding/configuration settings where relevant | `Get-NetIPInterface` |
| Network configuration | Usable interface, gateway and DNS server addresses | `Get-NetIPConfiguration` |
| Routing table | Destination prefix, next hop, interface, route metric and address family | `Get-NetRoute` |
| Neighbor resolution | IPv4 ARP/IPv6 neighbor-cache entries and link-layer address | `Get-NetNeighbor` |
| Path diagnostic | On-demand ping and `tracert` output to a user-selected destination | Existing Windows commands; manual action, not continuous polling |

### 7.3 IP protocol counters

Use Windows IP Helper `GetIpStatisticsEx()` with `AF_INET` and `AF_INET6`. It returns `MIB_IPSTATS` for the **local computer**. Where the OS supplies the fields, display received datagrams, header/address errors, forwarded datagrams, unknown protocols, discards, deliveries, output requests, no-route errors, reassembly and fragmentation counters.

Use `GetIpStatisticsEx`, not an assumed `Get-NetIPStatistics` cmdlet. The current Microsoft NetTCPIP module reference lists the address/interface/route cmdlets but does not list `Get-NetIPStatistics` as a supported cmdlet.

### 7.4 Routing algorithm boundary

`Get-NetRoute` shows the current Windows routing table. It does not prove that Windows is running DVR, LSR, PVR, RIP, OSPF, BGP or MOSPF, and a displayed route must not be labeled with one of those algorithms without protocol evidence.

For syllabus routing-algorithm demonstrations, use a network simulator already recommended by the syllabus (for example Cisco Packet Tracer or NS-2/NS-3) and show its topology, routing tables, logs and results separately. The dashboard may provide a link/instruction to the simulator; it must not implement a routing simulator itself.

## 8. Layer 2 — Data Link Layer (BCS502 Module 2)

### 8.1 Purpose

Show interface-level and captured link-layer information where the Windows adapter and capture source expose it. Keep live adapter statistics distinct from individual captured frames.

### 8.2 Adapter and link-layer information

| Section | Information to display | Preferred source |
|---|---|---|
| Interface identity | MAC address, adapter name, interface index and type | `Get-NetAdapter`; `GetIfTable2` / `MIB_IF_ROW2` as an API alternative |
| Neighbor mapping | IP-to-link-layer address entries | `Get-NetNeighbor` |
| Traffic counters | Received/sent octets and packets, with unicast/non-unicast breakdown where supported | `Get-NetAdapterStatistics` or `GetIfTable2` |
| Link errors | Received/sent packet errors and discards reported by the adapter | `Get-NetAdapterStatistics` or `MIB_IF_ROW2` |
| Captured frame details | Source/destination MAC, EtherType, frame length and visible tags/encapsulation | Wireshark/TShark or offline Scapy reading of a suitable capture |
| Protocol hierarchy | Ethernet/802.11, ARP, IPv4/IPv6 and higher-layer protocol breakdown where captured | Wireshark/TShark |

`GetIfTable2()` provides a Windows-native alternative. Its `MIB_IF_ROW2` data includes physical address, interface type, MTU, link rates, received/transmitted octets, packet counts, errors and discards. Prefer the already verified `Get-NetAdapterStatistics` for the first version; use `GetIfTable2` if a measured performance or coverage need justifies the extra native integration.

### 8.3 Syllabus concepts that are not ordinary live adapter counters

The Module 2 syllabus includes block coding, cyclic codes/CRC, framing, Data Link flow/error control, HDLC, MAC random/controlled access, checksum and PPP. The dashboard must separate these into:

- **Live evidence:** actual captured frame headers and adapter counters, when available.
- **Protocol/lab demonstration:** CRC-CCITT, block/cyclic-code calculations, sliding-window protocol, HDLC/PPP and MAC access-method behavior shown through an appropriate existing lab program, simulator or saved trace.

Do not claim that ordinary Wi-Fi/Ethernet adapter statistics prove CRC-CCITT operation, HDLC, PPP, or CSMA/CD collisions. `ReceivedPacketErrors` and `ReceivedDiscardedPackets` are general adapter counters; they are not a direct measurement of the syllabus CRC-CCITT algorithm or guaranteed Ethernet FCS/CRC errors. A driver may strip the frame check sequence before a normal capture tool receives the frame.

For Wi-Fi, ordinary captures may show an Ethernet-style representation. Actual 802.11 management/control headers and non-data frames require monitor-mode capture, supported Npcap installation and compatible adapter/driver support. This capability has not been verified on the current laptop; show it as unavailable until tested.

## 9. Layer 1 — Physical Layer (BCS502 Module 1)

### 9.1 Purpose

Show the transmission medium and hardware/driver-reported link characteristics. This layer is not a waveform oscilloscope: a normal Windows desktop API does not expose the actual electrical/optical waveform or every modulation/encoding symbol sent over the medium.

### 9.2 Physical and wireless information

| Section | Information to display | Preferred source |
|---|---|---|
| Medium | Wired Ethernet, IEEE 802.11 wireless, software/virtual adapter or unknown | `Get-NetAdapter -Physical` and adapter type |
| Hardware | Adapter model/description and driver-reported status | `Get-NetAdapter` |
| Link state | Up/down and media connection state | `Get-NetAdapter`; `MIB_IF_ROW2` |
| Link speed | Receive/transmit link speed or reported adapter link speed | `Get-NetAdapter`; `GetIfTable2` |
| Wireless PHY | Radio/PHY type, when exposed by the WLAN driver | Windows Native Wi-Fi API |
| Wireless signal | Link quality percentage or RSSI, when supported | `WlanQueryInterface` |
| Channel/bandwidth | Channel center frequency and channel bandwidth, when supported | `WLAN_REALTIME_CONNECTION_QUALITY` link information |
| Wireless rates | Reported receive/transmit radio link rates | Native WLAN connection-quality API |

The preferred programmatic Windows source is `WlanQueryInterface` with the available connection-quality information. The documented structures can return link quality, receive/transmit rate, PHY type and per-link channel-frequency/bandwidth/RSSI data. These values are driver/hardware dependent and can be unavailable when disconnected or unsupported. `netsh wlan show interfaces` may be used as an on-demand diagnostic fallback, but do not parse localized console output repeatedly if a stable structured API is available.

### 9.3 Physical-layer interpretation limits

- A reported 433.3 Mbps adapter link rate is a negotiated/reported link rate, not the application's throughput and not a promise of that many useful payload bits per second.
- Signal quality/RSSI is a driver report, not a direct measurement of the waveform at the antenna.
- Do not infer cable category, fibre type, optical power, modulation order, symbol rate or channel occupancy unless the adapter/driver explicitly exposes those fields.
- For a disconnected or unsupported adapter, display `N/A` rather than inventing a PHY value.

## 10. Packet diagnostics — supporting all layers, not a sixth layer

### 10.1 Windows Packet Monitor (Pktmon)

Pktmon is included with current Windows 10/11 versions and supports component-aware packet capture, filtering, counters and drop detection. The current laptop has `PktMon.exe`, but `pktmon list` returned **Access is denied** from the non-elevated terminal. Capture/driver operations must be presented as optional actions that may require an Administrator terminal. The main application must not request elevation just to share a screen or show ordinary statistics.

Preserve the original ETL file when investigating stack-component paths or drops. Converting ETL to PCAPNG is useful for Wireshark dissection, but the conversion documentation warns that component-path and packet-drop information is not retained in the PCAPNG output by default. Keep separate ETL and PCAPNG evidence when both views are needed.

### 10.2 Wireshark / TShark

Use Wireshark for manual protocol dissection and TShark for optional command-line capture-file summaries. Npcap is required for Windows live capture through Wireshark/TShark; 802.11 monitor-mode views require additional Npcap/driver capability. TShark was not found through PATH in the current laptop check; Wireshark installation and Npcap status remain unverified. Do not add them as mandatory application dependencies.

### 10.3 Existing Scapy report

Scapy `2.8.0` is installed in the project's `.venv`. `tools/pcap_report.py --help` runs successfully. The current report reads saved PCAP/PCAPNG files and analyzes IPv4/TCP flows for the project port; it is not a live sniffer and is not currently a full Data Link/802.11 report. Reuse it for the current Transport evidence. Use Wireshark for general link-layer dissection rather than rebuilding an analyzer in Scapy.

## 11. Available tools and selection decision

The following availability is confirmed by the user's PowerShell and `.venv` checks on the current laptop.

| Tool/source | Availability confirmed | Planned use | New dependency/code decision |
|---|---|---|---|
| `Get-NetAdapter` | Yes | Physical/virtual adapter identity, status and reported link speed | Reuse; no package |
| `Get-NetAdapterStatistics` | Yes; returned counters for Wi-Fi and virtual adapters | Interface byte/packet/error/discard counters | Reuse; small rate calculation only |
| `Get-NetIPAddress` | Yes | IPv4/IPv6 address configuration | Reuse |
| `Get-NetIPConfiguration` | Yes | Gateway and DNS configuration | Reuse |
| `Get-NetIPInterface` | Yes | IPv4/IPv6 interface settings and MTU | Reuse |
| `Get-NetRoute` | Yes | Routing table and default route | Reuse |
| `Get-NetTCPConnection` | Yes | TCP endpoints and connection state | Reuse; project socket remains the per-Viewer TCP_INFO source |
| `Get-NetUDPEndpoint` | Available in current NetTCPIP module reference; confirm on the target shell before use | Host-wide UDP endpoint inventory | Reuse if present; no new package |
| Windows IP Helper APIs | Built into Windows; API availability documented | IPv4/IPv6 IP, aggregate TCP/UDP statistics; interface-table alternative | Minimal `ctypes` wrapper only where a cmdlet does not provide the needed counters |
| Windows Native Wi-Fi API | Built into Windows; driver capability-dependent | PHY/link-quality/rate details | Optional small integration; do not require it for core dashboard |
| `WSAIoctl(SIO_TCP_INFO)` | Already implemented and imported successfully | Per-Viewer kernel TCP evidence | Reuse existing implementation |
| Scapy 2.8.0 | Installed in project `.venv` | Existing offline PCAP report | Reuse; no install |
| Pktmon | `PktMon.exe` present; driver access denied without elevation | Manual stack capture/drop diagnostics | Reuse when elevated; never require app elevation |
| Wireshark/TShark/Npcap | `tshark` not found through PATH; install not verified | Optional manual packet analysis | Do not make mandatory |
| `psutil` | Not installed in project `.venv` | Not needed for first version | Do not install |

### 11.1 Corrections and exclusions

- Do not build around `Get-NetIPStatistics`; the current official NetTCPIP cmdlet reference does not list that cmdlet. Use `GetIpStatisticsEx()` for host-wide IPv4/IPv6 IP counters.
- Do not use interface byte totals as a per-application byte count.
- Do not use `Get-NetTCPConnection` as a source for congestion window, RTT or retransmission counts; use the existing per-socket `TCP_INFO_v0` source for those values.
- Do not assume the existing Scapy report is a general-purpose packet analyzer.
- Do not require psutil, TShark or Wireshark for the initial five-layer dashboard.

## 12. Proposed integration architecture

### 12.1 Components

| Component | Responsibility |
|---|---|
| Existing `HostServer` | Continue supplying per-Viewer application counters, PING/PONG and TCP_INFO snapshots |
| Existing `tcpstats.py` | Read per-socket TCP_INFO; expose additional structure fields through a small parser extension |
| Existing `transport_view.py` | Format per-Viewer TCP and application evidence for the UI |
| New `system_network.py` | Read-only Windows system/interface/physical-link data; normalize values, units, scope and availability |
| Existing `HostWindow` event queue | Carry background telemetry results to the GUI thread |
| Existing `TransportDashboard` | Become the five-tab Network Stack Dashboard while preserving `update_stats()` for existing TCP rows |
| Existing `gui.py` | Create the tabs, select the active adapter and update widgets only on the Tkinter thread |
| Existing `tools/pcap_report.py` | Remain an optional offline Transport report; no packet analyzer rewrite |

### 12.2 Data flow

```text
Existing screen-sharing application
  ├── Application/session counters ───────────────┐
  └── Per-Viewer TCP_INFO (existing tcpstats.py) ├── Existing Host event queue
                                                  │
Windows read-only telemetry collector             │
  ├── NetAdapter / NetTCPIP PowerShell cmdlets    │
  ├── GetIpStatisticsEx / TCP / UDP APIs          │
  └── Optional WLAN API                           │
                   │                              │
                   └── normalized system snapshot ┘
                                  │
                                  ▼
                   Tkinter GUI thread only
                                  │
                                  ▼
        Application | Transport | Network | Data Link | Physical
```

### 12.3 Threading and lifecycle

- Do not run PowerShell, IP Helper or WLAN calls from a Tkinter callback.
- Do not call system-monitoring commands from `server._capture_loop()` or a TCP reader/writer thread.
- Start one lightweight collector when the Network Stack Dashboard is opened; stop and join it when the dashboard closes.
- Send immutable snapshots through the existing Host event queue. Add one event handler for system telemetry (for example `network_stats`) and update Tk widgets only on the GUI thread.
- Keep the current `stats` event and `TransportDashboard.update_stats()` behavior for per-Viewer data.
- Use one batched PowerShell query for related cmdlets rather than launching a separate process for every field. If measured process-start/CIM overhead is too high, replace only the high-frequency interface-counter path with `GetIfTable2()` through `ctypes`; do not add psutil solely to avoid this integration.
- Configuration and route information changes less frequently than byte/packet counters. Cache it and refresh it on a slower interval.
- Packet capture is an explicit user action and must not run continuously in the collector.

### 12.4 Initial sampling intervals

| Data | Initial interval | Notes |
|---|---:|---|
| Existing application stats | Existing application event cadence | Preserve current behavior |
| Per-Viewer TCP_INFO | Existing stats cadence initially | Do not add another poller for the same sockets without a measured need |
| Adapter counters | 3–5 seconds | Cumulative counters converted to rates |
| IP counters | 5 seconds | Host-wide IPv4 and IPv6 |
| IP configuration/routes/DNS | 30 seconds or on demand | Slow-changing configuration |
| Wi-Fi quality/radio details | 5–10 seconds, optional | Driver-dependent |
| Packet capture | Manual start/stop | Optional and may require elevation |

Intervals are initial design values, not Windows API requirements. Adjust only after measuring CPU, process-start latency and UI responsiveness on the target laptop.

### 12.5 Rate calculation

For cumulative counters:

`rate = (current_counter - previous_counter) / elapsed_seconds`

- Use `time.monotonic()` for elapsed time.
- On the first reading, show the counter total and show rate as `N/A` until a baseline exists.
- If an interface disappears, resets or its counter decreases unexpectedly, reset the baseline and mark the rate unavailable for that sample.
- Track each interface separately by a stable identifier (for example interface GUID/LUID where available), not only by a display name.
- Keep bytes/s and packets/s distinct from the cumulative byte and packet totals.

## 13. Scope labels and interpretation rules

| Scope | Examples | What it means |
|---|---|---|
| Per Viewer connection | TCP_INFO, Viewer endpoint, App RTT, frames and JPEG bytes | The application's specific TCP session |
| Application | Frames/s, encoding time and app payload rate | Work performed by the screen-sharing application |
| Host-wide | GetIpStatisticsEx, GetTcpStatisticsEx2, GetUdpStatisticsEx | All matching Windows networking activity, including unrelated processes |
| Network interface | Get-NetAdapterStatistics / MIB_IF_ROW2 | Traffic and errors counted by that interface; may include OS, virtual and unrelated traffic |
| Wireless link | RSSI/link quality, PHY type, channel and link rates | Driver-reported Wi-Fi association information |
| Captured packet | MAC/IP/TCP/UDP headers and timestamps | Only packets visible in the selected capture and capture mode |
| Simulation | Routing algorithms, CRC, sliding window, MAC access experiments | Results from a configured lab simulator/program, not live laptop telemetry |

The local Host/Viewer test already performed on this laptop used the same host IP on both connection endpoints. It is valid for local TCP/socket testing but does not prove that the screen-sharing traffic crossed the physical Wi-Fi radio or a second machine. The dashboard must not infer physical Wi-Fi traffic from a local self-connection.

## 14. Syllabus topic coverage versus live observability

| BCS502 topic | Dashboard/live evidence | Correct treatment when not directly observable |
|---|---|---|
| Protocol layering, TCP/IP and OSI models (Module 1) | Stack Overview and packet encapsulation view | Explanatory model; show captured packet layers where available |
| Transmission media, guided/unguided/wireless (Module 1) | Adapter type and reported Wi-Fi/Ethernet information | Hardware/driver-dependent; do not claim direct waveform measurement |
| Packet switching (Modules 1 and 3) | Packet/route explanation and captured datagrams | Use simulator/topology for switching behavior and queue/drop experiments |
| Block coding, cyclic codes and CRC-CCITT (Module 2) | Only actual captured/adapter error evidence where exposed | CRC-CCITT coding/decoding is a separate lab demonstration, not an adapter counter |
| Framing, flow/error control, HDLC, MAC access, checksum and PPP (Module 2) | Visible link-layer frame fields and adapter counters | Use an appropriate lab program, trace or simulator for concepts not exposed by the laptop NIC |
| IPv4/IPv6 and routing algorithms (Module 3) | IP configuration, datagram headers, routing table, ping/tracert | DVR/LSR/PVR/RIP/OSPF/BGP/MOSPF need protocol/simulator evidence; a Windows route table alone is not proof |
| UDP/TCP and transport control (Module 4) | Per-Viewer TCP_INFO, TCP endpoints, UDP endpoint/global counters, packet capture | Host-wide UDP must be labeled separately from this TCP-only project |
| Client-server and standard application protocols (Module 5) | Existing screen-sharing client/server and own JSON/JPEG protocol | HTTP, FTP, email, DNS, TELNET and SSH need separate controlled demonstrations if required |

### 14.1 VTU practical component alignment

The official syllabus practical list includes three-node links/queue drops, ping/traceroute and congestion on a six-node topology, Ethernet LAN/congestion-window analysis, CRC-CCITT, sliding window, Bellman-Ford/path-vector routing, TCP socket client-server, UDP datagram client-server, RSA and leaky-bucket congestion control. These are lab/program/simulation activities. The dashboard should provide links or saved evidence for them where useful, but it must not grow into a reimplementation of every lab experiment.

For simulator activities, the syllabus refers to Cisco Packet Tracer and NS-2/NS-3. Use those tools for topology/routing/congestion experiments rather than claiming that a single Windows laptop's live route table represents DVR, LSR, PVR, RIP, OSPF or BGP.

## 15. Implementation phases and acceptance criteria

### Phase 1 — Preserve and complete the existing Transport dashboard

- Preserve current per-Viewer rows and explanation table.
- Expose already-defined `TCP_INFO_v0` fields that are currently not parsed/displayed.
- Keep App RTT and TCP RTT separate.
- Add endpoint/state cross-check using `Get-NetTCPConnection` if needed.
- No protocol changes and no new package.

**Acceptance:** the existing local Host/Viewer test still works; per-Viewer fields show real kernel data or `N/A`; current TCP explanation and GUI behavior remain intact.

### Phase 2 — Add Network Layer and Data Link/adapter telemetry

- Add the small `system_network.py` collector.
- Reuse verified NetTCPIP/NetAdapter cmdlets for address, gateway, DNS, routes, MTU and adapter statistics.
- Add `GetIpStatisticsEx` through `ctypes` for IPv4/IPv6 counters; do not depend on a nonexistent `Get-NetIPStatistics` cmdlet.
- Display adapter counters with interface identity and calculated rates.

**Acceptance:** current laptop's Wi-Fi adapter and virtual adapters are separately identified; rates handle first sample/reset/disconnect; IP counters are identified as host-wide; collection does not block frame sending or Tkinter.

### Phase 3 — Add Physical Layer read-only diagnostics

- Display physical adapter and medium type.
- Add optional Wi-Fi PHY/link information through Native Wi-Fi API where the driver provides it.
- Keep unavailable values as `N/A`.

**Acceptance:** the selected physical adapter is not confused with WSL/Hyper-V/Wi-Fi Direct virtual interfaces; reported link rate is labeled as link rate, not throughput.

### Phase 4 — Add optional capture and protocol evidence

- Add manual Pktmon guidance/availability status.
- Reuse the current Scapy report for IPv4/TCP PCAP files.
- Offer Wireshark/TShark integration only if installation and Npcap availability are verified.
- Preserve ETL evidence when drop/component diagnostics matter.

**Acceptance:** normal sharing does not require elevation; no permanent capture runs; no packet event is reported unless present in the capture.

### Phase 5 — Syllabus demonstration guide

- Map each five-layer tab to the relevant Module 1–5 topics.
- Clearly separate live laptop telemetry from simulator/lab evidence.
- Include only actual results in a saved evidence snapshot.

**Acceptance:** a viva demonstration can explain a real observable for each layer and can clearly state which syllabus concepts require a lab program or simulator.

## 16. Single-laptop validation plan

A second laptop is not required to implement or initially validate this dashboard.

| Test | Procedure | Evidence/limitation |
|---|---|---|
| Application | Run Host and a local Viewer | Validates local application frames, messages and App RTT |
| Transport | Inspect the local established TCP connection on port 5000 and read the Host socket's TCP_INFO | Validates local per-socket TCP statistics; does not prove external Wi-Fi transmission |
| Network | Read IPv4/IPv6 configuration, routes and IP statistics | Host-wide Windows IP stack data |
| Data Link | Read Wi-Fi adapter counters; inspect an available saved/captured packet trace | Adapter counters may include unrelated OS traffic; capture depends on tool/driver |
| Physical | Read physical adapter/link/WLAN data | Driver-reported link/PHY data only |
| Pktmon | Use an elevated terminal for a short manual capture | Pktmon was installed but access-denied in the user's non-elevated terminal |
| Rate calculation | Compare two counter samples while generating ordinary network activity | Rates are for the chosen interface, not necessarily the local Host/Viewer socket |

A local Host/Viewer connection can use the laptop's own assigned IP address at both ends. This is enough to exercise the application and TCP socket, but the physical Wi-Fi counters may not increase for that local exchange. A second-computer test can be added later, but it is not a prerequisite for this dashboard architecture.

## 17. Non-goals

- Reimplementing TCP, UDP, IPv4/IPv6, routing algorithms, Wi-Fi MAC or Ethernet MAC.
- Building a new packet capture/decoder tool.
- Claiming live visibility into CRC-CCITT, HDLC, PPP or routing algorithms when the OS/capture/simulator does not supply that evidence.
- Capturing all user traffic continuously.
- Requiring Administrator rights for application operation.
- Adding mandatory Python dependencies such as psutil, Scapy-as-core, or Wireshark bindings.
- Modifying the existing screen-sharing protocol, port, frame pipeline, permissions or remote-input behavior.
- Editing `ARCHITECTURE_FINAL_v5.md` or `demo/transport_demos.py`.

## 18. Research references

### Official VTU academic source

1. [VTU — 2022 Scheme B.E. CSE syllabus, Scheme of Teaching and Examinations](https://vtu.ac.in/pdf/2022_3to8/5cssch.pdf). Confirms BCS502 Computer Networks in Semester V of the B.E. CSE programme.
2. [VTU — BCS502 Computer Networks syllabus (official CSE syllabus PDF)](https://vtu.ac.in/pdf/2022_3to8/3cssyll.pdf). Checked for course code, Modules 1–5, practical component and course outcomes.

### Microsoft Windows APIs and PowerShell

3. [TCP_INFO_v0 structure](https://learn.microsoft.com/en-us/windows/win32/api/mstcpip/ns-mstcpip-tcp_info_v0) — per-socket TCP fields and `SIO_TCP_INFO` use.
4. [GetIpStatisticsEx](https://learn.microsoft.com/en-us/windows/win32/api/iphlpapi/nf-iphlpapi-getipstatisticsex) — host IPv4/IPv6 statistics.
5. [GetTcpStatisticsEx2](https://learn.microsoft.com/en-us/windows/win32/api/iphlpapi/nf-iphlpapi-gettcpstatisticsex2) — host-wide IPv4/IPv6 TCP statistics using 64-bit counters.
6. [GetUdpStatisticsEx](https://learn.microsoft.com/en-us/windows/win32/api/iphlpapi/nf-iphlpapi-getudpstatisticsex) — host-wide IPv4/IPv6 UDP statistics.
7. [GetIfTable2](https://learn.microsoft.com/en-us/windows/win32/api/netioapi/nf-netioapi-getiftable2) and [MIB_IF_ROW2](https://learn.microsoft.com/en-us/windows/win32/api/netioapi/ns-netioapi-mib_if_row2) — interface table, MAC/interface type, MTU, link rates, bytes, packets, errors and discards.
8. [Get-NetAdapterStatistics](https://learn.microsoft.com/en-us/powershell/module/netadapter/get-netadapterstatistics?view=windowsserver2025-ps) and [NetAdapter module](https://learn.microsoft.com/en-us/powershell/module/netadapter/?view=windowsserver2025-ps).
9. [NetTCPIP module reference](https://learn.microsoft.com/en-us/powershell/module/nettcpip/?view=windowsserver2022-ps), including `Get-NetIPAddress`, `Get-NetIPConfiguration`, `Get-NetIPInterface`, `Get-NetRoute`, `Get-NetTCPConnection` and `Get-NetUDPEndpoint`.
10. [Get-NetTCPConnection](https://learn.microsoft.com/en-us/powershell/module/nettcpip/get-nettcpconnection?view=windowsserver2025-ps) and [Get-NetIPConfiguration](https://learn.microsoft.com/en-us/powershell/module/nettcpip/get-netipconfiguration?view=windowsserver2025-ps).
11. [WLAN_INTF_OPCODE](https://learn.microsoft.com/en-us/windows/win32/api/wlanapi/ne-wlanapi-wlan_intf_opcode) and [WLAN_REALTIME_CONNECTION_QUALITY](https://learn.microsoft.com/en-us/windows/win32/api/wlanapi/ns-wlanapi-wlan_realtime_connection_quality) — driver-supported wireless connection quality and link information.
12. [Pktmon command reference](https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/pktmon), [Pktmon overview](https://learn.microsoft.com/en-us/windows-server/networking/technologies/pktmon/pktmon) and [Pktmon ETL-to-PCAPNG conversion](https://learn.microsoft.com/en-us/windows-server/networking/technologies/pktmon/pktmon-pcapng-support).

### Packet-analysis references

13. [Wireshark WLAN capture guide](https://wiki.wireshark.org/CaptureSetup/WLAN) — Npcap/monitor-mode and adapter/driver conditions for raw 802.11 capture on Windows.
14. [TShark manual](https://www.wireshark.org/docs/man-pages/tshark) — command-line capture-file reading and packet analysis.

### Repository sources reviewed

15. [Repository branch `feat/transport-dashboard`](https://github.com/nishanth-kkj9/screen-sharing-and-system-controling/tree/feat/transport-dashboard), HEAD `e7c7f62bdd10b61aef5dbbfdc03d377a483cf865`.
16. [AGENTS.md](https://github.com/nishanth-kkj9/screen-sharing-and-system-controling/blob/feat/transport-dashboard/AGENTS.md), [README.md](https://github.com/nishanth-kkj9/screen-sharing-and-system-controling/blob/feat/transport-dashboard/README.md), [tcpstats.py](https://github.com/nishanth-kkj9/screen-sharing-and-system-controling/blob/feat/transport-dashboard/src/screenshare/tcpstats.py), [transport_view.py](https://github.com/nishanth-kkj9/screen-sharing-and-system-controling/blob/feat/transport-dashboard/src/screenshare/transport_view.py), [server.py](https://github.com/nishanth-kkj9/screen-sharing-and-system-controling/blob/feat/transport-dashboard/src/screenshare/server.py), [gui.py](https://github.com/nishanth-kkj9/screen-sharing-and-system-controling/blob/feat/transport-dashboard/src/screenshare/gui.py), [EXTENSIONS.md](https://github.com/nishanth-kkj9/screen-sharing-and-system-controling/blob/feat/transport-dashboard/docs/EXTENSIONS.md) and [pcap_report.py](https://github.com/nishanth-kkj9/screen-sharing-and-system-controling/blob/feat/transport-dashboard/tools/pcap_report.py).

---

**End of dashboard architecture proposal.*
