# Go project layout — hexagonal

Ports-and-adapters. Domain is pure. Adapters are swappable. Interfaces
are defined where they're consumed. See `docs/go-plan/coding-style.md`
for the style rules every file follows.

```
custom-firmware/firmware/
├── go.mod
├── cmd/                              # ENTRY POINTS. Wiring only. No business logic.
│   ├── m5-agent/
│   │   └── main.go                   # the printer-side daemon (Go)
│   ├── m5-sv/
│   │   └── main.go                   # supervisor (Go)
│   ├── m5-bootwatchdog/
│   │   └── main.go                   # boot-success watchdog (Go)
│   ├── m5-lcd/                       # LCD process — mostly C (LVGL)
│   │   ├── main.go                   # Go shim: parses CLI, opens IPC, hands off to C
│   │   ├── bridge.go                 # cgo surface to LVGL
│   │   └── native/                   # LVGL C sources + screen definitions
│   │       ├── screens/
│   │       │   ├── ready.c
│   │       │   ├── printing.c
│   │       │   ├── menu.c
│   │       │   └── error_modal.c
│   │       ├── widgets.c
│   │       ├── theme.c
│   │       └── ipc_client.c          # Unix-socket client talking to m5-agent
│   ├── agent-provision/              # one-off host-side tool: first-boot provisioning
│   │   └── main.go
│   └── marlin-tool/                  # host-side developer tool: raw @CMD*CRC probe
│       └── main.go
│
├── internal/
│   ├── domain/                       # PURE. No I/O. No imports beyond stdlib + domain itself.
│   │   ├── state/
│   │   │   ├── state.go              # type State (enum) + legal-transitions table
│   │   │   ├── machine.go            # type Machine; Transition(evt Event) (State, error)
│   │   │   └── machine_test.go
│   │   ├── job/
│   │   │   ├── job.go                # type Job struct { ... }
│   │   │   └── phase.go              # type Phase enum + transitions
│   │   ├── fault/
│   │   │   ├── fault.go              # type Fault; Severity; Code taxonomy
│   │   │   └── dismiss.go            # dismiss-gate evaluator
│   │   └── telemetry/
│   │       └── snapshot.go           # type Snapshot (temps, pos, ringbuf, fault, job)
│   │
│   ├── ports/                        # INTERFACES. Declare what the domain NEEDS from the world.
│   │   ├── marlin.go                 # type MarlinPort interface
│   │   ├── backend.go                # type BackendPort interface (WS)
│   │   ├── lcd.go                    # type LcdPort interface (push state, receive touch)
│   │   ├── camera.go
│   │   ├── vault.go
│   │   ├── storage.go                # config + state persistence
│   │   ├── clock.go                  # testable time.Now()
│   │   └── logger.go                 # testable slog surface
│   │
│   ├── adapters/                     # CONCRETE. One package per external system.
│   │   ├── marlin/                   # /dev/ttyS5 + CRC + ringbuf pacing + parser
│   │   │   ├── driver.go             # type Driver; satisfies ports.MarlinPort
│   │   │   ├── framer.go             # @<cmd>*<CRC>\n framing
│   │   │   ├── ringbuf.go            # +ringbuf-aware pacing
│   │   │   ├── parser.go             # response parsing
│   │   │   └── mcodes.go             # typed wrappers for M3xxx/M2xxx/M5xxx
│   │   ├── ws/                       # JSON-RPC via sourcegraph/jsonrpc2
│   │   │   ├── client.go             # type Client; satisfies ports.BackendPort
│   │   │   ├── handlers.go           # method dispatch
│   │   │   ├── notifications.go      # outgoing event.* fan-out
│   │   │   └── reconnect.go          # backoff + jitter
│   │   ├── lcdipc/                   # Unix-socket to the m5-lcd process
│   │   │   ├── server.go             # type Server; satisfies ports.LcdPort
│   │   │   └── protocol.go           # wire format (see docs/design/lcd-ipc.md)
│   │   ├── camera/
│   │   │   ├── v4l2.go               # /dev/video0 via golang.org/x/sys/unix
│   │   │   ├── mjpeg.go              # JPEG recompression + fan-out
│   │   │   └── still.go              # single-frame capture for timelapse
│   │   ├── vault/                    # one AES-256-GCM file, sealed to this printer
│   │   │   └── vault.go              # type Vault; satisfies ports.Vault
│   │   ├── storage/
│   │   │   ├── config.go             # /etc/m5-agent/*.json
│   │   │   ├── state.go              # /var/lib/m5-agent/state.json (atomic)
│   │   │   └── jobs.go               # /var/lib/m5-agent/jobs/<id>/
│   │   ├── wifi/
│   │   │   └── wpa.go                # thin wrapper over wpa_cli
│   │   ├── tailscale/
│   │   │   ├── enroll.go
│   │   │   └── status.go
│   │   └── ota/
│   │       ├── manifest.go
│   │       ├── verify.go             # SHA-256 + Ed25519
│   │       ├── slot.go               # /opt/m5/slot-{a,b} + active symlink + ota pointer
│   │       └── installer.go
│   │
│   └── app/                          # WIRING. Composes ports + adapters + domain.
│       ├── agent.go                  # type Agent struct { state, marlin, ws, lcd, ... }
│       ├── loop.go                   # main select{} multiplexing all ports
│       ├── commands.go               # cmd.* handlers (job.start, temp.set, ...)
│       ├── recovery.go               # mid-print crash recovery
│       └── wiring.go                 # constructors: NewAgent(cfg) -> (*Agent, error)
│
├── pkg/                              # STABLE. Importable by backend/apps/tools.
│   ├── m5rpc/                        # JSON-RPC types shared with backend + apps
│   │   ├── commands.go               # request/response structs
│   │   ├── events.go                 # notification structs
│   │   └── errors.go                 # error codes (-32000..-32019)
│   └── mtypes/                       # printer / job types used across repos
│       ├── printer.go
│       └── job.go
│
├── api/                              # Machine-readable specs
│   ├── jsonrpc.schema.json           # ws-protocol.md as JSON Schema
│   └── openapi.yaml                  # the media HTTPS endpoints (not the WS)
│
├── scripts/
│   ├── build-mipsle.sh               # cross-compile all binaries for M5
│   ├── build-lcd.sh                  # LVGL + m5-lcd cross-compile (uses Buildroot cc)
│   ├── bundle.sh                     # assemble an OTA tarball
│   └── sign.sh                       # Ed25519 sign
│
└── tests/
    ├── fakes/
    │   ├── marlin_sim*.go            # Marlin simulator (virtual time, fault injection)
    │   ├── marlin_port.go            # the same simulator as a live serial port
    │   ├── backend_hub.go            # in-memory JSON-RPC hub
    │   └── lcd_null.go               # /dev/null LCD port
    ├── integration/
    │   ├── print_loop_test.go
    │   ├── crash_recovery_test.go
    │   └── ota_rollback_test.go
    └── (unit tests live next to their source)
```

