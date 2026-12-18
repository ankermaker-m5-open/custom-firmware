// Package fakes holds test doubles that behave like the real external systems.
package fakes

import (
	"bytes"
	"fmt"
	"strconv"
	"strings"
	"sync"
	"time"
)

const (
	simTick = 10 * time.Millisecond
	// V3.1.25 sizes (custom-firmware/marlin/re/notes.md): the queue holds 200
	// commands and the planner 128 moves. "+ringbuf" reports their sum, 328,
	// as the capacity, and counts planned moves as queued.
	simQueueLimit     = 200
	simPlannerBlocks  = 128
	simPriorityLimit  = 10 // Anker's priority-command buffer
	simFrameTimeout   = 200 * time.Millisecond
	simReportGap      = 3 * time.Second
	simRebootTime     = 2 * time.Second
	simLevelingTime   = 5 * time.Minute
	simNozzleBootTime = time.Second
	simAmbientC       = 22.0
	simHotendRate     = 2.5 // °C per second
	simBedRate        = 0.6
	simMinExtrudeC    = 170.0
)

// SimConfig overrides the simulated printer's defaults. The zero value is a
// cold M5 that has just booted.
type SimConfig struct {
	// ProbeThreshold is what M3003 reads back. Zero means 334.
	ProbeThreshold int
	// QueueCapacity is how many commands the queue holds. Zero means 200.
	// "+ringbuf" reports it plus the planner's 128 moves.
	QueueCapacity int
	// Homed skips the need for G28 before motion.
	Homed bool
}

// MarlinSim imitates the M5's Marlin board (firmware v3.1.25) at the byte level.
// Time is virtual: nothing happens until Advance is called, so tests are exact
// and never sleep. Use Port for code that needs a real-time serial port.
// Safe for concurrent use.
type MarlinSim struct {
	mu  sync.Mutex
	cfg SimConfig
	now time.Duration
	out bytes.Buffer

	rx       simReceiver
	queue    []simCmd
	priority []simCmd // commands waiting in the priority buffer
	// The state command at the head of the priority buffer was checked and
	// waits for the running command (see runPriority).
	priorityDeferred bool
	current          *simTask
	blocks           []simBlock // planned moves, oldest first

	pos        [4]float64 // X Y Z E
	homed      bool
	homingAt   time.Duration // when the running G28 started its transcript; -1 if none
	debugTail  string        // the 3 s DEBUG line after its first three fields
	relative   bool
	relativeE  bool
	feedMMs    float64
	hotend     simHeater
	bed        simHeater
	tw         simTempWatch // the stock temperature checks
	zShift     float64      // reported Z minus motor Z, -0.40 from boot until homed
	nextReport time.Duration
	nozzleUpAt time.Duration
	meshOn     bool
	babystep   float64

	threshold       int
	thresholdWrites int
	received        []string

	paused      bool
	pausing     bool   // M2022 received: serial is not read until the planner drains
	stopWaiting bool   // M2024 received while a long command runs: deaf until it ends
	resuming    bool   // M2023 return sequence running: deaf until the kept commands are back
	frameDone   bool   // a frame was just accepted (see receive)
	held        []byte // bytes that arrived while pausing or stopWaiting
	savedQueue  []simCmd
	savedPos    [4]float64
	savedFeed   float64
	halted      bool
	bootAt      time.Duration // non-zero while rebooting
	unplugged   time.Duration // link is dead until this time
	corruptNext int
	script      []simStep
}

type simHeater struct {
	current, target float64
	stuck           bool // broken: the temperature no longer changes
}

type simTask struct {
	cmd  string
	ack  bool
	done func() bool
}

// simCmd is a queued command. ack is Marlin's skip_ok inverted: the command
// prints "+ringbuf" and "ok" when it has run.
type simCmd struct {
	cmd string
	ack bool
}

// simBlock is a planned straight move.
type simBlock struct {
	from, to  [4]float64
	dur, done time.Duration
}

type simStep struct {
	at time.Duration
	do func(*MarlinSim)
}

