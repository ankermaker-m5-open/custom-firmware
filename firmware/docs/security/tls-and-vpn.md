# TLS, auth, and VPN model

## 🔒 Network invariants — load-bearing, non-negotiable

These are hard rules. Every design decision must be consistent with
them. If a future feature can't work without breaking one of these,
the feature doesn't ship.

1. **Zero ingress from the public internet. Ever.** Neither the
   printer nor the user's backend accepts inbound connections
   originating on the public internet. No port-forwarding. No
   NAT-PMP. No UPnP. No "expose to internet" toggle. Not a build
   flag, not a setting, not an admin override.

2. **All printer-initiated traffic is outbound.** Agent dials out
   to backend (WSS). Agent dials out to OTA URLs when updating.
   Agent dials out to Tailscale/Headscale if that hook is enabled.
   Backend never dials in to the agent over a public route.

3. **All backend-external traffic is outbound.** The backend may
   call out to:
   - Apple APNs (`api.push.apple.com`) — push notifications to iOS
   - Firebase FCM (`fcm.googleapis.com`) — push notifications to Android
   - User's own SMTP server (optional) — email fallback
   - User's own MQTT broker (optional) — Home Assistant integration
   
   All one-way, backend → service. These services deliver to the
   user's device directly; nothing phones home into our network.

4. **Remote user access is user-owned VPN only.** WireGuard,
   Tailscale, Headscale, ZeroTier — their choice. We don't ship a
   VPN, don't run a relay, don't operate any coordination service.
   The one exception: the agent can self-register with an existing
   Tailscale/Headscale tailnet via an auth key provided by the user
   (see `docs/flows/vpn-register.md`). That's egress enrollment, not
   ingress.

5. **"Outbound-only" is not a loophole for ingress.** If a design
   requires a service to be reachable from the public internet to
   work, the design is wrong. Push notifications work because the
   backend *tells* Apple to deliver to the user's phone — the phone
   is where delivery lands, not the backend. The backend is never
   reachable.

6. **If a feature NEEDS ingress to the printer or backend, it
   MUST arrive via the user's own VPN or tailnet — never via a
   public IP route.** Example: a future "server-sent wake" from
   backend → agent, or an app directly reaching the backend's REST
   API — both are LAN or VPN traffic only. The "public internet
   can never reach our endpoints" rule stands; the "endpoints can
   accept connections from authenticated private networks" is where
   ingress lives. In practice this means:
   
   - Backend's TLS listener binds on LAN interfaces only, OR on a
     Tailscale/WireGuard interface (e.g. `100.x.y.z`, `10.x.y.z`).
     If the user has to expose a port on their router firewall to
     make it reachable from their phone, the design is wrong —
     their phone should be on the VPN.
   - Agent's localhost-only debug endpoints are fine; so is a
     future `/_agent/wake` endpoint, provided it binds to the VPN
     interface and never to a public one.
   - No design that wants ingress gets to say "we'll just forward
     the port." The right answer is "we'll put the client on the
     same VPN as the service."

Everything below follows from these.

## Other design principles

1. **No custom crypto.** TLS 1.3 everywhere, standard libraries, no
   homebrew wrappers. Anker's pinned-leaf dance + AES-256-CBC-with-
   static-IV MQTT envelope is the cautionary tale.
2. **One secret per trust boundary.** Clean rotation story.

## Trust boundaries

```
          ┌───── trust A (admin provisions) ─────┐
          │                                       │
    printer agent ◄─── mTLS or bearer ────► backend
          │                                       │
          └── trust B (user, LAN ACL'd) ──┬───────┴── trust C (app, VPN-only)
                                           │                         │
                                           │                         │
                                      slicer (LAN)            iOS app (VPN)
```

## Printer ↔ backend

Two options; ship one, document the other:

### Option A — mTLS

- Backend has a private CA (lived inside `docker-compose`/certs/)
- CA issues two certs: backend server cert + one printer client cert
  per device
