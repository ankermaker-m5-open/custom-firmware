package conformance

import (
	"os"
	"regexp"
	"strings"
	"testing"
	"time"

	"custom-ankerm5/firmware/tests/fakes"
)

// step sends one frame (or raw bytes) and expects these lines, in order.
// A want entry starting with "re:" is a regular expression; anything else
// must match exactly. settle is how long to keep listening after the last
// expected line, to catch extra output.
type step struct {
	frame  []string // commands for one @...*CRC frame
	raw    string   // or raw bytes, sent as is
	pause  time.Duration
	within time.Duration // how long the expected lines may take (default 2 s)
	want   []string
}

// needs names hardware a scenario relies on that the host build lacks.
type needs int

const (
	noHardware  needs = iota
	nozzleBoard       // the strain-gauge nozzle board (M3003, M3011 S1)
	m5Homing          // Anker's homing (lands at X117 Y117 Z2)
	m5Leveling        // the printer's bed mesh, applied from boot (unhomed Z reads -0.40)
)

type scenario struct {
	name  string
	needs needs
	homed bool // the simulator starts homed (the host build cannot home: pair with m5Homing)
	steps []step
}

var scenarios = []scenario{
	{name: "replies to single commands", steps: []step{
		{frame: []string{"M155 S0"}, want: []string{"ok", "+ringbuf:0,328,1"}},
		{frame: []string{"M105"}, want: []string{"ok", "+ringbuf:1,328,0", "re:^ok T:_ /0\\.00 B:_ /0\\.00 @:0 B@:0$"}},
		{frame: []string{"M2021"}, want: []string{"ok", "+ringbuf:0,328,1"}},
		{frame: []string{"M115"}, want: []string{"ok", "+ringbuf:0,328,1", `Unknown command: "M115"`}},
		{frame: []string{"M3007"}, want: []string{"ok", "+ringbuf:1,328,0", `Unknown command: "M3007"`}},
	}},
	{name: "M114 answers on arrival and when dequeued", needs: m5Leveling, steps: []step{
		{frame: []string{"M114"}, want: []string{
			"X:-1.00 Y:248.00 Z:-0.40 E:0.00 Count X:-128 Y:31744 Z:0", "ok", "+ringbuf:1,328,0",
			"X:-1.00 Y:248.00 Z:-0.40 E:0.00 Count X:-128 Y:31744 Z:0"}},
	}},
	// The stock temperature checks report while heating (log of 2026-12-08):
	// the slide window's first entry, then, near the target, shock start,
	// prestable and stable. Temperatures differ between the boards.
	{name: "hotend heat-up reports like stock", steps: []step{
		{frame: []string{"M104 S60"}, within: 40 * time.Second, want: []string{
			"ok", "+ringbuf:1,328,0", "Deal M104",
			`re:^echo: hotendtemp count 1, crr1 \d+, cur 0\.00$`,
			`re:^=========hotend: shock start: cur 5[789]\.\d\d, tar 60$`,
			"=============enter prestable state",
			"===========enter stable state"}},
	}},
	// A frame holding only M420 gets no "ok" on arrival: M420 runs from the
	// priority buffer as state command 18, reports the check, and closes
	// itself (the printer's log of 2026-12-08). The host build has no mesh.
	{name: "M420 alone acknowledges when it has run", needs: m5Leveling, steps: []step{
		{frame: []string{"M420 S1"}, want: []string{"is_state_cmd:M420 3 23",
			"echo:current bed leveling state: enabled-0, valid-1, new state-1",
			"echo:Bed Leveling ON", "echo:Fade Height 1.00", "+ringbuf:0,328,1", "ok"}},
	}},
	// M2025 starts the stock stop as state command 17, which replaces the
	// running command (M109 is number 12) and closes it; heaters stay on.
	{name: "M2025 during M109 names it and closes it", steps: []step{
		{frame: []string{"M109 S60"}, want: []string{"Deal M109", `re:^echo: hotendtemp count 1, crr1 \d+, cur 0\.00$`}},
		{frame: []string{"M2025"}, within: 4 * time.Second, want: []string{"ok", "+ringbuf:0,328,1",
			"Warning: Current command 12 is being overridden by command 17.", "+ringbuf:0,328,1", "ok", "a-STOPDDD!"}},
		{frame: []string{"M105"}, want: []string{"ok", "+ringbuf:1,328,0", `re:^ok T:_ /60\.00 B:_ /0\.00 @:\d+ B@:0$`}},
	}},
	// M2024 stops at once when nothing long is running, and switches the
	// heaters off. (During M109 stock stops only once the target is reached,
	// the port at once: a deliberate fix, replacement-firmware.md.)
	{name: "M2024 while heating stops and cools", steps: []step{
		{frame: []string{"M104 S60"}, want: []string{"ok", "+ringbuf:1,328,0", "Deal M104",
			`re:^echo: hotendtemp count 1, crr1 \d+, cur 0\.00$`}},
		{frame: []string{"M2024"}, within: 4 * time.Second, want: []string{"ok", "+ringbuf:0,328,1", "a-STOPDDD!"}},
		{frame: []string{"M105"}, want: []string{"ok", "+ringbuf:1,328,0", `re:^ok T:_ /0\.00 B:_ /0\.00 @:0 B@:0$`}},
	}},
	{name: "bad checksum", steps: []step{
		{raw: "@M114*0000\n", want: []string{"Request retry", "Crc check failed,0000 != E5FC,@M114*0000"}},
		{raw: "@M114*zz12\n", want: []string{"Request retry", "Crc check failed,0000 != E5FC,@M114*zz12"}},
	}},
	{name: "repeated frame is acknowledged and dropped", steps: []step{
		{frame: []string{"M155 S0", "M155 S0", "M155 S0"}, want: []string{"ok", "+ringbuf:0,328,1"}},
		{frame: []string{"M155 S0", "M155 S0", "M155 S0"}, want: []string{"ok", "crc collision...", "Repeat packet"}},
		{frame: []string{"M155 S0", "M155 S0", "M155 S0 "}, want: []string{"ok", "+ringbuf:0,328,1"}},
	}},
	{name: "short frames are never treated as repeats", steps: []step{
		{frame: []string{"M2021"}, want: []string{"ok", "+ringbuf:0,328,1"}},
		{frame: []string{"M2021"}, want: []string{"ok", "+ringbuf:0,328,1"}},
	}},
	{name: "frame timeout is reported when the next byte arrives", steps: []step{
		{raw: "@M105", pause: 400 * time.Millisecond},
		{raw: "\n", want: []string{"Multi pack recv timeout", "Request retry"}},
	}},
	{name: "queue space is 200 minus queued commands", steps: []step{
		{frame: repeat("M105", 200), want: []string{"+ringbuf:0,328,1", "waiting", "Insufficient queue space!"}},
		{frame: repeat("G90", 199), want: []string{"ok", "+ringbuf:199,328,0"}},
	}},
	{name: "pause and resume need homing", steps: []step{
		{frame: []string{"M2022"}, want: []string{"ok", "+ringbuf:0,328,1", "echo:Home XY First"}},
		{frame: []string{"M2023"}, want: []string{"ok", "+ringbuf:0,328,1", "echo:Home XY First"}},
	}},
	{name: "motion needs homing", steps: []step{
		{frame: []string{"G1 X10 F3000"}, want: []string{"ok", "+ringbuf:1,328,0", "echo:Home XYZ First"}},
	}},
	{name: "emergency stop halts", steps: []step{
		{frame: []string{"M112"}, want: []string{"ok", "+ringbuf:1,328,0",
			"echo:M112 Shutdown", "M112 Shutdown", "Error:Printer halted. kill() called!"}},
		{frame: []string{"M2021"}, within: time.Second, want: nil},
	}},
	{name: "probe threshold read", needs: nozzleBoard, steps: []step{
		{frame: []string{"M3003"}, want: []string{"ok", "+ringbuf:0,328,1",
			"echo:M3003 V 334", "echo:M3003 A0 0", "echo:M3003 A1 0", "echo:M3003 V334"}},
	}},
}

