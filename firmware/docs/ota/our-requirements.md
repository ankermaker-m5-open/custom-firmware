# Safety invariants for our OTA

What `m5-agent`'s OTA module MUST do, mapped to what Anker's
pipeline does (and where we deliberately do better or differ).

Format for each invariant:
- **Invariant** (what we must guarantee)
- **Anker's position** (do they do it? If not, what's the gap?)
- **Our implementation** (how we guarantee it)

## 0. Scope: touch only what the bundle contains

- The manifest lists only changed components. Anything not listed is not read,
  written or rebooted.
- Most bundles contain only our programs and go to `/opt/m5/slot-{a,b}`
  (`../flows/ota-update.md`). §3.1 applies only to the rare system image.
- **No Marlin or nozzle flashing before v1.00.** §3.2, §3.4 and §3.6 are kept as
  requirements for later.

## 1. Package integrity

### 1.1 — SHA-256 per component
- **Invariant:** every binary in the OTA bundle carries a SHA-256
  that the agent verifies before writing it to any target.
- **Anker's position:** MD5 only. MD5 is broken for adversarial
  tampering but adequate for accidental corruption. They also layer
  an RSA signature on `ota_update.in`, which effectively re-hashes
  the manifest.
- **Our implementation:** SHA-256 in the manifest, verified at
  three points: after download (full bundle), after unpack (per
  file), immediately before each per-component flash write.

### 1.2 — Ed25519 signature on the manifest
- **Invariant:** the bundle manifest is signed; the agent carries
  a pinned public key.
- **Anker's position:** RSA-PKCS1v15-SHA256 on `ota_update.in`
  against `/usr/bin/fw_pub_key.pem`. Solid but complex key
  management on their end.
- **Our implementation:** Ed25519 detached signature of the
  manifest file. Smaller, simpler, modern. Public key compiled
  into the agent binary; rotate by shipping a new agent via OTA.

### 1.3 — Encryption is optional
- **Invariant:** we don't force bundle encryption. If the user
  distributes bundles over HTTPS, the TLS layer provides
  confidentiality.
- **Anker's position:** mandatory AES-256-CBC encrypt + RSA-OAEP
  wrap of the session key. Historical choice; makes sense for
  a public CDN.
- **Our implementation:** backend serves bundles over TLS to the
  agent; signature protects integrity. If a user wants encrypted-
  at-rest bundles, we ship a sidecar wrapper (future).

## 2. Printer state must be safe to flash

### 2.1 — Not currently printing
- **Invariant:** OTA refuses to proceed if a print job is active.
- **Anker's position:** no such check. [See brick-vectors §Power
  loss for the timing risks.]
- **Our implementation:** agent queries the job state before
  starting any flash stage. Users can only trigger an OTA from
  the idle state.

### 2.2 — Nozzle temperature below threshold
- **Invariant:** nozzle must be < 150 °C before any Marlin or
  nozzle flash.
- **Anker's position:** no check.
- **Our implementation:** agent polls `M105` before starting;
  refuses if > 150 °C. On completion, also waits for nozzle to
  cool before releasing the print lock.

### 2.3 — Bed cool enough
- **Invariant:** bed < 60 °C for Marlin/nozzle updates.
- **Anker's position:** no check.
- **Our implementation:** same as 2.2 but for M140/M190 target.

### 2.4 — Motion queue drained
- **Invariant:** before any Marlin flash, agent sends `M400`
  equivalent and waits for Marlin to report `ok`.
