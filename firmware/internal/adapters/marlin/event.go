package marlin

import "time"

// Event is something the board reported, or a change in the link. The set is
// closed: only this package implements it.
type Event interface{ isEvent() }

// Temps is a temperature report: the 3 s heartbeat, or an M105 reply.
type Temps struct {
	Hotend, HotendTarget float64
	Bed, BedTarget       float64
	HotendPower          int
	BedPower             int
}

// Position is an M114 reply. It is where the last planned move ends, which
// may be ahead of the head.
type Position struct{ X, Y, Z, E float64 }

// Ringbuf is the board's command queue: queued commands, capacity, and
// whether fewer than four moves are planned.
type Ringbuf struct {
	Queued, Capacity int
	Idle             bool
}

// ProbeThreshold is the nozzle probe threshold that bare M3003 reads back.
type ProbeThreshold struct{ Value int }

// Halted means the board stopped (M112, or a fatal error). It stays silent
// until power-cycled or it reboots; every pending command has failed.
type Halted struct{ Line string }

// Reset means the board rebooted ("start"). It lost its queue, position and
// homing; every pending command has failed.
type Reset struct{}

// Stopped confirms M2024 or M2025 took effect.
type Stopped struct{}

// NeedsHoming is the board refusing motion, pause or resume before G28.
type NeedsHoming struct{ Line string }

// UnknownCommand is the board rejecting a command it does not know.
type UnknownCommand struct{ Cmd string }

// LinkDown means nothing at all arrived for the silence limit. The board
// sends a report every 3 s, so this means the link or the board is gone.
type LinkDown struct{ Silence time.Duration }

// LinkUp means lines arrive again after LinkDown, and after the first reply.
type LinkUp struct{}

// Message is any other line, such as homing progress or echo: output.
type Message struct{ Text string }

func (Temps) isEvent()          {}
func (Position) isEvent()       {}
func (Ringbuf) isEvent()        {}
func (ProbeThreshold) isEvent() {}
func (Halted) isEvent()         {}
func (Reset) isEvent()          {}
func (Stopped) isEvent()        {}
func (NeedsHoming) isEvent()    {}
func (UnknownCommand) isEvent() {}
func (LinkDown) isEvent()       {}
func (LinkUp) isEvent()         {}
func (Message) isEvent()        {}

// critical events are never dropped when the consumer is slow.
func critical(e Event) bool {
	switch e.(type) {
	case Halted, Reset, Stopped, LinkDown, LinkUp:
		return true
	}
	return false
}
