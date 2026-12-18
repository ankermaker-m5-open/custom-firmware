package fakes

import (
	_ "embed"
	"fmt"
	"math"
	"slices"
	"strconv"
	"strings"
	"time"
)

// Commands that hold back their acknowledgement until they finish. This is
// V3.1.25's list (is_block_cmd, re/notes.md); G34 is not on it.
var simBlocking = []string{"G4", "G28", "G29", "G30", "G36", "M48", "M109", "M190", "M303", "M400", "M420"}

// Commands the board runs from its priority buffer instead of the queue
// (Anker's high-priority list). They print only their own output, after the
// frame's "ok" and "+ringbuf". M115 is on the list but has no handler in
// V3.1.25, so it answers "Unknown command" without being queued; any other
// unknown command is queued and answers when its turn comes (M3007 and M5001
// read "+ringbuf:1,...", M115 "+ringbuf:0,...").
var simImmediate = []string{"M115", "M116", "M155", "M290", "M420", "M2021", "M2022", "M2023", "M2024", "M2025", "M3003", "M3034"}

// The stock board's M503 reply, from reference/captures/marlin/m503.txt,
// including its stray "pin name is invalid" lines.
//
//go:embed stock/m503.txt
var simM503 string

// accept handles one valid frame the way V3.1.25 does (re/notes.md):
//   - Priority commands go to the priority buffer; a "^" prefix stands for "M"
//     and also makes a command priority.
//   - M114 prints the position at once and is also queued.
//   - The first blocking command, and every command after it in the frame, is
//     queued to acknowledge itself when it has run; the frame then gets no
//     "ok" of its own.
//   - A command that could not be stored is reported as "pack dissymmetry".
func (m *MarlinSim) accept(cmds []string) {
	blocking, stored := false, 0
	for _, cmd := range cmds {
		if cmd == "" {
			continue // strtok skips empty commands
		}
		m.received = append(m.received, cmd)
		if !blocking && slices.Contains(simBlocking, code(cmd)) {
			blocking = true
		}
		priority := slices.Contains(simImmediate, code(cmd))
		if strings.HasPrefix(cmd, "^") {
			cmd, priority = "M"+cmd[1:], true
		}
		switch {
		case priority:
			if len(m.priority) >= simPriorityLimit {
				continue
			}
			m.priority = append(m.priority, simCmd{cmd: cmd, ack: blocking})
		default:
			if code(cmd) == "M114" {
				m.say("%s", m.position())
			}
			if m.queued() >= m.cfg.QueueCapacity {
				continue
			}
			m.queue = append(m.queue, simCmd{cmd: cmd, ack: blocking})
		}
		stored++
	}
	m.frameDone = true
	if !blocking {
		m.say("ok")
		m.sayRingbuf()
	}
	if stored != len(cmds) {
		m.rx.lastCRC = -1
		m.say("pack dissymmetry,statics:%dcmd_cnt:%d", stored, len(cmds))
	}
}

// runPriority runs the priority buffer, oldest first. It runs even while a
// blocking command holds the queue, which is how M2021 and M2024 answer
// during homing. A state command at the head (M420) waits for the running
// command, holding back everything behind it; the board reports each check
// as "is_state_cmd:<cmd> <machine state> <running command>", once when it
// has to wait and again when it runs. It then acknowledges like a queued
// blocking command (V3.1.25 main loop at 0x08062284, re/notes.md).
func (m *MarlinSim) runPriority() {
	for len(m.priority) > 0 && !m.halted {
		head := m.priority[0]
		state := inStateTable(head.cmd)
		if state {
			running := m.runningID()
			wait := running != simNoStateCmd
			if !wait || !m.priorityDeferred {
				m.say("is_state_cmd:%s %d %d", code(head.cmd), m.machineState(), running)
			}
			m.priorityDeferred = wait
			if wait {
				return
			}
		}
		m.priority = m.priority[1:]
		m.immediate(head.cmd)
		if state && head.ack {
			m.sayRingbuf()
			m.say("ok")
		}
	}
}

func b2i(b bool) int {
	if b {
		return 1
	}
	return 0
}

// simNoStateCmd is the "no command running" number of the stock
// state-command table.
const simNoStateCmd = 23

// stateCmdID is the number the stock dispatcher gives cmd in its
// state-command table (0x08066144): G1 runs as G0, G3 as G2, M84 as M18.
func stateCmdID(cmd string) int {
	table := []string{"G0", "G2", "G4", "G12", "G28", "G29", "G30", "G36", "G92",
		"M18", "M48", "M92", "M109", "M190", "M303", "M400", "M402", "M410", "M420", "M501", "M502", "M504", "M4899"}
	c := code(cmd)
	switch c {
	case "G1":
		c = "G0"
	case "G3":
		c = "G2"
	case "M84":
		c = "M18"
	}
	if i := slices.Index(table, c); i >= 0 {
		return i
	}
	return simNoStateCmd
}

