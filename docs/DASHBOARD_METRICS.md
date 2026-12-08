# Dashboard metric catalog

The first part is generated from the running code (a real Host and a real Viewer on loopback, real collector): every metric both sides produced **on the Linux build machine**. Metrics that only exist when a Windows adapter or Wi-Fi interface is found could not be produced there and are listed in the second part from the code **[R]**; they are **[U]**. "Shown on" says which side produces the metric; where Host and Viewer word a label differently, the Viewer wording is in the app (for example Frames received / JPEG data received).

Meaning of the columns:

* **Source** - the API or counter the value really comes from.
* **Scope** - what the number covers: `session` (this connection of this application), `per_connection` (one TCP socket, kernel counters), `application` (this program), `host_wide` (the whole computer, every program), `interface` (one network adapter, every program), `wireless_link` (the current Wi-Fi association).
* A metric that a source cannot supply is shown as **N/A**, **Not supported**, **Permission required** or **Measuring...** with the reason. It is never shown as 0 unless the source returned 0.
* Windows-only sources (`Get-Net*`, IP Helper, Native Wi-Fi, `TCP_INFO`) return real values only on Windows; on the Linux development machine they appear as Not supported / N/A. That Windows behaviour is **[U]**: it needs the student's laptop.

### Application layer

| Metric (id) | Shown on | Unit | Source | Scope | Meaning |
|---|---|---|---|---|---|
| Role in the client-server model (`app.role`) | Host/Viewer | - | Host / Viewer application | application | server (Host) or client (Viewer): the Host listens and serves frames, each Viewer opens the connection. |
| Undecodable frames (`app.bad_frames`) | Viewer | frames | Viewer reader | session | JPEG frames the Viewer could not decode and dropped. |
| JPEG data sent (`app.bytes`) | Host/Viewer | bytes | Host sessions (header + payload) | session | Bytes of those JPEG messages including the 5-byte header. |
| Connected for (`app.connected`) | Viewer | s | Viewer clock | session | Time since the connection was established. |
| Remote control (`app.controller`) | Host | - | Host permissions | application | Which Viewer, if any, currently controls this PC, or has asked to. |
| Frame send rate (all Viewers) (`app.fps`) | Host/Viewer | frames/s | Host stats window | application | Frames per second moved over the connection (all Viewers together on the Host). |
| Frame size (`app.frame_size`) | Host/Viewer | px | Host capture | application | Pixel size of the captured (Host) or decoded (Viewer) frame. |
| Frames sent (`app.frames`) | Host/Viewer | frames | Host sessions | session | JPEG frames written to (Host) or read from (Viewer) the TCP connection. |
| Host endpoint (`app.host`) | Viewer | address:port | Viewer socket | session | Address and port of the Host this Viewer is connected to. |
| Frame data rate (all Viewers) (`app.kibs`) | Host/Viewer | KiB/s | Host stats window | application | Frame data per second, in KiB (1024 bytes). Application payload, not link traffic. |
| Local endpoint (`app.local`) | Viewer | address:port | Viewer socket | session | This Viewer's own address and port on that connection. |
| Listening port (`app.port`) | Host | TCP port | Host application | application | TCP port the Host listens on (fixed by the project). |
| Application RTT (highest) (`app.rtt`) | Host | ms | PING/PONG | session | Highest PING/PONG round trip among Viewers. Includes the Viewer's processing time. |
| Frames replaced before sending (`app.skipped`) | Host | frames | Host Outbox latest-frame slot | session | Frames the Host replaced in a Viewer's latest-frame slot because the Viewer was too slow. |
| Sharing state (`app.state`) | Host/Viewer | - | Host application | application | Whether the Host is sharing, or the state of the Viewer connection. |
| Connected Viewers (`app.viewers`) | Host | count | Host sessions | application | Viewers that have completed JOIN. |
| viewers (`table:viewers`) | Host | table: Viewer, Peer, Connected (s), Frames, Bytes, Skipped, App RTT (ms) | - | - |  |