## Why hexagonal

1. **Domain is unit-testable in milliseconds.** `go test ./internal/domain/...` runs with no Marlin, no filesystem, no network.
2. **Adapters are swappable.** Dev build swaps `marlin.Driver` for `fakes.MarlinSim`. CI never flashes a real printer.
3. **Interfaces live at consumer, not provider** (idiomatic Go). `ports.MarlinPort` declares what the state machine *needs* — not what the UART package *provides*.
4. **One struct = one goroutine = one "class."** No shared global state. All cross-component comms via explicit channels or interface calls.

## Dependency rule — strict, enforced

```
cmd  →  app  →  { domain, ports, adapters }
adapters  →  ports, pkg/...
domain  →  (nothing beyond stdlib + its own subpackages)
ports  →  (nothing beyond stdlib + pkg/mtypes)
```

**`domain/` must never import `adapters/`.** We'll add a lint rule
(custom `go vet` check or `depguard` config) that fails CI if this
is violated.

## Cross-compile

Pure-Go binaries (every `cmd/` except `m5-lcd`):

```bash
GOOS=linux GOARCH=mipsle GOMIPS=softfloat CGO_ENABLED=0 \
  go build -trimpath -ldflags="-s -w" -o build/m5-agent ./cmd/m5-agent
```

- `GOMIPS=softfloat` is safer first attempt; X2000 has an FPU so
  `hardfloat` should also work (measurable perf difference only on
  heavy math — not relevant here).
