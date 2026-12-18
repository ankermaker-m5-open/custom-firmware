package marlin_test

import (
	"context"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"os"
	"reflect"
	"slices"
	"strings"
	"sync"
	"testing"
	"time"

	"custom-ankerm5/firmware/internal/adapters/marlin"
	"custom-ankerm5/firmware/tests/fakes"
)

// simSpeed runs the simulated board 100x faster than real time.
const simSpeed = 100

type rig struct {
	t      *testing.T
	sim    *fakes.MarlinSim
	driver *marlin.Driver

	mu     sync.Mutex
	events []marlin.Event
}

func newRig(t *testing.T, cfg fakes.SimConfig, tune func(*marlin.Config)) *rig {
	t.Helper()
	sim := fakes.NewMarlinSim(cfg)
	port := fakes.NewMarlinPort(sim, simSpeed)
	events := make(chan marlin.Event, 64)
	c := marlin.Config{
		Open:   func(context.Context) (io.ReadWriteCloser, error) { return port, nil },
		Events: events,
		Log:    slog.New(slog.NewTextHandler(io.Discard, nil)),
	}
	if tune != nil {
		tune(&c)
	}
	d, err := marlin.New(c)
	if err != nil {
		t.Fatal(err)
	}
	r := &rig{t: t, sim: sim, driver: d}
	ctx, cancel := context.WithCancel(context.Background())
	var wg sync.WaitGroup
	wg.Add(3)
	go func() { defer wg.Done(); _ = port.Run(ctx) }()
	go func() { defer wg.Done(); _ = d.Run(ctx) }()
	go func() {
		defer wg.Done()
		for {
			select {
			case e := <-events:
				r.mu.Lock()
				r.events = append(r.events, e)
				r.mu.Unlock()
			case <-ctx.Done():
				return
			}
		}
	}()
	t.Cleanup(func() { cancel(); wg.Wait() })
	return r
}

func (r *rig) ctx() context.Context {
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	r.t.Cleanup(cancel)
	return ctx
}

func (r *rig) send(cmds ...string) {
	r.t.Helper()
	if err := r.driver.Send(r.ctx(), cmds...); err != nil {
		r.t.Fatalf("Send(%d commands, first %q): %v", len(cmds), cmds[0], err)
	}
}

// received is what the board accepted, without the driver's M2021 queries.
func (r *rig) received() []string {
	var out []string
	for _, c := range r.sim.Received() {
		if c = strings.TrimSpace(c); c != "M2021" {
			out = append(out, c)
		}
	}
	return out
}

// waitEvent waits for an event of the same type as like and returns it.
func (r *rig) waitEvent(like marlin.Event) marlin.Event {
	r.t.Helper()
	deadline := time.Now().Add(5 * time.Second)
	for time.Now().Before(deadline) {
		r.mu.Lock()
		for _, e := range r.events {
			if reflect.TypeOf(e) == reflect.TypeOf(like) {
				r.mu.Unlock()
				return e
			}
		}
		r.mu.Unlock()
		time.Sleep(5 * time.Millisecond)
	}
	r.t.Fatalf("no %T event", like)
	return nil
}

func (r *rig) position() marlin.Position {
	r.t.Helper()
	r.mu.Lock()
	r.events = slices.DeleteFunc(r.events, func(e marlin.Event) bool { _, ok := e.(marlin.Position); return ok })
	r.mu.Unlock()
	if err := r.driver.Urgent(r.ctx(), "M114"); err != nil {
		r.t.Fatal(err)
	}
	return r.waitEvent(marlin.Position{}).(marlin.Position)
}

func TestDriver_SendsInOrderAndReportsLinkUp(t *testing.T) {
	t.Parallel()
	r := newRig(t, fakes.SimConfig{Homed: true}, nil)
	r.send("G90", "G1 X20 Y20 F6000", "M105")
	r.waitEvent(marlin.LinkUp{})
	if got := r.received(); !slices.Equal(got, []string{"G90", "G1 X20 Y20 F6000", "M105"}) {
		t.Fatalf("board got %q", got)
	}
}

