# Coding style — the "classes" doc

Go isn't object-oriented in the Java/C# sense: there are no classes
and no inheritance. It *does* have **structs with methods + interfaces
+ composition**, which covers almost everything OO is actually used
for. This document is the house style for how we spell the OO ideas
in idiomatic Go.

**The anti-pattern we're avoiding:** writing Java in Go. Deep
hierarchies, interface explosions, factories-of-factories. Go
rewards flatter designs and local reasoning. If a pattern feels
"enterprise," it's probably wrong here.

## The big rules

1. **One primary type per file.** `marlin/driver.go` has `Driver`;
   helpers live in their own files (`marlin/ringbuf.go`,
   `marlin/frame.go`). Files are small and named for what they
   expose.

2. **Interfaces are defined where they're consumed, not where
   they're implemented.** The state machine package declares
   `ports.MarlinPort`. The `adapters/marlin` package has no
   interface declarations of its own — it just has concrete types
   that happen to satisfy the port.

3. **Constructors return `(*T, error)`. Zero values must be
   unusable** (or clearly documented as usable) if the type is
   non-trivial. No "forget to call Init()" footguns.

4. **Goroutine ownership is explicit.** A struct that starts
   goroutines has a `Run(ctx context.Context) error` method where
   they live and die. No orphan `go foo()`. Cancellation flows
   through context.

5. **Context first, error last.** Every method that does I/O or
   blocks takes `ctx context.Context` as the first parameter and
   returns `error` as the last return value.

6. **Channels for streams; interface calls for RPC.** If a
   component continuously *emits* values, expose a channel. If a
   caller wants to *request* something and wait for a reply, expose
   a method.

7. **No global state.** No `init()` funcs that register things.
   No package-level mutable variables. The `app.Agent` struct is
   where composition happens; wiring is in `cmd/m5-agent/main.go`.

8. **Errors wrap with `%w`.** Every error that crosses a package
   boundary wraps its cause: `fmt.Errorf("marlin: send G28: %w", err)`.
   Callers can `errors.Is(err, SomeSentinel)` or `errors.As(err, &SomeType)`.

9. **`log/slog` only.** No `fmt.Println`, no `log.Printf`. One
   structured logger, injected via `ports.Logger`.

10. **`//go:generate` + `go:embed` over runtime magic.** Codegen
    for JSON Schema → types; embed static assets at compile time.
    No reflection-based config loaders.

## The "class" pattern

Every stateful component follows this shape. Learn it once; apply
it everywhere.

