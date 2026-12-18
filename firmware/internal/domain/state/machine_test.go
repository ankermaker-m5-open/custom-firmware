package state_test

import (
	"encoding/json"
	"errors"
	"os"
	"slices"
	"testing"

	"custom-ankerm5/firmware/internal/domain/fault"
	"custom-ankerm5/firmware/internal/domain/state"
)

func newMachine(t *testing.T, initial state.State) *state.Machine {
	t.Helper()
	m, err := state.New(initial)
	if err != nil {
		t.Fatalf("New(%s): %v", initial, err)
	}
	return m
}

var gateOpen = fault.DismissGate{SteppersDisabled: true, QueueEmpty: true}

// Every edge in the spec, written out by hand so a wrong edit to successors()
// cannot also change the expectation.
var specEdges = map[state.State][]state.State{
	state.Offline:  {state.Idle, state.Printing, state.Paused, state.Error},
	state.Idle:     {state.Heating, state.Homing, state.Leveling, state.Printing, state.Error},
	state.Heating:  {state.Idle, state.Printing, state.Error},
	state.Homing:   {state.Leveling, state.Idle, state.Printing, state.Error},
	state.Leveling: {state.Idle, state.Printing, state.Heating, state.Error},
	state.Printing: {state.Paused, state.Cooling, state.Error},
	state.Paused:   {state.Printing, state.Cooling, state.Error},
	state.Cooling:  {state.Idle, state.Heating, state.Error},
	state.Error:    {state.Idle},
}

func TestCanTransition_MatchesSpec(t *testing.T) {
	t.Parallel()
	for _, from := range state.All() {
		for _, to := range state.All() {
			want := slices.Contains(specEdges[from], to)
			if got := state.CanTransition(from, to); got != want {
				t.Errorf("CanTransition(%s, %s) = %v, want %v", from, to, got, want)
			}
		}
	}
}

