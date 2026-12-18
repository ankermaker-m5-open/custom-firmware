package state

import (
	"fmt"
	"strings"

	"custom-ankerm5/firmware/internal/domain/fault"
)

const (
	// HeatHysteresisC is how far above current a target must be to count as heating.
	HeatHysteresisC = 5.0
	// CooldownThresholdC is the hotend temperature below which Cooling ends.
	CooldownThresholdC = 50.0
)

// Event is something that happened to the printer or was asked of it. The set
// is closed: only this package can implement it.
type Event interface {
	name() string
	allowedIn() []State
	// apply receives a copy of the machine and returns its successor.
	apply(m Machine) (Machine, error)
}

// HandshakeDone means Marlin answered the handshake (a bare M3003 read).
type HandshakeDone struct{}

func (HandshakeDone) name() string       { return "handshake_done" }
func (HandshakeDone) allowedIn() []State { return []State{Offline} }
func (HandshakeDone) apply(Machine) (Machine, error) {
	return Machine{current: Idle}, nil
}

// RecoverJob means the agent restarted mid-print and job.DecideRecovery said
// Resume. It replaces HandshakeDone.
type RecoverJob struct{ WasPaused bool }

func (RecoverJob) name() string       { return "recover_job" }
func (RecoverJob) allowedIn() []State { return []State{Offline} }
func (e RecoverJob) apply(Machine) (Machine, error) {
	if e.WasPaused {
		return Machine{current: Paused}, nil
	}
	return Machine{current: Printing}, nil
}

// SetTarget means a heater target was sent. Only from Idle can it change state;
// elsewhere it is a temperature override.
type SetTarget struct {
	CurrentC float64
	TargetC  float64
}

func (SetTarget) name() string { return "set_target" }
func (SetTarget) allowedIn() []State {
	return []State{Idle, Heating, Homing, Leveling, Printing, Paused}
}
func (e SetTarget) apply(m Machine) (Machine, error) {
	if m.current == Idle && e.TargetC > e.CurrentC+HeatHysteresisC {
		m.current = Heating
	}
	return m, nil
}

// TargetsReached means every heater is at its target.
type TargetsReached struct{}

func (TargetsReached) name() string       { return "targets_reached" }
func (TargetsReached) allowedIn() []State { return []State{Heating} }
func (TargetsReached) apply(m Machine) (Machine, error) {
	if m.jobPending {
		return Machine{current: Printing}, nil
	}
	return Machine{current: Idle}, nil
}

// CancelHeating means all targets were set to 0. It also drops a pending job.
type CancelHeating struct{}

func (CancelHeating) name() string       { return "cancel_heating" }
func (CancelHeating) allowedIn() []State { return []State{Heating} }
func (CancelHeating) apply(Machine) (Machine, error) {
	return Machine{current: Idle}, nil
}

// StartHoming means G28 was sent. ForJob marks it as a pre-print step.
type StartHoming struct{ ForJob bool }

func (StartHoming) name() string       { return "start_homing" }
func (StartHoming) allowedIn() []State { return []State{Idle} }
func (e StartHoming) apply(Machine) (Machine, error) {
	return Machine{current: Homing, jobPending: e.ForJob}, nil
}

// HomingDone means G28 finished. LevelNext means G29 is queued behind it.
type HomingDone struct {
	LevelNext  bool
	TempsReady bool
}

func (HomingDone) name() string       { return "homing_done" }
func (HomingDone) allowedIn() []State { return []State{Homing} }
func (e HomingDone) apply(m Machine) (Machine, error) {
	switch {
	case e.LevelNext:
		m.current = Leveling
		return m, nil
	case !m.jobPending:
		return Machine{current: Idle}, nil
	case !e.TempsReady:
		return m, ErrTempsNotReady
	default:
		return Machine{current: Printing}, nil
	}
}

// StartLeveling means G29, G34 or anker_align was sent. ForJob marks it as a
// pre-print step.
type StartLeveling struct{ ForJob bool }

func (StartLeveling) name() string       { return "start_leveling" }
func (StartLeveling) allowedIn() []State { return []State{Idle} }
func (e StartLeveling) apply(Machine) (Machine, error) {
	return Machine{current: Leveling, jobPending: e.ForJob}, nil
}

