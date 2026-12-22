# RemoteDesk plan (2026-12-22)

Where this file and the older architecture document disagree, this file wins.

## Decisions
| Topic | Decision |
|---|---|
| Stack | C# / .NET 10 / Avalonia 12 (rewrite) |
| Reach | Over the internet, not only the local network |
| Platform | Windows first. Linux and macOS not planned yet |
| Features | Encryption and pairing, H.264 video, clipboard and file transfer, multiple monitors and audio |
| Developer | One person |
| Old app | Python code stays untouched and runnable until the new app matches it |

## How two PCs connect over the internet
Both PCs make an **outgoing** connection to a small relay server that you run. The relay joins the two streams. No router setup is needed.

```
Viewer  --TLS 443-->  Relay  <--TLS 443--  Host
   \___________ inner TLS 1.3, end to end __________/
```

- The inner TLS runs between Viewer and Host, so the relay cannot read screen, input or files. It can still see IP addresses, timing and traffic volume.
- Each install creates its own key. On first pairing both users compare a short code, then each PC pins the other's key. This stops a bad relay from sitting in the middle.
- The Host approves every session. No unattended access.
- Limits: some networks only allow web proxies and will still block this. Video over TCP lags when packets are lost.
- Later, optional: direct peer-to-peer (hole punching) with the relay as fallback. RustDesk works that way (https://rustdesk.com/docs/en/self-host/).

### Relay hosting
- Needs a server with a public address. Oracle's free tier lists 2 ARM cores, 12 GB RAM and 10 TB outbound per month (third-party summary: https://site2us.com/en/servers/oracle-cloud-free-tier). Confirm on Oracle's own pages before relying on it.
- Traffic estimate, assuming 5 Mbit/s video: about 2.25 GB per hour per Viewer.
- The relay needs rate limits and random session IDs from the start, because it is open to the internet.

### Not chosen
- SIPSorcery (.NET WebRTC): its licence adds a use restriction to BSD (https://www.nuget.org/packages/SIPSorcery).

## Projects (add each only when a stage needs it)
`remotedesk/src/RemoteDesk.App` (UI), `.Core` (session rules, protocol, security), `.Windows` (capture, input, audio), `.Relay` (server), `remotedesk/tests/RemoteDesk.Tests`.

## Stages
| # | Build | Done when |
|---|---|---|
| 0 | Fix and freeze the Python baseline | Both fixes merged, tests pass |
| 1 | App shell and session rules | Screens open, state tests pass |
| 2 | Pairing and encrypted direct connection | Two PCs on one network connect; wrong key is rejected |
| 3 | Relay | The same two PCs connect from different networks (home and phone data) |
| 4 | Screen view (JPEG) | Host screen visible in the Viewer through the relay |
| 5 | Mouse and keyboard control | Approve, revoke and held-key release work |
| 6 | H.264 video | Measured better than JPEG on your PCs |
| 7 | Clipboard and file transfer | Host approval, size limits, safe file names |
| 8 | Multiple monitors, then audio | Correct clicks on each monitor; audio stays in step |
| 9 | Installer, signing, release | Clean install and removal on a fresh PC |

The relay comes early (Stage 3) because it is the largest unknown.

## Still to decide before Stage 9
- Licence: open source allows applying to SignPath Foundation for free signing (https://signpath.org/terms). Otherwise a paid certificate.
- Written agreement with your college teammates if any of their work is reused.

## Not yet verified
Capture, H.264 encoder and audio APIs. These get checked at the start of their stages.