- On first boot, admin runs a provisioning script that pushes the
  printer's client cert + private key to `/etc/m5-agent/pki/` (one of
  the few things that need to survive OTAs)
- Every connection validates both sides; no bearer tokens needed

**Pros:** no API key to leak; revocation = reissue CA, bounce agents.
**Cons:** CA lifecycle work; cert expiry; harder for casual ops.

### Option B — long-lived bearer token over TLS

- Backend has a server cert (Let's Encrypt or private CA, user picks)
- Printer has a 32-byte secret token stored in the vault (`backend_token`)
- Agent presents token on WS connect (`Authorization: Bearer ...`)
- Backend validates against a small table

**Pros:** trivial; same pattern as the backend's app auth.
**Cons:** token leakage recovery is "replace the token + reboot".

We ship **Option B** for v1 (simple), add Option A as a config toggle
in Phase 5.

## Slicer ↔ backend (LAN)

- Static API key in slicer's "Moonraker API Key" field.
- Backend serves HTTPS. We ship a doc explaining three CA options
  (user-owned CA, Let's Encrypt via DNS, plain HTTP for dev).
- Backend ALSO enforces source-IP: Moonraker endpoints only accept
  requests from private-RFC1918 ranges by default. Toggleable for
  advanced users.

## Mobile app ↔ backend (over user's VPN)

- Bearer token (Phase 0) → OAuth2 PKCE (Phase 1), same as backend
  project.
- No special-case TLS story; same server cert the slicer sees.
- Backend has a `require_private_source: true` config flag that
  rejects `/api/v1/*` requests whose remote address is a public IP
  (not RFC1918 / CG-NAT / 100.64.0.0/10 Tailscale / configured ranges).
  Default on. We do NOT care what VPN tech the user runs — we only
  care that the request didn't come straight off the public internet.
- **We don't ship a VPN or proxy.** The agent has one Tailscale/
  Headscale self-register hook; everything else is BYO.

## No pinning, no RSA-wrapped session keys

Anker pinned a self-signed leaf cert for MQTT and wrapped a random
AES-256 session key with RSA-OAEP-SHA1 for every OTA. We don't:

- **Pinning** is complex to rotate and buys little vs. a private CA
  with reasonable expiries.
- **Session-key wrapping** matters when you have untrusted
  intermediaries (an app relay you don't control). We have TLS end-
  to-end; the payload is already encrypted.

## Secrets that need to persist across OTAs

- `/etc/m5-agent/vault.sealed`           — bearer token, Wi-Fi password, Tailscale key
- `/etc/m5-agent/pki/*`                  — mTLS material (Option A only)
- `/etc/m5-agent/wifi.json`              — Wi-Fi config (no password)
- `/etc/m5-agent/printer.json`           — SN, name, model, user settings

These live on a persistent partition that the OTA process does NOT
touch. Our OTA replaces `/opt/m5/slot-{a,b}/*`; secrets live under
`/etc/`.

## Threat model (brief)

| Threat | Mitigation |
|---|---|
| Remote attacker scans our IP | No public endpoint; VPN-only for remote |
| LAN attacker intercepts printer→backend | TLS, verified cert |
| LAN attacker brute-forces API key | Rate limit; log + alert on failed auth |
| LAN attacker steals printer client cert | mTLS rotation; cert expiry |
| Compromised agent | Backend's API surface is small; damage = print bricks |
| Supply chain (OTA server compromised) | Ed25519 sig on bundle; agent-pinned pubkey |
| User leaves token in slicer config | API key scoped to slicer endpoints only, not admin |

## What we do NOT defend against (yet)

- Physical access to the printer. Opens the case, reads secrets from
  eMMC. The vault is sealed to device IDs, which stops a copied
  `vault.sealed` from opening elsewhere, but not someone holding the board.
- Rogue firmware signed by a leaked Ed25519 key. Rotate the pubkey
  via normal OTA; document the drill.
