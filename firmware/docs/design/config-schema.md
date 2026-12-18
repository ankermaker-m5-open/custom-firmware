# Config + secrets schema

How the agent persists configuration and secrets on the M5's Linux
side. All files JSON. Only the agent writes them — users edit via WS
commands only.

## File layout

```
/etc/m5-agent/
  printer.json          # identity + user prefs
  wifi.json             # Wi-Fi config (password lives in the vault)
  trust.pem             # backend TLS trust anchor (public, file)
  tailscale.json        # VPN hook config (auth_key in the vault)
  vault.sealed          # encrypted secrets
  schema-version        # single integer, bumps on breaking schema change

/var/lib/m5-agent/
  state.json            # cached runtime state (last job, mesh)
  jobs/
    <job_id>/
      job.json          # metadata (started, completed, filament_used)
      gcode.gz          # the file we printed (gzipped)
      snapshots/        # timelapse frames
      log.ndjson        # ndjson event log
  logs/
    <service>-current.log  # ndjson, rotated 10 MiB × 3

/opt/m5/
  slot-a/, slot-b/      # agent binaries + assets per OTA slot
  active                # symlink to currently-booted slot
```

**`/etc/m5-agent/`** — config, hand-edited by nobody; backed up on OTA.
**`/var/lib/m5-agent/`** — runtime state; cleared on `factory_reset`.
**`/opt/m5/`** — code; replaced on OTA.

All three survive power loss (ext4 filesystem on `/dev/mmcblk0p11`).

## Permissions

- All `/etc/m5-agent/*` files: owner `m5-agent`, group `m5-agent`, mode `0640`.
- `/etc/m5-agent/vault.sealed`: mode `0600`.
- Agent runs as user `m5-agent` (not root). It `setuid`s to root only for:
  - Binding ports < 1024 (not needed; our agent only makes outbound
    connections)
  - Writing to `/dev/mmcblk0p*` during OTA (we grant via `CAP_SYS_ADMIN`
    from `m5-sv`, scoped tightly)
  - Modifying wpa_supplicant configuration (via `wpa_cli` over the
    control socket)

## File schemas (JSON)

### `printer.json`

```json
{
  "schema_version": 1,
  "identity": {
    "sn":          "${M5_PRINTER_SN}",
    "duid":        "${M5_PRINTER_DUID}",
    "model":       "AnkerMake M5",
    "hw_version":  "V8111 V0.4",
    "display_name":"Living Room M5"
  },
  "prefs": {
    "timezone":            "America/New_York",
    "measurement_units":   "metric",
    "idle_motor_timeout_s": 60,
    "default_bed_temp_c":   60,
    "default_hotend_temp_c":210,
    "auto_power_off":       false,
    "auto_power_off_delay_s": 1800
  },
  "last_known_mesh": {
    "captured_at": "2026-12-08T13:00:00Z",
    "grid_size":   [7, 7],
    "fade_height": 1.0,
    "points": [
      [-0.397, -0.400, ...],   // 7×7 flat
      ...
    ]
  }
}
```

Reserved for later: notification prefs, print-history retention,
accessibility settings.

### `wifi.json`

```json
{
  "schema_version": 1,
  "mode": "station",
  "ssid":  "HomeNet",
  "password_ref": "wifi_password",
  "security": "wpa2",
  "autoconnect": true,
  "static_ip": null
}
```

`password_ref` names the vault entry that actually holds the secret.
`static_ip` is `null` for DHCP or an object `{address, netmask, gateway, dns}` for
static.

### `trust.pem`

Raw PEM. The CA certificate the backend presents. Loaded at agent
startup and used as the ONLY trust anchor for outbound HTTPS/WSS.
Not in JSON because PEM is a standard format and tools expect it.

### `tailscale.json` (optional — absent means hook disabled)

```json
{
  "schema_version": 1,
  "enabled":        true,
  "auth_key_ref":   "tailscale_auth_key",
  "login_server":   "https://headscale.example.com",
  "hostname":       "m5-living-room",
  "advertise_tags": ["tag:printer"],
  "advertise_routes": []
}
```

### `/var/lib/m5-agent/state.json`

```json
{
  "schema_version": 1,
  "last_booted_at":  "2026-12-08T13:37:40Z",
  "active_slot":     "a",
  "current_state":   "idle",
  "last_job_id":     "job_abc123",
  "marlin_handshake": {
    "probe_threshold": 334,
    "hw_version":  "V0.0.0",
    "sw_version":  "V8111_V3.1.25",
    "nozzle_sw":   "2.0.3"
  },
  "tmc_last_currents": [795, 887, 795, 795]
}
```

Agent-written. Not user-edited. Mirrors runtime state so a reboot
can resume sanely without a full Marlin re-interrogation.

## Secrets: the vault

Two or three secrets, never on disk as plaintext:

- `backend_token`      — bearer token for the backend
- `wifi_password`      — current Wi-Fi key
- `tailscale_auth_key` — only if that hook is enabled

They live in one encrypted file, `/etc/m5-agent/vault.sealed`, opened by
`m5-agent` itself. There is no separate keyring daemon and no D-Bus. The key is
derived from the SoC chip ID and the eMMC ID, so a copied file, backup or eMMC
image does not open elsewhere. It does **not** stop someone who already has root
on the printer. Format and reasons: `storage-and-vault-options.md`.

### On provisioning (first-boot)

Agent generates a random bootstrap token at first boot. An operator
hits the LCD "pair" button → the agent prints the token on-screen as
a QR code → the admin workstation scans it + delivers the real
backend bearer token over the first WS connection. The bootstrap
token is one-time and expires on successful pair.

Details for pairing live in a separate doc (`provisioning.md`,
Phase 2 blocker). This schema just reserves `backend_token` in the
vault for the eventual value.

## Config-change flow (write-path)

Only the agent writes config. External change requests come in via
the WS protocol.

```
app                 backend              m5-agent              files/vault  
───                 ───────              ────────              ─────────────
config.set_wifi
  → ──── WS ──────►
                   validate +
                   enforce auth
                   → ───── WS ──────────►
                                        validate payload
                                        acquire config lock
                                        wait for printer idle
                                        atomic write:
                                          wifi.json.new → rename
                                          vault set wifi_password
                                        apply (wpa_cli reconfigure)
                                        release lock
                                        ◄──── WS ─────── event.config_changed
                   ◄──── WS ────────────
  ◄──── WS ──────
```

Properties:

- **Atomic**: temp-file-and-rename. No half-written config.
- **Advisory lock**: `flock` on `/etc/m5-agent/.lock` during any write.
- **State-gated**: wifi changes while printing are rejected; agent
  queues them for idle (user confirmation required).
- **Versioned**: each file bumps its `schema_version`; agent
  validates on read and migrates at startup if needed.
- **Audited**: every change writes a line to
  `/var/lib/m5-agent/logs/config-changes.ndjson`.

## Migration + versioning

- Agent carries code for schema v1..v<current>. Reads any older
  file, writes the current version on save.
- Breaking changes bump `schema_version` AND record a migration in
  `internal/config/migrate.go`.
- First boot of a new agent after OTA runs migrations before touching
  the printer.

## What's explicitly OUT of scope

- No YAML. Humans like it; machines don't. We stay on JSON everywhere
  per your decision.
- No remote vault (secrets stay on the device).
- No key escrow (user who loses their vault can only recover by
  provisioning fresh — SSH key equivalents, nothing fancier).
- No user-facing config files to hand-edit. Admin flows go through
  WS/LCD. If an advanced user wants a "config.toml" file they can
  edit, that's a future RFC.

## Version

v1 — 2026-12-08.