// NewMarlinSim constructs a simulated board that has finished booting.
func NewMarlinSim(cfg SimConfig) *MarlinSim {
	if cfg.ProbeThreshold == 0 {
		cfg.ProbeThreshold = 334
	}
	if cfg.QueueCapacity == 0 {
		cfg.QueueCapacity = simQueueLimit
	}
	m := &MarlinSim{cfg: cfg, threshold: cfg.ProbeThreshold}
	m.hotend.current, m.bed.current = simAmbientC, simAmbientC
	m.resetState()
	if cfg.Homed {
		m.homed, m.zShift = true, 0
	}
	return m
}

// resetState is everything a board reboot loses. Temperatures and EEPROM stay.
func (m *MarlinSim) resetState() {
	m.tw = newSimTempWatch()
	m.rx = simReceiver{}
	m.queue, m.priority, m.current, m.blocks, m.savedQueue = nil, nil, nil, nil, nil
	m.priorityDeferred = false
	m.pos, m.zShift = [4]float64{-1, 248, 0, 0}, -0.4
	m.homed, m.relative, m.relativeE, m.paused, m.halted = false, false, false, false, false
	m.pausing, m.stopWaiting, m.resuming, m.held = false, false, false, nil
	m.feedMMs = 50
	m.hotend.target, m.bed.target = 0, 0
	m.nextReport, m.babystep, m.meshOn = m.now+simReportGap, 0, false
	m.nozzleUpAt = m.now + simNozzleBootTime
	m.homingAt, m.debugTail = -1, simDebugBoot
}

// Feed delivers bytes to the board's serial input.
func (m *MarlinSim) Feed(p []byte) {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.linkDown() || m.halted || m.bootAt > 0 {
		return
	}
	if m.deaf() {
		m.held = append(m.held, p...)
		return
	}
	m.receive(p)
}

// deaf reports whether the board is not reading serial: while a pause waits
// for the planned moves, while a resume restores the print, and while an
// M2024 waits for a running command (stock: pause object state 6).
func (m *MarlinSim) deaf() bool { return m.pausing || m.resuming || m.stopWaiting }

// release reads the bytes held while deaf.
func (m *MarlinSim) release() {
	held := m.held
	m.held = nil
	m.receive(held)
}

// receive reads serial bytes. After each accepted frame the priority buffer
// runs at once: the board's next main-loop pass runs it before it reads
// serial again, long before the host can answer the frame's "ok". If that
// makes the board deaf (M2022, M2024 waiting), the rest is held.
func (m *MarlinSim) receive(p []byte) {
	for i, c := range p {
		m.rx.receive(m, c)
		if m.frameDone {
			m.frameDone = false
			m.runPriority()
			if m.deaf() {
				m.held = append(m.held, p[i+1:]...)
				return
			}
		}
	}
}

// Output returns and clears everything the board has sent.
func (m *MarlinSim) Output() []byte {
	m.mu.Lock()
	defer m.mu.Unlock()
	b := bytes.Clone(m.out.Bytes())
	m.out.Reset()
	return b
}

// Advance moves virtual time forward, running motion, heating and scripted faults.
func (m *MarlinSim) Advance(d time.Duration) {
	m.mu.Lock()
	defer m.mu.Unlock()
	for end := m.now + d; m.now < end; {
		m.tick(min(simTick, end-m.now))
	}
}

// Now returns the virtual time since construction.
func (m *MarlinSim) Now() time.Duration {
	m.mu.Lock()
	defer m.mu.Unlock()
	return m.now
}

// Received returns every command the board accepted, in order.
func (m *MarlinSim) Received() []string {
	m.mu.Lock()
	defer m.mu.Unlock()
	return append([]string(nil), m.received...)
}

// ThresholdWrites counts M3003 V writes. Anything above zero in an agent test
// is almost certainly a bug: V is the nozzle probe threshold.
func (m *MarlinSim) ThresholdWrites() int {
	m.mu.Lock()
	defer m.mu.Unlock()
	return m.thresholdWrites
}

