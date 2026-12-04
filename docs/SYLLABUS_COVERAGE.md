# Course coverage: VTU BCS502 Computer Networks (2022 scheme) vs this project

Checked against the whole repository (not only the dashboard). Topic lines come from the BCS502 module list (textbook: Forouzan, *Data Communications and Networking*, 5th ed.). "OS" means the operating system does it and this program only reads its counters; the project deliberately does not reimplement TCP/IP.

| Module | Topic | Where the project shows it | Status |
|---|---|---|---|
| 1 | Protocol layering, TCP/IP suite, OSI | Five layer tabs and the encapsulation strip in the Network Stack Dashboard; the application runs on TCP/IP | Covered |
| 1 | Physical layer media (guided, wireless) | Physical tab: medium, adapter kind, link rate, duplex, Wi-Fi SSID/PHY/channel/rates/quality | Covered (cable type and modulation are not reported by Windows) |
| 1 | Packet switching | Network tab datagram counters, routes; Wireshark demo (`docs/wireshark_demo.md`) | Covered |
| 2 | Framing | The 5-byte `!BI` header (`protocol.py`) frames messages on the TCP byte stream; `demo/transport_demos.py boundaries` shows why it is needed | Covered |
| 2 | Error detection (block codes, CRC, checksum) | TCP/IP checksums verified by the OS; counters for segments/datagrams with errors; the application rejects bad lengths/types/JSON/JPEG (`protocol.py`, tests) | Covered as observation; CRC itself is lab program 4, not part of this project |
| 2 | Flow control, error control, connection-oriented service | OS TCP; Transport tab (windows, in flight, retransmissions, duplicate ACKs); latest-frame slot drops old frames for a slow Viewer; Demo guide steps 4-5 | Covered |
| 2 | HDLC, PPP, random and controlled access | Not applicable to an application over TCP; the Data Link tab shows MAC, state, MTU, per-interface counters, multicast/broadcast frames | Observed only |
| 3 | Network layer services, IPv4 address | Address table with subnet mask, network, class, type; default gateway; DHCP; DNS servers | Covered |
| 3 | IPv4 and IPv6 datagrams | IPv4/IPv6 counters, TTL / hop limit, forwarding, fragmentation, reassembly | Covered |
| 3 | Routing (DVR, LSR, PVR; RIP, OSPF, BGP; multicast) | Routing table with "Installed by"; a PC runs none of these protocols, and a note says so | Observed only (algorithms are lab program 6) |
| 4 | Transport services, ports, multiplexing | One TCP connection per Viewer on port 5000; `demo/transport_demos.py ports` | Covered |
| 4 | UDP | UDP counters and endpoints in the dashboard; `demo/transport_demos.py boundaries` shows datagram boundaries; the project itself uses TCP only | Covered |
| 4 | TCP segments, connections, flow, error, congestion control | Wireshark demo (handshake, FIN, sequence numbers), Transport tab, congestion window and RTT on the Graphs tab; ssthresh is not shown because Windows does not report it | Covered |
| 5 | Client-server programming | `server.py` (Host: server) and `client.py` (Viewer: client) over sockets; application protocol in `docs/EXTENSIONS.md`; dashboard card "Role in the client-server model" | Covered |
| 5 | DNS | DNS server addresses on the Network tab; the UDP endpoints table names standard services by port number (DNS 53, DHCP 67/68, NTP 123, mDNS 5353 ...). The resolver cache (names looked up) is deliberately not shown: it lists websites visited and would be sent to the other computer | Covered, with a privacy limit |
| 5 | HTTP, FTP, e-mail, TELNET, SSH | Not used by this application; the dashboard says so. TELNET and SSH are remote-login protocols; this project's remote control is the same idea over its own protocol | Not applicable |

Labs: 3 (congestion window plot) is the Graphs tab; 7 (TCP client-server) is the project itself; 8 (UDP socket) is the UDP part of `demo/transport_demos.py`. Labs 1, 2, 4, 5, 6, 9 and 10 are separate lab programs and are not part of this project.

Rule kept: the application window prints no module or syllabus names; this mapping lives only in the documentation.