// inStateTable is the priority executor's check (0x080572e4): the code as
// written, so G1, G3 and M84 are not in the table.
func inStateTable(cmd string) bool {
	switch code(cmd) {
	case "G1", "G3", "M84":
		return false
	}
	return stateCmdID(cmd) != simNoStateCmd
}

// runningID is the table number of the command holding the queue, if any.
func (m *MarlinSim) runningID() int {
	if m.current == nil {
		return simNoStateCmd
	}
	return stateCmdID(m.current.cmd)
}

// machineState is the stock state byte (0x20018e0c): 4 while G28 runs, 5
// while G29 runs, otherwise 3.
func (m *MarlinSim) machineState() int {
	switch m.runningID() {
	case 4, 7: // G28, G36
		return 4
	case 5: // G29
		return 5
	}
	return 3
}

func (m *MarlinSim) immediate(cmd string) {
	switch code(cmd) {
	case "M2021":
	case "M2022", "M2023":
		if !m.homed {
			m.say("echo:Home XY First")
		} else if code(cmd) == "M2022" {
			m.pausing = true // Deaf until the planned moves finish; see tick.
		} else {
			m.resume()
		}
	case "M2024":
		// V3.1.25 only flags the stop (0x0804780c) and stops reading serial;
		// the stop runs from the idle handler, so a running long command
		// (a dwell, M109 heating to its target) finishes first. Seen live
		// 2026-12-12 with G4 S3.
		if m.current != nil {
			m.stopWaiting = true
			return
		}
		m.stop()
	case "M2025":
		if m.current != nil {
			m.say("Warning: Current command %d is being overridden by command 17.", m.runningID())
			m.say("+ringbuf:0,%d,1", m.cfg.QueueCapacity+simPlannerBlocks)
			m.say("ok")
		}
		m.queue, m.current, m.blocks = nil, nil, nil
		m.say("a-STOPDDD!")
	case "M116":
		m.say("V8111_V3.1.25,V8111_MAIN_V0.5,BOOST")
	default:
		m.run(cmd)
	}
}

func (m *MarlinSim) runQueue() {
	for {
		if m.current != nil {
			if !m.current.done() {
				return
			}
			task := m.current
			m.current = nil
			if task.ack {
				m.sayRingbuf()
				m.say("ok")
			}
			if m.stopWaiting {
				m.stopWaiting = false
				m.stop()
				m.release()
				return
			}
		}
		if len(m.queue) == 0 || m.pausing {
			return // a pause holds the queue until the planned moves finish
		}
		c := m.queue[0]
		if isMove(c.cmd) && len(m.blocks) >= simPlannerBlocks {
			return
		}
		m.queue = m.queue[1:]
		if slices.Contains(simBlocking, code(c.cmd)) {
			m.current = &simTask{cmd: c.cmd, ack: c.ack, done: m.block(c.cmd)}
			continue
		}
		m.run(c.cmd)
		if m.halted {
			return
		}
		if c.ack {
			m.sayRingbuf()
			m.say("ok")
		}
	}
}

func isMove(cmd string) bool {
	return slices.Contains([]string{"G0", "G1", "G2", "G3"}, code(cmd))
}

// block starts a slow command and returns its completion check.
func (m *MarlinSim) block(cmd string) func() bool {
	idle := func() bool { return len(m.blocks) == 0 }
	after := func(d time.Duration, finish func()) func() bool {
		var until time.Duration
		return func() bool {
			if until == 0 {
				if !idle() {
					return false
				}
				until = m.now + d
			}
			if m.now < until {
				return false
			}
			finish()
			return true
		}
	}
	switch code(cmd) {
	case "G28":
		return m.home()
	case "G29", "G30", "G36", "M48", "M303":
		return after(simLevelingTime, func() { m.meshOn = true })
	case "M420":
		return func() bool { m.run(cmd); return true }
	case "G4":
		s, _ := param(cmd, 'S')
		ms, _ := param(cmd, 'P')
		// Dwells end on time (live 2026-12-12, P500 to P3000, S0, S3;
		// reference/captures/marlin/dwell_timing_2026-12-12.txt).
		d := time.Duration((s*1000 + ms) * float64(time.Millisecond))
		return after(d, func() {})
	case "M109":
		m.setHotend(cmd, "M109")
		return func() bool { return m.hotend.current >= m.hotend.target }
	case "M190":
		m.run("M140" + cmd[4:])
		return func() bool { return m.bed.current >= m.bed.target }
	default: // M400
		return idle
	}
}