// LevelingDone means the leveling sequence finished.
type LevelingDone struct{ TempsReady bool }

func (LevelingDone) name() string       { return "leveling_done" }
func (LevelingDone) allowedIn() []State { return []State{Leveling} }
func (e LevelingDone) apply(m Machine) (Machine, error) {
	switch {
	case !m.jobPending:
		return Machine{current: Idle}, nil
	case !e.TempsReady:
		m.current = Heating
		return m, nil
	default:
		return Machine{current: Printing}, nil
	}
}

// StartJob means job.start was accepted. From Cooling it always goes through
// Heating, bypassing the cooldown.
type StartJob struct{ TempsReady bool }

func (StartJob) name() string       { return "job.start" }
func (StartJob) allowedIn() []State { return []State{Idle, Cooling} }
func (e StartJob) apply(m Machine) (Machine, error) {
	if m.current == Idle && e.TempsReady {
		return Machine{current: Printing}, nil
	}
	return Machine{current: Heating, jobPending: true}, nil
}

// PauseJob means the print was paused.
type PauseJob struct{}

func (PauseJob) name() string       { return "job.pause" }
func (PauseJob) allowedIn() []State { return []State{Printing} }
func (PauseJob) apply(Machine) (Machine, error) {
	return Machine{current: Paused}, nil
}

// ResumeJob means a paused print continued.
type ResumeJob struct{}

func (ResumeJob) name() string       { return "job.resume" }
func (ResumeJob) allowedIn() []State { return []State{Paused} }
func (ResumeJob) apply(Machine) (Machine, error) {
	return Machine{current: Printing}, nil
}

// AbortJob means the user abandoned the print.
type AbortJob struct{}

func (AbortJob) name() string       { return "job.abort" }
func (AbortJob) allowedIn() []State { return []State{Printing, Paused} }
func (AbortJob) apply(Machine) (Machine, error) {
	return Machine{current: Cooling}, nil
}

// JobDone means the last G-code was sent and Marlin's queue drained.
type JobDone struct{}

func (JobDone) name() string       { return "job_done" }
func (JobDone) allowedIn() []State { return []State{Printing} }
func (JobDone) apply(Machine) (Machine, error) {
	return Machine{current: Cooling}, nil
}

// HotendReading is a nozzle temperature observation. It ends Cooling below
// CooldownThresholdC and is ignored in every other state.
type HotendReading struct{ TempC float64 }

func (HotendReading) name() string       { return "hotend_reading" }
func (HotendReading) allowedIn() []State { return All() }
func (e HotendReading) apply(m Machine) (Machine, error) {
	if m.current == Cooling && e.TempC < CooldownThresholdC {
		return Machine{current: Idle}, nil
	}
	return m, nil
}

// BlockingFault means a fault that halts the printer. Callers must not send
// one for warnings, or for faults that only pause (runout, clog): use PauseJob.
type BlockingFault struct{}

func (BlockingFault) name() string       { return "blocking_fault" }
func (BlockingFault) allowedIn() []State { return All() }
func (BlockingFault) apply(Machine) (Machine, error) {
	return Machine{current: Error}, nil
}

// DismissError is the user's request to leave Error.
type DismissError struct{ Gate fault.DismissGate }

func (DismissError) name() string       { return "error.dismiss" }
func (DismissError) allowedIn() []State { return []State{Error} }
func (e DismissError) apply(m Machine) (Machine, error) {
	if unmet := e.Gate.Unmet(); len(unmet) > 0 {
		return m, &DismissRejectedError{Unmet: unmet}
	}
	return Machine{current: Idle}, nil
}

// DismissRejectedError lists the gate conditions that still fail, for the
// -32005 RPC error's data.unmet.
type DismissRejectedError struct{ Unmet []fault.GateCondition }

func (e *DismissRejectedError) Error() string {
	names := make([]string, len(e.Unmet))
	for i, c := range e.Unmet {
		names[i] = string(c)
	}
	return fmt.Sprintf("state: cannot dismiss error: unmet %s", strings.Join(names, ", "))
}

// Is makes errors.Is(err, ErrDismissRejected) work.
func (e *DismissRejectedError) Is(target error) bool { return target == ErrDismissRejected }