### Transport layer

| Metric (id) | Shown on | Unit | Source | Scope | Meaning |
|---|---|---|---|---|---|
| viewer_tcp (`table:viewer_tcp`) | Host | table: Connection, State, MSS, TCP RTT (ms), Min RTT (ms), Cwnd (B), Send wnd (B), Recv wnd (B), In flight (B), Retrans (B), Fast retrans, Dup ACKs, Timeouts, Reordered (B), Bytes out, Bytes in | - | - |  |
| Socket bytes received (`tcp.bytes_in`) | Viewer | bytes | TCP_INFO (WSAIoctl SIO_TCP_INFO) | per_connection | Bytes this socket has received. |
| Socket bytes sent (`tcp.bytes_out`) | Viewer | bytes | TCP_INFO (WSAIoctl SIO_TCP_INFO) | per_connection | Bytes this socket has sent (kernel counter, includes retransmissions only if the OS counts them). |
| Connection age (`tcp.conn_ms`) | Viewer | ms | TCP_INFO (WSAIoctl SIO_TCP_INFO) | per_connection | How long the kernel says this connection has existed. |
| Congestion window (`tcp.cwnd`) | Viewer | bytes | TCP_INFO (WSAIoctl SIO_TCP_INFO) | per_connection | Congestion window: how much data the sender may have unacknowledged, chosen by congestion control. |
| Duplicate ACKs received (`tcp.dup_acks`) | Viewer | count | TCP_INFO (WSAIoctl SIO_TCP_INFO) | per_connection | Duplicate acknowledgements received (a sign of loss or reordering). |
| Fast retransmits (`tcp.fast_retrans`) | Viewer | count | TCP_INFO (WSAIoctl SIO_TCP_INFO) | per_connection | Retransmissions triggered by duplicate ACKs instead of a timeout. |
| Bytes in flight (`tcp.in_flight`) | Viewer | bytes | TCP_INFO (WSAIoctl SIO_TCP_INFO) | per_connection | Bytes sent but not yet acknowledged. |
| Minimum RTT (`tcp.min_rtt`) | Viewer | ms | TCP_INFO (WSAIoctl SIO_TCP_INFO) | per_connection | Smallest round-trip time seen on this connection. |
| Maximum segment size (`tcp.mss`) | Viewer | bytes | TCP_INFO (WSAIoctl SIO_TCP_INFO) | per_connection | Largest TCP payload per segment negotiated for this connection. |
| Receive buffer (`tcp.rcv_buf`) | Viewer | bytes | TCP_INFO (WSAIoctl SIO_TCP_INFO) | per_connection | Size of this side's receive buffer. |
| Receive window (`tcp.rcv_wnd`) | Viewer | bytes | TCP_INFO (WSAIoctl SIO_TCP_INFO) | per_connection | Receive window this side advertises to the peer (flow control). |
| Reordered data (`tcp.reordered`) | Viewer | bytes | TCP_INFO (WSAIoctl SIO_TCP_INFO) | per_connection | Bytes that arrived out of order. |
| Retransmitted data (`tcp.retrans`) | Viewer | bytes | TCP_INFO (WSAIoctl SIO_TCP_INFO) | per_connection | Bytes TCP had to send again (error control). |
| TCP round-trip time (`tcp.rtt`) | Viewer | ms | TCP_INFO (WSAIoctl SIO_TCP_INFO) | per_connection | Smoothed round-trip time estimated by the TCP stack from acknowledgements. |
| Send window (`tcp.snd_wnd`) | Viewer | bytes | TCP_INFO (WSAIoctl SIO_TCP_INFO) | per_connection | Send window: the receiver's advertised window (flow control). |
| TCP state (`tcp.state`) | Viewer | - | TCP_INFO (WSAIoctl SIO_TCP_INFO) | per_connection | TCP state machine state of this connection (RFC 9293). |
| SYN retransmissions (`tcp.syn_retrans`) | Viewer | count | TCP_INFO (WSAIoctl SIO_TCP_INFO) | per_connection | SYN segments sent again while opening the connection. |
| Timeout episodes (`tcp.timeouts`) | Viewer | count | TCP_INFO (WSAIoctl SIO_TCP_INFO) | per_connection | Times the retransmission timer expired. |
| TCP timestamps option (`tcp.timestamps`) | Viewer | - | TCP_INFO (WSAIoctl SIO_TCP_INFO) | per_connection | Whether the TCP timestamp option is in use on this connection. |
| Viewer TCP connections read (`tcp.tracked`) | Host | count | TCP_INFO (WSAIoctl SIO_TCP_INFO) | per_connection | Viewer sockets whose kernel TCP_INFO could be read. |
| TCP active opens (`tcpw.active_opens`) | Host/Viewer | count | IP Helper API GetTcpStatisticsEx | host_wide | Connections this computer started (SYN sent). |
| Failed connection attempts (`tcpw.attempt_fails`) | Host/Viewer | count | IP Helper API GetTcpStatisticsEx | host_wide | Connection attempts that failed. |
| Established TCP connections (`tcpw.curr_estab`) | Host/Viewer | count | IP Helper API GetTcpStatisticsEx | host_wide | Connections currently in ESTABLISHED (or CLOSE_WAIT) state on this computer. |
| Connections reset (`tcpw.estab_resets`) | Host/Viewer | count | IP Helper API GetTcpStatisticsEx | host_wide | Established connections that were reset. |
| Segments received with errors (`tcpw.in_errs`) | Host/Viewer | segments | IP Helper API GetTcpStatisticsEx | host_wide | TCP segments received with errors (for example a bad checksum). |
| Segments received (`tcpw.in_segs`) | Host/Viewer | segments | IP Helper API GetTcpStatisticsEx | host_wide | TCP segments received, all programs. |
| Segments received per second (`tcpw.in_segs_rate`) | Host/Viewer | segments/s | IP Helper API GetTcpStatisticsEx, two samples | host_wide | Per-second rate computed from two samples of: TCP segments received, all programs. |
| RST segments sent (`tcpw.out_rsts`) | Host/Viewer | segments | IP Helper API GetTcpStatisticsEx | host_wide | TCP segments sent with the RST flag. |
| Segments sent (`tcpw.out_segs`) | Host/Viewer | segments | IP Helper API GetTcpStatisticsEx | host_wide | TCP segments sent, all programs. |
| Segments sent per second (`tcpw.out_segs_rate`) | Host/Viewer | segments/s | IP Helper API GetTcpStatisticsEx, two samples | host_wide | Per-second rate computed from two samples of: TCP segments sent, all programs. |
| TCP passive opens (`tcpw.passive_opens`) | Host/Viewer | count | IP Helper API GetTcpStatisticsEx | host_wide | Connections this computer accepted. |
| Segments retransmitted (`tcpw.retrans_segs`) | Host/Viewer | segments | IP Helper API GetTcpStatisticsEx | host_wide | TCP segments retransmitted, all programs. |
| Segments retransmitted per second (`tcpw.retrans_segs_rate`) | Host/Viewer | segments/s | IP Helper API GetTcpStatisticsEx, two samples | host_wide | Per-second rate computed from two samples of: TCP segments retransmitted, all programs. |
| udp_endpoints (`table:udp_endpoints`) | Host/Viewer | table: Local endpoint, Process, Service (by port number) | Get-NetUDPEndpoint | - | The service name is a hint from the standard port number (IANA list); empty when the port is not in the short list. |
| UDP datagrams received (`udpw.in_datagrams`) | Host/Viewer | datagrams | IP Helper API GetUdpStatisticsEx | host_wide | UDP datagrams delivered to programs on this computer. |
| UDP datagrams received per second (`udpw.in_datagrams_rate`) | Host/Viewer | datagrams/s | IP Helper API GetUdpStatisticsEx, two samples | host_wide | Per-second rate computed from two samples of: UDP datagrams delivered to programs on this computer. |
| UDP receive errors (`udpw.in_errors`) | Host/Viewer | datagrams | IP Helper API GetUdpStatisticsEx | host_wide | UDP datagrams received with errors. |
| UDP datagrams to a closed port (`udpw.no_ports`) | Host/Viewer | datagrams | IP Helper API GetUdpStatisticsEx | host_wide | UDP datagrams received for a port nobody listens on. |
| UDP datagrams sent (`udpw.out_datagrams`) | Host/Viewer | datagrams | IP Helper API GetUdpStatisticsEx | host_wide | UDP datagrams sent by programs on this computer. |
| UDP datagrams sent per second (`udpw.out_datagrams_rate`) | Host/Viewer | datagrams/s | IP Helper API GetUdpStatisticsEx, two samples | host_wide | Per-second rate computed from two samples of: UDP datagrams sent by programs on this computer. |