func (m *MarlinSim) run(cmd string) {
	switch c := code(cmd); c {
	case "G0", "G1", "G2", "G3":
		m.move(cmd)
	case "G90":
		m.relative, m.relativeE = false, false
	case "G91":
		m.relative, m.relativeE = true, true
	case "M82":
		m.relativeE = false
	case "M83":
		m.relativeE = true
	case "G92":
		for i, axis := range []byte("XYZE") {
			if v, ok := param(cmd, axis); ok {
				m.pos[i] = v
			}
		}
	case "M104":
		m.setHotend(cmd, "M104")
	case "M140":
		t, _ := param(cmd, 'S')
		m.bed.target = min(t, simBedMaxC-10) // BED_OVERSHOOT
		m.tw.bedTargetSet(int(m.bed.target))
	case "M105":
		m.say("ok %s", m.temperatures())
	case "M112":
		m.say("echo:M112 Shutdown")
		m.say("M112 Shutdown")
		m.say("Error:Printer halted. kill() called!")
		m.kill()
	case "M114":
		m.say("%s", m.position())
	case "M155": // Seen to change nothing: the 3 s report carries on after M155 S0.
	case "M221":
		m.say("echo:E0 Flow: 100%%")
	case "M290":
		if z, ok := param(cmd, 'Z'); ok {
			m.babystep += z
		}
		m.say("echo:Probe Offset Z%.2f", m.babystep)
	case "M420":
		if s, ok := param(cmd, 'S'); ok {
			// set_bed_leveling_enabled reports every request. The simulated
			// printer has a valid mesh, as the real one does.
			m.say("echo:current bed leveling state: enabled-%d, valid-1, new state-%d", b2i(m.meshOn), b2i(s != 0))
			m.meshOn = s != 0
		}
		m.say("echo:Bed Leveling %s", map[bool]string{true: "ON", false: "OFF"}[m.meshOn])
		m.say("echo:Fade Height 1.00")
	case "M3003":
		m.probeThreshold(cmd)
	case "M503":
		for _, l := range strings.Split(strings.TrimRight(simM503, "\n"), "\n") {
			m.say("%s", l)
		}
	case "M3004":
		m.say("echo:M3004 2.0.3")
	case "M3005":
		m.say("echo:M3005,0")
	case "M3011":
		m.version(cmd)
	case "M3035":
		m.say("echo: M3035 [H<hotend type>] = 0, hotend[260, 22.89, 1.85, 70.73]")
	case "M17", "M18", "M84", "M106", "M107", "M201", "M203", "M204", "M205", "M220", "M900", "M3034", "G21":
	default:
		m.say(`Unknown command: "%s"`, cmd)
	}
}

func (m *MarlinSim) move(cmd string) {
	if f, ok := param(cmd, 'F'); ok && f > 0 {
		m.feedMMs = f / 60
	}
	next := m.pos
	for i, axis := range []byte("XYZE") {
		v, ok := param(cmd, axis)
		if !ok {
			continue
		}
		if m.relative && axis != 'E' || m.relativeE && axis == 'E' {
			v += m.pos[i]
		}
		next[i] = v
	}
	if !m.homed && (next[0] != m.pos[0] || next[1] != m.pos[1] || next[2] != m.pos[2]) {
		m.say("echo:Home XYZ First")
		return
	}
	if next[3] > m.pos[3] && m.hotend.current < simMinExtrudeC {
		m.say("echo: cold extrusion prevented")
		m.pos[3] = next[3]
	}
	dist := math.Hypot(math.Hypot(next[0]-m.pos[0], next[1]-m.pos[1]), next[2]-m.pos[2])
	if dist == 0 {
		dist = math.Abs(next[3] - m.pos[3])
	}
	if dist > 0 {
		m.blocks = append(m.blocks, simBlock{from: m.pos, to: next, dur: time.Duration(dist / m.feedMMs * float64(time.Second))})
	}
	m.pos = next
}

// position reports where the last planned move ends, as M114 does. The toolhead
// may still be on its way there.
func (m *MarlinSim) position() string {
	p := m.pos
	return fmt.Sprintf("X:%.2f Y:%.2f Z:%.2f E:%.2f Count X:%.0f Y:%.0f Z:%.0f",
		p[0], p[1], p[2]+m.zShift, p[3], p[0]*128, p[1]*128, p[2]*400)
}

