# Dashboard research: sources, syllabus mapping, decisions, limits

Written 28 Nov 2026 for the Network Stack Dashboard (branch `feat/transport-dashboard`, base commit `e7c7f62`). Evidence tags: **[V]** ran here and passed, **[R]** read in the code, **[D]** from documentation only, **[U]** needs the student's Windows laptop or a second computer, **[I]** inference.

## 1. What was researched and what it decided

| Question | Source | Finding | Decision |
|---|---|---|---|
| Per-connection TCP evidence (RTT, windows, retransmissions, state, MSS) | Microsoft [TCP_INFO_v0](https://learn.microsoft.com/en-us/windows/win32/api/mstcpip/ns-mstcpip-tcp_info_v0) [D]; existing `tcpstats.py` [R] | `SIO_TCP_INFO` returns these per socket; Linux has no equivalent in the same shape | Reuse the project's reader and parse the extra fields. Linux returns "not supported", never a made-up number. |
| Host-wide IP / TCP / UDP counters | [GetIpStatisticsEx](https://learn.microsoft.com/en-us/windows/win32/api/iphlpapi/nf-iphlpapi-getipstatisticsex), [GetUdpStatisticsEx](https://learn.microsoft.com/en-us/windows/win32/api/iphlpapi/nf-iphlpapi-getudpstatisticsex) [D] | Built into Windows, no package | `ctypes` calls to `GetIpStatisticsEx`, `GetTcpStatisticsEx`, `GetUdpStatisticsEx` (32-bit counters; labelled host-wide). `GetTcpStatisticsEx2` (64-bit) was not used: the 32-bit calls were enough and simpler. |
| Interfaces, addresses, routes, ARP, MTU | [NetAdapter](https://learn.microsoft.com/en-us/powershell/module/netadapter/?view=windowsserver2025-ps) and [NetTCPIP](https://learn.microsoft.com/en-us/powershell/module/nettcpip/?view=windowsserver2022-ps) modules [D] | Read-only `Get-Net*` cmdlets exist on Windows 10/11 | Two read-only PowerShell batches (link state and configuration; `-NoProfile -NonInteractive`, hidden window, 12 s timeout each, killed on release). `Get-NetIPStatistics` is not used (not in the module reference). |
| Medium of an adapter | [OID_GEN_PHYSICAL_MEDIUM](https://learn.microsoft.com/en-sg/WINDOWS-HARDWARE/DRIVERS/network/oid-gen-physical-medium), [NDIS_MEDIUM](https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/ntddndis/ne-ntddndis-_ndis_medium) [D] | The medium is reported by the driver; modern Wi-Fi reports `Native802_11`, older drivers `WirelessLan`, `0` means unspecified (software adapters) | Full mapping in code; a wired adapter never shows Wi-Fi fields. Numeric values follow the documented enum order **[I partial]**. |
| Wi-Fi SSID, PHY type, signal quality, rates, channel | [WlanQueryInterface](https://learn.microsoft.com/windows/win32/api/wlanapi/nf-wlanapi-wlanqueryinterface), [WLAN_INTF_OPCODE](https://learn.microsoft.com/en-us/windows/win32/api/wlanapi/ne-wlanapi-wlan_intf_opcode) [D] | Signal quality is 0..100 (driver report); rates are in Kbps; availability depends on the driver | Opcodes current-connection and channel number. RSSI is *derived* as -100 + quality/2 and labelled derived. Never shown for a wired interface. |
| Packet-level evidence (Pktmon, Wireshark) | [Pktmon reference](https://learn.microsoft.com/en-us/windows-server/networking/technologies/pktmon/pktmon), [Wireshark WLAN capture](https://wiki.wireshark.org/CaptureSetup/WLAN) [D] | Pktmon needs elevation; raw 802.11 needs monitor mode and driver support | Not built into the dashboard. The notes on each tab say which items need a capture tool; `docs/wireshark_demo.md` and `tools/pcap_report.py` stay the packet route. |
| Telemetry between Host and Viewer | the project's own protocol [R] | One TCP connection, 5-byte `!BI` header, type 1 JSON | Two new JSON message types, feature-negotiated, versioned (section 4). No new port, no new socket, no dependency. |
| psutil, scapy as dependencies | `AGENTS.md` [R] | Runtime packages are fixed: mss, Pillow, PyAutoGUI | Nothing added. [V] `pyproject.toml` unchanged. |

The architecture document's own references (items 1-16 in `DASHBOARD_ARCHITECTURE.md` section 18) were used as the starting list. The official VTU syllabus PDF links in that document could not be read here, so the module mapping below rests on a college copy of the syllabus **[D]** and should be checked against the student's own syllabus copy.

## 2. Syllabus mapping (BCS502 Computer Networks)

The app does not print module numbers; this table is for the viva and the report. The tabs run top-down (Application first) because that is the order a program meets them; the syllabus teaches bottom-up.

| Dashboard tab | Syllabus module **[D]** | What the tab genuinely shows | What it cannot show (and says so) |
|---|---|---|---|
| Physical | Module 1 (introduction, physical layer) | Medium, adapter hardware, negotiated link rate, Wi-Fi SSID / PHY / signal quality / channel | Waveform, cable type, modulation, channel occupancy |
| Data Link | Module 2 | Interface identity, MAC, link state, per-interface bytes, errors, discards | CRC-CCITT, HDLC, PPP, CSMA/CD; frame headers need a capture |
| Network | Module 3 | IP addresses, gateway, MTU, routes, ARP / neighbour cache, host-wide IPv4 counters | Routing algorithms (RIP/OSPF/BGP) - a route table does not prove them |
| Transport | Module 4 | Per-connection kernel TCP evidence (state, RTT, windows, retransmissions, MSS), host-wide TCP/UDP counters | Congestion window is OS sender state, not a packet field |
| Application | Module 5 | This project's own protocol: sessions, frames, rates, PING/PONG round trip | HTTP, FTP, e-mail, DNS, TELNET, SSH are not used by this app |

## 3. Honesty rules (enforced by tests)

1. Every metric carries `source`, `scope`, `unit`, `status`. [V] `tests/test_netstack_model_view.py`.
2. A value the source cannot supply is N/A / Not supported / Permission required / Measuring... with a reason, never 0. [V]
3. Rates need two samples; the first sample says so. A counter that goes down resets the baseline. [V]
4. Host-wide and interface counters are never described as this application's traffic. [V]
5. A loopback or same-IP connection selects no network adapter and the tab says so, instead of showing unrelated adapter numbers. [V]
6. Local, remote, session and interface data are separate panels with separate freshness. [V]

## 4. Telemetry v1 (summary; details in `docs/DASHBOARD_IMPLEMENTATION.md`)

* Negotiated in JOIN (`"features":["ping","telemetry"]`) and JOIN_ACCEPT (`"features":["telemetry"]`). Without both announcements nothing is sent.
* `TELEMETRY_SUBSCRIBE {interval}` (seconds, 1..10, 0 = off) is sent when a dashboard opens and re-sent on every (re)connect. `TELEMETRY {version, seq, role, data}` carries the sender's own data only.
* The receiver sanitises everything (depth, key count, item count, string length, finite numbers), accepts at most one message per 0.5 s, and ignores telemetry it did not ask for. Bad telemetry never closes a session. [V] `tests/test_telemetry.py`, `tests/test_telemetry_wire.py` (real sockets).
* Sending is best-effort through `Outbox.put_control_soft`: a busy queue skips the send, and the message is dropped, not retried. A message is about 14-18 KB (limit 40 KiB) every 2 s and uses the same writer as frames, so it adds a small, bounded amount of send time; it was not measured on a real network **[U]**. [V] queue behaviour
* The Host builds a separate payload per Viewer, so a Viewer sees only its own row in the Viewers table plus a total count; the Application-tab session totals (Viewers connected, frame and data rates) cover all Viewers. "Share my machine details" sends `{"withheld": true}` instead. Sharing is **on by default**: a subscribing Viewer receives the Host's MAC addresses, neighbour table, UDP process names and Wi-Fi name; untick the box to withhold them. [V]
* Freshness is judged by the receiver's own monotonic clock, so the two computers' clocks need not agree. [R]

## 5. Limits and what still needs the laptop

* **[U] Windows sources.** PowerShell property names, IP Helper structs, Native Wi-Fi calls and `TCP_INFO` could not run on the Linux build machine; they are covered by synthetic fixtures that are labelled synthetic. First run on Windows: open the dashboard, press **Copy this computer** and paste it into a file; it lists every metric with its status and the reason when a source failed.
* **[U] Cost.** The collector's CPU cost with PowerShell on the student's laptop was not measured; periods are 5 s (link, API) and 30 s (configuration), and a slow job backs off to at least 4x its own duration.
* **[U] Second computer.** Remote-panel freshness, reconnect and "withheld" were exercised over loopback with a real Host and Viewer **[V]**; a real two-machine run still needs two computers.
* **[U] Appearance.** Fonts and DPI scaling were checked under Linux/Tk only.
* **Not built:** Pktmon/PCAP diagnostics area, IPv6 counters on screen, per-interface history charts.
* Known limits found in review: interface rates divide by the job start time while PowerShell reads counters somewhere inside a 1-4 s run, so a rate can be off by a fraction; `release()` waits up to 3 s on the GUI thread; the neighbour, address, adapter and OS-TCP tables are cut at 16-24 rows; a disconnected remote entry is kept until the window closes.
* Interface selection uses the connection's local IP; on a laptop with two active adapters carrying the same IP this could pick the wrong one **[I]**.