func TestDriver_IdenticalMovesBothRun(t *testing.T) {
	t.Parallel()
	r := newRig(t, fakes.SimConfig{Homed: true}, nil)
	r.send("G91")
	for range 3 {
		r.send("G1 X10.000 Y0.000 F1200")
	}
	r.send("G90", "M400")
	if p := r.position(); p.X != 29 {
		t.Fatalf("X = %v after three +10 moves from -1; a repeat was dropped", p.X)
	}
}

func TestDriver_PacesBySmallQueue(t *testing.T) {
	t.Parallel()
	r := newRig(t, fakes.SimConfig{Homed: true, QueueCapacity: 20}, func(c *marlin.Config) {
		if testing.Verbose() {
			c.Log = slog.New(slog.NewTextHandler(os.Stderr, &slog.HandlerOptions{Level: slog.LevelDebug}))
		}
	})
	var cmds []string
	for i := range 300 {
		cmds = append(cmds, fmt.Sprintf("G1 X%d Y20 F30000", 20+i%100))
	}
	r.send(cmds...)
	if got := r.received(); !slices.Equal(got, cmds) {
		t.Fatalf("board got %d commands, want %d in order", len(got), len(cmds))
	}
}

func TestDriver_RecoversFromCorruptFrames(t *testing.T) {
	t.Parallel()
	r := newRig(t, fakes.SimConfig{Homed: true}, nil)
	r.send("G90")
	r.sim.Inject(func(f fakes.Fault) { f.CorruptFrames(2) })
	r.send("G1 X30 F6000", "G1 Y30 F6000")
	if got := r.received(); !slices.Equal(got, []string{"G90", "G1 X30 F6000", "G1 Y30 F6000"}) {
		t.Fatalf("board got %q", got)
	}
}

func TestDriver_UrgentRunsDuringHoming(t *testing.T) {
	t.Parallel()
	r := newRig(t, fakes.SimConfig{}, nil)
	homed := make(chan error, 1)
	go func() { homed <- r.driver.Send(context.Background(), "G28") }()
	time.Sleep(50 * time.Millisecond) // 5 s into the 27 s homing
	if err := r.driver.Urgent(r.ctx(), "M105"); err != nil {
		t.Fatal(err)
	}
	select {
	case err := <-homed:
		t.Fatalf("G28 finished before the urgent reply: %v", err)
	default:
	}
	if err := <-homed; err != nil {
		t.Fatal(err)
	}
	if p := r.position(); p.X != 117 || p.Y != 117 {
		t.Fatalf("after G28: %+v", p)
	}
}

func TestDriver_StopDiscardsTheStream(t *testing.T) {
	t.Parallel()
	r := newRig(t, fakes.SimConfig{Homed: true}, nil)
	var cmds []string
	for i := range 400 {
		cmds = append(cmds, fmt.Sprintf("G1 X%d Y%d F300", 20+i%100, 20+i%50))
	}
	streamed := make(chan error, 1)
	go func() { streamed <- r.driver.Send(context.Background(), cmds...) }()
	time.Sleep(50 * time.Millisecond)
	if err := r.driver.Stop(r.ctx()); err != nil {
		t.Fatal(err)
	}
	if err := <-streamed; !errors.Is(err, marlin.ErrStopped) {
		t.Fatalf("stream ended with %v, want ErrStopped", err)
	}
	r.waitEvent(marlin.Stopped{})
	if n := len(r.received()); n >= len(cmds)+1 {
		t.Fatalf("all %d commands were sent despite Stop", n)
	}
	r.send("G90") // the driver is still usable
}

// On V3.1.25 M2024 alone waits for a running long command, so a stop during
// M109 would let the hotend heat on to its target (about 70 s here, 0.7 s of
// real time). Stop sends M2025 first, which ends M109 at once.
func TestDriver_StopDuringHeatUpIsImmediate(t *testing.T) {
	t.Parallel()
	r := newRig(t, fakes.SimConfig{}, nil)
	heating := make(chan error, 1)
	go func() { heating <- r.driver.Send(context.Background(), "M109 S200") }()
	time.Sleep(50 * time.Millisecond)
	start := time.Now()
	if err := r.driver.Stop(r.ctx()); err != nil {
		t.Fatal(err)
	}
	r.waitEvent(marlin.Stopped{})
	if d := time.Since(start); d > 300*time.Millisecond {
		t.Fatalf("stop took %v; it waited for M109", d)
	}
	if err := <-heating; err != nil && !errors.Is(err, marlin.ErrStopped) {
		t.Fatalf("M109 ended with %v", err)
	}
	got := r.received()
	if len(got) < 3 || !slices.Equal(got[len(got)-2:], []string{"M2025", "M2024"}) {
		t.Fatalf("sent %q, want M109 then M2025, M2024", got)
	}
}