// probeThreshold is M3003: bare reads, V writes EEPROM and resets the nozzle board.
func (m *MarlinSim) probeThreshold(cmd string) {
	v, write := param(cmd, 'V')
	if !write {
		m.say("echo:M3003 V %d", m.threshold)
		m.say("echo:M3003 A0 0")
		m.say("echo:M3003 A1 0")
		m.say("echo:M3003 V%d", m.threshold)
		return
	}
	m.threshold = int(v)
	m.thresholdWrites++
	m.nozzleUpAt = m.now + simNozzleBootTime
	m.say("Settings Stored (836 bytes; crc 60890)")
	m.say("echo:M3003 V%d", m.threshold)
	m.say("echo: nozzle_board power_reset")
}

func (m *MarlinSim) version(cmd string) {
	switch s, _ := param(cmd, 'S'); {
	case s == 0:
		m.say("ANKER_V8111_BOOT_V1.0.3")
	case s == 1 && m.now < m.nozzleUpAt:
		m.say("ANKER_V8111_HW_V0.0.0_SW_V0.0.0")
	case s == 1:
		m.say("[nozzle-558]:software_version: 2.0.3")
	}
}

// pause is M2022, after the planned moves have finished: the queued commands
// are kept aside and V3.1.25's park sequence is queued (re/notes.md). The Z
// lift and return are only queued up to layer 10; the simulator is always
// there. Heaters stay on.
func (m *MarlinSim) pause() {
	if m.paused {
		return
	}
	m.paused, m.savedQueue, m.savedPos, m.savedFeed = true, m.queue, m.pos, m.feedMMs*60
	z := m.pos[2]
	m.queue = nil
	for _, c := range []string{
		fmt.Sprintf("G1 Z%f F1800", z+2), "M204 S500", "G1 X10 Y0 F9000",
		fmt.Sprintf("M204 P%3.0f T%3.0f", 2500.0, 2500.0), fmt.Sprintf("G1 Z%f F1800", z),
	} {
		m.queue = append(m.queue, simCmd{cmd: c})
	}
}

// resume is M2023: V3.1.25's return sequence, then the kept commands.
func (m *MarlinSim) resume() {
	if !m.paused {
		return
	}
	p := m.savedPos
	for _, c := range []string{
		"M204 S500", fmt.Sprintf("G1 Z%f F1800", p[2]+2), fmt.Sprintf("G1 X%f Y%f F9000", p[0], p[1]),
		fmt.Sprintf("G1 Z%f F1800", p[2]), fmt.Sprintf("G1 F%f", m.savedFeed),
		fmt.Sprintf("M204 P%3.0f T%3.0f", 2500.0, 2500.0),
	} {
		m.queue = append(m.queue, simCmd{cmd: c})
	}
	// The kept commands follow once the return sequence has run; until then
	// the board reads nothing (pause object state 6, 0x08047496-0x08047736).
	m.paused, m.resuming = false, true
}

// stop is M2024: end a blocked command, stop where the head is, drop
// everything, turn the heaters off.
func (m *MarlinSim) stop() {
	if m.current != nil {
		m.current = nil
		m.sayRingbuf()
		m.say("ok")
	}
	m.pos = m.headPos()
	m.queue, m.blocks, m.savedQueue, m.paused, m.pausing, m.resuming = nil, nil, nil, false, false, false
	m.hotend.target, m.bed.target = 0, 0
	m.say("a-STOPDDD!")
}

// The stock G28 transcript (stock/g28.txt): what V3.1.25 prints while it
// homes, at the times it printed it on 2026-12-11.
//
//go:embed stock/g28.txt
var simG28 string

type simTimedLine struct {
	at   time.Duration
	text string
}

var simG28Lines = func() []simTimedLine {
	var out []simTimedLine
	for _, l := range strings.Split(simG28, "\n") {
		at, text, ok := strings.Cut(l, "\t")
		if !ok || strings.HasPrefix(l, "#") {
			continue
		}
		sec, err := strconv.ParseFloat(at, 64)
		if err != nil {
			panic("stock/g28.txt: " + l)
		}
		out = append(out, simTimedLine{time.Duration(sec * float64(time.Second)), text})
	}
	return out
}()

// SimG28Transcript returns the lines the simulated G28 prints before its
// final position, for a G28 started at x, y (E at e).
func SimG28Transcript(x, y, e float64) []string {
	out := make([]string, len(simG28Lines))
	for i, l := range simG28Lines {
		out[i] = l.text
		if l.text == "{start}" {
			out[i] = g28Start(x, y, e)
		}
	}
	return out
}

