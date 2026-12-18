package marlin_test

import (
	"context"
	"errors"
	"io"
	"log/slog"
	"strings"
	"testing"
	"time"

	"custom-ankerm5/firmware/internal/adapters/marlin"
	"custom-ankerm5/firmware/tests/fakes"
)

// scriptPort is a board whose replies the test writes line by line.
type scriptPort struct {
	pr     *io.PipeReader
	pw     *io.PipeWriter
	writes chan string
}

func (p *scriptPort) Read(b []byte) (int, error) { return p.pr.Read(b) }
func (p *scriptPort) Write(b []byte) (int, error) {
	p.writes <- string(b)
	return len(b), nil
}
func (p *scriptPort) Close() error { p.pw.Close(); return p.pr.Close() }

func newScripted(t *testing.T) (*marlin.Driver, *scriptPort) {
	t.Helper()
	pr, pw := io.Pipe()
	port := &scriptPort{pr: pr, pw: pw, writes: make(chan string, 64)}
	events := make(chan marlin.Event, 64)
	d, err := marlin.New(marlin.Config{
		Open:       func(context.Context) (io.ReadWriteCloser, error) { return port, nil },
		Events:     events,
		Log:        slog.New(slog.NewTextHandler(io.Discard, nil)),
		AckTimeout: 100 * time.Millisecond,
		Tick:       5 * time.Millisecond,
	})
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan struct{})
	go func() { defer close(done); _ = d.Run(ctx) }()
	go func() {
		for {
			select {
			case <-events:
			case <-ctx.Done():
				return
			}
		}
	}()
	t.Cleanup(func() { cancel(); <-done })
	port.expect(t, "@M2021*71B3\n")
	port.say(t, "ok", "+ringbuf:0,328,1")
	return d, port
}

func (p *scriptPort) expect(t *testing.T, want string) {
	t.Helper()
	select {
	case got := <-p.writes:
		if got != want {
			t.Fatalf("driver wrote %q, want %q", got, want)
		}
	case <-time.After(2 * time.Second):
		t.Fatalf("driver never wrote %q", want)
	}
}

func (p *scriptPort) say(t *testing.T, lines ...string) {
	t.Helper()
	if _, err := p.pw.Write([]byte(strings.Join(lines, "\r\n") + "\r\n")); err != nil {
		t.Fatal(err)
	}
}

func sendAsync(d *marlin.Driver, cmds ...string) <-chan error {
	out := make(chan error, 1)
	go func() {
		ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		out <- d.Send(ctx, cmds...)
	}()
	return out
}

func frameOf(payload string) string { return string(fakes.SimFrame(payload)) }

func TestDriver_SilentBoardGetsNudgeThenNoAck(t *testing.T) {
	t.Parallel()
	d, port := newScripted(t)
	result := sendAsync(d, "M105")
	port.expect(t, frameOf("M105"))
	port.expect(t, "\n") // the nudge, after AckTimeout
	if err := <-result; !errors.Is(err, marlin.ErrNoAck) {
		t.Fatalf("got %v, want ErrNoAck", err)
	}
}

func TestDriver_ResendsAfterBoardReportsPartialFrame(t *testing.T) {
	t.Parallel()
	d, port := newScripted(t)
	result := sendAsync(d, "G1 X10 F3000")
	port.expect(t, frameOf("G1 X10 F3000"))
	port.expect(t, "\n")
	port.say(t, "Multi pack recv timeout", "Request retry")
	port.expect(t, frameOf("G1 X10 F3000"))
	port.say(t, "ok", "+ringbuf:1,328,0")
	if err := <-result; err != nil {
		t.Fatal(err)
	}
}

func TestDriver_RepeatAfterResendMeansItRan(t *testing.T) {
	t.Parallel()
	d, port := newScripted(t)
	payload := "G1 X10.000 Y0.000 F1200"
	result := sendAsync(d, payload)
	port.expect(t, frameOf(payload))
	port.say(t, "Request retry", "Crc check failed,0000 != 1234,@"+payload+"*0000")
	port.expect(t, frameOf(payload))
	port.say(t, "ok", "crc collision...", "Repeat packet")
	if err := <-result; err != nil {
		t.Fatal(err)
	}
	// The next identical move must not be dropped as a repeat.
	result = sendAsync(d, payload)
	port.expect(t, frameOf(payload+" "))
	port.say(t, "ok", "+ringbuf:1,328,0")
	if err := <-result; err != nil {
		t.Fatal(err)
	}
}

func TestDriver_QueueFullRetriesLater(t *testing.T) {
	t.Parallel()
	d, port := newScripted(t)
	result := sendAsync(d, "M105")
	port.expect(t, frameOf("M105"))
	port.say(t, "+ringbuf:328,328,0", "waiting", "Insufficient queue space!")
	// The refused command goes back in line; after PollInterval the driver
	// asks for the queue state, then sends it again.
	port.expect(t, frameOf("M2021"))
	port.say(t, "ok", "+ringbuf:0,328,1")
	port.expect(t, frameOf("M105"))
	port.say(t, "ok", "+ringbuf:1,328,0")
	if err := <-result; err != nil {
		t.Fatal(err)
	}
}

func TestDriver_CancelledSendIsNeverSent(t *testing.T) {
	t.Parallel()
	r := newRig(t, fakes.SimConfig{Homed: true}, nil)
	if err := r.driver.Pause(r.ctx()); err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 50*time.Millisecond)
	defer cancel()
	if err := r.driver.Send(ctx, "G1 X50 F6000"); !errors.Is(err, context.DeadlineExceeded) {
		t.Fatalf("got %v", err)
	}
	if err := r.driver.Resume(r.ctx()); err != nil {
		t.Fatal(err)
	}
	r.send("M400")
	for _, c := range r.received() {
		if c == "G1 X50 F6000" {
			t.Fatal("cancelled command was sent")
		}
	}
}

// V3.1.25 refuses a frame that does not fit in 200 minus its queue, even when
// +ringbuf shows room (it reports 328 and counts planned moves). The driver
// must split the frame rather than resend it unchanged forever.
func TestDriver_SplitsAFrameTheBoardHasNoRoomFor(t *testing.T) {
	t.Parallel()
	d, port := newScripted(t)
	cmds := []string{"G90", "G91", "G90", "G91"}
	result := sendAsync(d, cmds...)
	port.expect(t, frameOf("G90,G91,G90,G91"))
	port.say(t, "+ringbuf:197,328,0", "waiting", "Insufficient queue space!")
	port.expect(t, frameOf("M2021"))
	port.say(t, "ok", "+ringbuf:197,328,0")
	port.expect(t, frameOf("G90,G91"))
	port.say(t, "ok", "+ringbuf:199,328,0")
	port.expect(t, frameOf("G90,G91 "))
	port.say(t, "ok", "+ringbuf:200,328,0")
	if err := <-result; err != nil {
		t.Fatal(err)
	}
}
