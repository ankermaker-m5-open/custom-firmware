package marlin

import (
	"bufio"
	"cmp"
	"context"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"slices"
	"strings"
	"sync"
	"sync/atomic"
	"time"
)

var (
	// ErrHalted means the board halted; it needs a power cycle or a reboot.
	ErrHalted = errors.New("marlin: board halted")
	// ErrReset means the board rebooted and dropped everything queued.
	ErrReset = errors.New("marlin: board reset")
	// ErrStopped means Stop discarded the commands.
	ErrStopped = errors.New("marlin: stopped")
	// ErrNoAck means the board never acknowledged a frame while the link was
	// alive. The commands may or may not have run.
	ErrNoAck = errors.New("marlin: no acknowledgement")
	// ErrNotRunning means Run has not started or has returned.
	ErrNotRunning = errors.New("marlin: driver not running")
)

// Config holds the Driver's dependencies and tuning.
type Config struct {
	// Open returns the serial port, already at 1 Mbaud raw. Required.
	Open func(ctx context.Context) (io.ReadWriteCloser, error)
	// Events receives what the board reports. Required. Read it promptly:
	// Halted, Reset, Stopped and link events block the driver until taken;
	// others are dropped when the channel is full.
	Events chan<- Event
	// Log is required.
	Log *slog.Logger
	// AckTimeout is how long a frame may wait for its "ok". Default 3 s.
	// Blocking commands and frames sent while paused have no limit.
	AckTimeout time.Duration
	// SilenceLimit is how long without any line means LinkDown. The board
	// reports every 3 s. Default 10 s.
	SilenceLimit time.Duration
	// PollInterval spaces M2021 queries while waiting for queue space.
	// Default 100 ms.
	PollInterval time.Duration
	// Tick is how often timers are checked. Default 50 ms.
	Tick time.Duration
}

type opKind int

const (
	opSend opKind = iota
	opUrgent
	opPause
	opResume
	opStop
	opEmergency
)

type request struct {
	op       opKind
	cmds     []string
	framed   int // commands put in frames so far
	left     int // commands not yet acknowledged
	done     chan error
	finished bool
}

type part struct {
	req *request
	n   int
}

type frame struct {
	cmds      []string
	payload   string
	parts     []part
	blocking  bool
	op        opKind
	sentAt    time.Time
	resent    bool
	nudged    bool
	sawOK     bool
	sawRing   bool
	sawExpiry bool
}

// Driver sends commands to the Marlin board and reports what it says. It
// keeps one frame in flight, paces by the board's +ringbuf queue count, and
// resends only when the board proves it discarded a frame. Construct with New.
type Driver struct {
	cfg     Config
	reqs    chan *request
	cancels chan *request
	closed  chan struct{}
	started atomic.Bool

	// Owned by the Run goroutine.
	framer    framer
	queue     []*request // opSend, in order
	urgent    []*request // everything else, sent first
	main      *frame
	side      *frame // urgent frame sent while main is blocking
	retry     *frame // rejected for queue space; resent after backoff
	retryAt   time.Time
	frameCap  int       // most commands per frame; halved when the board has no room
	sendAfter time.Time // no new print frame before this, after a refusal
	pollAt    time.Time
	rb        Ringbuf
	rbKnown   bool
	holding   bool // paused: the print stream waits
	deaf      bool // board reads nothing until planned moves finish
	halted    bool
	linkDown  bool
	lastLine  time.Time
	lastOK    *frame
	lastRing  *frame
	dropped   int
	handshake bool
}

// New constructs a Driver. It does no I/O; Run opens the port.
func New(cfg Config) (*Driver, error) {
	switch {
	case cfg.Open == nil:
		return nil, errors.New("marlin: Open required")
	case cfg.Events == nil:
		return nil, errors.New("marlin: Events required")
	case cfg.Log == nil:
		return nil, errors.New("marlin: Log required")
	}
	cfg.AckTimeout = cmp.Or(cfg.AckTimeout, 3*time.Second)
	cfg.SilenceLimit = cmp.Or(cfg.SilenceLimit, 10*time.Second)
	cfg.PollInterval = cmp.Or(cfg.PollInterval, 100*time.Millisecond)
	cfg.Tick = cmp.Or(cfg.Tick, 50*time.Millisecond)
	return &Driver{
		cfg:      cfg,
		reqs:     make(chan *request, 64),
		cancels:  make(chan *request, 64),
		closed:   make(chan struct{}),
		linkDown: true,
	}, nil
}