func repeat(cmd string, n int) []string {
	out := make([]string, n)
	for i := range out {
		out[i] = cmd
	}
	return out
}

func matches(want, got string) bool {
	if re, ok := strings.CutPrefix(want, "re:"); ok {
		return regexp.MustCompile(re).MatchString(got)
	}
	return want == got
}

func run(t *testing.T, b board, sc scenario) {
	t.Helper()
	for i, s := range sc.steps {
		if s.raw != "" {
			b.send([]byte(s.raw))
		} else {
			b.send(fakes.SimFrame(s.frame...))
		}
		if s.pause > 0 {
			b.collect(s.pause, func([]string) bool { return false })
			continue
		}
		within := s.within
		if within == 0 {
			within = 2 * time.Second
		}
		got := b.collect(within, func(got []string) bool { return len(got) >= len(s.want) && len(s.want) > 0 })
		got = append(got, b.collect(300*time.Millisecond, func([]string) bool { return false })...)
		ok := len(got) == len(s.want)
		for j := 0; ok && j < len(got); j++ {
			ok = matches(s.want[j], got[j])
		}
		if !ok {
			t.Errorf("step %d (%s)\n got  %q\n want %q", i+1, describe(s), got, s.want)
		}
	}
}

func describe(s step) string {
	if s.raw != "" {
		return strings.TrimSpace(s.raw)
	}
	d := strings.Join(s.frame, ",")
	if len(d) > 40 {
		d = d[:40] + "..."
	}
	return d
}

func TestSimulator(t *testing.T) {
	for _, sc := range scenarios {
		t.Run(sc.name, func(t *testing.T) {
			t.Parallel()
			run(t, simBoard{fakes.NewMarlinSim(fakes.SimConfig{Homed: sc.homed})}, sc)
		})
	}
}

func TestNativeFirmware(t *testing.T) {
	path := os.Getenv("M5_NATIVE_FIRMWARE")
	if path == "" {
		t.Skip("set M5_NATIVE_FIRMWARE to a host build of the port (custom-firmware/marlin/scripts/native.sh)")
	}
	for _, sc := range scenarios {
		t.Run(sc.name, func(t *testing.T) {
			if sc.needs != noHardware {
				t.Skip("needs hardware the host build does not have")
			}
			t.Parallel()
			run(t, startProc(t, path), sc)
		})
	}
}