### Not shown on purpose

* TCP slow-start threshold (ssthresh): Windows does not report it through `TCP_INFO_v0`, the interface this program reads. The Transport tab says so in a note.
* Frame check sequence / CRC, framing, sliding window, routing algorithms: not observable from software (they are not part of this application).

### Network layer

| Metric (id) | Shown on | Unit | Source | Scope | Meaning |
|---|---|---|---|---|---|
| IPv4 datagrams forwarded (`ip4.forw_datagrams`) | Host/Viewer | datagrams | IP Helper API GetIpStatisticsEx | host_wide | IPv4 datagrams forwarded to another host (routing). Normally 0 on a PC. |
| Fragmentation failures (`ip4.frag_fails`) | Host/Viewer | datagrams | IP Helper API GetIpStatisticsEx | host_wide | Datagrams that needed fragmentation but could not be fragmented. |
| Datagrams fragmented (`ip4.frag_oks`) | Host/Viewer | datagrams | IP Helper API GetIpStatisticsEx | host_wide | Datagrams successfully fragmented to fit an MTU. |
| Received with address errors (`ip4.in_addr_errors`) | Host/Viewer | datagrams | IP Helper API GetIpStatisticsEx | host_wide | Datagrams dropped because the destination address was not valid for this computer. |
| IPv4 datagrams delivered upward (`ip4.in_delivers`) | Host/Viewer | datagrams | IP Helper API GetIpStatisticsEx | host_wide | IPv4 datagrams passed up to a transport protocol. |
| Received but discarded (`ip4.in_discards`) | Host/Viewer | datagrams | IP Helper API GetIpStatisticsEx | host_wide | Datagrams discarded although valid (for example no buffer space). |
| Received with header errors (`ip4.in_hdr_errors`) | Host/Viewer | datagrams | IP Helper API GetIpStatisticsEx | host_wide | Datagrams dropped for a bad IP header (version, checksum, length). |
| IPv4 datagrams received (`ip4.in_receives`) | Host/Viewer | datagrams | IP Helper API GetIpStatisticsEx | host_wide | IPv4 datagrams received on all interfaces, including those later discarded. |
| IPv4 datagrams received per second (`ip4.in_receives_rate`) | Host/Viewer | datagrams/s | IP Helper API GetIpStatisticsEx, two samples | host_wide | Per-second rate computed from two samples of: IPv4 datagrams received on all interfaces, including those later discarded. |
| Unknown protocol (`ip4.in_unknown_protos`) | Host/Viewer | datagrams | IP Helper API GetIpStatisticsEx | host_wide | Datagrams for a protocol this computer does not support. |
| Outgoing discarded (`ip4.out_discards`) | Host/Viewer | datagrams | IP Helper API GetIpStatisticsEx | host_wide | Outgoing datagrams discarded although valid. |
| Discarded: no route (`ip4.out_no_routes`) | Host/Viewer | datagrams | IP Helper API GetIpStatisticsEx | host_wide | Datagrams discarded because no route to the destination was found. |
| IPv4 datagrams sent (requests) (`ip4.out_requests`) | Host/Viewer | datagrams | IP Helper API GetIpStatisticsEx | host_wide | IPv4 datagrams that local programs asked to send. |
| IPv4 datagrams sent (requests) per second (`ip4.out_requests_rate`) | Host/Viewer | datagrams/s | IP Helper API GetIpStatisticsEx, two samples | host_wide | Per-second rate computed from two samples of: IPv4 datagrams that local programs asked to send. |
| Reassembly failures (`ip4.reasm_fails`) | Host/Viewer | datagrams | IP Helper API GetIpStatisticsEx | host_wide | Datagrams that could not be reassembled. |
| Datagrams reassembled (`ip4.reasm_oks`) | Host/Viewer | datagrams | IP Helper API GetIpStatisticsEx | host_wide | Fragmented datagrams successfully put back together. |
| Default gateway (IPv4) (`net.gateway`) | Host/Viewer | address | NetTCPIP cmdlets Get-NetRoute | host_wide | Next hop of the best default route (0.0.0.0/0): where non-local traffic is sent. |
| Connection's local IP (`net.local_ip`) | Host/Viewer | address | connection socket | per_connection | Local IP address of the application's TCP connection. |
| Interface MTU (IPv4) (`net.mtu`) | Host/Viewer | bytes | NetTCPIP cmdlets | interface | Largest IP packet the interface sends without fragmentation. |
| Default time to live (IPv4) (`ip4.default_ttl`) | Host/Viewer | hops | IP Helper API GetIpStatisticsEx | host_wide | TTL this computer puts in IPv4 datagrams it creates; every router subtracts 1. |
| IPv4 forwarding (`ip4.forwarding`) | Host/Viewer | - | IP Helper API GetIpStatisticsEx | host_wide | enabled or disabled: whether this computer forwards IPv4 datagrams (acts as a router). Any other value is omitted, not guessed. |
| IPv6 counters (`ip6.*`) | Host/Viewer | datagrams | IP Helper API GetIpStatisticsEx (IPv6 family) | host_wide | Received, sent, delivered, forwarded, header/address errors, discards, no-route, fragmented, reassembled, plus their per-second rates. Shown only when the computer reports IPv6 statistics; otherwise a note says so. |
| Default hop limit / forwarding (IPv6) (`ip6.default_ttl, ip6.forwarding`) | Host/Viewer | hops | IP Helper API GetIpStatisticsEx | host_wide | The IPv6 equivalents of the two rows above. |
| addresses (`table:addresses`) | Host/Viewer | table: Interface, Address, Prefix, Subnet mask, Network, Class, Type, Family, State, Used by app | - | - | Subnet mask, network, class (IPv4 A-E) and type (loopback, private, link-local, multicast, public ...) are computed from the real address and prefix length with the standard rules; a value that cannot be computed is left empty. |
| neighbors (`table:neighbors`) | Host/Viewer | table: IP address, Link-layer address, State, If | - | - |  |
| routes (`table:routes`) | Host/Viewer | table: Destination, Next hop, If, Metric, Installed by, Family | - | - |  |