- **Anker's position:** implicitly handled by `xs_uart_send_stop_
  update` + reboot, but this is more invasive.
- **Our implementation:** gentle drain first; only reboot into
  bootloader after a clean idle.

## 3. Per-component rules

### 3.1 — x2000 (Linux)
- **MUST** write to the inactive slot only. Determine active slot
  by reading `/dev/mmcblk0p5` first.
- **MUST** verify the write by hashing the exact byte range written.
- **MUST** flip the ota pointer last, atomically (single 1 MiB
  write).
- **MUST** arm a boot-success watchdog (see §5) before the pointer
  flip.

### 3.2 — Marlin main firmware
- **MUST** save the current Marlin firmware to disk before writing
  the new one. Our bundle format: `<slot-A>/bin/marlin.bin.prev`
  copied from the running printer.
  - Agent cannot read the Marlin board's flash via UART (no `read`
    primitive in `xs_uart_*`). Instead, we keep the previous
    bundle's `marlin.bin` as the rollback source.
- **MUST** verify the new firmware boots by:
  1. Jump into it (`xs_uart_send_jump_to_marlin`).
  2. Wait up to 10 s for the `V8111_V<ver>` version line in
     response to a boot handshake probe.
  3. If no response or wrong version, reboot the Marlin board
     (`xs_uart_send_reboot_backend_device`) and re-flash the
     backup.
- **MUST** restore the Marlin EEPROM config (see 3.6).

### 3.3 — mlboot (Marlin bootloader) — NEVER FLASHED by m5-agent

**Policy: the agent does NOT include mlboot flashing code at all.**

Reasoning:
- Our OTA writes Marlin main firmware through mlboot's existing
  `xs_uart_send_*` protocol. We're a client of mlboot; we don't
  need to be mlboot.
- Signature verification of the main firmware lives at the Linux
  side (`update_cfg_file_verify` in `upgrade_app`, already
  patched). mlboot itself does not gate-check our firmware; it
  accepts whatever the host sends over the flash protocol.
- The only reason to replace mlboot would be to swap Anker's RC4
  UART-channel encryption for our own, which buys us ~nothing
  against the brick risk.
- Any mlboot updates Anker publishes (via `upgrade_tmp/mlboot/`)
  are ignored by our bundle format — their mlboot is fine.

Zero code = zero brick vector. The bundle manifest schema does
not even expose a `mlboot` component.

If a future need forces an mlboot flash (security vulnerability,
etc.), we ship a one-off standalone utility separate from the
agent. It won't be in the normal OTA path.

### 3.4 — Nozzle main firmware

**Phase scope: NOT in v1. Lands in Phase 4+ per
`docs/features/roadmap.md`.**

Rationale for deferring:
- Stock nozzle firmware v2.0.3 is working and sufficient.
- We don't have nozzle source (not in Anker's GPL drop) — we'd
  ship binary passthroughs only.
- Flashing the nozzle requires Marlin to be in bootloader mode,
  which means our agent coordinates a two-step flash (first send
  Marlin to boot, then relay nozzle firmware through it). More
  state to get right.

When it DOES land (Phase 4+), the requirements:

- **MUST** route through Marlin's UART gateway. Marlin has to be
  in bootloader mode at the time.
- **MUST** keep a nozzle firmware backup on disk.
- **MUST** verify by querying `M3011 S1` after flash + reset.
- **MUST** reset the nozzle board explicitly (Anker does it
  with `M3003 V<threshold>`; only ever send back the value just read) so the version query returns the live new
  firmware, not the power-off stub.

Likely trigger for actually building this:
- Anker ships a newer stock hotend with firmware >2.0.3
- A user replaces their hotend and needs to update the firmware
  on the fresh board to match the Marlin side

### 3.5 — Non-essential components (boost, button, mtbox, calibr)
- **MAY** be absent from our bundle entirely. If present, the agent
  skips unless the physical hardware is detected.

### 3.6 — Marlin EEPROM
- **MUST** be read-cached before any Marlin flash:
  - `M3003`  → nozzle probe threshold + fireproof ADCs (V/A0/A1)
  - `M3035`  → hotend profile
  - `M3034`  → clogged-nozzle detection config
  - `M3032`  → nozzle-as-probe offset
  - `M3033`  → bed-leveling temp
  - `M851`   → Z-probe offset
  - `M900`   → linear-advance K
  - `M906/M913/M914` → TMC currents
  - `M420 / M421` → mesh (per-point)
- **MUST** be re-written after the flash, in the same order the
  factory handshake uses.
- **MAY** advertise a new agent version that requires re-leveling;
  user is prompted via LCD/app.

## 4. Atomicity + resumability

### 4.1 — Stage files, not inline writes
- **Invariant:** every binary that will be flashed sits on disk as
  a complete, hash-verified file before the flash protocol starts.
- **Anker's position:** matches — they use `.bin.tmp` + rename.
- **Our implementation:** same, under `/etc/m5-agent/ota-stage/`.

### 4.2 — Per-stage persistence
- **Invariant:** if the OTA is interrupted by a crash/reboot/power
  loss, the agent on next boot can tell:
  1. What stage was in progress
  2. Which components had completed
  3. Whether rollback is needed
- **Anker's position:** no evidence of this; stage resumption
  looks absent.
- **Our implementation:** JSON state file at
  `/etc/m5-agent/ota-state.json` written before each stage
  transition. On boot, the agent reads it and either resumes,
  rolls back, or declares the OTA done.

### 4.3 — Idempotent writes
- **Invariant:** re-running a stage must produce the same result
  (so a retry after a crash is safe).
- **Our implementation:** every write operation hashes its target
  before writing; skips if hash already matches intended state.

## 5. Boot-success watchdog (x2000 rollback)

- **Invariant:** if the new slot doesn't mark itself healthy within
  180 s of boot, it is reverted. `../design/boot-and-services.md`
  §The boot watchdog is the authoritative design.
- **Anker's position:** no such mechanism visible. Their only
  recovery is manual (SPL pads + pyflash).
- **Our implementation:**
  - The agent writes `/var/lib/m5-agent/boot-ok/<slot>-<version>`
    once healthy.
  - `m5-bootwatchdog`, started from `S60`, waits for that marker
    and reverts if it never appears. It is standalone, so an
    agent-level bug cannot break it.

## 6. Signed bundle format

Our bundle is a `.tar.gz` with:

```
m5-firmware-v<version>.tar.gz
├── manifest.json            # version, components[], sha256s, compat
├── manifest.json.sig        # Ed25519 detached sig
├── x2000/
│   ├── kernel.bin
│   └── rootfs.squashfs
├── marlin/
│   └── marlin.bin
└── nozzle/                  # Phase 4+
    └── nozzle.bin