```go
// Package marlin talks to the Marlin firmware over UART.
package marlin

// Driver owns the UART port and drives the +ringbuf-paced send loop.
// Zero value is NOT usable; always construct with New.
type Driver struct {
    // ─── owned, mutable ───────────────────────────────────────────
    port    serial.Port
    ringbuf ringbufState
    pending map[uint16]pendingCmd  // keyed by crc, waiting on reply

    // ─── incoming ─────────────────────────────────────────────────
    inbox   chan sendRequest       // callers Send() parks here

    // ─── outgoing ─────────────────────────────────────────────────
    events  chan<- Event           // observations go here (temperature, state, +ringbuf)

    // ─── injected deps (ports) ────────────────────────────────────
    clock   ports.Clock
    log     *slog.Logger
}

// Config is what the constructor takes; prefer this over 7-argument New.
type Config struct {
    DevicePath string            // "/dev/ttyS5"
    BaudRate   int               // 1000000
    Events     chan<- Event      // where to publish observations
    Clock      ports.Clock
    Log        *slog.Logger
}

// New constructs a Driver. Does NOT open the port yet; Run does.
func New(cfg Config) (*Driver, error) {
    if cfg.DevicePath == "" {
        return nil, errors.New("marlin: DevicePath required")
    }
    if cfg.Events == nil {
        return nil, errors.New("marlin: Events channel required")
    }
    return &Driver{
        inbox:   make(chan sendRequest, 16),
        pending: make(map[uint16]pendingCmd),
        events:  cfg.Events,
        clock:   cmp.Or(cfg.Clock, ports.WallClock),
        log:     cmp.Or(cfg.Log, slog.Default()),
    }, nil
}

// Run owns the Driver's lifetime. Returns when ctx is canceled or
// the port dies unrecoverably. Call exactly once.
func (d *Driver) Run(ctx context.Context) error {
    port, err := serial.Open(d.cfg.DevicePath, d.cfg.BaudRate)
    if err != nil {
        return fmt.Errorf("marlin: open %s: %w", d.cfg.DevicePath, err)
    }
    defer port.Close()
    d.port = port

    readLines := d.startReader(ctx)   // spawns a goroutine; cleans up on ctx cancel

    for {
        select {
        case <-ctx.Done():
            return ctx.Err()
        case req := <-d.inbox:
            d.handleSend(req)
        case line := <-readLines:
            d.handleLine(line)
        case <-d.clock.After(1 * time.Second):
            d.tickHeartbeat()
        }
    }
}

// Send submits a G-code command. Blocks until Marlin acks or ctx is done.
// Safe to call from any goroutine.
func (d *Driver) Send(ctx context.Context, cmd GCode) (Response, error) {
    req := sendRequest{cmd: cmd, reply: make(chan sendResult, 1)}
    select {
    case d.inbox <- req:
    case <-ctx.Done():
        return Response{}, ctx.Err()
    }
    select {
    case res := <-req.reply:
        return res.resp, res.err
    case <-ctx.Done():
        return Response{}, ctx.Err()
    }
}

// --- private helpers -----------------------------------------------------

func (d *Driver) handleSend(req sendRequest) { ... }
func (d *Driver) handleLine(line []byte)     { ... }
func (d *Driver) tickHeartbeat()              { ... }
```

### What makes this a "class"

- **Encapsulation:** everything inside `Driver` is unexported.
  External callers see only `New`, `Run`, `Send`, and whatever other
  public methods exist.
- **Polymorphism:** `*Driver` satisfies `ports.MarlinPort` implicitly.
  Tests swap it for `fakes.MarlinSim`; the state machine doesn't care.
- **Composition:** `ringbufState` is embedded (or held as a field).
  No inheritance; just "has-a."
- **Lifetime management:** `Run(ctx)` is the destructor-equivalent.
  When context cancels, the goroutine returns, deferred `port.Close()`
  fires.

### What's deliberately missing

- **No getters/setters** for fields. If you need to read the port
  state, expose a specific method with specific semantics
  (`CurrentRingbuf() int`), not `GetPort()`.
- **No builder pattern** (`DriverBuilder.WithPort(...).Build()`).
  Use a Config struct. `New(Config{...})` is fine.
- **No static factory methods.** `marlin.New` is enough; no need
  for `marlin.NewFromConfig`, `marlin.NewFromEnv`, etc.
- **No abstract base struct.** If two drivers share logic, factor
  the shared logic into a helper function or a shared embedded
  struct — don't build a hierarchy.

## Interfaces

Small, local, named for the verb.

```go
// internal/ports/marlin.go
package ports

type MarlinPort interface {
    Send(ctx context.Context, cmd GCode) (Response, error)
    Subscribe() <-chan Event
    Close() error
}
```

### Rules

1. **Keep them small.** One responsibility per interface. Go's
   idiomatic "accept interfaces, return structs" works best when
   the interface is 1–3 methods. If you have a 15-method interface,
   split it.
2. **Name them for what they do**, not what they are. `Reader`,
   not `ReaderInterface`. `MarlinPort`, not `IMarlin`.
3. **Define them at consumer.** The state machine needs to send
   G-code → the state machine's package declares `MarlinPort`.
4. **Don't define interfaces for types used only in one place.**
   YAGNI.
5. **Interface segregation is cheap in Go.** If one caller needs
   `Send` and another needs `Subscribe`, declare two interfaces:
   `MarlinSender`, `MarlinSubscriber`. Concrete type satisfies both.

