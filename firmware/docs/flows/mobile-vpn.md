# Flow: mobile app connects over the user's VPN

Core constraint: **no public internet endpoint on the home LAN**. The
mobile app reaches the printer/backend only via a VPN into the home
network. **We don't ship a VPN.** The user brings their own
(WireGuard, Tailscale/Headscale, OpenVPN, ZeroTier, nothing — their
choice).

## What we do ship

One optional hook: the printer can self-register with Tailscale or
Headscale given an auth key. That's the only VPN-aware code in the
agent. See `docs/flows/vpn-register.md` for the hook design.

For every other VPN — or none — the agent and backend simply bind on
their normal ports; the user's network is responsible for keeping
those ports un-exposed to the public internet.

## Typical setup options (user decides)

### User runs Tailscale or Headscale

- Enable the hook from the app (`config.set_tailscale`) with an auth key.
- Printer appears on the tailnet; the mobile app connects via
  MagicDNS (`m5-living-room.<tailnet>.ts.net` or the Headscale
  equivalent). No router config needed.
- Phone VPN state is a phone-OS concern — we don't touch it.

### User runs plain WireGuard

- They set up WG on their router or a Pi. Their phone joins their WG.
- The agent + backend bind on LAN IPs. Nothing from us needed.

### User runs nothing

- Printer only works on the LAN. The mobile app can still be used
  from inside the house. Outside = no access.

## Why not any public web endpoint

- Threat surface shrinks to "whoever is on my VPN". Even if backend
  has a 0-day, no random bot can reach it.
- Avoids maintaining a public-facing auth system to the "I need
  bulletproof password reset" bar.
- No DDoS / abuse / scanning noise in logs.

## What the iOS app requires

- Some reachability from phone to backend (LAN while at home; via the
  user's VPN while remote). Phone-side responsibility.
- Backend's TLS cert trusted (either our own CA, which the app can
  download+pin at first launch; or a Let's Encrypt cert for a
  split-horizon DNS name).
- Bearer token / OAuth credential for the backend's app API.

## What our backend exposes to apps

Only `/api/v1/*` and `/api/v1/app` (WebSocket). No printer-direct routes. No
Moonraker-compat on the mobile path (that's a slicer-facing surface
only, scoped by backend to LAN-origin by default).

## If a user really needs public access

Document the risk; recommend they set up Tailscale/WireGuard on their
side; ship no built-in "expose to internet" toggle and no VPN
concentrator.