// Walks event sequences so that job context is built up the way the agent does.
func TestMachine_Paths(t *testing.T) {
	t.Parallel()
	type step struct {
		event state.Event
		want  state.State
	}
	cases := []struct {
		name  string
		start state.State
		steps []step
	}{
		{"handshake", state.Offline, []step{{state.HandshakeDone{}, state.Idle}}},
		{"recover a running print", state.Offline, []step{
			{state.RecoverJob{}, state.Printing},
			{state.JobDone{}, state.Cooling},
		}},
		{"recover a paused print", state.Offline, []step{
			{state.RecoverJob{WasPaused: true}, state.Paused},
			{state.ResumeJob{}, state.Printing},
		}},
		{"failed recovery needs a dismiss", state.Offline, []step{
			{state.BlockingFault{}, state.Error},
			{state.DismissError{Gate: gateOpen}, state.Idle},
		}},
		{"manual preheat", state.Idle, []step{
			{state.SetTarget{CurrentC: 25, TargetC: 210}, state.Heating},
			{state.SetTarget{CurrentC: 100, TargetC: 220}, state.Heating},
			{state.TargetsReached{}, state.Idle},
		}},
		{"target exactly at hysteresis is not heating", state.Idle, []step{
			{state.SetTarget{CurrentC: 25, TargetC: 30}, state.Idle},
			{state.SetTarget{CurrentC: 25, TargetC: 30.1}, state.Heating},
		}},
		{"manual home", state.Idle, []step{
			{state.StartHoming{}, state.Homing},
			{state.HomingDone{}, state.Idle},
		}},
		{"manual home ignores hot nozzle", state.Idle, []step{
			{state.StartHoming{}, state.Homing},
			{state.HomingDone{TempsReady: true}, state.Idle},
		}},
		{"manual home and level", state.Idle, []step{
			{state.StartHoming{}, state.Homing},
			{state.HomingDone{LevelNext: true}, state.Leveling},
			{state.LevelingDone{TempsReady: true}, state.Idle},
		}},
		{"manual level", state.Idle, []step{
			{state.StartLeveling{}, state.Leveling},
			{state.LevelingDone{}, state.Idle},
		}},
		{"cold job heats then prints to completion", state.Idle, []step{
			{state.StartJob{}, state.Heating},
			{state.TargetsReached{}, state.Printing},
			{state.PauseJob{}, state.Paused},
			{state.ResumeJob{}, state.Printing},
			{state.JobDone{}, state.Cooling},
			{state.HotendReading{TempC: 50}, state.Cooling},
			{state.HotendReading{TempC: 49.9}, state.Idle},
		}},
		{"hot job prints immediately", state.Idle, []step{
			{state.StartJob{TempsReady: true}, state.Printing},
		}},
		{"job homes then prints", state.Idle, []step{
			{state.StartHoming{ForJob: true}, state.Homing},
			{state.HomingDone{TempsReady: true}, state.Printing},
		}},
		{"job homes, levels, heats, prints", state.Idle, []step{
			{state.StartHoming{ForJob: true}, state.Homing},
			{state.HomingDone{LevelNext: true}, state.Leveling},
			{state.LevelingDone{}, state.Heating},
			{state.TargetsReached{}, state.Printing},
		}},
		{"job levels then prints", state.Idle, []step{
			{state.StartLeveling{ForJob: true}, state.Leveling},
			{state.LevelingDone{TempsReady: true}, state.Printing},
		}},
		{"abort while printing", state.Printing, []step{{state.AbortJob{}, state.Cooling}}},
		{"abort while paused", state.Paused, []step{{state.AbortJob{}, state.Cooling}}},
		{"new job bypasses cooldown via heating", state.Cooling, []step{
			{state.StartJob{TempsReady: true}, state.Heating},
			{state.TargetsReached{}, state.Printing},
		}},
		{"cancelled heating drops the job", state.Idle, []step{
			{state.StartJob{}, state.Heating},
			{state.CancelHeating{}, state.Idle},
			{state.SetTarget{CurrentC: 25, TargetC: 210}, state.Heating},
			{state.TargetsReached{}, state.Idle},
		}},
		{"fault drops the job", state.Idle, []step{
			{state.StartJob{}, state.Heating},
			{state.BlockingFault{}, state.Error},
			{state.DismissError{Gate: gateOpen}, state.Idle},
			{state.SetTarget{CurrentC: 25, TargetC: 210}, state.Heating},
			{state.TargetsReached{}, state.Idle},
		}},
		{"temp overrides do not leave printing or paused", state.Printing, []step{
			{state.SetTarget{CurrentC: 200, TargetC: 220}, state.Printing},
			{state.PauseJob{}, state.Paused},
			{state.SetTarget{CurrentC: 25, TargetC: 220}, state.Paused},
		}},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			t.Parallel()
			m := newMachine(t, tc.start)
			for i, s := range tc.steps {
				got, err := m.Transition(s.event)
				if err != nil {
					t.Fatalf("step %d %T: %v", i, s.event, err)
				}
				if got != s.want || m.Current() != s.want {
					t.Fatalf("step %d %T: got %s (Current %s), want %s", i, s.event, got, m.Current(), s.want)
				}
			}
		})
	}
}

// Every event in every state: accepted exactly where the spec accepts it, and
// never producing an edge the spec lacks.
func TestMachine_EventAcceptance(t *testing.T) {
	t.Parallel()
	all := state.All()
	cases := []struct {
		event state.Event
		in    []state.State
	}{
		{state.HandshakeDone{}, []state.State{state.Offline}},
		{state.RecoverJob{}, []state.State{state.Offline}},
		{state.SetTarget{CurrentC: 25, TargetC: 210}, []state.State{state.Idle, state.Heating, state.Homing, state.Leveling, state.Printing, state.Paused}},
		{state.TargetsReached{}, []state.State{state.Heating}},
		{state.CancelHeating{}, []state.State{state.Heating}},
		{state.StartHoming{}, []state.State{state.Idle}},
		{state.HomingDone{}, []state.State{state.Homing}},
		{state.StartLeveling{}, []state.State{state.Idle}},
		{state.LevelingDone{}, []state.State{state.Leveling}},
		{state.StartJob{}, []state.State{state.Idle, state.Cooling}},
		{state.PauseJob{}, []state.State{state.Printing}},
		{state.ResumeJob{}, []state.State{state.Paused}},
		{state.AbortJob{}, []state.State{state.Printing, state.Paused}},
		{state.JobDone{}, []state.State{state.Printing}},
		{state.HotendReading{TempC: 20}, all},
		{state.BlockingFault{}, all},
		{state.DismissError{Gate: gateOpen}, []state.State{state.Error}},
	}
	for _, tc := range cases {
		for _, from := range all {
			m := newMachine(t, from)
			got, err := m.Transition(tc.event)
			if slices.Contains(tc.in, from) {
				if err != nil {
					t.Errorf("%T in %s: unexpected error %v", tc.event, from, err)
				}
				if got != from && !slices.Contains(specEdges[from], got) {
					t.Errorf("%T in %s: went to %s, not in spec", tc.event, from, got)
				}
				continue
			}
			var disallowed *state.DisallowedError
			if !errors.As(err, &disallowed) || !errors.Is(err, state.ErrStateDisallowed) {
				t.Errorf("%T in %s: got (%s, %v), want DisallowedError", tc.event, from, got, err)
				continue
			}
			if disallowed.Current != from || !slices.Equal(disallowed.AllowedIn, tc.in) {
				t.Errorf("%T in %s: bad error detail %+v", tc.event, from, disallowed)
			}
			if got != from || m.Current() != from {
				t.Errorf("%T in %s: rejected event moved machine to %s", tc.event, from, m.Current())
			}
		}
	}
}