// Send queues commands for the board, in order, behind earlier Sends, and
// returns once the board has acknowledged all of them. Blocking commands
// such as G28 or M109 are acknowledged when they finish. If ctx ends before
// any command was sent they are dropped; after that they still run.
func (d *Driver) Send(ctx context.Context, cmds ...string) error {
	clean := make([]string, 0, len(cmds))
	for _, c := range cmds {
		if err := checkCommand(c); err != nil {
			return err
		}
		clean = append(clean, strings.TrimSpace(c))
	}
	if len(clean) == 0 {
		return nil
	}
	return d.submit(ctx, &request{op: opSend, cmds: clean})
}

// Urgent sends one command ahead of everything Send has queued, even while
// G28 or a heat-up runs. It is for queries and live tweaks such as M114,
// M105, M220 or M290, not for blocking commands.
func (d *Driver) Urgent(ctx context.Context, cmd string) error {
	if err := checkCommand(cmd); err != nil {
		return err
	}
	if blockingCodes[code(cmd)] {
		return fmt.Errorf("%w: %q blocks; use Send", ErrBadCommand, cmd)
	}
	return d.submit(ctx, &request{op: opUrgent, cmds: []string{strings.TrimSpace(cmd)}})
}

// Pause holds the print stream and sends M2022. The board finishes the moves
// it has already planned, parks at X10 Y0 and reads nothing meanwhile; the
// heaters stay on.
func (d *Driver) Pause(ctx context.Context) error {
	return d.submit(ctx, &request{op: opPause, cmds: []string{"M2022"}})
}

// Resume sends M2023 and releases the print stream once it is acknowledged.
func (d *Driver) Resume(ctx context.Context) error {
	return d.submit(ctx, &request{op: opResume, cmds: []string{"M2023"}})
}

// Stop discards every queued command, here and on the board, and turns the
// heaters off. Pending Sends fail with ErrStopped.
//
// It sends M2025 then M2024 in one frame. On V3.1.25 M2024 alone only flags
// the stop and stops reading serial; the stop runs once no long command is
// running, so during M109 the hotend would heat on to its target first.
// M2025 replaces the running command at once (closing it with "+ringbuf" and
// "ok" after a "Warning: Current command <n> ..." line), so M2024's stop
// follows straight away. Expect "a-STOPDDD!" twice from stock (once each);
// the replacement firmware prints it once.
func (d *Driver) Stop(ctx context.Context) error {
	return d.submit(ctx, &request{op: opStop, cmds: []string{"M2025", "M2024"}})
}

// Emergency sends M112 before anything else. The board halts and stays
// silent until it is power-cycled.
func (d *Driver) Emergency(ctx context.Context) error {
	return d.submit(ctx, &request{op: opEmergency, cmds: []string{"M112"}})
}

func (d *Driver) submit(ctx context.Context, r *request) error {
	r.left, r.done = len(r.cmds), make(chan error, 1)
	select {
	case d.reqs <- r:
	case <-ctx.Done():
		return ctx.Err()
	case <-d.closed:
		return ErrNotRunning
	}
	select {
	case err := <-r.done:
		return err
	case <-ctx.Done():
		select {
		case d.cancels <- r:
		default:
		}
		return ctx.Err()
	case <-d.closed:
		return ErrNotRunning
	}
}

// Run owns the Driver: it opens the port, reads and writes until ctx ends or
// the port fails, and closes the port. Call it once.
func (d *Driver) Run(ctx context.Context) error {
	if !d.started.CompareAndSwap(false, true) {
		return errors.New("marlin: Run called twice")
	}
	defer close(d.closed)
	port, err := d.cfg.Open(ctx)
	if err != nil {
		return fmt.Errorf("marlin: open: %w", err)
	}
	ctx, cancel := context.WithCancel(ctx)
	lines := make(chan any, 256)
	readErr := make(chan error, 1)
	var wg sync.WaitGroup
	wg.Add(1)
	go func() {
		defer wg.Done()
		readErr <- readLines(ctx, port, lines)
	}()
	err = d.loop(ctx, port, lines, readErr)
	cancel()
	port.Close()
	wg.Wait()
	d.failAll(ErrNotRunning)
	return err
}

func readLines(ctx context.Context, r io.Reader, out chan<- any) error {
	br := bufio.NewReaderSize(r, 4096)
	for {
		s, err := br.ReadString('\n')
		if err != nil {
			return fmt.Errorf("marlin: read: %w", err)
		}
		if strings.TrimSpace(s) == "" {
			continue
		}
		select {
		case out <- parseLine(s):
		case <-ctx.Done():
			return ctx.Err()
		}
	}
}