## Composition over inheritance

Go has no inheritance. Use embedding.

```go
type baseStream struct {
    buf    *ringBuffer
    clock  ports.Clock
}

func (b *baseStream) Rate() float64 { ... }

type CameraStream struct {
    baseStream           // embedded; CameraStream.Rate() works
    device string
}
```

Guidance:
- **Embed for "is-a" when there's genuinely shared behavior.**
  Rare. Most of the time, use a helper type as a *field* (has-a).
- **Never embed to simulate inheritance.** If you're overriding
  methods via embedding, you're fighting the language.
- **Prefer composition in Config** (pass dependencies in) over
  embedding (inherit them).

## Errors

- **Wrap with `%w`:** `fmt.Errorf("marlin: send %s: %w", cmd, err)`.
- **Sentinel errors for known conditions:**
  ```go
  var (
      ErrNotHomed       = errors.New("marlin: axes not homed")
      ErrPortBusy       = errors.New("marlin: port busy")
      ErrRingbufExhausted = errors.New("marlin: ringbuf exhausted")
  )
  ```
- **Typed errors for structured data:**
  ```go
  type StateDisallowedError struct {
      Current  State
      Attempt  string
      Allowed  []State
  }
  func (e *StateDisallowedError) Error() string { ... }
  ```
- **Don't swallow.** Every error either returns up, is wrapped +
  returned, or is explicitly logged with `slog.Error`.
- **Check with `errors.Is` / `errors.As`,** never string-match.

## Channels

- **One owner.** The goroutine that *writes* to a channel is the
  only goroutine that closes it. If a reader needs to signal "I'm
  done," use a separate "done" channel or context cancellation.
- **Prefer buffered channels with a specified capacity** when the
  producer can run ahead. `make(chan Event, 16)`, not `make(chan Event)`.
- **Document the direction in the type.** Struct fields that hold
  channels use directional types:
  ```go
  type Driver struct {
      events chan<- Event   // we write to it
      inbox  <-chan Request // we read from it (if injected)
  }
  ```
- **Never pass channels across many layers.** If more than two
  packages touch a channel, replace it with an interface method.

## Context

- **Every blocking method takes `ctx context.Context` first.**
- **Pass through; don't swap.** If you receive a `ctx`, pass that
  same `ctx` to children. Only create a new `ctx` when you
  explicitly need to:
  - Add a timeout: `ctx, cancel := context.WithTimeout(parent, 5*time.Second); defer cancel()`
  - Scope cancellation to a sub-operation
- **Never store a `ctx` in a struct.** Pass it as a parameter.
  Exception: the top-level `Agent.Run(ctx)` stores it only during
  the Run call.
- **`ctx.Err()` is a valid return value;** don't wrap `context.Canceled`
  with more context 99% of the time.

## Testing

- **Unit tests live next to the file** (`driver.go` → `driver_test.go`).
- **Integration tests live in `tests/integration/`** with a `_test.go`
  suffix and `//go:build integration` tag, so `go test ./...` without
  the tag runs only unit tests.
- **Use fakes, not mocks.** `tests/fakes/marlin_sim.go` is a real
  implementation of `ports.MarlinPort` that behaves like Marlin.
  Easier to maintain than mock-generator output.
- **Table-driven tests** for state transitions, parsers, CRC code.
- **`t.Parallel()` wherever safe.** Our tests are quick; parallel
  helps CI.

### Example

```go
func TestMachine_Transition(t *testing.T) {
    t.Parallel()
    cases := []struct {
        name  string
        start State
        event Event
        want  State
        wantErr error
    }{
        {"idle→heating on StartHeat", Idle, StartHeat{}, Heating, nil},
        {"error cannot start a print", Error, StartJob{}, Error, ErrStateDisallowed},
        // ...
    }
    for _, tc := range cases {
        tc := tc
        t.Run(tc.name, func(t *testing.T) {
            t.Parallel()
            m := state.New(tc.start)
            got, err := m.Transition(tc.event)
            if !errors.Is(err, tc.wantErr) { t.Fatalf("err: %v, want %v", err, tc.wantErr) }
            if got != tc.want { t.Fatalf("state: %v, want %v", got, tc.want) }
        })
    }
}
```