```

`manifest.json` shape:

```json
{
  "schema_version":   1,
  "bundle_version":   "0.5.0",
  "build_time":       "2026-12-08T...Z",
  "min_agent_version":"0.4.0",
  "components": [
    {
      "name":       "x2000",
      "file":       "x2000/kernel.bin",
      "sha256":     "...",
      "target":     "inactive-slot",
      "flash_mode": "dd"
    },
    {
      "name":       "marlin",
      "file":       "marlin/marlin.bin",
      "sha256":     "...",
      "target":     "stm32-main",
      "flash_mode": "xs_uart"
    },
    ...
  ],
  "compatibility": {
    "requires_marlin": ">=3.1.25",
    "requires_nozzle": ">=2.0.0"
  }
}
```

## 7. What we explicitly do NOT do

- **Flash anything over an unauthenticated channel.** Agent only
  accepts bundles from the backend it's provisioned to trust.
- **Flash during an active print.** Even a user-initiated OTA
  waits for the print to finish.
- **Flash mlboot, ever.** There is no flag and no manifest field (§3.3).
- **Flash nozzle bootloader.** Not even exposed in the manifest
  schema.
- **Re-use Anker's RSA key for signing.** We ship our own Ed25519
  key, pinned in the agent binary.
- **Update our own agent-watchdog binary via OTA.** Treated as
  immutable; only re-flashable by a full system reflash.

## 8. Testing posture

Every new bundle must pass, before being published:
- Local emulator tests (TODO: build a Marlin sim that speaks
  `GCP_CMD_*` and the full `xs_uart_*` protocol so OTA round-trip
  can be tested in CI)
- Real-printer soak test against last-known-good bundle
- Rollback drill (deliberate bad flash → verify watchdog reverts)

## 9. Minimum set of M-codes the agent must speak to drive OTA

From the catalog (see `docs/marlin/anker-custom-mcodes.md`):

| M-code | Role in OTA |
|---|---|
| M105   | nozzle / bed temp check (§2.2, §2.3) |
| M114   | motion position (§2.4) |
| M400   | wait for moves to complete (§2.4) |
| M3003  | probe threshold read/restore across Marlin flash (§3.6) |
| M3004  | nozzle firmware version readback (§3.4) |
| M3011 S0 | Marlin bootloader version banner |
| M3011 S1 | nozzle firmware version (post-reset) |
| M3034  | clogged-nozzle config save/restore (§3.6) |
| M3035  | hotend profile save/restore (§3.6) |
| M420 / M421 | mesh leveling save/restore |
| M500 / M501 | EEPROM write / read (if present) |
| M851   | Z-probe offset |

Plus the `xs_uart_*` / `GCP_CMD_*` protocol for all non-M-code flash
operations. This is a lot of surface; the agent's OTA module needs
its own test harness.
