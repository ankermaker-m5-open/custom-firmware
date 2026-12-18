package fakes

import (
	"slices"
	"time"
)

// At schedules a fault at a virtual time since construction. The callback must
// use only its Fault argument: calling the MarlinSim itself would deadlock.
func (m *MarlinSim) At(t time.Duration, do func(Fault)) {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.script = append(m.script, simStep{at: t, do: func(m *MarlinSim) { do(Fault{m}) }})
	slices.SortStableFunc(m.script, func(a, b simStep) int { return int(a.at - b.at) })
}

// Inject applies a fault right now.
func (m *MarlinSim) Inject(do func(Fault)) {
	m.mu.Lock()
	defer m.mu.Unlock()
	do(Fault{m})
}

// Fault is the set of things that can go wrong with the board. Get one from
// Inject or At.
type Fault struct{ m *MarlinSim }

// CorruptFrames makes the next n frames fail their checksum.
func (f Fault) CorruptFrames(n int) { f.m.corruptNext = n }

// Unplug drops both directions of the link for d. The board keeps running.
func (f Fault) Unplug(d time.Duration) { f.m.unplugged = f.m.now + d }

// Reboot restarts the board: queue, position, homing and heater targets are lost.
func (f Fault) Reboot() { f.m.bootAt = f.m.now + simRebootTime }

// Halt prints a fatal line and halts the board like kill: a temperature error
// on V3.1.25 ends in the same kill() as M112, whose minkill() keeps the
// watchdog fed, so the board stays silent until power-cycled (re/notes.md).
func (f Fault) Halt(line string) { f.m.halt(line) }

// StickHotend freezes the hotend temperature where it is (a heater or
// thermistor that stopped working). The stock checks then halt the board.
func (f Fault) StickHotend() { f.m.hotend.stuck = true }

// Say makes the board print a line unprompted.
func (f Fault) Say(line string) { f.m.say("%s", line) }

// kill is M112: the board stops answering, even the 3 s report, until it is
// power-cycled (Fault.Reboot). Seen live 2026-12-11: no reboot within 60 s.
func (m *MarlinSim) kill() {
	m.hotend.target, m.bed.target = 0, 0
	m.halted = true
}

func (m *MarlinSim) halt(line string) {
	m.say("%s", line)
	m.kill()
}