func (d *Driver) loop(ctx context.Context, w io.Writer, lines <-chan any, readErr <-chan error) error {
	tick := time.NewTicker(d.cfg.Tick)
	defer tick.Stop()
	d.lastLine = time.Now()
	for {
		if err := d.pump(w, time.Now()); err != nil {
			return err
		}
		select {
		case <-ctx.Done():
			return ctx.Err()
		case err := <-readErr:
			return err
		case l := <-lines:
			d.handle(ctx, l, time.Now())
		case r := <-d.reqs:
			d.accept(r)
		case r := <-d.cancels:
			d.cancel(r)
		case now := <-tick.C:
			if err := d.timers(ctx, w, now); err != nil {
				return err
			}
		}
	}
}

func (d *Driver) accept(r *request) {
	if d.halted && r.op != opEmergency {
		d.finish(r, ErrHalted)
		return
	}
	switch r.op {
	case opSend:
		d.queue = append(d.queue, r)
	case opEmergency:
		d.urgent = append([]*request{r}, d.urgent...)
	case opStop:
		d.discard(ErrStopped)
		d.urgent = append([]*request{r}, d.urgent...)
	case opPause:
		d.holding = true
		d.urgent = append(d.urgent, r)
	default:
		d.urgent = append(d.urgent, r)
	}
}

// cancel drops a request whose caller gave up, if none of it was sent.
func (d *Driver) cancel(r *request) {
	if r.framed > 0 || r.finished {
		return
	}
	d.queue = slices.DeleteFunc(d.queue, func(q *request) bool { return q == r })
	d.urgent = slices.DeleteFunc(d.urgent, func(q *request) bool { return q == r })
	d.finish(r, context.Canceled)
}

// discard fails the print stream: everything Send queued, here or on the board.
func (d *Driver) discard(err error) {
	for _, r := range d.queue {
		d.finish(r, err)
	}
	d.queue = nil
	for _, f := range []*frame{d.main, d.side, d.retry} {
		if f == nil {
			continue
		}
		for _, p := range f.parts {
			if p.req.op == opSend {
				d.finish(p.req, err)
			}
		}
	}
	d.retry, d.holding = nil, false
}

func (d *Driver) failAll(err error) {
	d.discard(err)
	for _, r := range d.urgent {
		d.finish(r, err)
	}
	for _, f := range []*frame{d.main, d.side} {
		if f != nil {
			for _, p := range f.parts {
				d.finish(p.req, err)
			}
		}
	}
	d.urgent, d.main, d.side, d.deaf = nil, nil, nil, false
}

func (d *Driver) finish(r *request, err error) {
	if r.finished {
		return
	}
	r.finished = true
	r.done <- err
}

// pump sends the next frame if a slot is free. Nothing new goes out while
// the board is halted or the link is known to be down, except M112.
func (d *Driver) pump(w io.Writer, now time.Time) error {
	emergency := len(d.urgent) > 0 && d.urgent[0].op == opEmergency
	if (d.halted || (d.linkDown && d.rbKnown)) && !emergency {
		return nil
	}
	switch {
	case len(d.urgent) > 0 && d.side == nil && (d.main == nil || d.main.blocking):
		r := d.urgent[0]
		d.urgent = d.urgent[1:]
		f := &frame{cmds: r.cmds, parts: []part{{r, len(r.cmds)}}, op: r.op}
		r.framed = len(r.cmds)
		if d.main == nil {
			d.main = f
		} else {
			d.side = f
		}
		return d.write(w, f, now)
	case d.main != nil:
		return nil
	case d.retry != nil:
		if now.Before(d.retryAt) {
			return nil
		}
		d.main, d.retry = d.retry, nil
		return d.write(w, d.main, now)
	case !d.rbKnown:
		if d.handshake {
			return nil
		}
		d.handshake = true
		d.main = &frame{cmds: []string{"M2021"}, op: opUrgent}
		return d.write(w, d.main, now)
	case d.holding || len(d.queue) == 0 || now.Before(d.sendAfter):
		return nil
	}
	f := d.nextFrame()
	if f == nil {
		if now.Before(d.pollAt) {
			return nil
		}
		d.pollAt = now.Add(d.cfg.PollInterval)
		f = &frame{cmds: []string{"M2021"}, op: opUrgent}
	}
	d.main = f
	return d.write(w, f, now)
}

