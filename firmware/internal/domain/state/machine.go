package state

import (
	"errors"
	"fmt"
	"slices"
)

var (
	// ErrStateDisallowed matches any *DisallowedError via errors.Is.
	ErrStateDisallowed = errors.New("state: event not allowed in current state")
	// ErrTempsNotReady means homing finished for a job that is still too cold
	// to print. The machine stays in Homing; resend HomingDone once hot.
	ErrTempsNotReady = errors.New("state: job temperatures not reached")
	// ErrDismissRejected matches any *DismissRejectedError via errors.Is.
	ErrDismissRejected = errors.New("state: error dismiss gate not satisfied")
)

// DisallowedError reports an event the current state does not accept. It
// carries what the -32000 state_disallowed RPC error needs.
type DisallowedError struct {
	Current   State
	Attempted string
	AllowedIn []State
}

func (e *DisallowedError) Error() string {
	return fmt.Sprintf("state: %s not allowed in %s (allowed in %v)", e.Attempted, e.Current, e.AllowedIn)
}

// Is makes errors.Is(err, ErrStateDisallowed) work.
func (e *DisallowedError) Is(target error) bool { return target == ErrStateDisallowed }

// Machine tracks the current state and whether a print job is waiting on
// pre-print steps. The zero value is not usable; construct with New. It is not
// safe for concurrent use: the agent loop owns it.
type Machine struct {
	current    State
	jobPending bool
}

// New constructs a Machine in the given state. The agent boots in Offline.
func New(initial State) (*Machine, error) {
	if !initial.Valid() {
		return nil, fmt.Errorf("state: unknown initial state %q", initial)
	}
	return &Machine{current: initial}, nil
}

// Current returns the current state.
func (m *Machine) Current() State { return m.current }

// Transition applies evt and returns the resulting state, which may be
// unchanged. On error the machine is left exactly as it was.
func (m *Machine) Transition(evt Event) (State, error) {
	if evt == nil {
		return m.current, errors.New("state: nil event")
	}
	if allowed := evt.allowedIn(); !slices.Contains(allowed, m.current) {
		return m.current, &DisallowedError{Current: m.current, Attempted: evt.name(), AllowedIn: allowed}
	}
	next, err := evt.apply(*m)
	if err != nil {
		return m.current, err
	}
	if next.current != m.current && !CanTransition(m.current, next.current) {
		return m.current, fmt.Errorf("state: bug: %s produced illegal edge %s → %s", evt.name(), m.current, next.current)
	}
	*m = next
	return m.current, nil
}