### Data Link layer

| Metric (id) | Shown on | Unit | Source | Scope | Meaning |
|---|---|---|---|---|---|
| Interface carrying the connection (`dl.adapter`) | Host/Viewer | - | Get-NetAdapter / Get-NetAdapterStatistics | interface | Network interface that carries the connection. |
| Multicast / broadcast packets received and sent (`dl.rx_multicast, dl.rx_broadcast, dl.tx_multicast, dl.tx_broadcast`) | Host/Viewer | packets | Get-NetAdapterStatistics | interface | Frames addressed to a group of stations (multicast) or to every station (broadcast). A driver that does not report a value shows it as not reported, never 0. The Linux development build reports multicast received only. |
| adapters (`table:adapters`) | Host/Viewer | table: Interface, Medium, State, MAC, Bytes in, Bytes out, In errors, In discards, Out errors, Out discards, In bytes/s, Out bytes/s | - | - |  |

### Physical layer

Signal strength in dBm is **not** shown: the driver gives a quality percentage (`phy.quality`) and any dBm figure would be an estimate, not a measurement.

| Metric (id) | Shown on | Unit | Source | Scope | Meaning |
|---|---|---|---|---|---|
| Medium of the connection's interface (`phy.medium`) | Host/Viewer | - | Get-NetAdapter / Get-NetAdapterStatistics | interface | Physical medium type reported by the driver (NdisPhysicalMedium). |
| Wi-Fi network (SSID) (`phy.ssid`) | Host/Viewer | - | Native Wi-Fi API (WlanQueryInterface) | wireless_link | Name of the Wi-Fi network this adapter is associated with. |
| media (`table:media`) | Host/Viewer | table: Interface, Medium, Kind, State, Receive rate (Mbit/s), Transmit rate (Mbit/s), Duplex | - | - |  |