## Naming

- **Package names: short, lowercase, no underscores.** `marlin`,
  not `marlin_driver` or `MarlinDriver`.
- **Types: PascalCase.** `Driver`, `Response`, `Fault`.
- **Methods + fields: camelCase if unexported, PascalCase if exported.**
- **Acronyms: all one case.** `HTTPServer`, not `HttpServer`;
  `URL`, not `Url`.
- **Errors: `ErrFoo` for sentinels; `FooError` for typed.**
- **Interfaces: short, verb-oriented.** `Reader`, `Sender`,
  `MarlinPort`. Not `IReader`, `ReaderInterface`.

## Comments

- **Default: don't write one.** Code should read.
- **Exported identifiers: one-line doc comment starting with the name.**
  ```go
  // Driver owns the UART port and drives the +ringbuf-paced send loop.
  type Driver struct { ... }
  ```
- **Explain WHY, not WHAT.** `// CRC-16/XMODEM; Anker's checksum`
  is useful; `// compute the checksum` is not.
- **No "TODO" without a ticket.** `// TODO(#42): handle ringbuf overflow`.
- **No commented-out code.** `git` remembers; delete it.

## Imports

Order (enforced by `goimports`):

```go
import (
    // 1. stdlib
    "context"
    "errors"
    "fmt"

    // 2. third-party
    "github.com/sourcegraph/jsonrpc2"
    "nhooyr.io/websocket"

    // 3. this project
    "github.com/.../firmware/internal/domain/state"
    "github.com/.../firmware/internal/ports"
)
```

## What goes in `pkg/` vs. `internal/`

- `internal/*` — everything by default. Go's compiler enforces
  "cannot import from outside this module's root."
- `pkg/*` — only things that MUST be importable by another repo.
  `pkg/m5rpc` holds the JSON-RPC types shared with the backend.
  `pkg/mtypes` holds printer/job types used in multiple projects.
- When in doubt, put it in `internal/`. Promoting later is cheap;
  demoting is a breaking change.

## Linters we'll enforce

- `gofmt` / `goimports` — formatting
- `go vet` — stdlib checks
- `staticcheck` — the good one
- `errcheck` — forbids ignoring `error` returns
- `depguard` — enforces the dependency rule (domain can't import adapters)
- Custom check: every type with a `Run(ctx)` method must be instantiated
  via a `New` constructor that returns `(*T, error)`.

## Example: wiring at `cmd/m5-agent/main.go`

```go
func main() {
    ctx, cancel := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
    defer cancel()

    log := slog.New(slog.NewJSONHandler(os.Stdout, nil))
    cfg, err := config.Load("/etc/m5-agent")
    if err != nil { log.Error("load config", "err", err); os.Exit(1) }

    agent, err := app.NewAgent(app.Config{
        Printer:  cfg.Printer,
        Vault:    vault.New(vault.Config{Path: cfg.VaultPath}),
        Marlin:   marlin.New(marlin.Config{DevicePath: cfg.MarlinDev, Log: log}),
        Backend:  ws.NewClient(ws.Config{URL: cfg.BackendURL, Log: log}),
        LCD:      lcdipc.NewServer(lcdipc.Config{Socket: cfg.LCDSocket, Log: log}),
        Log:      log,
    })
    if err != nil { log.Error("new agent", "err", err); os.Exit(1) }

    if err := agent.Run(ctx); err != nil && !errors.Is(err, context.Canceled) {
        log.Error("agent", "err", err); os.Exit(1)
    }
}
```

That's the entire `main.go`. Everything else is in the composed
types. Replace an adapter? One line change.

## Version

v1 — 2026-12-08.