func TestDriver_PauseHoldsTheStreamUntilResume(t *testing.T) {
	t.Parallel()
	r := newRig(t, fakes.SimConfig{Homed: true}, nil)
	r.send("G90", "G1 X60 Y60 F6000")
	if err := r.driver.Pause(r.ctx()); err != nil {
		t.Fatal(err)
	}
	later := make(chan error, 1)
	go func() { later <- r.driver.Send(context.Background(), "G1 X100 Y100 F6000") }()
	time.Sleep(100 * time.Millisecond)
	if slices.Contains(r.received(), "G1 X100 Y100 F6000") {
		t.Fatal("stream continued while paused")
	}
	if err := r.driver.Resume(r.ctx()); err != nil {
		t.Fatal(err)
	}
	if err := <-later; err != nil {
		t.Fatal(err)
	}
	r.send("M400")
	if p := r.position(); p.X != 100 || p.Y != 100 {
		t.Fatalf("after resume: %+v", p)
	}
}

func TestDriver_EmergencyHalts(t *testing.T) {
	t.Parallel()
	r := newRig(t, fakes.SimConfig{}, nil)
	r.send("M105")
	if err := r.driver.Emergency(r.ctx()); err != nil && !errors.Is(err, marlin.ErrHalted) {
		t.Fatal(err)
	}
	r.waitEvent(marlin.Halted{})
	if err := r.driver.Send(r.ctx(), "M105"); !errors.Is(err, marlin.ErrHalted) {
		t.Fatalf("Send after halt: %v", err)
	}
}

func TestDriver_BoardRebootFailsPendingThenRecovers(t *testing.T) {
	t.Parallel()
	r := newRig(t, fakes.SimConfig{}, nil)
	r.send("M105")
	homing := make(chan error, 1)
	go func() { homing <- r.driver.Send(context.Background(), "G28") }()
	time.Sleep(50 * time.Millisecond)
	r.sim.Inject(func(f fakes.Fault) { f.Reboot() })
	if err := <-homing; !errors.Is(err, marlin.ErrReset) {
		t.Fatalf("G28 across a reboot: %v", err)
	}
	r.waitEvent(marlin.Reset{})
	r.send("M105")
}

func TestDriver_ReportsLinkDownAndUp(t *testing.T) {
	t.Parallel()
	r := newRig(t, fakes.SimConfig{}, func(c *marlin.Config) { c.SilenceLimit = 100 * time.Millisecond })
	r.send("M105")
	r.sim.Inject(func(f fakes.Fault) { f.Unplug(30 * time.Second) })
	r.waitEvent(marlin.LinkDown{})
	r.send("M105") // waits out the 0.3 s outage
}

func TestDriver_RefusesUnsafeCommands(t *testing.T) {
	t.Parallel()
	r := newRig(t, fakes.SimConfig{}, nil)
	for _, c := range []string{"G4 S3", "M3003 V0", "M112", "M2024"} {
		if err := r.driver.Send(r.ctx(), c); !errors.Is(err, marlin.ErrUnsafeCommand) {
			t.Errorf("Send(%q) = %v", c, err)
		}
	}
	if err := r.driver.Urgent(r.ctx(), "G28"); !errors.Is(err, marlin.ErrBadCommand) {
		t.Errorf("Urgent(G28) = %v", err)
	}
	if got := r.received(); len(got) != 0 {
		t.Fatalf("board got %q", got)
	}
}

func TestNew_RequiresDependencies(t *testing.T) {
	t.Parallel()
	if _, err := marlin.New(marlin.Config{}); err == nil {
		t.Fatal("New accepted an empty Config")
	}
}
