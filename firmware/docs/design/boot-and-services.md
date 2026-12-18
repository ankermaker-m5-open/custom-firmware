# Boot + services

How the Linux side comes up on the M5 and how our userspace is
supervised. SysV init with a tiny Go supervisor on top. Software-only
boot-success watchdog (u-boot doesn't help us — see §Watchdog).

## Boot sequence

```
power on
  │
  ▼
┌──────────────────────┐
│ Ingenic SPL          │ reads ota partition (mmcblk0p5)
└──────┬───────────────┘   decides: boot `kernel` (slot A) or `kernel2` (slot B)
       │
       ▼
┌──────────────────────┐
│ u-boot proper        │ loads xImage from the chosen slot's kernel partition
└──────┬───────────────┘
       │
       ▼
┌──────────────────────┐
│ Linux kernel         │ mounts /dev/mmcblk0pN (chosen rootfs) via squashfs
└──────┬───────────────┘
       │
       ▼
┌──────────────────────┐
│ Buildroot /sbin/init │ reads /etc/inittab → runs /etc/init.d/rcS
└──────┬───────────────┘
       │
       ▼
┌──────────────────────┐
│ /etc/init.d/rcS      │ runs S01..S99 in order
└──────┬───────────────┘
       │
       │  S10mdev               udev-lite
       │  S11module_driver      kernel modules (camera, lcd, wifi, buzzer, …)
       │  S20urandom            entropy
       │  S21mount_mmc_ext4     mounts /usr/config + /usr/data
       │  S22override_mqtt_cert (legacy, becomes no-op in our build)
       │  S40network            ifconfig lo up
       │  S43/44 wifi_bcm       Broadcom Wi-Fi bringup
       │  S60m5-bootwatchdog    ← NEW. Backgrounded, so it never delays S65.
       │  S65m5-sv              ← NEW. The Go supervisor.
       │  S90usb                USB gadget (adbd for dev builds; disabled in prod)
       ▼
   (user-visible: LCD shows boot progress)
```

Our additions: S60 and S65, plus a mount step: `/etc/m5-agent`,
`/var/lib/m5-agent` and `/opt/m5` live on the ext4 data partition (p11)
and must be bind-mounted right after S21, because the rootfs is
read-only squashfs. Everything else stays stock Buildroot behavior. Legacy S22 becomes a no-op in the custom rootfs (no need to
bind-mount Anker's MQTT cert when there's no Anker userspace).

## Rootfs budget

> **Eased 2026-12-11:** our programs live in `/opt/m5` on the data partition,
> so they no longer count against the 64 MiB rootfs. Only `m5-sv` and
> `m5-bootwatchdog` must stay in the rootfs, so the printer can still recover if
> the data partition is damaged. The table below is the old all-in-rootfs sum.

Measured against the 64 MiB rootfs partition (same as Anker's). All
sizes approximate; actual build may differ ±15%.

| Component | Size |
|---|---|
| Buildroot kernel + minimal userspace (BusyBox, libc, glibc, Wi-Fi blobs, kernel modules, etc.) | ~45 MiB |
| `m5-sv` (Go supervisor)             | ~100 KB |
| `m5-agent` (Go, main daemon)        | ~10 MiB with `-s -w`; ~4 MiB with UPX |
| `m5-lcd` (C + LVGL + Go shim)       | ~2 MiB (LVGL static, stripped) |
| `m5-bootwatchdog` (Go, tiny)        | ~500 KB |
| Optional: `tailscaled + tailscale`  | ~17 MiB (stripped); ~8 MiB UPX'd |
| **Sum without tailscale**           | **~61 MiB** (3 MiB headroom) |
| **Sum with tailscale (UPX'd)**      | **~69 MiB** (overflow — see below) |

**Tailscale fit**: with `go build -trimpath -ldflags='-s -w' -tags=small` + UPX, both binaries compress to ~8 MiB combined. That lands us at ~65 MiB which is still over. Options if we insist on bundling it in the rootfs:

1. **Don't bundle it in the base rootfs.** Ship `tailscaled` + `tailscale` via a separate OTA "feature pack" that lives on `/usr/data` (7 GiB ext4, plenty of room). Agent loads them dynamically if `tailscale.json` is present.
2. **Bundle only when tailscale is enabled**, via a build flag. Default rootfs excludes.

Default recommendation: **option 1** — `tailscaled` lives on `/usr/data`, agent detects + starts it. Keeps the base rootfs lean.

## The Go supervisor (`m5-sv`)

A ~100-line Go binary that starts at S65 and manages the two user
services. Replaces the parts of systemd we actually need, costs ~1000×
less space.

### Responsibilities

- Start services in dependency order, wait for each to signal "ready."
- Restart on crash with backoff (1 s → 2 s → 4 s → 60 s cap).
- Collect stdout/stderr → `/var/lib/m5-agent/logs/<svc>-current.log`
  (rotated at 10 MiB, 3 generations).
- Forward SIGTERM/SIGHUP to children on signal.
- Report service state to the agent via a Unix socket at
  `/run/m5-sv.sock` (agent can read, cannot modify).

### Service graph

```
m5-agent     (starts first; opens the vault itself)
    │
    └─► m5-lcd      (depends on m5-agent; connects to /run/m5-agent/lcd.sock)

m5-bootwatchdog  (oneshot — see Watchdog section;
                           actually started EARLIER at S60, not from supervisor,
                           so it runs before anything else)
```

The LCD process depends on the agent because its IPC socket is
created by the agent. If the agent dies, the LCD stays running
(shows "Reconnecting…" overlay) but can't do anything new until
the socket reappears. The supervisor restarts the agent; LCD
reconnects automatically. See `docs/design/lcd-ipc.md` for the
reconnect protocol.

### Supervisor config — `/etc/m5-sv.json`

```json
{
  "services": [
    {
      "name":       "m5-agent",
      "cmd":        ["/opt/m5/active/bin/m5-agent"],
      "user":       "m5-agent",
      "group":      "m5-agent",
      "ready_check": {"socket_exists": "/run/m5-agent/lcd.sock"},
      "ready_timeout_s": 15,
      "restart":    "on-failure",
      "restart_backoff": [1, 2, 4, 8, 16, 32, 60]
    },
    {
      "name":       "m5-lcd",
      "cmd":        ["/opt/m5/active/bin/m5-lcd", "--socket", "/run/m5-agent/lcd.sock"],
      "user":       "m5-agent",
      "group":      "m5-agent",
      "depends_on": ["m5-agent"],
      "restart":    "always",
      "restart_backoff": [1, 2, 4, 8, 16, 32, 60]
    }
  ],
  "log_dir": "/var/lib/m5-agent/logs"
}
```

## The boot watchdog (`m5-bootwatchdog`)

Separate from `m5-sv`. Starts at **S60**, before the supervisor, with
no dependencies. **The init script must background it:** it waits up to
180 s for a marker only the agent can write, so running it in the
foreground would block S65 and revert every first boot. Standalone binary; nothing on the agent side can
break it.

### Protocol

```
on boot:
  slot = read /opt/m5/active symlink target        # "slot-a" or "slot-b"
  marker = /var/lib/m5-agent/boot-ok/<slot>-<agent_version>

  # A programs-only update reverts the symlink; a system-image update
  # reverts the ota pointer. The installer records which one it was in
  # /var/lib/m5-agent/ota-state.json.

  if marker exists:
    exit 0                         # boot was previously confirmed good
  else:
    wait up to 180 s for marker to appear
    if appears → exit 0
    if timeout:
      if last update was programs-only:
        point /opt/m5/active → the other slot
      else:
        write ota partition pointer → the other system slot
      sync
      reboot
```

Agent writes the marker after:
1. Initial WS handshake with backend succeeds, OR
2. 60 s of uptime with no fault, whichever comes first.

(The 60s fallback handles the "no backend connectivity on first boot"
case — we still mark boot as OK if the agent is cleanly running.)

### What the watchdog catches

✅ **Agent crashes repeatedly on new slot** → supervisor can't keep it alive → marker never written → revert.
✅ **New slot's init fails to reach S65** → marker never written → revert.
✅ **Kernel boots but userspace hangs** → same path → revert.

### What the watchdog DOES NOT catch

❌ **Kernel panic on new slot** — Linux never comes up at all, so our userland watchdog never gets a chance to run. In this case:
- u-boot would need to detect boot failure (we confirmed bootcount is NOT compiled in — see §u-boot findings)
- Recovery = `unmodified-backup/revert_to_factory.sh` from the admin host
- Flagged as a residual risk in the OTA brick-vectors doc

❌ **Hardware fault** (eMMC dies, STM32 won't boot) — out of scope.

### u-boot findings (2026-12-08)

Grepped Anker's u-boot (first 1 MiB of eMMC, `pre_gpt.bin`) for
bootcount / altbootcmd / bootlimit / try_cnt / reset_counter /
boot_slot_select. **Zero hits.** Anker's u-boot does not have the
standard mainline auto-rollback feature compiled in.

Options considered + rejected:

1. **Patch u-boot to add bootcount** — same brick class as mlboot. Not worth it.
2. **Use the `ota` partition (p5) for a bootcount field** — would require u-boot to read + write it, which it doesn't do. Would need a shim between SPL and Linux, large surgery.
3. **Rely on software watchdog only** — ✅ **chosen**. Linux-level recovery covers agent-crash scenarios; the rarer "kernel won't boot" scenario requires external recovery (same as if you bricked the kernel any other way).

## Crash recovery (mid-print)

Per the state machine doc + answered policy: **auto-restart with
recovery attempt.**

### Flow when `m5-agent` crashes mid-print

```
crash (SIGSEGV, OOM, panic, anything)
    │
    ▼
supervisor receives SIGCHLD
    │
    ▼ wait 1 s (backoff; starts at 1, grows on repeat crashes)
    │
    ▼
restart m5-agent
    │
    ▼
agent reads /var/lib/m5-agent/state.json
    │
    │  "current_state": "printing",
    │  "last_job_id":   "job_abc",
    │  "job_progress":  { "bytes_sent": 1_234_567, "layer": 42, "last_confirmed_cmd": 998000 }
    │
    ▼
agent connects to Marlin on /dev/ttyS5 (read-only until decided;
    │                                        rules: state-machine.md §Recovery)
    │
    ▼
agent queries Marlin state (M114, M105, +ringbuf observation)
    │
    │  If Marlin is still executing (ringbuf > 0 after 500ms grace):
    │    → print was NOT interrupted at Marlin level
    │    → resume streaming from last_confirmed_cmd + 1
    │    → emit event.job_event { phase: "resumed" }
    │    → may produce a small scar at restart point
    │
    │  If Marlin is idle (ringbuf == 0):
    │    → Marlin either finished the queued ahead OR died too
    │    → M114 shows current position; if roughly where we expected, resume
    │    → else emit event.job_event { phase: "failed" } + event.fault job.resume_failed (lost_sync)
    │
    ▼
emit event.state_changed, event.job_event
backend + app see the restart
```

### Why this is safe

- The gcode file is on the backend (and on local disk under
  `/var/lib/m5-agent/jobs/<id>/gcode.gz`). Agent can re-read any part
  of it.
- State.json is written atomically on every layer boundary (~every
  few seconds for a typical print), so worst case we resume at the
  last layer change, not the last byte.
- Marlin's own `+ringbuf` tells us what IT thinks is queued, so we
  can align with its view.

### When the supervisor gives up

If the agent crashes 10 times within 60 s, the supervisor stops
restarting and marks it `dead`. The LCD shows a red banner; the
boot-watchdog's marker was already written (we're past the 60 s or
got a handshake), so no rollback fires. User sees "agent won't start,
reach out to support / try rolling back" and uses the admin-side
revert script.

## systemd units we WOULD have written

For future reference if we ever repartition to a bigger rootfs:

- `m5-agent.service`   — `Type=notify`, `After=network-online.target`, `Restart=on-failure`, `RestartSec=1s`, `StartLimitBurst=10`, `StartLimitInterval=60s`
- `m5-bootwatchdog.service` — `Type=oneshot`, `After=local-fs.target`

Our Go supervisor mirrors these semantics in ~100 lines of code.

## systemd-journald equivalent

We don't have journald. Logs go to:

- `/var/lib/m5-agent/logs/m5-agent-current.log`  — ndjson, rotated at 10 MiB × 3 generations
- `/var/lib/m5-agent/logs/m5-sv-current.log`
- `/var/lib/m5-agent/logs/m5-bootwatchdog.log`

Agent exposes a `log.tail` RPC method that streams recent ndjson log
entries to the backend (debug mode only). No remote shell is exposed.

## Debug mode (dev builds only)

A `/etc/m5-agent/dev-mode` file (empty touchfile) enables:

- `S90usb` → runs adbd (otherwise disabled in prod)
- `m5-sv` log level set to DEBUG
- `log.tail` RPC always accessible, not just when backend-enabled
- Supervisor allows manual service start/stop/restart via `m5-sv ctl`

Production builds do NOT ship with `dev-mode` enabled. Users can
flip it by SSHing in — same risk as flipping any kernel feature.

## Version

v1 — 2026-12-08.