// nextFrame takes as many queued commands as the board has room for. A
// blocking command goes alone.
func (d *Driver) nextFrame() *frame {
	if d.frameCap == 0 {
		d.frameCap = maxFrameCmds
	}
	limit := min(d.frameCap, d.rb.Capacity-d.rb.Queued-queueReserve)
	if limit < 1 {
		return nil
	}
	f := &frame{op: opSend}
	size := 0
	for len(d.queue) > 0 && len(f.cmds) < limit {
		r := d.queue[0]
		c := r.cmds[r.framed]
		blocking := blockingCodes[code(c)]
		if len(f.cmds) > 0 && (blocking || size+len(c)+1 > maxPayload) {
			break
		}
		f.cmds = append(f.cmds, c)
		size += len(c) + 1
		r.framed++
		if n := len(f.parts); n > 0 && f.parts[n-1].req == r {
			f.parts[n-1].n++
		} else {
			f.parts = append(f.parts, part{r, 1})
		}
		if r.framed == len(r.cmds) {
			d.queue = d.queue[1:]
		}
		if blocking {
			f.blocking = true
			break
		}
	}
	d.rb.Queued += len(f.cmds)
	return f
}

// unframe returns a refused frame's commands to the front of the queue, in
// order.
func (d *Driver) unframe(f *frame) {
	for i := len(f.parts) - 1; i >= 0; i-- {
		p := f.parts[i]
		if p.req.framed == len(p.req.cmds) { // it had left the queue
			d.queue = append([]*request{p.req}, d.queue...)
		}
		p.req.framed -= p.n
	}
}

func (d *Driver) write(w io.Writer, f *frame, now time.Time) error {
	if f.payload == "" {
		f.payload = d.framer.payload(f.cmds)
	}
	d.framer.accepted(f.payload)
	f.sentAt, f.sawOK, f.sawRing, f.sawExpiry, f.nudged = now, false, false, false, false
	if _, err := w.Write(encodeFrame(f.payload)); err != nil {
		return fmt.Errorf("marlin: write: %w", err)
	}
	d.cfg.Log.Debug("marlin frame sent", "payload", f.payload, "resent", f.resent)
	return nil
}

func (d *Driver) resend(w io.Writer, f *frame, now time.Time) error {
	f.resent = true
	return d.write(w, f, now)
}

// latest is the unacknowledged frame sent most recently.
func (d *Driver) latest() *frame {
	if d.side != nil {
		return d.side
	}
	return d.main
}

func (d *Driver) handle(ctx context.Context, l any, now time.Time) {
	d.lastLine = now
	if d.linkDown {
		d.linkDown = false
		for _, f := range []*frame{d.main, d.side} {
			if f != nil {
				f.sentAt = now
			}
		}
		d.emit(ctx, LinkUp{})
	}
	switch l := l.(type) {
	case lineOK:
		d.onOK()
	case Ringbuf:
		d.rb, d.rbKnown = l, true
		d.onRingbuf()
		d.emit(ctx, l)
	case lineCollision:
		if f := d.lastOK; f != nil && (f == d.main || f == d.side) {
			f.sawOK, f.sawRing = false, false
		}
	case lineRepeat:
		d.onRepeat(now)
	case lineCRCFailed:
		d.onCRCFailed(l.frame, now)
	case lineFrameTimeout:
		if f := d.latest(); f != nil {
			f.sawExpiry = true
			if f.nudged {
				f.sentAt = time.Time{} // resend on the next tick
			}
		}
	case lineQueueFull:
		// The board refuses a frame unless it fits in 200 minus its queue,
		// which +ringbuf does not show (it adds planned moves and reports 328).
		// A refused frame was not stored, so its commands go back in line
		// and the next frame is half the size.
		if f := d.lastRing; f != nil && f == d.main {
			d.main = nil
			if f.op == opSend {
				d.unframe(f)
				d.frameCap = max(1, len(f.cmds)/2)
				d.sendAfter = now.Add(d.cfg.PollInterval)
			} else {
				d.retry, d.retryAt = f, now.Add(d.cfg.PollInterval)
			}
			d.rb.Queued = d.rb.Capacity
		}
	case lineRetry, lineWaiting, lineFrameTooLong:
	case Halted:
		d.halted = true
		d.failAll(ErrHalted)
		d.emit(ctx, l)
	case Reset:
		d.halted, d.rbKnown, d.handshake, d.framer = false, false, false, framer{}
		d.failAll(ErrReset)
		d.emit(ctx, l)
	case Event:
		d.emit(ctx, l)
	}
}

