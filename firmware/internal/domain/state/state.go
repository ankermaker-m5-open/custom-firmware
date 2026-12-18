// Package state is the agent's printer state machine. It is pure: no I/O, no
// clock, no goroutines. Spec: docs/design/state-machine.md.
package state

import "slices"

// State is one of the nine agent states. Values match the State enum in
// api/jsonrpc.schema.json.
type State string

const (
	Offline  State = "offline"
	Idle     State = "idle"
	Heating  State = "heating"
	Homing   State = "homing"
	Leveling State = "leveling"
	Printing State = "printing"
	Paused   State = "paused"
	Cooling  State = "cooling"
	Error    State = "error"
)

// All returns every state, in schema order.
func All() []State {
	return []State{Offline, Idle, Heating, Homing, Leveling, Printing, Paused, Cooling, Error}
}

// Valid reports whether s is one of the nine known states.
func (s State) Valid() bool { return slices.Contains(All(), s) }

// CanTransition reports whether the spec has an edge from one state to another.
// Staying in the same state is not an edge.
func CanTransition(from, to State) bool {
	if !from.Valid() || from == to {
		return false
	}
	if to == Error {
		return true
	}
	return slices.Contains(successors(from), to)
}

// successors is the spec's transition table minus the "any → error" row.
func successors(from State) []State {
	switch from {
	case Offline:
		return []State{Idle, Printing, Paused}
	case Idle:
		return []State{Heating, Homing, Leveling, Printing}
	case Heating:
		return []State{Idle, Printing}
	case Homing:
		return []State{Leveling, Idle, Printing}
	case Leveling:
		// Heating is the fallback when a job's temps are not ready after
		// leveling. A cold job normally goes Idle → Heating → Printing.
		return []State{Idle, Printing, Heating}
	case Printing:
		return []State{Paused, Cooling}
	case Paused:
		return []State{Printing, Cooling}
	case Cooling:
		return []State{Idle, Heating}
	case Error:
		return []State{Idle}
	default:
		return nil
	}
}