func (m *MarlinSim) tick(dt time.Duration) {
	m.now += dt
	for len(m.script) > 0 && m.script[0].at <= m.now {
		step := m.script[0]
		m.script = m.script[1:]
		step.do(m)
	}
	m.hotend.step(simHotendRate, dt)
	m.bed.step(simBedRate, dt)
	if m.bootAt > 0 {
		if m.now < m.bootAt {
			return
		}
		m.bootAt = 0
		m.resetState()
		m.say("start")
		m.say("hw_ver = 0") // main board revision strap (PC6), read in setup()
	}
	if m.halted {
		return
	}
	m.temps()
	m.runPlanner(dt)
	if m.pausing && len(m.blocks) == 0 {
		m.pausing = false
		m.pause()
		m.release()
	}
	if m.resuming && len(m.queue) == 0 && m.current == nil && len(m.blocks) == 0 {
		m.resuming = false
		m.queue, m.savedQueue = m.savedQueue, nil
		m.release()
	}
	m.runPriority()
	m.runQueue()
	if m.now >= m.nextReport {
		m.nextReport = m.now + simReportGap
		m.say(" " + m.temperatures())
		m.say("echo: DEBUG:%s", m.debugFields())
	}
}

// step heats at rate, easing off over the last few degrees as the board's
// PID does (so, as on the printer, the hotend spends a second or two just
// under the target before reaching it), and cools at rate.
func (h *simHeater) step(rate float64, dt time.Duration) {
	if h.stuck {
		return
	}
	goal := max(h.target, simAmbientC)
	if h.current < goal {
		v := min(rate, max(0.2, 0.5*(goal+1-h.current)))
		h.current = min(goal, h.current+v*dt.Seconds())
	} else {
		h.current = max(goal, h.current-rate*dt.Seconds())
	}
}

func (m *MarlinSim) runPlanner(dt time.Duration) {
	for dt > 0 && len(m.blocks) > 0 {
		b := &m.blocks[0]
		if left := b.dur - b.done; left > dt {
			b.done += dt
			return
		} else {
			dt -= left
		}
		m.blocks = m.blocks[1:]
	}
}

// headPos is where the toolhead is now, part way along the current move.
func (m *MarlinSim) headPos() [4]float64 {
	if len(m.blocks) == 0 {
		return m.pos
	}
	b := m.blocks[0]
	f := float64(b.done) / float64(b.dur)
	var p [4]float64
	for i := range p {
		p[i] = b.from[i] + (b.to[i]-b.from[i])*f
	}
	return p
}

func (m *MarlinSim) linkDown() bool { return m.now < m.unplugged }

// say sends one line, unless the link is down.
func (m *MarlinSim) say(format string, args ...any) {
	if m.linkDown() {
		return
	}
	fmt.Fprintf(&m.out, format, args...)
	m.out.WriteString("\r\n")
}

func (m *MarlinSim) temperatures() string {
	return fmt.Sprintf("T:%.2f /%.2f B:%.2f /%.2f @:%d B@:%d",
		m.hotend.current, m.hotend.target, m.bed.current, m.bed.target, m.hotend.pwm(), m.bed.pwm())
}

func (h *simHeater) pwm() int {
	if h.target > h.current {
		return 127
	}
	return 0
}

// queued counts commands waiting in the queue. The running command is not
// one of them.
func (m *MarlinSim) queued() int {
	return len(m.queue)
}

// sayRingbuf prints "+ringbuf:<queued>,<capacity>,<idle>" the way V3.1.25
// computes it (re/notes.md): queued adds the planned moves (less 5 once there
// are 33 or more), idle means fewer than 4 planned moves and nothing queued.
// While homing, the board reports the queue alone and a capacity of 200.
func (m *MarlinSim) sayRingbuf() {
	moves, q := len(m.blocks), m.queued()
	idle := 0
	if moves < 4 && q == 0 {
		idle = 1
	}
	capacity := m.cfg.QueueCapacity + simPlannerBlocks
	switch {
	case m.current != nil && code(m.current.cmd) == "G28":
		capacity = 200
	case moves < 33:
		q += moves
	default:
		q += moves - 5
	}
	m.say("+ringbuf:%d,%d,%d", q, capacity, idle)
}

// code returns the command word, such as "G1" or "M3003".
func code(cmd string) string {
	word, _, _ := strings.Cut(cmd, " ")
	return word
}

// param returns the number after letter, as in "X10.5".
func param(cmd string, letter byte) (float64, bool) {
	for _, f := range strings.Fields(cmd)[1:] {
		if f[0] == letter {
			v, err := strconv.ParseFloat(f[1:], 64)
			return v, err == nil
		}
	}
	return 0, false
}