func TestMachine_FaultFromEveryState(t *testing.T) {
	t.Parallel()
	for _, from := range state.All() {
		m := newMachine(t, from)
		if got, err := m.Transition(state.BlockingFault{}); err != nil || got != state.Error {
			t.Errorf("fault in %s: got (%s, %v), want error state", from, got, err)
		}
	}
}

func TestMachine_ColdJobWaitsInHoming(t *testing.T) {
	t.Parallel()
	m := newMachine(t, state.Idle)
	if _, err := m.Transition(state.StartHoming{ForJob: true}); err != nil {
		t.Fatal(err)
	}
	if got, err := m.Transition(state.HomingDone{}); !errors.Is(err, state.ErrTempsNotReady) || got != state.Homing {
		t.Fatalf("cold: got (%s, %v), want homing + ErrTempsNotReady", got, err)
	}
	if got, err := m.Transition(state.HomingDone{TempsReady: true}); err != nil || got != state.Printing {
		t.Fatalf("hot retry: got (%s, %v), want printing", got, err)
	}
}

func TestMachine_DismissGate(t *testing.T) {
	t.Parallel()
	cases := []struct {
		name  string
		gate  fault.DismissGate
		unmet []fault.GateCondition
	}{
		{"nothing met", fault.DismissGate{}, []fault.GateCondition{fault.SteppersDisabled, fault.QueueEmpty}},
		{"steppers energized", fault.DismissGate{QueueEmpty: true}, []fault.GateCondition{fault.SteppersDisabled}},
		{"queue not drained", fault.DismissGate{SteppersDisabled: true}, []fault.GateCondition{fault.QueueEmpty}},
		{"all met", gateOpen, nil},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			t.Parallel()
			m := newMachine(t, state.Error)
			got, err := m.Transition(state.DismissError{Gate: tc.gate})
			if tc.unmet == nil {
				if err != nil || got != state.Idle {
					t.Fatalf("got (%s, %v), want idle", got, err)
				}
				return
			}
			var rejected *state.DismissRejectedError
			if !errors.As(err, &rejected) || !errors.Is(err, state.ErrDismissRejected) {
				t.Fatalf("err = %v, want DismissRejectedError", err)
			}
			if !slices.Equal(rejected.Unmet, tc.unmet) || got != state.Error || m.Current() != state.Error {
				t.Fatalf("got state %s unmet %v, want error state unmet %v", got, rejected.Unmet, tc.unmet)
			}
		})
	}
}

func TestMachine_BadInput(t *testing.T) {
	t.Parallel()
	for _, s := range []state.State{"", "bogus"} {
		if _, err := state.New(s); err == nil {
			t.Errorf("New(%q) accepted an unknown state", s)
		}
	}
	m := newMachine(t, state.Idle)
	if got, err := m.Transition(nil); err == nil || got != state.Idle {
		t.Errorf("Transition(nil) = (%s, %v), want idle + error", got, err)
	}
}

func TestStates_MatchWireSchema(t *testing.T) {
	t.Parallel()
	raw, err := os.ReadFile("../../../api/jsonrpc.schema.json")
	if err != nil {
		t.Fatal(err)
	}
	var schema struct {
		Defs struct {
			Types struct {
				State struct{ Enum []state.State }
			}
		} `json:"$defs"`
	}
	if err := json.Unmarshal(raw, &schema); err != nil {
		t.Fatal(err)
	}
	if got := schema.Defs.Types.State.Enum; !slices.Equal(got, state.All()) {
		t.Fatalf("schema enum %v != state.All() %v", got, state.All())
	}
}
