package fakes

import (
	"context"
	"io"
	"sync"
	"time"
)

// MarlinPort exposes a MarlinSim as a live serial port for code that blocks on
// reads. Run drives the clock; speed > 1 runs faster than real time.
type MarlinPort struct {
	sim   *MarlinSim
	speed float64

	mu      sync.Mutex
	pending []byte
	ready   chan struct{}
	closed  chan struct{}
	once    sync.Once
}

// NewMarlinPort constructs a port. Nothing is sent until Run is called.
func NewMarlinPort(sim *MarlinSim, speed float64) *MarlinPort {
	return &MarlinPort{sim: sim, speed: speed, ready: make(chan struct{}, 1), closed: make(chan struct{})}
}

// Run advances the simulator until ctx ends or the port is closed.
func (p *MarlinPort) Run(ctx context.Context) error {
	ticker := time.NewTicker(time.Millisecond)
	defer ticker.Stop()
	last := time.Now()
	for {
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-p.closed:
			return nil
		case now := <-ticker.C:
			p.sim.Advance(time.Duration(float64(now.Sub(last)) * p.speed))
			last = now
			p.collect()
		}
	}
}

func (p *MarlinPort) collect() {
	b := p.sim.Output()
	if len(b) == 0 {
		return
	}
	p.mu.Lock()
	p.pending = append(p.pending, b...)
	p.mu.Unlock()
	select {
	case p.ready <- struct{}{}:
	default:
	}
}

// Read blocks until the board has sent something or the port is closed.
func (p *MarlinPort) Read(b []byte) (int, error) {
	for {
		p.mu.Lock()
		n := copy(b, p.pending)
		p.pending = p.pending[n:]
		p.mu.Unlock()
		if n > 0 || len(b) == 0 {
			return n, nil
		}
		select {
		case <-p.ready:
		case <-p.closed:
			return 0, io.EOF
		}
	}
}

// Write sends bytes to the board.
func (p *MarlinPort) Write(b []byte) (int, error) {
	select {
	case <-p.closed:
		return 0, io.ErrClosedPipe
	default:
	}
	p.sim.Feed(b)
	return len(b), nil
}

// Close ends Run and unblocks Read. Safe to call more than once.
func (p *MarlinPort) Close() error {
	p.once.Do(func() { close(p.closed) })
	return nil
}