// onOK and onRingbuf pair "ok" with "+ringbuf". A frame is acknowledged by
// "ok" then "+ringbuf"; a blocking command finishes with "+ringbuf" then
// "ok". That order tells a side frame's reply from main's completion.
func (d *Driver) onOK() {
	switch {
	case d.main != nil && d.main.sawRing && !d.main.sawOK:
		d.complete(d.main)
	case d.side != nil && !d.side.sawOK:
		d.side.sawOK, d.lastOK = true, d.side
	case d.main != nil && !d.main.sawOK:
		d.main.sawOK, d.lastOK = true, d.main
	}
}

func (d *Driver) onRingbuf() {
	switch {
	case d.side != nil && d.side.sawOK:
		d.complete(d.side)
	case d.main != nil && d.main.sawOK:
		d.complete(d.main)
	case d.main != nil && !d.main.sawRing:
		d.main.sawRing, d.lastRing = true, d.main
	}
}

// onRepeat handles a frame the board dropped as equal to its last one. After
// a resend that means the first copy ran; otherwise the board's memory of its
// last frame predates us, so send it again, changed.
func (d *Driver) onRepeat(now time.Time) {
	f := d.lastOK
	if f == nil || (f != d.main && f != d.side) {
		return
	}
	if f.resent {
		d.complete(f)
		return
	}
	f.payload = d.framer.payload(f.cmds)
	f.sentAt = time.Time{}
	f.sawExpiry = true // resend on the next tick
}

// onCRCFailed resends our frame if the board names it, or if it is the
// frame just sent (the reply comes within microseconds).
func (d *Driver) onCRCFailed(bad string, now time.Time) {
	for _, f := range []*frame{d.main, d.side} {
		if f != nil && strings.HasPrefix(bad, "@"+f.payload+"*") {
			f.sentAt, f.sawExpiry = time.Time{}, true
			return
		}
	}
	if f := d.latest(); f != nil && !f.sawOK && now.Sub(f.sentAt) < time.Second {
		f.sentAt, f.sawExpiry = time.Time{}, true
	}
}

func (d *Driver) complete(f *frame) {
	d.unslot(f)
	if f.op == opSend && d.frameCap < maxFrameCmds {
		d.frameCap = min(maxFrameCmds, d.frameCap*2)
	}
	d.deaf = f.op == opPause
	if f.op == opResume {
		d.holding = false
	}
	for _, p := range f.parts {
		p.req.left -= p.n
		if p.req.left == 0 {
			d.finish(p.req, nil)
		}
	}
}

// abandon gives up on a frame: its requests fail with err.
func (d *Driver) abandon(f *frame, err error) {
	d.unslot(f)
	for _, p := range f.parts {
		d.finish(p.req, err)
	}
}

func (d *Driver) unslot(f *frame) {
	if f == d.main {
		d.main = nil
	} else if f == d.side {
		d.side = nil
	}
	if d.lastOK == f {
		d.lastOK = nil
	}
	if d.lastRing == f {
		d.lastRing = nil
	}
}

func (d *Driver) timers(ctx context.Context, w io.Writer, now time.Time) error {
	if silence := now.Sub(d.lastLine); !d.linkDown && silence > d.cfg.SilenceLimit {
		d.linkDown = true
		d.emit(ctx, LinkDown{Silence: silence})
	}
	for _, f := range []*frame{d.main, d.side} {
		if f == nil {
			continue
		}
		if f.sentAt.IsZero() && f.sawExpiry {
			if err := d.resend(w, f, now); err != nil {
				return err
			}
			continue
		}
		if f.blocking || d.deaf || d.linkDown || now.Sub(f.sentAt) < d.cfg.AckTimeout {
			continue
		}
		switch {
		case f.sawExpiry:
			if err := d.resend(w, f, now); err != nil {
				return err
			}
		case !f.nudged:
			// A lost line ending leaves the board holding a partial frame; the
			// next byte makes it report the timeout, and then we resend.
			if _, err := w.Write([]byte("\n")); err != nil {
				return fmt.Errorf("marlin: write: %w", err)
			}
			f.nudged, f.sentAt = true, now
		default:
			d.cfg.Log.Warn("marlin frame never acknowledged", "payload", f.payload)
			d.abandon(f, ErrNoAck)
		}
	}
	return nil
}

func (d *Driver) emit(ctx context.Context, e Event) {
	if critical(e) {
		select {
		case d.cfg.Events <- e:
		case <-ctx.Done():
		}
		return
	}
	select {
	case d.cfg.Events <- e:
	default:
		d.dropped++
	}
}