func g28Start(x, y, e float64) string {
	return fmt.Sprintf("X:%.2f Y:%.2f Z:10.00 E:%.2f Count X:%.0f Y:%.0f Z:3958", x, y, e, x*128, y*128)
}

// home is G28: once the planner is idle, the stock transcript, then the
// final position at the bed centre. The last two moves are still planned
// when it reports, so "+ringbuf" reads 2 (seen live). Homing leaves leveling
// on (the transcript's last line).
func (m *MarlinSim) home() func() bool {
	next := 0
	return func() bool {
		if m.homingAt < 0 {
			if len(m.blocks) > 0 {
				return false
			}
			m.homingAt = m.now
		}
		for ; next < len(simG28Lines) && m.now-m.homingAt >= simG28Lines[next].at; next++ {
			text := simG28Lines[next].text
			if text == "{start}" {
				text = g28Start(m.pos[0], m.pos[1], m.pos[3])
			}
			m.say("%s", text)
		}
		if next < len(simG28Lines) {
			return false
		}
		m.homingAt, m.debugTail = -1, simDebugHomed
		m.homed, m.zShift, m.meshOn = true, 0, true
		end := [4]float64{117, 117, 2, m.pos[3]}
		mid := [4]float64{117, 117, m.pos[2], m.pos[3]}
		m.blocks = append(m.blocks,
			simBlock{from: m.pos, to: mid, dur: 300 * time.Millisecond},
			simBlock{from: mid, to: end, dur: 300 * time.Millisecond})
		m.pos = end
		// Count Z reads 760 here (1.90 mm on the motor, the probe offset
		// applied) and 800 from the next M114 on, as captured.
		m.say("%s", strings.Replace(m.position(), "Z:800", "Z:760", 1))
		return true
	}
}

// The 3 s report's "echo: DEBUG:" line: running command number, its step and
// previous step, then the stepper timer and endstop fields (re/notes.md
// "State commands"). The tails are captured values: at boot, and after G28.
const (
	simDebugBoot  = "0 1999 1749 endstop:0 0 0 0 0 0 0"
	simDebugHomed = "0 1999 1793 endstop:0 0 0 7468 15402 0 0"
)

// G28's phases as the DEBUG line showed them (motion capture 2026-12-11;
// the first one from probe_z_final.txt): step, previous step, the rest.
var simG28Debug = []simTimedLine{
	{0, "4 5 4 0 61 25 endstop:5 0 0 16077 31905 0 0"},
	{2600 * time.Millisecond, "4 7 6 0 61 25 endstop:5 0 0 23038 22440 0 0"},
	{5600 * time.Millisecond, "4 7 6 0 40 14 endstop:5 0 0 53038 52440 0 0"},
	{8600 * time.Millisecond, "4 8 6 0 49 9 endstop:5 0 0 17502 15904 0 0"},
	{11600 * time.Millisecond, "4 8 6 0 1999 1965 endstop:5 0 0 47502 45904 0 0"},
	{14600 * time.Millisecond, "4 9 6 0 61 52 endstop:5 0 0 11966 5068 0 0"},
	{17600 * time.Millisecond, "4 9 6 0 61 34 endstop:1 0 0 41966 19218 0 0"},
	{20600 * time.Millisecond, "4 13 9 0 1999 526 endstop:7 0 0 6430 28478 0 0"},
	{23600 * time.Millisecond, "4 13 9 0 61 38 endstop:7 0 0 36430 58478 0 0"},
	{26600 * time.Millisecond, "4 13 9 0 61 16 endstop:7 0 0 894 12872 0 0"},
}

func (m *MarlinSim) debugFields() string {
	if m.homingAt >= 0 {
		f := simG28Debug[0].text
		for _, d := range simG28Debug {
			if m.now-m.homingAt >= d.at {
				f = d.text
			}
		}
		return f
	}
	switch id := m.runningID(); id {
	case simNoStateCmd:
		return "23 0 0 " + m.debugTail
	case 2: // G4, captured waiting in step 2
		return "2 2 1 " + m.debugTail
	default: // steps of other commands were not captured
		return fmt.Sprintf("%d 1 0 %s", id, m.debugTail)
	}
}

// setHotend is M104 and M109: "Deal <code>", then the target, at most
// HEATER_0_MAXTEMP - HOTEND_OVERSHOOT.
func (m *MarlinSim) setHotend(cmd, code string) {
	m.say("Deal %s", code)
	t, _ := param(cmd, 'S')
	m.hotend.target = min(t, simHotendMaxC-15)
	m.tw.hotendTargetSet(int(m.hotend.target), float32(m.hotend.current))
}
