// Package fault holds fault rules shared by the state machine and the agent.
// Spec: docs/design/errors.md and docs/design/state-machine.md.
package fault

// GateCondition names one condition that must hold before an error is dismissed.
type GateCondition string

const (
	SteppersDisabled GateCondition = "steppers_disabled"
	QueueEmpty       GateCondition = "queue_empty"
)

// DismissGate is the observed printer condition at dismiss time. The zero value
// fails every condition. There is deliberately no thermal condition: requiring
// a cool-down would deadlock users on faults that happen while heating.
type DismissGate struct {
	SteppersDisabled bool
	QueueEmpty       bool
}

// Unmet returns the conditions that still fail, or nil if dismissal is safe.
func (g DismissGate) Unmet() []GateCondition {
	var unmet []GateCondition
	if !g.SteppersDisabled {
		unmet = append(unmet, SteppersDisabled)
	}
	if !g.QueueEmpty {
		unmet = append(unmet, QueueEmpty)
	}
	return unmet
}