- `CGO_ENABLED=0` for every binary except `m5-lcd` (keeps toolchain
  simple).
- Expect ~8–12 MiB stripped per Go binary. With UPX: ~4–6 MiB.

LCD binary (needs cgo + Buildroot's MIPS GCC toolchain for LVGL):

```bash
CC=$BUILDROOT/host/bin/mipsel-linux-gcc \
  GOOS=linux GOARCH=mipsle GOMIPS=softfloat CGO_ENABLED=1 \
  go build -trimpath -ldflags="-s -w -extldflags=-static" \
  -o build/m5-lcd ./cmd/m5-lcd
```

LVGL vendored as a submodule under `cmd/m5-lcd/native/vendor/lvgl/`.
Built once, linked statically. Total `m5-lcd` binary: ~2 MiB stripped.

## External deps policy

Keep lean. Dependency surface is attack surface.

### Yes

- `log/slog` (stdlib) — structured logging
- `github.com/sourcegraph/jsonrpc2` — the JSON-RPC envelope
- `nhooyr.io/websocket` (or `coder/websocket`) — small, idiomatic WS
- `golang.org/x/sys/unix` — ioctl/mmap for V4L2 + framebuffer + evdev
- `golang.org/x/crypto` — Ed25519 verification, HKDF
- LVGL (C, vendored) — the LCD toolkit

### No

- `github.com/gorilla/*` — stdlib `net/http` covers everything we need
- ORMs / sqlite — backend concern, not agent
- `cobra`/`viper` — overkill; we have 4 flags per binary and all config is JSON
- Heavy "agent framework" packages

## Operational constraints

- `CGO_ENABLED=0` everywhere except `m5-lcd` — avoids glibc version
  drift between build host and target rootfs.
- No net/http default CA pool — we carry `/etc/m5-agent/trust.pem`
  explicitly.
- Logs are ndjson to `/var/lib/m5-agent/logs/`. Rotation by the
  supervisor, not by the agent.
- Static linking means a single binary is the whole deliverable per
  slot.

## What the agent DOES NOT do

- Local DB (sqlite, boltdb). Config is JSON files; state is JSON.
- HTTPS server. Agent is a client of the backend, not a server.
  Exception: `m5-lcd` ↔ `m5-agent` Unix socket is local-only.
- Direct network access from the LCD process. All backend comms
  go through `m5-agent`; LCD sends intents, agent executes.

## What's in the LCD process vs. agent process

The split matters. Clear line:

| Concern | m5-agent (Go) | m5-lcd (C + Go shim) |
|---|---|---|
| State machine | ✅ owns | ❌ never reasons about state directly; receives pushed updates |
| Marlin UART | ✅ owns | ❌ no access |
| Backend WS | ✅ owns | ❌ no access |
| LCD framebuffer | ❌ | ✅ |
| Touch events | ❌ | ✅ raw read + gesture detection |
| Screen layout, widgets, animations | ❌ | ✅ LVGL |
| Business logic (what a touch means) | ✅ (via IPC) | ❌ forwards intent "user tapped Dismiss" |

See `docs/design/lcd-ipc.md` for the wire protocol between the two.