## Windows-only metrics (read from `netstack_model.py`, not produced on the build machine) [R][U]

Scope for all of them is `interface` (every program using that adapter) unless noted. They appear only when the connection's local IP matches an adapter; otherwise the tab says why.

| Id | Label | Unit | Source |
|---|---|---|---|
| `dl.mac` | MAC address | - | Get-NetAdapter |
| `dl.state` | Interface status | - | Get-NetAdapter |
| `dl.mtu` | Adapter MTU | bytes | Get-NetAdapter |
| `dl.rx_bytes`, `dl.tx_bytes` (+ per-second rates) | Bytes received / sent | bytes, bytes/s | Get-NetAdapterStatistics, rate from two samples |
| `dl.rx_packets`, `dl.tx_packets` (+ rates) | Packets received / sent | packets, packets/s | Get-NetAdapterStatistics |
| `dl.rx_errors`, `dl.tx_errors`, `dl.rx_discards`, `dl.tx_discards` | Errors and discards | packets | Get-NetAdapterStatistics |
| `net.mtu` | Interface MTU (IPv4) | bytes | Get-NetIPInterface |
| `net.dhcp` | DHCP on this interface (Enabled/Disabled; not proof the address came from DHCP) | - | Get-NetIPInterface |
| `net.dns` | DNS servers (IPv4) | address | Get-DnsClientServerAddress |
| `phy.adapter`, `phy.medium`, `phy.kind`, `phy.link` | Hardware, NDIS medium, kind, media state | - | Get-NetAdapter |
| `phy.rx_rate`, `phy.tx_rate` | Negotiated link rate | Mbit/s | Get-NetAdapter (LinkSpeed) |
| `phy.duplex` | Duplex | - | Get-NetAdapter |
| `phy.ssid`, `phy.wlan_state`, `phy.phy` | Wi-Fi network, state, radio PHY type | - | Native Wi-Fi API (`wireless_link` scope) |
| `phy.quality` | Signal quality (driver figure) | % | Native Wi-Fi API |
| `phy.channel` | Channel number | - | Native Wi-Fi API |
| Wi-Fi rx / tx rate | Rates of the current association | Mbit/s | Native Wi-Fi API (Kbps / 1000) |

TCP state words (`tcp.state`) use the 0-based `TCPSTATE` order of `mstcpip.h` (0 CLOSED, 1 LISTEN, 2 SYN_SENT, 3 SYN_RCVD, 4 ESTABLISHED, ...); the numbers follow the documented member order **[I partial]** and need one check on Windows.
