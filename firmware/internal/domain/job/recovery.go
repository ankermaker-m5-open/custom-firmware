package job

import (
	"math"
	"time"
)

const (
	// RecoveryGrace is how long to observe Marlin's queue before judging it.
	RecoveryGrace = 500 * time.Millisecond
	// MarlinSilenceLimit is how long Marlin may stay silent before it counts
	// as disconnected.
	MarlinSilenceLimit = 10 * time.Second

	// Provisional: the spec only says "roughly where we expected". Z is tighter
	// so that being one layer off never counts as a match.
	positionToleranceXYMm = 0.5
	positionToleranceZMm  = 0.1
)

// Position is a toolhead position in millimetres.
type Position struct{ X, Y, Z float64 }

// Evidence is what a restarted agent knows about an interrupted print. Gather it
// with read-only queries: writing M3003 V<n> resets the nozzle MCU.
type Evidence struct {
	SinceFirstQuery time.Duration
	Replied         bool // Marlin answered since the restart
	MarlinRebooted  bool
	QueuedCommands  int // from +ringbuf
	Expected        Position
	Actual          Position // from M114
	LineAligned     bool     // saved line matches what Marlin last ran
	HasLayerIndex   bool
}

// Action is what to do with an interrupted print.
type Action string

const (
	Wait   Action = "wait"
	Resume Action = "resume"
	Abort  Action = "abort"
)

// ResumeFrom says where in the G-code to continue.
type ResumeFrom string

const (
	NextCommand   ResumeFrom = "next_command"
	LayerBoundary ResumeFrom = "layer_boundary"
)

// AbortReason says why a print cannot be resumed.
type AbortReason string

const (
	ReasonMarlinRebooted   AbortReason = "marlin_rebooted"
	ReasonMarlinDisconnect AbortReason = "marlin_disconnect"
	ReasonLostSync         AbortReason = "lost_sync"
)

// Decision is the outcome of DecideRecovery. From is set only for Resume and
// Reason only for Abort.
type Decision struct {
	Action Action
	From   ResumeFrom
	Reason AbortReason
}

// DecideRecovery applies docs/design/state-machine.md §Recovery. On Wait, gather
// fresh evidence and ask again.
func DecideRecovery(e Evidence) Decision {
	switch {
	case e.MarlinRebooted:
		return Decision{Action: Abort, Reason: ReasonMarlinRebooted}
	case !e.Replied && e.SinceFirstQuery > MarlinSilenceLimit:
		return Decision{Action: Abort, Reason: ReasonMarlinDisconnect}
	case !e.Replied || e.SinceFirstQuery < RecoveryGrace:
		return Decision{Action: Wait}
	case e.QueuedCommands <= 0 && !near(e.Expected, e.Actual):
		return Decision{Action: Abort, Reason: ReasonLostSync}
	case e.LineAligned:
		return Decision{Action: Resume, From: NextCommand}
	case e.HasLayerIndex:
		return Decision{Action: Resume, From: LayerBoundary}
	default:
		return Decision{Action: Abort, Reason: ReasonLostSync}
	}
}

// near is false for NaN, so an unparsed coordinate never permits a resume.
func near(a, b Position) bool {
	return math.Abs(a.X-b.X) <= positionToleranceXYMm &&
		math.Abs(a.Y-b.Y) <= positionToleranceXYMm &&
		math.Abs(a.Z-b.Z) <= positionToleranceZMm
}
