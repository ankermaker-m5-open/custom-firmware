# Flow: register the printer with Tailscale / Headscale

We don't ship a VPN. We ship a **hook** so a printer can join the
user's existing Tailscale tailnet or self-hosted Headscale instance
with a single auth key at provisioning time. Everything else is the
user's responsibility.

## Why this hook (and only this hook)

- Tailscale + Headscale have the same client wire protocol and the
  same client binaries. Supporting one gets us the other for free.
- An auth-key flow is unattended. No OAuth dance, no TTY prompt, no
  QR code to scan on a printer with no keyboard.
- Users who run WireGuard directly, OpenVPN, ZeroTier, or nothing at
  all are unaffected — the hook is opt-in.

## What the agent needs to know

Stored in `/etc/m5-agent/tailscale.json`; the auth key itself lives in the
vault. Schema: `../design/config-schema.md` §`tailscale.json`. Set it with
`config.set_tailscale`.

- `login_server` is required only for Headscale.
- `hostname` defaults to the printer's hostname.
- `advertise_routes` is off by default because it changes routing semantics.

We generate none of these values; the user pastes an auth key
they got from their Tailscale admin console or `headscale preauthkeys
create`. Same key format for both.

## What the agent does at boot

```
1. read /etc/m5-agent/tailscale.json
2. if !enabled → nothing. Not even `tailscaled` starts.
3. if enabled:
     3a. ensure /var/lib/tailscale exists (state dir)
     3b. ensure `tailscaled` is running (started by `m5-sv`)
     3c. check `tailscale status --json` — already joined?
     3d. if not: `tailscale up --auth-key="$KEY" \
                  --login-server="$SRV" \
                  --hostname="$H" \
                  --advertise-tags="$TAGS" \
                  --reset`
     3e. log result; DO NOT wedge on failure. The printer must still
         work on the LAN if the tailnet is unreachable.
```

The agent does **not** maintain the tunnel — `tailscaled` does. We just
drive the one-time enrollment.

## What ships in the OTA bundle

- Nothing in the base rootfs: it has no room. `tailscaled` + `tailscale`
  (`GOARCH=mipsle`) ship as an optional feature pack on `/usr/data`, started
  by `m5-sv` when enabled (`../design/boot-and-services.md`).
- The agent's hook code (~100 lines of Go) that reads the config,
  shells out to `tailscale up` once, reports status upstream.

Feature-pack size: ~15 MiB stripped for `tailscaled`, ~2 MiB for the CLI.

## Kernel prerequisites (one-time check)

- `/dev/net/tun` must exist. If the M5 Buildroot kernel doesn't ship
  `CONFIG_TUN=m`, we need a kernel rebuild. First thing to verify on
  a live M5: `ls -la /dev/net/tun`. If missing, we either ship a kmod
  (if Anker left modules buildable) or defer this feature until we
  rebuild the kernel.

## What if the user runs regular WireGuard?

Nothing from us is needed. They set up their WG server on the router
or a Pi, they install WG on the phone, they add the printer's LAN IP
to the `AllowedIPs`. The printer never knows there's a VPN.

## What if the user runs nothing?

The printer still works. Local LAN only. The mobile app only works
when the phone is on the same LAN (or the user uses their phone's own
"home VPN" feature, which is a phone-OS concern we stay out of).

## Non-goals

- Running our own coordination server.
- Proxying connections for users who don't want to run a VPN.
- Automatic key rotation. Users can regenerate an auth key and update
  `/etc/m5-agent/tailscale.json`; the agent re-enrolls on next boot
  or agent restart.
- Reauth flows (OAuth device code, SSO). An auth key is the simple
  path.

## What the mobile app sees

The same backend endpoints it always sees. The app has no idea
there's a VPN — it just talks to a hostname (`m5-living-room.lan` or
`m5-living-room.<tailnet>.ts.net`) that resolves differently
depending on whether the phone is at home or roaming on the tailnet.
MagicDNS, Tailscale's built-in name resolution, works out of the box
for the latter case.
